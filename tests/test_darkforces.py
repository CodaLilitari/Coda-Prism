"""Hand-built independent column, run, and switch fixtures."""

import struct

import pytest

from prism import archives, codec
from prism import operations as ops
from prism.core import palette_for


def header(w=2, h=3, mode=0, size=0, mask=8, count=1):
    return struct.pack(
        "<4sHHhhBBHI12x",
        b"BM \x1e",
        w,
        h,
        -2 if count > 1 else w,
        count if count > 1 else h,
        mask,
        0,
        mode,
        size,
    )


def gob(path, members):
    out = bytearray(b"GOB\n\0\0\0\0")
    entries = []
    for name, data in members.items():
        entries.append(struct.pack("<II13s", len(out), len(data), name))
        out.extend(data)
    struct.pack_into("<I", out, 4, len(out))
    path.write_bytes(out + struct.pack("<I", len(entries)) + b"".join(entries))


def test_dark_library(tmp_path):
    tex = tmp_path / "TEXTURES.GOB"
    base = tmp_path / "DARK.GOB"
    gob(
        tex, {b"BRICK.BM": header() + bytes([3, 2, 0, 6, 5, 4]), b"OTHER.TXT": b"hello"}
    )
    gob(base, {b"SECBASE.PAL": bytes([63, 0, 0, 0, 0, 63, 0, 63, 0]) + bytes(759)})
    assert archives.list_members(tex) == ["BRICK.BM"]
    name = str(tex) + "::brick.bm"
    assert ops.inspect(name)["compression"] == "raw"
    pal = str(base) + "::SECBASE.PAL"
    im = ops.render(name, pal, channel="indices")
    assert im.tobytes() == bytes([0, 4, 2, 5, 3, 6])
    assert ops.render(name, pal).getpixel((0, 0))[3] == 0
    assert ops.render(name, pal).getpixel((0, 1)) == (0, 255, 0, 255)
    out = str(tmp_path / "b.mat")
    ops.convert([name], out, "custom", source_palette=pal, mips=1)
    assert codec.read_mat(out).textures[0].size() == (2, 3)


@pytest.mark.parametrize("mode", [1, 2])
def test_run_columns(tmp_path, mode):
    bm = tmp_path / "rle.bm"
    runs = (b"\x83\x02" if mode == 1 else b"\x83") + b"\x03\3\2\1"
    bm.write_bytes(
        header(mode=mode, size=len(runs)) + runs + struct.pack("<II", 0, len(runs) - 4)
    )
    assert ops.render(str(bm), channel="indices").tobytes() == bytes(
        [2 if mode == 1 else 0, 1, 2 if mode == 1 else 0, 2, 2 if mode == 1 else 0, 3]
    )
    for bad in (b"\x00", b"\x84\1", b"\x02\1"):
        bm.write_bytes(header(mode=mode, size=len(bad)) + bad + bytes(8))
        with pytest.raises(ValueError):
            ops.inspect(str(bm))


def test_switch_and_animation(tmp_path):
    bm = tmp_path / "anim.bm"

    def frame(first):
        return struct.pack("<HHhhI12xB3x", 2, 2, 2, 2, 4, 0) + bytes([first, 2, 3, 4])

    for rate in (0, 12):
        data = bytes([rate, 2]) + struct.pack("<II", 8, 40) + frame(1) + frame(9)
        bm.write_bytes(header(1, len(data), count=2) + data)
        info = ops.inspect(str(bm))
        assert info["fps"] == rate and info["switch"] == (rate == 0)
        assert ops.render(str(bm), cel=1, channel="indices").getpixel((0, 1)) == 9
        bm.write_bytes(bm.read_bytes()[:-1])
        with pytest.raises(ValueError):
            ops.inspect(str(bm))


def test_palette_formats(tmp_path):
    p = tmp_path / "base.pal"
    p.write_bytes(bytes(i % 64 for i in range(768)))
    pal = palette_for(p)
    assert pal.colors[21] == (255, 0, 4)
    for ext in (".act", ".gpl", ".pal", ".vga"):
        path = tmp_path / ("other" + ext)
        ops.palette(str(p), str(path))
        assert palette_for(path).colors == pal.colors
    p.write_bytes(bytes([64]) * 768)
    with pytest.raises(ValueError):
        palette_for(p)
    bad = tmp_path / "partial.act"
    bad.write_bytes(bytes(768) + struct.pack(">HH", 32, 0xFFFF))
    with pytest.raises(ValueError):
        palette_for(bad)


def test_df_light_pair_and_keep_indices(tmp_path):
    tex = tmp_path / "TEXTURES.GOB"
    base = tmp_path / "DARK.GOB"
    raw = header(2, 2) + bytes([0, 1, 2, 3])
    gob(tex, {b"A.BM": raw})
    gob(
        base,
        {
            b"FOG.PAL": bytes(n % 64 for n in range(768)),
            b"FOG.CMP": b"".join(bytes([i]) * 256 for i in range(32)) + bytes(128),
        },
    )
    pal = palette_for(str(base) + "::FOG.CMP")
    assert pal.lit(0)[3] == pal.colors[0]
    assert pal.lit(62)[3] == pal.lit(63)[3] == pal.colors[31]
    dest = tmp_path / "exact.mat"
    ops.bm_import(str(tex) + "::A.BM", str(dest))
    assert codec.read_mat(dest).textures[0].levels[0] == bytes([1, 3, 0, 2])
