"""
test_server.py — Tests for the FastAPI server endpoints.

Tests cover:
  1. POST /analyze returns 200 + report keys
  2. GET /graph returns nodes + edges
  3. GET /report returns full dict
  4. GET /stubs returns Python code text
  5. Unknown function returns empty traversal
"""

from __future__ import annotations

import pytest
import httpx
from httpx import ASGITransport

from ripple.server.app import create_app


@pytest.fixture
def test_app(tmp_path):
    """Create a test app with a minimal project."""
    py_file = tmp_path / "mod.py"
    py_file.write_text("def hello():\n    pass\n\ndef greet(name):\n    hello()\n")
    return create_app(project_path=str(tmp_path))


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ── Case 1: POST /analyze returns 200 + report keys ──────────────────────────

@pytest.mark.asyncio
async def test_analyze_endpoint(test_app):
    transport = ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/analyze", json={
            "target_function": "mod.hello",
            "project_path": ".",
            "include_temporal": False,
        })
    assert response.status_code == 200
    data = response.json()
    assert "changed_functions" in data
    assert "traversals" in data
    assert "total_affected" in data


# ── Case 2: GET /graph returns nodes + edges ──────────────────────────────────

@pytest.mark.asyncio
async def test_graph_endpoint(test_app, tmp_path):
    transport = ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/graph", params={
            "function": "mod.hello",
            "path": str(tmp_path),
        })
    assert response.status_code == 200
    data = response.json()
    assert "nodes" in data
    assert "edges" in data
    assert isinstance(data["nodes"], list)
    assert isinstance(data["edges"], list)


# ── Case 3: GET /report returns full dict ─────────────────────────────────────

@pytest.mark.asyncio
async def test_report_endpoint(test_app, tmp_path):
    transport = ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/report", params={
            "function": "mod.hello",
            "path": str(tmp_path),
        })
    assert response.status_code == 200
    data = response.json()
    assert "changed_functions" in data
    assert "generated_at" in data


# ── Case 4: GET /stubs returns Python code ────────────────────────────────────

@pytest.mark.asyncio
async def test_stubs_endpoint(test_app, tmp_path):
    transport = ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/stubs", params={
            "function": "mod.hello",
            "path": str(tmp_path),
        })
    assert response.status_code == 200
    # Should contain Python test code or at minimum the header
    assert "import pytest" in response.text or "Auto-generated" in response.text


# ── Case 5: Unknown function returns empty traversal ─────────────────────────

@pytest.mark.asyncio
async def test_unknown_function_empty(test_app, tmp_path):
    transport = ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/analyze", json={
            "target_function": "nonexistent.function",
            "project_path": str(tmp_path),
            "include_temporal": False,
        })
    assert response.status_code == 200
    data = response.json()
    assert data["total_affected"] == 0
