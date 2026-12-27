"""Independent binary fixtures. No game install or distributable assets required."""

import struct
import tempfile
import unittest
from pathlib import Path

from prism.archives import (
    ArchiveError,
    extract,
    list_members,
    open_archive,
    read_bytes,
    replace_cnd,
    write_archive,
)
from prism.codec import read_mat

RGB565 = (1, 16, 5, 6, 5, 11, 5, 0, 3, 2, 3, 0, 0, 0)
ARGB4444 = (2, 16, 4, 4, 4, 8, 4, 0, 4, 4, 4, 4, 12, 4)


def level_data():
    # Include one sound descriptor, two materials, two cels and a mip chain.
    header = bytearray(1568)
    struct.pack_into("<I", header, 1288, 3)
    struct.pack_into("<III", header, 1364, 1, 2, 2)
    bank = struct.pack("<II48s5sI", 1, 5, b"", b"sound", 77)
    wall = struct.pack("<64s18I", b"wall.mat", 2, 2, 2, 2, *RGB565)
    tile = struct.pack("<64s18I", b"tile.mat", 2, 1, 1, 1, *ARGB4444)
    pixels = struct.pack("<12H", *([0xF800] * 5 + [0x001F] * 5 + [0x00FF, 0xFFFF]))
    data = (
        bank + struct.pack("<I", len(pixels)) + wall + tile + pixels + b"OTHER SECTIONS"
    )
    struct.pack_into("<I", header, 0, 1568 + len(data))
    return bytes(header) + data


class ArchiveTests(unittest.TestCase):
    def test_indy_demo_layouts(self):
        from PIL import Image

        from prism.core import Options, encode

        image = Image.new("RGBA", (8, 4), (255, 0, 0, 255))
        image.putpixel((1, 0), (0, 0, 255, 0))
        for fmt, info in [
            ("rgba5551", (2, 16, 5, 5, 5, 11, 6, 1, 3, 3, 3, 1, 0, 7)),
            ("rgba4444low", (2, 16, 4, 4, 4, 12, 8, 4, 4, 4, 4, 4, 0, 4)),
            ("rgba1555", (2, 16, 5, 5, 5, 10, 5, 0, 3, 3, 3, 1, 15, 7)),
        ]:
            mat, _, report = encode([image], Options(profile="indy", format=fmt))
            self.assertTrue(report["ok"])
            self.assertEqual(mat.color_info, info)
            self.assertFalse(mat.textures[0].transparent)
            self.assertEqual(mat.image(0).getpixel((1, 0)), (0, 0, 255, 0))
            self.assertEqual(mat.image(0).getpixel((0, 0)), (255, 0, 0, 255))

    def test_library_cnd_requires_the_reviewed_materials(self):
        from PIL import Image

        from prism import operations as ops

        write_archive(self.gob, {"ndy/world.cnd": level_data()})
        source = f"{self.gob}::ndy/world.cnd"
        folder = self.root / "work"
        report = ops.export_library(str(self.gob), str(folder))
        self.assertEqual(report["count"], 2)
        wall = folder / "00000-wall" / "texture-001-mip-00.png"
        Image.new("RGB", (2, 2), "green").save(wall)
        result = ops.rebuild_library(
            str(folder), str(self.cnd), level=source, changed_only=True
        )
        self.assertEqual(result["verified"], 1)
        raw = self.cnd.read_bytes()
        self.assertEqual(len(raw), len(level_data()))
        self.assertTrue(raw.endswith(b"OTHER SECTIONS"))
        self.assertEqual(
            len([1 for a, b in zip(raw, level_data(), strict=True) if a != b]), 8
        )
        self.assertEqual(
            read_bytes(f"{self.cnd}::tile.mat"), read_bytes(f"{source}::tile.mat")
        )
        target = self.root / "wrong.cnd"
        with self.assertRaisesRegex(ValueError, "differs from"):
            ops.rebuild_library(str(folder), str(target), level=str(self.cnd))
        self.assertFalse(target.exists())
        report = ops.rebuild_library(str(folder), str(self.root / "loose.gob"))
        self.assertEqual(report["verified"], 2)
        self.assertEqual(
            list_members(self.root / "loose.gob"), ["mat/wall.mat", "mat/tile.mat"]
        )

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.gob = self.root / "package.gob"
        self.cnd = self.root / "level.cnd"

    def test_override_order_and_bytes(self):
        members = {
            "3do/Mat/c0.mat": b"abc",
            "misc/cmp/base.cmp": b"CMP ",
            "3do/a.3do": b"x",
        }
        path = write_archive(self.gob, members)
        self.assertEqual(list_members(path), list(members)[:2])
        self.assertEqual(list_members(path, all_files=True), list(members))
        ref = f"{path}::3DO\\mat\\c0.MAT"
        self.assertEqual(read_bytes(ref), b"abc")
        with self.assertRaises(FileExistsError):
            write_archive(self.gob, members)
        goo = write_archive(self.root / "override.goo", members)
        self.assertEqual(path.read_bytes(), goo.read_bytes())
        self.assertEqual(
            struct.unpack_from("<4sIII", read_bytes(path)), (b"GOB ", 20, 12, 3)
        )
        self.assertEqual(struct.unpack_from("<II", read_bytes(path), 16), (424, 3))
        self.assertIn(b"3do\\Mat\\c0.mat\0", read_bytes(path))
        output = self.root / "work" / "renamed.mat"
        self.assertEqual(extract(ref, output).read_bytes(), b"abc")
        with self.assertRaises(FileExistsError):
            extract(ref, output)
        with self.assertRaises(ArchiveError):
            extract(ref, self.gob, overwrite=True)
        self.assertEqual(read_bytes(ref), b"abc")

    def test_end_directory_and_root_marker(self):
        self.gob.write_bytes(
            struct.pack(
                "<4sII3sIII128s", b"GOB ", 20, 15, b"abc", 1, 12, 3, b"\\item.mat"
            )
        )
        self.assertEqual(read_bytes(f"{self.gob}::ITEM.MAT"), b"abc")

    def test_droidworks_duplicate_image_aliases(self):
        raw = struct.pack("<4sIII", b"GOB ", 20, 12, 3)
        raw += struct.pack("<II128s", 424, 2, b"images\\screen.rle")
        raw += struct.pack("<II128s", 426, 2, b"IMAGES\\SCREEN.rle")
        raw += struct.pack("<II128s", 428, 2, b"mat\\one.mat")
        self.gob.write_bytes(raw + b"ababcd")
        self.assertEqual(
            list_members(self.gob, all_files=True), ["images/screen.rle", "mat/one.mat"]
        )
        self.assertEqual(read_bytes(f"{self.gob}::mat/one.mat"), b"cd")
        self.gob.write_bytes(raw + b"abaccd")
        with self.assertRaises(ArchiveError):
            list_members(self.gob)

    def test_duplicate_or_nonportable_names(self):
        for key in (
            "../a.mat",
            "x/y/../b.mat",
            "C:\\a.mat",
            "//a",
            "a//b",
            "a\0b",
            "." * 2,
            "abc::z",
            "/etc",
            "x" * 128,
            "item.. /a",
            "MAt\\O.MAT",
        ):
            with self.subTest(key=key), self.assertRaises(ArchiveError):
                write_archive(self.gob, {"mat/o.mat": b"one", key: b"two"})
        self.assertFalse(self.gob.exists())

    def test_invalid_directory_and_names(self):
        for count, offset, length, name in (
            (1, 16, 2, b"overlap"),
            (1, 152, 3, b"eof"),
            (1, 152, 1, b"..\\evil.mat"),
            (0xFFFFFFFF, 152, 2, b"huge"),
        ):
            self.gob.write_bytes(
                struct.pack(
                    "<4s5I128s2s", b"GOB ", 20, 12, count, offset, length, name, b"ok"
                )
            )
            with self.assertRaises(ArchiveError):
                list_members(self.gob)

    def test_grim_lab(self):
        source = self.root / "DATA.LAB"
        table = b"test.mat\0test.cmp\0"
        start = 48 + len(table)
        head = struct.pack(
            "<4s11I",
            b"LABN",
            0x10000,
            2,
            len(table),
            0,
            start,
            2,
            0,
            9,
            start + 2,
            3,
            0,
        )
        source.write_bytes(head + table + b"abcdx")
        self.assertEqual(list_members(source), ["test.mat", "test.cmp"])
        self.assertEqual(read_bytes(f"{source}::TEST.CMP"), b"cdx")
        source.write_bytes(head + table + b"abc")
        with self.assertRaises(ArchiveError):
            list_members(source)

    def test_cnd_direct_nested_and_cel_order(self):
        self.cnd.write_bytes(level_data())
        write_archive(
            self.gob, {r"ndy\world.cnd": level_data(), "mat/extra.mat": b"extra"}
        )
        nested = f"{self.gob}::ndy/world.cnd"
        self.assertEqual(
            list_members(self.gob),
            ["ndy/world.cnd::wall.mat", "ndy/world.cnd::tile.mat", "mat/extra.mat"],
        )
        self.assertEqual(list_members(nested), ["wall.mat", "tile.mat"])
        self.assertEqual(read_bytes(nested), level_data())
        with open_archive(self.cnd) as library:
            wall = read_mat(library.read("wall.mat"))
            self.assertEqual(wall.color_info, RGB565)
            self.assertEqual(wall.image(0, 0).getpixel((1, 0)), (255, 0, 0, 255))
            self.assertEqual(wall.image(1, 1).getpixel((0, 0)), (0, 0, 255, 255))
            self.assertEqual(wall.to_bytes(), read_bytes(f"{nested}::WALL.MAT"))
            tile = read_mat(library.read("tile.mat"))
            self.assertEqual(tile.color_info, ARGB4444)
            self.assertEqual(tile.image(0, 0).getpixel((0, 0)), (0, 255, 255, 0))

    def test_same_layout_cnd_patch_keeps_unrelated_data(self):
        original = level_data()
        write_archive(self.gob, {"n.cnd": original})
        source = f"{self.gob}::n.cnd"
        tile = read_bytes(f"{source}::tile.mat")
        changed = tile[:-4] + b"\x11\x22\x33\x44"
        self.assertEqual(replace_cnd(source, {"TILE.MAT": changed}, self.cnd), self.cnd)
        self.assertEqual(read_bytes(f"{self.cnd}::tile.mat"), changed)
        self.assertEqual(read_bytes(source), original)
        self.assertEqual(
            self.cnd.read_bytes(),
            original.replace(b"\xff\x00\xff\xffOTHER", b"\x11\x22\x33\x44OTHER"),
        )
        with self.assertRaises(ArchiveError):
            replace_cnd(self.cnd, {"tile.mat": tile}, self.cnd, overwrite=True)
        with self.assertRaises(ArchiveError):
            replace_cnd(source, {"wall.mat": tile}, self.cnd, overwrite=True)
        self.assertEqual(read_bytes(f"{self.cnd}::tile.mat"), changed)

    def test_invalid_cnd_sizes_with_adjacent_gob_member(self):
        for pos, value in (
            (1288, 2),
            (1368, 0xFFFFFFFF),
            (1568, 0xFFFF),
            (1633, 26),
            (1633, 20),
            (1637 + 76, 9),
        ):
            raw = bytearray(level_data())
            struct.pack_into("<I", raw, pos, value)
            write_archive(
                self.gob,
                {"x.cnd": bytes(raw), "mat/next.mat": b"y" * 100},
                overwrite=True,
            )
            with self.subTest(pos=pos), self.assertRaises(ArchiveError):
                list_members(self.gob)
            self.assertEqual(read_bytes(f"{self.gob}::mat/next.mat"), b"y" * 100)


if __name__ == "__main__":
    unittest.main()
