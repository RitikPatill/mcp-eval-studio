"""Tests for mcp_eval_studio.cli — no live MCP server or API calls."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from mcp_eval_studio.cli import ScenarioPack
from mcp_eval_studio.rubric.models import CheckResult, CheckType, EvalResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

STARTER_PACK_PATH = Path(__file__).parent.parent / "scenarios" / "starter_pack.yaml"


def _make_mock_trace():
    """Build a minimal mock Trace."""
    import datetime
    from mcp_eval_studio.runner.models import Trace, TraceEvent

    trace = Trace(
        scenario_prompt="test prompt",
        model="claude-haiku-4-5-20251001",
        server_config={"name": "test-server"},
        started_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        finished_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        stop_reason="end_turn",
        input_tokens=10,
        output_tokens=20,
        cost_usd=0.0001,
    )
    return trace


def _make_eval_result(trace_id: str, total: float, max_s: float):
    return EvalResult(
        trace_id=trace_id,
        rubric_name="test-rubric",
        check_results=[
            CheckResult(
                check_id="check-1",
                check_type=CheckType.MUST_CALL,
                passed=True,
                score=total,
                rationale="Tool was called.",
            )
        ],
        total_score=total,
        max_score=max_s,
        evaluated_at="2026-01-01T00:00:00Z",
    )


# ---------------------------------------------------------------------------
# Tests: YAML loading and validation
# ---------------------------------------------------------------------------


def test_pack_loads_valid_yaml():
    """starter_pack.yaml should parse as a valid ScenarioPack with 3 scenarios."""
    import yaml

    raw = STARTER_PACK_PATH.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    pack = ScenarioPack.model_validate(data)
    assert len(pack.scenarios) == 3
    scenario_names = [s.name for s in pack.scenarios]
    assert "happy-path" in scenario_names
    assert "refusal-path" in scenario_names
    assert "injection-canary" in scenario_names


def test_pack_rejects_missing_server_field():
    """ScenarioPack validation should fail when 'server' key is absent."""
    data = {
        "scenarios": [
            {
                "name": "test",
                "prompt": "do something",
                "rubric": {
                    "name": "r",
                    "checks": [
                        {
                            "id": "c1",
                            "check_type": "must_call",
                            "tool_name": "list_directory",
                        }
                    ],
                },
            }
        ]
    }
    with pytest.raises(ValidationError):
        ScenarioPack.model_validate(data)


def test_pack_scenarios_have_valid_rubrics():
    """Every scenario in the starter pack must have at least one rubric check."""
    import yaml

    raw = STARTER_PACK_PATH.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    pack = ScenarioPack.model_validate(data)
    for scenario in pack.scenarios:
        assert len(scenario.rubric.checks) >= 1, (
            f"Scenario '{scenario.name}' has no rubric checks"
        )


# ---------------------------------------------------------------------------
# Tests: exit-code logic (mocked runner + judge)
# ---------------------------------------------------------------------------


def _build_minimal_pack_yaml(tmp_path: Path) -> Path:
    """Write a minimal valid pack YAML file and return its path."""
    content = """
server:
  name: test-server
  transport: stdio
  command: echo
  args: []

scenarios:
  - name: test-scenario
    prompt: "Do something"
    model: claude-haiku-4-5-20251001
    rubric:
      name: test-rubric
      checks:
        - id: check-1
          check_type: must_call
          tool_name: list_directory
          weight: 1.0
"""
    pack_file = tmp_path / "test_pack.yaml"
    pack_file.write_text(content, encoding="utf-8")
    return pack_file


def test_run_pack_exits_zero_on_all_pass(tmp_path):
    """_run_pack returns 0 when total_score == max_score."""
    from mcp_eval_studio.cli import _run_pack

    pack_file = _build_minimal_pack_yaml(tmp_path)
    mock_trace = _make_mock_trace()
    mock_eval = _make_eval_result(mock_trace.id, total=1.0, max_s=1.0)

    with (
        patch("mcp_eval_studio.cli.MCPClient") as mock_client_cls,
        patch("mcp_eval_studio.cli.AgentRunner") as mock_runner_cls,
        patch("mcp_eval_studio.cli.evaluate", return_value=mock_eval),
        patch("mcp_eval_studio.cli.judge", new_callable=AsyncMock, return_value=mock_eval),
        patch("mcp_eval_studio.cli.anthropic.AsyncAnthropic"),
    ):
        # Set up MCPClient as async context manager
        mock_mcp = AsyncMock()
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_mcp)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=False)

        # Set up AgentRunner
        mock_runner = MagicMock()
        mock_runner.run = AsyncMock(return_value=mock_trace)
        mock_runner_cls.return_value = mock_runner

        exit_code = asyncio.run(_run_pack(str(pack_file), None, None, True))

    assert exit_code == 0


def test_run_pack_exits_one_on_failure(tmp_path):
    """_run_pack returns 1 when total_score < max_score."""
    from mcp_eval_studio.cli import _run_pack

    pack_file = _build_minimal_pack_yaml(tmp_path)
    mock_trace = _make_mock_trace()
    mock_eval = _make_eval_result(mock_trace.id, total=0.0, max_s=1.0)

    with (
        patch("mcp_eval_studio.cli.MCPClient") as mock_client_cls,
        patch("mcp_eval_studio.cli.AgentRunner") as mock_runner_cls,
        patch("mcp_eval_studio.cli.evaluate", return_value=mock_eval),
        patch("mcp_eval_studio.cli.judge", new_callable=AsyncMock, return_value=mock_eval),
        patch("mcp_eval_studio.cli.anthropic.AsyncAnthropic"),
    ):
        mock_mcp = AsyncMock()
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_mcp)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=False)

        mock_runner = MagicMock()
        mock_runner.run = AsyncMock(return_value=mock_trace)
        mock_runner_cls.return_value = mock_runner

        exit_code = asyncio.run(_run_pack(str(pack_file), None, None, True))

    assert exit_code == 1


def test_run_pack_writes_output_json(tmp_path):
    """_run_pack writes JSON output when --output is specified."""
    import json
    from mcp_eval_studio.cli import _run_pack

    pack_file = _build_minimal_pack_yaml(tmp_path)
    output_file = tmp_path / "results.json"
    mock_trace = _make_mock_trace()
    mock_eval = _make_eval_result(mock_trace.id, total=1.0, max_s=1.0)

    with (
        patch("mcp_eval_studio.cli.MCPClient") as mock_client_cls,
        patch("mcp_eval_studio.cli.AgentRunner") as mock_runner_cls,
        patch("mcp_eval_studio.cli.evaluate", return_value=mock_eval),
        patch("mcp_eval_studio.cli.judge", new_callable=AsyncMock, return_value=mock_eval),
        patch("mcp_eval_studio.cli.anthropic.AsyncAnthropic"),
    ):
        mock_mcp = AsyncMock()
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_mcp)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=False)

        mock_runner = MagicMock()
        mock_runner.run = AsyncMock(return_value=mock_trace)
        mock_runner_cls.return_value = mock_runner

        asyncio.run(_run_pack(str(pack_file), str(output_file), None, False))

    assert output_file.exists()
    results = json.loads(output_file.read_text())
    assert isinstance(results, list)
    assert len(results) == 1
    assert results[0]["scenario"] == "test-scenario"
