"""
test_file_cache.py — Tests for the incremental AST file cache.

Tests cover:
  1. Miss on first access
  2. Hit on second access
  3. Miss when mtime changes
  4. Invalidate removes entry
  5. Stats are correct
  6. Survives save/load restart cycle
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from ripple.cache.file_cache import FileCache
from ripple.models import FunctionDef, SymbolTable


def _make_table(file: Path) -> SymbolTable:
    """Create a minimal SymbolTable for testing."""
    fn = FunctionDef(
        qualified_name="test_mod.hello",
        file=file,
        line_start=1,
        line_end=5,
        params=["name"],
    )
    return SymbolTable(
        file=file,
        language="python",
        functions={"test_mod.hello": fn},
    )


# ── Case 1: Miss on first access ─────────────────────────────────────────────

def test_cache_miss_on_first_access(tmp_path):
    cache = FileCache(tmp_path)
    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello(): pass")

    result = cache.get(test_file)
    assert result is None
    assert cache.cache_stats()["misses"] == 1


# ── Case 2: Hit on second access ─────────────────────────────────────────────

def test_cache_hit_on_second_access(tmp_path):
    cache = FileCache(tmp_path)
    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello(): pass")

    table = _make_table(test_file)
    cache.put(test_file, table)

    result = cache.get(test_file)
    assert result is not None
    assert "test_mod.hello" in result.functions
    assert result.functions["test_mod.hello"].params == ["name"]
    assert cache.cache_stats()["hits"] == 1


# ── Case 3: Miss when mtime changes ──────────────────────────────────────────

def test_cache_miss_when_mtime_changes(tmp_path):
    cache = FileCache(tmp_path)
    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello(): pass")

    table = _make_table(test_file)
    cache.put(test_file, table)

    # Simulate file modification (change mtime)
    time.sleep(0.05)
    test_file.write_text("def hello(): return 42")

    result = cache.get(test_file)
    assert result is None
    assert cache.cache_stats()["misses"] == 1


# ── Case 4: Invalidate works ─────────────────────────────────────────────────

def test_invalidate_removes_entry(tmp_path):
    cache = FileCache(tmp_path)
    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello(): pass")

    table = _make_table(test_file)
    cache.put(test_file, table)
    assert cache.cache_stats()["entries"] == 1

    cache.invalidate(test_file)
    assert cache.cache_stats()["entries"] == 0

    result = cache.get(test_file)
    assert result is None


# ── Case 5: Stats correct ────────────────────────────────────────────────────

def test_stats_correct(tmp_path):
    cache = FileCache(tmp_path)
    f1 = tmp_path / "a.py"
    f2 = tmp_path / "b.py"
    f1.write_text("pass")
    f2.write_text("pass")

    cache.get(f1)  # miss
    cache.get(f2)  # miss

    cache.put(f1, _make_table(f1))
    cache.put(f2, _make_table(f2))

    cache.get(f1)  # hit
    cache.get(f2)  # hit

    stats = cache.cache_stats()
    assert stats["hits"] == 2
    assert stats["misses"] == 2
    assert stats["entries"] == 2


# ── Case 6: Survives restart ─────────────────────────────────────────────────

def test_survives_restart(tmp_path):
    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello(): pass")
    table = _make_table(test_file)

    # First cache instance: put + save
    cache1 = FileCache(tmp_path)
    cache1.put(test_file, table)
    cache1.save()

    # Second cache instance: load + get
    cache2 = FileCache(tmp_path)
    cache2.load()

    result = cache2.get(test_file)
    assert result is not None
    assert "test_mod.hello" in result.functions
    assert cache2.cache_stats()["hits"] == 1
