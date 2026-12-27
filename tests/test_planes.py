from dataclasses import replace

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops


def sample(fmt):
    img = Image.new("RGBA", (16, 8), (247, 97, 211, 255))
    img.putpixel((0, 0), (31, 98, 204, 0))
    b = Image.new("RGBA", (8, 8), "green")
    pal = codec.Palette(tuple((n, 255 - n, n) for n in range(256)))
    mat = codec.build_mat([img, b], fmt, palette=pal, embedded=fmt == "indexed", mips=4)
    first = replace(mat.textures[0], extra_flags=2, reserved=51)
    return replace(
        mat,
        cels=mat.cels + (replace(mat.cels[0], color=19),),
        textures=(first, mat.textures[1]),
    )


@pytest.mark.parametrize("fmt", codec.FORMATS)
@pytest.mark.parametrize("ext", ["png", "bmp"])
def test_unlit_export_and_patch(tmp_path, fmt, ext):
    mat = codec.read_mat(sample(fmt).to_bytes())
    src = tmp_path / "source.mat"
    src.write_bytes(mat.to_bytes())
    out = tmp_path / "new.mat"
    im = tmp_path / ("edit." + ext)
    for mip in (0, 3):
        info = ops.export_mip(str(src), str(im), 2, mip)
        assert info["affected_cels"] == [0, 2]
        assert info["texture"] == 0 and info["width"] == 16 >> mip
        if ext == "bmp" and fmt in ("indexed", "rgba1555"):
            assert info["bmp_bits"] == mat.bpp
        dry = ops.replace_mip(str(src), str(im), str(out), 0, mip, dry_run=True)
        assert dry["byte_exact"] and not out.exists()
        im.unlink()
    im = tmp_path / "replace.png"
    Image.new("RGBA", (8, 4), "#994400").save(im)
    actual = ops.replace_mip(str(src), str(im), str(out), cel=2, mip=1)
    assert actual["affected_cels"] == [0, 2] and actual["warnings"]
    new = codec.read_mat(out)
    assert new.cels == mat.cels and new.textures[1] == mat.textures[1]
    old = mat.textures[0]
    assert new.textures[0].levels[1] != old.levels[1]
    assert new.textures[0] == replace(
        old, levels=(old.levels[0], new.textures[0].levels[1], *old.levels[2:])
    )
    with pytest.raises(FileExistsError):
        ops.replace_mip(str(src), str(im), str(src), 2, 1)
    assert src.read_bytes() == mat.to_bytes()


def test_external_index_numbers(tmp_path):
    mat = replace(sample("indexed"), kind=2, palette=None)
    src = tmp_path / "in.mat"
    src.write_bytes(mat.to_bytes())
    out = tmp_path / "new.mat"
    im = tmp_path / "index.png"
    Image.new("L", (4, 2), 137).save(im)
    args = (str(src), str(im), str(out))
    for opts in (
        {"mip": 1},
        {"mip": 2},
        {"mip": 2, "indices": True, "dither": True},
        {"cel": -1},
        {"mip": 80},
    ):
        with pytest.raises(ValueError):
            ops.replace_mip(*args, **opts)
        assert not out.exists()
    ops.replace_mip(*args, mip=2, indices=True)
    assert codec.read_mat(out).textures[0].levels[2] == bytes([137]) * 8
    solid = tmp_path / "solid.mat"
    solid.write_bytes(codec.solid_mat([99]).to_bytes())
    with pytest.raises(ValueError, match="solid"):
        ops.export_mip(str(solid), str(tmp_path / "fail.png"))


def test_bmp565_padded_width(tmp_path):
    mat = codec.build_mat([Image.new("RGB", (5, 3), "#877280")], "rgb565")
    src = tmp_path / "in.mat"
    src.write_bytes(mat.to_bytes())
    im = tmp_path / "tile.bmp"
    assert ops.export_mip(str(src), str(im))["bmp_bits"] == 16
    assert codec.bmp_image(im).tobytes() == mat.image().tobytes()
