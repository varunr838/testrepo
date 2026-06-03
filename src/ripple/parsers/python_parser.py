"""
python_parser.py — tree-sitter-based Python parser for Ripple.

HIGH-LEVEL FLOW
---------------
1.  Load the source file as bytes (tree-sitter works on bytes).
2.  Parse into a Concrete Syntax Tree (CST) using tree-sitter-python grammar.
3.  Walk every node in a depth-first traversal.
4.  For each ``function_definition`` or ``decorated_definition`` node:
      a. Extract name, line range, parameters, decorators.
      b. Track whether we're inside a class body (→ is_method = True).
      c. Handle nested functions (inner scope pushed on a stack).
5.  For each ``call`` node: record a CallSite.
6.  For each ``import_statement`` or ``import_from_statement``: record ImportEdge.
7.  Return a populated SymbolTable.

KEY CHALLENGE — nested scopes
------------------------------
Python allows functions inside functions (closures, factories).
We maintain a STACK of ``_Scope`` objects.
When we enter a function_definition we push; when we leave we pop.
The current stack gives us the "caller" context for any call_site we find.

  def outer():         ← push scope "outer"
      x = inner()      ← CallSite(caller="outer", callee="inner")
      def inner():     ← push scope "outer.inner"
          y = helper() ← CallSite(caller="outer.inner", callee="helper")
                       ← pop "outer.inner"
                       ← pop "outer"

KEY CHALLENGE — decorators
--------------------------
In the CST, ``@app.route('/pay')`` wraps the function in a
``decorated_definition`` node.  We extract decorators BEFORE processing the
inner function_definition so they get attached to the FunctionDef.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

from ripple.models import CallSite, FunctionDef, ImportEdge, SymbolTable
from ripple.parsers.base import BaseParser

logger = logging.getLogger(__name__)

# Build the tree-sitter Language object once at module load.
# tree_sitter_python ships a compiled .so / .pyd — Language() wraps it.
PY_LANGUAGE = Language(tspython.language())


@dataclass
class _Scope:
    """
    Internal stack frame tracking our position in the function hierarchy.

    name       — local qualified name so far, e.g. "MyClass.outer.inner"
    class_name — nearest enclosing class name (None at module level)
    node       — the tree-sitter node so we know when to pop
    """

    name: str
    class_name: str | None
    node: Node


class PythonParser(BaseParser):
    """
    Extracts FunctionDefs, CallSites, and ImportEdges from Python source.

    Handles:
    ✓ Top-level functions
    ✓ Class methods (instance, class, static)
    ✓ Nested / inner functions (arbitrary depth)
    ✓ Async functions
    ✓ Decorators (simple and complex like @app.route('/x'))
    ✓ ``import X`` and ``from X import Y, Z``
    ✓ Relative imports (``from . import sibling``)
    ✓ Star imports (``from module import *``)
    ✓ All call expressions (method calls, chained calls, etc.)
    """

    EXTENSIONS = (".py", ".pyi")

    def __init__(self) -> None:
        self._parser = Parser(PY_LANGUAGE)

    # ── Public API ────────────────────────────────────────────────────────────

    def parse_file(self, path: Path) -> SymbolTable:
        source = self.read_bytes(path)
        try:
            tree = self._parser.parse(source)
        except Exception as exc:  # noqa: BLE001
            logger.warning("tree-sitter failed on %s: %s", path, exc)
            return SymbolTable(file=path.resolve(), language="python")

        table = SymbolTable(file=path.resolve(), language="python")
        self._walk(tree.root_node, source, table, scope_stack=[], current_class=None)
        return table

    # ── Private recursive walker ──────────────────────────────────────────────

    def _walk(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
    ) -> None:
        """
        Depth-first traversal of the CST.

        We handle three node types and recurse into everything else.
        scope_stack and current_class are passed by reference (lists are mutable),
        so the recursion correctly tracks nested scopes.
        """

        # ── 1. Class body — track current class name for methods ──────────────
        if node.type == "class_definition":
            class_name = self._get_field_text(node, "name", source)
            # Recurse into the class body with updated class context.
            # Push class_name onto scope stack so methods get prefix "ClassName.method"
            class_scope = _Scope(name=class_name, class_name=class_name, node=node)
            scope_stack.append(class_scope)
            for child in node.children:
                self._walk(child, source, table, scope_stack, class_name)
            scope_stack.pop()
            return  # don't fall through to generic recursion

        # ── 2. Decorated definition — @decorator\ndef fn(): … ─────────────────
        if node.type == "decorated_definition":
            decorators = self._extract_decorators(node, source)
            # The actual definition is the last child
            definition = node.children[-1]
            self._process_function(
                definition, source, table, scope_stack, current_class, decorators
            )
            return

        # ── 3. Function definition (sync or async) ───────────────────────────
        # In tree-sitter-python 0.22+, async def is STILL node type
        # "function_definition" — the 'async' keyword is a CHILD node of type "async".
        if node.type == "function_definition":
            self._process_function(node, source, table, scope_stack, current_class, [])
            return

        # ── 4. Call expression ────────────────────────────────────────────────
        if node.type == "call":
            caller = scope_stack[-1].name if scope_stack else "<module>"
            callee_raw = self._extract_callee(node, source)
            if callee_raw:
                table.call_sites.append(
                    CallSite(
                        caller_qualified_name=caller,
                        callee_raw=callee_raw,
                        file=table.file,
                        line=node.start_point[0] + 1,  # tree-sitter is 0-based
                    )
                )
            # Still recurse — a call may contain nested calls as arguments

        # ── 5. Import statements ──────────────────────────────────────────────
        if node.type == "import_statement":
            table.imports.extend(self._parse_import(node, source, table.file))
            return  # imports have no sub-nodes we care about

        if node.type == "import_from_statement":
            table.imports.extend(self._parse_from_import(node, source, table.file))
            return

        # ── Generic: recurse into all children ───────────────────────────────
        for child in node.children:
            self._walk(child, source, table, scope_stack, current_class)

    # ── Function processing ───────────────────────────────────────────────────

    def _process_function(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
        decorators: list[str],
        is_async_override: bool = False,
    ) -> None:
        """Extract a FunctionDef and recurse into the function body."""
        fn_name = self._get_field_text(node, "name", source)
        if not fn_name:
            return

        is_async = is_async_override or self._has_async_child(node)
        params = self._extract_params(node, source)

        # Build the LOCAL qualified name (module prefix added by resolver later)
        # e.g. if we're inside class scope "MyClass" and fn is "charge_card":
        #       scope_stack[-1].name = "MyClass"
        #       local_qualified = "MyClass.charge_card"
        # For nested functions inside a method:
        #       scope_stack = [_Scope("MyClass"), _Scope("MyClass.charge_card")]
        #       fn_name = "helper"
        #       local_qualified = "MyClass.charge_card.helper"
        parent_name = scope_stack[-1].name if scope_stack else None
        local_qualified = self.build_qualified_name(parent_name, fn_name)

        fn_def = FunctionDef(
            qualified_name=local_qualified,
            file=table.file,
            line_start=node.start_point[0] + 1,
            line_end=node.end_point[0] + 1,
            params=params,
            is_method=current_class is not None,
            decorators=decorators,
            is_async=is_async,
            class_name=current_class,
        )
        table.functions[local_qualified] = fn_def

        # Push this function onto the scope stack, recurse, then pop
        scope = _Scope(name=local_qualified, class_name=current_class, node=node)
        scope_stack.append(scope)
        body = node.child_by_field_name("body")
        if body:
            for child in body.children:
                self._walk(child, source, table, scope_stack, current_class)
        scope_stack.pop()

    # ── Decorator extraction ──────────────────────────────────────────────────

    def _extract_decorators(self, decorated_node: Node, source: bytes) -> list[str]:
        """
        Collect all @decorator expressions from a decorated_definition node.

        ``@app.route('/pay')`` is stored as a ``decorator`` node whose text
        we capture verbatim (minus the leading @).
        """
        decorators: list[str] = []
        for child in decorated_node.children:
            if child.type == "decorator":
                # Decorator text includes the '@'; strip it
                text = self.node_text(child, source).lstrip("@").strip()
                decorators.append(text)
        return decorators

    # ── Parameter extraction ──────────────────────────────────────────────────

    def _extract_params(self, fn_node: Node, source: bytes) -> list[str]:
        """
        Return ordered list of parameter names, excluding self/cls.

        tree-sitter's parameters node contains:
          identifier nodes (plain params)
          default_parameter  → name = value
          typed_parameter    → name: Type
          list_splat_pattern → *args
          dictionary_splat_pattern → **kwargs
        """
        params: list[str] = []
        params_node = fn_node.child_by_field_name("parameters")
        if not params_node:
            return params

        for child in params_node.children:
            name = None
            if child.type == "identifier":
                name = self.node_text(child, source)
            elif child.type in ("default_parameter", "typed_default_parameter"):
                # def fn(x=1) or def fn(x: int = 1)
                name_node = child.child_by_field_name("name")
                if name_node:
                    name = self.node_text(name_node, source)
            elif child.type == "typed_parameter":
                # def fn(x: int) — the first identifier child is the name
                for sub in child.children:
                    if sub.type == "identifier":
                        name = self.node_text(sub, source)
                        break
            elif child.type == "list_splat_pattern":
                # *args
                for sub in child.children:
                    if sub.type == "identifier":
                        name = self.node_text(sub, source)
                        break
            elif child.type == "dictionary_splat_pattern":
                # **kwargs
                for sub in child.children:
                    if sub.type == "identifier":
                        name = self.node_text(sub, source)
                        break

            if name and name not in ("self", "cls"):
                params.append(name)

        return params

    # ── Call site extraction ──────────────────────────────────────────────────

    def _extract_callee(self, call_node: Node, source: bytes) -> str | None:
        """
        Extract what's being called from a ``call`` node.

        Examples in source → what we extract:
          validate(x)          → "validate"
          utils.validate(x)    → "utils.validate"
          self.save()          → "self.save"
          obj.method.call()    → "obj.method.call"
        """
        fn_node = call_node.child_by_field_name("function")
        if fn_node is None:
            return None
        return self.node_text(fn_node, source).strip()

    # ── Import parsing ────────────────────────────────────────────────────────

    def _parse_import(self, node: Node, source: bytes, file: Path) -> list[ImportEdge]:
        """
        Handle: ``import os``, ``import os.path``, ``import numpy as np``

        tree-sitter represents ``import a, b as B`` as:
          import_statement
            dotted_name: a
            aliased_import
              name: b
              alias: B
        """
        edges: list[ImportEdge] = []
        for child in node.children:
            if child.type == "dotted_name":
                edges.append(
                    ImportEdge(
                        source_file=file,
                        module_path=self.node_text(child, source),
                        line=node.start_point[0] + 1,
                    )
                )
            elif child.type == "aliased_import":
                name_node = child.child_by_field_name("name")
                alias_node = child.child_by_field_name("alias")
                if name_node:
                    edges.append(
                        ImportEdge(
                            source_file=file,
                            module_path=self.node_text(name_node, source),
                            alias=self.node_text(alias_node, source) if alias_node else None,
                            line=node.start_point[0] + 1,
                        )
                    )
        return edges

    def _parse_from_import(
        self, node: Node, source: bytes, file: Path
    ) -> list[ImportEdge]:
        """
        Handle: ``from payments import utils``
                ``from .sibling import helper``
                ``from module import *``
                ``from pkg import A, B as BB``

        The ``level`` field of the node tells us the number of leading dots
        (relative import depth).  level > 0 → is_relative = True.
        """
        # Count leading dots for relative imports
        level = 0
        for child in node.children:
            if child.type == "relative_import":
                # count dot children
                level = sum(1 for c in child.children if c.type in (".", "import_prefix"))
                break

        # module name (may be absent for bare ``from . import x``)
        module_node = node.child_by_field_name("module_name")
        module_path = self.node_text(module_node, source) if module_node else ""

        # Prefix dots for relative imports (we store them explicitly)
        relative_prefix = "." * level

        names: list[str] = []
        is_star = False
        alias: str | None = None

        # Iterate import-list children
        for child in node.children:
            if child.type == "wildcard_import":
                is_star = True
            elif child.type == "import_prefix":
                continue  # already counted
            elif child.type == "dotted_name" and child != module_node:
                names.append(self.node_text(child, source))
            elif child.type == "aliased_import":
                name_node = child.child_by_field_name("name")
                alias_node = child.child_by_field_name("alias")
                if name_node:
                    names.append(self.node_text(name_node, source))
                if alias_node and not alias:
                    alias = self.node_text(alias_node, source)
            elif child.type == "identifier":
                # plain name: from x import y
                if child != module_node:
                    names.append(self.node_text(child, source))

        return [
            ImportEdge(
                source_file=file,
                module_path=relative_prefix + module_path,
                names=names,
                alias=alias,
                is_star=is_star,
                is_relative=level > 0,
                line=node.start_point[0] + 1,
            )
        ]

    # ── Utilities ─────────────────────────────────────────────────────────────

    def _get_field_text(self, node: Node, field_name: str, source: bytes) -> str | None:
        child = node.child_by_field_name(field_name)
        if child is None:
            return None
        return self.node_text(child, source)

    @staticmethod
    def _has_async_child(node) -> bool:
        '''Detect async functions by checking for async child keyword node.'''
        for child in node.children:
            if child.type == 'async':
                return True
            if child.type in ('def', 'identifier'):
                break
        return False
