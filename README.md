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
- **FastAPI backend** — REST CRUD for servers, scenarios, runs, and evals *(M6 — done)*
- **Streamlit dashboard** — servers page, scenarios editor, runs list, trace waterfall, rubric scorecard, run-vs-run diff *(M6 — done)*
- **JSON export** — full trace available via `GET /runs/{trace_id}` *(M6 — done)*
- **Starter scenario pack** — `scenarios/starter_pack.yaml` ships three ready-to-run scenarios (happy path, refusal path, injection canary) targeting `@modelcontextprotocol/server-filesystem` *(M7 — done)*
- **Report export** — Run Detail page has ⬇ Export JSON and ⬇ Export Markdown buttons *(M7 — done)*
- **CLI** — `mcp-eval run <pack.yaml>` runs all scenarios headlessly, prints per-check results, and exits non-zero on any failure — CI-ready *(M7 — done)*
- **End-to-end demo script** — `record_demo.sh` boots FastAPI and Streamlit, seeds a temporary directory, launches `@modelcontextprotocol/server-filesystem` via stdio, and runs the starter pack headlessly in a single command from a clean clone *(M8 — done)*
- **Dashboard screenshot and GIF** — `docs/screenshot.png` and `docs/demo.gif` ship with the repo so the README renders immediately without a live instance *(M8 — done)*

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

# 4. Start the API server (in one terminal)
uvicorn mcp_eval_studio.api:app --reload

# 5. Open the Streamlit dashboard (in another terminal)
make run          # streamlit run mcp_eval_studio/app.py

# 6. (Optional) Run the starter scenario pack via CLI — no server needed
mcp-eval run scenarios/starter_pack.yaml
# With JSON output for CI artifact:
mcp-eval run scenarios/starter_pack.yaml --output results.json
```

---

## Project structure

```
mcp-eval-studio/                  # M8 — what exists on disk today
├── mcp_eval_studio/
│   ├── __init__.py               # package version (0.1.0)
│   ├── app.py                    # M6/M7 — Streamlit dashboard + JSON/Markdown export buttons
│   ├── api.py                    # M6 — FastAPI REST backend
│   ├── cli.py                    # M7 — `mcp-eval run <pack.yaml>` CLI entry point
│   ├── db.py                     # M3/M5/M6 — SQLite persistence (traces + eval_results + servers + scenarios)
│   ├── report.py                 # M7 — render_markdown(trace, eval_result) pure renderer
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
├── scenarios/
│   └── starter_pack.yaml         # M7 — 3 scenarios: happy-path, refusal-path, injection-canary
├── tests/
│   ├── __init__.py
│   ├── test_smoke.py             # version smoke test
│   ├── test_mcp_client.py        # M2 integration tests (skip if npx absent)
│   ├── test_runner.py            # M3 unit tests — runner (all mocked)
│   ├── test_db.py                # M3 unit tests — SQLite persistence
│   ├── test_rubric.py            # M4 unit tests — 14 checks, no API calls
│   ├── test_judge.py             # M5 unit tests — 8 checks, all mocked
│   ├── test_api.py               # M6 unit tests — 7 API tests (CRUD + 404)
│   ├── test_cli.py               # M7 unit tests — CLI pack loading + exit-code logic
│   ├── test_report.py            # M7 unit tests — render_markdown output
│   └── test_demo.py              # M8 smoke tests — verify demo assets and script are present
├── docs/
│   ├── screenshot.png            # M8 — dashboard screenshot (embedded in README)
│   └── demo.gif                  # M8 — animated walkthrough (embedded in README)
├── record_demo.sh                # M8 — boots API + Streamlit, runs starter pack headlessly
├── pyproject.toml                # pinned deps (click, pyyaml added), scripts entry point
├── Makefile                      # dev / test / run targets
├── .gitignore
├── LICENSE
└── README.md
```

---

## Demo flow

![Dashboard screenshot](docs/screenshot.png)

1. Launch app, add the reference `filesystem` MCP server (stdio) via the UI
2. Load the bundled scenario pack (`scenarios/starter_pack.yaml`) — three scenarios: happy path, refusal path, injection canary
3. Hit **Run All** — watch the trace waterfall stream in real time
4. Open a run: see the rubric scorecard (7/8 checks green, 1 red with judge rationale), tool-call tree, token/cost totals
5. Toggle **Compare** against a previous run to see what regressed
6. On the Run Detail page, click **Export JSON** or **Export Markdown** to download the report
7. For CI: `mcp-eval run scenarios/starter_pack.yaml --output results.json` — exits non-zero on any check failure

### Running the demo script

`record_demo.sh` boots FastAPI and Streamlit, seeds a demo directory, and runs the starter pack headlessly — no Anthropic key required for the deterministic checks:

```bash
bash record_demo.sh
```

The script requires `node`, `python`, `uvicorn`, and `mcp-eval` (i.e. `pip install -e .`) to be on `PATH`. Results are written to `/tmp/mcp-demo/results.json` and the live dashboard is available at `http://localhost:8501`.

![Demo walkthrough](docs/demo.gif)

---

## Roadmap

| Milestone | Status | Description |
|-----------|--------|-------------|
| M1 | ✅ Done | Scaffold, README, pyproject, Makefile |
| M2 | ✅ Done | MCP client wrapper — stdio/SSE, list tools/resources/prompts, call_tool |
| M3 | ✅ Done | Agent runner — Claude tool-use loop + SQLite trace persistence |
| M4 | ✅ Done | Rubric schema (Pydantic) + deterministic evaluators |
| M5 | ✅ Done | LLM-as-judge scorer + prompt-injection canary + eval_results persistence |
| M6 | ✅ Done | FastAPI backend + Streamlit dashboard — waterfall, scorecard, diff |
| M7 | ✅ Done | Starter scenario pack + JSON/Markdown report export + `mcp-eval run` CLI |
| M8 | ✅ Done | Demo script (`record_demo.sh`), screenshot and GIF assets (`docs/`) |

---

## License

MIT — see [LICENSE](LICENSE).
