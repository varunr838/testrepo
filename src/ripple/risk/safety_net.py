"""
safety_net.py — Test stub generator for uncovered CRITICAL/HIGH functions.

WHAT THIS DOES:
---------------
For every function that is:
  - Rated CRITICAL or HIGH by the risk scorer, AND
  - Has coverage tier UNCOVERED (<20%) or NO_DATA

...we generate a pytest test stub. This stub includes:
  - The function being tested
  - Its parameter names (from FunctionDef.params)
  - Placeholder assertions
  - Mock suggestions for known external dependencies

WHY STUBS INSTEAD OF FULL TESTS?
---------------------------------
Writing a complete test requires understanding the function's internals.
A stub gives the developer a head start:
  - The test file structure is already there
  - The imports are correct
  - Parameter names are pre-filled
  - The developer only needs to fill in the actual test logic

OUTPUT FORMAT:
--------------
A string of Python code that can be written directly to a .py file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ripple.models import FunctionDef
from ripple.risk.scorer import RiskScore, RiskTier
from ripple.coverage.models import CoverageTier

# Known external dependency patterns → what to mock
_MOCK_HINTS: dict[str, str] = {
    "db":       "unittest.mock.patch('your_module.db')",
    "database": "unittest.mock.patch('your_module.db')",
    "request":  "unittest.mock.patch('requests.post')",
    "http":     "unittest.mock.patch('requests.get')",
    "email":    "unittest.mock.patch('smtplib.SMTP')",
    "redis":    "unittest.mock.patch('redis.Redis')",
    "cache":    "unittest.mock.patch('your_module.cache')",
    "queue":    "unittest.mock.patch('your_module.queue')",
    "stripe":   "unittest.mock.patch('stripe.Charge.create')",
    "s3":       "unittest.mock.patch('boto3.client')",
}


@dataclass
class SafetyNetReport:
    """Collection of generated test stubs."""
    stubs: list[str] = field(default_factory=list)
    covered_functions: list[str] = field(default_factory=list)

    @property
    def total_stubs(self) -> int:
        return len(self.stubs)

    def to_file_content(self) -> str:
        """Render all stubs as a single Python test file."""
        header = (
            '"""Auto-generated safety net tests by Ripple.\n'
            "These are STUBS — fill in the actual test logic.\n"
            '"""\n'
            "import pytest\n"
            "from unittest import mock\n\n\n"
        )
        return header + "\n\n".join(self.stubs)


def generate_test_stub(fn_def: FunctionDef, risk: RiskScore) -> str:
    """
    Generate a pytest test stub for one high-risk uncovered function.

    Parameters
    ----------
    fn_def : the function definition (name, params, file, etc.)
    risk   : the risk score object

    Returns
    -------
    A string containing a pytest test function stub.
    """
    fn_name   = fn_def.qualified_name.split(".")[-1]
    module    = _qualified_to_import_path(fn_def.qualified_name)
    params    = fn_def.params  # list of parameter names (excluding self)
    is_async  = fn_def.is_async
    class_name = fn_def.class_name

    # Build parameter list for the test call
    param_assignments = _build_param_assignments(params)
    param_call        = ", ".join(params) if params else ""

    # Detect mock hints from function name and file path
    mock_lines = _detect_mock_hints(fn_name, str(fn_def.file))

    # Risk context for the docstring
    risk_context = (
        f"Risk tier: {risk.tier.value}\n"
        f"    Coverage: {risk.coverage_tier.value}\n"
        f"    Fan-in: {risk.node.fan_in}\n"
        f"    Reasons: {'; '.join(risk.explanation[:2])}"
    )

    # Build the stub
    test_decorator = "@pytest.mark.asyncio\n" if is_async else ""
    async_prefix   = "async " if is_async else ""
    test_name      = f"test_{fn_name}_safety_net"

    lines = [
        f"{test_decorator}{async_prefix}def {test_name}():",
        f'    """',
        f"    AUTO-GENERATED SAFETY NET — {fn_def.qualified_name}",
        f"    {risk_context}",
        f'    Fill in the test logic below.',
        f'    """',
    ]

    # Add mock context managers if needed
    if mock_lines:
        lines.append("    # Suggested mocks for external dependencies:")
        for mock_line in mock_lines:
            lines.append(f"    # with {mock_line}:")

    # Add parameter setup
    if param_assignments:
        lines.append("    # Arrange")
        lines.extend(f"    {assign}" for assign in param_assignments)
        lines.append("")

    # Add the actual call
    lines.append("    # Act")
    if class_name:
        lines.append(f"    instance = {class_name}()  # TODO: adjust constructor args")
        call_expr = f"instance.{fn_name}({param_call})"
    else:
        module_ref = module or "your_module"
        call_expr = f"{module_ref}.{fn_name}({param_call})"

    if is_async:
        lines.append(f"    result = await {call_expr}")
    else:
        lines.append(f"    result = {call_expr}")

    # Add assertions
    lines.append("")
    lines.append("    # Assert")
    lines.append("    assert result is not None  # TODO: add specific assertions")

    # Keyword-specific assertion hints
    fn_lower = fn_name.lower()
    if any(kw in fn_lower for kw in ("validate", "verify", "check", "is_")):
        lines.append("    assert result is True  # TODO: validate returns boolean")
    elif any(kw in fn_lower for kw in ("get", "fetch", "load", "find")):
        lines.append("    assert len(result) > 0  # TODO: check non-empty result")
    elif any(kw in fn_lower for kw in ("charge", "pay", "process")):
        lines.append('    assert result.get("status") == "success"  # TODO: check response')

    return "\n".join(lines)


def generate_safety_net_report(
    risk_scores: list[RiskScore],
    fn_lookup: dict[str, FunctionDef],
    tiers: set[RiskTier] | None = None,
    coverage_tiers: set[CoverageTier] | None = None,
) -> SafetyNetReport:
    """
    Generate stubs for all HIGH/CRITICAL uncovered functions.

    Parameters
    ----------
    risk_scores    : all scored nodes from the blast radius
    fn_lookup      : qualified_name → FunctionDef (from resolver)
    tiers          : which risk tiers to generate stubs for (default: HIGH+CRITICAL)
    coverage_tiers : which coverage tiers to include (default: UNCOVERED+NO_DATA)
    """
    if tiers is None:
        tiers = {RiskTier.HIGH, RiskTier.CRITICAL}
    if coverage_tiers is None:
        coverage_tiers = {CoverageTier.UNCOVERED, CoverageTier.NO_DATA}

    report = SafetyNetReport()

    for risk in sorted(risk_scores, key=lambda r: r.score, reverse=True):
        if risk.tier not in tiers:
            continue
        if risk.coverage_tier not in coverage_tiers:
            report.covered_functions.append(risk.node.qualified_name)
            continue

        fn_def = fn_lookup.get(risk.node.qualified_name)
        if fn_def is None:
            # Create a minimal FunctionDef from node data
            fn_def = FunctionDef(
                qualified_name=risk.node.qualified_name,
                file=Path("unknown.py"),
                line_start=0,
                line_end=0,
            )

        stub = generate_test_stub(fn_def, risk)
        report.stubs.append(stub)

    return report


# ── Internal helpers ──────────────────────────────────────────────────────────

def _qualified_to_import_path(qualified_name: str) -> str:
    """
    Convert a qualified name to its likely module import path.
    "payments.processor.PaymentProcessor.charge_card" → "payments.processor"
    """
    parts = qualified_name.split(".")
    # Heuristic: drop the last part (function name) and class names (Title case)
    module_parts = [p for p in parts[:-1] if p and p[0].islower()]
    return ".".join(module_parts)


def _build_param_assignments(params: list[str]) -> list[str]:
    """Create placeholder variable assignments for each parameter."""
    assignments = []
    for param in params:
        p = param.lower()
        if any(x in p for x in ("amount", "price", "cost", "total")):
            assignments.append(f'{param} = 100.00  # TODO: use realistic amount')
        elif any(x in p for x in ("id", "uuid", "key", "hash")):
            assignments.append(f'{param} = "test-id-12345"')
        elif any(x in p for x in ("name", "title", "label")):
            assignments.append(f'{param} = "test_value"')
        elif any(x in p for x in ("email",)):
            assignments.append(f'{param} = "test@example.com"')
        elif any(x in p for x in ("token", "secret", "password")):
            assignments.append(f'{param} = "FAKE_TOKEN_FOR_TESTING"')
        elif any(x in p for x in ("count", "num", "limit", "size")):
            assignments.append(f'{param} = 1')
        elif any(x in p for x in ("flag", "is_", "enable", "disable")):
            assignments.append(f'{param} = True')
        else:
            assignments.append(f'{param} = None  # TODO: set {param}')
    return assignments


def _detect_mock_hints(fn_name: str, file_path: str) -> list[str]:
    """Return mock suggestions based on function name and file path."""
    combined = f"{fn_name} {file_path}".lower()
    hints = []
    for keyword, mock in _MOCK_HINTS.items():
        if keyword in combined:
            hints.append(mock)
    return hints[:3]  # cap at 3 suggestions
