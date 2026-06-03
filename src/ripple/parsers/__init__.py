"""
__init__.py for parsers sub-package.
Exports the registry factory so callers don't need to import individual parsers.
"""

from ripple.parsers.base import BaseParser, ParserRegistry
from ripple.parsers.js_parser import JSParser
from ripple.parsers.python_parser import PythonParser


def make_default_registry() -> ParserRegistry:
    """
    Create and return a ParserRegistry pre-loaded with all built-in parsers.

    Why a factory function instead of a module-level singleton?
    -----------------------------------------------------------
    Tests need fresh registry instances so they can register mock parsers
    without cross-contaminating each other.
    """
    registry = ParserRegistry()
    registry.register(PythonParser())
    registry.register(JSParser())
    return registry


__all__ = ["BaseParser", "ParserRegistry", "PythonParser", "JSParser", "make_default_registry"]
