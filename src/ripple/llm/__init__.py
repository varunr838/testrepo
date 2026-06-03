"""
llm — LLM-powered risk narrative generation for Ripple.

Uses the Groq API to produce developer-facing risk assessments
from the top-N highest-risk nodes in the blast radius.
"""

from ripple.llm.narrator import generate_risk_narrative

__all__ = ["generate_risk_narrative"]
