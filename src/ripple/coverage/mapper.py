"""
mapper.py — Map blast-radius nodes to their coverage tier.

WHAT THIS MODULE DOES:
----------------------
After BFS traversal produces a list of affected functions (AffectedNodes),
and after parsing coverage data into a CoverageMap, this mapper answers:

  "For each function in the blast radius, how well is it tested?"

The challenge: the call graph uses QUALIFIED NAMES like:
    "payments.processor.PaymentProcessor.charge_card"

But coverage data uses FILE paths and SHORT function names like:
    file="src/payments/processor.py", fn_name="charge_card"

The mapper must bridge this gap using fuzzy matching.

MATCHING STRATEGY (in priority order):
  1. Exact: qualified_name ends with fn_name AND file path suffix matches
  2. File match only: if the file matches, use file-level aggregate coverage
  3. Name suffix: qualified_name ends with ".fn_name" (ignoring file)
  4. No match: return CoverageTier.NO_DATA
"""

from __future__ import annotations

import logging
from pathlib import Path

from ripple.coverage.models import CoverageInfo, CoverageTier, CoverageMap
from ripple.graph.traversal import AffectedNode

logger = logging.getLogger(__name__)


class CoverageMapper:
    """
    Maps blast-radius AffectedNodes to CoverageInfo records.

    Usage
    -----
        mapper = CoverageMapper(coverage_map)
        tier, info = mapper.lookup(node)
    """

    def __init__(self, coverage_map: CoverageMap) -> None:
        self._map = coverage_map
        # Build a fast reverse-lookup index:
        # {fn_name → [(file_path, CoverageInfo), ...]}
        self._by_name: dict[str, list[tuple[str, CoverageInfo]]] = {}
        for file_path, fns in coverage_map.items():
            for fn_name, info in fns.items():
                self._by_name.setdefault(fn_name, []).append((file_path, info))

    def lookup(
        self,
        node: AffectedNode,
        graph_file: str = "",
    ) -> tuple[CoverageTier, CoverageInfo | None]:
        """
        Find coverage data for one blast-radius node.

        Parameters
        ----------
        node       : AffectedNode from BFS traversal
        graph_file : absolute file path from the call graph node attributes

        Returns
        -------
        (CoverageTier, CoverageInfo | None)
        CoverageInfo is None when tier is NO_DATA.
        """
        qualified = node.qualified_name
        norm_file = graph_file.replace("\\", "/") if graph_file else ""

        # Extract the short function name from the qualified name
        # e.g. "payments.processor.PaymentProcessor.charge_card" → "charge_card"
        short_name = qualified.split(".")[-1]

        # Strategy 1: exact match — fn_name matches AND file suffix matches
        if short_name in self._by_name:
            candidates = self._by_name[short_name]
            for cov_file, info in candidates:
                if norm_file and norm_file.endswith(cov_file.replace("\\", "/")):
                    return info.tier, info
                if norm_file and cov_file.endswith(
                    norm_file.split("/")[-1]   # match just the filename
                ):
                    return info.tier, info

        # Strategy 2: file match only — return aggregate for the file
        if norm_file:
            file_stem = norm_file.split("/")[-1]  # e.g. "processor.py"
            for cov_file, fns in self._map.items():
                if cov_file.endswith(file_stem) or file_stem.endswith(cov_file.split("/")[-1]):
                    # Aggregate all functions in this file
                    total = sum(i.total_lines for i in fns.values())
                    covered = sum(i.covered_lines for i in fns.values())
                    if total > 0:
                        agg = CoverageInfo(
                            file=cov_file,
                            fn_name=short_name,
                            total_lines=total,
                            covered_lines=covered,
                        )
                        return agg.tier, agg

        # Strategy 3: name-only suffix match (ignores file)
        if short_name in self._by_name:
            # Use the first (and hopefully only) match
            _, info = self._by_name[short_name][0]
            return info.tier, info

        # Strategy 4: partial name match — qualified name contains fn_name
        for fn_name, candidates in self._by_name.items():
            if qualified.endswith(f".{fn_name}") or fn_name in qualified:
                _, info = candidates[0]
                return info.tier, info

        return CoverageTier.NO_DATA, None

    def coverage_summary(self) -> dict[str, int]:
        """Count functions per tier across the entire coverage map."""
        counts = {t.value: 0 for t in CoverageTier}
        for fns in self._map.values():
            for info in fns.values():
                counts[info.tier.value] += 1
        return counts
