// Tooltip.jsx — Floating tooltip for graph node hover
import { useEffect, useState } from 'react';
import { getRiskColor } from '../useRipple';

export default function Tooltip({ nodeId, x, y, report, graphData }) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (nodeId) setVisible(true);
    else setVisible(false);
  }, [nodeId]);

  if (!nodeId || !visible) return null;

  const rs = report?.risk_scores?.[nodeId];
  const graphNode = graphData?.nodes?.find((n) => n.id === nodeId);
  const fanIn = rs?.node?.fan_in ?? graphNode?.fan_in ?? '?';
  const depth = rs?.node?.depth ?? '?';
  const tier = rs?.tier || 'NO_DATA';
  const score = rs?.score;
  const file = (rs?.node?.file || graphNode?.file || '').split(/[\\/]/).pop();

  // Keep tooltip within viewport
  const OFFSET = 14;
  const left = Math.min(x + OFFSET, window.innerWidth - 300);
  const top = Math.min(y + OFFSET, window.innerHeight - 160);

  return (
    <div className="tooltip" style={{ left, top, opacity: visible ? 1 : 0 }}>
      <div className="tooltip-title">{nodeId.split('.').pop()}</div>
      <div className="tooltip-row" style={{ fontSize: 10, color: 'var(--text-muted)', marginBottom: 6 }}>
        {nodeId}
      </div>
      {file && <div className="tooltip-row">📄 {file}</div>}
      <div className="tooltip-row">
        Depth: <strong>{depth}</strong> &nbsp;|&nbsp; Fan-In: <strong>{fanIn}</strong>
      </div>
      <div className="tooltip-row" style={{ marginTop: 4 }}>
        <span style={{
          display: 'inline-block',
          padding: '1px 7px',
          borderRadius: 10,
          background: `${getRiskColor(tier)}22`,
          color: getRiskColor(tier),
          fontWeight: 600,
          fontSize: 11,
        }}>{tier}</span>
        {score !== undefined && (
          <span style={{ marginLeft: 8, fontSize: 11, color: 'var(--text-secondary)' }}>
            score: {(score * 100).toFixed(0)}%
          </span>
        )}
      </div>
    </div>
  );
}
