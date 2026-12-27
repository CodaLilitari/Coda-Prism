"""Operation tests use small original inputs and inspect bytes, not just exit status."""

import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops
from prism.core import PROFILES, Options, encode


@pytest.fixture
def files(tmp_path):
    im = Image.new("RGBA", (32, 16), (25, 80, 230, 255))
    im.putpixel((4, 3), (255, 0, 255, 0))
    src = str(tmp_path / "panel.png")
    im.save(src)
    pal = str(tmp_path / "panel.cmp")
    ops.make_palette(src, pal, 1)
    return src, pal, str(tmp_path / "panel.mat")


@pytest.mark.parametrize(
    "alias,target,fmt",
    [
        ("jkdf2", "jk", "rgb5551"),
        ("DroidWorks", "droid", "indexed"),
        ("ijim", "indy", "rgba5551"),
        ("OpenJedaii", "fork", "rgb5551"),
        ("openjkdf2-mots-fixes", "fork", "rgb5551"),
    ],
)
def test_red_project_profile(alias, target, fmt, files, capsys):
    from prism.cli import main, respond

    src, pal, out = files
    assert alias.lower() not in PROFILES
    expected = ops.convert(
        [src], out, profile=target, format=fmt, palette=pal, dry_run=True
    )
    assert (
        main(
            ["convert", src, out, "--profile", alias, "--format", fmt, "--palette", pal]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["sha256"] == expected["sha256"]
    assert ops.inspect(out, alias)["check"] == ops.inspect(out, target)["check"]
    audit = respond(
        {"op": "audit", "args": {"source": str(Path(out).parent), "profile": alias}}
    )
    assert audit["ok"] and audit["result"]["passed"] == 1
    assert audit["result"]["profile"] == target


@pytest.mark.parametrize("target", PROFILES)
def test_profile(target, files):
    src, pal, out = files
    cfg = PROFILES[target]
    fmt = "indexed" if "indexed" in cfg.formats else cfg.formats[-1]
    args = {"profile": target, "format": fmt, "palette": pal}
    plan = ops.convert([src, src], out, **args, dry_run=True)
    assert not Path(out).exists()
    actual = ops.convert([src, src], out, **args)
    assert actual["sha256"] == plan["sha256"]
    assert ops.inspect(out, target)["check"]["ok"]
    doc = codec.read_mat(out)
    assert len(doc.cels) == 2
    assert len(doc.textures[0].levels) == min(
        cfg.levels, 6 if target in ("fork", "openjk", "custom") else 5
    )
    assert doc.image(palette=codec.read_cmp(pal)).getpixel((4, 3))[3] == 0
    if target == "indy":
        assert doc.color_info[0] == 2 and not doc.textures[0].transparent
    if target == "grim":
        from prism.core import check

        assert doc.kind == 2
        cmp = codec.read_cmp(pal)
        im = Image.new("RGB", (8, 8), "red")
        embedded = codec.build_mat([im], "indexed", palette=cmp, embedded=True)
        assert check(embedded, "grim")["ok"]
        single = codec.build_mat([im], "indexed", palette=cmp, mips=3)
        assert check(single, "grim")["ok"]
        chain = codec.build_mat([im, im], "indexed", palette=cmp, mips=3)
        assert not check(chain, "grim")["ok"]
    with pytest.raises(FileExistsError):
        ops.convert([src], out, **args)


def test_indexed_folder(files, tmp_path):
    src, pal, out = files
    ops.convert([src], out, palette=pal, format="indexed")
    folder = tmp_path / "edit"
    ops.unpack(out, str(folder), pal)
    assert ops.rebuild(str(folder), str(tmp_path / "copy.mat"))["byte_exact"]
    png = folder / "texture-000-mip-02.png"
    with Image.open(png) as f:
        im = f.copy()
    assert im.mode == "P"
    im.putpixel((0, 0), 34)
    im.save(png)
    updated = tmp_path / "new.mat"
    assert ops.rebuild(str(folder), str(updated))["edited"] == [png.name]
    doc = codec.read_mat(updated)
    assert doc.textures[0].levels[2][0] == 34
    assert doc.textures[0].levels[:2] == codec.read_mat(out).textures[0].levels[:2]


def test_truecolor_edit(files, tmp_path):
    src, _, out = files
    ops.convert([src], out, format="rgba1555")
    folder = tmp_path / "edit"
    ops.unpack(out, str(folder))
    im = Image.new("RGBA", (32, 16), "green")
    im.save(folder / "texture-000-mip-00.png")
    new = tmp_path / "new.mat"
    ops.rebuild(str(folder), str(new))
    assert codec.read_mat(new).image().getpixel((0, 0))[1] >= 125


def test_limits():
    im = Image.new("RGBA", (10, 6))
    with pytest.raises(ValueError):
        encode([im], Options())
    mat = encode([im], Options(resize="pad"))[0]
    assert mat.image().size == (16, 8)
    with pytest.raises(ValueError):
        encode([im], Options(mips=5, resize="nearest"))
    with pytest.raises(ValueError):
        encode([im], Options(format="rgba32"))


def test_maps_and_pack(files, tmp_path):
    src, _, out = files
    ops.convert([src], out)
    dest = tmp_path / "hd"
    ops.overrides(out, str(dest), albedo=src, emissive=src, displacement=src)
    folder = dest / "jkgm/materials/Prism"
    m = json.loads((folder / "metadata.json").read_text())["materials"][0]
    assert m["replaces"] == [{"name": "mat/panel.mat", "cel": 0}]
    raw = struct.pack("<II", 32, 16) + codec.read_mat(out).textures[0].levels[0]
    assert m["replaces_signatures"] == [
        hashlib.md5(raw, usedforsecurity=False).hexdigest()
    ]
    for k in ("albedo", "emissive", "displacement"):
        assert (folder / m[k + "_map"]).exists()
    gob = str(tmp_path / "mod.gob")
    ops.pack(gob, {"mat/panel.mat": out})
    assert ops.audit(gob)["passed"] == 1
    assert ops.browse(gob)["total"] == 1
    assert ops.inspect(gob + "::mat/panel.mat")["lossless"]


def test_index_signature():
    p = codec.Palette(tuple((128, 96, 8) for _ in range(256)))
    raw = codec.Texture(2, 1, (b"\x00\x01",), True)
    a = ops._signature(raw, 8, p)
    assert (
        a
        == hashlib.md5(
            struct.pack("<IIHH", 2, 1, 0xB10, 0xB10), usedforsecurity=False
        ).hexdigest()
    )


def test_batch_failure_is_atomic(files, tmp_path):
    src, _pal, out = files
    dest = tmp_path / "batch"
    with pytest.raises(ValueError):
        ops.batch([src, src], str(dest))
    assert not dest.exists()
    ops.batch([src], str(dest))
    assert (dest / "panel.mat").exists()
    assert (dest / "receipt.json").exists()
    ops.solid([2, 6], out)
    assert ops.inspect(out)["texture_count"] == 0


def test_cli_and_control(files, tmp_path):
    src, _pal, out = files
    run = [sys.executable, "-m", "prism"]
    cmd = subprocess.run(
        run + ["convert", src, out, "--format", "rgba1555"],
        capture_output=True,
        timeout=25,
        check=True,
    )
    sha = json.loads(cmd.stdout)["sha256"]
    req = json.dumps({"id": 3, "op": "inspect", "args": {"source": out}})
    p = subprocess.run(
        run + ["--json-control"],
        input="garbage\n" + req + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=25,
    )
    fail, ok = map(json.loads, p.stdout.splitlines())
    assert not fail["ok"] and ok["id"] == 3 and ok["result"]["sha256"] == sha
    for suffix in ("png", "bmp", "tga", "webp", "jpg"):
        ops.preview(out, str(tmp_path / ("shot." + suffix)), tile=2)
        with Image.open(tmp_path / ("shot." + suffix)) as im:
            assert im.size == (64, 32)
            if suffix == "bmp":
                assert im.convert("RGBA").getpixel((4, 3))[3] == 0


def test_proof_and_palette(files, tmp_path):
    src, pal, out = files
    im = Image.new("RGBA", (32, 16), (220, 20, 20, 255))
    alt = tmp_path / "other.png"
    im.save(alt)
    ops.convert([src, str(alt)], out)
    for ext in ("gif", "webp", "png"):
        path = tmp_path / ("proof." + ext)
        ops.proof(out, str(path))
        with Image.open(path) as proof:
            if ext == "png":
                assert proof.size == (64, 16)
            else:
                assert proof.n_frames == 2
    path = tmp_path / "out.pal"
    ops.palette(pal, str(path))
    assert ops.palette_for(str(path)).colors == codec.read_cmp(pal).colors
    ops.palette(pal, str(tmp_path / "swatches.png"), light=0)


def test_changed_palette_blocked(files, tmp_path):
    src, pal, out = files
    ops.convert([src], out, palette=pal, format="indexed")
    folder = tmp_path / "edit"
    ops.unpack(out, str(folder), pal)
    png = folder / "texture-000-mip-00.png"
    with Image.open(png) as data:
        edited = data.copy()
    edited.putpalette(bytes([255] * 768))
    edited.save(png)
    with pytest.raises(ValueError, match="palette"):
        ops.rebuild(str(folder), str(tmp_path / "out.mat"))
