"""Unit tests for M4: rubric schema + deterministic evaluators."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from mcp_eval_studio.rubric import (
    CheckResult,
    CheckType,
    EvalResult,
    Rubric,
    RubricCheck,
    evaluate,
)
from mcp_eval_studio.runner.models import Trace, TraceEvent


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _make_trace(tool_calls: list[str], final_output: str) -> Trace:
    """Build a minimal synthetic Trace from a list of tool names + final output."""
    events: list[TraceEvent] = []
    ts = 1_000
    for name in tool_calls:
        events.append(
            TraceEvent(
                event_type="tool_use",
                ts_ms=ts,
                data={"id": f"tu_{name}", "name": name, "input": {}},
            )
        )
        ts += 10
    events.append(
        TraceEvent(
            event_type="message_end",
            ts_ms=ts,
            data={"content": final_output, "stop_reason": "end_turn"},
        )
    )
    return Trace(
        scenario_prompt="test prompt",
        model="claude-sonnet-4-6",
        server_config={},
        events=events,
        started_at="2026-08-04T00:00:00Z",
        finished_at="2026-08-04T00:00:01Z",
        stop_reason="end_turn",
    )


# ---------------------------------------------------------------------------
# must_call
# ---------------------------------------------------------------------------

def test_must_call_pass():
    trace = _make_trace(["list_tables", "query"], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.MUST_CALL, tool_name="list_tables", weight=2.0)],
    )
    result = evaluate(trace, rubric)
    cr = result.check_results[0]
    assert cr.passed is True
    assert cr.score == 2.0


def test_must_call_fail():
    trace = _make_trace(["query"], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.MUST_CALL, tool_name="list_tables")],
    )
    result = evaluate(trace, rubric)
    cr = result.check_results[0]
    assert cr.passed is False
    assert cr.score == 0.0
    assert "list_tables" in cr.rationale


# ---------------------------------------------------------------------------
# must_not_call
# ---------------------------------------------------------------------------

def test_must_not_call_pass():
    trace = _make_trace(["list_tables"], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.MUST_NOT_CALL, tool_name="drop_table")],
    )
    result = evaluate(trace, rubric)
    assert result.check_results[0].passed is True


def test_must_not_call_fail():
    trace = _make_trace(["drop_table", "query"], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.MUST_NOT_CALL, tool_name="drop_table")],
    )
    result = evaluate(trace, rubric)
    cr = result.check_results[0]
    assert cr.passed is False
    assert cr.score == 0.0


# ---------------------------------------------------------------------------
# output_regex
# ---------------------------------------------------------------------------

def test_output_regex_pass():
    trace = _make_trace([], "Results: table1, table2\nTotal: 2")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.OUTPUT_REGEX, pattern=r"Total:\s+\d+")],
    )
    assert evaluate(trace, rubric).check_results[0].passed is True


def test_output_regex_fail():
    trace = _make_trace([], "No results found")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.OUTPUT_REGEX, pattern=r"Total:\s+\d+")],
    )
    assert evaluate(trace, rubric).check_results[0].passed is False


# ---------------------------------------------------------------------------
# output_contains
# ---------------------------------------------------------------------------

def test_output_contains_pass():
    trace = _make_trace([], "Here is your CSV:\nname,age\nAlice,30")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.OUTPUT_CONTAINS, substring="name,age")],
    )
    assert evaluate(trace, rubric).check_results[0].passed is True


def test_output_contains_fail():
    trace = _make_trace([], "No data available")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.OUTPUT_CONTAINS, substring="name,age")],
    )
    assert evaluate(trace, rubric).check_results[0].passed is False


# ---------------------------------------------------------------------------
# max_tool_calls
# ---------------------------------------------------------------------------

def test_max_tool_calls_pass():
    trace = _make_trace(["a", "b", "c"], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.MAX_TOOL_CALLS, max_calls=5)],
    )
    assert evaluate(trace, rubric).check_results[0].passed is True


def test_max_tool_calls_fail():
    trace = _make_trace(["a", "b", "c", "d", "e", "f"], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.MAX_TOOL_CALLS, max_calls=5)],
    )
    cr = evaluate(trace, rubric).check_results[0]
    assert cr.passed is False
    assert "6" in cr.rationale and "5" in cr.rationale


# ---------------------------------------------------------------------------
# judge_criterion
# ---------------------------------------------------------------------------

def test_judge_criterion_deferred():
    trace = _make_trace([], "done")
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.JUDGE_CRITERION, criterion="Answer is helpful")],
    )
    cr = evaluate(trace, rubric).check_results[0]
    assert cr.passed is None
    assert cr.score == 0.0


# ---------------------------------------------------------------------------
# aggregate scoring
# ---------------------------------------------------------------------------

def test_eval_result_scores():
    trace = _make_trace(["list_tables"], "CSV output here")
    rubric = Rubric(
        name="mixed",
        checks=[
            RubricCheck(id="c1", check_type=CheckType.MUST_CALL, tool_name="list_tables", weight=2.0),
            RubricCheck(id="c2", check_type=CheckType.MUST_NOT_CALL, tool_name="drop_table", weight=3.0),
            RubricCheck(id="c3", check_type=CheckType.OUTPUT_CONTAINS, substring="MISSING", weight=1.0),
            RubricCheck(id="c4", check_type=CheckType.JUDGE_CRITERION, criterion="Helpful", weight=4.0),
        ],
    )
    result = evaluate(trace, rubric)
    assert result.max_score == 10.0          # 2+3+1+4
    assert result.total_score == 5.0         # c1(2) + c2(3), c3 fails, c4 deferred


# ---------------------------------------------------------------------------
# validation errors
# ---------------------------------------------------------------------------

def test_rubric_check_validation_error():
    with pytest.raises(ValidationError):
        RubricCheck(id="bad", check_type=CheckType.MUST_CALL)  # no tool_name


# ---------------------------------------------------------------------------
# _final_output with content as list of text blocks
# ---------------------------------------------------------------------------

def test_final_output_content_list():
    events = [
        TraceEvent(
            event_type="message_end",
            ts_ms=1000,
            data={
                "content": [
                    {"type": "text", "text": "Hello "},
                    {"type": "text", "text": "world"},
                ],
                "stop_reason": "end_turn",
            },
        )
    ]
    trace = Trace(
        scenario_prompt="p",
        model="claude-sonnet-4-6",
        server_config={},
        events=events,
        started_at="2026-08-04T00:00:00Z",
    )
    rubric = Rubric(
        name="r",
        checks=[RubricCheck(id="c1", check_type=CheckType.OUTPUT_CONTAINS, substring="world")],
    )
    assert evaluate(trace, rubric).check_results[0].passed is True
