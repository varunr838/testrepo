"""
impact_report.py — Combines call graph traversal + temporal coupling
into one structured impact report for a changed function.

This is the "product" layer that the CLI and dashboard consume.
It orchestrates:
  1. BFS traversal (who is affected by the change)
  2. Temporal coupling data for affected nodes
  3. A human-readable / machine-readable report
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ripple.graph.call_graph import CallGraph, EdgeType
from ripple.graph.traversal import ImpactTraverser, TraversalResult
from ripple.graph.temporal import TemporalCouplingResult
# risk imports are optional — only used when coverage data is provided
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from ripple.risk.scorer import RiskScore


@dataclass
class ImpactReport:
    """
    Full impact report for one or more changed functions.

    Fields
    ------
    changed_functions : functions that were changed (starting points)
    traversal_results : BFS result for each changed function
    temporal_result   : global temporal coupling analysis
    generated_at      : timestamp
    max_depth         : depth limit used during traversal
    """
    changed_functions: list[str]
    traversal_results: list[TraversalResult] = field(default_factory=list)
    temporal_result: TemporalCouplingResult | None = None
    # risk_scores: qualified_name → RiskScore (populated when coverage data available)
    risk_scores: dict = field(default_factory=dict)
    generated_at: str = field(
        default_factory=lambda: datetime.now().isoformat(timespec="seconds")
    )
    max_depth: int = 6

    @property
    def total_affected(self) -> int:
        """Total unique functions across all traversals."""
        seen: set[str] = set()
        for t in self.traversal_results:
            for n in t.all_nodes:
                seen.add(n.qualified_name)
        return len(seen)

    def render_text(self) -> str:
        """Render as human-readable text for the terminal."""
        lines = [
            "═" * 70,
            "  RIPPLE — IMPACT REPORT",
            "═" * 70,
            f"  Generated : {self.generated_at}",
            f"  Changed   : {len(self.changed_functions)} function(s)",
            f"  Affected  : {self.total_affected} function(s) total",
            "═" * 70,
            "",
        ]

        for traversal in self.traversal_results:
            lines.append(f"▶ Changed: {traversal.target}")
            lines.append(f"  Blast radius: {traversal.total_affected} functions")
            lines.append("")

            for depth in sorted(traversal.nodes_by_depth.keys()):
                nodes = traversal.nodes_by_depth[depth]
                lines.append(f"  Depth {depth} — {len(nodes)} function(s):")
                for node in nodes:
                    temporal_flag = " ⚠ TEMPORAL" if EdgeType.TEMPORAL in node.edge_types else ""
                    risk = self.risk_scores.get(node.qualified_name)
                    if risk:
                        tier_badge = f" [{risk.tier.value}]"
                        cov_badge  = f" cov:{risk.coverage_tier.value}"
                    else:
                        tier_badge = ""
                        cov_badge  = ""
                    lines.append(
                        f"    {'  ' * (depth - 1)}↑ {node.qualified_name}"
                        f"  [fan-in: {node.fan_in}]{tier_badge}{cov_badge}"
                        f"{temporal_flag}"
                    )
                lines.append("")

            if traversal.temporal_nodes:
                lines.append(
                    f"  ⚠  Hidden temporal coupling: "
                    f"{len(traversal.temporal_nodes)} function(s) affected "
                    f"via git co-change patterns"
                )
                lines.append("")

        if self.temporal_result and self.temporal_result.hidden_couplings:
            lines.append("─" * 70)
            lines.append("  HIDDEN TEMPORAL COUPLINGS DETECTED")
            lines.append("─" * 70)
            for c in sorted(
                self.temporal_result.hidden_couplings,
                key=lambda x: x.strength, reverse=True
            )[:10]:  # top 10
                bar_len = int(c.strength * 20)
                bar = "█" * bar_len + "░" * (20 - bar_len)
                lines.append(
                    f"  [{bar}] {c.strength:.2f}  "
                    f"{c.file_a}  ↔  {c.file_b}"
                    f"  ({c.co_commit_count} shared commits)"
                )
            lines.append("")

        lines.append("═" * 70)

        # ── Danger zone panel ─────────────────────────────────────────────
        critical = [
            rs for rs in self.risk_scores.values()
            if rs.tier.value == "CRITICAL"
        ]
        if critical:
            lines.append("")
            lines.append("🔴 DANGER ZONE — CRITICAL RISK FUNCTIONS")
            lines.append("─" * 70)
            for rs in sorted(critical, key=lambda r: r.score, reverse=True)[:10]:
                lines.append(
                    f"  ⚡ {rs.node.qualified_name}"
                    f"  score={rs.score:.3f}"
                    f"  cov={rs.coverage_tier.value}"
                )
                for exp in rs.explanation[:2]:
                    lines.append(f"     → {exp}")
            lines.append("")

        return "\n".join(lines)

    def to_dict(self) -> dict:
        """JSON-serialisable dict for the dashboard API."""
        return {
            "generated_at": self.generated_at,
            "changed_functions": self.changed_functions,
            "total_affected": self.total_affected,
            "max_depth": self.max_depth,
            "traversals": [t.to_dict() for t in self.traversal_results],
            "temporal": self.temporal_result.to_dict() if self.temporal_result else None,
            "risk_scores": {
                qn: rs.to_dict()
                for qn, rs in self.risk_scores.items()
            },
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)


# ── Factory function ──────────────────────────────────────────────────────────

def generate_impact_report(
    changed_functions: list[str],
    graph: CallGraph,
    temporal_result: TemporalCouplingResult | None = None,
    max_depth: int = 6,
    direction: str = "upward",
) -> ImpactReport:
    """
    Run BFS for each changed function and assemble an ImpactReport.

    Parameters
    ----------
    changed_functions : list of fully-qualified function names that changed
    graph             : populated CallGraph
    temporal_result   : optional pre-computed temporal coupling result
    max_depth         : BFS depth limit (default 6)
    direction         : "upward" (who is affected) or "downward" (dependencies)
    """
    traverser = ImpactTraverser(graph)
    traversal_results = []

    for fn in changed_functions:
        if direction == "upward":
            result = traverser.upward(fn, max_depth=max_depth)
        else:
            result = traverser.downward(fn, max_depth=max_depth)
        traversal_results.append(result)

    return ImpactReport(
        changed_functions=changed_functions,
        traversal_results=traversal_results,
        temporal_result=temporal_result,
        max_depth=max_depth,
    )
