"""
test_xml_parser.py — Tests for the coverage.xml (Python/Cobertura) parser.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from ripple.coverage.xml_parser import parse_coverage_xml
from ripple.coverage.models import CoverageTier


# ── XML fixture factory ───────────────────────────────────────────────────────

def _xml(classes_block: str) -> str:
    """Build a minimal valid Cobertura XML string. Prolog MUST be at col 0."""
    return (
        '<?xml version="1.0" ?>'
        '<coverage version="7.4.0" timestamp="0" lines-valid="10"'
        ' lines-covered="8" line-rate="0.8" branches-covered="0"'
        ' branches-valid="0" branch-rate="0" complexity="0">'
        "<packages><package name=\"src\" line-rate=\"0.8\" branch-rate=\"0\" complexity=\"0\">"
        "<classes>" + classes_block + "</classes>"
        "</package></packages></coverage>"
    )


ONE_METHOD = _xml(
    '<class name="processor.py" filename="src/payments/processor.py"'
    ' line-rate="0.75" branch-rate="0" complexity="0">'
    "<methods>"
    '<method name="charge_card" signature="">'
    "<lines>"
    '<line number="45" hits="3"/>'
    '<line number="46" hits="0"/>'
    '<line number="47" hits="1"/>'
    '<line number="48" hits="2"/>'
    "</lines></method></methods><lines/></class>"
)

ZERO_COVERAGE = _xml(
    '<class name="utils.py" filename="src/payments/utils.py"'
    ' line-rate="0.0" branch-rate="0" complexity="0">'
    "<methods>"
    '<method name="validate" signature="">'
    "<lines>"
    '<line number="10" hits="0"/>'
    '<line number="11" hits="0"/>'
    '<line number="12" hits="0"/>'
    "</lines></method></methods><lines/></class>"
)

FULL_COVERAGE = _xml(
    '<class name="utils.py" filename="src/utils.py"'
    ' line-rate="1.0" branch-rate="0" complexity="0">'
    "<methods>"
    '<method name="helper" signature="">'
    "<lines>"
    '<line number="5" hits="10"/>'
    '<line number="6" hits="10"/>'
    '<line number="7" hits="10"/>'
    "</lines></method></methods><lines/></class>"
)

TWO_METHODS = _xml(
    '<class name="gateway.py" filename="src/gateway.py"'
    ' line-rate="0.5" branch-rate="0" complexity="0">'
    "<methods>"
    '<method name="connect" signature="">'
    "<lines>"
    '<line number="10" hits="1"/><line number="11" hits="1"/>'
    "</lines></method>"
    '<method name="disconnect" signature="">'
    "<lines>"
    '<line number="20" hits="0"/><line number="21" hits="0"/>'
    "</lines></method>"
    "</methods><lines/></class>"
)

BACKSLASH_PATH = _xml(
    '<class name="utils.py" filename="src\\payments\\utils.py"'
    ' line-rate="0.5" branch-rate="0" complexity="0">'
    "<methods>"
    '<method name="do_thing" signature="">'
    "<lines>"
    '<line number="1" hits="1"/><line number="2" hits="0"/>'
    "</lines></method></methods><lines/></class>"
)

NO_METHODS = _xml(
    '<class name="legacy.py" filename="src/legacy.py"'
    ' line-rate="0.5" branch-rate="0" complexity="0">'
    "<lines>"
    '<line number="1" hits="1"/><line number="2" hits="0"/>'
    "</lines></class>"
)


# ── Case 1: Single method parsed correctly ────────────────────────────────────

def test_single_method_parsed(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ONE_METHOD)
    result = parse_coverage_xml(f)
    assert "src/payments/processor.py" in result
    assert "charge_card" in result["src/payments/processor.py"]


def test_line_counts_correct(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ONE_METHOD)
    info = parse_coverage_xml(f)["src/payments/processor.py"]["charge_card"]
    assert info.total_lines == 4
    assert info.covered_lines == 3  # hits > 0 on lines 45, 47, 48


def test_ratio_correct(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ONE_METHOD)
    info = parse_coverage_xml(f)["src/payments/processor.py"]["charge_card"]
    assert abs(info.ratio - 0.75) < 1e-6


def test_line_range_detected(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ONE_METHOD)
    info = parse_coverage_xml(f)["src/payments/processor.py"]["charge_card"]
    assert info.line_start == 45
    assert info.line_end == 48


# ── Case 2: Zero coverage → UNCOVERED tier ───────────────────────────────────

def test_zero_coverage_tier(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ZERO_COVERAGE)
    info = parse_coverage_xml(f)["src/payments/utils.py"]["validate"]
    assert info.tier == CoverageTier.UNCOVERED
    assert info.covered_lines == 0


# ── Case 3: Full coverage → COVERED tier ─────────────────────────────────────

def test_full_coverage_tier(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(FULL_COVERAGE)
    info = parse_coverage_xml(f)["src/utils.py"]["helper"]
    assert info.tier == CoverageTier.COVERED
    assert info.ratio == 1.0


# ── Case 4: Missing file → empty dict ────────────────────────────────────────

def test_missing_file_returns_empty(tmp_path):
    result = parse_coverage_xml(tmp_path / "no_such.xml")
    assert result == {}


# ── Case 5: Malformed XML → empty dict ───────────────────────────────────────

def test_malformed_xml_returns_empty(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text("<coverage><broken")
    result = parse_coverage_xml(f)
    assert result == {}


# ── Case 6: Backslash path normalised ────────────────────────────────────────

def test_backslash_path_normalised(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(BACKSLASH_PATH)
    result = parse_coverage_xml(f)
    # All keys should use forward slashes
    for key in result.keys():
        assert "\\" not in key


# ── Case 7: Fallback to file-level when no methods ───────────────────────────

def test_fallback_to_file_level(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(NO_METHODS)
    result = parse_coverage_xml(f)
    assert "src/legacy.py" in result
    assert "legacy" in result["src/legacy.py"]  # stem used as function name


# ── Case 8: to_dict structure ────────────────────────────────────────────────

def test_coverage_info_to_dict(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ONE_METHOD)
    info = parse_coverage_xml(f)["src/payments/processor.py"]["charge_card"]
    d = info.to_dict()
    for key in ("file", "ratio", "tier", "covered_lines", "total_lines"):
        assert key in d, f"Missing key: {key}"


# ── Case 9: Gap property ─────────────────────────────────────────────────────

def test_coverage_gap_is_complement(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(ONE_METHOD)
    info = parse_coverage_xml(f)["src/payments/processor.py"]["charge_card"]
    assert abs(info.gap - (1.0 - info.ratio)) < 1e-9


# ── Case 10: Two methods in one file ─────────────────────────────────────────

def test_multiple_methods_in_file(tmp_path):
    f = tmp_path / "coverage.xml"
    f.write_text(TWO_METHODS)
    fns = parse_coverage_xml(f)["src/gateway.py"]
    assert "connect" in fns
    assert "disconnect" in fns
    assert fns["connect"].tier == CoverageTier.COVERED
    assert fns["disconnect"].tier == CoverageTier.UNCOVERED
