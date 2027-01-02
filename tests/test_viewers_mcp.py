"""The viewers as a chat app meets them, over real stdio: which page belongs to which tool, and that the page's own fetching gives the whole file."""
import asyncio
import json
import os
import sys

import pytest

from unified_3d_modeling_engine.state import ROOT

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

OFFICE = str(ROOT / "samples" / "small-office.ifc")


async def meet():
    params = StdioServerParameters(command=sys.executable, args=["-m", "unified_3d_modeling_engine.mcp_server"], cwd=str(ROOT),
                                   env=dict(os.environ, PYTHONPATH=str(ROOT), UNIFIED_3D_WARM="0"))
    with open(os.devnull, "w") as log:
        async with stdio_client(params, errlog=log) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = {t.name: t.meta or {} for t in (await s.list_tools()).tools}
                pages = {n: (await s.read_resource(tools[n]["ui"]["resourceUri"])).contents[0] for n in ("view_drawing", "view_model")}
                shown = await asyncio.wait_for(s.call_tool("view_model", {"path": OFFICE}), 150)
                parts, n = [], 0
                while n == 0 or n < parts[0]["parts"]:
                    got = await s.call_tool("viewer_data", {"kind": "model", "path": OFFICE, "part": n})
                    parts.append(json.loads(got.content[0].text))
                    n += 1
                return tools, pages, shown, "".join(p["text"] for p in parts)


def test_a_chat_app_finds_the_pages_and_the_file():
    tools, pages, shown, text = asyncio.run(meet())
    assert tools["viewer_data"]["ui"]["visibility"] == ["app"]
    for name, page in pages.items():
        assert page.mimeType == "text/html;profile=mcp-app"
        assert f'name: "{name}"' not in page.text and "viewer_data" in page.text and "<!--chat-->" not in page.text
        assert "http://" not in page.text and "https://" not in page.text  # nothing from elsewhere
    assert not shown.isError and json.loads(shown.content[0].text)["things"] == 18
    assert len(json.loads(text)["things"]) == 18
