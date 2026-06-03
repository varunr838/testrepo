// RightPanel.jsx — Right panel: node detail, danger zone, test stubs, AI report tabs
import { useState, useEffect } from 'react';
import { getDangerZone, getRiskColor, parseStubsToBlocks } from '../useRipple';
import Prism from 'prismjs';
import 'prismjs/components/prism-python';
import 'prismjs/themes/prism-tomorrow.css';

// ── ScoreBar ──────────────────────────────────────────────────────
function ScoreBar({ score, tier }) {
  const color = getRiskColor(tier);
  return (
    <div className="score-bar-wrap">
      <div className="score-bar-track">
        <div className="score-bar-fill"
          style={{ width: `${Math.round(score * 100)}%`, background: color }} />
      </div>
      <span className="score-bar-label">{(score * 100).toFixed(0)}%</span>
    </div>
  );
}

// ── NodeDetail ────────────────────────────────────────────────────
function NodeDetail({ nodeId, report, graphData, onNodeClick }) {
  if (!nodeId) {
    return (
      <div className="empty-state">
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>
        </svg>
        <p>Click a node in the graph<br/>to see details</p>
      </div>
    );
  }

  const rs = report?.risk_scores?.[nodeId];
  const graphNode = graphData?.nodes?.find((n) => n.id === nodeId);

  // Who calls this node?
  const callers = (graphData?.edges || [])
    .filter((e) => {
      const target = typeof e.target === 'object' ? e.target.id : e.target;
      return target === nodeId;
    })
    .map((e) => typeof e.source === 'object' ? e.source.id : e.source)
    .slice(0, 8);

  const file = rs?.node?.file || graphNode?.file || '—';
  const lineStart = rs?.node?.line_start || graphNode?.line_start || '—';
  const lineEnd = rs?.node?.line_end || graphNode?.line_end || '—';
  const fanIn = rs?.node?.fan_in ?? rs?.fan_in ?? graphNode?.fan_in ?? '—';
  const depth = rs?.node?.depth ?? rs?.depth ?? graphNode?.depth ?? '—';

  return (
    <div className="panel-body">
      {/* Function name */}
      <div style={{ marginBottom: 14 }}>
        <div style={{ fontFamily: 'JetBrains Mono', fontSize: 12, wordBreak: 'break-all',
          color: 'var(--text-primary)', marginBottom: 6 }}>{nodeId}</div>
        {rs && <span className={`risk-badge ${rs.tier}`}>{rs.tier}</span>}
      </div>

      {/* Risk breakdown */}
      {rs && (
        <div className="detail-section">
          <div className="detail-section-title">Risk Score</div>
          <ScoreBar score={rs.score} tier={rs.tier} />
          <div style={{ marginTop: 8 }}>
            {(rs.explanation || []).map((line, i) => (
              <div key={i} style={{ fontSize: 11, color: 'var(--text-secondary)',
                padding: '3px 0', display: 'flex', gap: 6 }}>
                <span style={{ color: getRiskColor(rs.tier), flexShrink: 0 }}>→</span>
                <span>{line}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Location */}
      <div className="detail-section">
        <div className="detail-section-title">Location</div>
        <div className="detail-row">
          <span className="detail-key">File</span>
          <span className="detail-val" style={{ fontSize: 11, maxWidth: 180,
            overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
            title={file}>{file.split(/[\\/]/).pop()}</span>
        </div>
        <div className="detail-row">
          <span className="detail-key">Lines</span>
          <span className="detail-val">{lineStart}–{lineEnd}</span>
        </div>
        <div className="detail-row">
          <span className="detail-key">Depth</span>
          <span className="detail-val">{depth}</span>
        </div>
        <div className="detail-row">
          <span className="detail-key">Fan-In</span>
          <span className="detail-val">{fanIn}</span>
        </div>
        {rs && (
          <div className="detail-row">
            <span className="detail-key">Coverage</span>
            <span className="detail-val" style={{
              color: rs.coverage_tier === 'COVERED' ? 'var(--risk-low)'
                : rs.coverage_tier === 'UNCOVERED' ? 'var(--risk-high)'
                : 'var(--risk-medium)'
            }}>{rs.coverage_tier}</span>
          </div>
        )}
      </div>

      {/* Callers */}
      {callers.length > 0 && (
        <div className="detail-section">
          <div className="detail-section-title">Called by ({callers.length})</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
            {callers.map((c) => (
              <span key={c} className="caller-chip" onClick={() => onNodeClick(c)} title={c}>
                {c.split('.').pop()}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ── DangerZone ────────────────────────────────────────────────────
function DangerZone({ report, onFunctionClick, setHighlightedNode }) {
  const items = getDangerZone(report);

  if (!items.length) {
    return (
      <div className="empty-state">
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"/>
        </svg>
        <p>No CRITICAL or HIGH risk<br/>functions in blast radius</p>
      </div>
    );
  }

  return (
    <div className="panel-body">
      {items.map((rs, i) => {
        const name = rs.qualified_name || rs.node?.qualified_name || '';
        const file = (rs.node?.file || '').split(/[\\/]/).pop();
        return (
          <div key={name || i}
            className="fn-row critical"
            onClick={() => onFunctionClick(name)}
            onMouseEnter={() => setHighlightedNode(name)}
            onMouseLeave={() => setHighlightedNode(null)}
          >
            <div className="fn-name">{name}</div>
            <div className="fn-meta">
              <span className="fn-file">{file}</span>
              <span className={`risk-badge ${rs.tier}`}>{rs.tier}</span>
            </div>
            <ScoreBar score={rs.score} tier={rs.tier} />
            {(rs.explanation || []).slice(0, 1).map((line, j) => (
              <div key={j} style={{ fontSize: 11, color: 'var(--text-secondary)' }}>→ {line}</div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

// ── TestGaps ──────────────────────────────────────────────────────
function CopyBtn({ code }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard.writeText(code).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };
  return (
    <button className={`copy-btn ${copied ? 'copied' : ''}`} onClick={copy}>
      {copied ? '✓ Copied' : 'Copy'}
    </button>
  );
}

function CodeBlock({ name, code }) {
  useEffect(() => { Prism.highlightAll(); }, [code]);
  return (
    <div className="code-block-wrap">
      <div className="code-block-header">
        <span className="code-block-fn">{name}</span>
        <CopyBtn code={code} />
      </div>
      <pre><code className="language-python">{code}</code></pre>
    </div>
  );
}

function TestGaps({ stubs }) {
  const blocks = parseStubsToBlocks(stubs);

  if (!blocks.length) {
    return (
      <div className="empty-state">
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414A1 1 0 0120 9.414V19a2 2 0 01-2 2z"/>
        </svg>
        <p>Run with <code style={{ fontFamily: 'JetBrains Mono', fontSize: 11 }}>--coverage-xml</code><br/>
        to generate test stubs</p>
      </div>
    );
  }

  return (
    <div className="panel-body">
      <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 10 }}>
        {blocks.length} test stub{blocks.length !== 1 ? 's' : ''} generated for uncovered critical paths
      </div>
      {blocks.map((b) => (
        <CodeBlock key={b.name} name={b.name} code={b.code} />
      ))}
    </div>
  );
}

// ── AIReport ──────────────────────────────────────────────────────
function AIReport({ aiNarrative, aiLoading, onGenerate, hasReport }) {
  if (!hasReport) {
    return (
      <div className="empty-state">
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M9.663 17h4.674M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"/>
        </svg>
        <p>Run an analysis first,<br/>then generate an AI report</p>
      </div>
    );
  }

  return (
    <div className="panel-body">
      {!aiNarrative && !aiLoading && (
        <div style={{ textAlign: 'center', padding: '20px 0' }}>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)', marginBottom: 16 }}>
            Generate an AI-powered risk assessment for the top high-risk functions.
          </p>
          <button className="btn primary" onClick={onGenerate}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
              stroke="currentColor" strokeWidth="2" style={{ marginRight: 6, verticalAlign: -2 }}>
              <path d="M9.663 17h4.674M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"/>
            </svg>
            Generate AI Report
          </button>
        </div>
      )}

      {(aiNarrative || aiLoading) && (
        <div className="ai-report-body">
          <div className="ai-report-header">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
              stroke="var(--accent)" strokeWidth="2">
              <path d="M9.663 17h4.674M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"/>
            </svg>
            <span>AI Risk Assessment</span>
            {aiLoading && <span className="ai-loading-dot">●</span>}
          </div>
          <div className="ai-report-text">
            {aiNarrative}
            {aiLoading && <span className="ai-cursor">▊</span>}
          </div>
          {!aiLoading && aiNarrative && (
            <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
              <CopyBtn code={aiNarrative} />
              <button className="btn" onClick={onGenerate} style={{ fontSize: 11 }}>
                Regenerate
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Main export ───────────────────────────────────────────────────
export default function RightPanel({
  report, graphData, stubs,
  selectedNode, onNodeClick, setHighlightedNode,
  activeTab, setActiveTab,
  aiNarrative, aiLoading, onGenerateAI,
}) {
  const dangerCount = getDangerZone(report).length;
  const stubBlocks = parseStubsToBlocks(stubs).length;

  const tabs = [
    { id: 'detail',  label: 'Node Detail' },
    { id: 'danger',  label: `Danger Zone ${dangerCount ? `(${dangerCount})` : ''}` },
    { id: 'stubs',   label: `Test Gaps ${stubBlocks ? `(${stubBlocks})` : ''}` },
    { id: 'ai',      label: '✨ AI Report' },
  ];

  return (
    <div className="panel" style={{ borderRight: 'none', borderLeft: '1px solid var(--border)' }}>
      <div className="panel-header" style={{ padding: '0 0 0 0', paddingTop: 0 }}>
        <div className="tabs">
          {tabs.map((t) => (
            <div key={t.id}
              className={`tab ${activeTab === t.id ? 'active' : ''}`}
              onClick={() => setActiveTab(t.id)}>
              {t.label}
            </div>
          ))}
        </div>
      </div>

      {activeTab === 'detail' && (
        <NodeDetail
          nodeId={selectedNode}
          report={report}
          graphData={graphData}
          onNodeClick={onNodeClick}
        />
      )}
      {activeTab === 'danger' && (
        <DangerZone
          report={report}
          onFunctionClick={(fn) => { onNodeClick(fn); setActiveTab('detail'); }}
          setHighlightedNode={setHighlightedNode}
        />
      )}
      {activeTab === 'stubs' && <TestGaps stubs={stubs} />}
      {activeTab === 'ai' && (
        <AIReport
          aiNarrative={aiNarrative}
          aiLoading={aiLoading}
          onGenerate={onGenerateAI}
          hasReport={!!report}
        />
      )}
    </div>
  );
}
