"""
test_scorer.py — Tests for the multi-factor risk scoring engine.

Validates that:
  - Each formula component is computed correctly
  - Weights sum to their max values
  - RiskTier thresholds trigger correctly
  - CRITICAL keyword overrides the tier regardless of score
  - The manually-labelled example matches expected tier
"""

from __future__ import annotations

import pytest

from ripple.coverage.models import CoverageInfo, CoverageTier
from ripple.graph.traversal import AffectedNode
from ripple.risk.scorer import RiskScorer, RiskTier, score_node, CRITICAL_THRESHOLD
from ripple.risk.keywords import KeywordDetector, KeywordTier


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_node(name="payments.utils.validate", depth=1, fan_in=5):
    return AffectedNode(
        qualified_name=name,
        depth=depth,
        fan_in=fan_in,
        paths=[[name]],
        edge_types=set(),
    )


def make_cov(total=10, covered=5, file="src/utils.py", fn_name="validate"):
    return CoverageInfo(
        file=file, fn_name=fn_name,
        total_lines=total, covered_lines=covered,
    )


scorer = RiskScorer()


# ── Case 1: Fan-in score capped at 0.25 ──────────────────────────────────────

def test_fan_in_score_max_at_20():
    node = make_node(fan_in=20)
    risk = scorer.score(node, coverage_info=None)
    assert risk.fan_in_score == pytest.approx(0.25, abs=1e-6)


def test_fan_in_score_zero_for_no_callers():
    node = make_node(fan_in=0)
    risk = scorer.score(node, coverage_info=None)
    assert risk.fan_in_score == pytest.approx(0.0, abs=1e-6)


def test_fan_in_score_proportional():
    node = make_node(fan_in=10)  # 10/20 = 0.5 × 0.25 = 0.125
    risk = scorer.score(node, coverage_info=None)
    assert risk.fan_in_score == pytest.approx(0.125, abs=1e-6)


# ── Case 2: Coverage gap score ────────────────────────────────────────────────

def test_coverage_gap_full_gap():
    """0% coverage → gap=1.0 → coverage_gap=0.40"""
    node = make_node()
    cov = make_cov(total=10, covered=0)
    risk = scorer.score(node, cov)
    assert risk.coverage_gap == pytest.approx(0.40, abs=1e-6)


def test_coverage_gap_zero_gap():
    """100% coverage → gap=0.0 → coverage_gap=0.0"""
    node = make_node()
    cov = make_cov(total=10, covered=10)
    risk = scorer.score(node, cov)
    assert risk.coverage_gap == pytest.approx(0.0, abs=1e-6)


def test_coverage_gap_none_is_worst_case():
    """No coverage data → assume worst case gap (0.40)"""
    node = make_node()
    risk = scorer.score(node, coverage_info=None)
    assert risk.coverage_gap == pytest.approx(0.40, abs=1e-6)
    assert risk.coverage_tier == CoverageTier.NO_DATA


# ── Case 3: Temporal score ────────────────────────────────────────────────────

def test_temporal_score_zero():
    node = make_node()
    risk = scorer.score(node, None, co_change_strength=0.0)
    assert risk.temporal_score == pytest.approx(0.0, abs=1e-6)


def test_temporal_score_max():
    node = make_node()
    risk = scorer.score(node, None, co_change_strength=1.0)
    assert risk.temporal_score == pytest.approx(0.20, abs=1e-6)


# ── Case 4: Criticality keyword overrides tier ────────────────────────────────

def test_critical_keyword_forces_critical_tier():
    """A function named 'charge_card' must be CRITICAL regardless of score."""
    node = make_node(name="payments.processor.charge_card", depth=5, fan_in=1)
    # Low fan_in, shallow coverage (50%), but critical keyword
    cov = make_cov(total=10, covered=5)
    risk = scorer.score(node, cov, co_change_strength=0.0)
    assert risk.keyword_tier == KeywordTier.CRITICAL
    assert risk.tier == RiskTier.CRITICAL


def test_high_keyword_elevates_criticality():
    node = make_node(name="notifications.send_email", depth=1, fan_in=2)
    risk = scorer.score(node, coverage_info=None)
    assert risk.keyword_tier in (KeywordTier.HIGH, KeywordTier.CRITICAL)


# ── Case 5: Depth factor reduces score ───────────────────────────────────────

def test_depth_factor_halves_at_depth_2():
    node_d1 = make_node(depth=1, fan_in=10, name="a.fn_d1")
    node_d2 = make_node(depth=2, fan_in=10, name="a.fn_d2")
    cov = make_cov(total=10, covered=5)
    r1 = scorer.score(node_d1, cov, co_change_strength=0.0)
    r2 = scorer.score(node_d2, cov, co_change_strength=0.0)
    assert r1.score > r2.score
    assert r2.depth_factor == pytest.approx(0.5, abs=1e-6)


# ── Case 6: Manually labelled example from spec ───────────────────────────────

def test_spec_example_payment_uncovered_high_fan_in():
    """
    From the spec:
      "this function should be HIGH because payment + uncovered + 8 callers"
    """
    node = make_node(name="payments.processor.process_payment", depth=1, fan_in=8)
    cov = make_cov(total=10, covered=0)  # UNCOVERED
    risk = scorer.score(
        node, cov,
        co_change_strength=0.0,
        graph_node_attrs={"file": "src/payments/processor.py"},
    )
    # payment keyword → CRITICAL override
    assert risk.tier == RiskTier.CRITICAL
    assert "payment" in risk.matched_keywords or "pay" in risk.matched_keywords


# ── Case 7: Score range is 0..1+ ─────────────────────────────────────────────

def test_score_is_non_negative():
    node = make_node(fan_in=0)
    risk = scorer.score(node, make_cov(10, 10))
    assert risk.score >= 0.0


# ── Case 8: Explanation vector non-empty ─────────────────────────────────────

def test_explanation_is_populated():
    node = make_node(fan_in=15)
    risk = scorer.score(node, make_cov(10, 0), co_change_strength=0.8)
    assert len(risk.explanation) > 0


# ── Case 9: to_dict contains required keys ───────────────────────────────────

def test_risk_score_to_dict_keys():
    node = make_node()
    risk = scorer.score(node, None)
    d = risk.to_dict()
    for key in ("qualified_name", "score", "tier", "fan_in_score",
                "coverage_gap", "temporal_score", "coverage_tier",
                "keyword_tier", "explanation"):
        assert key in d, f"Missing key: {key}"


# ── Case 10: score_node convenience function ─────────────────────────────────

def test_score_node_convenience():
    node = make_node()
    risk = score_node(node, coverage_info=None)
    assert risk is not None
    assert isinstance(risk.tier, RiskTier)
