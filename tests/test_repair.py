import hashlib
import struct
import tempfile
import unittest
from pathlib import Path

from prism.archives import list_members, read_bytes, write_archive
from prism.codec import Cel, Material, Texture, read_mat
from prism.repair import repair


def material():
    layout = (1, 16, 5, 6, 5, 11, 5, 0, 3, 2, 3, 0, 0, 0)
    tex = Texture(32, 64, tuple(bytes([m]) * (4096 // 4**m) for m in range(4)))
    # Deliberately mix a color cel and two views of a shared texture.
    return Material(50, 2, layout, (Cel(0), Cel(None, 19), Cel(0)), (tex,)).to_bytes()


class RepairTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.src, self.out = base / "original.mat", base / "repaired.mat"
        self.gob, self.goo = base / "old.gob", base / "new.goo"

    def test_count_only_and_receipts(self):
        data = material()[:-320]
        self.src.write_bytes(data)
        with self.assertRaises(ValueError):
            read_mat(data)
        plan = repair(self.src, self.out, dry_run=True)
        self.assertTrue(plan["ok"])
        self.assertFalse(self.out.exists())
        self.assertEqual(plan["repairable"], 1)
        done = repair(self.src, self.out)
        self.assertEqual(done["verified"], 1)
        self.assertEqual(done["changes"], plan["changes"])
        self.assertEqual(self.src.read_bytes(), data)
        output = self.out.read_bytes()
        entry = done["changes"][0]
        offset = 76 + 40 + 24 + 40 + 20
        self.assertEqual(entry["count_offset"], offset)
        self.assertEqual((entry["declared"], entry["present"]), (4, 2))
        self.assertEqual(entry["source_sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(entry["output_sha256"], hashlib.sha256(output).hexdigest())
        self.assertEqual(
            output, data[:offset] + struct.pack("<I", 2) + data[offset + 4 :]
        )
        self.assertEqual(read_mat(output).to_bytes(), output)
        with self.assertRaises(FileExistsError):
            repair(self.src, self.out)

    def test_archive_emits_only_corrected_members(self):
        raw = material()
        write_archive(
            self.gob,
            {
                "mat/ok.mat": raw,
                "3do/mat/hero.mat": raw[:-64],
                "mat/light.mat": raw[:-1344],
                "other.3do": b"model",
            },
        )
        result = repair(self.gob, self.goo)
        self.assertTrue(result["ok"])
        self.assertEqual(result["unchanged"], 1)
        self.assertEqual(result["verified"], 2)
        self.assertEqual(
            list_members(self.goo, all_files=True),
            ["3do/mat/hero.mat", "mat/light.mat"],
        )
        for name, count in (("3do/mat/hero.mat", 3), ("mat/light.mat", 1)):
            self.assertEqual(
                len(read_mat(read_bytes(f"{self.goo}::{name}")).textures[0].levels),
                count,
            )
        single = repair(f"{self.gob}::mat/light.mat", self.out)
        self.assertEqual(single["verified"], 1)
        self.assertEqual(
            self.out.read_bytes(), read_bytes(f"{self.goo}::mat/light.mat")
        )

    def test_no_guesswork_no_partial_output(self):
        raw = material()
        write_archive(
            self.gob,
            {
                "possible.mat": raw[:-64],
                "partial.mat": raw[:-1],
                "incomplete.mat": raw[:19],
            },
        )
        report = repair(self.gob, self.goo)
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["issues"]), 2)
        self.assertEqual(report["repairable"], 1)
        self.assertFalse(report["written"])
        self.assertFalse(self.goo.exists())
        for entry in (
            raw[:100],
            raw[:-65],
            raw[:8] + struct.pack("<I", 3) + raw[12:-64],
            raw[:16] + struct.pack("<I", 2) + raw[20:-64],
        ):
            self.src.write_bytes(entry)
            self.assertFalse(repair(self.src, self.out)["ok"])
            self.assertFalse(self.out.exists())

    def test_noop_and_output_type(self):
        self.src.write_bytes(material())
        report = repair(self.src, self.out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["unchanged"], 1)
        self.assertFalse(self.out.exists())
        with self.assertRaises(ValueError):
            repair(self.src, self.goo)
        with self.assertRaises(FileExistsError):
            repair(self.src, self.src)


if __name__ == "__main__":
    unittest.main()
