"""
index.py — Project-wide module index builder.

This module scans an entire repository, runs all parsers, and hands the
resulting SymbolTables to the SymbolResolver.

Think of it as the "startup phase" of Ripple:
  1. Walk the project directory
  2. Filter to parseable files
  3. Parse each file → SymbolTable
  4. Feed all tables to SymbolResolver
  5. Resolver qualifies all names + resolves all call sites
  6. Return the populated resolver for the graph layer to use

WHY RUN IN TWO PASSES?
-----------------------
Pass 1 (parsing) gives us all FunctionDefs, but call sites are NOT yet resolved.
Pass 2 (resolution) needs ALL FunctionDefs from ALL files to exist before
it can resolve any call site.  That's why we can't resolve inline during parsing.

This is the classic "collect first, resolve second" pattern seen in compilers.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ripple.models import SymbolTable
from ripple.parsers import ParserRegistry
from ripple.resolver.resolver import SymbolResolver

logger = logging.getLogger(__name__)

# Directories we never want to crawl (huge, not user code)
_DEFAULT_IGNORE_DIRS = frozenset(
    [
        "__pycache__",
        ".git",
        ".hg",
        "node_modules",
        ".venv",
        "venv",
        "env",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".tox",
        "site-packages",
        ".pytest_cache",
        "coverage",
    ]
)


class ProjectIndex:
    """
    Manages the full parse + resolve lifecycle for an entire project.

    Usage
    -----
        index = ProjectIndex(root=Path("/path/to/repo"), registry=registry)
        resolver = index.build()

    After build(), call resolver.resolve_all() then use resolver.all_functions
    and the call sites in each SymbolTable.
    """

    def __init__(
        self,
        root: Path,
        registry: ParserRegistry,
        ignore_dirs: frozenset[str] = _DEFAULT_IGNORE_DIRS,
    ) -> None:
        self.root = root.resolve()
        self.registry = registry
        self.ignore_dirs = ignore_dirs
        self._tables: list[SymbolTable] = []

    def build(self) -> SymbolResolver:
        """
        Full pipeline:
          1. Discover all parseable files
          2. Parse each → SymbolTable
          3. Build resolver (qualifies names + builds indexes)
          4. Resolve all call sites
          5. Return populated resolver
        """
        files = list(self._discover_files())
        logger.info("Discovered %d parseable files under %s", len(files), self.root)

        self._tables = []
        parse_errors = 0
        for f in files:
            table = self.registry.parse(f)
            if table is not None:
                self._tables.append(table)
            else:
                parse_errors += 1

        logger.info(
            "Parsed %d files (%d skipped/errored)", len(self._tables), parse_errors
        )

        resolver = SymbolResolver(self._tables)
        resolver.resolve_all()
        return resolver

    def _discover_files(self):
        """
        Yield all files under self.root that the registry can parse.
        Skips ignored directories.
        """
        for path in self.root.rglob("*"):
            # Skip ignored directories
            if any(part in self.ignore_dirs for part in path.parts):
                continue
            if path.is_file() and self.registry.can_parse(path):
                yield path

    @property
    def symbol_tables(self) -> list[SymbolTable]:
        return self._tables
