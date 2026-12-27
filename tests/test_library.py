import json
import struct

import pytest
from PIL import Image

from prism import archives, codec
from prism import operations as ops


def sample(tmp_path):
    mat = codec.Material(
        50,
        2,
        codec.solid_mat([0]).color_info,
        (codec.Cel(0), codec.Cel(0)),
        (codec.Texture(4, 2, (bytes([0, 2, 5, 5, 3, 4, 5, 5]), bytes([0, 2])), True),),
    )
    lib = tmp_path / "scene.gob"
    palette = bytes([0, 0, 0]) * 5 + bytes([255, 0, 255]) + bytes(750)
    pal = tmp_path / "01blue.act"
    pal.write_bytes(bytes(n // 3 for n in range(768)))
    gob = {
        "mat/01tile.mat": mat.to_bytes(),
        "3do/mat/01tile.mat": codec.solid_mat([43]).to_bytes(),
        "misc/cmp/odd.cmp": struct.pack("<4sII3f40x", b"CMP ", 30, 0, 1, 1, 1)
        + palette,
    }
    archives.write_archive(lib, gob)
    return str(lib), str(pal), gob


def test_select_library(tmp_path):
    lib, _pal, gob = sample(tmp_path)
    found = ops.find(
        lib,
        min_cels=2,
        transparent=True,
        min_mips=2,
        min_width=4,
        index_min=3,
        index_max=4,
        min_pixels=2,
    )
    assert found["total"] == 1 and found["matches"][0]["indexed_pixels"] == 2
    assert ops.find(lib, min_pixels=1, index_max=0)["total"] == 0
    assert (
        ops.find(lib, formats=["solid"])["matches"][0]["name"] == "3do/mat/01tile.mat"
    )
    assert ops.find(lib, formats=["indexed"], limit=1, offset=1)["total"] == 1
    assert not ops.find(lib, min_width=8)["matches"]
    with pytest.raises(ValueError):
        ops.find(lib, index_min=6, index_max=2)
    p = tmp_path / "sub"
    p.mkdir()
    (p / "stray.mat").write_bytes(b"not a MAT")
    (tmp_path / "tile.mat").write_bytes(gob["mat/01tile.mat"])
    assert len(ops.find(str(tmp_path))["issues"]) == 1
    assert not ops.find(str(tmp_path), recursive=False)["issues"]


@pytest.mark.parametrize("style", ["png", "mat16s", "mtm"])
def test_roundtrip_batched_recipes(tmp_path, style):
    lib, pal, gob = sample(tmp_path)
    stage = tmp_path / "stage"
    assert ops.export_library(lib, str(stage), pal, style)["count"] == 2
    result = tmp_path / "result.goo"
    report = ops.rebuild_library(str(stage), str(result))
    assert report["verified"] == report["byte_exact"] == 2
    with archives.open_archive(result) as built:
        assert built.names() == list(gob)[:2]
        assert all(built.read(n) == gob[n] for n in built.names())
    records = stage / "library.json"
    bad = json.loads(records.read_text())
    bad["entries"][0]["folder"] = "../out"
    records.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        ops.rebuild_library(str(stage), str(tmp_path / "invalid.gob"))
    assert not (tmp_path / "invalid.gob").exists()


def test_export_fail_atomic_and_changed_only(tmp_path):
    lib, pal, gob = sample(tmp_path)
    other = tmp_path / "broken.gob"
    archives.write_archive(other, gob | {"mat/broken.mat": b"MAT "})
    stage = tmp_path / "work"
    with pytest.raises(ValueError):
        ops.export_library(str(other), str(stage))
    assert not stage.exists()
    ops.export_library(lib, str(stage), pal)
    edit = next(stage.glob("*/texture-000-mip-00.png"))
    with Image.open(edit) as f:
        im = f.copy()
    im.putpixel((3, 1), 9)
    im.save(edit)
    report = ops.rebuild_library(
        str(stage), str(tmp_path / "only.gob"), changed_only=True
    )
    assert report["verified"] == 1
    assert archives.list_members(tmp_path / "only.gob") == ["mat/01tile.mat"]
    assert (
        codec.read_mat(
            archives.read_bytes(str(tmp_path / "only.gob") + "::mat/01tile.mat")
        )
        .textures[0]
        .levels[0][-1]
        == 9
    )


def test_suggest_rank_preview(tmp_path):
    lib, pal, _ = sample(tmp_path)
    out = tmp_path / "p.png"
    result = ops.suggest_palette(lib + "::mat/01tile.mat", [lib, pal], output=str(out))
    assert result["ranked"][0]["source"] == pal
    assert result["ranked"][1]["magenta_percent"] == pytest.approx(400 / 7, abs=0.01)
    assert result["visible"] == 7 and out.exists()
    assert result["heuristic"]
    with pytest.raises(ValueError):
        ops.suggest_palette(lib + "::3do/mat/01tile.mat", [lib])
