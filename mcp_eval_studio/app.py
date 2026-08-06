"""Streamlit dashboard for MCP Eval Studio."""
from __future__ import annotations

import json
import os
from typing import Any

import pandas as pd
import requests
import streamlit as st

API_BASE = os.getenv("API_BASE_URL", "http://localhost:8000")


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def api_get(path: str) -> Any:
    try:
        r = requests.get(f"{API_BASE}{path}", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        st.error(f"API error: {exc}")
        return None


def api_post(path: str, payload: dict) -> Any:
    try:
        r = requests.post(f"{API_BASE}{path}", json=payload, timeout=120)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        st.error(f"API error: {exc}")
        return None


def api_delete(path: str) -> bool:
    try:
        r = requests.delete(f"{API_BASE}{path}", timeout=30)
        r.raise_for_status()
        return True
    except Exception as exc:
        st.error(f"API error: {exc}")
        return False


# ---------------------------------------------------------------------------
# Page: Servers
# ---------------------------------------------------------------------------

CHECK_TYPES = [
    "must_call",
    "must_not_call",
    "output_regex",
    "output_contains",
    "max_tool_calls",
    "judge_criterion",
]


def page_servers():
    st.header("MCP Servers")

    with st.expander("Add New Server", expanded=False):
        with st.form("add_server"):
            name = st.text_input("Name", placeholder="my-filesystem-server")
            transport = st.selectbox("Transport", ["stdio", "sse"])
            command = st.text_input("Command (stdio)", placeholder="npx")
            args_raw = st.text_input(
                "Args (comma-separated)",
                placeholder="-y, @modelcontextprotocol/server-filesystem, /tmp",
            )
            env_raw = st.text_area("Env vars (KEY=VALUE per line)", placeholder="PATH=/usr/bin")
            url = st.text_input("URL (SSE only)", placeholder="http://localhost:3001/sse")
            submitted = st.form_submit_button("Add Server")

        if submitted:
            payload: dict[str, Any] = {"name": name, "transport": transport}
            if transport == "stdio":
                payload["command"] = command
                payload["args"] = [a.strip() for a in args_raw.split(",") if a.strip()]
                env_dict: dict[str, str] = {}
                for line in env_raw.splitlines():
                    if "=" in line:
                        k, _, v = line.partition("=")
                        env_dict[k.strip()] = v.strip()
                if env_dict:
                    payload["env"] = env_dict
            else:
                payload["url"] = url
            result = api_post("/servers", payload)
            if result:
                st.success(f"Server '{name}' added.")
                st.rerun()

    servers = api_get("/servers") or []
    if servers:
        st.subheader("Registered Servers")
        for s in servers:
            col1, col2 = st.columns([4, 1])
            with col1:
                transport_label = s.get("transport", "")
                detail = s.get("command", "") or s.get("url", "")
                st.markdown(f"**{s['name']}** — `{transport_label}` — `{detail}`")
            with col2:
                if st.button("Delete", key=f"del_server_{s['name']}"):
                    if api_delete(f"/servers/{s['name']}"):
                        st.success(f"Deleted '{s['name']}'")
                        st.rerun()
    else:
        st.info("No servers registered yet.")


# ---------------------------------------------------------------------------
# Page: Scenarios
# ---------------------------------------------------------------------------


def page_scenarios():
    st.header("Scenarios")

    with st.expander("New Scenario", expanded=False):
        s_name = st.text_input("Scenario name", placeholder="Find markdown TODOs")
        s_prompt = st.text_area(
            "Prompt",
            placeholder="Find all markdown files mentioning TODO and list their paths.",
        )
        s_model = st.selectbox(
            "Model",
            ["claude-sonnet-4-6", "claude-opus-4-6", "claude-haiku-4-5-20251001"],
        )

        rubric_name = st.text_input("Rubric name", placeholder="My Rubric")

        st.markdown("**Rubric checks** — add rows below")
        default_df = pd.DataFrame([{
            "id": "check-1",
            "check_type": "must_call",
            "description": "",
            "weight": 1.0,
            "tool_name": "",
            "pattern": "",
            "substring": "",
            "max_calls": "",
            "criterion": "",
        }])

        checks_df = st.data_editor(
            default_df,
            num_rows="dynamic",
            use_container_width=True,
            column_config={
                "check_type": st.column_config.SelectboxColumn(
                    "check_type", options=CHECK_TYPES, required=True
                ),
                "weight": st.column_config.NumberColumn("weight", min_value=0.01, default=1.0),
            },
            key="rubric_editor",
        )

        if st.button("Save Scenario"):
            checks = []
            for _, row in checks_df.iterrows():
                check: dict[str, Any] = {
                    "id": str(row["id"]),
                    "check_type": row["check_type"],
                    "description": str(row.get("description", "")),
                    "weight": float(row.get("weight", 1.0)),
                }
                ct = row["check_type"]
                if ct in ("must_call", "must_not_call") and row.get("tool_name"):
                    check["tool_name"] = row["tool_name"]
                elif ct == "output_regex" and row.get("pattern"):
                    check["pattern"] = row["pattern"]
                elif ct == "output_contains" and row.get("substring"):
                    check["substring"] = row["substring"]
                elif ct == "max_tool_calls" and row.get("max_calls") not in ("", None):
                    check["max_calls"] = int(row["max_calls"])
                elif ct == "judge_criterion" and row.get("criterion"):
                    check["criterion"] = row["criterion"]
                checks.append(check)

            payload = {
                "name": s_name,
                "prompt": s_prompt,
                "model": s_model,
                "rubric": {
                    "name": rubric_name or s_name,
                    "checks": checks,
                },
            }
            result = api_post("/scenarios", payload)
            if result:
                st.success(f"Scenario '{s_name}' saved.")
                st.rerun()

    scenarios = api_get("/scenarios") or []
    if scenarios:
        st.subheader("Saved Scenarios")
        for sc in scenarios:
            col1, col2 = st.columns([4, 1])
            with col1:
                n_checks = len(sc.get("rubric", {}).get("checks", []))
                st.markdown(
                    f"**{sc['name']}** — model: `{sc['model']}` — {n_checks} check(s)"
                )
            with col2:
                if st.button("Delete", key=f"del_scenario_{sc['id']}"):
                    if api_delete(f"/scenarios/{sc['id']}"):
                        st.success(f"Deleted '{sc['name']}'")
                        st.rerun()
    else:
        st.info("No scenarios yet.")


# ---------------------------------------------------------------------------
# Page: Runs
# ---------------------------------------------------------------------------


def page_runs():
    st.header("Runs")

    scenarios = api_get("/scenarios") or []
    servers = api_get("/servers") or []

    with st.form("new_run"):
        st.subheader("New Run")
        if not scenarios:
            st.warning("No scenarios — create one first.")
        if not servers:
            st.warning("No servers — add one first.")

        scenario_options = {f"{s['name']} ({s['id'][:8]})": s["id"] for s in scenarios}
        server_options = [s["name"] for s in servers]

        selected_scenario_label = st.selectbox(
            "Scenario", list(scenario_options.keys()) or ["—"]
        )
        selected_server = st.selectbox("Server", server_options or ["—"])
        run_submitted = st.form_submit_button("Run")

    if run_submitted and scenarios and servers:
        scenario_id = scenario_options.get(selected_scenario_label, "")
        with st.spinner("Running agent... (this may take a while)"):
            result = api_post(
                "/runs",
                {"scenario_id": scenario_id, "server_name": selected_server},
            )
        if result:
            st.success(f"Run completed: `{result['trace_id']}`")
            st.session_state["selected_trace_id"] = result["trace_id"]
            st.rerun()

    runs = api_get("/runs") or []
    if runs:
        st.subheader("All Runs")
        df = pd.DataFrame(runs)[
            ["trace_id", "scenario_name", "server_name", "started_at", "stop_reason", "cost_usd"]
        ]
        event = st.dataframe(
            df,
            use_container_width=True,
            selection_mode="single-row",
            on_select="rerun",
            key="runs_table",
        )
        selected_rows = (
            event.selection.get("rows", []) if event and event.selection else []
        )
        if selected_rows:
            idx = selected_rows[0]
            st.session_state["selected_trace_id"] = runs[idx]["trace_id"]
            st.session_state["page"] = "Run Detail"
            st.rerun()
    else:
        st.info("No runs yet.")


# ---------------------------------------------------------------------------
# Page: Run Detail
# ---------------------------------------------------------------------------


def _badge(passed: bool | None) -> str:
    if passed is True:
        return "✅ PASS"
    if passed is False:
        return "❌ FAIL"
    return "⏳ DEFERRED"


def page_run_detail():
    st.header("Run Detail")

    trace_id = st.session_state.get("selected_trace_id", "")
    trace_id = st.text_input("Trace ID", value=trace_id)
    if not trace_id:
        st.info("Select a run from the Runs page or enter a trace ID above.")
        return

    trace = api_get(f"/runs/{trace_id}")
    if trace is None:
        return

    sc = trace.get("server_config", {})
    st.subheader("Summary")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Model", trace.get("model", ""))
    col2.metric("Server", sc.get("name", ""))
    col3.metric(
        "Tokens in/out",
        f"{trace.get('input_tokens', 0)}/{trace.get('output_tokens', 0)}",
    )
    col4.metric("Cost", f"${trace.get('cost_usd', 0):.4f}")
    st.caption(
        f"Started: {trace.get('started_at', '')} | "
        f"Finished: {trace.get('finished_at', '')} | "
        f"Stop: {trace.get('stop_reason', '')}"
    )

    # Rubric scorecard
    st.subheader("Rubric Scorecard")
    eval_result = api_get(f"/runs/{trace_id}/eval")

    scenario_id = sc.get("_scenario_id", "")
    scenario_rubric = None
    if scenario_id:
        all_scenarios = api_get("/scenarios") or []
        for s in all_scenarios:
            if s["id"] == scenario_id:
                scenario_rubric = s.get("rubric")
                break

    if eval_result:
        total = eval_result.get("total_score", 0)
        max_s = eval_result.get("max_score", 0)
        st.markdown(f"**Score: {total:.1f} / {max_s:.1f}**")
        for cr in eval_result.get("check_results", []):
            passed = cr.get("passed")
            label = _badge(passed)
            with st.expander(f"{label} — {cr.get('check_id')} ({cr.get('check_type')})"):
                st.write(cr.get("rationale", ""))
    else:
        st.info("No eval result yet.")
        if scenario_rubric and st.button("Run Eval"):
            with st.spinner("Running eval..."):
                api_post(f"/runs/{trace_id}/eval", {"rubric": scenario_rubric})
            st.rerun()

    # Export buttons
    trace_dict = api_get(f"/runs/{trace_id}")
    eval_dict = api_get(f"/runs/{trace_id}/eval") or {}
    if trace_dict:
        col_json, col_md = st.columns(2)

        export_json = json.dumps({"trace": trace_dict, "eval": eval_dict}, indent=2)
        col_json.download_button(
            "⬇ Export JSON",
            export_json,
            file_name=f"run_{trace_id[:8]}.json",
            mime="application/json",
        )

        from .report import render_markdown
        from .runner.models import Trace as TraceModel
        from .rubric.models import EvalResult as EvalResultModel

        md = render_markdown(
            TraceModel.model_validate(trace_dict),
            EvalResultModel.model_validate(eval_dict) if eval_dict else None,
            scenario_name=trace_dict.get("scenario_prompt", "")[:60],
        )
        col_md.download_button(
            "⬇ Export Markdown",
            md,
            file_name=f"run_{trace_id[:8]}.md",
            mime="text/markdown",
        )

    # Trace waterfall
    st.subheader("Trace Waterfall")
    events = sorted(trace.get("events", []), key=lambda e: e.get("ts_ms", 0))
    event_icons = {
        "message_start": "🔵",
        "tool_use": "🟠",
        "tool_result": "🟢",
        "message_end": "⚫",
    }
    for ev in events:
        etype = ev.get("event_type", "")
        icon = event_icons.get(etype, "⚪")
        lat = ev.get("latency_ms")
        lat_label = f" [{lat}ms]" if lat is not None else ""
        with st.expander(f"{icon} {etype}{lat_label}"):
            st.json(ev.get("data", {}))

    # Compare
    st.subheader("Compare with Another Run")
    all_runs = api_get("/runs") or []
    other_ids = [r["trace_id"] for r in all_runs if r["trace_id"] != trace_id]
    if other_ids:
        compare_id = st.selectbox("Select run to compare", ["—"] + other_ids)
        if compare_id and compare_id != "—":
            eval_a = api_get(f"/runs/{trace_id}/eval")
            eval_b = api_get(f"/runs/{compare_id}/eval")
            if eval_a and eval_b:
                col_a, col_b = st.columns(2)
                col_a.markdown(f"**{trace_id[:8]}...**")
                col_b.markdown(f"**{compare_id[:8]}...**")

                checks_a = {c["check_id"]: c for c in eval_a.get("check_results", [])}
                checks_b = {c["check_id"]: c for c in eval_b.get("check_results", [])}
                all_check_ids = sorted(set(checks_a) | set(checks_b))

                for cid in all_check_ids:
                    ca = checks_a.get(cid)
                    cb = checks_b.get(cid)
                    pa = ca["passed"] if ca else None
                    pb = cb["passed"] if cb else None
                    same = pa == pb
                    with col_a:
                        if pa is True:
                            st.success(f"{cid}: PASS")
                        elif pa is False:
                            st.error(f"{cid}: FAIL")
                        else:
                            st.warning(f"{cid}: DEFERRED")
                    with col_b:
                        if same:
                            if pb is True:
                                st.success(f"{cid}: PASS")
                            elif pb is False:
                                st.error(f"{cid}: FAIL")
                            else:
                                st.warning(f"{cid}: DEFERRED")
                        else:
                            if pb is True:
                                st.success(f"{cid}: PASS ⬆")
                            elif pb is False:
                                st.error(f"{cid}: FAIL ⬇")
                            else:
                                st.warning(f"{cid}: DEFERRED")
            else:
                st.info("Eval results not available for one or both runs.")
    else:
        st.info("No other runs to compare.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    st.set_page_config(page_title="MCP Eval Studio", layout="wide")

    pages = ["Servers", "Scenarios", "Runs", "Run Detail"]

    if "page" not in st.session_state:
        st.session_state["page"] = "Servers"

    current_page = st.session_state["page"]

    with st.sidebar:
        st.title("MCP Eval Studio")
        selected = st.radio(
            "Navigate",
            pages,
            index=pages.index(current_page) if current_page in pages else 0,
        )
        if selected != current_page:
            st.session_state["page"] = selected
            st.rerun()

    if current_page == "Servers":
        page_servers()
    elif current_page == "Scenarios":
        page_scenarios()
    elif current_page == "Runs":
        page_runs()
    elif current_page == "Run Detail":
        page_run_detail()


if __name__ == "__main__":
    main()
