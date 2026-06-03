// ForceGraph.jsx — D3 force-directed graph with filtering + coverage heatmap
import { useEffect, useRef, useCallback } from 'react';
import * as d3 from 'd3';
import { getRiskColor } from '../useRipple';

const TIER_ORDER = { CRITICAL: 4, HIGH: 3, MEDIUM: 2, LOW: 1 };

function getNodeRadius(fanIn) {
  return 6 + Math.min(fanIn * 1.2, 18);
}

function getEdgeStyle(edgeType = '') {
  const t = edgeType.toUpperCase();
  if (t.includes('TEMPORAL')) return { stroke: '#f0883e', dasharray: '5,3', width: 1.5, type: 'temporal' };
  if (t.includes('HIDDEN') || t.includes('DYNAMIC')) return { stroke: '#f85149', dasharray: '2,2', width: 1.5, type: 'hidden' };
  return { stroke: '#30363d', dasharray: null, width: 1, type: 'static' };
}

function getEdgeFilterType(edgeType = '') {
  const t = edgeType.toUpperCase();
  if (t.includes('TEMPORAL')) return 'temporal';
  if (t.includes('HIDDEN') || t.includes('DYNAMIC')) return 'hidden';
  return 'static';
}

export default function ForceGraph({
  graphData,
  report,
  selectedNode,
  highlightedNode,
  onNodeClick,
  onNodeHover,
  filters,
}) {
  const svgRef = useRef(null);
  const simRef = useRef(null);
  const zoomRef = useRef(null);

  const getRiskTier = useCallback((nodeId) => {
    return report?.risk_scores?.[nodeId]?.tier || 'NO_DATA';
  }, [report]);

  const getCoverageRatio = useCallback((nodeId) => {
    const rs = report?.risk_scores?.[nodeId];
    if (!rs) return null;
    const tier = rs.coverage_tier;
    if (tier === 'COVERED') return 1.0;
    if (tier === 'PARTIAL') return 0.5;
    if (tier === 'UNCOVERED') return 0.1;
    return null; // NO_DATA
  }, [report]);

  useEffect(() => {
    if (!graphData || !svgRef.current) return;

    const el = svgRef.current;
    const { width, height } = el.getBoundingClientRect();
    const W = width || 800;
    const H = height || 600;

    // ── Clear previous render ──────────────────────────────────────
    d3.select(el).selectAll('*').remove();

    const svg = d3.select(el)
      .attr('width', W)
      .attr('height', H);

    // ── Arrow markers ──────────────────────────────────────────────
    const defs = svg.append('defs');
    ['static', 'temporal', 'hidden'].forEach((t) => {
      const color = t === 'static' ? '#58a6ff' : t === 'temporal' ? '#f0883e' : '#f85149';
      defs.append('marker')
        .attr('id', `arrow-${t}`)
        .attr('viewBox', '0 -5 10 10')
        .attr('refX', 20)
        .attr('refY', 0)
        .attr('markerWidth', 6)
        .attr('markerHeight', 6)
        .attr('orient', 'auto')
        .append('path')
        .attr('d', 'M0,-5L10,0L0,5')
        .attr('fill', color)
        .attr('opacity', 0.7);
    });

    // ── Zoom setup ─────────────────────────────────────────────────
    const g = svg.append('g');
    const zoom = d3.zoom()
      .scaleExtent([0.1, 4])
      .on('zoom', (event) => g.attr('transform', event.transform));
    svg.call(zoom);
    zoomRef.current = zoom;

    // ── Apply filters ──────────────────────────────────────────────
    const riskTiers = filters?.riskTiers;
    const edgeTypes = filters?.edgeTypes;
    const maxVisibleDepth = filters?.maxVisibleDepth ?? 99;
    const heatmap = filters?.coverageHeatmap ?? false;

    let nodes = (graphData.nodes || []).map((n) => ({ ...n }));
    let edges = (graphData.edges || [])
      .filter((e) => nodes.find((n) => n.id === e.source) && nodes.find((n) => n.id === e.target))
      .map((e) => ({ ...e }));

    // Filter by risk tier
    if (riskTiers && riskTiers.size < 4) {
      const allTiers = new Set([...riskTiers, 'NO_DATA']); // always show NO_DATA
      nodes = nodes.filter((n) => {
        const tier = getRiskTier(n.id);
        return allTiers.has(tier);
      });
    }

    // Filter by depth
    if (maxVisibleDepth < 99) {
      nodes = nodes.filter((n) => (n.depth ?? 0) <= maxVisibleDepth);
    }

    // Rebuild valid node set after filtering
    const validIds = new Set(nodes.map((n) => n.id));

    // Filter edges by type and by valid nodes
    edges = edges.filter((e) => {
      const srcId = typeof e.source === 'object' ? e.source.id : e.source;
      const tgtId = typeof e.target === 'object' ? e.target.id : e.target;
      if (!validIds.has(srcId) || !validIds.has(tgtId)) return false;
      if (edgeTypes && edgeTypes.size < 3) {
        return edgeTypes.has(getEdgeFilterType(e.edge_type));
      }
      return true;
    });

    // ── Force simulation ───────────────────────────────────────────
    const sim = d3.forceSimulation(nodes)
      .force('link', d3.forceLink(edges)
        .id((d) => d.id)
        .distance(90)
        .strength(0.5))
      .force('charge', d3.forceManyBody().strength(-220))
      .force('center', d3.forceCenter(W / 2, H / 2))
      .force('collide', d3.forceCollide().radius((d) => getNodeRadius(d.fan_in || 1) + 4));
    simRef.current = sim;

    // ── Draw edges ─────────────────────────────────────────────────
    const edgeGroup = g.append('g').attr('class', 'edges');
    const edgeEl = edgeGroup.selectAll('line')
      .data(edges)
      .join('line')
      .each(function (d) {
        const type = d.edge_type || '';
        const s = getEdgeStyle(type);
        const markerType = type.toUpperCase().includes('TEMPORAL') ? 'temporal'
          : type.toUpperCase().includes('DYNAMIC') ? 'hidden' : 'static';
        d3.select(this)
          .attr('stroke', s.stroke)
          .attr('stroke-width', s.width)
          .attr('stroke-dasharray', s.dasharray || null)
          .attr('marker-end', `url(#arrow-${markerType})`)
          .attr('opacity', 0.6);
      });

    // ── Draw nodes ─────────────────────────────────────────────────
    const nodeGroup = g.append('g').attr('class', 'nodes');
    const nodeEl = nodeGroup.selectAll('g')
      .data(nodes)
      .join('g')
      .attr('class', 'node-g')
      .style('cursor', 'pointer')
      .call(d3.drag()
        .on('start', (event, d) => {
          if (!event.active) sim.alphaTarget(0.3).restart();
          d.fx = d.x; d.fy = d.y;
        })
        .on('drag', (event, d) => { d.fx = event.x; d.fy = event.y; })
        .on('end', (event, d) => {
          if (!event.active) sim.alphaTarget(0);
          d.fx = null; d.fy = null;
        }))
      .on('click', (event, d) => {
        event.stopPropagation();
        onNodeClick(d.id);
      })
      .on('mouseover', (event, d) => onNodeHover(d.id, event.clientX, event.clientY))
      .on('mouseout', () => onNodeHover(null));

    // Node circles — with optional heatmap mode
    nodeEl.append('circle')
      .attr('r', (d) => getNodeRadius(d.fan_in || 1))
      .attr('fill', (d) => {
        if (heatmap) {
          const ratio = getCoverageRatio(d.id);
          if (ratio === null) return '#484f58'; // NO_DATA = grey
          if (ratio >= 0.8) return 'var(--risk-low)';
          if (ratio >= 0.2) return 'var(--risk-medium)';
          return 'var(--risk-high)';
        }
        return getRiskColor(getRiskTier(d.id));
      })
      .attr('fill-opacity', (d) => {
        if (heatmap) {
          const ratio = getCoverageRatio(d.id);
          if (ratio === null) return 0.25;
          return Math.max(0.15, ratio);
        }
        return 0.85;
      })
      .attr('stroke', (d) => {
        if (heatmap) {
          const ratio = getCoverageRatio(d.id);
          if (ratio === null) return '#484f58';
          if (ratio < 0.2) return 'var(--risk-high)';
          if (ratio < 0.8) return 'var(--risk-medium)';
          return 'var(--risk-low)';
        }
        return getRiskColor(getRiskTier(d.id));
      })
      .attr('stroke-width', (d) => {
        if (heatmap) {
          const ratio = getCoverageRatio(d.id);
          return (ratio !== null && ratio < 0.2) ? 2.5 : 2;
        }
        return 2;
      })
      .attr('stroke-dasharray', (d) => {
        if (heatmap) {
          const ratio = getCoverageRatio(d.id);
          return (ratio !== null && ratio < 0.2) ? '4,2' : null;
        }
        return null;
      })
      .attr('stroke-opacity', 0.4);

    // Node glow for CRITICAL (only in normal mode)
    if (!heatmap) {
      nodeEl.filter((d) => getRiskTier(d.id) === 'CRITICAL')
        .append('circle')
        .attr('r', (d) => getNodeRadius(d.fan_in || 1) + 6)
        .attr('fill', 'none')
        .attr('stroke', 'var(--risk-critical)')
        .attr('stroke-width', 1)
        .attr('stroke-opacity', 0.3)
        .attr('class', 'glow-ring');
    }

    // Node label (short name)
    nodeEl.append('text')
      .text((d) => d.id.split('.').pop())
      .attr('dy', (d) => getNodeRadius(d.fan_in || 1) + 11)
      .attr('text-anchor', 'middle')
      .attr('font-size', '9px')
      .attr('fill', '#8b949e')
      .attr('pointer-events', 'none');

    // ── Tick ───────────────────────────────────────────────────────
    sim.on('tick', () => {
      edgeEl
        .attr('x1', (d) => d.source.x)
        .attr('y1', (d) => d.source.y)
        .attr('x2', (d) => d.target.x)
        .attr('y2', (d) => d.target.y);
      nodeEl.attr('transform', (d) => `translate(${d.x},${d.y})`);
    });

    // Center zoom on first render
    svg.call(zoom.transform, d3.zoomIdentity.translate(0, 0).scale(1));

    return () => sim.stop();
  }, [graphData, report, filters]);

  // ── Update visual state for selected/highlighted ───────────────
  useEffect(() => {
    if (!svgRef.current) return;
    d3.select(svgRef.current)
      .selectAll('.node-g circle:first-child')
      .attr('stroke-width', (d) => {
        if (d.id === selectedNode) return 3;
        if (d.id === highlightedNode) return 2.5;
        return 2;
      })
      .attr('stroke-opacity', (d) => {
        if (d.id === selectedNode || d.id === highlightedNode) return 1;
        return 0.4;
      });
  }, [selectedNode, highlightedNode]);

  return <svg ref={svgRef} className="graph-canvas" />;
}
