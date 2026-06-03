# Phase 6 Explained — Part 4: Export Report + AI Report Panel

## Overview

This part covers two features:
1. **Export Report** — A "Download" button that generates a structured Markdown report
   and saves it as `ripple-report.md` on your computer
2. **AI Report Panel** — A new tab in the right panel that streams the AI-generated
   risk narrative with a live typewriter effect

Files covered:
- `dashboard/src/exportReport.js` — Report generator + download utility
- `dashboard/src/components/RightPanel.jsx` — The AI Report tab (new addition)

---

## File 1: `exportReport.js` — Markdown Report Generator

### What this file does

When you click the "Export" button in the dashboard, this file:
1. Takes all the analysis data (risk scores, graph, stubs, AI narrative)
2. Builds a structured Markdown document
3. Triggers a browser file download

### Section 1: The Generator Function Signature

```javascript
export function generateMarkdownReport(report, graphData, stubs, aiNarrative, targetFunction) {
  const lines = [];
  const now = new Date().toISOString().slice(0, 19).replace('T', ' ');
```

**Parameters:**
- `report` — The full analysis report from the `/analyze` API
- `graphData` — The graph nodes/edges from the `/graph` API
- `stubs` — The generated test stub code (raw Python text)
- `aiNarrative` — The AI-generated risk assessment text (may be empty)
- `targetFunction` — The function name the user searched for

**How we build the report:** We use an array called `lines` and push strings into it.
At the end, we join them with newlines (`\n`). This is much cleaner than string
concatenation (`str + str + str`).

**Date formatting:**
```javascript
const now = new Date().toISOString().slice(0, 19).replace('T', ' ');
// "2026-05-31T14:30:45.123Z" → "2026-05-31T14:30:45" → "2026-05-31 14:30:45"
```

### Section 2: The Report Header

```javascript
lines.push(`# Ripple Impact Report`);
lines.push(``);
lines.push(`**Target:** \`${targetFunction}\`  `);
lines.push(`**Generated:** ${now}  `);
lines.push(`**Blast radius:** ${report?.total_affected ?? 0} functions  `);
```

**Markdown syntax used:**
- `#` — Heading level 1 (largest heading)
- `**text**` — Bold text
- `` `text` `` — Inline code (rendered in monospace font)
- Two trailing spaces (`  `) — Forces a line break in Markdown

**What is `report?.total_affected`?**

The `?.` is called **optional chaining**. If `report` is null/undefined, the
expression returns `undefined` instead of crashing with "Cannot read property
of null". Combined with `?? 0`, it defaults to 0 if there's no report.

### Section 3: The Risk Summary Table

```javascript
lines.push(`| Function | File | Risk | Score | Coverage | Fan-In |`);
lines.push(`|----------|------|------|-------|----------|--------|`);

const sorted = Object.values(report.risk_scores)
  .sort((a, b) => (b.score || 0) - (a.score || 0));

for (const rs of sorted) {
  const name = rs.qualified_name || rs.node?.qualified_name || '—';
  const shortName = name.split('.').pop();
  const file = (rs.node?.file || '').split(/[\\/]/).pop() || '—';
  const tier = rs.tier || '—';
  const score = rs.score != null ? `${(rs.score * 100).toFixed(0)}%` : '—';
  const cov = rs.coverage_tier || 'NO_DATA';
  const fanIn = rs.fan_in ?? rs.node?.fan_in ?? '—';
  lines.push(`| \`${shortName}\` | ${file} | **${tier}** | ${score} | ${cov} | ${fanIn} |`);
}
```

**Step by step:**

1. **`Object.values(report.risk_scores)`** — Gets all values from the risk_scores
   object. If risk_scores is `{ "fn_a": {...}, "fn_b": {...} }`, this returns
   `[{...}, {...}]`.

2. **`.sort((a, b) => (b.score || 0) - (a.score || 0))`** — Sorts by score,
   highest first. The sort comparator returns a negative number if `a` should come
   first, positive if `b` should come first.

3. **`name.split('.').pop()`** — Gets the last part of a dotted name.
   `"ripple.cli.main.analyze"` → `"analyze"`. More readable in a table.

4. **`(rs.node?.file || '').split(/[\\/]/).pop()`** — Gets just the filename from a
   full path. The regex `/[\\/]/` splits on both `/` and `\` (cross-platform).

### Section 4: The Danger Zone Section

```javascript
const dangerNodes = report?.risk_scores
  ? Object.values(report.risk_scores).filter(
      (rs) => rs.tier === 'CRITICAL' || rs.tier === 'HIGH'
    )
  : [];

if (dangerNodes.length > 0) {
  lines.push(`## ⚠ Danger Zone (${dangerNodes.length})`);
  for (const rs of dangerNodes.sort(...)) {
    lines.push(`### \`${name}\` — ${rs.tier}`);
    if (rs.explanation?.length) {
      for (const exp of rs.explanation) {
        lines.push(`- ${exp}`);
      }
    }
  }
}
```

This filters for only CRITICAL and HIGH risk functions and lists them with their
explanation factors as bullet points.

### Section 5: AI Assessment + Test Stubs

```javascript
if (aiNarrative) {
  lines.push(`## 🤖 AI Risk Assessment`);
  lines.push(aiNarrative);
}

if (stubs) {
  lines.push(`## 🧪 Generated Test Stubs`);
  lines.push('```python');
  lines.push(stubs);
  lines.push('```');
}
```

Both sections are **conditional** — they only appear if the data exists. The test
stubs are wrapped in a fenced code block (` ```python `) for syntax highlighting
in any Markdown viewer.

### Section 6: The Download Function

```javascript
export function downloadAsFile(content, filename = 'ripple-report.md') {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
```

**This is a standard browser download trick. Here's what happens:**

1. **Create a Blob** — A `Blob` (Binary Large Object) is the browser's way of
   representing raw file data in memory. We create one from our Markdown string.

2. **Create an object URL** — `URL.createObjectURL(blob)` creates a temporary URL
   (like `blob:http://localhost/abc-123`) that points to our in-memory data.

3. **Create a hidden link** — We programmatically create an `<a>` element, set its
   `href` to the blob URL, and set `download="ripple-report.md"` to control the
   filename.

4. **Simulate a click** — We add the link to the page, click it (triggering the
   browser's download dialog), then immediately remove it.

5. **Clean up** — `URL.revokeObjectURL(url)` frees the memory used by the blob URL.

**Why not just use `window.open()`?** That would open the Markdown as a new page
instead of downloading it as a file. The `download` attribute on `<a>` elements is
what tells the browser "save this, don't display it."

---

## File 2: `RightPanel.jsx` — The AI Report Tab

### What was added

The right panel previously had 3 tabs: Node Detail, Danger Zone, Test Gaps.
Phase 6 adds a 4th tab: **✨ AI Report**.

### The AIReport Component

```javascript
function AIReport({ aiNarrative, aiLoading, onGenerate, hasReport }) {
```

**Props:**
- `aiNarrative` — The AI text accumulated so far (starts empty, grows word by word)
- `aiLoading` — Boolean: is the AI still generating?
- `onGenerate` — Callback to trigger AI report generation
- `hasReport` — Boolean: has an analysis been run yet?

### State 1: No analysis yet

```javascript
if (!hasReport) {
    return (
        <div className="empty-state">
            <p>Run an analysis first,<br/>then generate an AI report</p>
        </div>
    );
}
```

If the user hasn't run any analysis, show a helpful message.

### State 2: Ready to generate (no narrative yet)

```javascript
if (!aiNarrative && !aiLoading) {
    return (
        <div style={{ textAlign: 'center', padding: '20px 0' }}>
            <p>Generate an AI-powered risk assessment...</p>
            <button className="btn primary" onClick={onGenerate}>
                Generate AI Report
            </button>
        </div>
    );
}
```

Shows a big "Generate AI Report" button. When clicked, it calls `onGenerate`
which triggers the SSE stream from the backend.

### State 3: Streaming (typewriter effect)

```javascript
{(aiNarrative || aiLoading) && (
    <div className="ai-report-body">
        <div className="ai-report-header">
            <span>AI Risk Assessment</span>
            {aiLoading && <span className="ai-loading-dot">●</span>}
        </div>
        <div className="ai-report-text">
            {aiNarrative}
            {aiLoading && <span className="ai-cursor">▊</span>}
        </div>
    </div>
)}
```

**The typewriter effect:**

As each word arrives from the SSE stream, `aiNarrative` grows (e.g. `""` → `"The"` →
`"The most"` → `"The most risky"`). React re-renders the component each time,
showing the new text.

While `aiLoading` is true:
- A pulsing dot `●` appears in the header (using CSS animation)
- A blinking cursor `▊` appears after the text (using CSS `@keyframes blink`)

When the stream completes, `aiLoading` becomes false, the cursor disappears,
and "Copy" + "Regenerate" buttons appear.

### State 4: Complete (with controls)

```javascript
{!aiLoading && aiNarrative && (
    <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
        <CopyBtn code={aiNarrative} />
        <button className="btn" onClick={onGenerate}>
            Regenerate
        </button>
    </div>
)}
```

- **CopyBtn** — Reuses the existing copy-to-clipboard component from the Test Gaps tab
- **Regenerate** — Calls `onGenerate` again, which clears the narrative and restarts

### Tab Registration

```javascript
const tabs = [
    { id: 'detail',  label: 'Node Detail' },
    { id: 'danger',  label: `Danger Zone ${dangerCount ? `(${dangerCount})` : ''}` },
    { id: 'stubs',   label: `Test Gaps ${stubBlocks ? `(${stubBlocks})` : ''}` },
    { id: 'ai',      label: '✨ AI Report' },    // ← NEW
];
```

The new tab is added to the tabs array with a sparkle emoji for visual distinction.

### Tab Rendering

```javascript
{activeTab === 'ai' && (
    <AIReport
        aiNarrative={aiNarrative}
        aiLoading={aiLoading}
        onGenerate={onGenerateAI}
        hasReport={!!report}
    />
)}
```

`!!report` is a **double negation** trick — it converts any value to a boolean:
- `!!null` → `false`
- `!!{some: 'data'}` → `true`

---

## How Export Works (Data Flow)

```
User clicks "Export" button in topbar
        ↓
handleExport() in App.jsx
        ↓
generateMarkdownReport(report, graphData, stubs, aiNarrative, lastFn)
        ↓
Returns a big Markdown string
        ↓
downloadAsFile(markdownString, 'ripple-report.md')
        ↓
Browser creates blob → generates URL → simulates <a> click
        ↓
File downloads to user's computer as ripple-report.md
```

## How AI Report Works (Data Flow)

```
User clicks "Generate AI Report" button
        ↓
handleGenerateAI() in App.jsx
        ↓
generateAIReport(lastFn) in useRipple.js
        ↓
streamAIReport(fn, opts, onChunk, onDone, onError) in api.js
        ↓
fetch("GET /ai-report?function=xxx") — SSE stream opens
        ↓
Each chunk arrives: onChunk(text) → setAiNarrative(prev => prev + text)
        ↓
React re-renders RightPanel → AIReport shows growing text + cursor
        ↓
Stream ends: onDone() → setAiLoading(false) → cursor disappears
```

---

## Key Concepts for Beginners

| Concept | What It Means |
|---------|---------------|
| **Blob** | Browser's in-memory file representation |
| **Object URL** | A temporary URL pointing to a Blob (for downloads) |
| **Optional chaining (`?.`)** | Safe property access that returns undefined instead of crashing |
| **Double negation (`!!`)** | Converts any value to a boolean (true/false) |
| **Conditional rendering** | `{condition && <Component />}` — only renders if condition is true |
| **Spread operator (`...`)** | Copies object/array properties into a new one |
| **Fenced code block** | ` ```python ``` ` — syntax-highlighted code in Markdown |
| **Typewriter effect** | Appending text character by character as it arrives |
