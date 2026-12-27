import struct
from dataclasses import replace

import pytest
from PIL import Image

from prism import codec
from prism import operations as op


def make(tmp_path, name="source", flags=1, swap=False):
    rows = bytearray(bytes(range(256)) * 64)
    for i in range(64):
        rows[i * 256 + 5] = 6
        rows[i * 256 + 10] = i + 1
        if swap:
            rows[i * 256 + 11] = rows[i * 256 + 10]
            rows[i * 256 + 10] = 10
    rgb = bytes(v for i in range(256) for v in (i, 0, 255 - i))
    blend = bytes((x * 2 + y) % 256 for x in range(256) for y in range(256))
    data = struct.pack("<4sII3f40x", b"CMP ", 30, flags, 1, 1, 1) + rgb + rows + blend
    if flags == 5:
        data += bytes([5, 6]) * 65536
    p = tmp_path / (name + ".cmp")
    p.write_bytes(data)
    return p


def test_blend_and_identity(tmp_path):
    f = make(tmp_path)
    info = op.inspect(str(f))
    assert 5 in info["fullbright"] and 5 not in info["identity"]
    assert info["row63_changed"] == 2
    result = op.ramp(str(f), 5, background=12)
    assert (
        result["blended"] == [24] * 64 and result["constant"] and not result["identity"]
    )
    extra = make(tmp_path, "extra", 4)
    assert not op.inspect(str(extra))["blend_table"]
    with pytest.raises(ValueError):
        op.ramp(str(extra), 5, background=3)
    assert op.ramp(str(extra), 5, str(f), 3)["blended"] == [15] * 64


def test_tint_and_truncation(tmp_path):
    source = make(tmp_path, flags=5)
    clone = tmp_path / "clone.cmp"
    op.tint(str(source), str(clone), 1, 1, 1)
    assert clone.read_bytes() == source.read_bytes()
    t = tmp_path / "t.cmp"
    info = op.tint(str(source), str(t), 0.25, 1, 1.2)
    data = t.read_bytes()
    assert info["complete_auxiliary_tables"] == 3
    assert (
        data[17216:] == source.read_bytes()[17216:]
        and data[832:17216] != source.read_bytes()[832:17216]
    )
    with pytest.raises(ValueError):
        op.tint(str(t), str(clone), 1, 1, 1)
    t.write_bytes(data[:-2])
    assert op.inspect(str(t))["warnings"]


def test_index_edit(tmp_path):
    f = make(tmp_path)
    g = make(tmp_path, "target", 5, True)
    mat = codec.build_mat(
        [Image.new("RGBA", (2, 2), "white")],
        "indexed",
        palette=codec.read_cmp(f),
        mips=2,
    )
    tex = replace(
        mat.textures[0],
        levels=(bytes([10, 4, 7, 0]), bytes([10])),
        transparent=True,
        key=7,
    )
    mat = replace(
        mat, textures=(tex,), cels=(codec.Cel(0, 10), codec.Cel(0, 1)), tail=b"trailer"
    )
    source = tmp_path / "a.mat"
    source.write_bytes(mat.to_bytes())
    dest = tmp_path / "b.mat"
    args = [str(source), str(f), str(g), str(dest)]
    plan = op.remap(*args, dry_run=True)
    assert not dest.exists()
    assert plan["sha256"] == op.remap(*args)["sha256"]
    edited = codec.read_mat(dest)
    assert edited.textures[0].levels == (bytes([11, 4, 7, 0]), bytes([11]))
    assert edited.cels[0].color == 11 and edited.tail == mat.tail
    assert len(edited.textures) == 1 and edited.cels[1].texture == 0
    assert (
        op.remap(str(source), str(f), str(f), str(dest), dry_run=True)["sha256"]
        == op.inspect(str(source))["sha256"]
    )
    out = tmp_path / "fills.mat"
    op.fill(str(source), str(out), [1, 5])
    assert codec.read_mat(out).textures == mat.textures
    audit = op.light_audit(str(out), str(f))
    assert audit["last_fill_dark_rgb"] == (6, 0, 249)
    assert audit["textures"][0][0] == {"visible": 3, "constant_nonblack": 2}


def test_solid_remap(tmp_path):
    f = make(tmp_path)
    g = make(tmp_path, "target", 5, True)
    source = tmp_path / "solid.mat"
    source.write_bytes(codec.solid_mat([10, 1]).to_bytes())
    dest = tmp_path / "new.mat"
    op.remap(str(source), str(f), str(g), str(dest))
    assert codec.read_mat(dest).cels[0].color == 11
    with pytest.raises(ValueError):
        op.fill(str(source), str(dest), [0])
