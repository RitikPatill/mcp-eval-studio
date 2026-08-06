"""Pure-function Markdown report renderer for MCP Eval runs."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from mcp_eval_studio.runner.models import Trace
from mcp_eval_studio.rubric.models import EvalResult


def render_markdown(
    trace: Trace,
    eval_result: EvalResult | None = None,
    scenario_name: str = "",
) -> str:
    """Render a run as a Markdown report string.

    Args:
        trace: The completed Trace from the agent run.
        eval_result: Optional EvalResult from deterministic + LLM judge scoring.
        scenario_name: Human-readable scenario name for the report header.

    Returns:
        A Markdown string suitable for writing to a .md file or displaying in a UI.
    """
    lines: list[str] = []
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sc = trace.server_config

    lines.append("# MCP Eval Report")
    lines.append("")
    lines.append(f"**Generated:** {now}")
    if scenario_name:
        lines.append(f"**Scenario:** {scenario_name}")
    lines.append(f"**Server:** {sc.get('name', 'unknown')}")
    lines.append(f"**Model:** {trace.model}")
    lines.append(f"**Stop reason:** {trace.stop_reason or 'unknown'}")
    lines.append(f"**Started:** {trace.started_at}")
    lines.append(f"**Finished:** {trace.finished_at or 'N/A'}")
    lines.append("")

    # Summary
    lines.append("## Summary")
    lines.append("")
    if eval_result is not None:
        score_frac = f"{eval_result.total_score:.1f} / {eval_result.max_score:.1f}"
        lines.append(f"**Score:** {score_frac}")
    lines.append(f"**Input tokens:** {trace.input_tokens}")
    lines.append(f"**Output tokens:** {trace.output_tokens}")
    lines.append(f"**Cost (USD):** ${trace.cost_usd:.6f}")
    lines.append("")

    # Rubric scorecard
    if eval_result is not None:
        lines.append("## Rubric Scorecard")
        lines.append("")
        lines.append("| Check ID | Type | Pass | Weight | Rationale |")
        lines.append("|---|---|---|---|---|")
        for cr in eval_result.check_results:
            if cr.passed is True:
                pass_icon = "✅"
            elif cr.passed is False:
                pass_icon = "❌"
            else:
                pass_icon = "⏳"
            rationale = cr.rationale.replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {cr.check_id} | {cr.check_type} | {pass_icon} | {cr.score:.1f} | {rationale} |"
            )
        lines.append("")

    # Trace
    lines.append("## Trace")
    lines.append("")
    events = sorted(trace.events, key=lambda e: e.ts_ms)
    for i, event in enumerate(events, start=1):
        etype = event.event_type
        ts = event.ts_ms
        lat = f" [{event.latency_ms}ms]" if event.latency_ms is not None else ""

        if etype == "tool_use":
            name = event.data.get("name", "unknown")
            tool_input = event.data.get("input", {})
            input_str = json.dumps(tool_input, ensure_ascii=False)
            if len(input_str) > 200:
                input_str = input_str[:200] + "..."
            lines.append(f"{i}. **tool_use**{lat} `{name}` — `{input_str}`")
        elif etype == "tool_result":
            name = event.data.get("name", "unknown")
            content = event.data.get("content", [])
            text = _extract_text(content)
            if len(text) > 400:
                text = text[:400] + "..."
            text = text.replace("\n", " ")
            is_error = event.data.get("is_error", False)
            error_label = " (error)" if is_error else ""
            lines.append(f"{i}. **tool_result**{lat}{error_label} `{name}` — {text}")
        elif etype in ("message_start", "message_end"):
            # Skip large data blobs — just show event type and timestamp
            lines.append(f"{i}. **{etype}** @ {ts}{lat}")
        else:
            lines.append(f"{i}. **{etype}** @ {ts}{lat}")

    lines.append("")
    return "\n".join(lines)


def _extract_text(content: Any) -> str:
    """Extract text from a tool result content field."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
            elif isinstance(item, str):
                parts.append(item)
        return " ".join(parts)
    return str(content)
