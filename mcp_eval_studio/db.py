from __future__ import annotations

import json
from pathlib import Path

import aiosqlite

from mcp_eval_studio.client.models import ServerConfig
from mcp_eval_studio.rubric.models import EvalResult
from mcp_eval_studio.runner.models import Trace, TraceEvent

DB_PATH = Path("mcp_eval_studio.db")

_CREATE = """
CREATE TABLE IF NOT EXISTS traces (
    id TEXT PRIMARY KEY,
    scenario_prompt TEXT NOT NULL,
    model TEXT NOT NULL,
    server_config TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    stop_reason TEXT,
    events TEXT NOT NULL DEFAULT '[]'
);
"""

_CREATE_EVAL_RESULTS = """
CREATE TABLE IF NOT EXISTS eval_results (
    trace_id TEXT PRIMARY KEY,
    rubric_name TEXT NOT NULL,
    result_json TEXT NOT NULL,
    evaluated_at TEXT NOT NULL
);
"""

_CREATE_SERVER_CONFIGS = """
CREATE TABLE IF NOT EXISTS server_configs (
    name TEXT PRIMARY KEY,
    config_json TEXT NOT NULL
);
"""

_CREATE_SCENARIOS = """
CREATE TABLE IF NOT EXISTS scenarios (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    prompt TEXT NOT NULL,
    rubric_json TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT 'claude-sonnet-4-6',
    created_at TEXT NOT NULL
);
"""


async def init_db(path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE)
        await db.execute(_CREATE_EVAL_RESULTS)
        await db.execute(_CREATE_SERVER_CONFIGS)
        await db.execute(_CREATE_SCENARIOS)
        await db.commit()


async def save_trace(trace: Trace, path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE)
        await db.execute(
            """
            INSERT OR REPLACE INTO traces
                (id, scenario_prompt, model, server_config, started_at, finished_at,
                 input_tokens, output_tokens, cost_usd, stop_reason, events)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace.id,
                trace.scenario_prompt,
                trace.model,
                json.dumps(trace.server_config),
                trace.started_at,
                trace.finished_at,
                trace.input_tokens,
                trace.output_tokens,
                trace.cost_usd,
                trace.stop_reason,
                json.dumps([e.model_dump() for e in trace.events]),
            ),
        )
        await db.commit()


async def load_trace(trace_id: str, path: Path = DB_PATH) -> Trace | None:
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)) as cur:
            row = await cur.fetchone()
    if row is None:
        return None
    return _row_to_trace(row)


async def list_traces(path: Path = DB_PATH) -> list[Trace]:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE)
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM traces ORDER BY started_at DESC"
        ) as cur:
            rows = await cur.fetchall()
    return [_row_to_trace(r) for r in rows]


def _row_to_trace(row: aiosqlite.Row) -> Trace:
    events_raw = json.loads(row["events"])
    events = [TraceEvent(**e) for e in events_raw]
    return Trace(
        id=row["id"],
        scenario_prompt=row["scenario_prompt"],
        model=row["model"],
        server_config=json.loads(row["server_config"]),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        cost_usd=row["cost_usd"],
        stop_reason=row["stop_reason"],
        events=events,
    )


async def save_eval_result(result: EvalResult, path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_EVAL_RESULTS)
        await db.execute(
            """
            INSERT OR REPLACE INTO eval_results
                (trace_id, rubric_name, result_json, evaluated_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                result.trace_id,
                result.rubric_name,
                result.model_dump_json(),
                result.evaluated_at,
            ),
        )
        await db.commit()


async def load_eval_result(trace_id: str, path: Path = DB_PATH) -> EvalResult | None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_EVAL_RESULTS)
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT result_json FROM eval_results WHERE trace_id = ?", (trace_id,)
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        return None
    return EvalResult.model_validate_json(row["result_json"])


# ---------------------------------------------------------------------------
# Server configs
# ---------------------------------------------------------------------------


async def save_server_config(config: ServerConfig, path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SERVER_CONFIGS)
        await db.execute(
            "INSERT OR REPLACE INTO server_configs (name, config_json) VALUES (?, ?)",
            (config.name, config.model_dump_json()),
        )
        await db.commit()


async def delete_server_config(name: str, path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SERVER_CONFIGS)
        await db.execute("DELETE FROM server_configs WHERE name = ?", (name,))
        await db.commit()


async def list_server_configs(path: Path = DB_PATH) -> list[ServerConfig]:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SERVER_CONFIGS)
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT config_json FROM server_configs") as cur:
            rows = await cur.fetchall()
    return [ServerConfig.model_validate_json(r["config_json"]) for r in rows]


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------


async def save_scenario(scenario: dict, path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SCENARIOS)
        await db.execute(
            """INSERT OR REPLACE INTO scenarios
               (id, name, prompt, rubric_json, model, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                scenario["id"],
                scenario["name"],
                scenario["prompt"],
                scenario["rubric_json"],
                scenario["model"],
                scenario["created_at"],
            ),
        )
        await db.commit()


async def delete_scenario(scenario_id: str, path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SCENARIOS)
        await db.execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,))
        await db.commit()


async def list_scenarios(path: Path = DB_PATH) -> list[dict]:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SCENARIOS)
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM scenarios ORDER BY created_at DESC"
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def load_scenario(scenario_id: str, path: Path = DB_PATH) -> dict | None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE_SCENARIOS)
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM scenarios WHERE id = ?", (scenario_id,)) as cur:
            row = await cur.fetchone()
    if row is None:
        return None
    return dict(row)
