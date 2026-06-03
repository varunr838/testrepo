"""
base.py — Abstract parser interface.

WHY AN ABSTRACT BASE CLASS?
----------------------------
We want Ripple to eventually support Python, JavaScript, TypeScript, Go, Java…
Without an ABC, every new language requires changes in the graph layer.
With the ABC, adding a new language = writing ONE new subclass that satisfies
the `parse_file` contract — the graph layer never changes.

This is the OPEN/CLOSED PRINCIPLE from SOLID:
  Open for extension (add languages), Closed for modification (don't touch graph).

DESIGN NOTE on tree-sitter:
  tree-sitter is a C library with Python bindings.  It parses source code into
  a Concrete Syntax Tree (CST) — a lossless tree that includes every token,
  whitespace, and comment.
  We walk this CST using *queries* (a Scheme-like pattern language) to extract
  the nodes we care about: function_definition, call, import_from, etc.
"""

from __future__ import annotations

import abc
from pathlib import Path

from ripple.models import SymbolTable


class BaseParser(abc.ABC):
    """
    Abstract contract that every language parser must satisfy.

    Subclasses
    ----------
    PythonParser  — src/ripple/parsers/python_parser.py
    JSParser      — src/ripple/parsers/js_parser.py

    The only method you MUST implement is ``parse_file``.
    Everything else (language detection, file extension lists) is provided
    as helpers so subclasses don't repeat boilerplate.
    """

    # Subclasses declare which file extensions they handle.
    # This allows the ParserRegistry to auto-select the right parser.
    EXTENSIONS: tuple[str, ...] = ()

    @abc.abstractmethod
    def parse_file(self, path: Path) -> SymbolTable:
        """
        Parse ONE source file and return a fully-populated SymbolTable.

        Contract
        --------
        • Must NOT raise on parse errors — return a partial SymbolTable and
          log a warning.  We never want a single bad file to crash the whole
          analysis.
        • All Paths inside the returned SymbolTable must be absolute.
        • ``functions`` keys must be LOCAL qualified names
          (e.g. ``MyClass.my_method``).  The module prefix is added by
          the resolver, which has global context.
        • ``call_sites`` may have ``callee_qualified_name = None``; the
          resolver fills that in.
        """
        ...

    # ── Helpers available to all subclasses ──────────────────────────────────

    @staticmethod
    def read_bytes(path: Path) -> bytes:
        """Read file as bytes (tree-sitter requires bytes, not str)."""
        try:
            return path.read_bytes()
        except OSError as exc:
            raise FileNotFoundError(f"Cannot read {path}: {exc}") from exc

    @staticmethod
    def node_text(node, source: bytes) -> str:
        """Extract the raw source text of a tree-sitter node as a Python str."""
        return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")

    @staticmethod
    def build_qualified_name(*parts: str | None) -> str:
        """
        Join non-empty parts with dots.

        Example: build_qualified_name("MyClass", "my_method") → "MyClass.my_method"
        Example: build_qualified_name(None, "top_level_fn") → "top_level_fn"
        """
        return ".".join(p for p in parts if p)


# ─────────────────────────────────────────────────────────────────────────────
# Parser Registry — maps file extensions to parser instances
# ─────────────────────────────────────────────────────────────────────────────


class ParserRegistry:
    """
    Maintains a mapping from file extension → parser instance.

    Usage
    -----
        registry = ParserRegistry()
        registry.register(PythonParser())
        registry.register(JSParser())

        table = registry.parse(Path("src/payments/processor.py"))

    WHY a registry instead of hard-coded if/elif?
    •  Adding a new language requires zero changes here — just register it.
    •  Tests can register mock parsers to test the graph layer in isolation.
    """

    def __init__(self) -> None:
        self._parsers: dict[str, BaseParser] = {}  # ext → parser

    def register(self, parser: BaseParser) -> None:
        for ext in parser.EXTENSIONS:
            self._parsers[ext] = parser

    def parse(self, path: Path) -> SymbolTable | None:
        """Return SymbolTable for path, or None if no parser handles this extension."""
        parser = self._parsers.get(path.suffix.lower())
        if parser is None:
            return None
        return parser.parse_file(path)

    def can_parse(self, path: Path) -> bool:
        return path.suffix.lower() in self._parsers

    @property
    def supported_extensions(self) -> list[str]:
        return list(self._parsers.keys())
