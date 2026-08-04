from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field, model_validator


class CheckType(str, Enum):
    MUST_CALL = "must_call"
    MUST_NOT_CALL = "must_not_call"
    OUTPUT_REGEX = "output_regex"
    OUTPUT_CONTAINS = "output_contains"
    MAX_TOOL_CALLS = "max_tool_calls"
    JUDGE_CRITERION = "judge_criterion"


class RubricCheck(BaseModel):
    id: str
    check_type: CheckType
    description: str = ""
    weight: float = Field(default=1.0, gt=0)
    tool_name: str | None = None     # must_call / must_not_call
    pattern: str | None = None       # output_regex
    substring: str | None = None     # output_contains
    max_calls: int | None = None     # max_tool_calls
    criterion: str | None = None     # judge_criterion

    @model_validator(mode="after")
    def _validate_payload(self) -> "RubricCheck":
        ct = self.check_type
        if ct in (CheckType.MUST_CALL, CheckType.MUST_NOT_CALL):
            if not self.tool_name:
                raise ValueError(f"check_type '{ct}' requires 'tool_name'")
        elif ct == CheckType.OUTPUT_REGEX:
            if not self.pattern:
                raise ValueError("check_type 'output_regex' requires 'pattern'")
        elif ct == CheckType.OUTPUT_CONTAINS:
            if not self.substring:
                raise ValueError("check_type 'output_contains' requires 'substring'")
        elif ct == CheckType.MAX_TOOL_CALLS:
            if self.max_calls is None:
                raise ValueError("check_type 'max_tool_calls' requires 'max_calls'")
        elif ct == CheckType.JUDGE_CRITERION:
            if not self.criterion:
                raise ValueError("check_type 'judge_criterion' requires 'criterion'")
        return self


class Rubric(BaseModel):
    name: str
    description: str = ""
    checks: list[RubricCheck]


class CheckResult(BaseModel):
    check_id: str
    check_type: CheckType
    passed: bool | None = None       # None = deferred to LLM judge
    score: float = 0.0               # weight if passed, 0 otherwise, 0 if deferred
    rationale: str = ""


class EvalResult(BaseModel):
    trace_id: str
    rubric_name: str
    check_results: list[CheckResult]
    total_score: float               # sum of scores for passed deterministic checks
    max_score: float                 # sum of weights for ALL checks (incl. deferred)
    evaluated_at: str                # UTC ISO-8601
