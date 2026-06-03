# Phase 6 Explained — Part 5: State Management, API Client, and Wiring

## Overview

This final part explains how everything connects:
- `dashboard/src/api.js` — The new SSE streaming function
- `dashboard/src/useRipple.js` — AI state management additions
- `dashboard/src/App.jsx` — Wiring filters, export, and AI report together
- `dashboard/src/index.css` — New CSS styles
- `dashboard/vite.config.js` — Proxy configuration
- `ripple/pyproject.toml` — New dependency

---

## File 1: `api.js` — SSE Streaming Client

### The New Function: `streamAIReport`

```javascript
export function streamAIReport(targetFunction, options = {}, onChunk, onDone, onError) {
  const params = new URLSearchParams({
    function: targetFunction,
    path: options.projectPath || '.',
    depth: String(options.maxDepth || 6),
  });

  const controller = new AbortController();

  fetch(`${BASE}/ai-report?${params}`, { signal: controller.signal })
    .then(async (res) => {
      if (!res.ok) throw new Error(`API error ${res.status}`);

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          try {
            const payload = JSON.parse(line.slice(6));
            if (payload.done) { onDone?.(); return; }
            if (payload.text) { onChunk?.(payload.text); }
          } catch { /* skip malformed */ }
        }
      }
      onDone?.();
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError?.(err);
    });

  return controller;
}
```

### Deep dive: How SSE Reading Works

**Why not use `EventSource`?**

The browser has a built-in `EventSource` API for SSE, but it's limited: it only
supports GET requests and doesn't let you set custom headers. Using `fetch()` +
`ReadableStream` gives us full control.

**Step 1: Create an AbortController**

```javascript
const controller = new AbortController();
```

An `AbortController` lets you **cancel** a fetch request mid-stream. If the user
navigates away or starts a new generation, we call `controller.abort()` to stop
the old request.

**Step 2: Start the fetch**

```javascript
fetch(`${BASE}/ai-report?${params}`, { signal: controller.signal })
```

`signal: controller.signal` connects the abort controller to this fetch. If
`controller.abort()` is called, the fetch immediately stops.

**Step 3: Get a stream reader**

```javascript
const reader = res.body.getReader();
const decoder = new TextDecoder();
let buffer = '';
```

- `res.body` is a `ReadableStream` — the raw bytes arriving from the server
- `.getReader()` gives us a reader object that can read chunks on demand
- `TextDecoder` converts raw bytes to text strings
- `buffer` holds incomplete lines between reads

**Step 4: Read loop**

```javascript
while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
```

`reader.read()` returns `{ done, value }`:
- `done: true` — stream ended
- `value` — a `Uint8Array` (raw bytes) of the latest chunk

`decoder.decode(value, { stream: true })` converts bytes to a string. The
`stream: true` option tells the decoder "more data is coming, so don't close
multi-byte characters yet" (important for non-ASCII characters like emoji).

**Step 5: Parse SSE lines**

```javascript
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
            const payload = JSON.parse(line.slice(6));
            if (payload.done) { onDone?.(); return; }
            if (payload.text) { onChunk?.(payload.text); }
        } catch { /* skip malformed */ }
    }
```

SSE messages look like: `data: {"text": "word"}\n\n`

The tricky part: a chunk from the server might contain partial lines. For example:

```
Chunk 1: "data: {\"text\": \"The\"}\n\ndata: {\"text\": \" m"
Chunk 2: "ost\"}\n\n"
```

Our buffering logic handles this:
1. Add new data to `buffer`
2. Split by `\n` — complete lines go into the `lines` array
3. `lines.pop()` removes the LAST element (which might be incomplete) and saves it
   as the new `buffer`
4. Process all complete lines

`line.slice(6)` removes the `data: ` prefix (6 characters) to get the JSON payload.

**Step 6: Callback pattern**

```javascript
onChunk?.(payload.text);   // called for each word
onDone?.();                // called when stream ends
onError?.(err);            // called on fetch error
```

The `?.()` syntax is **optional calling** — only calls the function if it exists.
This prevents crashes if a callback wasn't provided.

**Step 7: Return the controller**

```javascript
return controller;
```

The caller (useRipple.js) stores this controller so it can call `controller.abort()`
if needed (e.g. user starts a new generation before the old one finishes).

---

## File 2: `useRipple.js` — AI State Additions

### New State Variables

```javascript
const [aiNarrative, setAiNarrative] = useState('');
const [aiLoading, setAiLoading] = useState(false);
const aiAbortRef = useRef(null);
```

- `aiNarrative` — The accumulated AI text (grows word by word)
- `aiLoading` — Is the AI currently streaming?
- `aiAbortRef` — Stores the `AbortController` from the current stream. A `useRef`
  persists across re-renders without causing them.

### The Generate Function

```javascript
const generateAIReport = useCallback((targetFn, options = {}) => {
    aiAbortRef.current?.abort();    // Cancel any in-flight request
    setAiNarrative('');             // Clear previous narrative
    setAiLoading(true);             // Show loading state

    const opts = { ...options, maxDepth };
    const controller = streamAIReport(
        targetFn,
        opts,
        (chunk) => setAiNarrative((prev) => prev + chunk),  // Append each word
        () => setAiLoading(false),                           // Stream ended
        (err) => {
            setAiNarrative((prev) => prev + `\n\n⚠ Error: ${err.message}`);
            setAiLoading(false);
        },
    );
    aiAbortRef.current = controller;
}, [maxDepth]);
```

**Key detail: `setAiNarrative((prev) => prev + chunk)`**

This is called a **functional update** in React. Instead of setting the new value
directly, we pass a function that receives the previous value and returns the new one.

Why? Because `setAiNarrative` inside a callback might have a **stale closure** —
it would reference the old value of `aiNarrative` from when the function was created.
Using `(prev) => prev + chunk` always gets the latest value.

**Also: Reset on new analysis**

```javascript
const analyze = useCallback(async (targetFn, options = {}) => {
    // ...
    setAiNarrative(''); // Reset AI report when starting new analysis
    // ...
}, [maxDepth]);
```

### Returned State

```javascript
return {
    // ... existing ...
    aiNarrative, aiLoading, generateAIReport,
    // ...
};
```

These are now accessible to any component that calls `useRipple()`.

---

## File 3: `App.jsx` — Wiring Everything Together

### New State: Filters

```javascript
const defaultFilters = {
    riskTiers: new Set(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']),
    edgeTypes: new Set(['static', 'temporal', 'hidden']),
    maxVisibleDepth: 99,
    coverageHeatmap: false,
};

// Inside App():
const [filters, setFilters] = useState(defaultFilters);
```

All four tiers and all three edge types start as ON. Depth is 99 (all).
Heatmap starts OFF.

### New Handler: Export

```javascript
const handleExport = useCallback(() => {
    if (!report) return;
    const md = generateMarkdownReport(report, graphData, stubs, aiNarrative, lastFn);
    downloadAsFile(md, 'ripple-report.md');
}, [report, graphData, stubs, aiNarrative, lastFn]);
```

`useCallback` with a dependency array means: "recreate this function only when
one of these values changes." This is a performance optimization — without it,
React would create a new function on every render.

### New Handler: AI Report

```javascript
const handleGenerateAI = useCallback(() => {
    if (!lastFn) return;
    generateAIReport(lastFn);
}, [lastFn, generateAIReport]);
```

### The Export Button (in topbar)

```javascript
{report && (
    <button className="btn export-btn" onClick={handleExport}
        title="Export report as Markdown">
        <svg>...</svg>
        Export
    </button>
)}
```

Only shown when a report exists (`report &&`). Uses an SVG download icon.

### The Filter Bar (above graph)

```javascript
{graphData?.nodes?.length > 0 && (
    <div style={{ position: 'absolute', top: 44, left: 0, right: 0, zIndex: 4 }}>
        <GraphFilterBar filters={filters} onFilterChange={setFilters} />
    </div>
)}
```

Only shown when there are nodes to filter. Positioned absolutely above the graph,
below the depth slider.

### Passing AI props to RightPanel

```javascript
<RightPanel
    report={report}
    graphData={graphData}
    stubs={stubs}
    selectedNode={selectedNode}
    onNodeClick={handleNodeClick}
    setHighlightedNode={setHighlightedNode}
    activeTab={activeTab}
    setActiveTab={setActiveTab}
    aiNarrative={aiNarrative}           // ← NEW
    aiLoading={aiLoading}               // ← NEW
    onGenerateAI={handleGenerateAI}     // ← NEW
/>
```

---

## File 4: `index.css` — New Styles

### Filter Bar Styles

```css
.filter-bar {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    background: rgba(22,27,34,0.92);
    backdrop-filter: blur(6px);
    border-bottom: 1px solid var(--border);
}
```

- `backdrop-filter: blur(6px)` — Blurs the content behind the toolbar, creating a
  **frosted glass** effect. The graph content behind it appears blurred.

### Filter Chip Active State

```css
.filter-chip.active {
    background: color-mix(in srgb, var(--chip-color, var(--accent)) 15%, transparent);
    border-color: var(--chip-color, var(--accent));
    color: var(--chip-color, var(--accent));
}
```

`color-mix()` is a modern CSS function that blends two colours. Here it creates
a 15% tinted background from the chip's colour — subtle enough to not overwhelm.

### AI Report Typewriter Cursor

```css
.ai-cursor {
    display: inline-block;
    animation: blink 0.8s step-end infinite;
    color: var(--accent);
    font-weight: 700;
}

@keyframes blink {
    0%, 100% { opacity: 1; }
    50% { opacity: 0; }
}
```

`step-end` makes the animation jump between states instead of fading smoothly —
this creates the classic blinking cursor effect you see in terminals.

### Export Button

```css
.export-btn {
    background: rgba(88,166,255,0.1);
    border-color: rgba(88,166,255,0.3);
    color: var(--accent);
}
```

A subtle blue-tinted button that matches the accent colour scheme.

---

## File 5: `vite.config.js` — New Proxy

```javascript
'/ai-report': 'http://127.0.0.1:8000',
```

**Why proxies?**

Your React app runs on `localhost:3000` (Vite dev server).
Your backend API runs on `localhost:8000` (FastAPI).

Without a proxy, the browser blocks requests between different ports due to
**CORS** (Cross-Origin Resource Sharing) security policy.

The proxy tells Vite: "When the frontend requests `/ai-report`, forward it to
port 8000 as if the backend were serving it." The browser thinks everything
comes from the same origin (port 3000), so no CORS issues.

---

## File 6: `pyproject.toml` — New Dependency

```toml
"groq>=0.9.0",
```

Added to the `dependencies` list. This tells pip to install the Groq Python SDK
when the user runs `pip install -e .`. The `>=0.9.0` syntax means "version 0.9.0
or higher."

---

## Complete Architecture Diagram

```
┌─────────────────── Frontend (React + Vite, port 3000) ───────────────────┐
│                                                                          │
│  App.jsx                                                                 │
│  ├── useRipple() hook                                                    │
│  │   ├── report, graphData, stubs state                                  │
│  │   ├── aiNarrative, aiLoading state       ← NEW                       │
│  │   ├── analyze() → calls 3 APIs                                       │
│  │   └── generateAIReport() → SSE stream    ← NEW                       │
│  │                                                                       │
│  ├── [filters] state                        ← NEW                       │
│  │                                                                       │
│  ├── GraphFilterBar                         ← NEW                       │
│  │   └── toggles riskTiers, edgeTypes, depth, heatmap                   │
│  │                                                                       │
│  ├── ForceGraph                                                          │
│  │   └── filters nodes/edges before D3 render  ← UPDATED               │
│  │   └── heatmap mode for coverage             ← NEW                    │
│  │                                                                       │
│  ├── RightPanel                                                          │
│  │   ├── Node Detail tab                                                 │
│  │   ├── Danger Zone tab                                                 │
│  │   ├── Test Gaps tab                                                   │
│  │   └── AI Report tab                      ← NEW                       │
│  │                                                                       │
│  ├── Export button → exportReport.js         ← NEW                      │
│  └── GraphLegend (switches for heatmap)      ← UPDATED                 │
│                                                                          │
└──────────────── Vite proxy (/ai-report → :8000) ────────────────────────┘
                              ↕
┌─────────────────── Backend (FastAPI, port 8000) ─────────────────────────┐
│                                                                          │
│  app.py                                                                  │
│  ├── POST /analyze   → always scores (even without coverage)  ← UPDATED │
│  ├── GET  /graph     → nodes + edges                                     │
│  ├── GET  /report    → full report dict                                  │
│  ├── GET  /stubs     → test stub code                                    │
│  ├── GET  /ai-report → SSE stream from Groq               ← NEW         │
│  └── WS   /stream   → live progress updates                             │
│                                                                          │
│  llm/narrator.py                               ← NEW                    │
│  └── generate_risk_narrative() → Groq API streaming                      │
│                                                                          │
└──────────────────────────────────────────────────────────────────────────┘
                              ↕
                     Groq API (cloud)
                     └── LLaMA 3.3 70B model
```

---

## Key Concepts for Beginners

| Concept | What It Means |
|---------|---------------|
| **AbortController** | Browser API to cancel in-flight fetch requests |
| **ReadableStream** | An object representing data that arrives in chunks |
| **TextDecoder** | Converts raw bytes (Uint8Array) to a string |
| **Functional update** | `setState(prev => prev + x)` — uses latest state value |
| **useRef** | React hook for values that persist across renders without causing them |
| **useCallback** | React hook that caches a function until dependencies change |
| **CORS** | Browser security that blocks cross-origin requests |
| **Proxy** | Server that forwards requests to another server |
| **backdrop-filter** | CSS that applies visual effects to content behind an element |
| **color-mix()** | CSS function that blends two colours together |
| **step-end** | Animation timing that jumps between states (no smooth transition) |
