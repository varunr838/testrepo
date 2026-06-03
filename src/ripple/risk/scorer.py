"""
scorer.py — Multi-factor risk scoring engine.

THE RISK FORMULA:
-----------------
    fan_in_score  = min(fan_in / 20, 1.0)          × 0.25
    coverage_gap  = (1 - covered_lines / total)     × 0.40   ← highest weight
    temporal_score = co_change_strength              × 0.20
    criticality   = (1.0 if CRITICAL else 0.5 if HIGH else 0.0) × 0.15
    ─────────────────────────────────────────────────────────────────────
    base_score    = fan_in_score + coverage_gap + temporal_score + criticality
    depth_factor  = 1.0 / max(node.depth, 1)

    risk = base_score × depth_factor

COMPONENT WEIGHTS RATIONALE:
  0.40 coverage_gap   — uncovered code is the primary unknown risk.
                         If we don't know if it works, it's the biggest danger.
  0.25 fan_in_score   — high fan-in = many dependents = large blast radius.
  0.20 temporal_score — hidden coupling = surprise changes = surprise breakage.
  0.15 criticality    — keyword override ensures payment/auth always gets attention.

DEPTH FACTOR:
  A function 5 hops away from the change is LESS risky than one 1 hop away.
  Multiplying by 1/depth means depth-1 nodes keep their full score,
  depth-2 get half, depth-3 get a third, etc.

RISK TIERS:
  CRITICAL : score > 0.60  OR  keyword tier is CRITICAL
  HIGH     : score > 0.35
  MEDIUM   : score > 0.15
  LOW      : score ≤ 0.15
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum

from ripple.coverage.models import CoverageInfo, CoverageTier
from ripple.graph.traversal import AffectedNode
from ripple.risk.keywords import KeywordDetector, KeywordTier

logger = logging.getLogger(__name__)

# ── Risk tier boundaries ───────────────────────────────────────────────────────

CRITICAL_THRESHOLD = 0.60
HIGH_THRESHOLD     = 0.35
MEDIUM_THRESHOLD   = 0.15


class RiskTier(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH     = "HIGH"
    MEDIUM   = "MEDIUM"
    LOW      = "LOW"

    @classmethod
    def from_score(cls, score: float) -> "RiskTier":
        if score > CRITICAL_THRESHOLD:
            return cls.CRITICAL
        if score > HIGH_THRESHOLD:
            return cls.HIGH
        if score > MEDIUM_THRESHOLD:
            return cls.MEDIUM
        return cls.LOW


# ── Result dataclass ──────────────────────────────────────────────────────────

@dataclass
class RiskScore:
    """
    Complete risk assessment for one function in the blast radius.

    Fields
    ------
    node              : the function being scored (AffectedNode)
    score             : overall risk score (0.0 – 1.0+)
    tier              : LOW / MEDIUM / HIGH / CRITICAL
    fan_in_score      : contribution from callers count (0.0 – 0.25)
    coverage_gap      : contribution from missing test coverage (0.0 – 0.40)
    temporal_score    : contribution from co-change coupling (0.0 – 0.20)
    criticality_score : contribution from keyword detection (0.0 – 0.15)
    depth_factor      : multiplier for distance from changed function
    coverage_tier     : COVERED / PARTIAL / UNCOVERED / NO_DATA
    keyword_tier      : CRITICAL / HIGH / NONE
    matched_keywords  : which keywords triggered the keyword score
    explanation       : human-readable list of factors that drove the score
    """
    node: AffectedNode
    score: float
    tier: RiskTier
    fan_in_score: float
    coverage_gap: float
    temporal_score: float
    criticality_score: float
    depth_factor: float
    coverage_tier: CoverageTier
    keyword_tier: KeywordTier
    matched_keywords: list[str] = field(default_factory=list)
    explanation: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "qualified_name": self.node.qualified_name,
            "depth": self.node.depth,
            "score": round(self.score, 4),
            "tier": self.tier.value,
            "fan_in": self.node.fan_in,
            "fan_in_score": round(self.fan_in_score, 4),
            "coverage_gap": round(self.coverage_gap, 4),
            "temporal_score": round(self.temporal_score, 4),
            "criticality_score": round(self.criticality_score, 4),
            "depth_factor": round(self.depth_factor, 4),
            "coverage_tier": self.coverage_tier.value,
            "keyword_tier": self.keyword_tier.value,
            "matched_keywords": self.matched_keywords,
            "explanation": self.explanation,
        }


# ── The scorer ────────────────────────────────────────────────────────────────

class RiskScorer:
    """
    Computes multi-factor risk scores for blast-radius nodes.

    Usage
    -----
        scorer = RiskScorer()
        risk = scorer.score(
            node=affected_node,
            coverage_info=cov_info,        # may be None
            co_change_strength=0.75,       # from temporal coupling
            graph_node_attrs={...},        # from CallGraph.get_node_attrs()
        )
    """

    def __init__(self, detector: KeywordDetector | None = None) -> None:
        self._detector = detector or KeywordDetector()

    def score(
        self,
        node: AffectedNode,
        coverage_info: CoverageInfo | None,
        co_change_strength: float = 0.0,
        graph_node_attrs: dict | None = None,
    ) -> RiskScore:
        """
        Compute the risk score for one AffectedNode.

        Parameters
        ----------
        node               : the function from BFS traversal
        coverage_info      : parsed coverage data (or None → NO_DATA)
        co_change_strength : highest temporal coupling strength from git (0–1)
        graph_node_attrs   : node attributes from CallGraph for keyword detection
        """
        attrs = graph_node_attrs or {}
        fn_name    = node.qualified_name.split(".")[-1]
        class_name = attrs.get("class_name")
        file_path  = attrs.get("file", "")

        # ── Factor 1: fan-in score ─────────────────────────────────────────
        raw_fan_in  = min(node.fan_in / 20.0, 1.0)
        fan_in_score = raw_fan_in * 0.25

        # ── Factor 2: coverage gap ─────────────────────────────────────────
        if coverage_info is not None:
            gap = coverage_info.gap        # 1 - (covered / total)
            cov_tier = coverage_info.tier
        else:
            gap = 1.0                      # no data → assume worst case
            cov_tier = CoverageTier.NO_DATA
        coverage_gap = gap * 0.40

        # ── Factor 3: temporal coupling ────────────────────────────────────
        temporal_score = min(co_change_strength, 1.0) * 0.20

        # ── Factor 4: criticality keyword ─────────────────────────────────
        kw_tier, matched_kws = self._detector.detect(fn_name, class_name, file_path)
        crit_weight  = self._detector.criticality_weight(fn_name, class_name, file_path)
        crit_score   = crit_weight * 0.15

        # ── Combine ────────────────────────────────────────────────────────
        base_score   = fan_in_score + coverage_gap + temporal_score + crit_score
        depth_factor = 1.0 / max(node.depth, 1)
        final_score  = base_score * depth_factor

        # ── Tier: keyword CRITICAL overrides regardless of score ───────────
        if kw_tier == KeywordTier.CRITICAL:
            tier = RiskTier.CRITICAL
        else:
            tier = RiskTier.from_score(final_score)

        # ── Build explanation vector ───────────────────────────────────────
        explanation = self._build_explanation(
            node, fan_in_score, coverage_gap, temporal_score,
            crit_score, depth_factor, cov_tier, kw_tier, matched_kws,
        )

        return RiskScore(
            node=node,
            score=round(final_score, 4),
            tier=tier,
            fan_in_score=round(fan_in_score, 4),
            coverage_gap=round(coverage_gap, 4),
            temporal_score=round(temporal_score, 4),
            criticality_score=round(crit_score, 4),
            depth_factor=round(depth_factor, 4),
            coverage_tier=cov_tier,
            keyword_tier=kw_tier,
            matched_keywords=matched_kws,
            explanation=explanation,
        )

    @staticmethod
    def _build_explanation(
        node: AffectedNode,
        fan_in_score: float,
        coverage_gap: float,
        temporal_score: float,
        crit_score: float,
        depth_factor: float,
        cov_tier: CoverageTier,
        kw_tier: KeywordTier,
        matched_kws: list[str],
    ) -> list[str]:
        """Build a list of human-readable explanation strings."""
        parts = []

        if fan_in_score > 0.15:
            parts.append(
                f"High fan-in ({node.fan_in} callers) — change propagates widely"
            )
        elif fan_in_score > 0.05:
            parts.append(f"Moderate fan-in ({node.fan_in} callers)")

        if coverage_gap >= 0.32:   # 80 %+ gap
            parts.append(
                f"Coverage: {cov_tier.value} — {coverage_gap/0.40*100:.0f}% of lines untested"
            )
        elif coverage_gap >= 0.12:
            parts.append(f"Coverage: {cov_tier.value} — partial test coverage")

        if temporal_score >= 0.10:
            parts.append(
                f"Temporal coupling strength {temporal_score/0.20:.2f} — co-changes with other files"
            )

        if kw_tier == KeywordTier.CRITICAL:
            parts.append(
                f"CRITICAL keyword match: {', '.join(matched_kws[:3])}"
            )
        elif kw_tier == KeywordTier.HIGH:
            parts.append(
                f"HIGH keyword match: {', '.join(matched_kws[:3])}"
            )

        if depth_factor < 0.5:
            parts.append(f"Depth {node.depth} — indirect but reachable")

        if not parts:
            parts.append("Low risk — good coverage, few callers, no critical keywords")

        return parts


def score_node(
    node: AffectedNode,
    coverage_info: CoverageInfo | None,
    co_change_strength: float = 0.0,
    graph_node_attrs: dict | None = None,
    detector: KeywordDetector | None = None,
) -> RiskScore:
    """
    Convenience function: score a single node without creating a RiskScorer.

    Useful in tests and one-off scripts.
    """
    scorer = RiskScorer(detector=detector)
    return scorer.score(node, coverage_info, co_change_strength, graph_node_attrs)
