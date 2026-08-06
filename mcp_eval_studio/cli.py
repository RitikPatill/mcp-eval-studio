"""CLI entry point for MCP Eval Studio — run scenario packs in CI."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import anthropic
import click
import yaml
from pydantic import BaseModel, ValidationError

from mcp_eval_studio.client import MCPClient
from mcp_eval_studio.client.models import ServerConfig, TransportType
from mcp_eval_studio.judge.judge import judge
from mcp_eval_studio.rubric.evaluators import evaluate
from mcp_eval_studio.rubric.models import Rubric
from mcp_eval_studio.runner.runner import AgentRunner


# ---------------------------------------------------------------------------
# YAML schema models
# ---------------------------------------------------------------------------


class PackServer(BaseModel):
    name: str
    transport: str
    command: str | None = None
    args: list[str] = []
    env: dict[str, str] | None = None
    url: str | None = None


class PackScenario(BaseModel):
    name: str
    prompt: str
    model: str = "claude-haiku-4-5-20251001"
    rubric: Rubric


class ScenarioPack(BaseModel):
    server: PackServer
    scenarios: list[PackScenario]


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------


@click.group()
def cli() -> None:
    """MCP Eval Studio — CLI for running scenario packs."""


# ---------------------------------------------------------------------------
# `mcp-eval run` command
# ---------------------------------------------------------------------------


@cli.command("run")
@click.argument("pack", type=click.Path(exists=True))
@click.option("--output", "-o", default=None, help="Write JSON results to file")
@click.option("--model", "-m", default=None, help="Override model for all scenarios")
@click.option("--judge/--no-judge", "run_judge", default=True, help="Run LLM judge for judge_criterion checks")
def run_pack(pack: str, output: str | None, model: str | None, run_judge: bool) -> None:
    """Run all scenarios in a YAML pack file.

    Exits with code 0 if all weighted checks pass, 1 if any fail.
    """
    exit_code = asyncio.run(_run_pack(pack, output, model, run_judge))
    sys.exit(exit_code)


async def _run_pack(
    pack_path: str,
    output_path: str | None,
    model_override: str | None,
    run_judge: bool,
) -> int:
    """Execute all scenarios in the pack. Returns 0 (all pass) or 1 (any fail)."""
    raw = Path(pack_path).read_text(encoding="utf-8")
    data = yaml.safe_load(raw)

    try:
        pack = ScenarioPack.model_validate(data)
    except ValidationError as exc:
        click.echo(f"ERROR: Invalid scenario pack: {exc}", err=True)
        return 1

    # Build ServerConfig from PackServer
    server_config = ServerConfig(
        name=pack.server.name,
        transport=TransportType(pack.server.transport),
        command=pack.server.command,
        args=pack.server.args,
        env=pack.server.env,
        url=pack.server.url,
    )

    anthropic_client = anthropic.AsyncAnthropic()
    all_results: list[dict[str, Any]] = []
    any_failed = False

    for scenario in pack.scenarios:
        effective_model = model_override or scenario.model
        click.echo(f"\n=== {scenario.name} ===")

        async with MCPClient(server_config) as mcp_client:
            runner = AgentRunner(
                anthropic_client=anthropic_client,
                mcp_client=mcp_client,
                model=effective_model,
            )
            trace = await runner.run(scenario.prompt)

        eval_result = evaluate(trace, scenario.rubric)

        if run_judge:
            eval_result = await judge(
                trace=trace,
                rubric=scenario.rubric,
                partial_result=eval_result,
                anthropic_client=anthropic_client,
            )

        # Print per-check results
        for cr in eval_result.check_results:
            if cr.passed is True:
                icon = "✅"
                score_str = f"({cr.score:.1f}/{_check_weight(scenario.rubric, cr.check_id):.1f})"
            elif cr.passed is False:
                icon = "❌"
                score_str = f"({cr.score:.1f}/{_check_weight(scenario.rubric, cr.check_id):.1f})"
            else:
                icon = "⏳"
                score_str = "(deferred)"
            rationale_suffix = f'  "{cr.rationale}"' if cr.rationale else ""
            check_label = f"{cr.check_type}:{cr.check_id}"
            click.echo(f"  {icon}  {check_label:<40} {score_str}{rationale_suffix}")

        total = eval_result.total_score
        max_s = eval_result.max_score
        passed = total >= max_s
        status = "PASS" if passed else "FAIL"
        click.echo(f"Score: {total:.1f} / {max_s:.1f}  {status}")

        if not passed:
            any_failed = True

        all_results.append({
            "scenario": scenario.name,
            "trace": trace.model_dump(),
            "eval": eval_result.model_dump(),
        })

    if output_path:
        Path(output_path).write_text(
            json.dumps(all_results, indent=2, default=str),
            encoding="utf-8",
        )
        click.echo(f"\nResults written to {output_path}")

    return 1 if any_failed else 0


def _check_weight(rubric: Rubric, check_id: str) -> float:
    for check in rubric.checks:
        if check.id == check_id:
            return check.weight
    return 1.0
