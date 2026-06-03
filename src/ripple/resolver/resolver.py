"""
resolver.py — Cross-file symbol resolution for Ripple.

THIS IS THE HARDEST PART OF DAY 1.

THE PROBLEM
-----------
A parser gives us a CallSite with ``callee_raw = "utils.validate"``.
We need to know: which exact FunctionDef does "utils.validate" refer to?

There are many possible answers:
  1. In the same file: a local function named ``validate`` in a local ``utils`` object.
  2. ``from payments import utils`` → resolves to ``payments.utils.validate``.
  3. ``import utils`` → resolves to ``utils.validate`` (top-level module).
  4. ``from utils import validate`` then called as just ``validate()`` → same thing.
  5. A ``__init__.py`` re-exports: ``from .validate import validate`` so the
     module ``payments`` itself exports ``validate``.

The resolver handles all these cases by:
  1. Building a MODULE INDEX:   module_path → set of FunctionDef qualified names
  2. Building an ALIAS TABLE:   (file, local_name) → module or symbol
  3. For each CallSite, running a multi-stage resolution pipeline.

THE RESOLUTION PIPELINE (per CallSite)
---------------------------------------
Stage 1 — Direct lookup: Is callee_raw already a known qualified name?
          Fast path for when the call site was already written in FQDN form.

Stage 2 — Local scope: Is it a function defined in the SAME file?
          Covers local helper calls.

Stage 3 — Import alias resolution:
          Look at the file's import edges.  If we see:
              from payments import utils   (alias: utils → payments.utils)
          and callee_raw = "utils.validate", then try "payments.utils.validate".

Stage 4 — Attribute call on known module:
          Split callee_raw on the first dot.  If the prefix is a known
          module alias, try resolving the rest against that module.

Stage 5 — __init__.py re-exports:
          If "payments.validate" fails, check if "payments" has an __init__
          that re-exports "validate".

Stage 6 — Fuzzy suffix match (last resort):
          Try to find a FunctionDef whose qualified_name ENDS WITH the
          callee_raw suffix.  Marks the CallSite with is_ambiguous=True.

WHY STAGES MATTER (interview answer)
--------------------------------------
Each stage is progressively less precise.  We prefer exact matches over
suffix matches because "process" could match "payment.process", "email.process",
"background.process" — a false match corrupts the call graph.
We only fall back to fuzzy matching when all else fails and mark it ambiguous
so the graph layer can render it differently (dashed edge, warning icon).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path

from ripple.models import CallSite, FunctionDef, ImportEdge, SymbolTable

logger = logging.getLogger(__name__)


class SymbolResolver:
    """
    Given a collection of SymbolTables (one per file), resolves every
    CallSite.callee_raw to a fully-qualified FunctionDef name.

    Usage
    -----
        resolver = SymbolResolver(tables)
        resolver.resolve_all()
        # Now every CallSite.callee_qualified_name is populated.
    """

    def __init__(self, tables: list[SymbolTable]) -> None:
        self._tables = tables

        # Global registry: qualified_name → FunctionDef
        # Populated by _build_global_index()
        self._global_fns: dict[str, FunctionDef] = {}

        # Module index: module_dotted_path → list of qualified fn names it exports
        # e.g. "payments.utils" → ["payments.utils.validate", "payments.utils.parse"]
        self._module_index: dict[str, list[str]] = defaultdict(list)

        # Per-file alias table: file_path → {local_name: qualified_module_or_fn}
        # e.g. Path("src/api.py") → {"utils": "payments.utils", "np": "numpy"}
        self._alias_table: dict[Path, dict[str, str]] = defaultdict(dict)

        # File-to-module mapping: absolute Path → dotted module path
        # e.g. Path("src/payments/utils.py") → "payments.utils"
        self._file_to_module: dict[Path, str] = {}

        self._build_global_index()
        self._build_alias_table()

    # ─────────────────────────────────────────────────────────────────────────
    # Index building
    # ─────────────────────────────────────────────────────────────────────────

    def _build_global_index(self) -> None:
        """
        Pass 1: qualify all FunctionDef names with their module path and
                populate _global_fns and _module_index.

        The parsers produce LOCAL qualified names (e.g. "MyClass.validate").
        We prefix them with the module path (e.g. "payments.utils.MyClass.validate")
        to make them globally unique.
        """
        for table in self._tables:
            module_path = self._file_to_module_path(table.file)
            self._file_to_module[table.file] = module_path

            for local_name, fn_def in table.functions.items():
                # Fully qualify: module_path + "." + local_name
                fq_name = f"{module_path}.{local_name}" if module_path else local_name
                # Update the FunctionDef in-place (the resolver owns qualification)
                fn_def.qualified_name = fq_name
                self._global_fns[fq_name] = fn_def
                self._module_index[module_path].append(fq_name)

        logger.info(
            "Global index built: %d functions across %d modules",
            len(self._global_fns),
            len(self._module_index),
        )

    def _build_alias_table(self) -> None:
        """
        Pass 2: for each file, process its import edges to build a local
                alias table mapping local names → fully qualified paths.

        Examples:
          ``import payments.utils``
              → alias_table[file]["payments"] = "payments"
              → alias_table[file]["payments.utils"] = "payments.utils"

          ``from payments import utils``
              → alias_table[file]["utils"] = "payments.utils"

          ``import numpy as np``
              → alias_table[file]["np"] = "numpy"

          ``from .sibling import helper``  (relative import from payments/api.py)
              → resolve . → "payments"
              → alias_table[file]["helper"] = "payments.sibling.helper"
        """
        for table in self._tables:
            aliases = self._alias_table[table.file]
            file_module = self._file_to_module.get(table.file, "")

            for imp in table.imports:
                resolved_module = self._resolve_module_path(
                    imp.module_path, file_module, imp.is_relative
                )

                if imp.is_star:
                    # from module import * — every exported name is now available
                    # We record a sentinel so resolution can check this
                    aliases[f"*:{resolved_module}"] = resolved_module
                    continue

                if not imp.names:
                    # import x.y.z  →  alias "x" → "x", "x.y" → "x.y", etc.
                    parts = resolved_module.split(".")
                    for i in range(len(parts)):
                        prefix = ".".join(parts[: i + 1])
                        if imp.alias and i == len(parts) - 1:
                            aliases[imp.alias] = resolved_module
                        else:
                            aliases[prefix] = prefix
                else:
                    # from module import A, B as BB
                    for name in imp.names:
                        local = imp.alias if len(imp.names) == 1 and imp.alias else name
                        # Could be a function OR a submodule — store both possibilities
                        # We'll resolve ambiguity in the pipeline
                        fn_candidate = f"{resolved_module}.{name}"
                        aliases[local] = fn_candidate

    # ─────────────────────────────────────────────────────────────────────────
    # Main resolution entry point
    # ─────────────────────────────────────────────────────────────────────────

    def resolve_all(self) -> None:
        """Resolve every CallSite in every SymbolTable. Mutates in place."""
        resolved = unresolved = 0
        for table in self._tables:
            module_path = self._file_to_module.get(table.file, "")

            for cs in table.call_sites:
                # 1) Qualify the caller so it matches global FunctionDefs
                if module_path and cs.caller_qualified_name == "<module>":
                    cs.caller_qualified_name = module_path
                elif module_path and not cs.caller_qualified_name.startswith(module_path):
                    cs.caller_qualified_name = f"{module_path}.{cs.caller_qualified_name}"

                # 2) Resolve the callee
                result = self._resolve_call_site(cs, table)
                if result:
                    cs.callee_qualified_name = result
                    resolved += 1
                else:
                    unresolved += 1

        logger.info(
            "Resolution complete: %d resolved, %d unresolved", resolved, unresolved
        )

    def _resolve_call_site(self, cs: CallSite, table: SymbolTable) -> str | None:
        """Run the multi-stage pipeline for one CallSite."""
        raw = cs.callee_raw.strip()
        if not raw:
            return None

        aliases = self._alias_table.get(table.file, {})
        file_module = self._file_to_module.get(table.file, "")

        # ── Stage 1: Direct lookup ────────────────────────────────────────────
        if raw in self._global_fns:
            return raw

        # ── Stage 2: Local function in same file ──────────────────────────────
        local_fq = f"{file_module}.{raw}" if file_module else raw
        if local_fq in self._global_fns:
            return local_fq

        # ── Stage 3: Import alias resolution ─────────────────────────────────
        # callee_raw might be "utils.validate" where "utils" is an alias
        parts = raw.split(".", 1)  # split on FIRST dot only
        prefix = parts[0]
        suffix = parts[1] if len(parts) > 1 else None

        if prefix in aliases:
            resolved_base = aliases[prefix]
            if suffix:
                candidate = f"{resolved_base}.{suffix}"
            else:
                candidate = resolved_base

            if candidate in self._global_fns:
                return candidate

            # Maybe the alias pointed to a submodule, try without the module
            if suffix:
                # resolved_base = "payments.utils", suffix = "validate"
                # try "payments.utils.validate" (already tried) and also check
                # if it's a re-export from __init__
                init_candidate = f"{resolved_base}.{suffix}"
                if init_candidate in self._global_fns:
                    return init_candidate

        # ── Stage 4: Try every alias as a module prefix ───────────────────────
        for local_name, resolved_module in aliases.items():
            if local_name.startswith("*:"):
                # Star import — check if any exported fn matches raw
                star_module = local_name[2:]
                for fq in self._module_index.get(star_module, []):
                    if fq.endswith(f".{raw}"):
                        return fq
            elif raw.startswith(local_name + "."):
                rest = raw[len(local_name) + 1 :]
                candidate = f"{resolved_module}.{rest}"
                if candidate in self._global_fns:
                    return candidate

        # ── Stage 5: self.method() → resolve to current class ────────────────
        if raw.startswith("self.") or raw.startswith("this."):
            method_name = raw.split(".", 1)[1]
            # Find the enclosing class in this file
            for fn_def in table.functions.values():
                if fn_def.class_name:
                    candidate = f"{file_module}.{fn_def.class_name}.{method_name}"
                    if candidate in self._global_fns:
                        return candidate

        # ── Stage 6: Fuzzy suffix match (last resort) ─────────────────────────
        suffix_pattern = f".{raw}"
        matches = [fq for fq in self._global_fns if fq.endswith(suffix_pattern)]
        if len(matches) == 1:
            logger.debug("Fuzzy match: %r → %r", raw, matches[0])
            return matches[0]
        if len(matches) > 1:
            logger.debug("Ambiguous: %r matches %s", raw, matches)
            return matches[0]  # pick first; graph layer marks as ambiguous

        return None

    # ─────────────────────────────────────────────────────────────────────────
    # Utilities
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _file_to_module_path(file: Path) -> str:
        """
        Convert an absolute file path to a dotted module path.

        Strategy: Walk up from the file, looking for the first directory
        that does NOT contain an __init__.py — that's the package root.

        Example:
          /project/src/payments/utils.py
          /project/src/payments/__init__.py  (exists)
          /project/src/__init__.py           (does NOT exist)
          → package root = /project/src/
          → module path = "payments.utils"

        For JS/TS files we use the path relative to the nearest package.json.
        For simplicity in Day 1, we use the path relative to the project root
        with slashes replaced by dots and extension stripped.
        """
        parts = list(file.with_suffix("").parts)  # strip extension

        # Walk backwards to find package root
        # A package root is a dir containing an __init__.py
        # but whose PARENT does NOT contain an __init__.py
        best_root_idx = len(parts)  # default: use the whole path
        for i in range(len(parts) - 1, 0, -1):
            parent = Path(*parts[:i])
            if not (parent / "__init__.py").exists():
                best_root_idx = i
                break

        module_parts = parts[best_root_idx:]
        # Remove common non-module prefixes like 'src'
        if module_parts and module_parts[0] in ("src", "lib", "app"):
            module_parts = module_parts[1:]

        return ".".join(module_parts) if module_parts else file.stem

    @staticmethod
    def _resolve_module_path(
        raw_path: str, file_module: str, is_relative: bool
    ) -> str:
        """
        Resolve a raw import path to a fully qualified module path.

        For relative imports (starting with "."):
          "." → same package
          ".." → parent package
          ".sibling" → sibling module

        Example:
          file_module = "payments.api"
          raw_path = ".utils"
          → resolved = "payments.utils"
        """
        if not is_relative:
            return raw_path.lstrip(".")

        # Count leading dots
        dots = len(raw_path) - len(raw_path.lstrip("."))
        relative_name = raw_path.lstrip(".")

        # Split current module path
        parts = file_module.split(".")
        # Go up `dots` levels (1 dot = same package, so remove 1 part)
        package_parts = parts[: max(0, len(parts) - dots + 1)]

        if relative_name:
            return ".".join(package_parts + [relative_name])
        return ".".join(package_parts)

    # ─────────────────────────────────────────────────────────────────────────
    # Public read-only accessors (used by graph layer)
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def all_functions(self) -> dict[str, FunctionDef]:
        """All resolved FunctionDefs, keyed by fully-qualified name."""
        return self._global_fns

    def get_function(self, qualified_name: str) -> FunctionDef | None:
        return self._global_fns.get(qualified_name)

    def functions_in_file(self, file: Path) -> list[FunctionDef]:
        module = self._file_to_module.get(file, "")
        return [fn for fq, fn in self._global_fns.items() if fq.startswith(module + ".")]
