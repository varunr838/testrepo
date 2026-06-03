// App.jsx — Root component: layout, search bar, filters, export, WebSocket
import { useState, useEffect, useRef, useCallback } from 'react';
import { useRipple } from './useRipple';
import { openWebSocket } from './api';
import { generateMarkdownReport, downloadAsFile } from './exportReport';
import RiskSummaryPanel from './components/RiskSummaryPanel';
import ForceGraph from './components/ForceGraph';
import RightPanel from './components/RightPanel';
import Tooltip from './components/Tooltip';
import GraphFilterBar from './components/GraphFilterBar';
import './index.css';

// ── Default filter state ──────────────────────────────────────────
const defaultFilters = {
  riskTiers: new Set(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']),
  edgeTypes: new Set(['static', 'temporal', 'hidden']),
  maxVisibleDepth: 99,
  coverageHeatmap: false,
};

// ── Graph legend ──────────────────────────────────────────────────
function GraphLegend({ coverageHeatmap }) {
  if (coverageHeatmap) {
    return (
      <div className="legend">
        <div className="legend-item">
          <div className="legend-dot" style={{ background: 'var(--risk-low)', opacity: 1 }} />
          Covered (≥80%)
        </div>
        <div className="legend-item">
          <div className="legend-dot" style={{ background: 'var(--risk-medium)', opacity: 0.6 }} />
          Partial (20-79%)
        </div>
        <div className="legend-item">
          <div className="legend-dot" style={{
            background: 'transparent', border: '2px dashed var(--risk-high)', opacity: 0.4,
            width: 8, height: 8,
          }} />
          Uncovered (&lt;20%)
        </div>
        <div className="legend-item">
          <div className="legend-dot" style={{ background: '#484f58', opacity: 0.3 }} />
          No data
        </div>
      </div>
    );
  }

  return (
    <div className="legend">
      {[
        { label: 'CRITICAL', color: 'var(--risk-critical)' },
        { label: 'HIGH',     color: 'var(--risk-high)' },
        { label: 'MEDIUM',   color: 'var(--risk-medium)' },
        { label: 'LOW',      color: 'var(--risk-low)' },
        { label: 'No data',  color: 'var(--risk-none)' },
      ].map(({ label, color }) => (
        <div className="legend-item" key={label}>
          <div className="legend-dot" style={{ background: color }} />
          {label}
        </div>
      ))}
      <div style={{ borderTop: '1px solid var(--border)', marginTop: 4, paddingTop: 4 }}>
        {[
          { label: 'Static call',   color: '#58a6ff', dash: null },
          { label: 'Temporal',      color: '#f0883e', dash: '5,3' },
          { label: 'Hidden coupling', color: '#f85149', dash: '2,2' },
        ].map(({ label, color, dash }) => (
          <div className="legend-item" key={label}>
            <svg width="20" height="2" style={{ flexShrink: 0 }}>
              <line x1="0" y1="1" x2="20" y2="1"
                stroke={color} strokeWidth="2"
                strokeDasharray={dash || undefined} />
            </svg>
            {label}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function App() {
  const [inputFn, setInputFn] = useState('');
  const [lastFn, setLastFn] = useState('');
  const [wsStatus, setWsStatus] = useState('disconnected');
  const [tooltipInfo, setTooltipInfo] = useState({ nodeId: null, x: 0, y: 0 });
  const [filters, setFilters] = useState(defaultFilters);
  const depthTimerRef = useRef(null);

  const {
    report, graphData, stubs, loading, error,
    selectedNode, setSelectedNode,
    highlightedNode, setHighlightedNode,
    maxDepth, setMaxDepth,
    activeTab, setActiveTab,
    aiNarrative, aiLoading, generateAIReport,
    analyze, updateDepth,
  } = useRipple();

  // ── WebSocket ─────────────────────────────────────────────────
  useEffect(() => {
    let ws;
    try {
      ws = openWebSocket(
        (msg) => {
          if (msg.type === 'complete' && msg.report) {
            setWsStatus('connected');
          } else if (msg.type === 'progress') {
            setWsStatus('loading');
          }
        },
        () => setWsStatus('connected'),
        () => setWsStatus('disconnected'),
      );
    } catch { /* server may not be running */ }
    return () => ws?.close();
  }, []);

  // ── Analyze ───────────────────────────────────────────────────
  const handleAnalyze = useCallback(() => {
    if (!inputFn.trim()) return;
    setLastFn(inputFn.trim());
    analyze(inputFn.trim());
  }, [inputFn, analyze]);

  const handleKeyDown = (e) => { if (e.key === 'Enter') handleAnalyze(); };

  // ── Depth slider — debounced re-analysis ──────────────────────
  const handleDepthChange = (e) => {
    const val = Number(e.target.value);
    setMaxDepth(val);
    clearTimeout(depthTimerRef.current);
    if (lastFn) {
      depthTimerRef.current = setTimeout(() => {
        updateDepth(val, lastFn);
      }, 400);
    }
  };

  // ── Export ─────────────────────────────────────────────────────
  const handleExport = useCallback(() => {
    if (!report) return;
    const md = generateMarkdownReport(report, graphData, stubs, aiNarrative, lastFn);
    downloadAsFile(md, 'ripple-report.md');
  }, [report, graphData, stubs, aiNarrative, lastFn]);

  // ── AI Report ─────────────────────────────────────────────────
  const handleGenerateAI = useCallback(() => {
    if (!lastFn) return;
    generateAIReport(lastFn);
  }, [lastFn, generateAIReport]);

  // ── Node interactions ─────────────────────────────────────────
  const handleNodeClick = useCallback((nodeId) => {
    setSelectedNode(nodeId);
    setActiveTab('detail');
  }, [setSelectedNode, setActiveTab]);

  const handleNodeHover = useCallback((nodeId, x, y) => {
    setTooltipInfo({ nodeId, x: x || 0, y: y || 0 });
  }, []);

  return (
    <div className="app">
      {/* ── Top bar ──────────────────────────────────────────── */}
      <header className="topbar">
        <div className="topbar-logo">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="2"/>
            <path d="M12 2a10 10 0 0110 10"/>
            <path d="M4.93 4.93l3.54 3.54M12 22a10 10 0 01-10-10"/>
            <path d="M19.07 19.07l-3.54-3.54"/>
          </svg>
          Ripple
        </div>

        {/* Search bar */}
        <div className="search-row" style={{ flex: 1, padding: 0, border: 'none', margin: '0 16px' }}>
          <input
            className="search-input"
            placeholder="payments.processor.charge_card"
            value={inputFn}
            onChange={(e) => setInputFn(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <button className="btn primary" onClick={handleAnalyze} disabled={loading || !inputFn.trim()}>
            {loading ? 'Analyzing…' : 'Analyze'}
          </button>
          {report && (
            <button className="btn export-btn" onClick={handleExport} title="Export report as Markdown">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
                stroke="currentColor" strokeWidth="2" style={{ marginRight: 4, verticalAlign: -2 }}>
                <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/>
                <polyline points="7 10 12 15 17 10"/>
                <line x1="12" y1="15" x2="12" y2="3"/>
              </svg>
              Export
            </button>
          )}
        </div>

        <div className="topbar-sep" />

        {/* WS status */}
        <div className="topbar-status">
          <div className={`status-dot ${wsStatus === 'connected' ? 'connected' : wsStatus === 'loading' ? 'loading' : ''}`} />
          {wsStatus === 'connected' ? 'Live' : wsStatus === 'loading' ? 'Updating…' : 'API offline'}
        </div>
      </header>

      {/* ── Main workspace ────────────────────────────────────── */}
      <div className="workspace">
        {/* Left: risk summary */}
        <RiskSummaryPanel
          report={report}
          onFunctionClick={(fn) => { setInputFn(fn); handleNodeClick(fn); }}
        />

        {/* Centre: D3 graph */}
        <div className="graph-container">
          {/* Depth slider */}
          <div className="slider-row" style={{
            position: 'absolute', top: 0, left: 0, right: 0,
            background: 'rgba(13,17,23,0.85)', backdropFilter: 'blur(4px)',
            zIndex: 4, borderBottom: '1px solid var(--border)'
          }}>
            <span className="slider-label">Max Depth</span>
            <input
              type="range" min="1" max="10" value={maxDepth}
              className="slider"
              onChange={handleDepthChange}
            />
            <span className="slider-value">{maxDepth}</span>
            {report && (
              <span style={{ fontSize: 11, color: 'var(--text-muted)', marginLeft: 12 }}>
                {report.total_affected} functions affected
              </span>
            )}
          </div>

          {/* Filter bar */}
          {graphData?.nodes?.length > 0 && (
            <div style={{
              position: 'absolute', top: 44, left: 0, right: 0, zIndex: 4,
            }}>
              <GraphFilterBar filters={filters} onFilterChange={setFilters} />
            </div>
          )}

          {/* Error banner */}
          {error && (
            <div style={{
              position: 'absolute', top: graphData?.nodes?.length > 0 ? 88 : 44, left: 0, right: 0, zIndex: 4,
              background: 'rgba(248,81,73,0.15)', borderBottom: '1px solid var(--risk-high)',
              padding: '8px 16px', fontSize: 13, color: 'var(--risk-high)',
            }}>
              ⚠ {error}
            </div>
          )}

          {/* Graph */}
          {graphData?.nodes?.length > 0 ? (
            <ForceGraph
              graphData={graphData}
              report={report}
              selectedNode={selectedNode}
              highlightedNode={highlightedNode}
              onNodeClick={handleNodeClick}
              onNodeHover={handleNodeHover}
              filters={filters}
            />
          ) : graphData ? (
            <div className="empty-state" style={{ height: '100%' }}>
              <svg width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
              </svg>
              <p style={{ fontSize: 15, color: 'var(--text-secondary)' }}>Function not found</p>
              <p>The function <strong style={{ fontFamily: 'JetBrains Mono', color: 'var(--text-primary)' }}>{lastFn}</strong> was not found in the parsed codebase.</p>
            </div>
          ) : !loading && (
            <div className="empty-state" style={{ height: '100%' }}>
              <svg width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1">
                <circle cx="5" cy="12" r="2"/><circle cx="19" cy="5" r="2"/><circle cx="19" cy="19" r="2"/>
                <line x1="7" y1="11.5" x2="17" y2="6"/><line x1="7" y1="12.5" x2="17" y2="18"/>
              </svg>
              <p style={{ fontSize: 15, color: 'var(--text-secondary)' }}>No graph yet</p>
              <p>Type a fully-qualified function name and click <strong>Analyze</strong></p>
            </div>
          )}

          {/* Loading overlay */}
          {loading && (
            <div className="graph-loading-overlay">
              <div className="spinner" />
              <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                Parsing + traversing call graph…
              </div>
            </div>
          )}

          {/* Legend */}
          {graphData && <GraphLegend coverageHeatmap={filters.coverageHeatmap} />}
        </div>

        {/* Right: detail / danger zone / stubs / AI */}
        <RightPanel
          report={report}
          graphData={graphData}
          stubs={stubs}
          selectedNode={selectedNode}
          onNodeClick={handleNodeClick}
          setHighlightedNode={setHighlightedNode}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          aiNarrative={aiNarrative}
          aiLoading={aiLoading}
          onGenerateAI={handleGenerateAI}
        />
      </div>

      {/* Floating tooltip */}
      <Tooltip
        nodeId={tooltipInfo.nodeId}
        x={tooltipInfo.x}
        y={tooltipInfo.y}
        report={report}
        graphData={graphData}
      />
    </div>
  );
}
