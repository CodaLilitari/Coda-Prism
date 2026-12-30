"""Generated fixtures for the links between documents, loose files and editor kits."""

import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from PIL import Image

from prism.archives import write_archive
from prism.codec import Cel, Palette, build_mat, read_mat, solid_mat
from prism.interop import handoff, references


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.mat = self.root / "panel.mat"
        self.kit = self.root / "kit"
        self.cmp = self.root / "day.cmp"
        self.palette = Palette(
            tuple((i, 255 - i, i // 2) for i in range(256)), bytes(range(256)) * 64
        )
        self.cmp.write_bytes(self.palette.to_bytes())
        self.image = Image.new("RGBA", (8, 4), (200, 55, 100, 255))
        self.image.putpixel((1, 2), (50, 45, 67, 0))

    def test_native_handoff_and_refuse_existing(self):
        original = build_mat([self.image], "rgba1555", mips=4).to_bytes()
        self.mat.write_bytes(original)
        report = handoff(self.mat, self.kit)
        self.assertIsNone(report["adaptation"])
        self.assertEqual((self.kit / report["material"]).read_bytes(), original)
        manifest = json.loads((self.kit / "exchange.json").read_text())
        self.assertEqual(len(manifest["cels"][0]["level_sha256"]), 4)
        for name, checksum in manifest["files"].items():
            self.assertEqual(
                hashlib.sha256((self.kit / name).read_bytes()).hexdigest(), checksum
            )
        with self.assertRaises(FileExistsError):
            handoff(self.mat, self.kit)

    def test_tampering_rejected_before_launch(self):
        self.mat.write_bytes(build_mat([self.image], "rgba32").to_bytes())
        handoff(self.mat, self.kit)
        (self.kit / "mat" / self.mat.name).write_bytes(b"changed")
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                str(self.kit / "sith_exchange.py"),
                "red",
                "--executable",
                "no-executable",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("differs from the recorded handoff", proc.stderr)

    def test_opaque_lamps_keep_packed_mips_in_red_order(self):
        frames = [self.image.convert("RGB"), Image.new("RGB", (8, 4), "black")]
        for fmt in ("rgb565", "indexed"):
            original = build_mat(frames, fmt, palette=self.palette, mips=3)
            palette = self.cmp if fmt == "indexed" else None
            for target, order in (("red", (1, 0)), ("both", (1, 0, 1))):
                with self.subTest(fmt=fmt, target=target):
                    cels = tuple(Cel(j, extra=(i, 1, 0)) for i, j in enumerate(order))
                    raw = replace(original, cels=cels).to_bytes()
                    self.mat.write_bytes(raw)
                    kit = self.root / (target + fmt)
                    result = handoff(self.mat, kit, palette, target)
                    self.assertEqual(result["format"], fmt)
                    self.assertTrue(result["adaptation"])
                    self.assertEqual((kit / "original/panel.mat").read_bytes(), raw)
                    self.assertEqual(self.mat.read_bytes(), raw)
                    adapted = read_mat(kit / result["material"])
                    self.assertEqual(adapted.color_info, original.color_info)
                    self.assertEqual(len(adapted.textures), len(order))
                    for i, j in enumerate(order):
                        self.assertEqual(adapted.cels[i].texture, i)
                        self.assertEqual(adapted.cels[i].extra, cels[i].extra)
                        self.assertEqual(adapted.textures[i], original.textures[j])
                    if palette:
                        self.assertEqual(
                            (kit / result["palette"]).read_bytes(), palette.read_bytes()
                        )

    def test_opaque_lamp_path_does_not_strip_alpha_or_flatten_color_cels(self):
        images = [self.image.convert("RGB"), self.image]
        indexed = build_mat(images, "indexed", palette=self.palette)
        for variant, mat in (
            ("keyed", replace(indexed, cels=(Cel(1), Cel(0)))),
            ("mixed", replace(indexed, cels=(Cel(0), Cel(color=80)))),
            ("alpha", replace(build_mat(images, "rgba1555"), cels=(Cel(1), Cel(0)))),
        ):
            with self.subTest(variant=variant):
                self.mat.write_bytes(mat.to_bytes())
                kit = self.root / variant
                report = handoff(self.mat, kit, self.cmp, target="red")
                self.assertEqual(report["format"], "rgba32")
                result = read_mat(kit / report["material"])
                for i in range(2):
                    self.assertEqual(
                        result.image(i).tobytes(),
                        mat.image(i, palette=self.palette).tobytes(),
                    )

    def test_keyed_shared_cels_preserve_every_mip(self):
        mat = build_mat([self.image], "indexed", palette=self.palette, key=7, mips=4)
        mat = replace(mat, cels=(Cel(0), Cel(0)))
        self.mat.write_bytes(mat.to_bytes())
        report = handoff(self.mat, self.kit, self.cmp)
        self.assertTrue(report["adaptation"])
        self.assertEqual(
            (self.kit / "original" / self.mat.name).read_bytes(), self.mat.read_bytes()
        )
        edited = read_mat(self.kit / report["material"])
        self.assertEqual(edited.format, "rgba32")
        self.assertEqual(len(edited.textures), 2)
        for i in range(2):
            for m in range(4):
                self.assertEqual(
                    mat.image(i, m, self.palette).tobytes(),
                    edited.image(i, m).tobytes(),
                )

    def test_color_cells_and_missing_palette(self):
        self.mat.write_bytes(solid_mat([32, 65]).to_bytes())
        with self.assertRaisesRegex(ValueError, "CMP"):
            handoff(self.mat, self.kit)
        self.assertFalse(self.kit.exists())
        report = handoff(self.mat, self.kit, self.cmp)
        editor = read_mat(self.kit / report["material"])
        self.assertEqual(editor.image(1).getpixel((0, 0)), (65, 190, 32, 255))

    def test_24_bit_blender_native_red_adaptation(self):
        self.mat.write_bytes(build_mat([self.image.convert("RGB")], "rgb24").to_bytes())
        for target, expected in (("red", "rgba32"), ("blender", "rgb24")):
            result = handoff(self.mat, self.root / target, target=target)
            self.assertEqual(result["format"], expected)

    def test_package_references_and_handoff(self):
        pack = self.root / "model.goo"
        write_archive(
            pack,
            {
                "mat/water.mat": build_mat(
                    [self.image], "indexed", palette=self.palette
                ).to_bytes(),
                "misc/day.cmp": self.cmp.read_bytes(),
                "3do/test.3do": b"MATERIALS 1\n0: Water.MAT\nFACES 1\n0: 0 0x00\n",
            },
        )
        report = references(f"{pack}::3do/test.3do", pack)
        self.assertEqual(report["references"][0]["matches"], ["mat/water.mat"])
        out = handoff(f"{pack}::mat/water.mat", self.kit, f"{pack}::misc/day.cmp")
        self.assertEqual(out["format"], "indexed")
        self.assertIsNone(out["adaptation"])

    def test_slot_use_across_documents(self):
        (self.root / "mat").mkdir()
        (self.root / "mat" / "stone.mat").touch()
        (self.root / "3do" / "mat").mkdir(parents=True)
        (self.root / "3do" / "mat" / "stone.mat").touch()
        (self.root / "3do" / "part.3do").write_text(
            "MATERIALS 2\n0: STONE.MAT # ignore.mat\n1: Brass.mat\n"
            "FACES 2\n0: 0 0x00\n1: -1 0x00\nFACES 2\n0: 0 0x00\n1: 3 0x00\n"
        )
        (self.root / "place.jkl").write_text(
            "WORLD MATERIALS 4\n0: MAT: Stone.mat 1 1\nEND\n"
            "WORLD SURFACES 1\n0: 0 0x00\n0: 0 0 1\n"
        )
        (self.root / "room.ndy").write_text("material=folder/1/2/brass.mat\n")
        (self.root / "light.cog").write_text("material tile=lamp.mat # a.mat\n")
        report = references(self.root, self.root)
        self.assertEqual(report["documents"], 4)
        self.assertEqual(report["missing"], ["brass.mat", "lamp.mat"])
        self.assertEqual(report["ambiguous"], ["stone.mat"])
        self.assertEqual(
            sorted(r["uses"] for r in report["references"] if "uses" in r), [0, 1, 2]
        )
        self.assertIn("undeclared material slot 3", report["warnings"][0])

    def test_modl_names_and_truncated_table(self):
        model = self.root / "item.3do"
        model.write_bytes(
            struct.pack("<4sI32s32s", b"LDOM", 2, b"tile.mat", b"lamp.mat")
        )
        self.assertEqual(references(model)["references"][1]["offset"], 40)
        model.write_bytes(model.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "Truncated MODL"):
            references(model)


if __name__ == "__main__":
    unittest.main()
