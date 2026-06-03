"""
git_history.py — Parse git log output into a commit→fileset mapping.

WHY GIT HISTORY?
----------------
The call graph shows STATIC coupling (function A calls function B).
But there's another kind of coupling: TEMPORAL coupling.

If every time you change `payments.py` you also change `billing.py`,
those two files are TEMPORALLY coupled — even if payments.py never
imports billing.py. This coupling is invisible to static analysis.

GIT LOG COMMAND USED:
---------------------
    git log --follow --name-only --format="%H %ad" --date=short --after="90 days ago"

Breaking it down:
  --follow            : follow file renames (so payment.py → payments.py
                        is still treated as the same file's history)
  --name-only         : show only file names changed (not the diff)
  --format="%H %ad"   : output format: <commit_hash> <author_date>
  --date=short        : dates like "2024-01-15" (no time component)
  --after="90 days ago": only look at the last 90 days

EXAMPLE OUTPUT:
---------------
    abc123def 2024-01-15

    src/payments/processor.py
    src/payments/utils.py
    tests/test_processor.py

    xyz789abc 2024-01-14

    src/billing/invoice.py
    src/payments/utils.py

We parse this into:
    {
        "abc123def": {"src/payments/processor.py", "src/payments/utils.py", "tests/test_processor.py"},
        "xyz789abc": {"src/billing/invoice.py", "src/payments/utils.py"},
    }
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

# Regex to match a commit header line: "<40-char hash> <YYYY-MM-DD>"
_COMMIT_HEADER = re.compile(r"^([0-9a-f]{40})\s+(\d{4}-\d{2}-\d{2})$")


# ── Data structures ───────────────────────────────────────────────────────────

class CommitHistory:
    """
    Parsed git history: a mapping from commit hash → set of changed files.

    Also provides:
      - file_commit_count: how many commits each file appears in
      - date_index: commit hash → date string
    """

    def __init__(self) -> None:
        # commit_hash → frozenset of file paths (strings, relative to repo root)
        self.commits: dict[str, frozenset[str]] = {}
        # file path → number of commits it appears in
        self.file_commit_count: dict[str, int] = {}
        # commit_hash → date string
        self.date_index: dict[str, str] = {}

    def add_commit(self, hash_: str, date: str, files: set[str]) -> None:
        """Record one commit and update file counts."""
        if not files:
            return  # skip empty commits (e.g. merge commits with no file changes)

        frozen = frozenset(files)
        self.commits[hash_] = frozen
        self.date_index[hash_] = date

        for f in frozen:
            self.file_commit_count[f] = self.file_commit_count.get(f, 0) + 1

    @property
    def total_commits(self) -> int:
        return len(self.commits)

    @property
    def total_files(self) -> int:
        return len(self.file_commit_count)

    def co_commit_count(self, file_a: str, file_b: str) -> int:
        """
        Count how many commits contain BOTH file_a AND file_b.

        This is the freq(A, B) in the temporal coupling formula.
        """
        count = 0
        for files in self.commits.values():
            if file_a in files and file_b in files:
                count += 1
        return count

    def summary(self) -> str:
        return (
            f"CommitHistory: {self.total_commits} commits, "
            f"{self.total_files} files"
        )


# ── Git log parser ────────────────────────────────────────────────────────────

def parse_git_log(
    repo_root: Path,
    days: int = 90,
    max_commits: int = 5000,
) -> CommitHistory:
    """
    Run `git log` in `repo_root` and parse the output into a CommitHistory.

    Parameters
    ----------
    repo_root  : absolute path to the git repository root
    days       : how many days of history to look at (default 90)
    max_commits: safety cap — stop after this many commits

    Returns
    -------
    CommitHistory populated from git output.
    Raises RuntimeError if git is not available or repo_root is not a git repo.
    """
    cmd = [
        "git", "log",
        "--follow",           # follow renames
        "--name-only",        # show file names only (no diffs)
        f"--format=%H %ad",   # hash + author date
        "--date=short",       # YYYY-MM-DD format
        f"--after={days} days ago",
    ]

    try:
        result = subprocess.run(
            cmd,
            cwd=str(repo_root),
            capture_output=True,     # capture stdout + stderr
            text=True,               # decode bytes → str automatically
            timeout=30,              # don't hang forever
            check=False,             # don't raise on non-zero exit
        )
    except FileNotFoundError:
        raise RuntimeError(
            "git executable not found. Ripple requires git to be installed."
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("git log timed out after 30 seconds.")

    if result.returncode != 0:
        raise RuntimeError(
            f"git log failed (exit {result.returncode}): {result.stderr.strip()}"
        )

    return _parse_git_log_output(result.stdout, max_commits=max_commits)


def _parse_git_log_output(raw: str, max_commits: int = 5000) -> CommitHistory:
    """
    Parse the raw text output of `git log --name-only --format="%H %ad"`.

    The output alternates between:
      1. A commit header line: "<hash> <date>"
      2. A blank line
      3. One or more file path lines
      4. A blank line (before next commit)

    STATE MACHINE:
    --------------
    We use a simple state machine with two states:
      - EXPECT_HEADER: waiting for a commit header line
      - EXPECT_FILES : collecting file paths until blank line

    Why a state machine? Because the output format has a clear structure
    that a simple line-by-line approach handles elegantly.
    """
    history = CommitHistory()

    current_hash: str | None = None
    current_date: str | None = None
    current_files: set[str] = set()
    commit_count = 0
    state = "EXPECT_HEADER"

    for raw_line in raw.splitlines():
        line = raw_line.strip()

        if state == "EXPECT_HEADER":
            if not line:
                continue  # skip leading blank lines
            m = _COMMIT_HEADER.match(line)
            if m:
                current_hash = m.group(1)
                current_date = m.group(2)
                current_files = set()
                state = "EXPECT_FILES_BLANK"  # wait for the separator blank line
            # else: unexpected line format — skip silently

        elif state == "EXPECT_FILES_BLANK":
            # git log always emits a blank line between the header and the file list
            # Just skip this one blank line, then start collecting files
            state = "EXPECT_FILES"

        elif state == "EXPECT_FILES":
            if line:
                # Non-blank line = a file path
                # Normalise path separators to forward slash
                current_files.add(line.replace("\\", "/"))
            else:
                # Blank line = end of this commit's file list
                if current_hash and current_date:
                    history.add_commit(current_hash, current_date, current_files)
                    commit_count += 1

                current_hash = None
                current_date = None
                current_files = set()
                state = "EXPECT_HEADER"

                if commit_count >= max_commits:
                    logger.warning(
                        "Reached max_commits limit (%d), stopping early.", max_commits
                    )
                    break

    # Handle the last commit if the output doesn't end with a blank line
    if current_hash and current_date and current_files:
        history.add_commit(current_hash, current_date, current_files)

    logger.info(
        "Parsed git log: %d commits, %d unique files",
        history.total_commits, history.total_files,
    )
    return history


def get_repo_root(start_path: Path) -> Path | None:
    """
    Walk up from start_path to find the git repository root
    (the directory containing a `.git` folder).

    Returns None if no git repo is found.
    """
    current = start_path.resolve()
    # Safety: stop at filesystem root
    for _ in range(50):
        if (current / ".git").exists():
            return current
        parent = current.parent
        if parent == current:
            # Reached filesystem root without finding .git
            return None
        current = parent
    return None
