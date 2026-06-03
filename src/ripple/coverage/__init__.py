"""Coverage sub-package: parsers + mapper + models."""

from ripple.coverage.models import CoverageInfo, CoverageTier, CoverageMap
from ripple.coverage.xml_parser import parse_coverage_xml
from ripple.coverage.lcov_parser import parse_lcov
from ripple.coverage.mapper import CoverageMapper

__all__ = [
    "CoverageInfo", "CoverageTier", "CoverageMap",
    "parse_coverage_xml", "parse_lcov",
    "CoverageMapper",
]
