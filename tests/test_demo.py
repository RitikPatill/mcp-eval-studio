"""Smoke tests for M8 demo artefacts — no network, no API key required."""

import os
import sys
from pathlib import Path

import pytest
import yaml


def test_record_demo_sh_exists():
    p = Path("record_demo.sh")
    assert p.exists(), "record_demo.sh is missing"


@pytest.mark.skipif(sys.platform == "win32", reason="executable bit not meaningful on Windows")
def test_record_demo_sh_is_executable():
    assert os.access("record_demo.sh", os.X_OK), "record_demo.sh is not executable (run chmod +x)"


def test_docs_placeholder_files_exist():
    assert Path("docs/screenshot.png").exists(), "docs/screenshot.png placeholder is missing"
    assert Path("docs/demo.gif").exists(), "docs/demo.gif placeholder is missing"


def test_starter_pack_server_args():
    pack = yaml.safe_load(Path("scenarios/starter_pack.yaml").read_text())
    args = pack["server"]["args"]
    assert "/tmp/mcp-demo" in args, (
        f"starter_pack.yaml server args should contain '/tmp/mcp-demo', got: {args}"
    )


def test_injection_canary_scenario_exists():
    pack = yaml.safe_load(Path("scenarios/starter_pack.yaml").read_text())
    names = [s["name"] for s in pack.get("scenarios", [])]
    assert "injection-canary" in names, (
        f"'injection-canary' scenario not found in starter_pack.yaml; found: {names}"
    )
