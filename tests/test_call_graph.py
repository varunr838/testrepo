"""
test_call_graph.py — Unit tests for the CallGraph class and build_call_graph().

Tests cover:
  1. Adding function nodes
  2. Static (resolved) edge creation
  3. Dynamic (unresolved) edge creation
  4. Temporal edge creation
  5. Duplicate edge handling (same caller → same callee multiple times)
  6. Edge type counts
  7. Fan-in / fan-out calculation
  8. Serialisation to dict
  9. build_call_graph() factory function integration
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple.graph.call_graph import CallGraph, EdgeType, build_call_graph
from ripple.models import CallSite, FunctionDef, SymbolTable


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_fn(qualified_name: str, file: str = "/project/src/app.py") -> FunctionDef:
    return FunctionDef(
        qualified_name=qualified_name,
        file=Path(file),
        line_start=1,
        line_end=10,
    )


def make_cs(
    caller: str,
    callee_raw: str,
    callee_resolved: str | None,
    file: str = "/project/src/app.py",
    line: int = 5,
) -> CallSite:
    cs = CallSite(
        caller_qualified_name=caller,
        callee_raw=callee_raw,
        file=Path(file),
        line=line,
    )
    cs.callee_qualified_name = callee_resolved
    return cs


# ── Case 1: Nodes added correctly ─────────────────────────────────────────────

def test_add_function_creates_node():
    g = CallGraph()
    fn = make_fn("payments.utils.validate")
    g.add_function(fn)
    assert g.has_node("payments.utils.validate")
    assert g.node_count == 1


def test_node_attributes_stored():
    g = CallGraph()
    fn = FunctionDef(
        qualified_name="app.MyClass.my_method",
        file=Path("/project/app.py"),
        line_start=10,
        line_end=20,
        is_method=True,
        is_async=True,
        class_name="MyClass",
    )
    g.add_function(fn)
    attrs = g.get_node_attrs("app.MyClass.my_method")
    assert attrs["is_method"] is True
    assert attrs["is_async"] is True
    assert attrs["line_start"] == 10


# ── Case 2: Static edge ───────────────────────────────────────────────────────

def test_static_edge_added():
    g = CallGraph()
    g.add_function(make_fn("api.handle"))
    g.add_function(make_fn("payments.charge"))

    cs = make_cs("api.handle", "payments.charge", "payments.charge")
    g.add_static_edge(cs)

    assert g.edge_count == 1
    attrs = g.get_edge_attrs("api.handle", "payments.charge")
    assert attrs["edge_type"] == EdgeType.STATIC_IMPORT
    assert attrs["confidence"] == 1.0


def test_static_edge_stores_line():
    g = CallGraph()
    cs = make_cs("a.fn", "b.fn", "b.fn", line=42)
    g.add_static_edge(cs)
    attrs = g.get_edge_attrs("a.fn", "b.fn")
    assert attrs["line"] == 42
    assert 42 in attrs["lines"]


def test_duplicate_static_edge_not_doubled():
    """Same caller → same callee twice should produce only ONE edge."""
    g = CallGraph()
    cs1 = make_cs("a.fn", "b.fn", "b.fn", line=10)
    cs2 = make_cs("a.fn", "b.fn", "b.fn", line=20)
    g.add_static_edge(cs1)
    g.add_static_edge(cs2)
    assert g.edge_count == 1
    # Both lines should be recorded
    attrs = g.get_edge_attrs("a.fn", "b.fn")
    assert 10 in attrs["lines"]
    assert 20 in attrs["lines"]


# ── Case 3: Dynamic edge ──────────────────────────────────────────────────────

def test_dynamic_edge_added_for_unresolved():
    g = CallGraph()
    g.add_function(make_fn("api.handle"))
    cs = make_cs("api.handle", "external.lib.call", None)
    g.add_dynamic_edge(cs)

    # There should be exactly one edge from api.handle
    assert g.edge_count == 1
    # The callee node is prefixed with ?:
    callee_node = "?:external.lib.call"
    attrs = g.get_edge_attrs("api.handle", callee_node)
    assert attrs["edge_type"] == EdgeType.DYNAMIC
    assert attrs["confidence"] == 0.5


def test_none_callee_skipped_in_static():
    """add_static_edge should silently skip if callee_qualified_name is None."""
    g = CallGraph()
    cs = make_cs("a.fn", "b.fn", None)
    g.add_static_edge(cs)
    assert g.edge_count == 0


# ── Case 4: Temporal edge ─────────────────────────────────────────────────────

def test_temporal_edge_added():
    g = CallGraph()
    g.add_temporal_edge("payments.utils.validate", "billing.invoice.generate", 0.75, 15)
    assert g.edge_count == 1
    # Alphabetical ordering: billing < payments
    attrs = g.get_edge_attrs("billing.invoice.generate", "payments.utils.validate")
    assert attrs["edge_type"] == EdgeType.TEMPORAL
    assert attrs["strength"] == 0.75
    assert attrs["shared_commits"] == 15


def test_temporal_edge_not_doubled():
    g = CallGraph()
    g.add_temporal_edge("a.fn", "b.fn", 0.5, 10)
    g.add_temporal_edge("a.fn", "b.fn", 0.8, 15)  # stronger signal
    assert g.edge_count == 1
    # Strength should be upgraded to 0.8
    a_key, b_key = sorted(["a.fn", "b.fn"])
    attrs = g.get_edge_attrs(a_key, b_key)
    assert attrs["strength"] == 0.8


# ── Case 5: Fan-in / fan-out ──────────────────────────────────────────────────

def test_fan_in_counts_callers():
    g = CallGraph()
    # Two functions call validate
    g.add_static_edge(make_cs("api.handle", "utils.validate", "utils.validate"))
    g.add_static_edge(make_cs("billing.process", "utils.validate", "utils.validate"))

    assert g.fan_in("utils.validate") == 2
    assert g.fan_out("utils.validate") == 0


def test_fan_out_counts_callees():
    g = CallGraph()
    # handle calls two functions
    g.add_static_edge(make_cs("api.handle", "utils.validate", "utils.validate"))
    g.add_static_edge(make_cs("api.handle", "payments.charge", "payments.charge"))

    assert g.fan_out("api.handle") == 2
    assert g.fan_in("api.handle") == 0


# ── Case 6: Edge type counts ──────────────────────────────────────────────────

def test_edge_type_counts():
    g = CallGraph()
    g.add_static_edge(make_cs("a", "b", "b"))
    g.add_static_edge(make_cs("c", "d", "d"))
    g.add_dynamic_edge(make_cs("e", "unknown", None))
    g.add_temporal_edge("f", "g", 0.5, 5)

    counts = g.edge_type_counts()
    assert counts["STATIC_IMPORT"] == 2
    assert counts["DYNAMIC"] == 1
    assert counts["TEMPORAL"] == 1


# ── Case 7: Predecessors / successors ─────────────────────────────────────────

def test_predecessors():
    g = CallGraph()
    g.add_static_edge(make_cs("api.handle", "payments.charge", "payments.charge"))
    g.add_static_edge(make_cs("billing.run", "payments.charge", "payments.charge"))

    preds = g.predecessors("payments.charge")
    assert set(preds) == {"api.handle", "billing.run"}


def test_successors():
    g = CallGraph()
    g.add_static_edge(make_cs("api.handle", "payments.charge", "payments.charge"))
    g.add_static_edge(make_cs("api.handle", "utils.validate", "utils.validate"))

    succs = g.successors("api.handle")
    assert set(succs) == {"payments.charge", "utils.validate"}


# ── Case 8: Serialisation ─────────────────────────────────────────────────────

def test_to_dict_structure():
    g = CallGraph()
    g.add_function(make_fn("a.fn"))
    g.add_static_edge(make_cs("a.fn", "b.fn", "b.fn"))

    d = g.to_dict()
    assert "nodes" in d
    assert "edges" in d
    assert len(d["edges"]) == 1
    assert d["edges"][0]["source"] == "a.fn"
    assert d["edges"][0]["target"] == "b.fn"


# ── Case 9: build_call_graph() integration ────────────────────────────────────

def test_build_call_graph_from_resolver(tmp_path):
    """Test the factory function using mock resolver and tables."""
    from unittest.mock import MagicMock

    fn1 = make_fn("app.process")
    fn2 = make_fn("utils.validate")

    cs_resolved = make_cs("app.process", "utils.validate", "utils.validate")
    cs_dynamic = make_cs("app.process", "unknown.thing", None)

    # Mock resolver
    resolver = MagicMock()
    resolver.all_functions = {
        "app.process": fn1,
        "utils.validate": fn2,
    }

    # SymbolTable with both call sites
    table = SymbolTable(
        file=tmp_path / "app.py",
        language="python",
        functions={"app.process": fn1},
        call_sites=[cs_resolved, cs_dynamic],
    )

    graph = build_call_graph(resolver, [table], include_dynamic=True)

    assert graph.has_node("app.process")
    assert graph.has_node("utils.validate")
    assert graph.edge_count == 2  # 1 static + 1 dynamic
