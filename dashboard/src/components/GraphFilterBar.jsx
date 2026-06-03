// GraphFilterBar.jsx — Filter toolbar for risk tiers, edge types, depth, and coverage heatmap
import { getRiskColor } from '../useRipple';

const RISK_TIERS = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const EDGE_TYPES = [
  { id: 'static', label: 'Static', color: '#58a6ff' },
  { id: 'temporal', label: 'Temporal', color: '#f0883e' },
  { id: 'hidden', label: 'Hidden', color: '#f85149' },
];

export default function GraphFilterBar({ filters, onFilterChange }) {
  const { riskTiers, edgeTypes, maxVisibleDepth, coverageHeatmap } = filters;

  const toggleRiskTier = (tier) => {
    const next = new Set(riskTiers);
    if (next.has(tier)) next.delete(tier); else next.add(tier);
    onFilterChange({ ...filters, riskTiers: next });
  };

  const toggleEdgeType = (type) => {
    const next = new Set(edgeTypes);
    if (next.has(type)) next.delete(type); else next.add(type);
    onFilterChange({ ...filters, edgeTypes: next });
  };

  const toggleHeatmap = () => {
    onFilterChange({ ...filters, coverageHeatmap: !coverageHeatmap });
  };

  const setDepth = (val) => {
    onFilterChange({ ...filters, maxVisibleDepth: Number(val) });
  };

  return (
    <div className="filter-bar">
      {/* Risk tier toggles */}
      <div className="filter-group">
        <span className="filter-group-label">Risk</span>
        {RISK_TIERS.map((tier) => (
          <button
            key={tier}
            className={`filter-chip ${riskTiers.has(tier) ? 'active' : ''}`}
            style={{
              '--chip-color': getRiskColor(tier),
              borderColor: riskTiers.has(tier) ? getRiskColor(tier) : undefined,
            }}
            onClick={() => toggleRiskTier(tier)}
          >
            {tier}
          </button>
        ))}
      </div>

      <div className="filter-sep" />

      {/* Edge type toggles */}
      <div className="filter-group">
        <span className="filter-group-label">Edges</span>
        {EDGE_TYPES.map(({ id, label, color }) => (
          <button
            key={id}
            className={`filter-chip ${edgeTypes.has(id) ? 'active' : ''}`}
            style={{
              '--chip-color': color,
              borderColor: edgeTypes.has(id) ? color : undefined,
            }}
            onClick={() => toggleEdgeType(id)}
          >
            <svg width="14" height="2" style={{ marginRight: 3 }}>
              <line x1="0" y1="1" x2="14" y2="1" stroke={color} strokeWidth="2"
                strokeDasharray={id === 'temporal' ? '3,2' : id === 'hidden' ? '1,1' : undefined} />
            </svg>
            {label}
          </button>
        ))}
      </div>

      <div className="filter-sep" />

      {/* Depth collapse */}
      <div className="filter-group">
        <span className="filter-group-label">Depth ≤</span>
        <select
          className="filter-select"
          value={maxVisibleDepth}
          onChange={(e) => setDepth(e.target.value)}
        >
          {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((d) => (
            <option key={d} value={d}>{d}</option>
          ))}
          <option value={99}>All</option>
        </select>
      </div>

      <div className="filter-sep" />

      {/* Coverage heatmap */}
      <button
        className={`filter-chip heatmap-chip ${coverageHeatmap ? 'active' : ''}`}
        style={{ '--chip-color': '#a371f7' }}
        onClick={toggleHeatmap}
      >
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="2">
          <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
        Coverage
      </button>
    </div>
  );
}
