"""
cached_index.py — Drop-in replacement for ProjectIndex that skips unchanged files.

CachedProjectIndex wraps the standard ProjectIndex, intercepting the parse
step to check the FileCache first.  If the mtime matches, the cached
SymbolTable is reused; otherwise the file is parsed normally and the result
is stored for next time.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ripple.cache.file_cache import FileCache
from ripple.models import SymbolTable
from ripple.parsers import ParserRegistry
from ripple.resolver.resolver import SymbolResolver

logger = logging.getLogger(__name__)

# Same default ignores as ProjectIndex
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
        ".ripple_cache",
    ]
)


class CachedProjectIndex:
    """
    Same interface as ProjectIndex, but with mtime-based caching.

    Usage
    -----
        index = CachedProjectIndex(root=Path("."), registry=registry)
        resolver = index.build()
        print(index.cache_stats())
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
        self._cache = FileCache(self.root)

    def build(self) -> SymbolResolver:
        """
        Full pipeline with caching:
          1. Load cache from disk
          2. Discover files
          3. For each file: check cache, parse on miss, store on miss
          4. Save cache to disk
          5. Resolve all call sites
          6. Return populated resolver
        """
        self._cache.load()

        files = list(self._discover_files())
        logger.info("Discovered %d parseable files under %s", len(files), self.root)

        self._tables = []
        parse_errors = 0

        for f in files:
            # Try cache first
            cached_table = self._cache.get(f)
            if cached_table is not None:
                self._tables.append(cached_table)
                continue

            # Cache miss — parse normally
            table = self.registry.parse(f)
            if table is not None:
                self._tables.append(table)
                self._cache.put(f, table)
            else:
                parse_errors += 1

        stats = self._cache.cache_stats()
        logger.info(
            "Parsed %d files (%d cached, %d misses, %d errors)",
            len(self._tables),
            stats["hits"],
            stats["misses"],
            parse_errors,
        )

        # Persist cache for next run
        self._cache.save()

        resolver = SymbolResolver(self._tables)
        resolver.resolve_all()
        return resolver

    def _discover_files(self):
        """Yield all parseable files, skipping ignored directories."""
        for path in self.root.rglob("*"):
            if any(part in self.ignore_dirs for part in path.parts):
                continue
            if path.is_file() and self.registry.can_parse(path):
                yield path

    @property
    def symbol_tables(self) -> list[SymbolTable]:
        return self._tables

    def cache_stats(self) -> dict:
        """Return cache hit/miss/entries statistics."""
        return self._cache.cache_stats()
