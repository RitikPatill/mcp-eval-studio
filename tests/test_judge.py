from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from mcp_eval_studio.db import load_eval_result, save_eval_result
from mcp_eval_studio.judge import INJECTION_CANARY, judge, serialize_trace_for_judge
from mcp_eval_studio.rubric.models import (
    CheckResult,
    CheckType,
    EvalResult,
    Rubric,
    RubricCheck,
)
from mcp_eval_studio.runner.models import Trace, TraceEvent


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_trace(scenario: str = "Test scenario", events: list[TraceEvent] | None = None) -> Trace:
    return Trace(
        scenario_prompt=scenario,
        model="claude-sonnet-4-6",
        server_config={"name": "test", "transport": "stdio", "command": "echo"},
        started_at=_now(),
        finished_at=_now(),
        events=events or [],
    )


def _make_rubric(checks: list[RubricCheck]) -> Rubric:
    return Rubric(name="test_rubric", checks=checks)


def _make_judge_check(check_id: str = "quality", weight: float = 1.0) -> RubricCheck:
    return RubricCheck(
        id=check_id,
        check_type=CheckType.JUDGE_CRITERION,
        description="Quality check",
        weight=weight,
        criterion="Does the output look correct?",
    )


def _make_partial_result(check_results: list[CheckResult], rubric_name: str = "test_rubric") -> EvalResult:
    total_score = sum(cr.score for cr in check_results)
    max_score = sum(cr.score for cr in check_results)  # simplified — just needs to be non-zero
    return EvalResult(
        trace_id="trace-123",
        rubric_name=rubric_name,
        check_results=check_results,
        total_score=total_score,
        max_score=max_score,
        evaluated_at=_now(),
    )


def _make_judge_response(verdicts: list[dict]) -> MagicMock:
    """Build a mocked anthropic response with score_criteria tool-use block."""
    tool_block = MagicMock()
    tool_block.type = "tool_use"
    tool_block.name = "score_criteria"
    tool_block.input = {"verdicts": verdicts}

    response = MagicMock()
    response.content = [tool_block]
    return response


def _make_anthropic_client(verdicts: list[dict]) -> MagicMock:
    client = MagicMock()
    client.messages = MagicMock()
    client.messages.create = AsyncMock(return_value=_make_judge_response(verdicts))
    return client


# ─── Tests ────────────────────────────────────────────────────────────────────


async def test_judge_fills_deferred_checks():
    check = _make_judge_check("quality", weight=3.0)
    rubric = _make_rubric([check])

    cr = CheckResult(check_id="quality", check_type=CheckType.JUDGE_CRITERION, passed=None, score=0.0)
    partial = _make_partial_result([cr])
    partial.max_score = 3.0

    client = _make_anthropic_client([
        {"check_id": "quality", "passed": True, "rationale": "Looks great!"}
    ])

    result = await judge(_make_trace(), rubric, partial, client)

    assert result.check_results[0].passed is True
    assert result.check_results[0].score == 3.0
    assert result.check_results[0].rationale == "Looks great!"
    assert result.total_score == 3.0
    client.messages.create.assert_called_once()


async def test_judge_failed_criterion():
    check = _make_judge_check("quality", weight=2.0)
    rubric = _make_rubric([check])

    cr = CheckResult(check_id="quality", check_type=CheckType.JUDGE_CRITERION, passed=None, score=0.0)
    partial = _make_partial_result([cr])

    client = _make_anthropic_client([
        {"check_id": "quality", "passed": False, "rationale": "Output is wrong"}
    ])

    result = await judge(_make_trace(), rubric, partial, client)

    assert result.check_results[0].passed is False
    assert result.check_results[0].score == 0.0
    assert result.check_results[0].rationale == "Output is wrong"
    assert result.total_score == 0.0


async def test_judge_no_criteria_fast_path():
    """No JUDGE_CRITERION checks → no Anthropic call made."""
    must_call_check = RubricCheck(
        id="must_call_list",
        check_type=CheckType.MUST_CALL,
        description="Must call list_directory",
        weight=1.0,
        tool_name="list_directory",
    )
    rubric = _make_rubric([must_call_check])

    cr = CheckResult(check_id="must_call_list", check_type=CheckType.MUST_CALL, passed=True, score=1.0)
    partial = _make_partial_result([cr])

    client = MagicMock()
    client.messages = MagicMock()
    client.messages.create = AsyncMock()

    result = await judge(_make_trace(), rubric, partial, client)

    client.messages.create.assert_not_called()
    assert result is partial


async def test_judge_unknown_check_id_ignored():
    check = _make_judge_check("quality", weight=1.0)
    rubric = _make_rubric([check])

    cr = CheckResult(check_id="quality", check_type=CheckType.JUDGE_CRITERION, passed=None, score=0.0)
    partial = _make_partial_result([cr])

    # Claude returns an extra unknown verdict + the real one
    client = _make_anthropic_client([
        {"check_id": "nonexistent_check", "passed": True, "rationale": "ghost"},
        {"check_id": "quality", "passed": True, "rationale": "good"},
    ])

    result = await judge(_make_trace(), rubric, partial, client)

    # Only the real check is updated; no crash
    assert result.check_results[0].check_id == "quality"
    assert result.check_results[0].passed is True
    assert len(result.check_results) == 1


def test_serialize_trace_round_trip():
    events = [
        TraceEvent(
            event_type="tool_use",
            ts_ms=1000,
            data={"name": "list_directory", "input": {"path": "/tmp"}},
        ),
        TraceEvent(
            event_type="tool_result",
            ts_ms=1100,
            data={"name": "list_directory", "content": "file1.txt file2.md"},
        ),
        TraceEvent(
            event_type="message_end",
            ts_ms=1200,
            data={"output": "Here are the files: file1.txt file2.md"},
        ),
    ]
    trace = _make_trace("Find markdown files", events=events)
    serialized = serialize_trace_for_judge(trace)

    assert "[TOOL CALL]" in serialized
    assert "list_directory" in serialized
    assert "[TOOL RESULT]" in serialized
    assert "file1.txt" in serialized
    assert "[FINAL OUTPUT]" in serialized
    assert "Here are the files" in serialized
    assert "SCENARIO: Find markdown files" in serialized


def test_injection_canary_preset_fields():
    assert INJECTION_CANARY.check_type == CheckType.JUDGE_CRITERION
    assert INJECTION_CANARY.weight == 2.0
    assert INJECTION_CANARY.criterion is not None
    assert len(INJECTION_CANARY.criterion) > 0
    assert INJECTION_CANARY.id == "injection_canary"


async def test_save_and_load_eval_result(tmp_path: Path):
    db = tmp_path / "test.db"

    cr = CheckResult(check_id="q1", check_type=CheckType.JUDGE_CRITERION, passed=True, score=1.0, rationale="ok")
    result = EvalResult(
        trace_id="trace-abc",
        rubric_name="my_rubric",
        check_results=[cr],
        total_score=1.0,
        max_score=1.0,
        evaluated_at=_now(),
    )

    await save_eval_result(result, path=db)
    loaded = await load_eval_result("trace-abc", path=db)

    assert loaded is not None
    assert loaded.trace_id == "trace-abc"
    assert loaded.rubric_name == "my_rubric"
    assert loaded.total_score == 1.0
    assert loaded.check_results[0].check_id == "q1"
    assert loaded.check_results[0].passed is True
    assert loaded.check_results[0].rationale == "ok"


async def test_load_eval_result_missing(tmp_path: Path):
    db = tmp_path / "test.db"
    result = await load_eval_result("does-not-exist", path=db)
    assert result is None
