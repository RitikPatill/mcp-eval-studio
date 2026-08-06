"""FastAPI backend for MCP Eval Studio."""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from mcp_eval_studio.client.models import ServerConfig
from mcp_eval_studio.db import (
    DB_PATH,
    delete_scenario,
    delete_server_config,
    init_db,
    list_scenarios,
    list_server_configs,
    list_traces,
    load_eval_result,
    load_scenario,
    load_trace,
    save_eval_result,
    save_scenario,
    save_server_config,
    save_trace,
)
from mcp_eval_studio.rubric.models import EvalResult, Rubric
from mcp_eval_studio.rubric.evaluators import evaluate

# Re-export DB_PATH so tests can monkeypatch it on this module
DB_PATH = DB_PATH  # noqa: F811  — intentional re-binding


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class ScenarioCreate(BaseModel):
    name: str
    prompt: str
    rubric: Rubric
    model: str = "claude-sonnet-4-6"


class ScenarioOut(BaseModel):
    id: str
    name: str
    prompt: str
    rubric: Rubric
    model: str
    created_at: str


class RunRequest(BaseModel):
    scenario_id: str
    server_name: str


class RunSummary(BaseModel):
    trace_id: str
    scenario_id: str
    scenario_name: str
    server_name: str
    model: str
    started_at: str
    finished_at: str | None
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float


class EvalRequest(BaseModel):
    rubric: Rubric


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db(Path(DB_PATH))
    yield


app = FastAPI(title="MCP Eval Studio API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _get_db_path() -> Path:
    """Return current DB_PATH (allows tests to monkeypatch at module level)."""
    import mcp_eval_studio.api as _self
    return Path(_self.DB_PATH)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Servers
# ---------------------------------------------------------------------------


@app.get("/servers", response_model=list[ServerConfig])
async def get_servers():
    return await list_server_configs(path=_get_db_path())


@app.post("/servers", response_model=ServerConfig, status_code=201)
async def create_server(config: ServerConfig):
    await save_server_config(config, path=_get_db_path())
    return config


@app.delete("/servers/{name}")
async def remove_server(name: str):
    configs = await list_server_configs(path=_get_db_path())
    names = {c.name for c in configs}
    if name not in names:
        raise HTTPException(status_code=404, detail=f"Server '{name}' not found")
    await delete_server_config(name, path=_get_db_path())
    return {"deleted": name}


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------


def _scenario_row_to_out(row: dict) -> ScenarioOut:
    rubric = Rubric.model_validate_json(row["rubric_json"])
    return ScenarioOut(
        id=row["id"],
        name=row["name"],
        prompt=row["prompt"],
        rubric=rubric,
        model=row["model"],
        created_at=row["created_at"],
    )


@app.get("/scenarios", response_model=list[ScenarioOut])
async def get_scenarios():
    rows = await list_scenarios(path=_get_db_path())
    return [_scenario_row_to_out(r) for r in rows]


@app.post("/scenarios", response_model=ScenarioOut, status_code=201)
async def create_scenario(body: ScenarioCreate):
    scenario_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    row = {
        "id": scenario_id,
        "name": body.name,
        "prompt": body.prompt,
        "rubric_json": body.rubric.model_dump_json(),
        "model": body.model,
        "created_at": created_at,
    }
    await save_scenario(row, path=_get_db_path())
    return ScenarioOut(
        id=scenario_id,
        name=body.name,
        prompt=body.prompt,
        rubric=body.rubric,
        model=body.model,
        created_at=created_at,
    )


@app.delete("/scenarios/{scenario_id}")
async def remove_scenario(scenario_id: str):
    row = await load_scenario(scenario_id, path=_get_db_path())
    if row is None:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")
    await delete_scenario(scenario_id, path=_get_db_path())
    return {"deleted": scenario_id}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def _trace_to_summary(trace, scenario_id: str, scenario_name: str) -> RunSummary:
    sc = trace.server_config
    return RunSummary(
        trace_id=trace.id,
        scenario_id=scenario_id,
        scenario_name=scenario_name,
        server_name=sc.get("name", ""),
        model=trace.model,
        started_at=trace.started_at,
        finished_at=trace.finished_at,
        stop_reason=trace.stop_reason,
        input_tokens=trace.input_tokens,
        output_tokens=trace.output_tokens,
        cost_usd=trace.cost_usd,
    )


@app.get("/runs", response_model=list[RunSummary])
async def get_runs():
    traces = await list_traces(path=_get_db_path())
    summaries = []
    for t in traces:
        sc = t.server_config
        summaries.append(RunSummary(
            trace_id=t.id,
            scenario_id=sc.get("_scenario_id", ""),
            scenario_name=sc.get("_scenario_name", ""),
            server_name=sc.get("name", ""),
            model=t.model,
            started_at=t.started_at,
            finished_at=t.finished_at,
            stop_reason=t.stop_reason,
            input_tokens=t.input_tokens,
            output_tokens=t.output_tokens,
            cost_usd=t.cost_usd,
        ))
    return summaries


@app.post("/runs", response_model=RunSummary, status_code=201)
async def create_run(body: RunRequest):
    db_path = _get_db_path()

    # Load scenario
    scenario_row = await load_scenario(body.scenario_id, path=db_path)
    if scenario_row is None:
        raise HTTPException(status_code=404, detail=f"Scenario '{body.scenario_id}' not found")

    # Load server config
    all_servers = await list_server_configs(path=db_path)
    server_map = {s.name: s for s in all_servers}
    if body.server_name not in server_map:
        raise HTTPException(status_code=404, detail=f"Server '{body.server_name}' not found")
    server_config = server_map[body.server_name]

    # Build clients and run
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    anthro = anthropic.AsyncAnthropic(api_key=api_key)

    from mcp_eval_studio.client import MCPClient
    from mcp_eval_studio.runner import AgentRunner

    async with MCPClient(server_config) as mcp_client:
        runner = AgentRunner(anthro, mcp_client, model=scenario_row["model"])
        trace = await runner.run(scenario_row["prompt"])

    # Embed scenario metadata into server_config dict for denormalized reads
    trace.server_config["_scenario_id"] = body.scenario_id
    trace.server_config["_scenario_name"] = scenario_row["name"]

    await save_trace(trace, path=db_path)

    return _trace_to_summary(trace, body.scenario_id, scenario_row["name"])


@app.get("/runs/{trace_id}")
async def get_run(trace_id: str):
    trace = await load_trace(trace_id, path=_get_db_path())
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Run '{trace_id}' not found")
    return trace.model_dump()


# ---------------------------------------------------------------------------
# Eval
# ---------------------------------------------------------------------------


@app.get("/runs/{trace_id}/eval")
async def get_eval(trace_id: str):
    result = await load_eval_result(trace_id, path=_get_db_path())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No eval result for run '{trace_id}'")
    return result.model_dump()


@app.post("/runs/{trace_id}/eval", status_code=201)
async def create_eval(trace_id: str, body: EvalRequest):
    db_path = _get_db_path()
    trace = await load_trace(trace_id, path=db_path)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Run '{trace_id}' not found")

    rubric = body.rubric
    result = evaluate(trace, rubric)

    # Run LLM judge for any judge_criterion checks
    from mcp_eval_studio.rubric.models import CheckType
    has_judge = any(c.check_type == CheckType.JUDGE_CRITERION for c in rubric.checks)
    if has_judge:
        from mcp_eval_studio.judge import judge
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        anthro = anthropic.AsyncAnthropic(api_key=api_key)
        result = await judge(trace, rubric, result, anthro)

    await save_eval_result(result, path=db_path)
    return result.model_dump()
