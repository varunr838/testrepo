"""
lcov_parser.py — Parse LCOV coverage format (lcov.info).

WHAT IS LCOV?
-------------
LCOV is a coverage format used by JavaScript (Istanbul/nyc/c8),
C, C++, Go (via lcov adapter), and Rust. It's a plain-text format
that looks like:

    TN:                         ← test name (optional, often empty)
    SF:src/payments/gateway.js  ← source file
    FN:10,chargeCard            ← function: start_line, name
    FN:25,validateAmount        ← another function
    FNDA:5,chargeCard           ← function data: hit_count, name
    FNDA:0,validateAmount       ← 0 hits = never called
    FNF:2                       ← functions found
    FNH:1                       ← functions hit
    DA:10,1                     ← line data: line_number, hit_count
    DA:11,1
    DA:12,0                     ← hit_count=0 means this line not executed
    DA:25,0
    DA:26,0
    LF:5                        ← lines found
    LH:3                        ← lines hit
    end_of_record               ← marks end of one file's data

RECORD FORMAT:
--------------
Each "record" corresponds to one source file, delimited by
"SF:" at the start and "end_of_record" at the end.

Within a record:
  SF: <filename>               → current file path
  FN: <line>,<name>            → function definition (line + name)
  FNDA: <count>,<name>         → how many times this function was called
  DA: <line>,<hits>            → per-line hit count

HOW WE PARSE IT:
----------------
Two-pass approach within each record:
  Pass 1: Collect all FN: entries → {fn_name: start_line}
  Pass 2: Collect all DA: entries → {line_number: hit_count}
  Then: assign DA lines to functions by line range
        (function occupies lines from its start to the next function's start)
"""

from __future__ import annotations

import logging
from pathlib import Path

from ripple.coverage.models import CoverageInfo, CoverageMap

logger = logging.getLogger(__name__)


def parse_lcov(path: Path) -> CoverageMap:
    """
    Parse an lcov.info file and return a CoverageMap.

    Parameters
    ----------
    path : path to the lcov.info (or coverage.info) file

    Returns
    -------
    CoverageMap = {file_path: {fn_name: CoverageInfo}}
    """
    if not path.exists():
        logger.warning("lcov.info not found: %s", path)
        return {}

    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.error("Cannot read lcov file: %s", exc)
        return {}

    result: CoverageMap = {}

    for record_text in _split_records(raw):
        file_path, file_cov = _parse_record(record_text)
        if file_path and file_cov:
            normalised = file_path.replace("\\", "/")
            result[normalised] = file_cov

    logger.info(
        "Parsed lcov: %d files, %d functions total",
        len(result),
        sum(len(v) for v in result.values()),
    )
    return result


# ── Internal helpers ──────────────────────────────────────────────────────────

def _split_records(raw: str) -> list[str]:
    """
    Split the raw lcov text into individual file records.
    Each record ends with 'end_of_record'.
    """
    records = []
    current_lines: list[str] = []

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped == "end_of_record":
            if current_lines:
                records.append("\n".join(current_lines))
            current_lines = []
        else:
            current_lines.append(stripped)

    # Handle missing trailing end_of_record
    if current_lines:
        records.append("\n".join(current_lines))

    return records


def _parse_record(record_text: str) -> tuple[str, dict[str, CoverageInfo]]:
    """
    Parse one lcov record (one source file's data).

    Returns (file_path, {fn_name: CoverageInfo}) or ("", {}) on failure.
    """
    file_path = ""
    # fn_start_lines: {fn_name → start_line_number}
    fn_start_lines: dict[str, int] = {}
    # fnda_counts: {fn_name → call_count} — how many times function was called
    fnda_counts: dict[str, int] = {}
    # da_lines: {line_number → hit_count}
    da_lines: dict[int, int] = {}

    for line in record_text.splitlines():
        if line.startswith("SF:"):
            file_path = line[3:].strip()

        elif line.startswith("FN:"):
            # FN:<start_line>,<function_name>
            rest = line[3:]
            comma_idx = rest.find(",")
            if comma_idx == -1:
                continue
            try:
                start_line = int(rest[:comma_idx].strip())
            except ValueError:
                continue
            fn_name = rest[comma_idx + 1:].strip()
            if fn_name:
                fn_start_lines[fn_name] = start_line

        elif line.startswith("FNDA:"):
            # FNDA:<count>,<function_name>
            rest = line[5:]
            comma_idx = rest.find(",")
            if comma_idx == -1:
                continue
            try:
                count = int(rest[:comma_idx].strip())
            except ValueError:
                continue
            fn_name = rest[comma_idx + 1:].strip()
            if fn_name:
                fnda_counts[fn_name] = count

        elif line.startswith("DA:"):
            # DA:<line_number>,<hit_count>
            rest = line[3:]
            parts = rest.split(",", 1)
            if len(parts) != 2:
                continue
            try:
                line_num = int(parts[0].strip())
                hits     = int(parts[1].strip())
            except ValueError:
                continue
            da_lines[line_num] = hits

    if not file_path:
        return "", {}

    file_cov = _assign_lines_to_functions(
        file_path, fn_start_lines, da_lines
    )
    return file_path, file_cov


def _assign_lines_to_functions(
    file_path: str,
    fn_start_lines: dict[str, int],
    da_lines: dict[int, int],
) -> dict[str, CoverageInfo]:
    """
    Assign DA: line records to functions based on line ranges.

    Strategy:
      Sort functions by their start line.
      Function A owns lines from A.start up to (B.start - 1),
      where B is the next function (or EOF).
      Count total and covered lines in that range.
    """
    if not fn_start_lines:
        # No function info — return file-level aggregate under the file stem
        stem = Path(file_path).stem
        total = len(da_lines)
        covered = sum(1 for h in da_lines.values() if h > 0)
        if total == 0:
            return {}
        return {
            stem: CoverageInfo(
                file=file_path,
                fn_name=stem,
                total_lines=total,
                covered_lines=covered,
                line_start=min(da_lines.keys(), default=0),
                line_end=max(da_lines.keys(), default=0),
            )
        }

    # Sort function names by their start line
    sorted_fns = sorted(fn_start_lines.items(), key=lambda x: x[1])
    all_lines = sorted(da_lines.keys())
    result: dict[str, CoverageInfo] = {}

    for i, (fn_name, fn_start) in enumerate(sorted_fns):
        # End of this function = start of next function - 1 (or last line)
        if i + 1 < len(sorted_fns):
            fn_end = sorted_fns[i + 1][1] - 1
        else:
            fn_end = max(all_lines) if all_lines else fn_start + 100

        # Collect lines that fall within this function's range
        fn_lines = {
            ln: hits
            for ln, hits in da_lines.items()
            if fn_start <= ln <= fn_end
        }

        total   = len(fn_lines)
        covered = sum(1 for h in fn_lines.values() if h > 0)
        actual_start = min(fn_lines.keys(), default=fn_start)
        actual_end   = max(fn_lines.keys(), default=fn_end)

        result[fn_name] = CoverageInfo(
            file=file_path,
            fn_name=fn_name,
            total_lines=total,
            covered_lines=covered,
            line_start=actual_start,
            line_end=actual_end,
        )

    return result
