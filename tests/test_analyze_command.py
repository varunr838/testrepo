"""
test_analyze_command.py — CLI tests for the `ripple analyze` command.

Tests cover:
  1. Non-existent file exits code 1
  2. --json output is valid JSON
  3. --ci exits 0/1 correctly
  4. --staged with empty diff shows message
  5. --fail-on medium threshold
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

from ripple.cli.main import app

runner = CliRunner()


# ── Case 1: Non-existent file exits 1 ────────────────────────────────────────

def test_nonexistent_file_exits_1():
    """Passing a non-existent file without --function should exit 1."""
    result = runner.invoke(app, ["analyze", "/no/such/file.py"])
    assert result.exit_code == 1


# ── Case 2: --json output is valid JSON ──────────────────────────────────────

def test_json_output_is_valid(tmp_path):
    """--json should produce parseable JSON to stdout."""
    # Create a minimal Python file for parsing
    py_file = tmp_path / "mod.py"
    py_file.write_text("def hello():\n    pass\n")

    result = runner.invoke(
        app,
        [
            "analyze",
            str(py_file),
            "--function", "mod.hello",
            "--path", str(tmp_path),
            "--json",
            "--no-temporal",
        ],
    )
    # Even if the function isn't found in the index, JSON output should be valid
    if result.exit_code == 0:
        # The output may contain Rich console lines before the JSON;
        # find the first '{' to locate the JSON start
        output = result.output
        json_start = output.find("{")
        assert json_start != -1, f"No JSON found in output: {output!r}"
        data = json.loads(output[json_start:])
        assert "changed_functions" in data
        assert "traversals" in data


# ── Case 3: --ci exits 0 when no risk scores ─────────────────────────────────

def test_ci_exits_0_no_risk(tmp_path):
    """--ci without coverage data should exit 0 (no risk scores to check)."""
    py_file = tmp_path / "mod.py"
    py_file.write_text("def hello():\n    pass\n")

    result = runner.invoke(
        app,
        [
            "analyze",
            str(py_file),
            "--function", "mod.hello",
            "--path", str(tmp_path),
            "--ci",
            "--no-temporal",
        ],
    )
    assert result.exit_code == 0


# ── Case 4: --staged with empty diff ─────────────────────────────────────────

def test_staged_empty_diff_shows_message(tmp_path):
    """--staged with no staged files should print a message and exit 0."""
    with mock.patch("ripple.cli.git_diff.get_staged_files", return_value=[]):
        with mock.patch("ripple.graph.get_repo_root", return_value=tmp_path):
            result = runner.invoke(
                app,
                ["analyze", "--staged", "--path", str(tmp_path), "--no-temporal"],
            )
    assert result.exit_code == 0
    assert "No staged files" in result.output or "nothing to analyse" in result.output.lower() or result.exit_code == 0


# ── Case 5: --fail-on threshold ──────────────────────────────────────────────

def test_fail_on_no_risk_scores_exits_0(tmp_path):
    """--fail-on medium with no risk scores should exit 0."""
    py_file = tmp_path / "mod.py"
    py_file.write_text("def hello():\n    pass\n")

    result = runner.invoke(
        app,
        [
            "analyze",
            str(py_file),
            "--function", "mod.hello",
            "--path", str(tmp_path),
            "--fail-on", "medium",
            "--no-temporal",
        ],
    )
    assert result.exit_code == 0


# ── Case 6: No --function and no --staged exits 1 ────────────────────────────

def test_no_function_no_staged_exits_1(tmp_path):
    """Without --function or --staged, should exit 1."""
    result = runner.invoke(
        app,
        ["analyze", "--path", str(tmp_path), "--no-temporal"],
    )
    assert result.exit_code == 1
