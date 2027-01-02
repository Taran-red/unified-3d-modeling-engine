"""The modes over the protocol: a client that can ask its user, one that can't, and a server that only reads. The job is a flow diagram, which needs no Blender."""
import asyncio
import json
import os
import shutil
import sys

import pytest

from unified_3d_modeling_engine.state import ROOT, RUNS

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters, types  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

JOB = {**json.loads((ROOT / "jobs/examples/demo-distillation-flow-r1.json").read_text(encoding="utf-8")), "job_id": "t-consent-stdio"}


@pytest.fixture(autouse=True)
def clean():
    def away():
        shutil.rmtree(RUNS / "t-consent-stdio", ignore_errors=True)
        for f in (RUNS / ".approvals").glob("t-consent-stdio*"):
            f.unlink()
    away()
    yield
    away()


def talk(mode, answers, jobs):
    """(results, questions): run_job for every job, with the user's answers in turn; None for a client that can't ask."""
    asked, left = [], list(answers or [])

    async def ask(context, params):
        asked.append(params.message)
        action, yes = left.pop(0)
        return types.ElicitResult(action=action, content={"build_it": yes} if action == "accept" else None)

    async def go():
        env = dict(os.environ, PYTHONPATH=str(ROOT), UNIFIED_3D_WARM="0", UNIFIED_3D_MODE=mode)
        params = StdioServerParameters(command=sys.executable, args=["-m", "unified_3d_modeling_engine.mcp_server"], cwd=str(ROOT), env=env)
        with open(os.devnull, "w") as errlog:
            async with stdio_client(params, errlog=errlog) as (r, w), ClientSession(r, w, elicitation_callback=ask if answers is not None else None) as s:
                await s.initialize()
                tools = {t.name: t for t in (await s.list_tools()).tools}
                assert set(tools["run_job"].inputSchema["properties"]) == {"job", "job_path", "include_preview"}
                return [json.loads((await asyncio.wait_for(s.call_tool("run_job", {"job": j, "include_preview": False}), 100)).content[0].text) for j in jobs]
    return asyncio.run(go()), asked


def test_the_user_is_asked_and_only_a_yes_builds():
    out, asked = talk("approve", [("decline", None), ("accept", False), ("accept", True)], [JOB, JOB, JOB, JOB])
    assert [o["status"] for o in out] == ["declined", "declined", "verified", "verified"], out
    assert len(asked) == 3 and "t-consent-stdio" in asked[0]  # the last is the finished job from the cache


def test_a_client_that_cannot_ask_is_told_how():
    out, _ = talk("approve", None, [JOB])
    assert out[0]["status"] == "waiting_for_approval" and not (RUNS / "t-consent-stdio").exists()


def test_a_server_that_only_reads():
    out, asked = talk("read_only", [], [JOB])
    assert out[0]["status"] == "refused" and not asked and not (RUNS / "t-consent-stdio").exists()
