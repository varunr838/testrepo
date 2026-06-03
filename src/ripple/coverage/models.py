"""
models.py — Shared data structures for the coverage sub-package.

CoverageTier — classification of how well a function is tested.
CoverageInfo — per-function coverage data produced by both parsers.
CoverageMap  — type alias for the full {file → {fn_name → CoverageInfo}} structure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class CoverageTier(str, Enum):
    """
    How well-covered is a function?

    Thresholds:
      COVERED   : ≥ 80 % of lines executed during tests
      PARTIAL   : 20 – 79 % of lines executed
      UNCOVERED : < 20 % of lines executed
      NO_DATA   : no coverage data found for this function
    """
    COVERED   = "COVERED"
    PARTIAL   = "PARTIAL"
    UNCOVERED = "UNCOVERED"
    NO_DATA   = "NO_DATA"

    @classmethod
    def from_ratio(cls, ratio: float) -> "CoverageTier":
        """Classify a coverage ratio (0.0 – 1.0) into a tier."""
        if ratio >= 0.80:
            return cls.COVERED
        if ratio >= 0.20:
            return cls.PARTIAL
        return cls.UNCOVERED


@dataclass
class CoverageInfo:
    """
    Coverage data for ONE function.

    Produced by both xml_parser and lcov_parser — same shape regardless
    of the input format. This is the contract between parsers and the mapper.

    Fields
    ------
    file          : source file path (relative to repo root, forward slashes)
    fn_name       : function name as it appears in coverage data
    total_lines   : number of executable lines in this function's range
    covered_lines : number of those lines that were executed at least once
    line_start    : first line of the function (1-based)
    line_end      : last line of the function (1-based), 0 = unknown
    """
    file: str
    fn_name: str
    total_lines: int
    covered_lines: int
    line_start: int = 0
    line_end: int = 0

    @property
    def ratio(self) -> float:
        """Coverage ratio: 0.0 (none) to 1.0 (full)."""
        if self.total_lines == 0:
            return 0.0
        return self.covered_lines / self.total_lines

    @property
    def tier(self) -> CoverageTier:
        """Classify this function into a CoverageTier."""
        return CoverageTier.from_ratio(self.ratio)

    @property
    def gap(self) -> float:
        """Coverage gap = 1 - ratio. Used in risk formula."""
        return 1.0 - self.ratio

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "fn_name": self.fn_name,
            "total_lines": self.total_lines,
            "covered_lines": self.covered_lines,
            "ratio": round(self.ratio, 4),
            "tier": self.tier.value,
            "line_start": self.line_start,
            "line_end": self.line_end,
        }


# Type alias: file_path → {fn_name → CoverageInfo}
# Example: {"src/payments/utils.py": {"validate": CoverageInfo(...)}}
CoverageMap = dict[str, dict[str, "CoverageInfo"]]
