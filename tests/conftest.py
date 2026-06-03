"""
conftest.py — shared pytest fixtures.

pytest discovers this file automatically.  Fixtures defined here are
available to all test modules without explicit import.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple.parsers import make_default_registry
from ripple.parsers.js_parser import JSParser
from ripple.parsers.python_parser import PythonParser

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PY_FIXTURES = FIXTURES_DIR / "python"
JS_FIXTURES = FIXTURES_DIR / "javascript"


@pytest.fixture(scope="session")
def py_parser() -> PythonParser:
    """A single PythonParser instance shared across the test session."""
    return PythonParser()


@pytest.fixture(scope="session")
def js_parser() -> JSParser:
    """A single JSParser instance shared across the test session."""
    return JSParser()


@pytest.fixture(scope="session")
def registry():
    return make_default_registry()


@pytest.fixture
def processor_py(py_parser) -> "SymbolTable":  # noqa: F821
    """Parse the processor.py fixture and return its SymbolTable."""
    return py_parser.parse_file(PY_FIXTURES / "processor.py")


@pytest.fixture
def utils_py(py_parser) -> "SymbolTable":  # noqa: F821
    return py_parser.parse_file(PY_FIXTURES / "utils.py")


@pytest.fixture
def api_js(js_parser) -> "SymbolTable":  # noqa: F821
    return js_parser.parse_file(JS_FIXTURES / "api.js")


@pytest.fixture
def utils_js(js_parser) -> "SymbolTable":  # noqa: F821
    return js_parser.parse_file(JS_FIXTURES / "utils.js")
