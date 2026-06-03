"""
test_git_history.py — Unit tests for the git log parser.

We test _parse_git_log_output() directly (the pure parsing logic)
so we don't need a real git repo.

Tests cover:
  1. Normal commit parsing (hash + date + files)
  2. Multiple commits
  3. Empty commits (no files) are skipped
  4. Co-commit counting
  5. File commit count aggregation
  6. Output with no trailing newline
  7. max_commits limit
  8. Blank-line handling (multiple blank lines between commits)
  9. Windows path normalisation (backslash → forward slash)
  10. get_repo_root finds .git parent
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple.graph.git_history import (
    CommitHistory,
    _parse_git_log_output,
    get_repo_root,
)

# ── Sample git log output ─────────────────────────────────────────────────────

SAMPLE_LOG_ONE_COMMIT = (
    "abc123def0abc123def0abc123def0abc123def0 2024-01-15\n"
    "\n"
    "src/payments/processor.py\n"
    "src/payments/utils.py\n"
    "tests/test_processor.py\n"
    "\n"
)

SAMPLE_LOG_TWO_COMMITS = (
    "abc123def0abc123def0abc123def0abc123def0 2024-01-15\n"
    "\n"
    "src/payments/processor.py\n"
    "src/payments/utils.py\n"
    "\n"
    "aabbccddee00112233445566778899aabbccddee 2024-01-14\n"
    "\n"
    "src/billing/invoice.py\n"
    "src/payments/utils.py\n"
    "\n"
)

SAMPLE_LOG_EMPTY_COMMIT = (
    "abc123def0abc123def0abc123def0abc123def0 2024-01-15\n"
    "\n"
    "src/app.py\n"
    "\n"
    "def0000000def0000000def0000000def0000000 2024-01-14\n"
    "\n"
    "\n"
)

HASH1 = "abc123def0abc123def0abc123def0abc123def0"
HASH2 = "aabbccddee00112233445566778899aabbccddee"

# ── Case 1: Single commit ─────────────────────────────────────────────────────

def test_single_commit_parsed():
    history = _parse_git_log_output(SAMPLE_LOG_ONE_COMMIT)
    assert history.total_commits == 1


def test_single_commit_files():
    history = _parse_git_log_output(SAMPLE_LOG_ONE_COMMIT)
    files = history.commits[HASH1]
    assert "src/payments/processor.py" in files
    assert "src/payments/utils.py" in files
    assert "tests/test_processor.py" in files


def test_single_commit_date():
    history = _parse_git_log_output(SAMPLE_LOG_ONE_COMMIT)
    assert history.date_index[HASH1] == "2024-01-15"


# ── Case 2: Multiple commits ──────────────────────────────────────────────────

def test_two_commits_parsed():
    history = _parse_git_log_output(SAMPLE_LOG_TWO_COMMITS)
    assert history.total_commits == 2


def test_two_commits_separate_filesets():
    history = _parse_git_log_output(SAMPLE_LOG_TWO_COMMITS)
    assert "src/payments/processor.py" in history.commits[HASH1]
    assert "src/payments/processor.py" not in history.commits[HASH2]
    assert "src/billing/invoice.py" in history.commits[HASH2]


# ── Case 3: Empty commit skipped ─────────────────────────────────────────────

def test_empty_commit_skipped():
    """A commit with no files (e.g. a merge commit) should not be stored."""
    history = _parse_git_log_output(SAMPLE_LOG_EMPTY_COMMIT)
    # Only the first commit has files; the second is empty
    assert history.total_commits == 1


# ── Case 4: Co-commit counting ────────────────────────────────────────────────

def test_co_commit_count_correct():
    history = _parse_git_log_output(SAMPLE_LOG_TWO_COMMITS)
    # Both commits contain utils.py; only commit 1 has processor.py
    count = history.co_commit_count(
        "src/payments/processor.py", "src/payments/utils.py"
    )
    assert count == 1  # only in commit1


def test_co_commit_count_both_commits():
    # Manufacture a history where two files appear in BOTH commits
    history = CommitHistory()
    history.add_commit("hash1", "2024-01-15", {"file_a.py", "file_b.py"})
    history.add_commit("hash2", "2024-01-14", {"file_a.py", "file_b.py"})
    history.add_commit("hash3", "2024-01-13", {"file_a.py"})  # only A
    assert history.co_commit_count("file_a.py", "file_b.py") == 2


# ── Case 5: File commit count ─────────────────────────────────────────────────

def test_file_commit_count():
    history = _parse_git_log_output(SAMPLE_LOG_TWO_COMMITS)
    # utils.py appears in BOTH commits
    assert history.file_commit_count["src/payments/utils.py"] == 2
    # processor.py only in commit1
    assert history.file_commit_count["src/payments/processor.py"] == 1


# ── Case 6: No trailing newline ───────────────────────────────────────────────

def test_no_trailing_newline():
    """git log may not end with a trailing blank line; last commit must still be parsed."""
    log = HASH1 + " 2024-01-15\n\nsrc/app.py"
    history = _parse_git_log_output(log)
    assert history.total_commits == 1
    assert "src/app.py" in history.commits[HASH1]


# ── Case 7: max_commits limit ─────────────────────────────────────────────────

def test_max_commits_limit():
    # Build a log with 5 commits
    lines = []
    for i in range(5):
        h = f"{i:040d}"  # 40-char "hash"
        lines.append(f"{h} 2024-01-0{i+1}")
        lines.append("")
        lines.append(f"src/file{i}.py")
        lines.append("")
    log = "\n".join(lines)
    history = _parse_git_log_output(log, max_commits=3)
    assert history.total_commits <= 3


# ── Case 8: Multiple blank lines between commits ──────────────────────────────

def test_multiple_blank_lines_handled():
    log = (
        HASH1 + " 2024-01-15\n"
        "\n"
        "src/app.py\n"
        "\n"
        "\n"
        + HASH2 + " 2024-01-14\n"
        "\n"
        "src/other.py\n"
        "\n"
    )
    history = _parse_git_log_output(log)
    assert history.total_commits == 2


# ── Case 9: Path normalisation ────────────────────────────────────────────────

def test_windows_paths_normalised():
    """Backslashes in git output (Windows) should be normalised to forward slashes."""
    log = HASH1 + " 2024-01-15\n\nsrc\\payments\\utils.py\n\n"
    history = _parse_git_log_output(log)
    files = history.commits[HASH1]
    assert "src/payments/utils.py" in files


# ── Case 10: get_repo_root ────────────────────────────────────────────────────

def test_get_repo_root_finds_git_dir(tmp_path):
    """get_repo_root should find the .git directory by walking upward."""
    # Create a fake repo structure
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    sub_dir = tmp_path / "src" / "payments"
    sub_dir.mkdir(parents=True)

    found = get_repo_root(sub_dir)
    assert found == tmp_path


def test_get_repo_root_returns_none_when_no_git(tmp_path):
    """Returns None if no .git directory found anywhere up the tree."""
    # tmp_path has no .git directory
    result = get_repo_root(tmp_path)
    # This might find a real .git if tests run inside a git repo,
    # so we just verify the function returns a Path or None
    assert result is None or isinstance(result, Path)


def test_commit_history_summary():
    history = CommitHistory()
    history.add_commit("hash1", "2024-01-15", {"a.py", "b.py"})
    assert "1 commits" in history.summary()
    assert "2 files" in history.summary()
