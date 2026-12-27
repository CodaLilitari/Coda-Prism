"""Tiny generated disc images and repeated Jones3D material slots."""

import struct

import pytest
from PIL import Image

from prism import archives, codec, core, droid, operations, patches

SECTOR = 2048


def dual(value):
    return struct.pack("<I", value) + struct.pack(">I", value)


def record(name, sector, size, directory=False):
    n = 33 + len(name) + (not len(name) % 2)
    r = bytearray(n)
    r[0] = n
    r[2:18] = dual(sector) + dual(size)
    r[25] = 2 if directory else 0
    r[28:32] = b"\1\0\0\1"
    r[32] = len(name)
    r[33 : 33 + len(name)] = name
    return r


def disc_bytes(name, data):
    image = bytearray(24 * SECTOR)
    p = 16 * SECTOR
    image[p : p + 7] = b"\1CD001\1"
    image[p + 128 : p + 132] = b"\0\x08\x08\0"
    root = record(b"\0", 20, SECTOR, True)
    image[p + 156 : p + 156 + len(root)] = root
    root += record(b"\1", 20, SECTOR, True)
    root += record(b"RESOURCE", 21, SECTOR, True)
    image[20 * SECTOR : 20 * SECTOR + len(root)] = root
    directory = record(name + b";1", 24, len(data)) + record(
        b"UNRELATED.FILE;1", 30, SECTOR
    )
    image[21 * SECTOR : 21 * SECTOR + len(directory)] = directory
    return bytes(image) + data


def level():
    header = bytearray(1568)
    struct.pack_into("<I", header, 1288, 3)
    struct.pack_into("<II", header, 1368, 3, 3)
    fmt = codec.build_mat([Image.new("RGB", (2, 2))]).color_info

    def description(name):
        return struct.pack("<64s18I", name, 2, 2, 1, 1, *fmt)

    table = (
        description(b"West_wall.mat")
        + description(b"floor.mat")
        + description(b"west_WALL.mat")
    )
    pixels = (b"\x11\x22" * 4) + (b"\x33\x44" * 4) + (b"\x11\x22" * 4)
    body = bytes(12) + struct.pack("<I", len(pixels)) + table + pixels + b"other"
    header[0:4] = struct.pack("<I", len(header) + len(body))
    return bytes(header) + body


def test_iso_to_gob_and_level(tmp_path):
    gob = tmp_path / "game.gob"
    archives.write_archive(gob, {"ndy/room.cnd": level(), "unrelated": b"keep"})
    iso = tmp_path / "disc.iso"
    iso.write_bytes(disc_bytes(b"GAME.GOB", gob.read_bytes()))
    parent = f"{iso}::RESOURCE/GAME.GOB"
    key = "ndy/room.cnd::West_wall.mat"
    ref = parent + "::" + key
    summary = operations.browse(str(iso))
    assert summary["containers"] == ["RESOURCE/GAME.GOB"]
    assert summary["total"] == 2
    assert "UNRELATED.FILE" not in " ".join(
        operations.browse(str(iso), all_files=True)["members"]
    )
    assert operations.inspect(ref, "indy")["cnd_slots"] == [0, 2]
    assert operations.audit(str(iso), "indy")["cnd_aliases"] == {
        "RESOURCE/GAME.GOB::" + key: [0, 2]
    }
    with archives.open_archive(parent + "::NDY/room.cnd") as lib:
        assert lib.names() == ["West_wall.mat", "floor.mat"]
        assert lib.read("WEST_WALL.MAT") == archives.read_bytes(ref)
    new = core.encode(
        [Image.new("RGB", (4, 4), "red")],
        core.Options(profile="indy", mips=2, format="rgba4444low"),
    )[0].to_bytes()
    changed = tmp_path / "edited.gob"
    result = patches.apply_bytes(parent, changed, {key: new}, relayout=True)
    assert result["members"][key]["cnd_slots"] == [0, 2]
    assert result["bytes"] - result["before_bytes"] == 64
    assert archives.read_bytes(f"{changed}::{key}") == new
    assert operations.inspect(f"{changed}::{key}", "indy")["cnd_slots"] == [0, 2]
    assert archives.read_bytes(f"{changed}::unrelated") == b"keep"
    loose = tmp_path / "edit.cnd"
    archives.replace_cnd(
        parent + "::ndy/room.cnd", {"west_wall.mat": new}, loose, relayout=True
    )
    assert loose.read_bytes() == archives.read_bytes(f"{changed}::ndy/room.cnd")
    assert archives.read_bytes(parent) == gob.read_bytes()
    with pytest.raises(archives.ArchiveError, match="read-only"):
        patches.apply_bytes(iso, tmp_path / "copy.iso", {key: new})
    assert not (tmp_path / "copy.iso").exists()


def test_conflicting_slot_data(tmp_path):
    path = tmp_path / "bad.cnd"
    bad = bytearray(level())
    bad[-6] ^= 4
    path.write_bytes(bad)
    with pytest.raises(archives.ArchiveError, match="Ambiguous"):
        archives.list_members(path)
    bad = bytearray(level())
    # Identical bytes but a different color descriptor.
    bad[1568 + 16 + 136 * 2 + 64 + 16 + 8] ^= 1
    path.write_bytes(bad)
    with pytest.raises(archives.ArchiveError, match="Ambiguous"):
        archives.list_members(path)


def test_bounds_and_mode(tmp_path):
    for offset in (
        16 * SECTOR + 1,
        16 * SECTOR + 128,
        21 * SECTOR + 6,
        21 * SECTOR + 26,
    ):
        image = bytearray(disc_bytes(b"SAMPLE.GOB", b"DATA"))
        image[offset] ^= 1
        path = tmp_path / "broken.iso"
        path.write_bytes(image)
        with pytest.raises(archives.ArchiveError):
            archives.list_members(path)
    path.write_bytes(disc_bytes(b"SAMPLE.GOB", b"data")[:-1])
    with pytest.raises(archives.ArchiveError, match="image size"):
        archives.list_members(path)


def test_droid_part_from_disc(tmp_path):
    example = droid.load_part("sample:hatch")
    gob = tmp_path / "parts.gob"
    archives.write_archive(
        gob,
        {
            "parts/mat/hatch.mat": example.base.to_bytes(),
            "parts/mat/hatchCOLOR.mat": example.variant.to_bytes(),
            "misc/textures.cmp": example.palette.to_bytes(),
        },
    )
    iso = tmp_path / "disc.iso"
    iso.write_bytes(disc_bytes(b"dwHD.gob", gob.read_bytes()))
    row = droid.droid_parts(str(iso))["parts"][0]
    loaded = droid.load_part(row["source"])
    assert loaded.paint().painted.to_bytes() == example.paint().painted.to_bytes()


def test_retail_jones_examples():
    rapid = Image.new("RGB", (32, 32), "teal")
    sky = Image.new("RGB", (512, 512), "navy")
    for frames in ([rapid] * 17, [sky]):
        mat = codec.build_mat(frames, "rgb565")
        assert core.check(mat, "indy")["ok"]
        assert not core.check(mat, "jk")["ok"]


def test_workspace_to_disc_archive(tmp_path):
    gob = tmp_path / "game.gob"
    archives.write_archive(
        gob, {"one.cnd": level(), "two.cnd": level(), "notes": b"retained"}
    )
    iso = tmp_path / "disc.iso"
    iso.write_bytes(disc_bytes(b"GAME.GOB", gob.read_bytes()))
    source = f"{iso}::RESOURCE/GAME.GOB"
    folder = tmp_path / "work"
    result = operations.export_library(str(iso), str(folder))
    assert result["count"] == 4
    path = tmp_path / "copy.gob"
    args = {
        "source": str(folder),
        "output": str(path),
        "archive": source,
        "changed_only": True,
        "profile": "indy",
    }
    assert not operations.rebuild_library(**args)["written"]
    assert not path.exists()
    import json

    doc = json.loads((folder / "library.json").read_text(encoding="utf8"))
    for row in doc["entries"]:
        if "West_wall" in row["name"]:
            color = "gold" if "one.cnd" in row["name"] else "blue"
            Image.new("RGB", (2, 2), color).save(
                folder / row["folder"] / "texture-000-mip-00.png"
            )
    receipt = operations.rebuild_library(**args, dry_run=True)
    assert receipt["total"] == 4 and receipt["selected"] == 2 and not receipt["written"]
    assert not path.exists()
    report = operations.rebuild_library(**args, expected_plan=receipt["plan_sha256"])
    assert report["sha256"] == receipt["planned_sha256"]
    assert report["verified"] == 2 and report["byte_exact"] == 2
    assert archives.read_bytes(str(path) + "::notes") == b"retained"
    for key, desc in report["members"].items():
        assert desc["cnd_slots"] == [0, 2] and desc["layout_changed"] is False
        assert not desc["mat_headers_omitted"]
        frame = codec.read_mat(archives.read_bytes(f"{path}::{key}"))
        assert list(frame.color_info) == desc["color_info"]
        assert frame.image().getpixel((0, 0))[2] == (
            0 if key.startswith("one") else 255
        )
    with pytest.raises(ValueError, match="selected source archive"):
        operations.rebuild_library(
            str(folder), str(tmp_path / "wrong.gob"), archive=str(path)
        )
    with pytest.raises(ValueError, match="differs from"):
        wrong = tmp_path / "elsewhere"
        wrong.mkdir()
        (wrong / gob.name).write_bytes(path.read_bytes())
        operations.rebuild_library(
            str(folder),
            str(tmp_path / "wrong.gob"),
            archive=str(wrong / gob.name),
            changed_only=True,
        )
    assert not (tmp_path / "wrong.gob").exists()
    assert archives.read_bytes(source) == gob.read_bytes()


def test_header_data_omitted_is_reported(tmp_path):
    from dataclasses import replace

    cnd = tmp_path / "scene.cnd"
    cnd.write_bytes(level())
    mat = codec.read_mat(archives.read_bytes(f"{cnd}::west_wall.mat"))
    changed = replace(mat, tail=b"surplus")
    target = tmp_path / "new.cnd"
    result = patches.apply_bytes(cnd, target, {"west_wall.mat": changed.to_bytes()})
    assert result["members"]["west_wall.mat"]["mat_headers_omitted"]
    assert cnd.read_bytes() == target.read_bytes()
