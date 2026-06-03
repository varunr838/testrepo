"""
app.py — FastAPI application factory for the Ripple dashboard API.

create_app() returns a fully configured FastAPI instance with:
  - POST /analyze   — run full impact analysis
  - GET  /graph     — call graph as nodes + edges for D3/Cytoscape
  - GET  /report    — impact report as JSON dict
  - GET  /stubs     — generated safety-net test stubs
  - GET  /ai-report — SSE-streamed LLM risk narrative
  - WS   /stream    — push progress events to connected clients
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ripple.parsers import make_default_registry
from ripple.resolver import ProjectIndex
from ripple.graph import (
    build_call_graph,
    ImpactTraverser,
    TemporalCouplingAnalyser,
    generate_impact_report,
    parse_git_log,
    get_repo_root,
)
from ripple.coverage import parse_coverage_xml, parse_lcov, CoverageMapper
from ripple.risk import RiskScorer
from ripple.risk.safety_net import generate_safety_net_report

logger = logging.getLogger(__name__)

# Module-level set of active WebSocket connections
_ws_connections: set[WebSocket] = set()


# ── Request / Response models ─────────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    target_function: str
    project_path: str = "."
    max_depth: int = 6
    direction: str = "upward"
    git_days: int = 90
    include_temporal: bool = True
    coverage_xml_path: Optional[str] = None
    lcov_path: Optional[str] = None


# ── Pipeline runner (blocking, runs in executor) ──────────────────────────────

def _run_pipeline(
    target_function: str,
    project_path: str,
    max_depth: int = 6,
    direction: str = "upward",
    git_days: int = 90,
    include_temporal: bool = True,
    coverage_xml_path: str | None = None,
    lcov_path: str | None = None,
) -> dict:
    """
    Run the full Ripple analysis pipeline (blocking).

    Returns the ImpactReport as a dict.
    """
    path = Path(project_path)
    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)
    resolver = proj_index.build()
    graph = build_call_graph(resolver, proj_index.symbol_tables)

    # Temporal coupling (optional)
    temporal_result = None
    if include_temporal:
        repo_root = get_repo_root(path)
        if repo_root:
            try:
                history = parse_git_log(repo_root, days=git_days)
                analyser = TemporalCouplingAnalyser(history, graph)
                temporal_result = analyser.run()
            except RuntimeError:
                logger.warning("Git history unavailable — skipping temporal coupling")

    report = generate_impact_report(
        changed_functions=[target_function],
        graph=graph,
        temporal_result=temporal_result,
        max_depth=max_depth,
        direction=direction,
    )

    # ── Always score nodes — even without coverage data ──────────────
    coverage_map: dict = {}
    if coverage_xml_path:
        try:
            coverage_map.update(parse_coverage_xml(Path(coverage_xml_path)))
        except Exception:
            logger.warning("Failed to parse coverage XML: %s", coverage_xml_path)
    if lcov_path:
        try:
            coverage_map.update(parse_lcov(Path(lcov_path)))
        except Exception:
            logger.warning("Failed to parse LCOV: %s", lcov_path)

    mapper = CoverageMapper(coverage_map) if coverage_map else None
    scorer = RiskScorer()

    all_nodes = [
        node
        for t in report.traversal_results
        for node in t.all_nodes
    ]
    for node in all_nodes:
        node_attrs = graph.get_node_attrs(node.qualified_name)
        node_file = node_attrs.get("file", "")

        cov_info = None
        if mapper:
            _, cov_info = mapper.lookup(node, graph_file=node_file)

        # Get temporal co-change strength for this node
        co_change = 0.0
        if temporal_result:
            for coupling in temporal_result.couplings:
                if (node_file.replace("\\", "/").endswith(coupling.file_a.replace("\\", "/")) or
                    node_file.replace("\\", "/").endswith(coupling.file_b.replace("\\", "/"))):
                    co_change = max(co_change, coupling.strength)

        risk = scorer.score(
            node=node,
            coverage_info=cov_info,
            co_change_strength=co_change,
            graph_node_attrs=node_attrs,
        )
        report.risk_scores[node.qualified_name] = risk

    return report.to_dict()


def _run_graph_pipeline(
    target_function: str,
    project_path: str,
    max_depth: int = 6,
) -> dict:
    """Build graph and return nodes/edges for the target's blast radius."""
    path = Path(project_path)
    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)
    resolver = proj_index.build()
    graph = build_call_graph(resolver, proj_index.symbol_tables)

    # Do a traversal to find relevant subgraph
    traverser = ImpactTraverser(graph)
    result = traverser.upward(target_function, max_depth=max_depth)

    # Build subgraph of affected nodes
    affected_nodes_map = {n.qualified_name: n for n in result.all_nodes}
    affected_names = set(affected_nodes_map.keys())
    affected_names.add(target_function)

    nodes = []
    for name in affected_names:
        attrs = graph.get_node_attrs(name)
        
        # Merge traversal metadata
        if name in affected_nodes_map:
            af_node = affected_nodes_map[name]
            attrs["depth"] = af_node.depth
            attrs["fan_in"] = af_node.fan_in
        elif name == target_function:
            attrs["depth"] = 0
            attrs["fan_in"] = graph.fan_in(name)
            
        nodes.append({"id": name, **attrs})

    edges = []
    for u, v, data in graph.all_edges():
        if u in affected_names and v in affected_names:
            edge_data = {
                k: str(val) if hasattr(val, "value") else val
                for k, val in data.items()
            }
            edges.append({"source": u, "target": v, **edge_data})

    return {"nodes": nodes, "edges": edges}


def _run_stubs_pipeline(
    target_function: str,
    project_path: str,
    max_depth: int = 6,
) -> str:
    """Run pipeline and generate test stubs for affected functions."""
    path = Path(project_path)
    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)
    resolver = proj_index.build()
    graph = build_call_graph(resolver, proj_index.symbol_tables)

    report = generate_impact_report(
        changed_functions=[target_function],
        graph=graph,
        max_depth=max_depth,
    )

    # Score all nodes (no coverage data → worst-case scoring)
    scorer = RiskScorer()
    all_nodes = [
        node
        for t in report.traversal_results
        for node in t.all_nodes
    ]
    for node in all_nodes:
        node_attrs = graph.get_node_attrs(node.qualified_name)
        risk = scorer.score(
            node=node,
            coverage_info=None,
            co_change_strength=0.0,
            graph_node_attrs=node_attrs,
        )
        report.risk_scores[node.qualified_name] = risk

    sn = generate_safety_net_report(
        list(report.risk_scores.values()),
        fn_lookup=resolver.all_functions,
    )
    return sn.to_file_content()


def _run_ai_report_pipeline(
    target_function: str,
    project_path: str,
    max_depth: int = 6,
) -> dict:
    """Run pipeline and return risk_scores dict for the AI narrator."""
    path = Path(project_path)
    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)
    resolver = proj_index.build()
    graph = build_call_graph(resolver, proj_index.symbol_tables)

    report = generate_impact_report(
        changed_functions=[target_function],
        graph=graph,
        max_depth=max_depth,
    )

    scorer = RiskScorer()
    all_nodes = [
        node
        for t in report.traversal_results
        for node in t.all_nodes
    ]
    for node in all_nodes:
        node_attrs = graph.get_node_attrs(node.qualified_name)
        risk = scorer.score(
            node=node,
            coverage_info=None,
            co_change_strength=0.0,
            graph_node_attrs=node_attrs,
        )
        report.risk_scores[node.qualified_name] = risk

    # Convert RiskScore objects to dicts
    return {
        name: rs.to_dict() if hasattr(rs, "to_dict") else rs
        for name, rs in report.risk_scores.items()
    }


# ── WebSocket broadcaster ────────────────────────────────────────────────────

async def _broadcast(message: dict) -> None:
    """Send a JSON message to all connected WebSocket clients."""
    dead: set[WebSocket] = set()
    for ws in _ws_connections:
        try:
            await ws.send_json(message)
        except Exception:
            dead.add(ws)
    _ws_connections -= dead


# ── Factory ───────────────────────────────────────────────────────────────────

def create_app(
    project_path: str = ".",
    coverage_xml_path: str | None = None,
    lcov_path: str | None = None,
) -> FastAPI:
    """
    Create and return a configured FastAPI application.

    Parameters
    ----------
    project_path     : default project root for all endpoints
    coverage_xml_path: default coverage XML path
    lcov_path        : default LCOV file path
    """
    app = FastAPI(
        title="Ripple API",
        description="Pre-commit impact mapping API",
        version="0.1.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── POST /analyze ─────────────────────────────────────────────────────

    @app.post("/analyze")
    async def analyze(req: AnalyzeRequest) -> dict:
        """Run full impact analysis pipeline."""
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            _run_pipeline,
            req.target_function,
            req.project_path or project_path,
            req.max_depth,
            req.direction,
            req.git_days,
            req.include_temporal,
            req.coverage_xml_path or coverage_xml_path,
            req.lcov_path or lcov_path,
        )
        return result

    # ── GET /graph ────────────────────────────────────────────────────────

    @app.get("/graph")
    async def graph(
        function: str,
        path: str = project_path,
        depth: int = 6,
    ) -> dict:
        """Return call graph nodes + edges for the target's blast radius."""
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            _run_graph_pipeline,
            function,
            path,
            depth,
        )
        return result

    # ── GET /report ───────────────────────────────────────────────────────

    @app.get("/report")
    async def report(
        function: str,
        path: str = project_path,
        depth: int = 6,
    ) -> dict:
        """Return full ImpactReport as JSON dict."""
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            _run_pipeline,
            function,
            path,
            depth,
        )
        return result

    # ── GET /stubs ────────────────────────────────────────────────────────

    @app.get("/stubs")
    async def stubs(
        function: str,
        path: str = project_path,
        depth: int = 6,
    ) -> str:
        """Return generated test stubs as plain-text Python."""
        from fastapi.responses import PlainTextResponse

        loop = asyncio.get_event_loop()
        content = await loop.run_in_executor(
            None,
            _run_stubs_pipeline,
            function,
            path,
            depth,
        )
        return PlainTextResponse(content=content, media_type="text/plain")

    # ── GET /ai-report (Server-Sent Events) ───────────────────────────────

    @app.get("/ai-report")
    async def ai_report(
        function: str,
        path: str = project_path,
        depth: int = 6,
    ):
        """Stream an AI-generated risk narrative via SSE."""
        from ripple.llm.narrator import generate_risk_narrative

        # Run the analysis pipeline in a thread (blocking)
        loop = asyncio.get_event_loop()
        risk_scores = await loop.run_in_executor(
            None,
            _run_ai_report_pipeline,
            function,
            path,
            depth,
        )

        async def event_stream():
            """Yield SSE-formatted chunks."""
            async for chunk in generate_risk_narrative(
                risk_scores=risk_scores,
                target_function=function,
            ):
                # SSE format: "data: <text>\n\n"
                yield f"data: {json.dumps({'text': chunk})}\n\n"
            # Signal end of stream
            yield f"data: {json.dumps({'done': True})}\n\n"

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ── WebSocket /stream ─────────────────────────────────────────────────

    @app.websocket("/stream")
    async def stream(ws: WebSocket) -> None:
        """
        WebSocket endpoint for pushing live updates to dashboard clients.

        Message types:
          - connected  : sent immediately after connection
          - progress   : {type: "progress", stage: "parsing"/"resolving"/...}
          - complete   : {type: "complete", report: {...}}
          - error      : {type: "error", message: "..."}
        """
        await ws.accept()
        _ws_connections.add(ws)
        try:
            await ws.send_json({"type": "connected", "message": "Ripple stream connected"})
            # Keep connection alive, listen for incoming messages
            while True:
                data = await ws.receive_text()
                try:
                    request = json.loads(data)
                    target = request.get("target_function", "")
                    req_path = request.get("project_path", project_path)

                    await ws.send_json({"type": "progress", "stage": "parsing"})

                    loop = asyncio.get_event_loop()
                    result = await loop.run_in_executor(
                        None,
                        _run_pipeline,
                        target,
                        req_path,
                        request.get("max_depth", 6),
                    )

                    await ws.send_json({"type": "complete", "report": result})
                except json.JSONDecodeError:
                    await ws.send_json({"type": "error", "message": "Invalid JSON"})
                except Exception as exc:
                    await ws.send_json({"type": "error", "message": str(exc)})
        except WebSocketDisconnect:
            pass
        finally:
            _ws_connections.discard(ws)

    return app
