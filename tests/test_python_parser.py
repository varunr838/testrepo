"""
test_python_parser.py — Unit tests for PythonParser.

COVERAGE:
  Case 1:  Top-level function detected
  Case 2:  Class method detected (is_method=True)
  Case 3:  Static method detected
  Case 4:  Decorator captured
  Case 5:  Async function detected
  Case 6:  Nested function detected
  Case 7:  Parameters extracted correctly (excludes self)
  Case 8:  Line range is correct
  Case 9:  Call site recorded
  Case 10: Import statement recorded
  Case 11: Relative import recorded
  Case 12: Star import recorded
  Case 13: Deeply nested function (3 levels)
  Case 14: class_name attribute populated for methods
"""

from __future__ import annotations

import pytest

from ripple.models import SymbolTable


# ─────────────────────────────────────────────────────────────────────────────
# Case 1 — Top-level function detected
# ─────────────────────────────────────────────────────────────────────────────

def test_top_level_function_detected(processor_py: SymbolTable) -> None:
    """parse_amount is a module-level function — must appear in functions table."""
    assert "parse_amount" in processor_py.functions, (
        "Expected 'parse_amount' to be detected as a top-level function"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 2 — Class method detected with is_method=True
# ─────────────────────────────────────────────────────────────────────────────

def test_class_method_is_method_true(processor_py: SymbolTable) -> None:
    fn = processor_py.functions.get("PaymentProcessor.charge_card")
    assert fn is not None, "charge_card method not found in SymbolTable"
    assert fn.is_method is True, "charge_card should have is_method=True"


# ─────────────────────────────────────────────────────────────────────────────
# Case 3 — Static method also captured
# ─────────────────────────────────────────────────────────────────────────────

def test_static_method_detected(processor_py: SymbolTable) -> None:
    fn = processor_py.functions.get("PaymentProcessor.supported_currencies")
    assert fn is not None, "supported_currencies not found"
    # It is a method because it's inside a class body
    assert fn.is_method is True


# ─────────────────────────────────────────────────────────────────────────────
# Case 4 — Decorator is captured
# ─────────────────────────────────────────────────────────────────────────────

def test_decorator_captured(processor_py: SymbolTable) -> None:
    fn = processor_py.functions.get("PaymentProcessor.charge_card")
    assert fn is not None
    assert any("retry" in d for d in fn.decorators), (
        f"Expected 'retry' decorator on charge_card, got {fn.decorators}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 5 — Async function detected
# ─────────────────────────────────────────────────────────────────────────────

def test_async_function_detected(processor_py: SymbolTable) -> None:
    fn = processor_py.functions.get("process_batch")
    assert fn is not None, "process_batch not found"
    assert fn.is_async is True, "process_batch should be async"


# ─────────────────────────────────────────────────────────────────────────────
# Case 6 — Nested function detected
# ─────────────────────────────────────────────────────────────────────────────

def test_nested_function_detected(processor_py: SymbolTable) -> None:
    # build_payload is nested inside _call_gateway inside PaymentProcessor.
    # With the class scope on the stack, keys are prefixed with class name.
    fn_names = set(processor_py.functions.keys())
    # Accept either format
    possible_keys = [
        "PaymentProcessor._call_gateway.build_payload",
        "_call_gateway.build_payload",
    ]
    found = any(k in fn_names for k in possible_keys)
    assert found, (
        f"Nested function 'build_payload' inside '_call_gateway' not found. "
        f"Available keys: {fn_names}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 7 — Parameters extracted, self excluded
# ─────────────────────────────────────────────────────────────────────────────

def test_params_exclude_self(processor_py: SymbolTable) -> None:
    fn = processor_py.functions["PaymentProcessor.charge_card"]
    assert "self" not in fn.params, "self should not appear in params list"
    assert "amount" in fn.params
    assert "card_token" in fn.params


def test_top_level_params(processor_py: SymbolTable) -> None:
    fn = processor_py.functions["parse_amount"]
    assert fn.params == ["raw"], f"Expected ['raw'], got {fn.params}"


# ─────────────────────────────────────────────────────────────────────────────
# Case 8 — Line ranges are sane
# ─────────────────────────────────────────────────────────────────────────────

def test_line_range_is_valid(processor_py: SymbolTable) -> None:
    for name, fn in processor_py.functions.items():
        assert fn.line_start >= 1, f"{name}: line_start must be ≥ 1"
        assert fn.line_end >= fn.line_start, f"{name}: line_end must be ≥ line_start"


def test_charge_card_is_substantial(processor_py: SymbolTable) -> None:
    fn = processor_py.functions["PaymentProcessor.charge_card"]
    assert fn.line_count >= 5, (
        f"charge_card has only {fn.line_count} lines — expected a substantial body"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 9 — Call sites recorded
# ─────────────────────────────────────────────────────────────────────────────

def test_call_sites_recorded(processor_py: SymbolTable) -> None:
    assert len(processor_py.call_sites) > 0, "No call sites found in processor.py"


def test_utils_validate_call_site_present(processor_py: SymbolTable) -> None:
    callees = {cs.callee_raw for cs in processor_py.call_sites}
    assert any("validate" in c for c in callees), (
        f"Expected a call to validate; found: {callees}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 10 — Absolute import recorded
# ─────────────────────────────────────────────────────────────────────────────

def test_absolute_import_recorded(processor_py: SymbolTable) -> None:
    modules = {imp.module_path for imp in processor_py.imports}
    assert "payments" in modules or any("payments" in m for m in modules), (
        f"Expected 'payments' import; found: {modules}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 11 — Relative import recorded
# ─────────────────────────────────────────────────────────────────────────────

def test_relative_import_recorded(processor_py: SymbolTable) -> None:
    relative_imports = [imp for imp in processor_py.imports if imp.is_relative]
    assert len(relative_imports) > 0, (
        "Expected at least one relative import in processor.py "
        "(from .validators import validate_card)"
    )
    modules = {imp.module_path for imp in relative_imports}
    assert any("validators" in m for m in modules), (
        f"Expected .validators relative import; found: {modules}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 12 — Star import recorded
# ─────────────────────────────────────────────────────────────────────────────

def test_star_import_recorded(utils_py: SymbolTable) -> None:
    star_imports = [imp for imp in utils_py.imports if imp.is_star]
    assert len(star_imports) > 0, (
        "Expected a star import in utils.py (from os.path import *)"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 13 — Three-level deep nesting
# ─────────────────────────────────────────────────────────────────────────────

def test_deeply_nested_functions(utils_py: SymbolTable) -> None:
    # deep_nested → level_one → level_two
    fn_names = set(utils_py.functions.keys())
    # Accept either format (depends on whether class scope is on stack)
    possible_keys = [
        "deep_nested.level_one.level_two",
        "level_one.level_two",
        "level_two",
    ]
    found = any(k in fn_names for k in possible_keys)
    assert found, (
        f"Three-level nesting not found. Keys: {fn_names}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 14 — class_name attribute populated
# ─────────────────────────────────────────────────────────────────────────────

def test_class_name_populated(processor_py: SymbolTable) -> None:
    fn = processor_py.functions.get("PaymentProcessor.charge_card")
    assert fn is not None
    assert fn.class_name == "PaymentProcessor", (
        f"Expected class_name='PaymentProcessor', got {fn.class_name!r}"
    )


def test_top_level_class_name_is_none(processor_py: SymbolTable) -> None:
    fn = processor_py.functions.get("parse_amount")
    assert fn is not None
    assert fn.class_name is None, (
        f"Top-level function should have class_name=None, got {fn.class_name!r}"
    )
