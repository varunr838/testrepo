"""
test_lcov_parser.py — Tests for the LCOV coverage format parser.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from ripple.coverage.lcov_parser import parse_lcov, _split_records, _parse_record
from ripple.coverage.models import CoverageTier


# ── Sample LCOV data ──────────────────────────────────────────────────────────

ONE_FILE_LCOV = (
    "TN:\n"
    "SF:src/payments/gateway.js\n"
    "FN:10,chargeCard\n"
    "FN:25,validateAmount\n"
    "FNDA:5,chargeCard\n"
    "FNDA:0,validateAmount\n"
    "FNF:2\n"
    "FNH:1\n"
    "DA:10,1\n"
    "DA:11,1\n"
    "DA:12,3\n"
    "DA:25,0\n"
    "DA:26,0\n"
    "DA:27,0\n"
    "LF:6\n"
    "LH:3\n"
    "end_of_record\n"
)

TWO_FILE_LCOV = (
    "SF:src/a.js\n"
    "FN:1,funcA\n"
    "FNDA:2,funcA\n"
    "DA:1,2\n"
    "DA:2,2\n"
    "end_of_record\n"
    "SF:src/b.js\n"
    "FN:1,funcB\n"
    "FNDA:0,funcB\n"
    "DA:1,0\n"
    "DA:2,0\n"
    "end_of_record\n"
)

NO_FUNCTION_LCOV = (
    "SF:src/simple.js\n"
    "DA:1,1\n"
    "DA:2,1\n"
    "DA:3,0\n"
    "end_of_record\n"
)


# ── Case 1: Single file parsed ────────────────────────────────────────────────

def test_single_file_parsed(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    result = parse_lcov(f)
    assert "src/payments/gateway.js" in result


def test_two_functions_in_file(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    fns = parse_lcov(f)["src/payments/gateway.js"]
    assert "chargeCard" in fns
    assert "validateAmount" in fns


# ── Case 2: Covered vs uncovered functions ────────────────────────────────────

def test_charge_card_covered(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    info = parse_lcov(f)["src/payments/gateway.js"]["chargeCard"]
    assert info.covered_lines > 0
    assert info.tier in (CoverageTier.COVERED, CoverageTier.PARTIAL)


def test_validate_amount_uncovered(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    info = parse_lcov(f)["src/payments/gateway.js"]["validateAmount"]
    assert info.covered_lines == 0
    assert info.tier == CoverageTier.UNCOVERED


# ── Case 3: Two file records ──────────────────────────────────────────────────

def test_two_files_parsed(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(TWO_FILE_LCOV)
    result = parse_lcov(f)
    assert "src/a.js" in result
    assert "src/b.js" in result


def test_second_file_uncovered(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(TWO_FILE_LCOV)
    info = parse_lcov(f)["src/b.js"]["funcB"]
    assert info.tier == CoverageTier.UNCOVERED


# ── Case 4: No FN: lines → file-level fallback ───────────────────────────────

def test_no_function_lines_fallback(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(NO_FUNCTION_LCOV)
    result = parse_lcov(f)
    assert "src/simple.js" in result
    # Should have at least one entry using the file stem
    assert len(result["src/simple.js"]) > 0


# ── Case 5: Missing file → empty dict ────────────────────────────────────────

def test_missing_file_returns_empty(tmp_path):
    result = parse_lcov(tmp_path / "no_such.info")
    assert result == {}


# ── Case 6: _split_records splits correctly ───────────────────────────────────

def test_split_records_count():
    records = _split_records(TWO_FILE_LCOV)
    assert len(records) == 2


# ── Case 7: _parse_record returns correct file path ──────────────────────────

def test_parse_record_file_path():
    record_text = "SF:src/payments/gateway.js\nFN:10,chargeCard\nDA:10,1\nDA:11,0"
    file_path, _ = _parse_record(record_text)
    assert file_path == "src/payments/gateway.js"


# ── Case 8: Line range assigned correctly ────────────────────────────────────

def test_line_range_assigned(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    info = parse_lcov(f)["src/payments/gateway.js"]["chargeCard"]
    # chargeCard starts at line 10, so line_start should be 10
    assert info.line_start == 10


# ── Case 9: Ratio property correct ───────────────────────────────────────────

def test_ratio_is_between_0_and_1(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    for fns in parse_lcov(f).values():
        for info in fns.values():
            assert 0.0 <= info.ratio <= 1.0


# ── Case 10: to_dict contains required keys ───────────────────────────────────

def test_to_dict_structure(tmp_path):
    f = tmp_path / "lcov.info"
    f.write_text(ONE_FILE_LCOV)
    info = parse_lcov(f)["src/payments/gateway.js"]["chargeCard"]
    d = info.to_dict()
    for key in ("file", "fn_name", "total_lines", "covered_lines", "ratio", "tier"):
        assert key in d, f"Missing key: {key}"
