# Phase 6 Explained — Part 1: LLM Risk Report (Groq Integration)

## Overview

Phase 6 adds **AI-powered risk assessments** to Ripple. When you click "Generate AI Report" in
the dashboard, Ripple sends the top-10 riskiest functions to an AI model (running on Groq's
servers) and streams the response back live — like watching ChatGPT type in real time.

This part covers two files:
- `src/ripple/llm/__init__.py` — the package init
- `src/ripple/llm/narrator.py` — the actual AI integration

---

## File 1: `__init__.py` — Package Initialisation

```python
"""
llm — LLM-powered risk narrative generation for Ripple.

Uses the Groq API to produce developer-facing risk assessments
from the top-N highest-risk nodes in the blast radius.
"""

from ripple.llm.narrator import generate_risk_narrative

__all__ = ["generate_risk_narrative"]
```

### What is `__init__.py`?

In Python, a folder becomes a **package** (importable module) only if it contains an
`__init__.py` file. Without it, Python won't recognise the `llm/` folder as part of
`ripple`.

### What does this file do?

1. **Imports** the main function `generate_risk_narrative` from `narrator.py`
2. **Re-exports** it via `__all__`, so other code can simply write:
   ```python
   from ripple.llm import generate_risk_narrative
   ```
   instead of the longer:
   ```python
   from ripple.llm.narrator import generate_risk_narrative
   ```

This is a common Python pattern called a **convenience import**.

---

## File 2: `narrator.py` — Groq-Powered Risk Narrative Streamer

This is the core AI file. Let's walk through it section by section.

### Section 1: Imports and Constants

```python
from __future__ import annotations

import logging
import os
from typing import AsyncGenerator

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "llama-3.3-70b-versatile"
```

**Line-by-line:**

- `from __future__ import annotations` — Makes all type hints in this file lazy-evaluated.
  This means Python won't crash if a type hint references something not yet imported.
  It's a best-practice for modern Python.

- `import logging` — Python's built-in logging library. Instead of `print()`, we use
  `logger.error(...)` so messages go to a proper log stream that can be filtered/saved.

- `import os` — Used to read the `GROQ_API_KEY` environment variable from the system.

- `from typing import AsyncGenerator` — A type hint that says "this function yields
  values one at a time, asynchronously." Think of it as a promise that says "I'll give
  you strings, but not all at once."

- `DEFAULT_MODEL = "llama-3.3-70b-versatile"` — The AI model ID on Groq. LLaMA 3.3 70B
  is Meta's open-source model with 70 billion parameters. "Versatile" means it's a
  general-purpose variant optimised for balanced speed/quality.

### Section 2: The System Prompt

```python
SYSTEM_PROMPT = """You are Ripple, a senior software engineer AI assistant 
that analyses code change impact.
You receive a list of functions in a "blast radius"...
Your job: write a concise, developer-facing risk assessment (3-4 sentences).
- Identify the most dangerous patterns...
- Suggest which functions need tests FIRST.
- Mention any hidden coupling or temporal risks if present.
- Be direct and actionable. No fluff..."""
```

**What is a System Prompt?**

When you talk to an AI like ChatGPT, there are different message types:
- **System message** — Hidden instructions that shape the AI's personality and behaviour.
  The user never sees this. It's like giving a person a job description before they start.
- **User message** — What the user actually asks.

Our system prompt tells the AI:
1. You are "Ripple" (gives it an identity)
2. You receive function data with risk scores (sets context)
3. Write 3-4 sentences (constrains length)
4. Be actionable, not fluffy (sets tone)

This is called **prompt engineering** — carefully crafting instructions to get the best
output from the AI.

### Section 3: Building the User Prompt

```python
def _build_prompt(risk_nodes: list[dict], target_function: str) -> str:
    lines = [
        f"## Impact Analysis for `{target_function}`\n",
        f"Blast radius: {len(risk_nodes)} highest-risk functions.\n",
        "| # | Function | Risk | Score | Coverage | Fan-In | Key Factors |",
        "|---|----------|------|-------|----------|--------|-------------|",
    ]

    for i, node in enumerate(risk_nodes, 1):
        name = node.get("qualified_name", "unknown")
        tier = node.get("tier", "?")
        score = f"{node.get('score', 0) * 100:.0f}%"
        cov = node.get("coverage_tier", "NO_DATA")
        fan_in = node.get("fan_in", 0)
        factors = "; ".join(node.get("explanation", [])[:2]) or "—"
        lines.append(f"| {i} | `{name}` | {tier} | {score} | {cov} | {fan_in} | {factors} |")

    lines.append(
        "\nWrite a 3-4 sentence risk assessment..."
    )
    return "\n".join(lines)
```

**What this does:**

This function builds a **Markdown table** that gets sent to the AI. The AI receives
something like:

```
## Impact Analysis for `payments.charge_card`

Blast radius: 4 highest-risk functions.

| # | Function                | Risk     | Score | Coverage | Fan-In | Key Factors        |
|---|-------------------------|----------|-------|----------|--------|--------------------|
| 1 | `payments.charge_card`  | CRITICAL | 85%   | NO_DATA  | 12     | High fan-in; No coverage |
| 2 | `api.handle_request`    | HIGH     | 65%   | PARTIAL  | 8      | Moderate fan-in    |
```

**Why a table?** AI models understand structured data much better than plain text.
A Markdown table gives the AI clear column headers to reference.

**Key Python concepts used:**

- `enumerate(risk_nodes, 1)` — Loops through the list AND gives a counter starting at 1.
  So `i=1` for first item, `i=2` for second, etc.

- `node.get("qualified_name", "unknown")` — Safely gets a dictionary value. If the key
  doesn't exist, returns `"unknown"` instead of crashing with a `KeyError`.

- `f"..."` — An f-string. Python replaces `{variable}` with the variable's value.
  `f"{score * 100:.0f}%"` means: multiply score by 100, format as a float with
  0 decimal places, and add a % sign.

- `"; ".join(list[:2])` — Takes the first 2 items of a list and joins them with `"; "`.
  Example: `["High fan-in", "No coverage"]` → `"High fan-in; No coverage"`.

### Section 4: The Streaming Generator

```python
async def generate_risk_narrative(
    risk_scores: dict,
    target_function: str,
    model: str = DEFAULT_MODEL,
) -> AsyncGenerator[str, None]:
```

**What is `async def` and `AsyncGenerator`?**

Normal functions run from start to finish and return a result. But AI responses can take
seconds to generate. We don't want to freeze the entire server waiting.

- `async def` — This function can **pause** and **resume**. While it's waiting for
  the AI to respond, other users can still use the server.

- `AsyncGenerator[str, None]` — Instead of returning one big string at the end, this
  function **yields** small chunks of text one at a time. Think of it like a conveyor
  belt: each word comes out as soon as the AI generates it.

### Section 5: Graceful Degradation

```python
    api_key = os.environ.get("GROQ_API_KEY", "")

    if not api_key:
        yield "⚠ **AI reports require a Groq API key.**\n\n..."
        return
```

**What is an Environment Variable?**

An environment variable is a system-wide setting. Instead of hardcoding your secret
API key into the code (which is DANGEROUS — anyone reading the code can steal it),
you store it outside:

```bash
# Linux/Mac
export GROQ_API_KEY=gsk_abc123

# Windows PowerShell
$env:GROQ_API_KEY = "gsk_abc123"
```

Then `os.environ.get("GROQ_API_KEY", "")` reads it. If it's not set, it returns `""`.

**Graceful degradation** means: if something is missing (no API key), don't crash.
Instead, show a helpful message telling the user what to do. This is a critical
software engineering practice.

### Section 6: Sorting and Filtering

```python
    sorted_nodes = sorted(
        risk_scores.values() if isinstance(risk_scores, dict) else risk_scores,
        key=lambda x: x.get("score", 0) if isinstance(x, dict) else 0,
        reverse=True,
    )[:10]
```

**Step by step:**

1. `risk_scores.values()` — Gets all the risk score objects from the dictionary
   (ignoring the keys/names).

2. `isinstance(risk_scores, dict)` — Checks if the input is a dictionary. If it's
   already a list, use it directly. This defensive check prevents crashes.

3. `sorted(..., key=lambda x: x.get("score", 0), reverse=True)` — Sorts by score,
   highest first. `lambda` is an inline mini-function.

4. `[:10]` — Takes only the first 10 items (the 10 riskiest functions).

### Section 7: Calling the Groq API

```python
    try:
        from groq import Groq

        client = Groq(api_key=api_key)

        stream = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=512,
            stream=True,
        )

        for chunk in stream:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content
```

**The API call explained:**

- `from groq import Groq` — Imports the Groq SDK. This is inside `try` because if
  the package isn't installed, we want to catch the error gracefully.

- `Groq(api_key=api_key)` — Creates a client object authenticated with your key.

- `client.chat.completions.create(...)` — The core API call. Parameters:
  - `model` — Which AI model to use (LLaMA 3.3 70B)
  - `messages` — The conversation: first the system instructions, then the user's data
  - `temperature=0.3` — Controls randomness. 0.0 = always same answer, 1.0 = very creative.
    0.3 is low because we want consistent, factual risk assessments.
  - `max_tokens=512` — Maximum response length (~400 words). Prevents runaway responses.
  - `stream=True` — Instead of waiting for the full response, get it word by word.

**The streaming loop:**

```python
for chunk in stream:
    delta = chunk.choices[0].delta
    if delta.content:
        yield delta.content
```

Each `chunk` from the API contains a tiny piece of the response (often just one word).
We extract it with `chunk.choices[0].delta.content` and `yield` it. This is what makes
the typewriter effect work in the dashboard.

### Section 8: Error Handling

```python
    except ImportError:
        yield "⚠ The `groq` package is not installed..."
    except Exception as e:
        logger.error("Groq API error: %s", e)
        yield f"\n\n⚠ **Error from Groq API:** {e}"
```

Three levels of error handling:
1. **ImportError** — The `groq` package isn't installed → tell user to install it
2. **Any other Exception** — Network timeout, invalid key, API quota exceeded → log it
   and show the error message in the dashboard
3. The function NEVER crashes the server. It always yields a message, even on failure.

---

## How It All Connects

```
User clicks "Generate AI Report" in dashboard
        ↓
Frontend calls GET /ai-report?function=xxx (SSE)
        ↓
Backend runs analysis → gets risk_scores dict
        ↓
Calls generate_risk_narrative(risk_scores, function)
        ↓
narrator.py sorts top-10 nodes → builds prompt table
        ↓
Sends to Groq API with streaming enabled
        ↓
Each word comes back → yielded as SSE event
        ↓
Dashboard appends each word → typewriter effect
```

---

## Key Concepts for Beginners

| Concept | What It Means |
|---------|---------------|
| **LLM** | Large Language Model — an AI trained on text that can write human-like responses |
| **API Key** | A secret password that authenticates you to a web service |
| **Streaming** | Getting data piece by piece instead of all at once |
| **AsyncGenerator** | A Python function that yields values one at a time, asynchronously |
| **Prompt Engineering** | Crafting instructions to get the best output from an AI |
| **Graceful Degradation** | Showing a helpful message instead of crashing when something is missing |
| **Environment Variable** | A system setting that stores secrets outside the code |
