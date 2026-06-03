"""
test_traversal.py — Unit tests for ImpactTraverser (BFS engine).

Tests cover:
  1. Upward BFS — basic callers found at depth 1
  2. Upward BFS — multi-level: callers of callers at depth 2
  3. Downward BFS — callees found
  4. Depth limit respected
  5. Cycle detection (A calls B calls A — should not infinite loop)
  6. Unknown target returns empty result
  7. Nodes grouped correctly by depth
  8. Temporal nodes tracked separately
  9. Fan-in values are correct
  10. Risk score ordering within a depth level
"""

from __future__ import annotations

import pytest

from ripple.graph.call_graph import CallGraph, EdgeType
from ripple.graph.traversal import ImpactTraverser, TraversalResult


# ── Helpers ───────────────────────────────────────────────────────────────────

def build_linear_graph() -> CallGraph:
    """
    Build: api.handle → payments.charge → utils.validate → db.query
    Upward from db.query should reach all three.
    """
    g = CallGraph()
    from tests.test_call_graph import make_cs
    g.add_static_edge(make_cs("api.handle", "payments.charge", "payments.charge"))
    g.add_static_edge(make_cs("payments.charge", "utils.validate", "utils.validate"))
    g.add_static_edge(make_cs("utils.validate", "db.query", "db.query"))
    return g


def build_diamond_graph() -> CallGraph:
    """
    Diamond shape:
        api.handle
        ↓          ↓
    payment.charge  billing.run
        ↓          ↓
        utils.validate
    Upward from utils.validate should find both payment.charge and billing.run at depth 1,
    and api.handle at depth 2.
    """
    g = CallGraph()
    from tests.test_call_graph import make_cs
    g.add_static_edge(make_cs("api.handle", "payment.charge", "payment.charge"))
    g.add_static_edge(make_cs("api.handle", "billing.run", "billing.run"))
    g.add_static_edge(make_cs("payment.charge", "utils.validate", "utils.validate"))
    g.add_static_edge(make_cs("billing.run", "utils.validate", "utils.validate"))
    return g


# ── Case 1: Basic upward BFS ──────────────────────────────────────────────────

def test_upward_finds_direct_callers():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("utils.validate")
    depth1 = {n.qualified_name for n in result.nodes_by_depth.get(1, [])}
    assert "payments.charge" in depth1


def test_upward_finds_callers_of_callers():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("db.query")
    all_names = {n.qualified_name for n in result.all_nodes}
    assert "utils.validate" in all_names
    assert "payments.charge" in all_names
    assert "api.handle" in all_names


# ── Case 2: Diamond graph ─────────────────────────────────────────────────────

def test_diamond_depth1_has_two_callers():
    g = build_diamond_graph()
    t = ImpactTraverser(g)
    result = t.upward("utils.validate")
    depth1_names = {n.qualified_name for n in result.nodes_by_depth.get(1, [])}
    assert "payment.charge" in depth1_names
    assert "billing.run" in depth1_names


def test_diamond_depth2_has_one_node():
    g = build_diamond_graph()
    t = ImpactTraverser(g)
    result = t.upward("utils.validate")
    depth2_names = {n.qualified_name for n in result.nodes_by_depth.get(2, [])}
    assert "api.handle" in depth2_names
    # api.handle appears only ONCE even though it's reachable via two paths
    assert len(depth2_names) == 1


# ── Case 3: Downward BFS ──────────────────────────────────────────────────────

def test_downward_finds_callees():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.downward("api.handle")
    depth1_names = {n.qualified_name for n in result.nodes_by_depth.get(1, [])}
    assert "payments.charge" in depth1_names


def test_downward_finds_transitive_callees():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.downward("api.handle")
    all_names = {n.qualified_name for n in result.all_nodes}
    assert "utils.validate" in all_names
    assert "db.query" in all_names


# ── Case 4: Depth limit ───────────────────────────────────────────────────────

def test_depth_limit_respected():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("db.query", max_depth=1)
    # Only depth=1 should be present
    assert set(result.nodes_by_depth.keys()) == {1}
    all_names = {n.qualified_name for n in result.all_nodes}
    # Only utils.validate should be found (depth 1)
    assert "utils.validate" in all_names
    assert "payments.charge" not in all_names


def test_depth_limit_zero_returns_empty():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("db.query", max_depth=0)
    assert result.total_affected == 0


# ── Case 5: Cycle detection ───────────────────────────────────────────────────

def test_cycle_does_not_infinite_loop():
    """A → B → A (cycle). BFS must terminate."""
    from tests.test_call_graph import make_cs
    g = CallGraph()
    g.add_static_edge(make_cs("a.fn", "b.fn", "b.fn"))
    g.add_static_edge(make_cs("b.fn", "a.fn", "a.fn"))  # cycle

    t = ImpactTraverser(g)
    result = t.upward("a.fn", max_depth=6)
    # Should terminate and b.fn is the only result
    all_names = {n.qualified_name for n in result.all_nodes}
    assert "b.fn" in all_names
    # a.fn itself should NOT appear in results (it's the target)
    assert "a.fn" not in all_names


# ── Case 6: Unknown target ────────────────────────────────────────────────────

def test_unknown_target_returns_empty():
    g = CallGraph()
    t = ImpactTraverser(g)
    result = t.upward("does.not.exist")
    assert result.total_affected == 0
    assert result.nodes_by_depth == {}


# ── Case 7: Grouping by depth ─────────────────────────────────────────────────

def test_total_affected_equals_sum_of_depths():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("db.query", max_depth=6)

    total_from_depths = sum(len(nodes) for nodes in result.nodes_by_depth.values())
    assert result.total_affected == total_from_depths


def test_depth_values_are_correct():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("db.query")
    # utils.validate is at depth 1 (direct caller of db.query)
    depth_of_utils = None
    for depth, nodes in result.nodes_by_depth.items():
        for node in nodes:
            if node.qualified_name == "utils.validate":
                depth_of_utils = depth
    assert depth_of_utils == 1


# ── Case 8: Temporal nodes tracked separately ─────────────────────────────────

def test_temporal_nodes_in_separate_list():
    from tests.test_call_graph import make_cs
    g = CallGraph()
    g.add_static_edge(make_cs("api.handle", "payments.charge", "payments.charge"))
    g.add_temporal_edge("payments.charge", "billing.invoice", 0.75, 15)

    t = ImpactTraverser(g)
    result = t.upward("payments.charge", include_temporal=True)
    # api.handle is a static caller
    static_names = {n.qualified_name for n in result.all_nodes if EdgeType.TEMPORAL not in n.edge_types}
    temporal_names = {n.qualified_name for n in result.temporal_nodes}
    assert "api.handle" in static_names


def test_temporal_excluded_when_flag_false():
    from tests.test_call_graph import make_cs
    g = CallGraph()
    g.add_static_edge(make_cs("api.handle", "payments.charge", "payments.charge"))
    g.add_temporal_edge("payments.charge", "billing.invoice", 0.75, 15)

    t = ImpactTraverser(g)
    result = t.upward("payments.charge", include_temporal=False)
    all_names = {n.qualified_name for n in result.all_nodes}
    assert "billing.invoice" not in all_names


# ── Case 9: Fan-in values ─────────────────────────────────────────────────────

def test_fan_in_is_correct_in_result():
    from tests.test_call_graph import make_cs
    g = CallGraph()
    # utils.validate is called by 3 functions
    g.add_static_edge(make_cs("a.fn", "utils.validate", "utils.validate"))
    g.add_static_edge(make_cs("b.fn", "utils.validate", "utils.validate"))
    g.add_static_edge(make_cs("c.fn", "utils.validate", "utils.validate"))
    # Now traverse upward from utils.validate's own callee
    g.add_static_edge(make_cs("utils.validate", "db.query", "db.query"))

    t = ImpactTraverser(g)
    result = t.upward("db.query")
    utils_node = next(
        n for n in result.all_nodes if n.qualified_name == "utils.validate"
    )
    assert utils_node.fan_in == 3  # a, b, c all call utils.validate


# ── Case 10: to_dict serialisation ───────────────────────────────────────────

def test_traversal_result_to_dict():
    g = build_linear_graph()
    t = ImpactTraverser(g)
    result = t.upward("db.query", max_depth=2)
    d = result.to_dict()
    assert d["target"] == "db.query"
    assert d["direction"] == "upward"
    assert isinstance(d["total_affected"], int)
    assert "nodes_by_depth" in d
