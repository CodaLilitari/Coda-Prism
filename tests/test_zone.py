import struct
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from prism.archives import list_members, read_bytes, write_archive
from prism.codec import Cel, Material, Texture
from prism.zone import zone


def sample(width=8, height=8):
    tex = Texture(width, height, (bytes([17]) * width * height,))
    return Material(50, 2, (0, 8) + (0,) * 12, (Cel(0),), (tex,)).to_bytes()


class ZoneTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.output = self.base / "CodaPack"
        self.mat = self.base / "wall.mat"
        self.mat.write_bytes(sample())
        self.src = str(self.mat)

    def test_jkweb_oracle(self):
        # Fingerprints of Module.jkMods.lib.packFiles output. See docs/zone.md.
        expected = {
            "jk": "5489d3eb75c678822ffaf6fe8c81355ff52fed1c2f46f6708a173eef70135dcb",
            "mots": "0751a5491e32af61b63a6c398e3ae6640fa406810f449fef0579ae5f6206b25f",
        }
        for game, fingerprint in expected.items():
            report = zone([self.src], str(self.base / game), game=game)
            self.assertEqual(report["mod_fingerprint"], fingerprint)

    def test_two_games_stage_only_selected_files(self):
        self.mat.with_suffix(".txt").write_text("outside selection")
        source = write_archive(
            self.base / "source.gob",
            {"mat/arch.mat": sample(4), "misc/file.txt": b"outside selection"},
        )
        sources = [self.src, f"{source}::mat/arch.mat"]
        fingerprints = []
        for game, ext in (("jk", "gob"), ("mots", "goo")):
            directory = self.base / game
            result = zone(sources, str(directory), game=game, folder="3do/mat")
            leaf = f"prism.{ext}"
            archive = directory / leaf
            self.assertEqual(list(directory.iterdir()), [archive])
            self.assertEqual(
                list_members(archive, all_files=True),
                ["3do/mat/arch.mat", "3do/mat/wall.mat"],
            )
            self.assertEqual(read_bytes(f"{archive}::3do/mat/arch.mat"), sample(4))
            self.assertEqual(read_bytes(f"{archive}::3do/mat/wall.mat"), sample())
            self.assertEqual(result["verified"], 2)
            self.assertFalse(result["transferred"])
            self.assertEqual(
                result["members"][0]["sha256"], sha256(sample(4)).hexdigest()
            )
            self.assertEqual(result["members"][1]["format"], "indexed")
            # Independently construct the one-file JKZone mod in memory.
            blob = archive.read_bytes()
            self.assertEqual(result["bytes"], len(blob))
            self.assertEqual(result["sha256"], sha256(blob).hexdigest())
            wrapper = (
                b"GOB \x14\0\0\0"
                + struct.pack("<I", 12 + len(blob))
                + blob
                + b"\x01\0\0\0\x0c\0\0\0"
                + struct.pack("<I", len(blob))
                + leaf.encode().ljust(128, b"\0")
            )
            self.assertEqual(result["mod_fingerprint"], sha256(wrapper).hexdigest())
            fingerprints.append(result["mod_fingerprint"])
            repeat = zone(
                sources[::-1],
                str(self.base / f"{game}_repeat"),
                game=game,
                folder="3do/mat",
            )
            self.assertEqual(repeat["mod_fingerprint"], result["mod_fingerprint"])
        self.assertNotEqual(*fingerprints)

    def test_reject_mixed_or_unshareable_inputs(self):
        for bad in (
            [],
            [self.src] * 2,
            ["foo.png"],
            ["bad?.mat"],
            [".hide.mat"],
            ["NUL.mat"],
            ["é.mat"],
            ["A" * 121 + ".mat"],
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                zone(bad, str(self.output))
        for option in (
            {"pack_name": ".."},
            {"pack_name": "a/b"},
            {"game": "other"},
            {"pack_name": "con"},
            {"folder": "../mat"},
            {"folder": "3do\\mat"},
        ):
            with self.subTest(option=option), self.assertRaises(ValueError):
                zone([self.src], str(self.output), **option)
        with self.assertRaises(ValueError):
            zone([self.src], str(self.base / "space here"))
        self.assertFalse(self.output.exists())

    def test_bad_mat_or_transfer_budget_fails_before_publish(self):
        for data in (sample(3, 5), sample() + b"unexpected tail", b"MAT "):
            self.mat.write_bytes(data)
            with self.assertRaises(ValueError):
                zone([self.src], str(self.output))
            self.assertFalse(self.output.exists())
        self.mat.write_bytes(sample())
        with (
            patch("prism.zone._MAX_BYTES", len(sample()) + 151),
            self.assertRaises(ValueError),
        ):
            zone([self.src], str(self.output))
        with patch("prism.zone._MAX_ENTRIES", 0), self.assertRaises(ValueError):
            zone([self.src], str(self.output))
        self.assertFalse(self.output.exists())
        with patch("prism.zone._MAX_BYTES", len(sample()) + 152):
            zone([self.src], str(self.output))
        before = (self.output / "prism.gob").read_bytes()
        with self.assertRaises(FileExistsError):
            zone([self.src], str(self.output))
        self.assertEqual((self.output / "prism.gob").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
