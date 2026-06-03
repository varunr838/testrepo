"""
test_safety_net.py — Tests for the test stub generator.
"""

from __future__ import annotations

from pathlib import Path

from ripple.models import FunctionDef
from ripple.coverage.models import CoverageTier
from ripple.graph.traversal import AffectedNode
from ripple.risk.scorer import RiskScore, RiskTier
from ripple.risk.keywords import KeywordTier
from ripple.risk.safety_net import generate_test_stub, generate_safety_net_report, SafetyNetReport


def make_fn(name="payments.processor.charge_card", params=("amount", "card_token"),
            file="src/payments/processor.py", class_name="PaymentProcessor"):
    return FunctionDef(
        qualified_name=name,
        file=Path(file),
        line_start=45,
        line_end=60,
        params=list(params),
        is_method=True,
        class_name=class_name,
    )


def make_risk(name="payments.processor.charge_card", depth=1, fan_in=8,
              tier=RiskTier.CRITICAL, cov_tier=CoverageTier.UNCOVERED,
              score=0.75):
    node = AffectedNode(
        qualified_name=name, depth=depth, fan_in=fan_in,
        paths=[[name]], edge_types=set(),
    )
    return RiskScore(
        node=node, score=score, tier=tier,
        fan_in_score=0.10, coverage_gap=0.40,
        temporal_score=0.10, criticality_score=0.15,
        depth_factor=1.0, coverage_tier=cov_tier,
        keyword_tier=KeywordTier.CRITICAL,
        matched_keywords=["charge"],
        explanation=["Critical keyword: charge", "Coverage: UNCOVERED"],
    )


# ── Case 1: Stub is valid Python ─────────────────────────────────────────────

def test_stub_is_string():
    stub = generate_test_stub(make_fn(), make_risk())
    assert isinstance(stub, str)
    assert len(stub) > 0


def test_stub_contains_def():
    stub = generate_test_stub(make_fn(), make_risk())
    assert "def test_" in stub


def test_stub_contains_function_name():
    stub = generate_test_stub(make_fn(), make_risk())
    assert "charge_card" in stub


# ── Case 2: Params are in the stub ───────────────────────────────────────────

def test_stub_contains_params():
    stub = generate_test_stub(make_fn(params=("amount", "card_token")), make_risk())
    assert "amount" in stub
    assert "card_token" in stub


# ── Case 3: Async function produces async stub ───────────────────────────────

def test_async_stub():
    fn = FunctionDef(
        qualified_name="payments.gateway.async_charge",
        file=Path("src/gateway.py"),
        line_start=10, line_end=20,
        params=["amount"], is_async=True,
    )
    stub = generate_test_stub(fn, make_risk(name="payments.gateway.async_charge"))
    assert "async def test_" in stub
    assert "await" in stub


# ── Case 4: Report filters correctly ─────────────────────────────────────────

def test_report_includes_critical_uncovered():
    risks = [make_risk(tier=RiskTier.CRITICAL, cov_tier=CoverageTier.UNCOVERED)]
    fn_lookup = {"payments.processor.charge_card": make_fn()}
    report = generate_safety_net_report(risks, fn_lookup)
    assert report.total_stubs == 1


def test_report_excludes_low_risk():
    node = AffectedNode(
        qualified_name="math.helpers.add",
        depth=1, fan_in=1, paths=[], edge_types=set(),
    )
    low_risk = RiskScore(
        node=node, score=0.10, tier=RiskTier.LOW,
        fan_in_score=0.01, coverage_gap=0.0,
        temporal_score=0.0, criticality_score=0.0,
        depth_factor=1.0, coverage_tier=CoverageTier.COVERED,
        keyword_tier=KeywordTier.NONE,
        matched_keywords=[], explanation=[],
    )
    report = generate_safety_net_report([low_risk], {})
    assert report.total_stubs == 0


# ── Case 5: to_file_content produces importable file ─────────────────────────

def test_file_content_has_imports():
    risks = [make_risk()]
    fn_lookup = {"payments.processor.charge_card": make_fn()}
    report = generate_safety_net_report(risks, fn_lookup)
    content = report.to_file_content()
    assert "import pytest" in content
    assert "def test_" in content
