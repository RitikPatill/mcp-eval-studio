from __future__ import annotations

import time
import datetime
from typing import Any

import anthropic

from mcp_eval_studio.client import MCPClient
from mcp_eval_studio.runner.models import Trace, TraceEvent

# Pricing table (USD per 1M tokens)
_COST: dict[str, dict[str, float]] = {
    "claude-sonnet-4-6": {"input": 3.0, "output": 15.0},
    "claude-haiku-4-5-20251001": {"input": 0.8, "output": 4.0},
    "claude-opus-4-6": {"input": 15.0, "output": 75.0},
}


class AgentRunner:
    def __init__(
        self,
        anthropic_client: anthropic.AsyncAnthropic,
        mcp_client: MCPClient,
        model: str = "claude-sonnet-4-6",
        max_iterations: int = 20,
    ) -> None:
        self._anthropic = anthropic_client
        self._mcp = mcp_client
        self._model = model
        self._max_iterations = max_iterations

    async def run(
        self,
        scenario_prompt: str,
        system_prompt: str | None = None,
    ) -> Trace:
        started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        trace = Trace(
            scenario_prompt=scenario_prompt,
            model=self._model,
            server_config=self._mcp._config.model_dump(),
            started_at=started_at,
        )

        # Discover tools
        mcp_tools = await self._mcp.list_tools()
        anthropic_tools = self._mcp_tools_to_anthropic(mcp_tools)

        messages: list[dict[str, Any]] = [{"role": "user", "content": scenario_prompt}]

        trace.events.append(
            TraceEvent(
                event_type="message_start",
                ts_ms=self._now_ms(),
                data={"scenario_prompt": scenario_prompt},
            )
        )

        stop_reason = "max_iterations"

        for _ in range(self._max_iterations):
            llm_t0 = time.monotonic()
            kwargs: dict[str, Any] = {
                "model": self._model,
                "messages": messages,
                "tools": anthropic_tools,
                "max_tokens": 4096,
            }
            if system_prompt:
                kwargs["system"] = system_prompt

            resp = await self._anthropic.messages.create(**kwargs)
            llm_latency = int((time.monotonic() - llm_t0) * 1000)

            trace.input_tokens += resp.usage.input_tokens
            trace.output_tokens += resp.usage.output_tokens

            if resp.stop_reason == "end_turn":
                # Collect text content for message_end
                text_content = [
                    block.text for block in resp.content if hasattr(block, "text")
                ]
                trace.events.append(
                    TraceEvent(
                        event_type="message_end",
                        ts_ms=self._now_ms(),
                        latency_ms=llm_latency,
                        data={
                            "stop_reason": "end_turn",
                            "content": text_content,
                            "input_tokens": resp.usage.input_tokens,
                            "output_tokens": resp.usage.output_tokens,
                        },
                    )
                )
                stop_reason = "end_turn"
                break

            # Collect tool_use blocks from this response
            tool_use_blocks = [b for b in resp.content if b.type == "tool_use"]

            if not tool_use_blocks:
                # No tool calls but not end_turn — treat as end
                trace.events.append(
                    TraceEvent(
                        event_type="message_end",
                        ts_ms=self._now_ms(),
                        latency_ms=llm_latency,
                        data={
                            "stop_reason": resp.stop_reason,
                            "input_tokens": resp.usage.input_tokens,
                            "output_tokens": resp.usage.output_tokens,
                        },
                    )
                )
                stop_reason = resp.stop_reason or "end_turn"
                break

            # Append assistant message
            messages.append({"role": "assistant", "content": resp.content})

            # Dispatch each tool call and collect results
            tool_result_contents: list[dict[str, Any]] = []

            for block in tool_use_blocks:
                trace.events.append(
                    TraceEvent(
                        event_type="tool_use",
                        ts_ms=self._now_ms(),
                        latency_ms=llm_latency,
                        data={
                            "id": block.id,
                            "name": block.name,
                            "input": block.input,
                        },
                    )
                )

                tool_t0 = time.monotonic()
                try:
                    result = await self._mcp.call_tool(block.name, block.input)
                    tool_latency = int((time.monotonic() - tool_t0) * 1000)
                    serialised_content = self._serialise_tool_content(result.content)
                    is_error = getattr(result, "isError", False)
                    trace.events.append(
                        TraceEvent(
                            event_type="tool_result",
                            ts_ms=self._now_ms(),
                            latency_ms=tool_latency,
                            data={
                                "tool_use_id": block.id,
                                "name": block.name,
                                "content": serialised_content,
                                "is_error": is_error,
                            },
                        )
                    )
                    tool_result_contents.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": serialised_content,
                        }
                    )
                except Exception as exc:
                    tool_latency = int((time.monotonic() - tool_t0) * 1000)
                    error_text = str(exc)
                    trace.events.append(
                        TraceEvent(
                            event_type="tool_result",
                            ts_ms=self._now_ms(),
                            latency_ms=tool_latency,
                            data={
                                "tool_use_id": block.id,
                                "name": block.name,
                                "content": [{"type": "text", "text": error_text}],
                                "is_error": True,
                            },
                        )
                    )
                    tool_result_contents.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": error_text,
                            "is_error": True,
                        }
                    )

            # Batch all tool results in one user message
            messages.append({"role": "user", "content": tool_result_contents})

        trace.cost_usd = self._cost(self._model, trace.input_tokens, trace.output_tokens)
        trace.finished_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        trace.stop_reason = stop_reason
        return trace

    @staticmethod
    def _mcp_tools_to_anthropic(tools: list) -> list[dict[str, Any]]:
        result = []
        for tool in tools:
            entry: dict[str, Any] = {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": tool.inputSchema,
            }
            result.append(entry)
        return result

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    @staticmethod
    def _cost(model: str, input_tok: int, output_tok: int) -> float:
        pricing = _COST.get(model)
        if pricing is None:
            return 0.0
        return (input_tok * pricing["input"] + output_tok * pricing["output"]) / 1_000_000

    @staticmethod
    def _serialise_tool_content(content: list) -> list[dict[str, Any]]:
        result = []
        for item in content:
            if hasattr(item, "text"):
                result.append({"type": item.type, "text": item.text})
            else:
                result.append({"type": item.type})
        return result
