"""
narrator.py — Groq-powered risk narrative streamer.

WHAT THIS DOES
--------------
Takes the top-10 highest-risk nodes from a Ripple analysis and sends them
to the Groq API (running fast inference on open-source LLMs) to generate
a 3-4 sentence developer-facing risk assessment.

The response is STREAMED — each text chunk is yielded as it arrives,
so the dashboard can display a live typewriter effect.

WHY GROQ?
---------
Groq provides ultra-fast inference on models like LLaMA 3.3 70B.
The API is OpenAI-compatible, making it easy to switch providers later.

GRACEFUL DEGRADATION
--------------------
If GROQ_API_KEY is not set, the generator yields a single message
telling the user to set the env var. No crash, no error.
"""

from __future__ import annotations

import logging
import os
from typing import AsyncGenerator

logger = logging.getLogger(__name__)

# The model to use — LLaMA 3.3 70B is fast and capable on Groq
DEFAULT_MODEL = "llama-3.3-70b-versatile"

# System prompt: tells the LLM what role it plays
SYSTEM_PROMPT = """You are Ripple, a senior software engineer AI assistant that analyses code change impact.
You receive a list of functions in a "blast radius" — these are functions potentially affected by a code change.
Each function has: name, risk tier, risk score, coverage status, fan-in (number of callers), and risk factors.

Your job: write a concise, developer-facing risk assessment (3-4 sentences).
- Identify the most dangerous patterns (uncovered critical paths, high fan-in bottlenecks).
- Suggest which functions need tests FIRST.
- Mention any hidden coupling or temporal risks if present.
- Be direct and actionable. No fluff. Write like a senior engineer reviewing a PR."""


def _build_prompt(risk_nodes: list[dict], target_function: str) -> str:
    """
    Build the user prompt from the top-risk nodes.

    Parameters
    ----------
    risk_nodes : list of dicts, each with keys like:
        qualified_name, score, tier, coverage_tier, fan_in, explanation
    target_function : the function being analysed
    """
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
        "\nWrite a 3-4 sentence risk assessment for a developer about to merge this change. "
        "Be specific about which functions are most dangerous and why."
    )
    return "\n".join(lines)


async def generate_risk_narrative(
    risk_scores: dict,
    target_function: str,
    model: str = DEFAULT_MODEL,
) -> AsyncGenerator[str, None]:
    """
    Stream a risk narrative from the Groq API.

    Parameters
    ----------
    risk_scores : dict mapping qualified_name -> risk score dict
    target_function : the function being analysed
    model : Groq model ID

    Yields
    ------
    str chunks of the narrative as they arrive from the API.
    """
    api_key = os.environ.get("GROQ_API_KEY", "")

    if not api_key:
        yield "⚠ **AI reports require a Groq API key.**\n\nSet the `GROQ_API_KEY` environment variable and restart the server.\n\n```bash\nexport GROQ_API_KEY=gsk_your_key_here\n```"
        return

    # Sort by score descending, take top 10
    sorted_nodes = sorted(
        risk_scores.values() if isinstance(risk_scores, dict) else risk_scores,
        key=lambda x: x.get("score", 0) if isinstance(x, dict) else 0,
        reverse=True,
    )[:10]

    if not sorted_nodes:
        yield "No risk data available. Run an analysis first."
        return

    prompt = _build_prompt(sorted_nodes, target_function)

    try:
        from groq import Groq

        client = Groq(api_key=api_key)

        # Use synchronous streaming (Groq SDK supports it)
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

    except ImportError:
        yield "⚠ The `groq` package is not installed. Run `pip install groq` and restart."
    except Exception as e:
        logger.error("Groq API error: %s", e)
        yield f"\n\n⚠ **Error from Groq API:** {e}"
