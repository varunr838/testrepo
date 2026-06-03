"""
traversal.py — BFS impact traversal for Ripple.

WHAT IS BFS?
------------
Breadth-First Search visits nodes level by level.

Example call graph (edges = "calls"):
    api.handle_request
        → processor.charge_card
            → utils.validate
            → gateway.post

If `utils.validate` changes:
  Depth 0 (target)  : utils.validate
  Depth 1 (callers) : processor.charge_card
  Depth 2 (callers' callers) : api.handle_request

BFS visits depth-1 before depth-2 before depth-3, so we always
know HOW FAR from the change each affected function is.

UPWARD vs DOWNWARD:
-------------------
UPWARD BFS   (default for impact analysis):
  "Who would break if target changes?"
  Traverse graph AGAINST edge direction — find all PREDECESSORS.
  In NetworkX: use G.predecessors() to find who calls the target.

DOWNWARD BFS (dependency analysis):
  "What does target depend on?"
  Traverse graph WITH edge direction — find all SUCCESSORS.
  In NetworkX: use G.successors() to find what target calls.

MAX DEPTH:
----------
Default = 6. This prevents infinite loops in circular call graphs
and keeps output manageable. Most real-world blast radii are < 4 hops.

FAN-IN:
-------
At each node in the result, we count how many OTHER paths lead to it.
High fan-in = this function is called from many places = HIGH risk.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field

from ripple.graph.call_graph import CallGraph, EdgeType

logger = logging.getLogger(__name__)

DEFAULT_MAX_DEPTH = 6


# ── Result data structures ────────────────────────────────────────────────────

@dataclass
class AffectedNode:
    """
    One function in the blast radius, with traversal metadata.

    depth      : how many hops from the changed function
    fan_in     : total number of callers in the full graph (not just blast radius)
    paths      : example paths from target to this node (for report)
    edge_types : which edge types led here (STATIC_IMPORT, TEMPORAL, ...)
    """
    qualified_name: str
    depth: int
    fan_in: int
    paths: list[list[str]] = field(default_factory=list)
    edge_types: set[str] = field(default_factory=set)

    @property
    def risk_score(self) -> float:
        """
        Simple risk score: deeper = less risk (change propagates further
        but through more layers of indirection), higher fan_in = more risk.

        Score = fan_in / (depth + 1)
        Range: 0.0 (low) → large number (high)
        """
        return self.fan_in / (self.depth + 1)


@dataclass
class TraversalResult:
    """
    Complete result of a BFS traversal from one target function.

    target          : the function that was changed
    direction       : "upward" (who calls it) or "downward" (what it calls)
    max_depth       : depth limit used
    nodes_by_depth  : {depth: [AffectedNode, ...]}
    all_nodes       : flat list of all affected nodes
    temporal_nodes  : subset discovered via TEMPORAL edges (hidden coupling)
    """
    target: str
    direction: str
    max_depth: int
    nodes_by_depth: dict[int, list[AffectedNode]] = field(default_factory=dict)
    all_nodes: list[AffectedNode] = field(default_factory=list)
    temporal_nodes: list[AffectedNode] = field(default_factory=list)

    @property
    def total_affected(self) -> int:
        return len(self.all_nodes)

    @property
    def max_reached_depth(self) -> int:
        return max(self.nodes_by_depth.keys(), default=0)

    def summary(self) -> str:
        lines = [
            f"Impact of changing: {self.target}",
            f"Direction: {self.direction}",
            f"Total affected: {self.total_affected} functions",
            f"Max depth reached: {self.max_reached_depth}",
        ]
        for depth in sorted(self.nodes_by_depth):
            nodes = self.nodes_by_depth[depth]
            lines.append(f"  Depth {depth}: {len(nodes)} functions")
        if self.temporal_nodes:
            lines.append(
                f"  Hidden temporal coupling: {len(self.temporal_nodes)} functions"
            )
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "direction": self.direction,
            "max_depth": self.max_depth,
            "total_affected": self.total_affected,
            "nodes_by_depth": {
                str(d): [
                    {
                        "name": n.qualified_name,
                        "depth": n.depth,
                        "fan_in": n.fan_in,
                        "risk_score": round(n.risk_score, 3),
                        "edge_types": list(n.edge_types),
                    }
                    for n in nodes
                ]
                for d, nodes in self.nodes_by_depth.items()
            },
        }


# ── The traversal engine ──────────────────────────────────────────────────────

class ImpactTraverser:
    """
    Performs BFS traversal on a CallGraph to compute blast radius.

    Usage
    -----
        traverser = ImpactTraverser(graph)
        result = traverser.upward(target="payments.utils.validate", max_depth=6)
        print(result.summary())
    """

    def __init__(self, graph: CallGraph) -> None:
        self._graph = graph

    def upward(
        self,
        target: str,
        max_depth: int = DEFAULT_MAX_DEPTH,
        include_temporal: bool = True,
    ) -> TraversalResult:
        """
        Upward BFS: find all functions that CALL the target (directly or transitively).

        This answers: "If I change `target`, what else could break?"

        Algorithm
        ---------
        Standard BFS using a deque (double-ended queue):
          1. Start with {target} in the visited set.
          2. For each node in the current frontier:
             a. Find all PREDECESSORS (functions that call this node).
             b. If not yet visited and within depth limit, add to next frontier.
          3. Repeat until frontier is empty or max_depth reached.
        """
        return self._bfs(
            target=target,
            max_depth=max_depth,
            direction="upward",
            include_temporal=include_temporal,
        )

    def downward(
        self,
        target: str,
        max_depth: int = DEFAULT_MAX_DEPTH,
        include_temporal: bool = True,
    ) -> TraversalResult:
        """
        Downward BFS: find all functions that the target CALLS (its dependencies).

        This answers: "What does `target` depend on?"
        """
        return self._bfs(
            target=target,
            max_depth=max_depth,
            direction="downward",
            include_temporal=include_temporal,
        )

    def _bfs(
        self,
        target: str,
        max_depth: int,
        direction: str,
        include_temporal: bool,
    ) -> TraversalResult:
        """
        Core BFS implementation shared by upward() and downward().

        deque is a double-ended queue — faster than a list for pop from left.
        Each item in the queue is (node_name, depth, path_so_far, edge_types_so_far).
        """
        if not self._graph.has_node(target):
            logger.warning("Target node %r not found in graph", target)
            return TraversalResult(target=target, direction=direction, max_depth=max_depth)

        result = TraversalResult(target=target, direction=direction, max_depth=max_depth)

        # visited: set of node names we've already processed
        # This prevents infinite loops in cyclic call graphs (A calls B calls A)
        visited: set[str] = {target}

        # BFS queue: each item = (node, current_depth, path_from_target, edge_type_set)
        queue: deque[tuple[str, int, list[str], set[str]]] = deque()
        queue.append((target, 0, [target], set()))

        while queue:
            current_node, depth, path, edge_types_seen = queue.popleft()

            if depth >= max_depth:
                continue  # Don't go deeper than max_depth

            # Get neighbors based on direction
            neighbors = self._get_neighbors(current_node, direction, include_temporal)

            for neighbor, edge_attrs in neighbors:
                if neighbor in visited:
                    continue
                visited.add(neighbor)

                next_depth = depth + 1
                next_path = path + [neighbor]
                edge_type = edge_attrs.get("edge_type", EdgeType.STATIC_IMPORT)
                next_edge_types = edge_types_seen | {str(edge_type)}

                # Create the AffectedNode
                affected = AffectedNode(
                    qualified_name=neighbor,
                    depth=next_depth,
                    fan_in=self._graph.fan_in(neighbor),
                    paths=[next_path],
                    edge_types=next_edge_types,
                )

                # Add to result, grouped by depth
                result.nodes_by_depth.setdefault(next_depth, []).append(affected)
                result.all_nodes.append(affected)

                # Track temporal nodes separately
                if str(EdgeType.TEMPORAL) in next_edge_types:
                    result.temporal_nodes.append(affected)

                # Add to BFS queue for further exploration
                queue.append((neighbor, next_depth, next_path, next_edge_types))

        # Sort each depth group by risk score (highest risk first)
        for depth_nodes in result.nodes_by_depth.values():
            depth_nodes.sort(key=lambda n: n.risk_score, reverse=True)

        logger.info(
            "BFS %s from %r: %d affected nodes across %d levels",
            direction, target, result.total_affected, result.max_reached_depth,
        )
        return result

    def _get_neighbors(
        self,
        node: str,
        direction: str,
        include_temporal: bool,
    ) -> list[tuple[str, dict]]:
        """
        Return (neighbor, edge_attrs) pairs for one node.

        Upward   → predecessors (who calls this node?)
        Downward → successors   (what does this node call?)
        Both directions include TEMPORAL edges.
        """
        neighbors: list[tuple[str, dict]] = []

        if direction == "upward":
            raw_neighbors = self._graph.predecessors(node)
        else:
            raw_neighbors = self._graph.successors(node)

        for neighbor in raw_neighbors:
            # Get edge attributes — direction determines edge orientation
            if direction == "upward":
                edge_attrs = self._graph.get_edge_attrs(neighbor, node)
            else:
                edge_attrs = self._graph.get_edge_attrs(node, neighbor)

            edge_type = edge_attrs.get("edge_type", EdgeType.STATIC_IMPORT)

            # Filter out TEMPORAL edges if not requested
            if edge_type == EdgeType.TEMPORAL and not include_temporal:
                continue

            neighbors.append((neighbor, edge_attrs))

        return neighbors
