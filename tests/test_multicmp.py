import json

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops


def palette(root, title, colors, flat=True):
    rgb = [(0, 0, 0)] * 256
    for i, n in colors.items():
        rgb[i] = (n, n, n)
    lights = bytearray(bytes(range(256)) * 64)
    if not flat:
        for n in range(32):
            for i in colors:
                lights[n * 256 + i] = 0
    path = root / (title + ".cmp")
    path.write_bytes(codec.Palette(tuple(rgb), bytes(lights)).to_bytes())
    return str(path)


def test_fit_uses_each_level_and_minimizes_worst_error(tmp_path):
    # Index 7 is exact for the first scene but very wrong for the second.
    # Index 8 is always within 10 units of the reference.
    ref = palette(tmp_path, "ref", {7: 100, 8: 110})
    a = palette(tmp_path, "a", {7: 100, 8: 90})
    b = palette(tmp_path, "b", {7: 190, 8: 110})
    m = codec.Material(
        50,
        2,
        codec.solid_mat([0]).color_info,
        (codec.Cel(0, 7), codec.Cel(0, 7)),
        (codec.Texture(2, 2, (bytes([0, 7, 7, 7]), bytes([7])), True),),
        tail=b"original",
    )
    path = tmp_path / "panel.mat"
    path.write_bytes(m.to_bytes())
    dest = tmp_path / "fit"
    plan = ops.fit_palettes(str(path), ref, str(dest), [a, b], dry_run=True)
    assert not dest.exists()
    answer = ops.fit_palettes(str(path), ref, str(dest), [a, b])
    assert plan["sha256"] == answer["sha256"]
    assert answer["changed_texels"] == 4 and answer["changed_fills"] == 2
    assert answer["worst_before"] == 90 and answer["worst_after"] == 10
    out = codec.read_mat(dest / "panel.mat")
    assert out.textures[0].levels == (bytes([0, 8, 8, 8]), bytes([8]))
    assert out.cels[0].texture == out.cels[1].texture == 0 and out.tail == b"original"
    assert json.loads((dest / "report.json").read_text())["visible_samples"] == 4
    with Image.open(dest / "comparison.png") as im:
        im.verify()
    with pytest.raises(FileExistsError):
        ops.fit_palettes(str(path), ref, str(dest), [a, b])


def test_fit_preserves_lighting_class_and_identity(tmp_path):
    ref = palette(tmp_path, "ref", {7: 100, 9: 100}, False)
    a = palette(tmp_path, "scene", {7: 50})
    p = tmp_path / "solid.mat"
    p.write_bytes(codec.solid_mat([9]).to_bytes())
    with pytest.raises(ValueError, match="lighting class"):
        ops.fit_palettes(str(p), ref, "unused", [a], dry_run=True)
    plan = ops.fit_palettes(str(p), ref, "unused", [ref], dry_run=True)
    assert plan["changed_fills"] == 0
    adjusted = ops.fit_palettes(
        str(p), ref, str(tmp_path / "fit"), [a], preserve_glow=False
    )
    assert adjusted["changed_fills"] == 1
