from __future__ import annotations

from pathlib import Path

import pytest

from mcp_eval_studio.db import init_db, list_traces, load_trace, save_trace
from mcp_eval_studio.runner.models import Trace, TraceEvent


def _make_trace(scenario: str = "test scenario", started_at: str = "2024-01-01T00:00:00+00:00") -> Trace:
    return Trace(
        scenario_prompt=scenario,
        model="claude-sonnet-4-6",
        server_config={"name": "test", "transport": "stdio", "command": "echo", "args": [], "env": None, "url": None},
        started_at=started_at,
        finished_at="2024-01-01T00:01:00+00:00",
        input_tokens=100,
        output_tokens=200,
        cost_usd=0.0035,
        stop_reason="end_turn",
        events=[
            TraceEvent(event_type="message_start", ts_ms=1700000000000, data={"scenario_prompt": scenario}),
            TraceEvent(event_type="message_end", ts_ms=1700000001000, latency_ms=500, data={"stop_reason": "end_turn"}),
        ],
    )


async def test_save_and_load_trace(tmp_path: Path):
    db = tmp_path / "test.db"
    original = _make_trace()

    await save_trace(original, db)
    loaded = await load_trace(original.id, db)

    assert loaded is not None
    assert loaded.id == original.id
    assert loaded.scenario_prompt == original.scenario_prompt
    assert loaded.model == original.model
    assert loaded.input_tokens == original.input_tokens
    assert loaded.output_tokens == original.output_tokens
    assert abs(loaded.cost_usd - original.cost_usd) < 1e-9
    assert loaded.stop_reason == original.stop_reason
    assert len(loaded.events) == len(original.events)
    assert loaded.events[0].event_type == "message_start"
    assert loaded.events[1].event_type == "message_end"
    assert loaded.events[1].latency_ms == 500


async def test_list_traces_ordered(tmp_path: Path):
    db = tmp_path / "test.db"
    older = _make_trace("older", started_at="2024-01-01T00:00:00+00:00")
    newer = _make_trace("newer", started_at="2024-01-02T00:00:00+00:00")

    await save_trace(older, db)
    await save_trace(newer, db)

    traces = await list_traces(db)
    assert len(traces) == 2
    # newest first
    assert traces[0].scenario_prompt == "newer"
    assert traces[1].scenario_prompt == "older"


async def test_load_missing_returns_none(tmp_path: Path):
    db = tmp_path / "test.db"
    await init_db(db)

    result = await load_trace("nonexistent-id-xyz", db)
    assert result is None


async def test_save_overwrites_existing(tmp_path: Path):
    db = tmp_path / "test.db"
    trace = _make_trace()
    await save_trace(trace, db)

    # Mutate and save again with same id
    trace.input_tokens = 999
    await save_trace(trace, db)

    loaded = await load_trace(trace.id, db)
    assert loaded is not None
    assert loaded.input_tokens == 999

    all_traces = await list_traces(db)
    assert len(all_traces) == 1
