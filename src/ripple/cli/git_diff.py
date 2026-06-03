"""
git_diff.py — Parse git staged diffs to discover changed functions.

Used by `ripple analyze --staged` to auto-detect which functions were
modified in the current git staging area, then run impact analysis on all
of them in a single pass.

Pipeline:
  1. `get_staged_files()`   → list of changed file paths
  2. `get_changed_line_ranges()` → per-file list of (start, end) line ranges
  3. `find_affected_functions()` → qualified names of functions whose bodies
                                   overlap the changed lines
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

from ripple.models import SymbolTable

logger = logging.getLogger(__name__)

# Regex for unified diff hunk header: @@ -old_start[,old_count] +new_start[,new_count] @@
_HUNK_RE = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def get_staged_files(repo_root: Path) -> list[Path]:
    """
    Return paths of staged files (Added, Copied, Modified) relative to repo root.

    Runs: git diff --cached --name-only --diff-filter=ACM
    """
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except FileNotFoundError:
        logger.error("git executable not found")
        return []
    except subprocess.TimeoutExpired:
        logger.error("git diff timed out")
        return []

    if result.returncode != 0:
        logger.warning("git diff failed (rc=%d): %s", result.returncode, result.stderr.strip())
        return []

    files: list[Path] = []
    for line in result.stdout.strip().splitlines():
        line = line.strip()
        if line:
            files.append(repo_root / line)
    return files


def get_changed_line_ranges(repo_root: Path, file: Path) -> list[tuple[int, int]]:
    """
    Parse the unified diff for *file* to extract changed line ranges on the new side.

    Runs: git diff --cached -U0 <relative_file>

    Returns a list of (start_line, end_line) tuples (1-indexed, inclusive).
    """
    try:
        relative = file.relative_to(repo_root)
    except ValueError:
        relative = file

    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "-U0", str(relative)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except FileNotFoundError:
        logger.error("git executable not found")
        return []
    except subprocess.TimeoutExpired:
        logger.error("git diff timed out")
        return []

    if result.returncode != 0:
        logger.warning("git diff for %s failed (rc=%d)", file, result.returncode)
        return []

    return parse_hunk_headers(result.stdout)


def parse_hunk_headers(diff_output: str) -> list[tuple[int, int]]:
    """
    Extract (start, end) line ranges from unified diff hunk headers.

    Hunk format: @@ -old_start[,old_count] +new_start[,new_count] @@
    - If count is omitted, it defaults to 1.
    - A count of 0 means a deletion (no new lines), which we skip.
    """
    ranges: list[tuple[int, int]] = []
    for match in _HUNK_RE.finditer(diff_output):
        start = int(match.group(1))
        count_str = match.group(2)
        count = int(count_str) if count_str is not None else 1

        if count == 0:
            # Pure deletion — no new lines to map
            continue

        end = start + count - 1
        ranges.append((start, end))

    return ranges


def ranges_overlap(
    fn_start: int, fn_end: int,
    change_start: int, change_end: int,
) -> bool:
    """Return True if the function body [fn_start, fn_end] overlaps [change_start, change_end]."""
    return fn_start <= change_end and change_start <= fn_end


def find_affected_functions(
    symbol_tables: list[SymbolTable],
    staged_files: list[Path],
    changed_ranges: dict[str, list[tuple[int, int]]],
) -> list[str]:
    """
    Find all functions whose body overlaps any changed line range.

    Parameters
    ----------
    symbol_tables   : parsed SymbolTables from the project index
    staged_files    : absolute paths of staged files
    changed_ranges  : {absolute_file_path_str: [(start, end), ...]}

    Returns
    -------
    List of fully-qualified function names.
    """
    staged_set = {str(f.resolve()) for f in staged_files}
    affected: list[str] = []

    for table in symbol_tables:
        table_file = str(table.file.resolve())
        if table_file not in staged_set:
            continue

        file_ranges = changed_ranges.get(table_file, [])
        if not file_ranges:
            continue

        for fn_def in table.functions.values():
            for change_start, change_end in file_ranges:
                if ranges_overlap(fn_def.line_start, fn_def.line_end, change_start, change_end):
                    affected.append(fn_def.qualified_name)
                    break  # no need to check more ranges for this function

    return affected
