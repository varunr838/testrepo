# Phase 6 Explained — Part 3: Graph Filters (Frontend)

## Overview

Phase 6 adds a **filter toolbar** above the graph that lets users control what they see:
- **Risk tier toggles** — Show/hide nodes by risk level (CRITICAL, HIGH, MEDIUM, LOW)
- **Edge type toggles** — Show/hide edges by type (Static, Temporal, Hidden)
- **Depth collapse** — Only show nodes up to depth N
- **Coverage heatmap** — Visual mode where node appearance reflects test coverage

All filtering happens **in JavaScript, without re-fetching from the API**. The data
stays the same; we just choose what to display.

This part covers two files:
- `dashboard/src/components/GraphFilterBar.jsx` — The filter UI component
- `dashboard/src/components/ForceGraph.jsx` — The D3 graph (updated for filtering)

---

## File 1: `GraphFilterBar.jsx`

### The Full Picture

This component renders a horizontal toolbar with clickable toggle buttons:

```
[ RISK: CRITICAL | HIGH | MEDIUM | LOW ]  |  [ EDGES: Static | Temporal | Hidden ]  |  [ Depth ≤ All ]  |  [ 👁 Coverage ]
```

### Section 1: Constants

```javascript
const RISK_TIERS = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const EDGE_TYPES = [
  { id: 'static', label: 'Static', color: '#58a6ff' },
  { id: 'temporal', label: 'Temporal', color: '#f0883e' },
  { id: 'hidden', label: 'Hidden', color: '#f85149' },
];
```

These arrays define what buttons to render. Instead of writing each button manually,
we loop over these arrays — this is the DRY principle (**D**on't **R**epeat **Y**ourself).

### Section 2: The Component Function

```javascript
export default function GraphFilterBar({ filters, onFilterChange }) {
  const { riskTiers, edgeTypes, maxVisibleDepth, coverageHeatmap } = filters;
```

**Props** are inputs to a React component:
- `filters` — An object containing the current filter state:
  - `riskTiers` — A `Set` of active tiers, e.g. `Set(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'])`
  - `edgeTypes` — A `Set` of active edge types, e.g. `Set(['static', 'temporal', 'hidden'])`
  - `maxVisibleDepth` — A number (e.g. `99` means "show all")
  - `coverageHeatmap` — Boolean (`true` or `false`)
- `onFilterChange` — A callback function to update the parent's state

**Destructuring** (`const { riskTiers, ... } = filters`) extracts individual values
from an object. It's the same as writing:
```javascript
const riskTiers = filters.riskTiers;
const edgeTypes = filters.edgeTypes;
// etc.
```

### Section 3: Toggle Functions

```javascript
const toggleRiskTier = (tier) => {
    const next = new Set(riskTiers);
    if (next.has(tier)) next.delete(tier); else next.add(tier);
    onFilterChange({ ...filters, riskTiers: next });
};
```

**What is a Set?**

A `Set` is a collection of unique values. Unlike an array, you can't have duplicates:
```javascript
const s = new Set(['A', 'B', 'C']);
s.has('A')     // true
s.delete('A')  // removes 'A'
s.add('D')     // adds 'D'
```

**How the toggle works:**

1. Create a **copy** of the current set (`new Set(riskTiers)`) — we never mutate
   the original in React!
2. If the tier is already in the set → remove it (turn OFF)
3. If the tier is NOT in the set → add it (turn ON)
4. Call `onFilterChange` with the updated filter state

**What is `{ ...filters, riskTiers: next }`?**

The spread operator (`...`) copies all properties from `filters` into a new object,
then overrides `riskTiers` with the new value. It's called an **immutable update** —
we create a new object instead of modifying the old one.

### Section 4: Rendering Toggle Buttons

```javascript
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
```

**What does `.map()` do?**

`.map()` transforms each item in an array into something else. Here, it turns each
tier string into a `<button>` element:

```
['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
    ↓ .map()
[<button>CRITICAL</button>, <button>HIGH</button>, ...]
```

**Dynamic CSS:**

- `className={`filter-chip ${riskTiers.has(tier) ? 'active' : ''}`}` — Adds the
  `active` CSS class when the tier is turned on. The ternary operator `? :` is
  like a mini if-else.

- `style={{ '--chip-color': getRiskColor(tier) }}` — Sets a **CSS custom property**
  (variable) that the stylesheet uses for the button's glow colour.

### Section 5: Depth Selector

```javascript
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
```

A dropdown `<select>` element. When the user picks a depth, `setDepth` fires with
the selected value. `value={99}` for "All" means "show all depths" — since no real
graph will have 99 levels of nesting.

---

## File 2: `ForceGraph.jsx` — Filter + Heatmap Logic

The ForceGraph component was updated to accept a `filters` prop and use it to
filter nodes/edges before rendering.

### Section 1: New Props

```javascript
export default function ForceGraph({
    graphData, report, selectedNode, highlightedNode,
    onNodeClick, onNodeHover,
    filters,       // ← NEW in Phase 6
}) {
```

### Section 2: Coverage Ratio Helper

```javascript
const getCoverageRatio = useCallback((nodeId) => {
    const rs = report?.risk_scores?.[nodeId];
    if (!rs) return null;
    const tier = rs.coverage_tier;
    if (tier === 'COVERED') return 1.0;
    if (tier === 'PARTIAL') return 0.5;
    if (tier === 'UNCOVERED') return 0.1;
    return null; // NO_DATA
}, [report]);
```

This converts a text coverage tier to a number (0-1) for use in visual opacity:
- `COVERED` → 1.0 (fully opaque)
- `PARTIAL` → 0.5 (half transparent)
- `UNCOVERED` → 0.1 (nearly invisible)
- `NO_DATA` → null (grey, very faded)

`useCallback` ensures this function is only recreated when `report` changes,
which is a React performance optimization.

### Section 3: Applying Filters (The Core Logic)

Inside the `useEffect` that builds the D3 simulation:

```javascript
// ── Apply filters ──────────────────────────────────────────────
const riskTiers = filters?.riskTiers;
const edgeTypes = filters?.edgeTypes;
const maxVisibleDepth = filters?.maxVisibleDepth ?? 99;
const heatmap = filters?.coverageHeatmap ?? false;

let nodes = (graphData.nodes || []).map((n) => ({ ...n }));
let edges = (graphData.edges || [])
    .filter(...)
    .map((e) => ({ ...e }));
```

**The `??` operator** (nullish coalescing): Returns the right side only if the left
is `null` or `undefined`. Unlike `||`, it doesn't trigger for `0` or `false`.
Example: `undefined ?? 99` → `99`, but `0 ?? 99` → `0`.

**Why `let` instead of `const`?** We'll be reassigning these variables below
(filtering creates new arrays). `const` doesn't allow reassignment; `let` does.

### Step 1: Filter by risk tier

```javascript
if (riskTiers && riskTiers.size < 4) {
    const allTiers = new Set([...riskTiers, 'NO_DATA']);
    nodes = nodes.filter((n) => {
        const tier = getRiskTier(n.id);
        return allTiers.has(tier);
    });
}
```

- Only filter if less than all 4 tiers are selected (otherwise show everything)
- Always include `NO_DATA` nodes — they don't have risk scores yet
- `.filter()` creates a new array containing only items where the callback returns `true`

### Step 2: Filter by depth

```javascript
if (maxVisibleDepth < 99) {
    nodes = nodes.filter((n) => (n.depth ?? 0) <= maxVisibleDepth);
}
```

Remove nodes deeper than the user's chosen depth. `n.depth ?? 0` means: if the node
has no depth info, treat it as depth 0 (the root function).

### Step 3: Rebuild valid node set and filter edges

```javascript
const validIds = new Set(nodes.map((n) => n.id));

edges = edges.filter((e) => {
    const srcId = typeof e.source === 'object' ? e.source.id : e.source;
    const tgtId = typeof e.target === 'object' ? e.target.id : e.target;
    if (!validIds.has(srcId) || !validIds.has(tgtId)) return false;
    if (edgeTypes && edgeTypes.size < 3) {
        return edgeTypes.has(getEdgeFilterType(e.edge_type));
    }
    return true;
});
```

After removing nodes, some edges would point to nodes that no longer exist.
This step removes those orphan edges AND filters by edge type.

**Why `typeof e.source === 'object'`?** D3's force simulation replaces string IDs
with object references during simulation. Before simulation runs, `e.source` is
a string like `"payments.charge"`. After simulation, it becomes `{ id: "payments.charge", x: 100, y: 200 }`.
This check handles both cases.

### Section 4: Coverage Heatmap Mode

When the user toggles the heatmap, node appearance changes dramatically:

```javascript
nodeEl.append('circle')
    .attr('fill', (d) => {
        if (heatmap) {
            const ratio = getCoverageRatio(d.id);
            if (ratio === null) return '#484f58';     // grey for NO_DATA
            if (ratio >= 0.8) return 'var(--risk-low)';   // green
            if (ratio >= 0.2) return 'var(--risk-medium)'; // yellow
            return 'var(--risk-high)';                     // red
        }
        return getRiskColor(getRiskTier(d.id));  // normal mode
    })
    .attr('fill-opacity', (d) => {
        if (heatmap) {
            const ratio = getCoverageRatio(d.id);
            if (ratio === null) return 0.25;   // very faded
            return Math.max(0.15, ratio);      // opacity = coverage %
        }
        return 0.85;  // normal mode
    })
    .attr('stroke-dasharray', (d) => {
        if (heatmap) {
            const ratio = getCoverageRatio(d.id);
            return (ratio !== null && ratio < 0.2) ? '4,2' : null;
        }
        return null;
    })
```

**Visual encoding in heatmap mode:**
- **Fill color**: Green (covered) → Yellow (partial) → Red (uncovered) → Grey (no data)
- **Opacity**: Coverage % directly controls transparency. A fully-tested function is
  solid; an untested function is nearly invisible.
- **Stroke dasharray**: Uncovered nodes get a **dashed red border** (`4,2` = 4px dash,
  2px gap). This makes them visually alarming even when faded.

### Section 5: Legend Updates

The legend in `App.jsx` also switches based on heatmap mode:

```javascript
function GraphLegend({ coverageHeatmap }) {
    if (coverageHeatmap) {
        return (
            <div className="legend">
                <div className="legend-item">Covered (≥80%)</div>
                <div className="legend-item">Partial (20-79%)</div>
                <div className="legend-item">Uncovered (<20%)</div>
                <div className="legend-item">No data</div>
            </div>
        );
    }
    // ... normal risk legend ...
}
```

The legend component receives a boolean prop and conditionally renders the
appropriate legend. This is called **conditional rendering** in React.

---

## How Filtering Works (Data Flow)

```
App.jsx
  ├── [filters state] = { riskTiers, edgeTypes, maxVisibleDepth, coverageHeatmap }
  │
  ├── <GraphFilterBar filters={filters} onFilterChange={setFilters} />
  │       User clicks a chip → toggleRiskTier('HIGH')
  │       → creates new filter state → calls setFilters()
  │       → App re-renders
  │
  └── <ForceGraph graphData={graphData} filters={filters} ... />
          Receives updated filters
          → filters nodes/edges in useEffect
          → rebuilds D3 simulation with filtered data
          → graph re-renders with fewer nodes
```

**Key insight**: The graph data from the API never changes. Filtering only changes
which subset of that data we visualize. This means toggling a filter is instant —
no network requests needed.

---

## Key Concepts for Beginners

| Concept | What It Means |
|---------|---------------|
| **Set** | A collection of unique values — great for toggles (add/remove items) |
| **Immutable update** | Creating a new object instead of modifying the old one (React requires this) |
| **Conditional rendering** | Showing different UI based on a boolean condition |
| **`??` (nullish coalescing)** | Returns right side only if left is null/undefined |
| **`.filter()`** | Creates a new array with only items passing a test |
| **`.map()`** | Transforms each item in an array into something else |
| **CSS custom properties** | Variables set in JavaScript, used in CSS (e.g. `--chip-color`) |
| **DRY principle** | Don't Repeat Yourself — use loops and data arrays instead of copy-pasting |
