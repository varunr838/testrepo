"""
file_cache.py — mtime-based caching for parsed SymbolTables.

Avoids re-parsing files that have not changed since the last index build.
Persists to ``<project_root>/.ripple_cache/cache.json`` so the cache
survives across runs.

Key   = absolute file path (str)
Value = {"mtime": float, "data": <serialised SymbolTable dict>}
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path

from ripple.models import CallSite, FunctionDef, ImportEdge, SymbolTable

logger = logging.getLogger(__name__)

_CACHE_DIR_NAME = ".ripple_cache"
_CACHE_FILE_NAME = "cache.json"


class FileCache:
    """
    mtime-based file cache for parsed SymbolTables.

    Usage
    -----
        cache = FileCache(project_root=Path("/repo"))
        cache.load()              # restore from disk
        cached = cache.get(path)  # None on miss
        cache.put(path, table)    # store after parsing
        cache.save()              # persist to disk
    """

    def __init__(self, project_root: Path) -> None:
        self._root = project_root.resolve()
        self._cache_dir = self._root / _CACHE_DIR_NAME
        self._cache_file = self._cache_dir / _CACHE_FILE_NAME
        self._store: dict[str, dict] = {}  # path_str → {"mtime": float, "data": dict}
        self._hits = 0
        self._misses = 0

    # ── Public API ────────────────────────────────────────────────────────────

    def get(self, file_path: Path) -> SymbolTable | None:
        """
        Return a cached SymbolTable if the file's mtime matches, else None.
        """
        key = str(file_path.resolve())
        entry = self._store.get(key)
        if entry is None:
            self._misses += 1
            return None

        try:
            current_mtime = file_path.stat().st_mtime
        except OSError:
            self._misses += 1
            return None

        if abs(current_mtime - entry["mtime"]) > 0.001:
            self._misses += 1
            return None

        self._hits += 1
        return _deserialise_table(entry["data"])

    def put(self, file_path: Path, table: SymbolTable) -> None:
        """Store a SymbolTable in the cache with the current mtime."""
        key = str(file_path.resolve())
        try:
            mtime = file_path.stat().st_mtime
        except OSError:
            return  # can't cache without mtime
        self._store[key] = {
            "mtime": mtime,
            "data": _serialise_table(table),
        }

    def invalidate(self, file_path: Path) -> None:
        """Remove a single entry from the cache."""
        key = str(file_path.resolve())
        self._store.pop(key, None)

    def clear(self) -> None:
        """Wipe the entire cache."""
        self._store.clear()
        self._hits = 0
        self._misses = 0

    def cache_stats(self) -> dict:
        """Return hit/miss/entries statistics."""
        return {
            "hits": self._hits,
            "misses": self._misses,
            "entries": len(self._store),
        }

    # ── Persistence ───────────────────────────────────────────────────────────

    def save(self) -> None:
        """Persist cache to disk as JSON."""
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            self._cache_file.write_text(
                json.dumps(self._store, indent=1),
                encoding="utf-8",
            )
            logger.debug("Cache saved: %d entries to %s", len(self._store), self._cache_file)
        except OSError as exc:
            logger.warning("Could not save cache: %s", exc)

    def load(self) -> None:
        """Restore cache from disk."""
        if not self._cache_file.exists():
            return
        try:
            data = json.loads(self._cache_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._store = data
                logger.debug("Cache loaded: %d entries from %s", len(self._store), self._cache_file)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not load cache: %s", exc)
            self._store = {}


# ── Serialisation helpers ─────────────────────────────────────────────────────

def _serialise_table(table: SymbolTable) -> dict:
    """Convert a SymbolTable to a JSON-safe dict."""
    return {
        "file": str(table.file),
        "language": table.language,
        "functions": {
            qn: {
                "qualified_name": fn.qualified_name,
                "file": str(fn.file),
                "line_start": fn.line_start,
                "line_end": fn.line_end,
                "params": fn.params,
                "is_method": fn.is_method,
                "decorators": fn.decorators,
                "is_async": fn.is_async,
                "class_name": fn.class_name,
            }
            for qn, fn in table.functions.items()
        },
        "call_sites": [
            {
                "caller_qualified_name": cs.caller_qualified_name,
                "callee_raw": cs.callee_raw,
                "callee_qualified_name": cs.callee_qualified_name,
                "file": str(cs.file),
                "line": cs.line,
            }
            for cs in table.call_sites
        ],
        "imports": [
            {
                "source_file": str(imp.source_file),
                "module_path": imp.module_path,
                "names": imp.names,
                "alias": imp.alias,
                "is_star": imp.is_star,
                "is_relative": imp.is_relative,
                "line": imp.line,
            }
            for imp in table.imports
        ],
    }


def _deserialise_table(data: dict) -> SymbolTable:
    """Reconstruct a SymbolTable from a serialised dict."""
    functions = {}
    for qn, fn_data in data.get("functions", {}).items():
        functions[qn] = FunctionDef(
            qualified_name=fn_data["qualified_name"],
            file=Path(fn_data["file"]),
            line_start=fn_data["line_start"],
            line_end=fn_data["line_end"],
            params=fn_data.get("params", []),
            is_method=fn_data.get("is_method", False),
            decorators=fn_data.get("decorators", []),
            is_async=fn_data.get("is_async", False),
            class_name=fn_data.get("class_name"),
        )

    call_sites = []
    for cs_data in data.get("call_sites", []):
        cs = CallSite(
            caller_qualified_name=cs_data["caller_qualified_name"],
            callee_raw=cs_data["callee_raw"],
            file=Path(cs_data["file"]),
            line=cs_data["line"],
            callee_qualified_name=cs_data.get("callee_qualified_name"),
        )
        call_sites.append(cs)

    imports = []
    for imp_data in data.get("imports", []):
        imports.append(ImportEdge(
            source_file=Path(imp_data["source_file"]),
            module_path=imp_data["module_path"],
            names=imp_data.get("names", []),
            alias=imp_data.get("alias"),
            is_star=imp_data.get("is_star", False),
            is_relative=imp_data.get("is_relative", False),
            line=imp_data.get("line", 0),
        ))

    return SymbolTable(
        file=Path(data["file"]),
        language=data["language"],
        functions=functions,
        call_sites=call_sites,
        imports=imports,
    )
