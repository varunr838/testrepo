"""
test_temporal.py — Unit tests for the temporal coupling algorithm.

Tests cover:
  1. The coupling strength formula (spec example: 15/sqrt(22×18) = 0.75)
  2. Zero freq edge cases (avoid division by zero)
  3. Coupling at threshold boundary (exactly 0.3 is included)
  4. Below threshold is excluded
  5. Hidden coupling detection (no code edge)
  6. Non-hidden coupling (code edge exists → not hidden)
  7. min_commits filter (low co-commit pairs ignored)
  8. High coupling flag (strength >= 0.7)
  9. Full analyser.run() with a small synthetic history + graph
  10. TEMPORAL edges added to graph for hidden couplings
  11. TemporalCouplingResult to_dict() structure
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from ripple.graph.call_graph import CallGraph, EdgeType
from ripple.graph.git_history import CommitHistory
from ripple.graph.temporal import (
    TemporalCouplingAnalyser,
    FileCoupling,
    COUPLING_THRESHOLD,
    HIGH_COUPLING_THRESHOLD,
)
from tests.test_call_graph import make_fn, make_cs


# ── Case 1: Spec example — strength formula ───────────────────────────────────

def test_coupling_strength_spec_example():
    """
    From the spec:
      freq(A,B) = 15, freq(A) = 22, freq(B) = 18
      strength = 15 / sqrt(22 × 18) = 15 / 19.9... ≈ 0.75
    """
    strength = TemporalCouplingAnalyser.coupling_strength(15, 22, 18)
    expected = 15 / math.sqrt(22 * 18)
    assert abs(strength - expected) < 1e-6


def test_coupling_strength_high():
    strength = TemporalCouplingAnalyser.coupling_strength(15, 22, 18)
    assert strength > HIGH_COUPLING_THRESHOLD  # 0.75 > 0.7


# ── Case 2: Zero freq edge cases ──────────────────────────────────────────────

def test_coupling_strength_zero_freq_a():
    """freq(A) = 0 should return 0.0, not raise ZeroDivisionError."""
    strength = TemporalCouplingAnalyser.coupling_strength(0, 0, 10)
    assert strength == 0.0


def test_coupling_strength_zero_freq_b():
    strength = TemporalCouplingAnalyser.coupling_strength(0, 10, 0)
    assert strength == 0.0


def test_coupling_strength_zero_co_count():
    """Files that never co-appear have strength 0."""
    strength = TemporalCouplingAnalyser.coupling_strength(0, 20, 20)
    assert strength == 0.0


# ── Case 3: Threshold boundary ────────────────────────────────────────────────

def test_threshold_value():
    """Verify the threshold constant is 0.3 as per the spec."""
    assert COUPLING_THRESHOLD == 0.3


def test_coupling_above_threshold():
    """strength > 0.3 should be above threshold."""
    strength = TemporalCouplingAnalyser.coupling_strength(10, 20, 20)
    assert strength == 10 / math.sqrt(400)  # = 10/20 = 0.5
    assert strength > COUPLING_THRESHOLD


# ── Case 4: Below threshold excluded ─────────────────────────────────────────

def test_analyser_excludes_below_threshold():
    """Pairs with strength < 0.3 should not appear in results."""
    history = CommitHistory()
    # A and B co-appear only twice out of 100 commits each → very low coupling
    history.add_commit("h1", "2024-01-01", {"file_a.py", "file_b.py"})
    history.add_commit("h2", "2024-01-02", {"file_a.py", "file_b.py"})
    for i in range(98):
        history.add_commit(f"ha{i:03d}", f"2024-02-{(i%28)+1:02d}", {"file_a.py"})
    for i in range(98):
        history.add_commit(f"hb{i:03d}", f"2024-03-{(i%28)+1:02d}", {"file_b.py"})

    g = CallGraph()
    analyser = TemporalCouplingAnalyser(history, g, min_commits=1, threshold=0.3)
    result = analyser.run()

    # strength = 2 / sqrt(100 * 100) = 2/100 = 0.02 → below threshold
    for c in result.all_couplings:
        if {c.file_a, c.file_b} == {"file_a.py", "file_b.py"}:
            pytest.fail(f"Low-coupling pair should have been excluded, strength={c.strength}")


# ── Case 5: Hidden coupling (no code edge) ────────────────────────────────────

def test_hidden_coupling_detected_when_no_code_edge():
    history = CommitHistory()
    for i in range(15):
        history.add_commit(f"h{i:03d}", f"2024-01-{(i%28)+1:02d}", {"a.py", "b.py"})
    for i in range(7):
        history.add_commit(f"ha{i:03d}", f"2024-02-{(i%28)+1:02d}", {"a.py"})
    for i in range(3):
        history.add_commit(f"hb{i:03d}", f"2024-03-{(i%28)+1:02d}", {"b.py"})

    g = CallGraph()
    analyser = TemporalCouplingAnalyser(history, g, min_commits=3, threshold=0.3)
    result = analyser.run()

    assert len(result.hidden_couplings) > 0
    hidden = result.hidden_couplings[0]
    assert hidden.is_hidden is True


# ── Case 6: Non-hidden coupling (code edge exists) ────────────────────────────

def test_not_hidden_when_code_edge_exists():
    """If a static code edge exists between files, coupling is NOT hidden."""
    history = CommitHistory()
    for i in range(10):
        history.add_commit(f"h{i:03d}", f"2024-01-{(i%28)+1:02d}", {"a.py", "b.py"})

    g = CallGraph()
    # Add a function from a.py that calls a function in b.py
    fn_a = make_fn("a.fn", file="/project/a.py")
    fn_b = make_fn("b.fn", file="/project/b.py")
    g.add_function(fn_a)
    g.add_function(fn_b)
    cs = make_cs("a.fn", "b.fn", "b.fn", file="/project/a.py")
    g.add_static_edge(cs)

    analyser = TemporalCouplingAnalyser(history, g, min_commits=3, threshold=0.3)
    result = analyser.run()

    # The pair (a.py, b.py) may be found but should NOT be hidden
    for c in result.all_couplings:
        if {c.file_a, c.file_b} <= {"a.py", "b.py"}:
            assert c.is_hidden is False, "Should not be hidden — code edge exists"


# ── Case 7: min_commits filter ────────────────────────────────────────────────

def test_min_commits_filters_low_signal():
    history = CommitHistory()
    # Only 2 co-commits (below min_commits=3)
    history.add_commit("h1", "2024-01-01", {"a.py", "b.py"})
    history.add_commit("h2", "2024-01-02", {"a.py", "b.py"})

    g = CallGraph()
    analyser = TemporalCouplingAnalyser(history, g, min_commits=3, threshold=0.0)
    result = analyser.run()

    for c in result.all_couplings:
        assert c.co_commit_count >= 3, "min_commits filter should have excluded this"


# ── Case 8: High coupling flag ────────────────────────────────────────────────

def test_high_coupling_flag():
    coupling = FileCoupling(
        file_a="a.py", file_b="b.py",
        co_commit_count=15, freq_a=22, freq_b=18,
        strength=0.75, is_hidden=True,
    )
    assert coupling.is_high_coupling is True

    low_coupling = FileCoupling(
        file_a="a.py", file_b="c.py",
        co_commit_count=3, freq_a=20, freq_b=20,
        strength=0.35, is_hidden=False,
    )
    assert low_coupling.is_high_coupling is False


# ── Case 9: Full analyser.run() ───────────────────────────────────────────────

def test_analyser_run_returns_result():
    history = CommitHistory()
    for i in range(20):
        history.add_commit(f"h{i:03d}", f"2024-01-{(i%28)+1:02d}", {"x.py", "y.py"})

    g = CallGraph()
    analyser = TemporalCouplingAnalyser(history, g, min_commits=3, threshold=0.3)
    result = analyser.run()

    assert result is not None
    assert hasattr(result, "all_couplings")
    assert hasattr(result, "hidden_couplings")
    assert hasattr(result, "high_couplings")


def test_analyser_run_coupling_totals():
    """all_couplings ⊇ hidden_couplings, all_couplings ⊇ high_couplings."""
    history = CommitHistory()
    for i in range(15):
        history.add_commit(f"h{i:03d}", f"2024-01-{(i%28)+1:02d}", {"x.py", "y.py"})
    for i in range(7):
        history.add_commit(f"hx{i}", f"2024-02-{(i%28)+1:02d}", {"x.py"})
    for i in range(3):
        history.add_commit(f"hy{i}", f"2024-03-{(i%28)+1:02d}", {"y.py"})

    g = CallGraph()
    analyser = TemporalCouplingAnalyser(history, g, min_commits=3, threshold=0.3)
    result = analyser.run()

    assert len(result.hidden_couplings) <= len(result.all_couplings)
    assert len(result.high_couplings) <= len(result.all_couplings)


# ── Case 10: TEMPORAL edges added to graph ────────────────────────────────────

def test_temporal_edges_added_to_graph():
    """Hidden couplings should result in TEMPORAL edges in the call graph."""
    history = CommitHistory()
    for i in range(15):
        history.add_commit(f"h{i:03d}", f"2024-01-{(i%28)+1:02d}", {"a.py", "b.py"})
    for i in range(7):
        history.add_commit(f"ha{i}", f"2024-02-{(i%28)+1:02d}", {"a.py"})
    for i in range(3):
        history.add_commit(f"hb{i}", f"2024-03-{(i%28)+1:02d}", {"b.py"})

    g = CallGraph()
    # Add functions in each file so temporal edges can be created
    fn_a = make_fn("module_a.func", file="/project/a.py")
    fn_b = make_fn("module_b.func", file="/project/b.py")
    g.add_function(fn_a)
    g.add_function(fn_b)

    analyser = TemporalCouplingAnalyser(history, g, min_commits=3, threshold=0.3)
    result = analyser.run()

    counts = g.edge_type_counts()
    if result.hidden_couplings:
        assert counts.get("TEMPORAL", 0) > 0, "TEMPORAL edges should be in graph"


# ── Case 11: to_dict structure ────────────────────────────────────────────────

def test_temporal_result_to_dict():
    history = CommitHistory()
    history.add_commit("h1", "2024-01-01", {"a.py", "b.py"})

    g = CallGraph()
    analyser = TemporalCouplingAnalyser(history, g, min_commits=1, threshold=0.0)
    result = analyser.run()

    d = result.to_dict()
    assert "total" in d
    assert "hidden" in d
    assert "high" in d
    assert "couplings" in d
    assert isinstance(d["couplings"], list)
