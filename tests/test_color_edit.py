"""Palette and numbered bitmap authoring through the shared operation registry."""

import io
import json
import struct
from dataclasses import replace

import pytest
from PIL import Image

from prism import codec
from prism import operations as op
from prism.cli import parser, respond


def colors():
    return tuple((i, i, i) for i in range(256))


def master(tmp_path):
    src = tmp_path / "light.cmp"
    rows = bytearray(bytes(range(256)) * 64)
    for i in range(63):
        for j in range(1, 255):
            rows[i * 256 + j] = j * i // 63
    data = (
        struct.pack("<4sII3f40x", b"CMP ", 30, 5, 0.75, 1, 1)
        + bytes(n for c in colors() for n in c)
        + rows
        + bytes([3, 5, 9]) * 65536
        + b"other"
    )
    src.write_bytes(data)
    return src


def test_blank_and_import(tmp_path):
    path = tmp_path / "one.cmp"
    flags = {
        "background": "#121112",
        "edits": {"1": "ffffff", "3": "000000"},
        "fullbright": [1],
        "light_edits": {"62,3": 12},
    }
    shadow = op.edit_palette(str(path), dry_run=True, **flags)
    assert not path.exists()
    res = op.edit_palette(str(path), **flags)
    assert res["sha256"] == shadow["sha256"] and res["bytes"] == 17216
    pal = codec.read_cmp(path)
    assert pal.colors[0] == (18, 17, 18) and pal.lights[1::256] == bytes([1]) * 64
    assert pal.lights[62 * 256 + 3] == 12
    assert pal.lights[-256:] == bytes(range(256))
    donor = tmp_path / "mono.act"
    donor.write_bytes(codec.Palette(colors()).rgb_bytes())
    path2 = tmp_path / "two.cmp"
    op.edit_palette(
        str(path2), str(path), import_colors=str(donor), edits={"5": "d055ff"}
    )
    second = codec.read_cmp(path2)
    assert second.lights == pal.lights and second.colors[4:6] == (
        (4, 4, 4),
        (208, 85, 255),
    )
    with pytest.raises(FileExistsError):
        op.edit_palette(str(path2))


def test_retains_extra_tables(tmp_path):
    source = master(tmp_path)
    saved = tmp_path / "saved.cmp"
    old = source.read_bytes()
    result = op.edit_palette(
        str(saved), str(source), {"0": "ABCDEF"}, light_edits={"0,20": 185}
    )
    expected = bytearray(old)
    expected[64:67] = bytes.fromhex("abcdef")
    expected[832 + 20] = 185
    assert saved.read_bytes() == expected
    assert (
        result["changed_indices"] == [0]
        and result["lights_changed"]
        and not result["blend_changed"]
    )
    assert len(result["warnings"]) == 2
    relit = tmp_path / "relit.cmp"
    op.edit_palette(
        str(relit), str(source), relight=True, fullbright=[200], blend_percent=75
    )
    new = codec.read_cmp(relit)
    assert new.lights[200::256] == bytes([200]) * 64
    assert new.lights[21 * 256 + 150] == 50
    assert new.blend[120 * 256 + 80] == 110
    assert new.tail[65536:] == codec.read_cmp(source).tail[65536:]
    assert new.header == old[:64]
    bad = tmp_path / "short.cmp"
    bad.write_bytes(old[:-3000])
    with pytest.raises(ValueError, match="Incomplete"):
        op.edit_palette(str(tmp_path / "fail.cmp"), str(bad), blend_percent=50)
    with pytest.raises(ValueError, match="relight"):
        op.edit_palette(str(tmp_path / "fail.cmp"), str(source), fullbright=[1])


@pytest.mark.parametrize("weight", [0, 100])
def test_blend_order_and_duplicates(tmp_path, weight):
    f = tmp_path / "blank.cmp"
    op.edit_palette(str(f), blend_percent=weight)
    table = codec.read_cmp(f).blend
    assert len(table) == 65536
    assert table[15 * 256 + 240] == (15 if weight else 240)
    assert table[97 * 257] == 97


@pytest.mark.parametrize(
    "fields",
    [
        {"edits": {"-1": "ff00ff"}},
        {"edits": {"21": "123"}},
        {"edits": {"0": "000000", "00": "111111"}},
        {"light_edits": {"12,256": 1}},
        {"light_edits": {"64,0": 0}},
        {"light_edits": {"1,1": -1}},
        {"blend_percent": 101},
        {"fullbright": [False]},
    ],
)
def test_rejects_invalid_changes(tmp_path, fields):
    path = tmp_path / "no.cmp"
    with pytest.raises(ValueError):
        op.edit_palette(str(path), **fields)
    assert not path.exists()


def test_cli_and_control(tmp_path):
    args = parser().parse_args(
        [
            "edit-palette",
            "test.cmp",
            "--edits",
            '{"1":"ff00ff"}',
            "--fullbright",
            "1",
            "2",
        ]
    )
    assert args.edits == {"1": "ff00ff"} and args.fullbright == [1, 2]
    dest = str(tmp_path / "p.cmp")
    answer = respond(
        {"id": 42, "op": "edit_palette", "args": {"output": dest, "edits": args.edits}}
    )
    assert answer["ok"] and answer["id"] == 42
    assert codec.read_cmp(dest).colors[1] == (255, 0, 255)


def test_mean_visible_shared_and_solid(tmp_path):
    pal = master(tmp_path)
    im = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    im.putpixel((0, 0), (20, 20, 20, 255))
    im.putpixel((0, 1), (80, 80, 80, 255))
    mat = codec.build_mat(
        [im, Image.new("RGBA", im.size, (0, 0, 0, 0))],
        "indexed",
        palette=codec.read_cmp(pal),
    )
    mat = replace(
        mat,
        cels=(codec.Cel(0, 9), codec.Cel(0, 15), codec.Cel(1, 20), codec.Cel(None, 16)),
    )
    source = tmp_path / "fill.mat"
    source.write_bytes(mat.to_bytes())
    dst = tmp_path / "mean.mat"
    result = op.average_fill(str(source), str(pal), str(dst), dry_run=True)
    assert result["after"] == [50, 50, 20, 16] and not dst.exists()
    op.average_fill(str(source), str(pal), str(dst))
    saved = codec.read_mat(dst)
    assert (
        saved.textures == mat.textures
        and saved.cels[-2:] == codec.read_mat(source).cels[-2:]
    )


def test_black_and_magenta_are_opt_in(tmp_path):
    f = tmp_path / "key.png"
    im = Image.new("RGB", (8, 8), (1, 1, 1))
    im.putpixel((1, 0), (0, 0, 0))
    im.putpixel((2, 0), (255, 0, 255))
    im.save(f)
    for i in range(4):
        dest = tmp_path / f"key{i}.mat"
        op.convert([str(f)], str(dest), black=bool(i & 1), magenta=bool(i & 2))
        alpha = codec.read_mat(dest).image().getchannel("A").tobytes()
        assert list(alpha[:3]) == [255, 0 if i & 1 else 255, 0 if i & 2 else 255]


@pytest.mark.parametrize("style", ["jkpaint8", "jkpaint24"])
@pytest.mark.parametrize("fmt", ["indexed", "rgb565", "rgba1555", "rgba4444", "rgba32"])
def test_bitmap_sets(tmp_path, style, fmt):
    pal = master(tmp_path)
    im = Image.new("RGBA", (8, 8), (202, 43, 255, 255))
    im.putpixel((1, 1), (222, 51, 18, 65))
    im.putpixel((2, 2), (134, 15, 63, 0))
    mat = codec.build_mat([im], fmt, palette=codec.read_cmp(pal), mips=3)
    mat = replace(mat, cels=mat.cels * 2)
    src = tmp_path / "wall.mat"
    src.write_bytes(mat.to_bytes())
    root = tmp_path / "edit"
    report = op.unpack(str(src), str(root), str(pal), style, cel=1)
    assert report["levels"] == 3 and sorted(p.name for p in root.glob("*.bmp")) == [
        "wall2A.bmp",
        "wall2B.bmp",
        "wall2C.bmp",
    ]
    assert op.rebuild(str(root), str(tmp_path / "same.mat"))["byte_exact"]
    f = root / "wall2A.bmp"
    with Image.open(io.BytesIO(f.read_bytes())) as read:
        img = read.copy()
    assert struct.unpack_from("<H", f.read_bytes(), 28)[0] == int(style[7:])
    img.putpixel((1, 1), 17 if style == "jkpaint8" else (17, 17, 17))
    img.putpixel((0, 0), 5 if style == "jkpaint8" else (5, 5, 5))
    img.save(f)
    changed = tmp_path / "change.mat"
    result = op.rebuild(str(root), str(changed))
    new = codec.read_mat(changed)
    assert result["affected_cels"] == [0, 1] and not result["byte_exact"]
    assert new.textures[0].levels[1:] == mat.textures[0].levels[1:]
    assert (
        new.textures[0].levels[0][12 * (mat.bpp // 8) :]
        == mat.textures[0].levels[0][12 * (mat.bpp // 8) :]
    )
    if style == "jkpaint24" or fmt != "indexed":
        assert (
            new.image().getchannel("A").tobytes()
            == mat.image().getchannel("A").tobytes()
        )


def test_shared_bitmap_conflict_and_binding(tmp_path):
    pal = master(tmp_path)
    m = codec.build_mat(
        [Image.new("RGB", (4, 4), "white")], "indexed", palette=codec.read_cmp(pal)
    )
    path = tmp_path / "unit.mat"
    path.write_bytes(replace(m, cels=m.cels * 2).to_bytes())
    root = tmp_path / "set"
    op.unpack(str(path), str(root), str(pal), "jkpaint8")
    for i in (1, 2):
        f = root / f"unit{i}A.bmp"
        with Image.open(io.BytesIO(f.read_bytes())) as read:
            img = read.copy()
        img.putpixel((0, 0), i)
        img.save(f)
    out = str(tmp_path / "conflict.mat")
    with pytest.raises(ValueError, match="Conflicting"):
        op.rebuild(str(root), out)
    f = root / "prism.json"
    manifest = json.loads(f.read_text())
    manifest["prefix"] = "../wall"
    f.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="prefix"):
        op.rebuild(str(root), out)


@pytest.mark.parametrize("style", ["jkpaint8", "jkpaint24"])
def test_bitmap_library(tmp_path, style):
    src = tmp_path / "materials"
    src.mkdir()
    for i in range(2):
        (src / f"wall{i}.mat").write_bytes(
            codec.build_mat([Image.new("RGB", (4, 4), "teal")]).to_bytes()
        )
    exported = tmp_path / "set"
    op.export_library(str(src), str(exported), str(master(tmp_path)), style)
    assert (
        op.rebuild_library(str(exported), str(tmp_path / "level.gob"))["byte_exact"]
        == 2
    )
