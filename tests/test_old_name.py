"""The project was called Blender MCP until 2026-12-30: what was set up or made under that name goes on working."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(*args, **env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_MCP_", "UNIFIED_3D_"))}
    return subprocess.run([sys.executable, *args], cwd=ROOT, env={**clean, "PYTHONPATH": str(ROOT), **env}, capture_output=True, text=True, encoding="utf-8", timeout=60)


def test_the_old_module_name_still_starts_the_command_line():
    p = _run("-m", "blender_mcp", "check", "jobs/examples/demo-bearing-housing-r1.json")
    assert p.returncode == 0 and json.loads(p.stdout)["problems"] == []


def test_the_old_module_name_still_starts_the_server():
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    p = subprocess.Popen([sys.executable, "-m", "blender_mcp.mcp_server"], cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT), "UNIFIED_3D_WARM": "0"},
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        p.stdin.write(json.dumps(hello) + "\n")
        p.stdin.flush()
        assert json.loads(p.stdout.readline())["result"]["serverInfo"]["name"] == "unified-3d-modeling-engine"
    finally:
        p.kill()
        p.wait()


@pytest.mark.parametrize("env, want", [({"BLENDER_MCP_WARM": "0"}, "0"), ({"BLENDER_MCP_WARM": "0", "UNIFIED_3D_WARM": "2"}, "2"), ({}, "None")])
def test_settings_under_the_old_name_count_unless_the_new_one_is_set(env, want):
    p = _run("-c", "import unified_3d_modeling_engine, os; print(os.environ.get('UNIFIED_3D_WARM'))", **env)
    assert p.stdout.strip() == want, p.stderr
