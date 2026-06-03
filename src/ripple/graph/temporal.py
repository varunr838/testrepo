"""
temporal.py — Temporal coupling algorithm for Ripple.

WHAT IS TEMPORAL COUPLING?
--------------------------
Two files are temporally coupled if they change together frequently —
even if there is NO import or call relationship between them.

Classic example:
  - `orders.py` and `shipping.py` always change in the same commit.
  - But orders.py never imports shipping.py.
  - Why? Because they implement two halves of the same business rule.
    When the business rule changes, both files must change together.
  - This is HIDDEN coupling — invisible to static analysis.

THE FORMULA:
------------
    strength(A, B) = freq(A, B) / sqrt(freq(A) × freq(B))

Where:
  freq(A, B) = number of commits where BOTH A and B were changed
  freq(A)    = total commits where A was changed
  freq(B)    = total commits where B was changed

WHY THIS FORMULA?
-----------------
This is a normalized co-occurrence measure (similar to the Dice coefficient
in information retrieval and the Jaccard-like normalisation in NLP).

Raw freq(A, B) = 15 is meaningless without context:
  - If A and B are each changed in 100 commits, 15 is weak coupling.
  - If A and B are each changed in 16 commits, 15 is very strong coupling.

The sqrt(freq(A) × freq(B)) denominator normalises for file activity.

WORKED EXAMPLE (from the spec):
  freq(A,B) = 15 commits both changed
  freq(A)   = 22 total commits for A
  freq(B)   = 18 total commits for B
  strength  = 15 / sqrt(22 × 18) = 15 / sqrt(396) = 15 / 19.9 = 0.75

  → HIGH coupling. If there's no import edge → HIDDEN coupling.

THRESHOLD:
----------
strength > 0.3 → flag as temporal coupling.
strength > 0.7 → HIGH coupling (shown differently in dashboard).

HIDDEN COUPLING condition:
  strength > THRESHOLD AND no STATIC_IMPORT/DYNAMIC edge between the files.
  These are the most dangerous: the codebase doesn't explicitly declare
  the dependency, so developers don't know it exists.
"""

from __future__ import annotations

import itertools
import logging
import math
from dataclasses import dataclass

from ripple.graph.call_graph import CallGraph
from ripple.graph.git_history import CommitHistory

logger = logging.getLogger(__name__)

# Coupling strength thresholds
COUPLING_THRESHOLD = 0.3   # minimum to be considered coupled
HIGH_COUPLING_THRESHOLD = 0.7  # considered strongly coupled


# ── Result data structures ────────────────────────────────────────────────────

@dataclass
class FileCoupling:
    """
    Coupling relationship between two files.

    file_a, file_b      : relative paths (forward-slash separated)
    co_commit_count     : freq(A, B)
    freq_a, freq_b      : freq(A), freq(B)
    strength            : the coupling score (0.0 – 1.0)
    is_hidden           : True if no code edge exists between these files
    """
    file_a: str
    file_b: str
    co_commit_count: int
    freq_a: int
    freq_b: int
    strength: float
    is_hidden: bool

    @property
    def is_high_coupling(self) -> bool:
        return self.strength >= HIGH_COUPLING_THRESHOLD

    def __repr__(self) -> str:
        hidden = " [HIDDEN]" if self.is_hidden else ""
        return (
            f"FileCoupling({self.file_a!r} ↔ {self.file_b!r}, "
            f"strength={self.strength:.2f}{hidden})"
        )


@dataclass
class TemporalCouplingResult:
    """All temporal couplings found in the repository."""
    all_couplings: list[FileCoupling]
    hidden_couplings: list[FileCoupling]
    high_couplings: list[FileCoupling]

    @property
    def total(self) -> int:
        return len(self.all_couplings)

    def summary(self) -> str:
        return (
            f"Temporal coupling: {self.total} pairs found, "
            f"{len(self.hidden_couplings)} hidden, "
            f"{len(self.high_couplings)} high-strength"
        )

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "hidden": len(self.hidden_couplings),
            "high": len(self.high_couplings),
            "couplings": [
                {
                    "file_a": c.file_a,
                    "file_b": c.file_b,
                    "strength": round(c.strength, 4),
                    "co_commits": c.co_commit_count,
                    "is_hidden": c.is_hidden,
                    "is_high": c.is_high_coupling,
                }
                for c in sorted(self.all_couplings, key=lambda x: x.strength, reverse=True)
            ],
        }


# ── The temporal coupling engine ──────────────────────────────────────────────

class TemporalCouplingAnalyser:
    """
    Computes temporal coupling from git history and adds TEMPORAL edges
    to the call graph.

    Usage
    -----
        history = parse_git_log(repo_root)
        analyser = TemporalCouplingAnalyser(history, graph, resolver)
        result = analyser.run()
    """

    def __init__(
        self,
        history: CommitHistory,
        graph: CallGraph,
        min_commits: int = 3,
        threshold: float = COUPLING_THRESHOLD,
    ) -> None:
        """
        Parameters
        ----------
        history     : CommitHistory from git log parser
        graph       : CallGraph to add TEMPORAL edges to
        min_commits : minimum co-commit count to consider (filters noise)
        threshold   : minimum strength to flag as coupled
        """
        self._history = history
        self._graph = graph
        self._threshold = threshold
        self._min_commits = min_commits

    def run(self) -> TemporalCouplingResult:
        """
        Main entry point. Runs the full temporal coupling analysis:
          1. Find all file pairs that co-appear in at least min_commits commits
          2. Compute coupling strength for each pair
          3. Flag hidden coupling (no code edge)
          4. Add TEMPORAL edges to the graph for hidden couplings
          5. Return a TemporalCouplingResult
        """
        # Use all files from git history as candidates.
        # TEMPORAL edges are only added when graph nodes exist for the files.
        relevant_files = list(self._history.file_commit_count.keys())

        logger.info(
            "Temporal coupling: analysing %d files from git history",
            len(relevant_files),
        )

        all_couplings: list[FileCoupling] = []

        # Step 2: Iterate all pairs of files
        # itertools.combinations gives all unique pairs without repetition:
        # combinations(["A", "B", "C"], 2) → [(A,B), (A,C), (B,C)]
        for file_a, file_b in itertools.combinations(relevant_files, 2):
            co_count = self._history.co_commit_count(file_a, file_b)

            # Skip pairs that rarely co-change (not enough signal)
            if co_count < self._min_commits:
                continue

            freq_a = self._history.file_commit_count.get(file_a, 0)
            freq_b = self._history.file_commit_count.get(file_b, 0)

            strength = self._coupling_strength(co_count, freq_a, freq_b)

            if strength < self._threshold:
                continue

            # Step 3: Check for hidden coupling
            is_hidden = not self._graph.has_code_edge_between_files(file_a, file_b)

            coupling = FileCoupling(
                file_a=file_a,
                file_b=file_b,
                co_commit_count=co_count,
                freq_a=freq_a,
                freq_b=freq_b,
                strength=strength,
                is_hidden=is_hidden,
            )
            all_couplings.append(coupling)

            # Step 4: Add TEMPORAL edges to graph for hidden couplings
            if is_hidden:
                self._add_temporal_edges(file_a, file_b, strength, co_count)

        hidden = [c for c in all_couplings if c.is_hidden]
        high   = [c for c in all_couplings if c.is_high_coupling]

        result = TemporalCouplingResult(
            all_couplings=all_couplings,
            hidden_couplings=hidden,
            high_couplings=high,
        )
        logger.info(result.summary())
        return result

    # ── Core formula ──────────────────────────────────────────────────────────

    @staticmethod
    def coupling_strength(co_count: int, freq_a: int, freq_b: int) -> float:
        """
        Public static version of the coupling strength formula.

        strength = freq(A,B) / sqrt(freq(A) × freq(B))

        Edge cases:
          - If either file has 0 commits, return 0.0 (avoid division by zero)
          - Result is clamped to [0.0, 1.0] (theoretically freq(A,B) ≤ min(freq_a,freq_b)
            so sqrt(freq_a × freq_b) ≥ freq(A,B), but floating point can be tricky)
        """
        return TemporalCouplingAnalyser._coupling_strength(co_count, freq_a, freq_b)

    @staticmethod
    def _coupling_strength(co_count: int, freq_a: int, freq_b: int) -> float:
        if freq_a == 0 or freq_b == 0:
            return 0.0
        denominator = math.sqrt(freq_a * freq_b)
        if denominator == 0:
            return 0.0
        return min(1.0, co_count / denominator)

    # ── Graph integration ─────────────────────────────────────────────────────

    def _add_temporal_edges(
        self,
        file_a: str,
        file_b: str,
        strength: float,
        co_count: int,
    ) -> None:
        """
        For each function in file_a and each function in file_b,
        add a TEMPORAL edge in the call graph.

        In practice, we connect the first function in each file to keep the
        graph from exploding. A smarter heuristic (e.g., the most-called
        function in each file) could be used in Day 3.
        """
        fns_a = self._functions_in_file(file_a)
        fns_b = self._functions_in_file(file_b)

        if not fns_a or not fns_b:
            return

        # Connect all functions in file_a to all functions in file_b
        # For large files this could be O(n²) — cap at 5 per file
        for fn_a in fns_a[:5]:
            for fn_b in fns_b[:5]:
                self._graph.add_temporal_edge(fn_a, fn_b, strength, co_count)

    def _functions_in_file(self, file_path: str) -> list[str]:
        """Return all graph node names (qualified function names) belonging to file_path."""
        result = []
        for node in self._graph.all_nodes():
            attrs = self._graph.get_node_attrs(node)
            node_file = attrs.get("file", "")
            # Normalise: use forward slashes and check suffix match
            if node_file.replace("\\", "/").endswith(file_path.replace("\\", "/")):
                result.append(node)
        return sorted(result)  # sorted for determinism

    def _get_graph_files(self) -> set[str]:
        """Return the set of files represented in the call graph."""
        files = set()
        for node in self._graph.all_nodes():
            attrs = self._graph.get_node_attrs(node)
            f = attrs.get("file", "")
            if f:
                # Normalise to forward slash
                files.add(f.replace("\\", "/"))
        return files

    def _file_in_graph(self, file_path: str) -> bool:
        """Quick check if a file path is represented in the graph."""
        normalised = file_path.replace("\\", "/")
        for node in self._graph.all_nodes():
            attrs = self._graph.get_node_attrs(node)
            node_file = attrs.get("file", "").replace("\\", "/")
            if node_file.endswith(normalised):
                return True
        return False
