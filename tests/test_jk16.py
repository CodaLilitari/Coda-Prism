"""Black-box upload checks against known little-endian pixel words."""

from dataclasses import replace
from struct import pack, unpack

import pytest
from PIL import Image

from prism import codec, jk16
from prism import operations as ops


def fixture(tmp_path, fmt, words, flag=True, key=0):
    mat = codec.build_mat([Image.new("RGB", (2, 2))], fmt)
    tex = replace(
        mat.textures[0],
        transparent=flag,
        key=key,
        levels=(pack("<4H", *words), pack("<H", words[0])),
    )
    mat = replace(mat, textures=(tex,), cels=mat.cels * 2)
    path = tmp_path / "input.mat"
    path.write_bytes(mat.to_bytes())
    return str(path), mat


def test_declared_vs_uploaded_masks(tmp_path):
    src, mat = fixture(tmp_path, "rgba5551", [0x1FF9, 0x1FF8, 0xF800, 0xF801])
    report = ops.inspect(src)["jk16_upload"]
    assert report == jk16.report(mat)
    assert report["totals"] == {"pixels": 5, "lost": 2, "gained": 1}
    tex = report["textures"][0]
    assert not tex["channel_layout_matches"] and tex["upload_format"] == "rgba1555"
    assert (
        tex["levels"][0]["declared_visible"] == tex["levels"][0]["upload_visible"] == 2
    )
    assert ops.render(src, channel="jk16-alpha").tobytes() == b"\0\0\xff\xff"
    image = ops.render(src, channel="jk16-changes")
    assert image.getpixel((0, 0)) == (255, 128, 72)
    assert image.getpixel((0, 1)) == (87, 224, 238)
    assert ops.render(src, channel="jk16", mip=1, cel=1).getpixel((0, 0))[3] == 0
    for args in ({"mip": 2}, {"cel": -1}, {"mip": -1}):
        with pytest.raises(ValueError):
            ops.render(src, channel="jk16", **args)
    dest = str(tmp_path / "safe.mat")
    result = ops.normalize_alpha(src, dest)
    assert result["after"] == {"pixels": 5, "lost": 0, "gained": 0}
    assert unpack("<4H", codec.read_mat(dest).textures[0].levels[0]) == (
        0x8FFC,
        0x0FFC,
        0x7C00,
        0xFC00,
    )
    assert ops.render(dest, channel="jk16").tobytes() == mat.image().tobytes()


def test_nonzero_565_key_and_mixed_opaque(tmp_path):
    path, mat = fixture(
        tmp_path, "rgb565", [0xFFFF, 0x0000, 0x1FFC, 0x07E0], key=0xFFFF
    )
    mat = replace(
        mat,
        textures=(*mat.textures, replace(mat.textures[0], transparent=False)),
        cels=(mat.cels[0], replace(mat.cels[1], texture=1)),
    )
    (tmp_path / "input.mat").write_bytes(mat.to_bytes())
    dest = tmp_path / "safe.mat"
    plan = ops.normalize_alpha(path, str(dest), True)
    assert plan["before"] == {"lost": 3, "gained": 2, "pixels": 10}
    assert plan["warnings"] and not dest.exists()
    assert ops.normalize_alpha(path, str(dest))["sha256"] == plan["sha256"]
    new = codec.read_mat(dest)
    assert all(t.transparent and t.key == 0 for t in new.textures)
    assert new.textures[0].levels == (pack("<4H", 0, 0x8000, 0x8FFC, 0x83E0), b"\0\0")
    assert new.textures[1].levels == (
        pack("<4H", 0xFFFF, 0x8000, 0x8FFC, 0x83E0),
        b"\xff\xff",
    )
    for cel in range(2):
        for mip in range(2):
            assert (
                mat.image(cel, mip).getchannel("A").tobytes()
                == jk16.image(new, cel, mip, "jk16-alpha").tobytes()
            )
    assert (tmp_path / "input.mat").read_bytes() == mat.to_bytes()


def test_opaque_565_and_no_texture(tmp_path):
    path, mat = fixture(tmp_path, "rgb565", [0, 0xFFFF, 0x1FFC, 0xF800], False)
    assert jk16.image(mat, 0, 0).tobytes() == mat.image().tobytes()
    with pytest.raises(ValueError, match="keyed"):
        ops.normalize_alpha(path, str(tmp_path / "bad.mat"))
    solid = codec.solid_mat([41])
    with pytest.raises(ValueError, match="16-bit"):
        jk16.image(solid, 0, 0)
    with pytest.raises(ValueError, match="16-bit"):
        jk16.report(solid)
