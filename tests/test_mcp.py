"""Run an actual stdio child with the official SDK client."""

import asyncio
import base64
import hashlib
import os
import sys

import pytest
from PIL import Image
from test_disc import disc_bytes, level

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
            "prism_view",
            "prism_droid_view",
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

        async def call(op, **kwargs):
            r = await client.call_tool("prism_" + op, kwargs)
            assert not r.is_error, (op, r.content)
            return r.structured_content

        assert (await call("update_status"))["current"]
        for project, target in (
            ("ijim", "indy"),
            ("jkdf2", "jk"),
            ("droidworks", "droid"),
            ("openjedaii", "fork"),
        ):
            result = await call("inspect", source=out, profile=project)
            assert (
                result["check"]
                == (await call("inspect", source=out, profile=target))["check"]
            )
        assert (await call("inspect", source=out))["jk16_upload"]["totals"]["lost"] == 0
        mask = await client.call_tool(
            "prism_view", {"source": out, "channel": "jk16-alpha"}
        )
        assert mask.content[0].type == "image", mask.content
        parts = await call("droid_parts", source="sample:all", query="iris")
        assert parts["matches"] == 1
        painted = root / "paint"
        inputs = {"source": parts["parts"][0]["source"], "edits": {"246": 253}}
        paint = await call("droid_paint", output=str(painted), dry_run=True, **inputs)
        assert paint["changed_mask_pixels"] > 0 and not painted.exists()
        direct = await client.call_tool("prism_droid_view", {**inputs, "cel": 1})
        assert not direct.is_error and direct.content[0].type == "image"
        await call("droid_paint", output=str(painted), **inputs)
        assert (
            base64.b64decode(direct.content[0].data)
            == (painted / "painted/0001.png").read_bytes()
        )
        review = str(root / "review.gob")
        await call(
            "pack",
            output=review,
            members={
                k: str(painted / k)
                for k in (
                    "parts/mat/iris.mat",
                    "parts/mat/iriscolor.mat",
                    "misc/textures.cmp",
                )
            },
        )
        reopened = await client.call_tool(
            "prism_droid_view", {"source": review, "cel": 1}
        )
        assert (
            not reopened.is_error and reopened.content[0].data == direct.content[0].data
        )
        inventory = await call("droid_parts", source=review)
        request = await call(
            "droid_paint",
            source=inventory["parts"][0]["mask"],
            output=str(root / "next"),
            dry_run=True,
        )
        assert request["painted_sha256"] == paint["painted_sha256"]
        disc = root / "example.iso"
        opening = bytearray(level())
        opening[1220:1231] = b"00_cyn.cnd\0"
        disc.write_bytes(disc_bytes(b"ROOM.CND", bytes(opening)))
        room = str(disc) + "::RESOURCE/ROOM.CND"
        stats = await call("audit", source=str(disc), profile="indy")
        assert stats["passed"] == 2 and list(stats["cnd_aliases"].values()) == [[0, 2]]
        tiles = str(root / "tiles")
        await call("export_library", source=str(disc), output=tiles)
        restored = root / "copy.cnd"
        result = await call(
            "rebuild_library",
            source=tiles,
            archive=room,
            output=str(restored),
            profile="indy",
        )
        assert result["verified"] == 2 and restored.read_bytes() == opening
        assert result["openjedaii"]["arguments"] == {
            "level_sha256": hashlib.sha256(opening).hexdigest()
        }
        changed = await call(
            "patch_cnd",
            source=room,
            output=str(root / "changed.cnd"),
            members={"West_wall.mat": out},
            relayout=True,
        )
        assert changed["members"]["West_wall.mat"]["cnd_slots"] == [0, 2]
        final = (root / "changed.cnd").read_bytes()
        assert changed["openjedaii"] == {
            "tool": "indy_run",
            "arguments": {"level_sha256": hashlib.sha256(final).hexdigest()},
        }
        lagoon = bytearray(level())
        lagoon[1220:1231] = b"05_LAG.CND\0"
        src_level = root / "lagoon.cnd"
        src_level.write_bytes(lagoon)
        output = root / "play test.cnd"
        trial = await call(
            "patch_cnd",
            source=str(src_level),
            output=str(output),
            members={"West_wall.mat": out},
            relayout=True,
        )
        assert trial["openjedaii"] == {
            "tool": "indy_run",
            "arguments": {
                "level": "05_lag.cnd",
                "level_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            },
        }
        packed = str(root / "source.gob")
        patched = str(root / "patched.gob")
        await call("pack", output=packed, members={"mat/example.mat": out})
        replacement = str(painted / "parts/mat/iris.mat")
        plan = await call(
            "patch_library",
            source=packed,
            output=patched,
            members={"mat/example.mat": replacement},
            profile="jk",
            dry_run=True,
        )
        checked = await call(
            "patch_library",
            expected_plan=plan["plan_sha256"],
            source=packed,
            output=patched,
            members={"mat/example.mat": replacement},
            profile="jk",
        )
        assert checked["verified"] == 1 and checked["sha256"] == plan["planned_sha256"]
        assert (await call("inspect", source=patched + "::mat/example.mat"))[
            "cel_count"
        ] == 4
        duplicate = str(root / "repeat.mat")
        arranged = await call(
            "arrange", source=out, order=[0, 0], levels=2, output=duplicate
        )
        assert arranged["bindings"] == [0, 0] and arranged["written"]
        plane = str(root / "plane.bmp")
        assert (await call("export_mip", source=out, output=plane, mip=2))[
            "bmp_bits"
        ] == 16
        extended = await call(
            "replace_mip",
            source=duplicate,
            image=plane,
            output=str(root / "appended.mat"),
            append=True,
            detach=True,
        )
        assert extended["appended"] and extended["affected_cels"] == [0]
        planned = await call(
            "replace_mip",
            source=out,
            output=str(root / "new.mat"),
            image=plane,
            mip=2,
            dry_run=True,
        )
        assert planned["byte_exact"] and not (root / "new.mat").exists()
        kit = root / "exchange"
        transfer = await call("handoff", source=out, output=str(kit))
        assert (kit / "sith_exchange.py").is_file() and (
            kit / transfer["material"]
        ).is_file()
        pack = str(root / "HD")
        await call("overrides", source=out, output=pack, albedo=src)
        audit = await call(
            "jkgm_coverage",
            source=pack,
            base=out,
            targets=["OpenJedaii", "fork", "openjk"],
        )
        assert audit["ok"] and audit["targets"]["fork"]["totals"]["signature"] == 1
        stage = str(root / "mp")
        result = await call(
            "zone_bake", source=pack, members={"mat/example.mat": out}, output=stage
        )
        assert result["verified"] == 1 and not result["transferred"]
        archive = str(root / "mp" / result["archive"])
        assert (await call("find", source=archive, min_mips=3))["total"] == 1
        extracted = str(root / "project")
        await call("export_library", source=archive, output=extracted, style="mat16s")
        assert (
            await call(
                "rebuild_library", source=extracted, output=str(root / "copy.gob")
            )
        )["byte_exact"] == 1
        indexed = str(root / "indexed.mat")
        await call(
            "convert",
            sources=[src],
            output=indexed,
            palette=cmp_path,
            format="indexed",
            diffusion=True,
        )
        edited = str(root / "edited.cmp")
        changes = await call(
            "edit_palette",
            source=cmp_path,
            output=edited,
            edits={"91": "D64AEE"},
            light_edits={"2,91": 5},
            blend_percent=40,
        )
        assert changes["changed_indices"] == [91] and changes["blend_changed"]
        assert (await call("ramp", source=edited, index=91))["indices"][2] == 5
        assert (
            await call(
                "average_fill",
                source=indexed,
                palette=edited,
                output=str(root / "average.mat"),
                dry_run=True,
            )
        )["dry_run"]
        numbered = str(root / "numbered")
        await call(
            "unpack",
            source=indexed,
            palette=cmp_path,
            output=numbered,
            style="jkpaint24",
            cel=0,
        )
        assert (
            await call("rebuild", source=numbered, output=str(root / "rebuilt.mat"))
        )["byte_exact"]
        await call(
            "fit_palettes",
            source=indexed,
            source_palette=cmp_path,
            output=str(root / "fit"),
            palettes=[cmp_path],
        )
        assert (root / "fit" / "report.json").is_file()
        bad = await client.call_tool("prism_convert", {"sources": [src], "output": out})
        assert bad.is_error
        print("Verified", len(catalog.tools), "tools via stdio")


def test_client(tmp_path):
    asyncio.run(asyncio.wait_for(drive(tmp_path), timeout=65))
