"""
call_graph.py — NetworkX DiGraph construction for Ripple.

WHAT IS A CALL GRAPH?
---------------------
A directed graph where:
  - Every NODE  = a fully-qualified function name (string)
                  e.g. "payments.processor.PaymentProcessor.charge_card"
  - Every EDGE  = "function A calls function B"
                  direction: A → B  (A depends on B)

WHY DIRECTED?
-------------
Direction matters for impact analysis.
  A → B means "A calls B".
  Upward traversal (find predecessors of B) answers:
    "Who would break if B changes?" → A and everyone calling A.
  Downward traversal (find successors of A) answers:
    "What does A depend on?"

EDGE TYPES (stored in edge attribute "edge_type"):
---------------------------------------------------
  STATIC_IMPORT  = call was fully resolved by the symbol resolver.
                   High confidence — we KNOW A calls B.
  DYNAMIC        = call site could not be resolved.
                   e.g. calls through variables, reflection, or external libs.
                   Lower confidence — A MIGHT call something unknown.
  TEMPORAL       = discovered by git history (co-change mining), NOT by code.
                   A and B change together frequently but have no code edge.
                   Shown as dashed orange edges in the dashboard.

EDGE METADATA (stored as a dict on each edge):
-----------------------------------------------
  {
    "file": "src/payments/processor.py",
    "line": 55,
    "confidence": 1.0,          # 1.0 = static, 0.5 = dynamic
    "edge_type": "STATIC_IMPORT",
  }
"""

from __future__ import annotations

import logging
from enum import Enum
from pathlib import Path
from typing import Iterator

import networkx as nx

from ripple.models import CallSite, FunctionDef, SymbolTable
from ripple.resolver.resolver import SymbolResolver

logger = logging.getLogger(__name__)


# ── Edge type enum ────────────────────────────────────────────────────────────

class EdgeType(str, Enum):
    """
    Categorises how an edge was discovered.
    Using (str, Enum) means the value IS the string:
        EdgeType.STATIC_IMPORT == "STATIC_IMPORT"  → True
    This makes JSON serialisation trivial.
    """
    STATIC_IMPORT = "STATIC_IMPORT"   # resolved call site
    DYNAMIC       = "DYNAMIC"         # unresolved call site
    TEMPORAL      = "TEMPORAL"        # git co-change coupling


# ── The CallGraph class ───────────────────────────────────────────────────────

class CallGraph:
    """
    Wraps a NetworkX DiGraph and provides Ripple-specific helpers.

    WHY WRAP NETWORKX INSTEAD OF USING IT DIRECTLY?
    ------------------------------------------------
    NetworkX is a general graph library. It knows nothing about functions,
    call sites, or temporal coupling. By wrapping it we:
      1. Keep Ripple-specific logic in one place.
      2. Expose only the methods we actually need.
      3. Can swap out the backend (e.g. to igraph for speed) without
         changing any other file.

    NETWORKX QUICKSTART:
      G = nx.DiGraph()
      G.add_node("foo")
      G.add_edge("foo", "bar", weight=1.0)
      list(G.predecessors("bar"))  → ["foo"]   (who calls bar?)
      list(G.successors("foo"))    → ["bar"]   (what does foo call?)
    """

    def __init__(self) -> None:
        # DiGraph = Directed Graph.
        # Each node/edge can carry arbitrary attributes (stored as dicts).
        self._g: nx.DiGraph = nx.DiGraph()

    # ── Adding nodes ─────────────────────────────────────────────────────────

    def add_function(self, fn: FunctionDef) -> None:
        """
        Add one function as a node.
        Node attributes stored: file, line_start, is_method, decorators, is_async.
        """
        self._g.add_node(
            fn.qualified_name,
            file=str(fn.file),
            line_start=fn.line_start,
            line_end=fn.line_end,
            is_method=fn.is_method,
            is_async=fn.is_async,
            decorators=fn.decorators,
            class_name=fn.class_name,
        )

    # ── Adding edges ─────────────────────────────────────────────────────────

    def add_static_edge(self, cs: CallSite) -> None:
        """
        Add a STATIC_IMPORT edge from a resolved CallSite.
        Caller → Callee with full metadata.
        """
        if cs.callee_qualified_name is None:
            # This shouldn't be called for unresolved sites, but guard anyway
            return

        # Ensure both nodes exist (even if their FunctionDef wasn't in our repo)
        if not self._g.has_node(cs.caller_qualified_name):
            self._g.add_node(cs.caller_qualified_name)
        if not self._g.has_node(cs.callee_qualified_name):
            self._g.add_node(cs.callee_qualified_name)

        # If an edge already exists (same function calls same target multiple
        # times), we keep the first occurrence and add the line to a list.
        if self._g.has_edge(cs.caller_qualified_name, cs.callee_qualified_name):
            existing = self._g[cs.caller_qualified_name][cs.callee_qualified_name]
            existing.setdefault("lines", []).append(cs.line)
            return

        self._g.add_edge(
            cs.caller_qualified_name,
            cs.callee_qualified_name,
            file=str(cs.file),
            line=cs.line,
            lines=[cs.line],
            confidence=1.0,
            edge_type=EdgeType.STATIC_IMPORT,
        )

    def add_dynamic_edge(self, cs: CallSite) -> None:
        """
        Add a DYNAMIC edge for an UNRESOLVED call site.
        The callee is stored as the raw string (e.g. "utils.validate").
        These edges represent uncertainty in the blast radius.
        """
        # Use the raw callee as the node name, prefixed with "?" to distinguish
        # from resolved names
        callee_node = f"?:{cs.callee_raw}"

        if not self._g.has_node(cs.caller_qualified_name):
            self._g.add_node(cs.caller_qualified_name)
        if not self._g.has_node(callee_node):
            self._g.add_node(callee_node, dynamic=True, raw=cs.callee_raw)

        if self._g.has_edge(cs.caller_qualified_name, callee_node):
            return

        self._g.add_edge(
            cs.caller_qualified_name,
            callee_node,
            file=str(cs.file),
            line=cs.line,
            lines=[cs.line],
            confidence=0.5,   # lower confidence — unresolved
            edge_type=EdgeType.DYNAMIC,
        )

    def add_temporal_edge(
        self,
        fn_a: str,
        fn_b: str,
        strength: float,
        shared_commits: int,
    ) -> None:
        """
        Add a TEMPORAL edge between two functions whose FILES co-change often.

        Unlike static/dynamic edges (which go caller→callee), temporal edges
        are stored as A→B where A < B alphabetically to avoid duplicates.
        The graph layer treats them as undirected during impact display.

        Parameters
        ----------
        fn_a, fn_b    : qualified function names in the co-changing files
        strength      : temporal coupling strength (0.0 – 1.0)
        shared_commits: how many commits both files appeared together
        """
        # Alphabetical ordering prevents (A→B) and (B→A) both being added
        node_a, node_b = sorted([fn_a, fn_b])

        if not self._g.has_node(node_a):
            self._g.add_node(node_a)
        if not self._g.has_node(node_b):
            self._g.add_node(node_b)

        if self._g.has_edge(node_a, node_b):
            # Upgrade strength if we get a stronger signal
            old_strength = self._g[node_a][node_b].get("strength", 0)
            if strength > old_strength:
                self._g[node_a][node_b]["strength"] = strength
            return

        self._g.add_edge(
            node_a,
            node_b,
            strength=strength,
            shared_commits=shared_commits,
            confidence=strength,
            edge_type=EdgeType.TEMPORAL,
        )

    # ── Graph queries ─────────────────────────────────────────────────────────

    def has_code_edge_between_files(self, file_a: str, file_b: str) -> bool:
        """
        Return True if any STATIC_IMPORT or DYNAMIC edge connects a function
        in file_a to a function in file_b (or vice versa).
        """
        norm_a = file_a.replace("\\", "/")
        norm_b = file_b.replace("\\", "/")

        for u, v, data in self._g.edges(data=True):
            et = data.get("edge_type")
            et_val = et.value if isinstance(et, EdgeType) else str(et)
            if et_val == EdgeType.TEMPORAL.value:
                continue  # skip temporal edges themselves

            u_file = self._g.nodes[u].get("file", "").replace("\\", "/")
            v_file = self._g.nodes[v].get("file", "").replace("\\", "/")

            # Check if edge connects the two files (either direction)
            files_match = (
                (u_file.endswith(norm_a) and v_file.endswith(norm_b)) or
                (u_file.endswith(norm_b) and v_file.endswith(norm_a))
            )
            if files_match:
                return True
        return False

    def predecessors(self, node: str) -> list[str]:
        """Return all nodes that have an edge pointing TO `node` (callers)."""
        return list(self._g.predecessors(node))

    def successors(self, node: str) -> list[str]:
        """Return all nodes that `node` points TO (callees)."""
        return list(self._g.successors(node))

    def has_node(self, node: str) -> bool:
        return self._g.has_node(node)

    def get_node_attrs(self, node: str) -> dict:
        return dict(self._g.nodes.get(node, {}))

    def get_edge_attrs(self, u: str, v: str) -> dict:
        return dict(self._g[u][v]) if self._g.has_edge(u, v) else {}

    def all_nodes(self) -> list[str]:
        return list(self._g.nodes())

    def all_edges(self) -> Iterator[tuple[str, str, dict]]:
        """Yield (u, v, attrs) for every edge."""
        return self._g.edges(data=True)

    @property
    def node_count(self) -> int:
        return self._g.number_of_nodes()

    @property
    def edge_count(self) -> int:
        return self._g.number_of_edges()

    # ── Statistics ────────────────────────────────────────────────────────────

    def fan_in(self, node: str) -> int:
        """Number of functions that call `node` (in-degree)."""
        return self._g.in_degree(node)

    def fan_out(self, node: str) -> int:
        """Number of functions that `node` calls (out-degree)."""
        return self._g.out_degree(node)

    def edge_type_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {e.value: 0 for e in EdgeType}
        for _, _, data in self._g.edges(data=True):
            et = data.get("edge_type", EdgeType.DYNAMIC)
            # EdgeType may be stored as enum OR as string — normalise to string value
            key = et.value if isinstance(et, EdgeType) else str(et)
            counts[key] = counts.get(key, 0) + 1
        return counts

    # ── Serialisation ─────────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        """Convert to a JSON-serialisable dict (for the dashboard API)."""
        return {
            "nodes": [
                {"id": n, **self._g.nodes[n]}
                for n in self._g.nodes()
            ],
            "edges": [
                {
                    "source": u,
                    "target": v,
                    **{k: str(val) if isinstance(val, EdgeType) else val
                       for k, val in data.items()},
                }
                for u, v, data in self._g.edges(data=True)
            ],
        }


# ── Factory function ──────────────────────────────────────────────────────────

def build_call_graph(
    resolver: SymbolResolver,
    tables: list[SymbolTable],
    include_dynamic: bool = True,
) -> CallGraph:
    """
    Build a CallGraph from a resolved SymbolResolver + SymbolTables.

    This is the main entry point used by the CLI and tests.

    Parameters
    ----------
    resolver       : populated SymbolResolver (all names qualified, calls resolved)
    tables         : list of SymbolTables (one per parsed file)
    include_dynamic: whether to add DYNAMIC edges for unresolved calls

    Returns
    -------
    Populated CallGraph ready for traversal.
    """
    graph = CallGraph()

    # Step 1: Add all known functions as nodes
    for fn in resolver.all_functions.values():
        graph.add_function(fn)

    logger.info("Added %d function nodes to graph", graph.node_count)

    # Step 2: Add edges from call sites
    static_count = dynamic_count = 0
    for table in tables:
        for cs in table.call_sites:
            if cs.callee_qualified_name is not None:
                # Fully resolved → STATIC_IMPORT edge
                graph.add_static_edge(cs)
                static_count += 1
            elif include_dynamic:
                # Unresolved → DYNAMIC edge (still useful for completeness)
                graph.add_dynamic_edge(cs)
                dynamic_count += 1

    logger.info(
        "Graph built: %d nodes, %d static edges, %d dynamic edges",
        graph.node_count, static_count, dynamic_count,
    )
    return graph
