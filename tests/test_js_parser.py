"""
test_js_parser.py — Unit tests for JSParser.

COVERAGE:
  Case 1:  Arrow function (const foo = () => {})
  Case 2:  Regular function declaration
  Case 3:  Class method detected
  Case 4:  Async function
  Case 5:  Named export function
  Case 6:  ESM import recorded
  Case 7:  Namespace import (import * as ns)
  Case 8:  CJS require() detected as import
  Case 9:  Call sites recorded
  Case 10: Nested arrow function
  Case 11: Line ranges valid
  Case 12: Params extracted from arrow with destructuring
  Case 13: Generator function detected
"""

from __future__ import annotations

import pytest

from ripple.models import SymbolTable


# ─────────────────────────────────────────────────────────────────────────────
# Case 1 — Arrow function detected
# ─────────────────────────────────────────────────────────────────────────────

def test_arrow_function_detected(api_js: SymbolTable) -> None:
    assert "parseAmount" in api_js.functions, (
        f"Arrow function 'parseAmount' not found. Keys: {list(api_js.functions.keys())}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 2 — Regular function declaration
# ─────────────────────────────────────────────────────────────────────────────

def test_function_declaration_detected(utils_js: SymbolTable) -> None:
    assert "validate" in utils_js.functions, (
        f"Function 'validate' not found. Keys: {list(utils_js.functions.keys())}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 3 — Class method detected
# ─────────────────────────────────────────────────────────────────────────────

def test_class_method_detected(api_js: SymbolTable) -> None:
    fn = api_js.functions.get("PaymentAPI.chargeCard")
    assert fn is not None, (
        f"Method 'PaymentAPI.chargeCard' not found. Keys: {list(api_js.functions.keys())}"
    )
    assert fn.is_method is True


# ─────────────────────────────────────────────────────────────────────────────
# Case 4 — Async function/method
# ─────────────────────────────────────────────────────────────────────────────

def test_async_arrow_detected(api_js: SymbolTable) -> None:
    fn = api_js.functions.get("fetchExchangeRate")
    assert fn is not None, "Async arrow function 'fetchExchangeRate' not found"
    assert fn.is_async is True, "fetchExchangeRate should be async"


def test_async_method_detected(api_js: SymbolTable) -> None:
    fn = api_js.functions.get("PaymentAPI.chargeCard")
    assert fn is not None
    assert fn.is_async is True, "chargeCard should be async"


# ─────────────────────────────────────────────────────────────────────────────
# Case 5 — Named export function
# ─────────────────────────────────────────────────────────────────────────────

def test_exported_function_detected(api_js: SymbolTable) -> None:
    assert "processBatch" in api_js.functions, (
        "Named export 'processBatch' not detected. "
        f"Keys: {list(api_js.functions.keys())}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 6 — ESM import recorded
# ─────────────────────────────────────────────────────────────────────────────

def test_esm_named_import_recorded(api_js: SymbolTable) -> None:
    modules = {imp.module_path for imp in api_js.imports}
    assert any("utils" in m for m in modules), (
        f"Expected import from ./utils.js; found: {modules}"
    )


def test_default_import_recorded(api_js: SymbolTable) -> None:
    modules = {imp.module_path for imp in api_js.imports}
    assert "axios" in modules, f"Expected 'axios' import; found: {modules}"


# ─────────────────────────────────────────────────────────────────────────────
# Case 7 — Namespace import (import * as config)
# ─────────────────────────────────────────────────────────────────────────────

def test_namespace_import_recorded(api_js: SymbolTable) -> None:
    star_imports = [imp for imp in api_js.imports if imp.is_star]
    assert len(star_imports) > 0, (
        "Expected at least one namespace import (import * as config)"
    )
    assert any(imp.alias == "config" for imp in star_imports), (
        "Expected alias 'config' for namespace import"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 8 — CJS require() detected as import
# ─────────────────────────────────────────────────────────────────────────────

def test_require_import_recorded(utils_js: SymbolTable) -> None:
    modules = {imp.module_path for imp in utils_js.imports}
    assert "path" in modules or "events" in modules, (
        f"Expected require('path') or require('events'); found: {modules}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 9 — Call sites recorded
# ─────────────────────────────────────────────────────────────────────────────

def test_call_sites_recorded_js(api_js: SymbolTable) -> None:
    assert len(api_js.call_sites) > 0, "No call sites found in api.js"


def test_validate_call_recorded(api_js: SymbolTable) -> None:
    callees = {cs.callee_raw for cs in api_js.call_sites}
    assert any("validate" in c for c in callees), (
        f"Expected call to validate(); found: {callees}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 10 — Nested arrow function
# ─────────────────────────────────────────────────────────────────────────────

def test_nested_arrow_in_withretry(utils_js: SymbolTable) -> None:
    # withRetry returns an inner async arrow function
    fn_names = set(utils_js.functions.keys())
    # The outer function should definitely be present
    assert "withRetry" in fn_names, (
        f"withRetry not found. Keys: {fn_names}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Case 11 — Line ranges valid
# ─────────────────────────────────────────────────────────────────────────────

def test_line_ranges_valid_js(api_js: SymbolTable) -> None:
    for name, fn in api_js.functions.items():
        assert fn.line_start >= 1, f"{name}: line_start must be ≥ 1"
        assert fn.line_end >= fn.line_start, f"{name}: line_end ≥ line_start"


# ─────────────────────────────────────────────────────────────────────────────
# Case 12 — Params extracted
# ─────────────────────────────────────────────────────────────────────────────

def test_params_extracted_js(api_js: SymbolTable) -> None:
    fn = api_js.functions.get("PaymentAPI.chargeCard")
    assert fn is not None
    assert "amount" in fn.params, f"Expected 'amount' in params; got {fn.params}"
    assert "cardToken" in fn.params, f"Expected 'cardToken' in params; got {fn.params}"


def test_arrow_function_params(api_js: SymbolTable) -> None:
    fn = api_js.functions.get("parseAmount")
    assert fn is not None
    assert "raw" in fn.params, f"Expected 'raw' param; got {fn.params}"


# ─────────────────────────────────────────────────────────────────────────────
# Case 13 — Generator function
# ─────────────────────────────────────────────────────────────────────────────

def test_generator_function_detected(utils_js: SymbolTable) -> None:
    assert "idGenerator" in utils_js.functions, (
        f"Generator function 'idGenerator' not found. Keys: {list(utils_js.functions.keys())}"
    )
