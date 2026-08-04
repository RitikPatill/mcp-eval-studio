from __future__ import annotations

import json
from pathlib import Path

import aiosqlite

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


async def init_db(path: Path = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(_CREATE)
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
