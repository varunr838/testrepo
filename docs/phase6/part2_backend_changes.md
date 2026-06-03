# Phase 6 Explained — Part 2: Backend Changes (app.py)

## Overview

The server file `src/ripple/server/app.py` received two major upgrades in Phase 6:

1. **Edge-case hardening** — The `/analyze` endpoint now ALWAYS generates risk scores
   for every function, even when there is no coverage data. Before, if you didn't provide
   a `--coverage-xml` file, the risk scores section was completely empty.

2. **New `/ai-report` SSE endpoint** — A new API endpoint that streams AI-generated
   risk narratives to the dashboard in real time.

---

## Change 1: Always Scoring Nodes (Edge-Case Hardening)

### The Problem (Before Phase 6)

Previously, the `_run_pipeline` function had this logic:

```python
# OLD code (before Phase 6)
if coverage_xml_path or lcov_path:
    # ... score nodes ...
```

This means: **only score risk if the user provides coverage data**. But most users
won't have coverage data! The result? The dashboard's risk summary panel was empty,
the danger zone showed nothing, and node details had no risk information.

### The Fix (After Phase 6)

```python
# NEW code — always score, coverage or not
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

    risk = scorer.score(
        node=node,
        coverage_info=cov_info,       # None if no coverage data
        co_change_strength=co_change,
        graph_node_attrs=node_attrs,
    )
    report.risk_scores[node.qualified_name] = risk
```

### Step-by-step explanation:

**Step 1: Try to parse coverage data (but don't crash if it fails)**

```python
coverage_map: dict = {}
if coverage_xml_path:
    try:
        coverage_map.update(parse_coverage_xml(Path(coverage_xml_path)))
    except Exception:
        logger.warning("Failed to parse coverage XML: %s", coverage_xml_path)
```

- We start with an empty dictionary `{}`
- If the user provided a coverage file path, we TRY to parse it
- `try/except` wraps the parsing — if the file is corrupt, missing, or in the wrong
  format, we log a warning and move on. We DO NOT crash.
- Same logic for LCOV files.

**Why `try/except`?** In real-world projects, coverage files can be:
- Missing (the user deleted it)
- Corrupted (incomplete test run)
- Wrong format (XML vs LCOV confusion)

Without `try/except`, any of these would crash the entire API endpoint.

**Step 2: Create scorer unconditionally**

```python
mapper = CoverageMapper(coverage_map) if coverage_map else None
scorer = RiskScorer()
```

- `CoverageMapper` is only created if we actually have coverage data
- `RiskScorer` is ALWAYS created — this is the key difference from the old code

**Step 3: Score every node in the blast radius**

```python
all_nodes = [
    node
    for t in report.traversal_results
    for node in t.all_nodes
]
```

This is a **list comprehension** — a compact way to build a list. It's equivalent to:

```python
all_nodes = []
for t in report.traversal_results:      # each traversal result
    for node in t.all_nodes:             # each affected function
        all_nodes.append(node)
```

`report.traversal_results` is a list of `TraversalResult` objects (one per changed
function). Each contains `all_nodes` — the functions found by the BFS search.

**Step 4: Score each node**

```python
for node in all_nodes:
    node_attrs = graph.get_node_attrs(node.qualified_name)
    node_file = node_attrs.get("file", "")

    cov_info = None
    if mapper:
        _, cov_info = mapper.lookup(node, graph_file=node_file)

    risk = scorer.score(
        node=node,
        coverage_info=cov_info,        # None = NO_DATA = worst-case scoring
        co_change_strength=co_change,
        graph_node_attrs=node_attrs,
    )
    report.risk_scores[node.qualified_name] = risk
```

- Get the node's attributes (file path, line numbers, etc.) from the call graph
- If we have coverage data, look up this specific function's coverage
- If we DON'T have coverage data, `cov_info` stays `None`
- The scorer handles `None` by treating it as `NO_DATA` — which means worst-case risk
  (coverage_gap = 100%). This is intentional: **unknown coverage = assume the worst**
- The risk score is stored in `report.risk_scores` keyed by the function's qualified name

### What's the practical effect?

**Before:** Dashboard risk panel empty if no coverage file provided.
**After:** Dashboard always shows risk scores. Without coverage, all functions get
"NO_DATA" coverage tier and maximum coverage_gap score (0.40 out of 0.40).

---

## Change 2: The `/ai-report` SSE Endpoint

### What is SSE (Server-Sent Events)?

SSE is a web standard for **one-way streaming** from server to client. Unlike WebSocket
(which is bidirectional), SSE is simpler:

```
Client: "Hey server, give me the AI report for function X"
Server: "Here's word 1... word 2... word 3... done!"
```

The format is plain text with a specific structure:
```
data: {"text": "The"}

data: {"text": " most"}

data: {"text": " risky"}

data: {"done": true}
```

Each message starts with `data: ` followed by JSON, followed by two newlines.

### The Helper: `_run_ai_report_pipeline`

```python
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

    return {
        name: rs.to_dict() if hasattr(rs, "to_dict") else rs
        for name, rs in report.risk_scores.items()
    }
```

This function:
1. Runs the same analysis pipeline as `/analyze` (parse → resolve → graph → traverse)
2. Scores every node (without coverage, since the AI just needs the risk data)
3. Returns a dictionary of `{function_name: risk_score_dict}`
4. Converts `RiskScore` objects to plain dictionaries using `to_dict()` — because
   the narrator needs regular dicts, not custom objects

**Why a separate function?** The AI only needs risk scores — not the full report,
not the graph, not the stubs. A lighter pipeline means faster response.

### The Endpoint

```python
@app.get("/ai-report")
async def ai_report(
    function: str,
    path: str = project_path,
    depth: int = 6,
):
    """Stream an AI-generated risk narrative via SSE."""
    from ripple.llm.narrator import generate_risk_narrative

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
            yield f"data: {json.dumps({'text': chunk})}\n\n"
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
```

### Step-by-step:

**Step 1: Run the analysis in a background thread**

```python
loop = asyncio.get_event_loop()
risk_scores = await loop.run_in_executor(None, _run_ai_report_pipeline, function, path, depth)
```

`_run_ai_report_pipeline` is a **blocking** function (it does CPU-heavy work like
parsing files). If we ran it directly in the async handler, it would freeze the entire
server for other users. `run_in_executor(None, ...)` runs it in a separate thread,
so the main event loop stays responsive.

**Step 2: Define the SSE stream**

```python
async def event_stream():
    async for chunk in generate_risk_narrative(risk_scores=risk_scores, ...):
        yield f"data: {json.dumps({'text': chunk})}\n\n"
    yield f"data: {json.dumps({'done': True})}\n\n"
```

This is a **nested async generator**. Each word from the AI gets wrapped in SSE format:
- `data: {"text": "The"}\n\n` — a text chunk
- `data: {"done": true}\n\n` — signals end of stream

`json.dumps(...)` converts a Python dictionary to a JSON string.

**Step 3: Return a streaming response**

```python
return StreamingResponse(
    event_stream(),
    media_type="text/event-stream",
    headers={
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    },
)
```

- `StreamingResponse` — FastAPI's way of sending data incrementally instead of all at once
- `media_type="text/event-stream"` — Tells the browser "this is an SSE stream"
- `Cache-Control: no-cache` — Don't cache this (each response is unique)
- `Connection: keep-alive` — Keep the connection open until the stream finishes
- `X-Accel-Buffering: no` — Tells reverse proxies (like Nginx) not to buffer the stream

### Also added to vite.config.js:

```javascript
'/ai-report': 'http://127.0.0.1:8000',
```

This proxy rule tells Vite's dev server: "When the React frontend requests `/ai-report`,
forward it to the backend at port 8000." Without this, the browser would try to load
`/ai-report` as a frontend page and get a 404.

---

## Key Concepts for Beginners

| Concept | What It Means |
|---------|---------------|
| **SSE (Server-Sent Events)** | One-way streaming from server to browser |
| **StreamingResponse** | FastAPI object that sends data chunk by chunk |
| **run_in_executor** | Runs blocking code in a background thread |
| **Graceful degradation** | Returning useful data even when parts fail |
| **try/except** | Catching errors instead of crashing |
| **List comprehension** | Compact syntax for building lists from loops |
| **Proxy** | Forwarding requests from one server to another |
