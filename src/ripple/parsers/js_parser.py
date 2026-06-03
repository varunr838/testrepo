"""
js_parser.py — tree-sitter-based JavaScript / TypeScript parser for Ripple.

SUPPORTED CONSTRUCTS
--------------------
Functions:
  function foo() {}            → function_declaration
  const foo = () => {}         → arrow_function (via variable_declarator)
  const foo = function() {}    → function (anonymous, via variable_declarator)
  class Foo { bar() {} }       → method_definition inside class_declaration
  export function foo() {}     → export_statement wrapping function_declaration
  export default function() {} → export_statement with anonymous function
  async function foo() {}      → async modifier detected on any of the above

Imports:
  const x = require('mod')           → require() call → ImportEdge
  import foo from 'mod'              → import_statement
  import { a, b } from 'mod'         → named imports
  import * as ns from 'mod'          → namespace import
  import type { T } from 'mod'       → TypeScript type import (still tracked)

Calls:
  foo()                         → CallSite(callee_raw="foo")
  obj.method()                  → CallSite(callee_raw="obj.method")
  await service.process()       → CallSite(callee_raw="service.process")

LANGUAGE SELECTION
------------------
tree-sitter-typescript ships TWO grammars: typescript and tsx.
We pick based on file extension.  Both grammars are superset of JS —
TypeScript-specific syntax (type annotations, generics) is parsed but
ignored for Ripple's purposes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import tree_sitter_javascript as tsjavascript
import tree_sitter_typescript as tstypescript
from tree_sitter import Language, Node, Parser

from ripple.models import CallSite, FunctionDef, ImportEdge, SymbolTable
from ripple.parsers.base import BaseParser

logger = logging.getLogger(__name__)

# Build language objects once
JS_LANGUAGE = Language(tsjavascript.language())
TS_LANGUAGE = Language(tstypescript.language_typescript())
TSX_LANGUAGE = Language(tstypescript.language_tsx())


@dataclass
class _Scope:
    name: str
    node: Node


# Node types that wrap a function in a name (via variable declarator)
_FUNCTION_NODE_TYPES = frozenset(
    [
        "function_declaration",
        "function",           # anonymous function expression
        "arrow_function",
        "generator_function_declaration",
        "generator_function",
    ]
)

_METHOD_NODE_TYPES = frozenset(["method_definition", "pair"])  # pair for object methods


class JSParser(BaseParser):
    """
    Extracts FunctionDefs, CallSites, ImportEdges from JS/TS files.
    """

    EXTENSIONS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".d.ts")

    def __init__(self) -> None:
        self._js_parser = Parser(JS_LANGUAGE)
        self._ts_parser = Parser(TS_LANGUAGE)
        self._tsx_parser = Parser(TSX_LANGUAGE)

    # ── Public API ────────────────────────────────────────────────────────────

    def parse_file(self, path: Path) -> SymbolTable:
        source = self.read_bytes(path)
        ext = path.suffix.lower()

        try:
            if ext == ".tsx":
                tree = self._tsx_parser.parse(source)
                lang = "tsx"
            elif ext in (".ts", ".d.ts"):
                tree = self._ts_parser.parse(source)
                lang = "typescript"
            else:
                tree = self._js_parser.parse(source)
                lang = "javascript"
        except Exception as exc:  # noqa: BLE001
            logger.warning("tree-sitter failed on %s: %s", path, exc)
            return SymbolTable(file=path.resolve(), language="javascript")

        table = SymbolTable(file=path.resolve(), language=lang)
        self._walk(tree.root_node, source, table, scope_stack=[], current_class=None)
        return table

    # ── Recursive walker ──────────────────────────────────────────────────────

    def _walk(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
    ) -> None:

        # ── Class declaration ──────────────────────────────────────────────────
        if node.type == "class_declaration":
            class_name_node = node.child_by_field_name("name")
            class_name = (
                self.node_text(class_name_node, source) if class_name_node else None
            )
            # Push class onto scope stack so methods get prefix "ClassName.method"
            if class_name:
                class_scope = _Scope(name=class_name, node=node)
                scope_stack.append(class_scope)
                for child in node.children:
                    self._walk(child, source, table, scope_stack, class_name)
                scope_stack.pop()
            else:
                for child in node.children:
                    self._walk(child, source, table, scope_stack, class_name)
            return

        # ── Method definition inside a class ──────────────────────────────────
        if node.type == "method_definition":
            self._process_method(node, source, table, scope_stack, current_class)
            return

        # ── Export statement — unwrap and process inner ────────────────────────
        if node.type == "export_statement":
            self._process_export(node, source, table, scope_stack, current_class)
            return

        # ── Variable declarator: const foo = () => {} ─────────────────────────
        if node.type == "variable_declarator":
            self._process_variable_declarator(
                node, source, table, scope_stack, current_class
            )
            return

        # ── Plain function declaration: function foo() {} ──────────────────────
        if node.type in ("function_declaration", "generator_function_declaration"):
            self._process_function_declaration(
                node, source, table, scope_stack, current_class
            )
            return

        # ── Call expression ────────────────────────────────────────────────────
        if node.type == "call_expression":
            self._process_call(node, source, table, scope_stack)

        # ── Import statement ───────────────────────────────────────────────────
        if node.type == "import_statement":
            table.imports.extend(self._parse_import_statement(node, source, table.file))
            return  # no useful children

        # ── Require call: const x = require('mod') ────────────────────────────
        if node.type == "call_expression":
            edge = self._parse_require(node, source, table.file)
            if edge:
                table.imports.append(edge)
                return  # require() itself is not a "business logic" call

        # ── Generic recursion ─────────────────────────────────────────────────
        for child in node.children:
            self._walk(child, source, table, scope_stack, current_class)

    # ── Function processors ───────────────────────────────────────────────────

    def _process_function_declaration(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
    ) -> None:
        """Handle: function foo(a, b) { ... }"""
        name_node = node.child_by_field_name("name")
        fn_name = self.node_text(name_node, source) if name_node else "<anonymous>"
        self._register_function(
            fn_name, node, source, table, scope_stack, current_class, is_method=False
        )

    def _process_method(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
    ) -> None:
        """Handle: class Foo { bar(x) { ... } }"""
        name_node = node.child_by_field_name("name")
        fn_name = self.node_text(name_node, source) if name_node else "<anonymous>"
        self._register_function(
            fn_name, node, source, table, scope_stack, current_class, is_method=True
        )

    def _process_variable_declarator(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
    ) -> None:
        """
        Handle: const foo = () => {}   or   const foo = function() {}

        A variable_declarator has:
          name field → identifier (the variable name = function name)
          value field → arrow_function | function | ...
        """
        name_node = node.child_by_field_name("name")
        value_node = node.child_by_field_name("value")

        if name_node is None or value_node is None:
            return
        if value_node.type not in ("arrow_function", "function", "generator_function"):
            # It's just a regular variable, not a function
            # But still recurse so we catch calls/imports inside
            for child in node.children:
                self._walk(child, source, table, scope_stack, current_class)
            return

        fn_name = self.node_text(name_node, source)
        self._register_function(
            fn_name, value_node, source, table, scope_stack, current_class,
            is_method=False
        )

    def _process_export(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
    ) -> None:
        """
        Unwrap export statements and process the inner declaration.
        export function foo() {}  →  process function_declaration
        export default () => {}   →  anonymous arrow function
        """
        for child in node.children:
            if child.type in ("function_declaration", "generator_function_declaration"):
                self._process_function_declaration(
                    child, source, table, scope_stack, current_class
                )
                return
            if child.type == "class_declaration":
                class_name_node = child.child_by_field_name("name")
                class_name = (
                    self.node_text(class_name_node, source) if class_name_node else None
                )
                for sub in child.children:
                    self._walk(sub, source, table, scope_stack, class_name)
                return
            if child.type in ("arrow_function", "function"):
                # export default () => {}
                self._register_function(
                    "<default>", child, source, table, scope_stack, current_class,
                    is_method=False
                )
                return
        # Fallthrough — recurse for other export forms
        for child in node.children:
            self._walk(child, source, table, scope_stack, current_class)

    def _register_function(
        self,
        fn_name: str,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
        current_class: str | None,
        is_method: bool,
    ) -> None:
        """Create FunctionDef, add to table, recurse into body."""
        is_async = self._is_async(node, source)
        params = self._extract_params(node, source)

        parent_name = scope_stack[-1].name if scope_stack else None
        local_qualified = self.build_qualified_name(parent_name, fn_name)

        fn_def = FunctionDef(
            qualified_name=local_qualified,
            file=table.file,
            line_start=node.start_point[0] + 1,
            line_end=node.end_point[0] + 1,
            params=params,
            is_method=is_method,
            is_async=is_async,
            class_name=current_class,
        )
        table.functions[local_qualified] = fn_def

        scope = _Scope(name=local_qualified, node=node)
        scope_stack.append(scope)

        body = node.child_by_field_name("body")
        if body:
            for child in body.children:
                self._walk(child, source, table, scope_stack, current_class)

        scope_stack.pop()

    # ── Call site extraction ──────────────────────────────────────────────────

    def _process_call(
        self,
        node: Node,
        source: bytes,
        table: SymbolTable,
        scope_stack: list[_Scope],
    ) -> None:
        caller = scope_stack[-1].name if scope_stack else "<module>"
        fn_node = node.child_by_field_name("function")
        if fn_node is None:
            return

        callee_raw = self.node_text(fn_node, source).strip()
        if callee_raw:
            table.call_sites.append(
                CallSite(
                    caller_qualified_name=caller,
                    callee_raw=callee_raw,
                    file=table.file,
                    line=node.start_point[0] + 1,
                )
            )

    # ── Import parsing ────────────────────────────────────────────────────────

    def _parse_import_statement(
        self, node: Node, source: bytes, file: Path
    ) -> list[ImportEdge]:
        """
        Handle ESM imports:
          import defaultExport from 'module'
          import { named1, named2 as alias } from 'module'
          import * as ns from 'module'
          import 'module'  (side-effect import)
        """
        # Find the module source string (the quoted path)
        source_node = node.child_by_field_name("source")
        if source_node is None:
            return []

        raw_path = self.node_text(source_node, source).strip("'\"")
        names: list[str] = []
        alias: str | None = None
        is_star = False

        for child in node.children:
            if child.type == "import_clause":
                for sub in child.children:
                    if sub.type == "identifier":
                        # default import: import Foo from '...'
                        names.append(self.node_text(sub, source))
                    elif sub.type == "named_imports":
                        # import { a, b as B }
                        for spec in sub.children:
                            if spec.type == "import_specifier":
                                name_node = spec.child_by_field_name("name")
                                alias_node = spec.child_by_field_name("alias")
                                if name_node:
                                    names.append(self.node_text(name_node, source))
                                if alias_node:
                                    alias = self.node_text(alias_node, source)
                    elif sub.type == "namespace_import":
                        # import * as ns
                        is_star = True
                        for id_node in sub.children:
                            if id_node.type == "identifier":
                                alias = self.node_text(id_node, source)

        return [
            ImportEdge(
                source_file=file,
                module_path=raw_path,
                names=names,
                alias=alias,
                is_star=is_star,
                line=node.start_point[0] + 1,
            )
        ]

    def _parse_require(self, node: Node, source: bytes, file: Path) -> ImportEdge | None:
        """
        Detect: require('some-module') and extract as ImportEdge.

        require() is a call_expression where:
          function → identifier with text "require"
          arguments → first child is a string literal
        """
        fn_node = node.child_by_field_name("function")
        if fn_node is None or self.node_text(fn_node, source) != "require":
            return None

        args = node.child_by_field_name("arguments")
        if args is None:
            return None

        # First argument should be the module path string
        for child in args.children:
            if child.type in ("string", "template_string"):
                raw_path = self.node_text(child, source).strip("'\"` ")
                return ImportEdge(
                    source_file=file,
                    module_path=raw_path,
                    line=node.start_point[0] + 1,
                )
        return None

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _extract_params(self, fn_node: Node, source: bytes) -> list[str]:
        """Extract parameter names from a function/arrow_function node."""
        params: list[str] = []
        params_node = fn_node.child_by_field_name("parameters")
        if params_node is None:
            # Arrow function with single param: x => x * 2
            # The parameter is directly a child named "parameter"
            param = fn_node.child_by_field_name("parameter")
            if param and param.type == "identifier":
                params.append(self.node_text(param, source))
            return params

        for child in params_node.children:
            if child.type == "identifier":
                params.append(self.node_text(child, source))
            elif child.type in (
                "assignment_pattern",      # default: foo = 42
                "rest_pattern",            # ...rest
                "object_pattern",          # destructuring
                "array_pattern",           # destructuring
            ):
                # For destructured/default params, get the first identifier
                for sub in child.children:
                    if sub.type == "identifier":
                        params.append(self.node_text(sub, source))
                        break
            elif child.type == "required_parameter":
                # TypeScript: name: Type
                name_node = child.child_by_field_name("pattern")
                if name_node and name_node.type == "identifier":
                    params.append(self.node_text(name_node, source))

        return params

    def _is_async(self, node: Node, source: bytes) -> bool:
        """Check if a function node is async by looking for 'async' keyword child."""
        for child in node.children:
            if child.type == "async" or self.node_text(child, source) == "async":
                return True
        return False
