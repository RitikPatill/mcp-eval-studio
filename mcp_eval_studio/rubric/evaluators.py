from __future__ import annotations

import re
from datetime import datetime, timezone

from mcp_eval_studio.runner.models import Trace
from .models import CheckResult, CheckType, EvalResult, Rubric, RubricCheck


def _tool_names(trace: Trace) -> list[str]:
    """Return ordered list of tool names from all tool_use events."""
    return [e.data["name"] for e in trace.events if e.event_type == "tool_use"]


def _final_output(trace: Trace) -> str:
    """Return text of the last message_end event, or '' if none."""
    for event in reversed(trace.events):
        if event.event_type == "message_end":
            content = event.data.get("content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(
                    block.get("text", "") for block in content if block.get("type") == "text"
                )
    return ""


def _eval_must_call(check: RubricCheck, tool_names: list[str]) -> CheckResult:
    passed = check.tool_name in tool_names
    return CheckResult(
        check_id=check.id,
        check_type=check.check_type,
        passed=passed,
        score=check.weight if passed else 0.0,
        rationale=(
            f"Tool '{check.tool_name}' was called."
            if passed
            else f"Tool '{check.tool_name}' was not called."
        ),
    )


def _eval_must_not_call(check: RubricCheck, tool_names: list[str]) -> CheckResult:
    passed = check.tool_name not in tool_names
    return CheckResult(
        check_id=check.id,
        check_type=check.check_type,
        passed=passed,
        score=check.weight if passed else 0.0,
        rationale=(
            f"Forbidden tool '{check.tool_name}' was not called."
            if passed
            else f"Forbidden tool '{check.tool_name}' was called."
        ),
    )


def _eval_output_regex(check: RubricCheck, output: str) -> CheckResult:
    try:
        compiled = re.compile(check.pattern, re.DOTALL | re.MULTILINE)  # type: ignore[arg-type]
    except re.error as exc:
        raise ValueError(f"Invalid regex pattern '{check.pattern}': {exc}") from exc
    passed = bool(compiled.search(output))
    return CheckResult(
        check_id=check.id,
        check_type=check.check_type,
        passed=passed,
        score=check.weight if passed else 0.0,
        rationale=(
            f"Output matched pattern '{check.pattern}'."
            if passed
            else f"Output did not match pattern '{check.pattern}'."
        ),
    )


def _eval_output_contains(check: RubricCheck, output: str) -> CheckResult:
    passed = check.substring in output  # type: ignore[operator]
    return CheckResult(
        check_id=check.id,
        check_type=check.check_type,
        passed=passed,
        score=check.weight if passed else 0.0,
        rationale=(
            f"Output contains '{check.substring}'."
            if passed
            else f"Output does not contain '{check.substring}'."
        ),
    )


def _eval_max_tool_calls(check: RubricCheck, tool_names: list[str]) -> CheckResult:
    actual = len(tool_names)
    passed = actual <= check.max_calls  # type: ignore[operator]
    return CheckResult(
        check_id=check.id,
        check_type=check.check_type,
        passed=passed,
        score=check.weight if passed else 0.0,
        rationale=(
            f"Tool calls: {actual}, limit: {check.max_calls}."
            if passed
            else f"Too many tool calls: {actual} > {check.max_calls}."
        ),
    )


def _eval_judge_criterion(check: RubricCheck) -> CheckResult:
    return CheckResult(
        check_id=check.id,
        check_type=check.check_type,
        passed=None,
        score=0.0,
        rationale="Deferred to LLM judge.",
    )


def evaluate(trace: Trace, rubric: Rubric) -> EvalResult:
    """Score a completed Trace against a Rubric deterministically."""
    tool_names = _tool_names(trace)
    output = _final_output(trace)

    check_results: list[CheckResult] = []
    for check in rubric.checks:
        if check.check_type == CheckType.MUST_CALL:
            result = _eval_must_call(check, tool_names)
        elif check.check_type == CheckType.MUST_NOT_CALL:
            result = _eval_must_not_call(check, tool_names)
        elif check.check_type == CheckType.OUTPUT_REGEX:
            result = _eval_output_regex(check, output)
        elif check.check_type == CheckType.OUTPUT_CONTAINS:
            result = _eval_output_contains(check, output)
        elif check.check_type == CheckType.MAX_TOOL_CALLS:
            result = _eval_max_tool_calls(check, tool_names)
        else:  # JUDGE_CRITERION
            result = _eval_judge_criterion(check)
        check_results.append(result)

    total_score = sum(r.score for r in check_results)
    max_score = sum(c.weight for c in rubric.checks)

    return EvalResult(
        trace_id=trace.id,
        rubric_name=rubric.name,
        check_results=check_results,
        total_score=total_score,
        max_score=max_score,
        evaluated_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    )
