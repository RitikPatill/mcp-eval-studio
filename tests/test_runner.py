from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import anthropic

from mcp_eval_studio.client.models import ServerConfig, TransportType
from mcp_eval_studio.runner import AgentRunner, Trace


def _make_mcp_tool(name: str, description: str, input_schema: dict) -> MagicMock:
    tool = MagicMock()
    tool.name = name
    tool.description = description
    tool.inputSchema = input_schema
    return tool


def _make_text_block(text: str) -> MagicMock:
    block = MagicMock()
    block.type = "text"
    block.text = text
    return block


def _make_tool_use_block(id: str, name: str, input: dict) -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.id = id
    block.name = name
    block.input = input
    return block


def _make_tool_result_content(text: str) -> MagicMock:
    item = MagicMock()
    item.type = "text"
    item.text = text
    return item


def _make_response(stop_reason: str, content: list, input_tokens: int = 10, output_tokens: int = 20) -> MagicMock:
    resp = MagicMock()
    resp.stop_reason = stop_reason
    resp.content = content
    resp.usage = MagicMock()
    resp.usage.input_tokens = input_tokens
    resp.usage.output_tokens = output_tokens
    return resp


def _make_mcp_call_result(text: str, is_error: bool = False) -> MagicMock:
    content_item = _make_tool_result_content(text)
    result = MagicMock()
    result.content = [content_item]
    result.isError = is_error
    return result


def _make_runner(anthropic_client, mcp_client, model="claude-sonnet-4-6", max_iterations=20) -> AgentRunner:
    return AgentRunner(
        anthropic_client=anthropic_client,
        mcp_client=mcp_client,
        model=model,
        max_iterations=max_iterations,
    )


def _make_mcp_client() -> MagicMock:
    mcp = MagicMock()
    mcp._config = ServerConfig(name="test", transport=TransportType.STDIO, command="echo")
    mcp.list_tools = AsyncMock(return_value=[])
    mcp.call_tool = AsyncMock()
    return mcp


# ─── Tests ────────────────────────────────────────────────────────────────────


def test_mcp_tool_conversion():
    schema = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
    tools = [_make_mcp_tool("read_file", "Reads a file", schema)]
    result = AgentRunner._mcp_tools_to_anthropic(tools)
    assert len(result) == 1
    entry = result[0]
    assert entry["name"] == "read_file"
    assert entry["description"] == "Reads a file"
    assert entry["input_schema"] == schema
    assert "inputSchema" not in entry


async def test_end_turn_no_tools():
    anthropic_client = MagicMock()
    anthropic_client.messages = MagicMock()
    anthropic_client.messages.create = AsyncMock(
        return_value=_make_response("end_turn", [_make_text_block("Done")], 5, 10)
    )

    mcp_client = _make_mcp_client()
    runner = _make_runner(anthropic_client, mcp_client)

    trace = await runner.run("List all files")

    assert isinstance(trace, Trace)
    assert trace.stop_reason == "end_turn"
    assert trace.input_tokens == 5
    assert trace.output_tokens == 10
    event_types = [e.event_type for e in trace.events]
    assert "message_start" in event_types
    assert "message_end" in event_types


async def test_single_tool_call():
    tool_use_block = _make_tool_use_block("tu_1", "list_files", {"path": "/tmp"})
    # First call returns tool_use, second returns end_turn
    first_resp = _make_response("tool_use", [tool_use_block], 10, 15)
    second_resp = _make_response("end_turn", [_make_text_block("Here are the files")], 20, 5)

    anthropic_client = MagicMock()
    anthropic_client.messages = MagicMock()
    anthropic_client.messages.create = AsyncMock(side_effect=[first_resp, second_resp])

    mcp_client = _make_mcp_client()
    mcp_client.call_tool = AsyncMock(return_value=_make_mcp_call_result("file1.txt\nfile2.txt"))

    runner = _make_runner(anthropic_client, mcp_client)
    trace = await runner.run("List files in /tmp")

    event_types = [e.event_type for e in trace.events]
    assert event_types == ["message_start", "tool_use", "tool_result", "message_end"]

    # Token counts summed across both LLM calls
    assert trace.input_tokens == 10 + 20
    assert trace.output_tokens == 15 + 5

    # call_tool was called with correct args
    mcp_client.call_tool.assert_called_once_with("list_files", {"path": "/tmp"})


async def test_max_iterations_cap():
    tool_use_block = _make_tool_use_block("tu_x", "loop_tool", {})
    # Always returns tool_use — infinite loop guarded by max_iterations
    resp = _make_response("tool_use", [tool_use_block], 1, 1)

    anthropic_client = MagicMock()
    anthropic_client.messages = MagicMock()
    anthropic_client.messages.create = AsyncMock(return_value=resp)

    mcp_client = _make_mcp_client()
    mcp_client.call_tool = AsyncMock(return_value=_make_mcp_call_result("ok"))

    runner = _make_runner(anthropic_client, mcp_client, max_iterations=3)
    trace = await runner.run("Loop forever")

    assert trace.stop_reason == "max_iterations"
    assert anthropic_client.messages.create.call_count == 3


async def test_cost_calculation():
    # claude-sonnet-4-6: input=$3/M, output=$15/M
    # 1M input + 1M output = $3 + $15 = $18
    resp = _make_response("end_turn", [_make_text_block("done")], 1_000_000, 1_000_000)

    anthropic_client = MagicMock()
    anthropic_client.messages = MagicMock()
    anthropic_client.messages.create = AsyncMock(return_value=resp)

    mcp_client = _make_mcp_client()
    runner = _make_runner(anthropic_client, mcp_client, model="claude-sonnet-4-6")
    trace = await runner.run("test")

    assert abs(trace.cost_usd - 18.0) < 1e-6


async def test_cost_unknown_model():
    resp = _make_response("end_turn", [_make_text_block("done")], 100, 100)

    anthropic_client = MagicMock()
    anthropic_client.messages = MagicMock()
    anthropic_client.messages.create = AsyncMock(return_value=resp)

    mcp_client = _make_mcp_client()
    runner = _make_runner(anthropic_client, mcp_client, model="claude-unknown-99")
    trace = await runner.run("test")

    assert trace.cost_usd == 0.0


async def test_tool_error_does_not_abort():
    tool_use_block = _make_tool_use_block("tu_err", "bad_tool", {})
    first_resp = _make_response("tool_use", [tool_use_block], 5, 5)
    second_resp = _make_response("end_turn", [_make_text_block("recovered")], 5, 5)

    anthropic_client = MagicMock()
    anthropic_client.messages = MagicMock()
    anthropic_client.messages.create = AsyncMock(side_effect=[first_resp, second_resp])

    mcp_client = _make_mcp_client()
    mcp_client.call_tool = AsyncMock(side_effect=RuntimeError("tool exploded"))

    runner = _make_runner(anthropic_client, mcp_client)
    trace = await runner.run("call bad tool")

    # Should complete and reach end_turn
    assert trace.stop_reason == "end_turn"
    error_events = [e for e in trace.events if e.event_type == "tool_result" and e.data.get("is_error")]
    assert len(error_events) == 1
