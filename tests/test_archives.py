"""Independent binary fixtures. No game install or distributable assets required."""

import hashlib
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

        opening = bytearray(level_data())
        opening[1220:1231] = b"00_cyn.cnd\0"
        write_archive(self.gob, {"ndy/world.cnd": bytes(opening)})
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
        self.assertEqual(
            result["openjedaii"]["arguments"],
            {"level_sha256": hashlib.sha256(raw).hexdigest()},
        )
        self.assertEqual(len(raw), len(level_data()))
        self.assertTrue(raw.endswith(b"OTHER SECTIONS"))
        self.assertEqual(
            len([1 for a, b in zip(raw, opening, strict=True) if a != b]), 8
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


class CopyTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image

        from prism.core import Options, encode

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tile = encode(
            [Image.new("RGBA", (8, 4), "teal")],
            Options(profile="indy", format="rgba5551", mips=3),
        )[0].to_bytes()
        self.wall = encode(
            [Image.new("RGB", (1, 1), "black")] * 2,
            Options(profile="indy", format="rgb565", mips=1),
        )[0].to_bytes()
        self.src = self.root / "old.gob"
        self.dest = self.root / "new.gob"
        self.key = "ndy/world.cnd::tile.mat"
        self.original = level_data()

    def test_multiple_cnds_and_standalone_restore(self):
        from prism.patches import apply_bytes

        data = {
            "loose.mat": self.tile,
            "ndy/world.cnd": self.original,
            "ndy/static.cnd": self.original,
            "final.txt": b"last",
        }
        write_archive(self.src, data)
        assets = {
            self.key: self.tile,
            "ndy/world.cnd::wall.mat": self.wall,
            "ndy/static.cnd::wall.mat": self.wall,
            "loose.mat": self.wall,
        }
        before = self.src.read_bytes()
        originals = {k: read_bytes(f"{self.src}::{k}") for k in assets}
        with self.assertRaisesRegex(ArchiveError, "relayout"):
            apply_bytes(self.src, self.dest, assets)
        plan = apply_bytes(self.src, self.dest, assets, relayout=True, dry_run=True)
        self.assertFalse(self.dest.exists())
        self.assertEqual(plan["members"][self.key]["after"], [8, 4, 1, 3])
        result = apply_bytes(
            self.src,
            self.dest,
            dict(reversed(list(assets.items()))),
            relayout=True,
            expected_plan=plan["plan_sha256"],
        )
        self.assertEqual(result["verified"], 4)
        self.assertEqual(result["sha256"], plan["planned_sha256"])
        self.assertEqual(result["plan_sha256"], plan["plan_sha256"])
        self.assertEqual(self.src.read_bytes(), before)
        self.assertEqual(self.dest.stat().st_size, plan["bytes"])
        inner = read_bytes(f"{self.dest}::ndy/world.cnd")
        self.assertEqual(len(inner), len(self.original) + 64)
        self.assertEqual(len(inner), struct.unpack_from("<I", inner)[0])
        self.assertEqual(inner[4:1633], self.original[4:1633])
        self.assertTrue(inner.endswith(b"OTHER SECTIONS"))
        self.assertEqual(read_bytes(f"{self.dest}::final.txt"), b"last")
        self.assertEqual(read_bytes(f"{self.dest}::{self.key}"), self.tile)
        self.assertEqual(
            read_bytes(f"{self.dest}::ndy/static.cnd::tile.mat"),
            read_bytes(f"{self.src}::ndy/static.cnd::tile.mat"),
        )
        restored = self.root / "back.gob"
        apply_bytes(self.dest, restored, originals, relayout=True)
        self.assertEqual(restored.read_bytes(), before)

    def test_openjedaii_handoff_requires_a_verified_loose_canyonlands(self):
        from prism.operations import patch_cnd
        from prism.patches import apply_bytes

        level = bytearray(self.original)
        level[1220:1231] = b"00_CYN.CND\0"
        write_archive(self.src, {"ndy/world.cnd": bytes(level)})
        source = f"{self.src}::ndy/world.cnd"
        tile = self.root / "tile.mat"
        tile.write_bytes(self.tile)
        dest = self.root / "edited.cnd"
        files = {"tile.mat": str(tile)}
        plan = patch_cnd(source, str(dest), files, relayout=True, dry_run=True)
        self.assertNotIn("openjedaii", plan)
        self.assertFalse(dest.exists())
        result = patch_cnd(
            source, str(dest), files, relayout=True, expected_plan=plan["plan_sha256"]
        )
        sha = hashlib.sha256(dest.read_bytes()).hexdigest()
        self.assertEqual(sha, plan["planned_sha256"])
        self.assertEqual(
            result["openjedaii"],
            {"tool": "indy_run", "arguments": {"level_sha256": sha}},
        )
        self.assertNotEqual(sha, result["plan_sha256"])
        self.assertNotEqual(sha, result["members"]["tile.mat"]["pixel_sha256"])

        # Rebuilding a GOB does not yield a directly usable level.
        nested = apply_bytes(self.src, self.dest, {self.key: self.tile}, relayout=True)
        self.assertNotIn("openjedaii", nested)

    def test_openjedaii_handoff_for_each_campaign_level(self):
        from prism.patches import apply_bytes

        # Engine mission order includes the Jeep level before Teotihuacan.
        names = (
            "00_cyn",
            "01_bab",
            "02_riv",
            "03_shs",
            "05_lag",
            "06_vol",
            "07_tem",
            "16_jep",
            "08_teo",
            "09_olv",
            "10_sea",
            "11_pyr",
            "12_sol",
            "13_nub",
            "14_inf",
            "15_aet",
            "17_pru",
        )
        for name in names:
            level = name + ".cnd"
            with self.subTest(level=level):
                source = self.root / "working.cnd"
                raw = bytearray(self.original)
                field = ("ndy\\" + level.upper()).encode("ascii")
                raw[1220:1284] = field.ljust(64, b"\0")
                source.write_bytes(raw)
                dest = self.root / "playtest copy.cnd"
                result = apply_bytes(
                    source, dest, {"tile.mat": self.tile}, relayout=True, overwrite=True
                )
                args = {"level_sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
                if level != "00_cyn.cnd":
                    args["level"] = level
                self.assertEqual(
                    result["openjedaii"], {"tool": "indy_run", "arguments": args}
                )

    def test_openjedaii_handoff_checks_the_header_not_the_filename(self):
        from prism.patches import apply_bytes

        dest = self.root / "00_cyn.cnd"
        for index, field in enumerate(
            (b"01_lag.cnd\0", b"00_cyn.cndX", b"00_cyn.cnd\0")
        ):
            with self.subTest(field=field):
                source = self.root / f"source-{index}.cnd"
                raw = bytearray(self.original)
                raw[1220:1231] = field
                if index == 2:
                    struct.pack_into("<I", raw, 0, len(raw) + 1)
                source.write_bytes(raw)
                result = apply_bytes(
                    source,
                    dest,
                    {"tile.mat": read_bytes(f"{source}::tile.mat")},
                    overwrite=True,
                )
                self.assertNotIn("openjedaii", result)

    def test_resize_cnd_only(self):
        from prism.operations import patch_cnd

        write_archive(self.src, {"world.cnd": self.original})
        path = self.root / "new.cnd"
        src = f"{self.src}::world.cnd"
        tile = self.root / "new.mat"
        tile.write_bytes(self.tile)
        plan = patch_cnd(
            src, str(path), {"tile.mat": str(tile)}, relayout=True, dry_run=True
        )
        self.assertFalse(path.exists())
        report = patch_cnd(src, str(path), {"tile.mat": str(tile)}, relayout=True)
        self.assertEqual(report["bytes"], plan["bytes"])
        self.assertEqual(read_bytes(f"{path}::tile.mat"), self.tile)
        with self.assertRaises(FileExistsError):
            patch_cnd(src, str(path), {"tile.mat": str(tile)}, relayout=True)

    def test_cnd_empty_reference_and_opaque_tail(self):
        from prism.patches import apply_bytes

        data = bytearray(self.original)
        struct.pack_into("<II", data, 1368, 3, 3)
        record = struct.pack("<64s18I", b"ref.mat", 0, 0, 0, 0, *RGB565)
        data[1637:1637] = record
        struct.pack_into("<I", data, 0, len(data))
        write_archive(self.src, {"ndy/world.cnd": bytes(data)})
        apply_bytes(self.src, self.dest, {self.key: self.tile}, relayout=True)
        block = read_bytes(f"{self.dest}::ndy/world.cnd")
        self.assertEqual(block[1637 : 1637 + 136], record)
        self.assertEqual(read_bytes(f"{self.dest}::{self.key}"), self.tile)
        self.assertEqual(struct.unpack_from("<I", block, 1633)[0], 104)

    def test_trailing_directory_aliases_and_padding(self):
        from prism.patches import apply_bytes

        n = len(self.wall)
        opaque = b"footer with unrecognised fields"
        # Directory follows both identical copies. A first and last gap must survive.
        data = b"XY" + self.wall + b"*" + self.wall + b"end"
        rows = [
            (14, n, b"Mat\\h.mat"),
            (15 + n, n, b"MAT/h.mat"),
            (15 + 2 * n, 3, b"help.txt"),
        ]
        header = struct.pack("<4sII", b"GOB ", 20, 12 + len(data))
        table = struct.pack("<I", 3) + b"".join(
            struct.pack("<II128s", *r) for r in rows
        )
        original = header + data + table + opaque
        self.src.write_bytes(original)
        apply_bytes(self.src, self.dest, {"mat/h.mat": self.tile})
        edited = self.dest.read_bytes()
        self.assertEqual(edited[12:14], b"XY")
        self.assertTrue(edited.endswith(opaque))
        self.assertEqual(edited.count(self.tile), 2)
        self.assertEqual(read_bytes(f"{self.dest}::help.txt"), b"end")
        restored = self.root / "back.gob"
        apply_bytes(self.dest, restored, {"mat/h.mat": self.wall})
        self.assertEqual(restored.read_bytes(), original)

    def test_lab_name_table_and_flags(self):
        from prism import droid
        from prism.patches import apply_bytes

        study = droid.load_part("sample:hatch")
        tex = study.base.to_bytes()
        pal = study.palette.to_bytes()
        src, dest = self.root / "original.lab", self.root / "new.lab"
        names = b"Panel.MAT\0test.cmp\0TEXT.TXT\0"
        p = 64 + len(names)
        header = struct.pack("<4sIII", b"LABN", 65536, 3, len(names))
        rows = struct.pack(
            "<12I",
            0,
            p,
            len(tex),
            7,
            10,
            p + len(tex),
            len(pal),
            23,
            19,
            p + len(tex) + len(pal),
            4,
            9,
        )
        src.write_bytes(header + rows + names + tex + pal + b"TEST")
        other = study.variant.to_bytes()
        apply_bytes(
            src, dest, {"panel.mat": other, "test.cmp": pal + b"!"}, profile="grim"
        )
        self.assertEqual(read_bytes(f"{dest}::Panel.MAT"), other)
        self.assertEqual(read_bytes(f"{dest}::text.txt"), b"TEST")
        self.assertEqual(dest.read_bytes()[64:p], names)
        out = self.root / "back.lab"
        apply_bytes(dest, out, {"Panel.MAT": tex, "test.cmp": pal}, profile="grim")
        self.assertEqual(src.read_bytes(), out.read_bytes())

    def test_reject_stale_or_incompatible(self):
        from prism.codec import solid_mat
        from prism.patches import apply_bytes

        write_archive(
            self.src,
            {"ndy/world.cnd": self.original, "text": b"other", "loose.mat": self.tile},
        )
        for edits in (
            {self.key: self.wall},
            {self.key: solid_mat([1]).to_bytes()},
            {self.key: self.tile, self.key.upper(): self.tile},
            {"text": self.tile},
            {"missing.mat": self.wall},
            {"loose.mat": b"not a material"},
            {},
        ):
            with self.subTest(keys=list(edits)), self.assertRaises(ValueError):
                apply_bytes(self.src, self.dest, edits, relayout=True)
            self.assertFalse(self.dest.exists())
        with self.assertRaisesRegex(ArchiveError, "changed"):
            apply_bytes(
                self.src,
                self.dest,
                {self.key: self.tile},
                expected={self.key: "stale"},
                relayout=True,
            )
        self.assertFalse(self.dest.exists())

    def test_plan_guards_both_replaced_and_unchanged_bytes(self):
        from prism.patches import apply_bytes

        write_archive(
            self.src,
            {"wall.mat": self.wall, "prop.mat": self.tile, "opaque.bin": b"old"},
        )
        assets = {"wall.mat": self.tile}
        raw = self.src.read_bytes()
        plan = apply_bytes(self.src, self.dest, assets, dry_run=True)
        token = plan["plan_sha256"]
        # A changed input must be detected even when it is about to be replaced
        # and the resulting bytes would be indistinguishable.
        self.assertIn(self.wall, raw)
        for updated in (
            raw.replace(self.wall, self.wall[:-1] + b"!", 1),
            raw[:-1] + b"?",
        ):
            self.src.write_bytes(updated)
            with self.assertRaisesRegex(ArchiveError, "plan changed"):
                apply_bytes(self.src, self.dest, assets, expected_plan=token)
        self.src.write_bytes(raw)
        with self.assertRaisesRegex(ArchiveError, "plan changed"):
            apply_bytes(
                self.src, self.dest, {"wall.mat": self.wall}, expected_plan=token
            )
        self.assertEqual(list(self.root.iterdir()), [self.src])
        different = self.root / "elsewhere.gob"
        actual = apply_bytes(self.src, different, assets, expected_plan=token)
        self.assertEqual(actual["sha256"], plan["planned_sha256"])

    def test_disk_readback_failure_never_publishes(self):
        from unittest.mock import patch

        from prism import patches

        write_archive(self.src, {"panel.mat": self.wall})
        write = patches._write

        def wrong(*args):
            checksum = write(*args)
            args[1].seek(-1, 2)
            args[1].write(b"\xff")
            return checksum

        with patch.object(patches, "_write", wrong), self.assertRaises(ArchiveError):
            patches.apply_bytes(self.src, self.dest, {"panel.mat": self.tile})
        self.assertEqual(list(self.root.iterdir()), [self.src])


if __name__ == "__main__":
    unittest.main()
