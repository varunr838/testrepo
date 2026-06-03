// api.js — All communication with the Ripple FastAPI backend

const BASE = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

export async function analyzeFunction(targetFunction, options = {}) {
  const res = await fetch(`${BASE}/analyze`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      target_function: targetFunction,
      project_path: options.projectPath || '.',
      max_depth: options.maxDepth || 6,
      direction: options.direction || 'upward',
      git_days: options.gitDays || 90,
      include_temporal: options.includeTemporal !== false,
      coverage_xml_path: options.coverageXml || null,
      lcov_path: options.lcov || null,
    }),
  });
  if (!res.ok) throw new Error(`API error ${res.status}: ${await res.text()}`);
  return res.json();
}

export async function fetchGraph(targetFunction, options = {}) {
  const params = new URLSearchParams({
    function: targetFunction,
    path: options.projectPath || '.',
    depth: String(options.maxDepth || 6),
  });
  const res = await fetch(`${BASE}/graph?${params}`);
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return res.json();
}

export async function fetchStubs(targetFunction, options = {}) {
  const params = new URLSearchParams({
    function: targetFunction,
    path: options.projectPath || '.',
    depth: String(options.maxDepth || 6),
  });
  const res = await fetch(`${BASE}/stubs?${params}`);
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return res.text();
}

/**
 * Stream an AI-generated risk narrative via Server-Sent Events.
 * @param {string} targetFunction
 * @param {object} options
 * @param {(chunk: string) => void} onChunk - called with each text chunk
 * @param {() => void} onDone - called when stream completes
 * @param {(err: Error) => void} onError
 * @returns {AbortController} - call .abort() to cancel
 */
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

        // Parse SSE lines
        const lines = buffer.split('\n');
        buffer = lines.pop() || ''; // keep incomplete line

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          try {
            const payload = JSON.parse(line.slice(6));
            if (payload.done) {
              onDone?.();
              return;
            }
            if (payload.text) {
              onChunk?.(payload.text);
            }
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

export function openWebSocket(onMessage, onConnect, onDisconnect) {
  const ws = new WebSocket(`${BASE.replace('http', 'ws')}/stream`);
  ws.onopen = onConnect;
  ws.onclose = onDisconnect;
  ws.onerror = onDisconnect;
  ws.onmessage = (e) => {
    try { onMessage(JSON.parse(e.data)); }
    catch { /* ignore non-JSON */ }
  };
  return ws;
}
