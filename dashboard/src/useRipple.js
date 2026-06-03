// useRipple.js — Central state management hook
import { useState, useCallback, useRef } from 'react';
import { analyzeFunction, fetchGraph, fetchStubs, streamAIReport } from './api';

export function useRipple() {
  const [report, setReport] = useState(null);
  const [graphData, setGraphData] = useState(null);
  const [stubs, setStubs] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const [highlightedNode, setHighlightedNode] = useState(null);
  const [maxDepth, setMaxDepth] = useState(6);
  const [activeTab, setActiveTab] = useState('overview');

  // AI report state
  const [aiNarrative, setAiNarrative] = useState('');
  const [aiLoading, setAiLoading] = useState(false);
  const aiAbortRef = useRef(null);

  const analyze = useCallback(async (targetFn, options = {}) => {
    if (!targetFn.trim()) return;
    setLoading(true);
    setError(null);
    setSelectedNode(null);
    setAiNarrative(''); // reset AI report on new analysis

    const opts = { ...options, maxDepth };

    try {
      const [rep, graph, stubText] = await Promise.all([
        analyzeFunction(targetFn, opts),
        fetchGraph(targetFn, opts),
        fetchStubs(targetFn, opts).catch(() => ''),
      ]);
      setReport(rep);
      setGraphData(graph);
      setStubs(stubText);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [maxDepth]);

  // Rerun with a new depth without changing the function
  const updateDepth = useCallback(async (newDepth, targetFn, options = {}) => {
    if (!report) return;
    setMaxDepth(newDepth);
    const opts = { ...options, maxDepth: newDepth };
    try {
      const [rep, graph] = await Promise.all([
        analyzeFunction(targetFn, opts),
        fetchGraph(targetFn, opts),
      ]);
      setReport(rep);
      setGraphData(graph);
    } catch { /* silently ignore depth update errors */ }
  }, [report]);

  // Generate AI risk narrative (streamed)
  const generateAIReport = useCallback((targetFn, options = {}) => {
    // Cancel any in-flight request
    aiAbortRef.current?.abort();
    setAiNarrative('');
    setAiLoading(true);

    const opts = { ...options, maxDepth };
    const controller = streamAIReport(
      targetFn,
      opts,
      (chunk) => setAiNarrative((prev) => prev + chunk),
      () => setAiLoading(false),
      (err) => {
        setAiNarrative((prev) => prev + `\n\n⚠ Error: ${err.message}`);
        setAiLoading(false);
      },
    );
    aiAbortRef.current = controller;
  }, [maxDepth]);

  return {
    report, graphData, stubs, loading, error,
    selectedNode, setSelectedNode,
    highlightedNode, setHighlightedNode,
    maxDepth, setMaxDepth,
    activeTab, setActiveTab,
    aiNarrative, aiLoading, generateAIReport,
    analyze, updateDepth,
  };
}

// ── Derived helpers ───────────────────────────────────────────────

export function getRiskColor(tier) {
  const map = {
    CRITICAL: 'var(--risk-critical)',
    HIGH:     'var(--risk-high)',
    MEDIUM:   'var(--risk-medium)',
    LOW:      'var(--risk-low)',
    NO_DATA:  'var(--risk-none)',
  };
  return map[tier] || '#8b949e';
}

export function getTierCounts(report) {
  if (!report?.risk_scores) return {};
  const counts = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 };
  Object.values(report.risk_scores).forEach((rs) => {
    if (rs.tier in counts) counts[rs.tier]++;
  });
  return counts;
}

export function getDangerZone(report) {
  if (!report?.risk_scores) return [];
  return Object.values(report.risk_scores)
    .filter((rs) => rs.tier === 'CRITICAL' || rs.tier === 'HIGH')
    .sort((a, b) => b.score - a.score);
}

export function parseStubsToBlocks(stubText) {
  if (!stubText) return [];
  const blocks = [];
  const fnPattern = /(?:async\s+)?def\s+(test_\w+)\s*\(/g;
  let match;
  while ((match = fnPattern.exec(stubText)) !== null) {
    const fnName = match[1];
    const start = match.index;
    // find next def or end
    fnPattern.lastIndex = match.index + 1;
    const nextMatch = fnPattern.exec(stubText);
    const end = nextMatch ? nextMatch.index : stubText.length;
    fnPattern.lastIndex = end;
    blocks.push({ name: fnName, code: stubText.slice(start, end).trimEnd() });
  }
  return blocks;
}
