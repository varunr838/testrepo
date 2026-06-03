"""
models.py — Core data structures (dataclasses) for Ripple.

WHY DATACLASSES + PYDANTIC?
  • Pure Python dataclasses give us named fields and __repr__ for free.
  • Pydantic's @dataclass wrapper adds runtime type validation — if a parser
    accidentally puts an int where a str is expected, we get a clear error
    instead of a silent bug that corrupts the graph later.

DESIGN DECISION — "qualified name" as the dict key:
  Every symbol is identified by its FULLY QUALIFIED name:
      payments.processor.charge_card
  This is: <module_path_from_project_root>.<class_or_function_chain>
  Advantages:
    1. No collisions between same-named functions in different files.
    2. The resolver can map any call-site string to this key deterministically.
    3. The graph layer never needs to look at file paths — it works purely
       on qualified names.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


# ─────────────────────────────────────────────────────────────────────────────
# FunctionDef — a single callable unit (function, method, arrow fn, …)
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class FunctionDef:
    """
    Represents one discovered callable in the codebase.

    Fields
    ------
    qualified_name : str
        Globally unique dotted path, e.g. ``payments.processor.charge_card``.
        Built by the resolver as: ``<module>.<class?>.<function>``.
    file : Path
        Absolute path to the source file.
    line_start : int
        1-based line number where the function body begins.
    line_end : int
        1-based line number where the function body ends.
    params : list[str]
        Ordered list of parameter names (excluding ``self``/``cls``).
    is_method : bool
        True if this def lives inside a class body.
    decorators : list[str]
        Decorator names, e.g. ``["staticmethod", "app.route('/pay')"]``.
        Important for Ripple: a decorator like ``@celery.task`` means the
        function is also an async worker — an extra blast radius dimension.
    is_async : bool
        Whether the function is declared async.
    class_name : str | None
        The enclosing class name, or None for module-level functions.
    """

    qualified_name: str
    file: Path
    line_start: int
    line_end: int
    params: list[str] = field(default_factory=list)
    is_method: bool = False
    decorators: list[str] = field(default_factory=list)
    is_async: bool = False
    class_name: str | None = None

    # Convenience: total line count of the function body
    @property
    def line_count(self) -> int:
        return self.line_end - self.line_start + 1

    def __hash__(self) -> int:  # needed to put FunctionDefs in sets / graph nodes
        return hash(self.qualified_name)

    def to_dict(self) -> dict:
        """Serialisable form for the JSON impact report."""
        return {
            "qualified_name": self.qualified_name,
            "file": str(self.file),
            "line_start": self.line_start,
            "line_end": self.line_end,
            "params": self.params,
            "is_method": self.is_method,
            "decorators": self.decorators,
            "is_async": self.is_async,
            "class_name": self.class_name,
        }


# ─────────────────────────────────────────────────────────────────────────────
# CallSite — one place in the code where a function is CALLED
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class CallSite:
    """
    Represents one function-call expression found in source.

    Why track call-sites separately from FunctionDefs?
    ---------------------------------------------------
    A FunctionDef tells us WHERE a function lives.
    A CallSite tells us WHO calls it and WHERE.
    The graph layer turns (CallSite → FunctionDef) pairs into directed edges.

    Fields
    ------
    caller_qualified_name : str
        The function that CONTAINS this call expression.
    callee_raw : str
        The call as written in source: ``"utils.validate"``, ``"self.save"``.
        The resolver will later resolve this to a qualified_name.
    callee_qualified_name : str | None
        Filled in by the resolver; None until resolution runs.
    file : Path
        Source file containing this call.
    line : int
        Line number of the call expression.
    """

    caller_qualified_name: str
    callee_raw: str
    file: Path
    line: int
    callee_qualified_name: str | None = None  # set after resolution

    def __repr__(self) -> str:
        resolved = self.callee_qualified_name or "?unresolved"
        return (
            f"CallSite({self.caller_qualified_name!r} → {resolved!r} "
            f"@ {self.file.name}:{self.line})"
        )


# ─────────────────────────────────────────────────────────────────────────────
# ImportEdge — one import statement
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class ImportEdge:
    """
    Represents a single import statement inside a file.

    Why track imports?
    ------------------
    • They give us the MODULE-LEVEL dependency graph (separate from the
      call graph).  A service that *imports* another module is coupled to it
      even if it never calls any of its functions directly.
    • The resolver uses them to disambiguate ``validate()`` — is it
      ``utils.validate`` or ``validators.validate``?  Import edges answer that.

    Fields
    ------
    source_file : Path
        File that contains the import statement.
    module_path : str
        The dotted module being imported, e.g. ``payments.utils``.
    names : list[str]
        Specific names imported: ``from x import a, b`` → ``["a", "b"]``.
        Empty list means ``import x`` (whole module imported).
    alias : str | None
        ``import numpy as np`` → alias = ``"np"``.
    is_star : bool
        ``from module import *`` — these are the hardest to resolve because
        every name in that module is now available without qualification.
    is_relative : bool
        ``from . import sibling`` — relative imports require knowing the
        package structure to resolve.
    line : int
        Line number in source_file.
    """

    source_file: Path
    module_path: str
    names: list[str] = field(default_factory=list)
    alias: str | None = None
    is_star: bool = False
    is_relative: bool = False
    line: int = 0


# ─────────────────────────────────────────────────────────────────────────────
# SymbolTable — the primary output of parsing one file
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class SymbolTable:
    """
    Everything the parser extracted from ONE source file.

    This is the "contract" between parsers and the graph layer:
      Parser  → produces SymbolTable
      Resolver → enriches CallSite.callee_qualified_name
      Graph   → consumes SymbolTable to build nodes + edges

    Attributes
    ----------
    file : Path
        Source file this table was built from.
    functions : dict[str, FunctionDef]
        qualified_name → FunctionDef.  Key is the *local* qualified name
        (resolver adds the module prefix later).
    call_sites : list[CallSite]
        All call expressions found in this file.
    imports : list[ImportEdge]
        All import statements found in this file.
    language : str
        ``"python"`` | ``"javascript"`` | ``"typescript"``
    """

    file: Path
    language: str
    functions: dict[str, FunctionDef] = field(default_factory=dict)
    call_sites: list[CallSite] = field(default_factory=list)
    imports: list[ImportEdge] = field(default_factory=list)

    def merge(self, other: "SymbolTable") -> None:
        """Merge another SymbolTable into this one (used by the index builder)."""
        self.functions.update(other.functions)
        self.call_sites.extend(other.call_sites)
        self.imports.extend(other.imports)

    def summary(self) -> str:
        return (
            f"SymbolTable({self.file.name}: "
            f"{len(self.functions)} fns, "
            f"{len(self.call_sites)} calls, "
            f"{len(self.imports)} imports)"
        )
