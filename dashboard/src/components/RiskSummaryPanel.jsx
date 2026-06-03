// RiskSummaryPanel.jsx — Left panel: overall risk ring + tier breakdown
import { useMemo } from 'react';
import { getTierCounts, getRiskColor } from '../useRipple';

const TIER_COLORS = {
  CRITICAL: 'var(--risk-critical)',
  HIGH:     'var(--risk-high)',
  MEDIUM:   'var(--risk-medium)',
  LOW:      'var(--risk-low)',
};

function RiskRing({ counts, total }) {
  const R = 52, CX = 70, CY = 70, STROKE = 10;
  const circumference = 2 * Math.PI * R;

  const tiers = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
  let offset = 0;

  const arcs = tiers.map((tier) => {
    const pct = total > 0 ? (counts[tier] || 0) / total : 0;
    const len = pct * circumference;
    const arc = { tier, offset, len };
    offset += len;
    return arc;
  });

  const maxTier = tiers.find((t) => counts[t] > 0) || 'LOW';

  return (
    <div className="summary-ring-wrap">
      <svg width={140} height={140}>
        <circle cx={CX} cy={CY} r={R}
          fill="none" stroke="var(--border)" strokeWidth={STROKE} />
        {arcs.map(({ tier, offset: off, len }) => len > 0 && (
          <circle key={tier}
            cx={CX} cy={CY} r={R}
            fill="none"
            stroke={TIER_COLORS[tier]}
            strokeWidth={STROKE}
            strokeDasharray={`${len} ${circumference - len}`}
            strokeDashoffset={-off + circumference * 0.25}
            strokeLinecap="round"
            style={{ transition: 'stroke-dasharray 0.6s ease' }}
          />
        ))}
      </svg>
      <div className="summary-ring-label">
        <div className="ring-count" style={{ color: TIER_COLORS[maxTier] }}>{total}</div>
        <div className="ring-sub">functions</div>
      </div>
    </div>
  );
}

export default function RiskSummaryPanel({ report, onFunctionClick }) {
  const counts = useMemo(() => getTierCounts(report), [report]);
  const total = report?.total_affected ?? 0;
  const changed = report?.changed_functions?.length ?? 0;

  const overallTier = useMemo(() => {
    if (counts.CRITICAL > 0) return 'CRITICAL';
    if (counts.HIGH > 0) return 'HIGH';
    if (counts.MEDIUM > 0) return 'MEDIUM';
    if (counts.LOW > 0) return 'LOW';
    return 'NO_DATA';
  }, [counts]);

  const noData = useMemo(() => {
    if (!report?.risk_scores) return 0;
    return Object.values(report.risk_scores)
      .filter((rs) => rs.coverage_tier === 'UNCOVERED' || rs.coverage_tier === 'NO_DATA').length;
  }, [report]);

  if (!report) {
    return (
      <div className="panel">
        <div className="panel-header"><span className="panel-title">Risk Summary</span></div>
        <div className="empty-state">
          <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="12" cy="12" r="10"/><path d="M12 8v4m0 4h.01"/>
          </svg>
          <p>Enter a function name above<br/>to see its impact</p>
        </div>
      </div>
    );
  }

  return (
    <div className="panel">
      <div className="panel-header">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <span className="panel-title">Risk Summary</span>
          <span className={`risk-badge ${overallTier}`}>{overallTier}</span>
        </div>
      </div>

      <RiskRing counts={counts} total={total} />

      <div className="summary-stats">
        {['CRITICAL','HIGH','MEDIUM','LOW'].map((tier) => (
          <div className="stat-card" key={tier}>
            <div className="stat-card-value" style={{ color: TIER_COLORS[tier] }}>
              {counts[tier] || 0}
            </div>
            <div className="stat-card-label">{tier}</div>
          </div>
        ))}
      </div>

      <div style={{ padding: '0 12px 12px' }}>
        <div className="detail-section">
          <div className="detail-section-title">Details</div>
          <div className="detail-row">
            <span className="detail-key">Changed functions</span>
            <span className="detail-val">{changed}</span>
          </div>
          <div className="detail-row">
            <span className="detail-key">Blast radius</span>
            <span className="detail-val">{total}</span>
          </div>
          <div className="detail-row">
            <span className="detail-key">Test gaps</span>
            <span className="detail-val" style={{ color: noData > 0 ? 'var(--risk-high)' : 'var(--risk-low)' }}>
              {noData}
            </span>
          </div>
          <div className="detail-row">
            <span className="detail-key">Generated</span>
            <span className="detail-val" style={{ fontSize: '11px' }}>
              {report.generated_at?.slice(0, 19).replace('T', ' ')}
            </span>
          </div>
        </div>

        {/* Changed functions list */}
        <div className="detail-section">
          <div className="detail-section-title">Changed ({changed})</div>
          {(report.changed_functions || []).map((fn) => (
            <div key={fn}
              className="fn-row"
              onClick={() => onFunctionClick(fn)}
              title={fn}
            >
              <div className="fn-name">{fn}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
