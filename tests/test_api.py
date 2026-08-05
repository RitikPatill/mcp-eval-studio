"""Tests for the FastAPI backend."""
from __future__ import annotations

import pytest
import httpx

import mcp_eval_studio.api as api_module
from mcp_eval_studio.api import app


@pytest.fixture(autouse=True)
def use_tmp_db(tmp_path, monkeypatch):
    """Point the API module at a fresh temp database for each test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setattr("mcp_eval_studio.api.DB_PATH", db_file)
    # Also patch db module so init_db creates tables in the right place
    import mcp_eval_studio.db as db_module
    monkeypatch.setattr(db_module, "DB_PATH", db_file)


@pytest.fixture
def client():
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


# ---------------------------------------------------------------------------
# 1. Health
# ---------------------------------------------------------------------------

async def test_health(client):
    async with client as c:
        r = await c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# 2. Servers CRUD
# ---------------------------------------------------------------------------

_STDIO_SERVER = {
    "name": "test-fs",
    "transport": "stdio",
    "command": "npx",
    "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
    "env": None,
    "url": None,
}


async def test_servers_crud(client):
    async with client as c:
        # Initially empty
        r = await c.get("/servers")
        assert r.status_code == 200
        assert r.json() == []

        # Create
        r = await c.post("/servers", json=_STDIO_SERVER)
        assert r.status_code == 201
        assert r.json()["name"] == "test-fs"

        # List contains it
        r = await c.get("/servers")
        assert r.status_code == 200
        names = [s["name"] for s in r.json()]
        assert "test-fs" in names

        # Delete
        r = await c.delete("/servers/test-fs")
        assert r.status_code == 200
        assert r.json() == {"deleted": "test-fs"}

        # List is empty again
        r = await c.get("/servers")
        assert r.status_code == 200
        assert r.json() == []


# ---------------------------------------------------------------------------
# 3. Scenarios CRUD
# ---------------------------------------------------------------------------

_SCENARIO_BODY = {
    "name": "Find TODOs",
    "prompt": "Find all TODO items in markdown files.",
    "model": "claude-sonnet-4-6",
    "rubric": {
        "name": "TODO rubric",
        "checks": [
            {
                "id": "c1",
                "check_type": "must_call",
                "tool_name": "list_files",
                "weight": 1.0,
            }
        ],
    },
}


async def test_scenarios_crud(client):
    async with client as c:
        # Initially empty
        r = await c.get("/scenarios")
        assert r.status_code == 200
        assert r.json() == []

        # Create
        r = await c.post("/scenarios", json=_SCENARIO_BODY)
        assert r.status_code == 201
        created = r.json()
        assert created["name"] == "Find TODOs"
        assert "id" in created
        scenario_id = created["id"]

        # List contains it
        r = await c.get("/scenarios")
        assert r.status_code == 200
        ids = [s["id"] for s in r.json()]
        assert scenario_id in ids

        # Delete
        r = await c.delete(f"/scenarios/{scenario_id}")
        assert r.status_code == 200
        assert r.json() == {"deleted": scenario_id}

        # List is empty again
        r = await c.get("/scenarios")
        assert r.status_code == 200
        assert r.json() == []


# ---------------------------------------------------------------------------
# 4. Runs empty
# ---------------------------------------------------------------------------

async def test_runs_empty(client):
    async with client as c:
        r = await c.get("/runs")
    assert r.status_code == 200
    assert r.json() == []


# ---------------------------------------------------------------------------
# 5. Run — missing server → 404
# ---------------------------------------------------------------------------

async def test_run_missing_server(client):
    async with client as c:
        # Create a valid scenario first
        r = await c.post("/scenarios", json=_SCENARIO_BODY)
        assert r.status_code == 201
        scenario_id = r.json()["id"]

        r = await c.post(
            "/runs",
            json={"scenario_id": scenario_id, "server_name": "nonexistent-server"},
        )
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# 6. Run — missing scenario → 404
# ---------------------------------------------------------------------------

async def test_run_missing_scenario(client):
    async with client as c:
        # Create a valid server first
        r = await c.post("/servers", json=_STDIO_SERVER)
        assert r.status_code == 201

        r = await c.post(
            "/runs",
            json={"scenario_id": "nonexistent-scenario-id", "server_name": "test-fs"},
        )
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# 7. Eval — missing trace → 404
# ---------------------------------------------------------------------------

async def test_eval_missing_trace(client):
    async with client as c:
        r = await c.get("/runs/nonexistent-trace-id/eval")
    assert r.status_code == 404
