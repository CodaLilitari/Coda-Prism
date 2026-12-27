"""Run an actual stdio child with the official SDK client."""

import asyncio
import base64
import os
import sys

import pytest
from PIL import Image

from prism.operations import COMMANDS

mcp = pytest.importorskip("mcp")


async def drive(root):
    exe = os.environ.get("PRISM_TEST_EXE")
    params = mcp.StdioServerParameters(
        command=exe or sys.executable, args=["mcp"] if exe else ["-m", "prism", "mcp"]
    )
    src = str(root / "example.png")
    out = str(root / "example.mat")
    Image.new("RGB", (8, 8), "teal").save(src)
    async with mcp.Client(params, read_timeout_seconds=30) as client:
        catalog = await client.list_tools()
        assert {t.name for t in catalog.tools} == {"prism_" + n for n in COMMANDS} | {
            "prism_view"
        }
        r = await client.call_tool("prism_convert", {"sources": [src], "output": out})
        assert not r.is_error, r.content
        r = await client.call_tool("prism_inspect", {"source": out})
        assert not r.is_error and r.structured_content["lossless"]
        image = await client.call_tool("prism_view", {"source": out})
        assert image.content[0].type == "image", image.content
        assert base64.b64decode(image.content[0].data).startswith(b"\x89PNG")
        cmp_path = str(root / "lamp.cmp")
        made = await client.call_tool(
            "prism_make_palette", {"source": src, "output": cmp_path}
        )
        assert not made.is_error, made.content
        trace = await client.call_tool("prism_ramp", {"source": cmp_path, "index": 255})
        assert not trace.is_error and len(trace.structured_content["rgb"]) == 64
        bad = await client.call_tool("prism_convert", {"sources": [src], "output": out})
        assert bad.is_error
        print("Verified", len(catalog.tools), "tools via stdio")


def test_client(tmp_path):
    asyncio.run(asyncio.wait_for(drive(tmp_path), timeout=65))
