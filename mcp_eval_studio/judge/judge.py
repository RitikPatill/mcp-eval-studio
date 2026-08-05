from __future__ import annotations

import anthropic

from mcp_eval_studio.rubric.models import (
    CheckType,
    EvalResult,
    Rubric,
)
from mcp_eval_studio.runner.models import Trace


def serialize_trace_for_judge(trace: Trace) -> str:
    """Compact plain-text serialisation of a trace for the judge's context window."""
    lines: list[str] = [f"SCENARIO: {trace.scenario_prompt}", ""]

    for event in trace.events:
        if event.event_type == "tool_use":
            name = event.data.get("name", "unknown")
            args = event.data.get("input", {})
            lines.append(f"[TOOL CALL] {name}({args})")
        elif event.event_type == "tool_result":
            name = event.data.get("name", "unknown")
            content = str(event.data.get("content", ""))[:500]
            lines.append(f"[TOOL RESULT] {name}: {content}")
        elif event.event_type == "message_end":
            output = str(event.data.get("output", ""))[:1000]
            if output:
                lines.append(f"[FINAL OUTPUT] {output}")

    return "\n".join(lines)


def _build_score_tool() -> dict:
    return {
        "name": "score_criteria",
        "description": "Return verdicts for each judge criterion.",
        "input_schema": {
            "type": "object",
            "properties": {
                "verdicts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "check_id": {"type": "string"},
                            "passed": {"type": "boolean"},
                            "rationale": {"type": "string"},
                        },
                        "required": ["check_id", "passed", "rationale"],
                    },
                }
            },
            "required": ["verdicts"],
        },
    }


async def judge(
    trace: Trace,
    rubric: Rubric,
    partial_result: EvalResult,
    anthropic_client: anthropic.AsyncAnthropic,
    model: str = "claude-sonnet-4-6",
) -> EvalResult:
    """Score deferred JUDGE_CRITERION checks via a single Claude call.

    Mutates partial_result in-place and returns it.
    """
    judge_checks = [c for c in rubric.checks if c.check_type == CheckType.JUDGE_CRITERION]

    if not judge_checks:
        return partial_result

    criteria_lines = "\n".join(
        f"- check_id={c.id}: {c.criterion}" for c in judge_checks
    )
    system_prompt = (
        "You are an impartial QA judge evaluating an AI agent trace against a rubric. "
        "Call the `score_criteria` tool exactly once with your verdicts for each criterion listed below.\n\n"
        f"Criteria to evaluate:\n{criteria_lines}"
    )

    user_message = serialize_trace_for_judge(trace)

    response = await anthropic_client.messages.create(
        model=model,
        max_tokens=1024,
        tools=[_build_score_tool()],
        tool_choice={"type": "tool", "name": "score_criteria"},
        system=system_prompt,
        messages=[{"role": "user", "content": user_message}],
    )

    # Extract the score_criteria tool-use block
    tool_block = next(
        (b for b in response.content if b.type == "tool_use" and b.name == "score_criteria"),
        None,
    )
    if tool_block is None:
        return partial_result

    verdicts = tool_block.input.get("verdicts", [])

    # Build lookup from check_id to weight
    check_weight = {c.id: c.weight for c in rubric.checks}

    for verdict in verdicts:
        check_id = verdict.get("check_id")
        passed = verdict.get("passed")
        rationale = verdict.get("rationale", "")

        # Find matching CheckResult
        cr = next((r for r in partial_result.check_results if r.check_id == check_id), None)
        if cr is None:
            continue  # unknown check_id — skip silently

        cr.passed = passed
        cr.rationale = rationale
        cr.score = check_weight.get(check_id, 1.0) if passed else 0.0

    partial_result.total_score = sum(cr.score for cr in partial_result.check_results)

    return partial_result
