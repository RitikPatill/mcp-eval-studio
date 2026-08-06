"""Tests for mcp_eval_studio.report.render_markdown — no IO or API calls."""
from __future__ import annotations

import datetime

from mcp_eval_studio.report import render_markdown
from mcp_eval_studio.rubric.models import CheckResult, CheckType, EvalResult
from mcp_eval_studio.runner.models import Trace, TraceEvent


# ---------------------------------------------------------------------------
# Fixtures / builders
# ---------------------------------------------------------------------------


def _make_trace(events: list[TraceEvent] | None = None) -> Trace:
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return Trace(
        scenario_prompt="List all markdown files",
        model="claude-haiku-4-5-20251001",
        server_config={"name": "test-server", "transport": "stdio"},
        started_at=now,
        finished_at=now,
        stop_reason="end_turn",
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.00012,
        events=events or [],
    )


def _make_eval_result(trace_id: str) -> EvalResult:
    return EvalResult(
        trace_id=trace_id,
        rubric_name="test-rubric",
        check_results=[
            CheckResult(
                check_id="must_call_list",
                check_type=CheckType.MUST_CALL,
                passed=True,
                score=2.0,
                rationale="Tool 'list_directory' was called.",
            ),
            CheckResult(
                check_id="output_contains_md",
                check_type=CheckType.OUTPUT_CONTAINS,
                passed=False,
                score=0.0,
                rationale="Output does not contain '.md'.",
            ),
        ],
        total_score=2.0,
        max_score=3.0,
        evaluated_at="2026-01-01T00:00:00Z",
    )


def _make_tool_use_event(ts: int = 1000) -> TraceEvent:
    return TraceEvent(
        event_type="tool_use",
        ts_ms=ts,
        latency_ms=120,
        data={
            "id": "tu_abc",
            "name": "list_directory",
            "input": {"path": "/tmp"},
        },
    )


def _make_tool_result_event(ts: int = 2000) -> TraceEvent:
    return TraceEvent(
        event_type="tool_result",
        ts_ms=ts,
        latency_ms=45,
        data={
            "tool_use_id": "tu_abc",
            "name": "list_directory",
            "content": [{"type": "text", "text": "file1.md\nfile2.md\n"}],
            "is_error": False,
        },
    )


def _make_message_start_event(ts: int = 500) -> TraceEvent:
    return TraceEvent(
        event_type="message_start",
        ts_ms=ts,
        data={"scenario_prompt": "List all markdown files"},
    )


def _make_message_end_event(ts: int = 3000) -> TraceEvent:
    return TraceEvent(
        event_type="message_end",
        ts_ms=ts,
        latency_ms=300,
        data={
            "stop_reason": "end_turn",
            "content": ["Here are the files: file1.md, file2.md"],
            "input_tokens": 100,
            "output_tokens": 50,
        },
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_render_markdown_includes_summary():
    """render_markdown must include the report header, model, and token counts."""
    trace = _make_trace()
    eval_result = _make_eval_result(trace.id)

    md = render_markdown(trace, eval_result, scenario_name="List markdown files")

    assert "# MCP Eval Report" in md
    assert "List markdown files" in md
    assert "claude-haiku-4-5-20251001" in md
    assert "100" in md  # input_tokens
    assert "50" in md   # output_tokens
    assert "## Summary" in md


def test_render_markdown_scorecard_table():
    """Scorecard table must contain the header row and one row per check."""
    trace = _make_trace()
    eval_result = _make_eval_result(trace.id)

    md = render_markdown(trace, eval_result)

    assert "## Rubric Scorecard" in md
    assert "| Check ID |" in md
    # Both check IDs must appear
    assert "must_call_list" in md
    assert "output_contains_md" in md
    # Pass/fail icons
    assert "✅" in md
    assert "❌" in md


def test_render_markdown_no_eval():
    """render_markdown must not crash and must omit scorecard when eval_result is None."""
    trace = _make_trace()

    md = render_markdown(trace, eval_result=None)

    assert "# MCP Eval Report" in md
    assert "## Rubric Scorecard" not in md


def test_render_markdown_trace_events():
    """Tool name must appear in the trace section for tool_use events."""
    events = [
        _make_message_start_event(),
        _make_tool_use_event(),
        _make_tool_result_event(),
        _make_message_end_event(),
    ]
    trace = _make_trace(events=events)

    md = render_markdown(trace)

    assert "## Trace" in md
    assert "list_directory" in md
    # tool_use input should appear
    assert "/tmp" in md


def test_render_markdown_truncates_long_tool_result():
    """Tool result content longer than 400 chars must be truncated."""
    long_text = "x" * 500
    events = [
        TraceEvent(
            event_type="tool_result",
            ts_ms=1000,
            latency_ms=10,
            data={
                "tool_use_id": "tu_1",
                "name": "read_file",
                "content": [{"type": "text", "text": long_text}],
                "is_error": False,
            },
        )
    ]
    trace = _make_trace(events=events)
    md = render_markdown(trace)

    # Should not contain the full long text untruncated
    assert long_text not in md
    assert "..." in md


def test_render_markdown_message_start_end_no_data_blob():
    """message_start and message_end events should not dump raw data blobs."""
    events = [
        _make_message_start_event(),
        _make_message_end_event(),
    ]
    trace = _make_trace(events=events)
    md = render_markdown(trace)

    # Event types should appear
    assert "message_start" in md
    assert "message_end" in md
    # But the raw JSON 'input_tokens' field from data should NOT be dumped inline
    # (the plan says just show event type + timestamp for these)
    lines = md.split("\n")
    start_lines = [l for l in lines if "message_start" in l]
    assert len(start_lines) >= 1
    # None of the message_start lines should contain the raw data dict contents
    for line in start_lines:
        assert "scenario_prompt" not in line


def test_render_markdown_score_fraction():
    """Score fraction must appear in the summary."""
    trace = _make_trace()
    eval_result = _make_eval_result(trace.id)

    md = render_markdown(trace, eval_result)

    assert "2.0 / 3.0" in md
