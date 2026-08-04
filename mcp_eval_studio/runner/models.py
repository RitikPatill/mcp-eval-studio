from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

EventType = Literal["message_start", "tool_use", "tool_result", "message_end"]


class TraceEvent(BaseModel):
    event_type: EventType
    ts_ms: int  # wall-clock ms since epoch
    latency_ms: int | None = None  # duration of the LLM call or tool call
    data: dict[str, Any]  # raw payload


class Trace(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    scenario_prompt: str
    model: str
    server_config: dict[str, Any]  # ServerConfig.model_dump()
    events: list[TraceEvent] = []
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    started_at: str  # ISO-8601 UTC
    finished_at: str | None = None
    stop_reason: str | None = None  # "end_turn" | "max_iterations" | "error"
