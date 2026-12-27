from dataclasses import replace

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops
from prism.recipes import read_recipe


@pytest.mark.parametrize(
    "format",
    ["indexed", "rgb565", "rgba1555", "rgba5551", "rgba4444low", "rgb24", "rgba32low"],
)
def test_generated_mat16s_without_companions(tmp_path, format):
    pal = codec.Palette(tuple((0, n, n) for n in range(256)))
    a = Image.new("RGBA", (9, 4), (19, 130, 190, 255))
    b = Image.new("RGBA", (4, 4), (17, 45, 15, 255))
    if format not in ("rgb565", "rgb24"):
        a.putpixel((3, 2), (0, 255, 255, 0))
    mat = codec.build_mat(
        [a, b], format, palette=pal, mips=3, embedded=format == "indexed"
    )
    src = tmp_path / "wide.mat"
    src.write_bytes(mat.to_bytes())
    folder = tmp_path / "Work"
    result = ops.recipe(str(src), str(folder), preserve=False)
    assert result["planes"] == 6
    rebuilt = tmp_path / "new.mat"
    ops.compile_recipe(str(folder / result["script"]), str(rebuilt))
    doc = codec.read_mat(rebuilt)
    assert [t.levels for t in doc.textures] == [t.levels for t in mat.textures]
    assert doc.palette == mat.palette and doc.format == mat.format


def test_original_mtm_and_solid_forms(tmp_path):
    script = tmp_path / "set.mtm"
    script.write_text("MATM\nFILENAME: demo.mat\n\nCOLORS: 2\n19\n203\n")
    doc = read_recipe(script)[0]
    assert [c.color for c in doc.cels] == [19, 203]
    path = tmp_path / "base.mat"
    path.write_bytes(doc.to_bytes())
    for style in ("mtm", "mat16s"):
        folder = tmp_path / style
        result = ops.recipe(str(path), str(folder), style=style, preserve=False)
        assert read_recipe(folder / result["script"])[0].to_bytes() == path.read_bytes()
    script.write_text("MATM\nFILENAME: never.mat\n\nTEXTURES: 1\n../wall.bmp\n")
    with pytest.raises(ValueError, match="adjacent"):
        read_recipe(script)


def test_mtm_solid_keeps_opaque_header_and_tail_until_script_changes(tmp_path):
    src = tmp_path / "bay.mat"
    raw = bytearray(codec.solid_mat([11, 202]).to_bytes())
    raw[36:40] = b"OLDD"
    src.write_bytes(raw + b"editor-extra")
    folder = tmp_path / "swatches"
    ops.recipe(str(src), str(folder), style="mtm")
    recipe = folder / "bay.mtm"
    doc, edits, exact = read_recipe(recipe)
    assert exact and not edits and doc.to_bytes() == src.read_bytes()
    recipe.write_bytes(recipe.read_bytes().replace(b"\n202", b"\n204"))
    changed, _, exact = read_recipe(recipe)
    assert not exact and [c.color for c in changed.cels] == [11, 204]


def test_mtm_custom_mips_shared_edits(tmp_path):
    pal = codec.Palette(tuple((i, i, i) for i in range(256)))
    m = codec.build_mat(
        [Image.new("RGB", (8, 8), "white")], "indexed", palette=pal, mips=4
    )
    m = replace(m, cels=(codec.Cel(0, 23), codec.Cel(0, 39)), tail=b"extra")
    src = tmp_path / "door.mat"
    src.write_bytes(m.to_bytes())
    folder = tmp_path / "Mtm"
    ops.recipe(str(src), str(folder), style="mtm")
    script = folder / "door.mtm"
    assert b"\r\n\r\nTEXTURES: 2" in script.read_bytes()
    assert read_recipe(script)[0].to_bytes() == m.to_bytes()
    Image.new("L", (2, 2), 17).save(folder / "door-1-c.bmp")
    doc, changes, exact = read_recipe(script)
    assert not exact and changes == ["door-1-c.bmp"]
    assert doc.cels == codec.read_mat(src).cels and doc.tail == m.tail
    assert doc.textures[0].levels[2] == b"\x11" * 4
    assert doc.textures[0].levels[:2] == m.textures[0].levels[:2]
    Image.new("L", (2, 2), 18).save(folder / "door-0-c.bmp")
    with pytest.raises(ValueError, match="Conflicting"):
        read_recipe(script)
