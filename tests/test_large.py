"""Pictures over 256 px: how many levels are stored, what they are drawn at, and what an edit leaves behind."""

import json
from contextlib import closing
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from prism import codec, mips
from prism import operations as ops
from prism.core import PROFILES, Options, check, encode

CAPPED = ("openjk", "fork", "jkzone")


def noise(width, height, seed=1):
    """A picture that does not repeat, with detail that survives a few reductions."""
    rng = np.random.default_rng(seed)
    small = rng.integers(
        0, 256, (max(1, height // 16), max(1, width // 16), 3), np.uint8
    )
    return Image.fromarray(small).resize((width, height), Image.Resampling.NEAREST)


def chain(picture, levels, repeat=False, fmt="rgb565", palette=None):
    """Store ordinary smaller levels, or ones that repeat the picture to keep its size."""
    width, height = picture.size
    raws = []
    for m in range(levels):
        w, h = width >> m, height >> m
        kx = (min(w, 256) << m) // min(width, 256) if repeat else 1
        ky = (min(h, 256) << m) // min(height, 256) if repeat else 1
        part = picture.resize((w // kx, h // ky), Image.Resampling.BOX)
        plane = codec.build_mat([part], fmt, palette=palette).textures[0].levels[0]
        depth = len(plane) // (part.width * part.height)
        a = np.frombuffer(plane, np.uint8).reshape(part.height, part.width, depth)
        raws.append(np.tile(a, (ky, kx, 1)).tobytes())
    doc = codec.build_mat([picture], fmt, palette=palette)
    doc = replace(doc, textures=(replace(doc.textures[0], levels=tuple(raws)),))
    doc.validate()
    return doc


def grays():
    return codec.Palette(tuple((i, i, i) for i in range(256)))


@pytest.mark.parametrize("target", CAPPED)
@pytest.mark.parametrize("size", [(512, 512), (256, 512), (1024, 256), (1024, 1024)])
def test_automatic_stores_one_level_over_256(target, size):
    mat, _, report = encode([noise(*size)], Options(profile=target))
    assert [len(t.levels) for t in mat.textures] == [1]
    assert report["ok"] and report["grows_with_distance"] == []
    assert not any("distance" in w for w in report["warnings"])


@pytest.mark.parametrize("target", CAPPED)
def test_automatic_keeps_the_chain_up_to_256(target):
    mat, _, report = encode([noise(256, 256)], Options(profile=target))
    assert len(mat.textures[0].levels) == min(PROFILES[target].levels, 9)
    assert not any("distance" in w for w in report["warnings"])
    # One count serves all cels, so a single large one decides.
    mat, _, _ = encode([noise(64, 64), noise(512, 512)], Options(profile=target))
    assert [len(t.levels) for t in mat.textures] == [1, 1]


@pytest.mark.parametrize("target,levels", [("mots", 4), ("custom", 10)])
def test_other_presets_are_unchanged(target, levels):
    mat, _, report = encode([noise(512, 512)], Options(profile=target))
    assert len(mat.textures[0].levels) == levels
    assert not any("distance" in w for w in report["warnings"])


@pytest.mark.parametrize("target", CAPPED)
def test_explicit_levels_warn(target):
    mat, _, report = encode([noise(512, 512)], Options(profile=target, mips=3))
    assert len(mat.textures[0].levels) == 3
    assert report["ok"]
    assert report["warnings"][0].startswith("Texture 0 grows with distance.")
    assert report["grows_with_distance"] == [0]


@pytest.mark.parametrize("size", [(512, 512), (1024, 1024), (512, 256), (256, 1024)])
@pytest.mark.parametrize("fmt", ["rgb565", "indexed"])
def test_repeated_levels_hold_their_size(size, fmt):
    pal = grays() if fmt == "indexed" else None
    plain = chain(noise(*size), 4, fmt=fmt, palette=pal)
    tiled = chain(noise(*size), 4, repeat=True, fmt=fmt, palette=pal)
    assert mips.grows(plain) == [0] and mips.grows(tiled) == []
    for name in CAPPED:
        assert any("distance" in w for w in check(plain, name)["warnings"])
        assert not any("distance" in w for w in check(tiled, name)["warnings"])
    # Reading the file changes nothing about it.
    assert mips.grows(codec.read_mat(tiled.to_bytes())) == []


def test_a_picture_that_repeats_itself():
    """Ordinary levels of a tiled picture repeat too. They still grow."""
    quarter = noise(256, 256)
    picture = Image.new("RGB", (512, 512))
    for x in (0, 256):
        for y in (0, 256):
            picture.paste(quarter, (x, y))
    assert mips.grows(chain(picture, 2)) == [0]
    assert mips.grows(chain(picture, 2, repeat=True)) == []


def test_one_different_texel_is_an_ordinary_level():
    tiled = chain(noise(512, 512), 2, repeat=True)
    tex = tiled.textures[0]
    raw = bytearray(tex.levels[1])
    raw[1000] ^= 1
    broken = replace(
        tiled, textures=(replace(tex, levels=(tex.levels[0], bytes(raw))),)
    )
    assert mips.grows(broken) == [0]


def test_even_colors_do_not_grow():
    flat = codec.build_mat([Image.new("RGB", (512, 512), "teal")], mips=4)
    assert mips.grows(flat) == []
    # Horizontal bands grow downward only.
    bands = noise(512, 512).resize((1, 512)).resize((512, 512))
    assert mips.grows(chain(bands, 2)) == [0]


def test_zone_names_growing_members(tmp_path):
    for name, size in (("wall", 512), ("small", 64)):
        path = tmp_path / f"{name}.mat"
        path.write_bytes(chain(noise(size, size), 2).to_bytes())
    report = ops.zone(
        [str(tmp_path / "wall.mat"), str(tmp_path / "small.mat")], str(tmp_path / "mod")
    )
    assert {m["name"]: m.get("grows_with_distance") for m in report["members"]} == {
        "mat/wall.mat": [0],
        "mat/small.mat": None,
    }


def test_only_levels_that_render_count():
    # Four levels stay in memory. The rest of a chain on disk is never drawn.
    tiled = chain(noise(1024, 1024), 4, repeat=True)
    tex = tiled.textures[0]
    longer = replace(tex, levels=(*tex.levels, bytes(64 * 64 * 2)))
    assert mips.grows(replace(tiled, textures=(longer,))) == []


def test_audit_names_growing_materials(tmp_path):
    (tmp_path / "wall.mat").write_bytes(chain(noise(512, 512), 3).to_bytes())
    (tmp_path / "floor.mat").write_bytes(chain(noise(512, 512), 3, True).to_bytes())
    (tmp_path / "small.mat").write_bytes(chain(noise(64, 64), 3).to_bytes())
    report = ops.audit(str(tmp_path), "fork")
    assert report["ok"] and report["passed"] == 3
    assert report["grows_with_distance"] == ["wall.mat"]
    assert "grows_with_distance" not in ops.audit(str(tmp_path), "custom")


def test_append_warns(tmp_path):
    base = tmp_path / "wall.mat"
    base.write_bytes(chain(noise(512, 512), 1).to_bytes())
    smaller = tmp_path / "half.png"
    noise(256, 256).save(smaller)
    out = str(tmp_path / "new.mat")
    report = ops.replace_mip(
        str(base), str(smaller), out, append=True, profile="fork", dry_run=True
    )
    assert report["appended"] and any("distance" in w for w in report["warnings"])


# Editing a workspace


def workspace(tmp_path, mat, palette=None):
    src = tmp_path / "source.mat"
    src.write_bytes(mat.to_bytes())
    folder = tmp_path / "edit"
    ops.unpack(str(src), str(folder), palette)
    return folder


def paint(folder, name, color):
    path = folder / name
    with Image.open(path) as im:
        size = im.size
    Image.new("RGBA", size, color).save(path)


def test_rebuild_reports_mips_left_behind(tmp_path):
    folder = workspace(tmp_path, chain(noise(64, 64), 4))
    out = str(tmp_path / "same.mat")
    assert ops.rebuild(str(folder), out)["byte_exact"]
    paint(folder, "texture-000-mip-00.png", "red")
    report = ops.rebuild(str(folder), str(tmp_path / "red.mat"))
    assert report["edited"] == ["texture-000-mip-00.png"]
    assert report["outdated_mips"] == [
        {"texture": 0, "repainted": [0], "kept": [1, 2, 3]}
    ]
    assert "mips 1–3" in report["warnings"][0]
    old, new = (codec.read_mat(tmp_path / n) for n in ("source.mat", "red.mat"))
    assert new.textures[0].levels[1:] == old.textures[0].levels[1:]
    # Repainting every level leaves nothing behind.
    for m in (1, 2, 3):
        paint(folder, f"texture-000-mip-{m:02}.png", "red")
    report = ops.rebuild(str(folder), str(tmp_path / "all.mat"))
    assert "outdated_mips" not in report and "warnings" not in report


def test_the_smallest_mip_alone_leaves_nothing_behind(tmp_path):
    folder = workspace(tmp_path, chain(noise(64, 64), 3))
    paint(folder, "texture-000-mip-02.png", "red")
    assert "outdated_mips" not in ops.rebuild(str(folder), str(tmp_path / "a.mat"))


def test_redraw_follows_the_repainted_mip(tmp_path):
    folder = workspace(tmp_path, chain(noise(64, 64), 4))
    picture = noise(64, 64, seed=7)
    picture.save(folder / "texture-000-mip-00.png")
    out = tmp_path / "new.mat"
    report = ops.rebuild(str(folder), str(out), redraw=True)
    assert report["redrawn_mips"] == [
        {"texture": 0, "repainted": [0], "kept": [1, 2, 3]}
    ]
    assert "outdated_mips" not in report and "warnings" not in report
    fresh = codec.build_mat([picture], "rgb565", mips=4).textures[0]
    made = codec.read_mat(out).textures[0]
    for m in range(4):
        a, b = (
            np.asarray(
                codec.Material(50, 2, codec._FORMATS["rgb565"], (codec.Cel(0),), (t,))
                .image(0, m)
                .convert("RGB"),
                int,
            )
            for t in (fresh, made)
        )
        assert np.abs(a - b).max() <= 8  # one RGB565 step


def test_redraw_keeps_a_hand_painted_mip(tmp_path):
    folder = workspace(tmp_path, chain(noise(64, 64), 4))
    paint(folder, "texture-000-mip-00.png", "red")
    paint(folder, "texture-000-mip-02.png", "blue")
    out = tmp_path / "new.mat"
    report = ops.rebuild(str(folder), str(out), redraw=True)
    assert report["redrawn_mips"] == [
        {"texture": 0, "repainted": [0, 2], "kept": [1, 3]}
    ]
    doc = codec.read_mat(out)
    colors = [doc.image(0, m).getpixel((0, 0))[:3] for m in range(4)]
    assert colors == [(255, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 255)]


@pytest.mark.parametrize("size", [(512, 512), (1024, 512)])
def test_redraw_repeats_the_picture_where_the_original_did(tmp_path, size):
    folder = workspace(tmp_path, chain(noise(*size), 3, repeat=True))
    noise(*size, seed=9).save(folder / "texture-000-mip-00.png")
    out = tmp_path / "new.mat"
    ops.rebuild(str(folder), str(out), redraw=True)
    made = codec.read_mat(out)
    assert mips.grows(made) == []
    assert not any("distance" in w for w in check(made, "fork")["warnings"])
    expected = chain(noise(*size, seed=9), 3, repeat=True)
    for m in range(3):
        a, b = (np.asarray(d.image(0, m).convert("RGB"), int) for d in (made, expected))
        assert np.abs(a - b).max() <= 8


def test_redraw_indexed_keeps_key_and_avoids_glow(tmp_path):
    # Index 255 has the color of 128, but stays bright in the dark.
    colors = [(i, i, i) for i in range(255)] + [(128, 128, 128)]
    rows = b"".join(
        bytes(n * light // 63 for n in range(255)) + b"\xff" for light in range(64)
    )
    pal = codec.Palette(tuple(colors), rows)
    cmp = tmp_path / "level.cmp"
    cmp.write_bytes(pal.to_bytes())
    art = Image.new("RGBA", (16, 16), (60, 60, 60, 255))
    for y in range(16):
        art.putpixel((0, y), (0, 0, 0, 0))
        art.putpixel((1, y), (0, 0, 0, 0))
    doc = codec.build_mat([art], "indexed", palette=pal, mips=3)
    assert doc.textures[0].transparent
    folder = workspace(tmp_path, doc, str(cmp))
    # A checkerboard of 127 and 129 averages to 128.
    with Image.open(folder / "texture-000-mip-00.png") as im:
        a = np.array(im)
        table, key = im.getpalette(), im.info["transparency"]
    a[:, 2:] = np.where(np.indices((16, 14)).sum(0) % 2, 127, 129)
    im = Image.fromarray(a, "P")
    im.putpalette(table)
    im.save(folder / "texture-000-mip-00.png", transparency=key)
    out = tmp_path / "new.mat"
    ops.rebuild(str(folder), str(out), redraw=True, palette=str(cmp))
    tex = codec.read_mat(out).textures[0]
    assert tex.transparent and tex.key == doc.textures[0].key
    level = np.frombuffer(tex.levels[1], np.uint8).reshape(8, 8)
    assert (level[:, 0] == tex.key).all() and (level[:, 1:] == 128).all()


def test_redraw_reduces_glow_apart_from_color(tmp_path):
    art = Image.new("RGB", (32, 32), (200, 100, 40))
    mask = Image.new("L", (32, 32), 0)
    a, m, out = (str(tmp_path / n) for n in ("art.png", "mask.png", "lamp.mat"))
    art.save(a)
    mask.save(m)
    ops.emissive(a, out, m, format="rgba4444low", mips=3)
    folder = tmp_path / "edit"
    ops.unpack(out, str(folder))
    dark = Image.new("RGBA", (32, 32), (120, 60, 240, 0))
    dark.save(folder / "texture-000-mip-00.png")
    new = tmp_path / "new.mat"
    ops.rebuild(str(folder), str(new), redraw=True)
    doc = codec.read_mat(new)
    # Alpha is glow here. Its zero must not blacken the color of smaller levels.
    base = doc.image(0, 0, light=None).getpixel((3, 3))
    assert doc.image(0, 1, light=None).getpixel((3, 3)) == base
    assert doc.image(0, 2, light=None).getpixel((3, 3)) == base


def test_redraw_without_edits_is_byte_exact(tmp_path):
    folder = workspace(tmp_path, chain(noise(512, 512), 3, repeat=True))
    out = tmp_path / "same.mat"
    report = ops.rebuild(str(folder), str(out), redraw=True)
    assert report["byte_exact"] and "redrawn_mips" not in report
    assert out.read_bytes() == (tmp_path / "source.mat").read_bytes()


@pytest.mark.parametrize("style", ["png", "jkpaint8", "jkpaint24", "mat16s", "mtm"])
def test_library_names_what_is_left_behind(tmp_path, style):
    from prism.library import export_library, rebuild_library

    src = tmp_path / "mats"
    src.mkdir()
    pal = grays()
    cmp = tmp_path / "gray.act"
    cmp.write_bytes(pal.rgb_bytes())
    for name, seed in (("wall", 1), ("floor", 2)):
        doc = chain(
            noise(64, 64, seed).convert("L").convert("RGB"),
            3,
            fmt="indexed",
            palette=pal,
        )
        (src / f"{name}.mat").write_bytes(doc.to_bytes())
    folder = tmp_path / "library"
    export_library(str(src), str(folder), str(cmp), style=style)
    rows = json.loads((folder / "library.json").read_text("utf8"))["entries"]
    child = folder / next(r["folder"] for r in rows if r["name"] == "wall.mat")
    base = {
        "png": "texture-000-mip-00.png",
        "jkpaint8": "wall1A.bmp",
        "jkpaint24": "wall1A.bmp",
        "mat16s": "wall_Cell0.bmp",
        "mtm": "wall-0-a.bmp",
    }[style]
    # Pillow may memory-map indexed BMPs. Release the map as well as the
    # file handle before overwriting the same fixture on Windows.
    with closing(Image.open(child / base)) as im:
        table = im.getpalette()
        flat = Image.new(im.mode, im.size, 200 if im.mode in ("L", "P") else (200,) * 3)
    if flat.mode == "P":
        flat.putpalette(table)
    flat.save(child / base)
    out = str(tmp_path / "new.gob")
    opts = {"changed_only": True, "palette": str(cmp)}
    report = rebuild_library(str(folder), out, **opts, dry_run=True)
    assert report["selected"] == 1
    assert report["edited"] == [
        {
            "name": "mat/wall.mat",
            "files": [base],
            "outdated_mips": [{"texture": 0, "repainted": [0], "kept": [1, 2]}],
        }
    ]
    assert report["warnings"] == [
        "mat/wall.mat: texture 0 was repainted, but mips 1–2 still show the old picture. Repaint them too, or rebuild with redraw."
    ]
    report = rebuild_library(str(folder), out, **opts, redraw=True)
    assert report["warnings"] == []
    assert report["edited"][0]["redrawn_mips"][0]["kept"] == [1, 2]
    from prism import archives

    doc = codec.read_mat(archives.read_bytes(out + "::mat/wall.mat"))
    assert [set(level) for level in doc.textures[0].levels] == [{200}] * 3


def test_recipe_companion_reports_and_redraws(tmp_path):
    src = tmp_path / "wall.mat"
    src.write_bytes(chain(noise(64, 64), 3).to_bytes())
    folder = tmp_path / "project"
    ops.recipe(str(src), str(folder))
    flat = Image.new("RGB", (64, 64), "red")
    (folder / "wall_Cell0.bmp").write_bytes(codec.bmp_bytes(flat.convert("RGBA")))
    script, out = str(folder / "wall.mat16s"), str(tmp_path / "new.mat")
    report = ops.compile_recipe(script, out, dry_run=True)
    assert report["outdated_mips"][0]["kept"] == [1, 2]
    assert any("mips 1–2" in w for w in report["warnings"])
    report = ops.compile_recipe(script, out, redraw=True)
    assert not any("mips" in w for w in report["warnings"])
    doc = codec.read_mat(out)
    assert doc.image(0, 2).getpixel((5, 5))[:3] == (255, 0, 0)


def test_cli_redraws(tmp_path, capsys):
    from prism.cli import main

    folder = workspace(tmp_path, chain(noise(64, 64), 2))
    paint(folder, "texture-000-mip-00.png", "lime")
    assert main(["rebuild", str(folder), str(tmp_path / "a.mat"), "--redraw"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["redrawn_mips"][0]["kept"] == [1]
