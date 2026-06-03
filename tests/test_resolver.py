"""
test_resolver.py — Integration tests for SymbolResolver.

These tests build a multi-file SymbolTable collection and verify
that cross-file references get resolved correctly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple.models import CallSite, FunctionDef, ImportEdge, SymbolTable
from ripple.resolver.resolver import SymbolResolver


def make_table(
    module_name: str,
    functions: dict[str, FunctionDef],
    call_sites: list[CallSite] | None = None,
    imports: list[ImportEdge] | None = None,
) -> SymbolTable:
    """Helper to build a SymbolTable for testing without real files."""
    fake_path = Path(f"/project/{module_name.replace('.', '/')}.py").resolve()
    table = SymbolTable(
        file=fake_path,
        language="python",
        functions=functions,
        call_sites=call_sites or [],
        imports=imports or [],
    )
    return table


def make_fn(local_name: str, file: Path, **kwargs) -> FunctionDef:
    return FunctionDef(
        qualified_name=local_name,
        file=file,
        line_start=1,
        line_end=10,
        **kwargs,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Test: FunctionDef gets qualified name after resolver.build
# ─────────────────────────────────────────────────────────────────────────────

def test_functions_are_qualified():
    """Resolver should prefix local names with a derived module path."""
    f = Path("/project/payments/utils.py").resolve()
    fn = make_fn("validate", file=f)
    table = SymbolTable(file=f, language="python", functions={"validate": fn})

    resolver = SymbolResolver([table])
    # The resolver qualifies names; the exact form depends on whether __init__.py
    # files exist.  In a test environment without those files, we just verify
    # that "validate" appears in the global registry in some qualified form.
    matches = [k for k in resolver.all_functions if "validate" in k]
    assert len(matches) >= 1, (
        f"Expected at least one function containing 'validate'; got {list(resolver.all_functions.keys())}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Test: Direct call resolution (Stage 1)
# ─────────────────────────────────────────────────────────────────────────────

def test_direct_qualified_call_resolved():
    """If callee_raw is already a fully-qualified name, resolve it directly."""
    f_api = Path("/project/api.py").resolve()
    f_utils = Path("/project/utils.py").resolve()

    fn_validate = make_fn("validate", file=f_utils)
    fn_process = make_fn("process", file=f_api)

    cs = CallSite(
        caller_qualified_name="process",
        callee_raw="utils.validate",
        file=f_api,
        line=5,
    )

    table_utils = SymbolTable(
        file=f_utils, language="python", functions={"validate": fn_validate}
    )
    table_api = SymbolTable(
        file=f_api,
        language="python",
        functions={"process": fn_process},
        call_sites=[cs],
        imports=[
            ImportEdge(
                source_file=f_api,
                module_path="utils",
                names=["validate"],
                line=1,
            )
        ],
    )

    resolver = SymbolResolver([table_utils, table_api])
    resolver.resolve_all()

    assert cs.callee_qualified_name is not None, "Call site was not resolved"
    assert "validate" in cs.callee_qualified_name


# ─────────────────────────────────────────────────────────────────────────────
# Test: Fuzzy suffix match (Stage 6)
# ─────────────────────────────────────────────────────────────────────────────

def test_fuzzy_suffix_match():
    """When a unique suffix match exists, it should resolve (with warning)."""
    f = Path("/project/payments/processor.py").resolve()
    fn = make_fn("charge_card", file=f)
    table = SymbolTable(file=f, language="python", functions={"charge_card": fn})

    f_caller = Path("/project/api.py").resolve()
    cs = CallSite(
        caller_qualified_name="handle_request",
        callee_raw="charge_card",  # no module prefix
        file=f_caller,
        line=10,
    )
    fn_caller = make_fn("handle_request", file=f_caller)
    table_caller = SymbolTable(
        file=f_caller,
        language="python",
        functions={"handle_request": fn_caller},
        call_sites=[cs],
    )

    resolver = SymbolResolver([table, table_caller])
    resolver.resolve_all()

    assert cs.callee_qualified_name is not None
    assert "charge_card" in cs.callee_qualified_name


# ─────────────────────────────────────────────────────────────────────────────
# Test: self.method() resolves to class method (Stage 5)
# ─────────────────────────────────────────────────────────────────────────────

def test_self_method_resolved():
    """self.save() inside class Foo should resolve to Foo.save."""
    f = Path("/project/models.py").resolve()

    fn_save = FunctionDef(
        qualified_name="Foo.save",
        file=f,
        line_start=5,
        line_end=10,
        is_method=True,
        class_name="Foo",
    )
    fn_process = FunctionDef(
        qualified_name="Foo.process",
        file=f,
        line_start=12,
        line_end=20,
        is_method=True,
        class_name="Foo",
    )
    cs = CallSite(
        caller_qualified_name="Foo.process",
        callee_raw="self.save",
        file=f,
        line=15,
    )

    table = SymbolTable(
        file=f,
        language="python",
        functions={"Foo.save": fn_save, "Foo.process": fn_process},
        call_sites=[cs],
    )

    resolver = SymbolResolver([table])
    resolver.resolve_all()

    assert cs.callee_qualified_name is not None
    assert "save" in cs.callee_qualified_name


# ─────────────────────────────────────────────────────────────────────────────
# Test: Unresolvable call site stays None
# ─────────────────────────────────────────────────────────────────────────────

def test_unresolvable_stays_none():
    """A call to a completely unknown external library should remain unresolved."""
    f = Path("/project/api.py").resolve()
    fn = make_fn("my_func", file=f)
    cs = CallSite(
        caller_qualified_name="my_func",
        callee_raw="totally_unknown_external_library_xyz.do_thing",
        file=f,
        line=1,
    )
    table = SymbolTable(
        file=f, language="python", functions={"my_func": fn}, call_sites=[cs]
    )

    resolver = SymbolResolver([table])
    resolver.resolve_all()

    assert cs.callee_qualified_name is None
