"""
test_git_diff_parser.py — Tests for git diff parsing utilities.

Tests cover:
  1. Parse single @@ hunk header
  2. Multiple hunks in one diff
  3. Single-line change (count omitted)
  4. Overlap detection between function range and changed lines
  5. No overlap when diff is outside function range
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple.cli.git_diff import parse_hunk_headers, ranges_overlap, find_affected_functions
from ripple.models import FunctionDef, SymbolTable


# ── Case 1: Single hunk ──────────────────────────────────────────────────────

def test_parse_single_hunk():
    """A single @@ hunk should produce one (start, end) range."""
    diff = "@@ -10,5 +12,8 @@ def foo():\n"
    result = parse_hunk_headers(diff)
    assert result == [(12, 19)]  # start=12, count=8 → 12..19


# ── Case 2: Multiple hunks ───────────────────────────────────────────────────

def test_parse_multiple_hunks():
    """Multiple @@ lines should produce multiple ranges."""
    diff = (
        "@@ -1,3 +1,4 @@\n"
        " some context\n"
        "@@ -20,2 +21,5 @@\n"
        " more context\n"
    )
    result = parse_hunk_headers(diff)
    assert len(result) == 2
    assert result[0] == (1, 4)    # start=1, count=4
    assert result[1] == (21, 25)  # start=21, count=5


# ── Case 3: Single-line change (count omitted) ───────────────────────────────

def test_parse_single_line_change():
    """When count is omitted from the hunk header, it defaults to 1."""
    diff = "@@ -5 +7 @@\n"
    result = parse_hunk_headers(diff)
    assert result == [(7, 7)]  # start=7, count=1 → 7..7


# ── Case 4: Deletion hunk (count=0) ──────────────────────────────────────────

def test_parse_deletion_skipped():
    """A hunk with +start,0 means pure deletion — should be skipped."""
    diff = "@@ -10,3 +10,0 @@\n"
    result = parse_hunk_headers(diff)
    assert result == []


# ── Case 5: Overlap detection ─────────────────────────────────────────────────

def test_ranges_overlap_exact():
    assert ranges_overlap(10, 20, 10, 20) is True


def test_ranges_overlap_partial():
    assert ranges_overlap(10, 20, 15, 25) is True


def test_ranges_overlap_single_point():
    assert ranges_overlap(10, 20, 20, 30) is True


def test_no_overlap():
    assert ranges_overlap(10, 20, 21, 30) is False


def test_no_overlap_before():
    assert ranges_overlap(10, 20, 1, 9) is False


# ── Case 6: find_affected_functions ───────────────────────────────────────────

def test_find_affected_functions_overlap():
    """A function whose body overlaps the changed lines should be found."""
    fn = FunctionDef(
        qualified_name="mod.my_func",
        file=Path("/repo/mod.py"),
        line_start=10,
        line_end=25,
    )
    table = SymbolTable(
        file=Path("/repo/mod.py"),
        language="python",
        functions={"mod.my_func": fn},
    )

    staged_files = [Path("/repo/mod.py")]
    changed_ranges = {str(Path("/repo/mod.py").resolve()): [(15, 18)]}

    result = find_affected_functions([table], staged_files, changed_ranges)
    assert "mod.my_func" in result


def test_find_affected_functions_no_overlap():
    """A function outside the changed lines should NOT be returned."""
    fn = FunctionDef(
        qualified_name="mod.other_func",
        file=Path("/repo/mod.py"),
        line_start=50,
        line_end=60,
    )
    table = SymbolTable(
        file=Path("/repo/mod.py"),
        language="python",
        functions={"mod.other_func": fn},
    )

    staged_files = [Path("/repo/mod.py")]
    changed_ranges = {str(Path("/repo/mod.py").resolve()): [(10, 20)]}

    result = find_affected_functions([table], staged_files, changed_ranges)
    assert "mod.other_func" not in result
