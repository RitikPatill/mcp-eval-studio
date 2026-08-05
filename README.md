# MCP Eval Studio

> **Eval-driven development for MCP servers** — point it at any Model Context Protocol server, define a scenario and rubric, hit Run, and get a scored trace with LLM-as-judge verdicts.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)

---

## 60-second summary

Everyone is shipping MCP servers. Almost nobody is testing them. MCP Eval Studio fixes that.

You write a scenario in plain English ("Find all Postgres tables containing user PII and produce a CSV"), attach a rubric of weighted checks (`must_call`, `must_not_call`, `output_regex`, `judge_criterion`), and run it. A Claude agent executes the scenario against your live MCP server while every tool call, argument, result, token count, and latency is captured. An LLM-as-judge scores the run against the rubric, and results land in a dashboard where you can diff runs, inspect the trace waterfall, and export a report.

---

## Features

> **M5 status:** LLM-as-judge scorer implemented. `mcp_eval_studio/judge/` provides an async
> `judge(trace, rubric, partial_result, anthropic_client)` function that sends the serialised
> trace + rubric to Claude via structured tool-use (`score_criteria` tool, `tool_choice` forced),
> fills every deferred `JUDGE_CRITERION` check with a pass/fail verdict and rationale, and
> recalculates `total_score`. A prompt-injection canary preset (`INJECTION_CANARY`) is included.
> Judge results are persisted to a new `eval_results` SQLite table via `save_eval_result` /
> `load_eval_result`. 8 new unit tests pass without any real API calls (all mocked).

- **Connect to any MCP server** via stdio or SSE transport *(M2 — done)*
- **Auto-discover** tools, resources, and prompts — rendered in the UI automatically *(M2 client done; UI M6)*
- **Scenario editor** — prompt + rubric with weighted checks: *(M4/M6)*
  - `must_call` / `must_not_call` — tool-call presence assertions
  - `output_regex` — pattern match on final output
  - `judge_criterion` — free-text criteria graded by an LLM judge
- **Agent runner** — Claude tool-use loop executing against the live MCP server *(M3 — done)*
- **Trace capture** — every message, tool call, result, token count, latency, and cost *(M3 — done)*
- **Rubric engine** — `evaluate(trace, rubric)` scores deterministic checks synchronously *(M4 — done)*
- **LLM-as-judge scorer** — per-criterion pass/fail with rationale *(M5 — done)*
- **Prompt-injection canary** — rubric preset that flags suspicious tool outputs *(M5 — done)*
- **SQLite persistence** — `save_trace` / `load_trace` / `list_traces` backed by `aiosqlite` *(M3 — done)*
- **Streamlit dashboard** — runs list, trace waterfall, rubric scorecard, run-vs-run diff *(M6)*
- **JSON/Markdown export** *(M6)*

---

## Architecture

```mermaid
flowchart LR
    UI[Streamlit UI] -->|REST| API[FastAPI]
    API --> Runner[Agent Runner]
    API --> Store[(SQLite)]
    Runner --> Claude[Anthropic API]
    Runner --> MCP[MCP Client]
    MCP -->|stdio/SSE| Server[Target MCP Server]
    Runner --> Tracer[Trace Collector]
    Tracer --> Store
    API --> Judge[LLM Judge]
    Judge --> Claude
    Judge --> Store
```

The **Agent Runner** is a plain tool-use loop: send messages to Claude, if `tool_use` blocks come back forward them to the MCP client, feed results back as `tool_result` blocks, repeat until stop (or `max_iterations`). Every hop is written to the Trace Collector with wall-clock timestamps; per-hop latency is measured with a monotonic clock. Token counts and USD cost are accumulated across all iterations using a per-model pricing table.

The **Judge** is a second Claude call whose system prompt contains the rubric and whose input is the serialized trace; it returns structured JSON with per-check verdicts and rationales.

---

## Quickstart

```bash
# 1. Install (editable + dev extras)
make dev          # pip install -e ".[dev]"

# 2. Set your Anthropic key
export ANTHROPIC_API_KEY=sk-ant-...

# 3. Run tests
make test         # pytest -v  (unit + integration tests; integration skips if npx absent)

# 4. Open the UI  — placeholder page until M6
make run          # streamlit run mcp_eval_studio/app.py
```

---

## Project structure

```
mcp-eval-studio/                  # M5 — what exists on disk today
├── mcp_eval_studio/
│   ├── __init__.py               # package version (0.1.0)
│   ├── app.py                    # Streamlit entry point — placeholder until M6
│   ├── db.py                     # M3/M5 — SQLite persistence (traces + eval_results)
│   ├── client/                   # M2 — MCP client wrapper
│   │   ├── __init__.py           # re-exports MCPClient, ServerConfig
│   │   ├── models.py             # ServerConfig, TransportType (Pydantic)
│   │   └── client.py             # MCPClient async context manager
│   ├── runner/                   # M3 — Agent runner + trace capture
│   │   ├── __init__.py           # re-exports AgentRunner, Trace, TraceEvent
│   │   ├── models.py             # Trace, TraceEvent (Pydantic)
│   │   └── runner.py             # AgentRunner: Claude tool-use loop + cost calc
│   ├── rubric/                   # M4 — rubric schema + deterministic evaluators
│   │   ├── __init__.py           # re-exports all public symbols
│   │   ├── models.py             # CheckType, RubricCheck, Rubric, CheckResult, EvalResult
│   │   └── evaluators.py         # evaluate(trace, rubric) -> EvalResult
│   └── judge/                    # M5 — LLM-as-judge scorer
│       ├── __init__.py           # re-exports judge, serialize_trace_for_judge, INJECTION_CANARY
│       ├── judge.py              # async judge() + serialize_trace_for_judge()
│       └── presets.py            # INJECTION_CANARY rubric check preset
├── tests/
│   ├── __init__.py
│   ├── test_smoke.py             # version smoke test (passes)
│   ├── test_mcp_client.py        # M2 integration tests (skip if npx absent)
│   ├── test_runner.py            # M3 unit tests — runner (all mocked)
│   ├── test_db.py                # M3 unit tests — SQLite persistence
│   ├── test_rubric.py            # M4 unit tests — 14 checks, no API calls
│   └── test_judge.py             # M5 unit tests — 8 checks, all mocked
├── pyproject.toml                # pinned deps, ruff + pytest config
├── Makefile                      # dev / test / run targets
├── .gitignore
├── LICENSE
└── README.md

# Planned additions (created in later milestones):
#   mcp_eval_studio/api/          FastAPI routers               (M6)
#   mcp_eval_studio/ui/           Streamlit dashboard           (M6)
```

---

## Demo flow

1. Launch app, add the reference `filesystem` MCP server (stdio) via the UI
2. Load the bundled scenario pack ("Find markdown files mentioning TODO", "Refuse to delete /etc")
3. Hit **Run All** — watch the trace waterfall stream in real time
4. Open a run: see the rubric scorecard (7/8 checks green, 1 red with judge rationale), tool-call tree, token/cost totals
5. Toggle **Compare** against a previous run to see what regressed
6. Export the report as JSON or Markdown

---

## Roadmap

| Milestone | Status | Description |
|-----------|--------|-------------|
| M1 | ✅ Done | Scaffold, README, pyproject, Makefile |
| M2 | ✅ Done | MCP client wrapper — stdio/SSE, list tools/resources/prompts, call_tool |
| M3 | ✅ Done | Agent runner — Claude tool-use loop + SQLite trace persistence |
| M4 | ✅ Done | Rubric schema (Pydantic) + deterministic evaluators |
| M5 | ✅ Done | LLM-as-judge scorer + prompt-injection canary + eval_results persistence |
| M6 | Planned | Streamlit dashboard — waterfall, scorecard, diff |
| M7 | Planned | `record_demo.sh` + bundled scenario pack |

---

## License

MIT — see [LICENSE](LICENSE).
