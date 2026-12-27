"""Make the private JK or MotS transparency study or measure its captures.

Requires the owner's original archives. The generated episode includes stock
level data. Keep it in an isolated local game copy and out of source control.
"""

import argparse
import json
import math
import re
from pathlib import Path

import numpy as np
from PIL import Image

from prism import archives, codec, operations
from prism.core import digest, json_bytes, new_directory

# Only modify known adjoin indices on these exact maps.
SCENES = {
    "jk": (
        "m2.jkl",
        "938f8a892bcdc90a7f54f25aed4fd58baba750293c5d01ac2dec68ef170eef9a",
        (747, 756, 757, 758, 759),
        "gob",
    ),
    "mots": (
        "mdm02_freezer.jkl",
        "8585a11a830a12ed01591d86de34c69af154059af5fac1c833016791e36693b6",
        (1933, 1942, 1948),
        "goo",
    ),
}
NAMES = ("pcbase", "full", "slit", "other", "ikey", "ialt", "isolid", "bkey", "blow")


class Scene:
    def __init__(self, document, surfaces):
        self.lines = document.decode("latin1").splitlines()
        self.surfaces = surfaces
        _, vertices = self.table("vertices")
        self.vertices = np.array([list(map(float, v[1:4])) for v in vertices])
        self.first, self.faces = self.table("surfaces")
        self.uv_first, uv = self.table("texture vertices")
        self.uv_count = len(uv)
        self.uv_heading = self.find("^world texture vertices ")
        # Position a tessellated plane relative to the stationary player.
        start = self.lines[self.find(r"^\s*0:\s*walkplayer\s+walkplayer\s+")].split()
        self.eye = np.array(list(map(float, start[3:6])))
        self.eye[2] += 0.037
        yaw = math.radians(float(start[7]))
        self.right = np.array([math.cos(yaw), math.sin(yaw), 0.0])
        begin = self.find("^world materials ")
        self.end = self.find(r"^\s*end\s*$", begin)
        self.index = 1 + max(
            int(v.split(":")[0])
            for v in self.lines[begin : self.end]
            if re.match(r"^\s*\d+:", v)
        )
        if self.index >= int(self.lines[begin].split()[2]):
            raise ValueError("Material table is full")

    def find(self, pattern, start=0):
        return next(
            i
            for i in range(start, len(self.lines))
            if re.search(pattern, self.lines[i], re.IGNORECASE)
        )

    def table(self, name):
        offset = self.find(f"^world {name} ")
        count = int(self.lines[offset].split()[-1])
        first = self.find(r"^\s*0:", offset + 1)
        return first, [line.split() for line in self.lines[first : first + count]]

    def panel(self, name):
        if name == "pcbase":
            return self.lines
        doc = self.lines.copy()
        coordinates = []
        for face_id in self.surfaces:
            fields = self.faces[face_id].copy()
            if int(fields[7]) < 0 or int(fields[4]) != 0:
                raise ValueError("Expected an untextured adjoin")
            fields[1], fields[4], fields[8] = str(self.index), "4", "1.0"
            for i in range(10, 10 + int(fields[9])):
                vertex = int(fields[i].split(",")[0])
                delta = self.vertices[vertex] - self.eye
                u = (delta @ self.right) * 260 + 64
                v = -delta[2] * 260 + 64
                dest = self.uv_count + len(coordinates)
                coordinates.append(f"{dest}: {u:.6f} {v:.6f}")
                fields[i] = f"{vertex},{dest}"
            doc[self.first + face_id] = " ".join(fields)
        doc[self.uv_heading] = (
            f"World texture vertices {self.uv_count + len(coordinates)}"
        )
        pos = self.uv_first + self.uv_count
        doc[pos:pos] = coordinates
        doc.insert(self.end, f"{self.index}: {name}.mat 1.0 1.0")
        return doc


def swatches(root, game, resources):
    rows, cols = np.indices((128, 128))
    mask = ((rows // 32 + cols // 32) % 2) > 0
    results = {}
    for name in NAMES[1:]:
        fmt = {"bkey": "rgb565", "blow": "rgba5551"}.get(
            name, "indexed" if name.startswith("i") else "rgba1555"
        )
        data = np.full((128, 128, 4), [24, 255, 230, 255], np.uint8)
        if name not in ("full", "isolid"):
            data[~mask if name in ("other", "ialt") else mask, 3] = 0
        png = root / "art" / (name + ".png")
        png.parent.mkdir(exist_ok=True)
        Image.fromarray(data).save(png)
        mat = root / "retailprobe" / "mat" / (name + ".mat")
        res = operations.convert(
            [str(png)],
            str(mat),
            profile="custom" if fmt == "rgba5551" else game,
            format=fmt,
            mips=1,
            palette=f"{resources}::misc/cmp/01narsh.cmp" if fmt == "indexed" else None,
        )
        parsed = codec.read_mat(mat)
        if not np.array_equal(data[:, :, 3], np.array(parsed.image().getchannel("A"))):
            raise ValueError(f"{name} no longer matches the source mask")
        results[name] = res["sha256"]
    first, second = [
        (root / "retailprobe" / "mat" / (n + ".mat")).read_bytes()
        for n in ("slit", "other")
    ]
    difference = np.frombuffer(first[140:], "<u2") ^ np.frombuffer(second[140:], "<u2")
    if first[:140] != second[:140] or not np.all(difference == 0x8000):
        raise ValueError("Expected identical headers and complementary high bits")
    return results


def build(game, episode, resources, output):
    file, sha, surfaces, ext = SCENES[game]
    with archives.open_archive(episode) as package:
        raw = package.read("jkl/" + file)
    if digest(raw) != sha:
        raise ValueError(f"Use the unmodified {file} with SHA-256 {sha}")
    scene = Scene(raw, surfaces)
    with new_directory(output) as root:
        files = {}
        lines = [
            f'"Prism alpha test {game}"',
            "TYPE 2 # Multiplayer deathmatch",
            f"SEQ {len(NAMES)}",
        ]
        levels = root / "retailprobe" / "jkl"
        levels.mkdir(parents=True)
        for i, name in enumerate(NAMES):
            jkl = scene.panel(name)
            (levels / (name + ".jkl")).write_bytes(
                ("\r\n".join(jkl) + "\r\n").encode("latin1")
            )
            files[f"jkl/{name}.jkl"] = ("\n".join(jkl) + "\n").encode("latin1")
            lines.append(
                f"{10 * (i + 1)}: 0 {i + 1} LEVEL {name}.jkl 0 0 {((i + 1) % len(NAMES) + 1) * 10} -1"
            )
        files["episode.jk"] = ("\n".join(lines) + "\nend\n").encode()
        archive = root / "episode" / ("prism." + ext)
        archive.parent.mkdir()
        archives.write_archive(archive, dict(sorted(files.items())))
        result = {
            "game": game,
            "source": file,
            "sha256": sha,
            "episode": digest(archive.read_bytes()),
            "materials": swatches(root, game, resources),
        }
        (root / "receipt.json").write_bytes(json_bytes(result))
        return result


def compare(directory):
    def load(name):
        with Image.open(Path(directory) / (name + ".png")) as im:
            if im.size != (1280, 960):
                raise ValueError(f"Expected a 1280 × 960 capture for {name}")
            return np.asarray(im.convert("RGB"), dtype=np.int16)

    def delta(a, b):
        return np.abs(a - b).max(axis=-1)

    def reversals(mask, solid, left, right):
        direct = (delta(left, empty) <= 5) & (delta(right, solid) <= 5)
        inverse = (delta(right, empty) <= 5) & (delta(left, solid) <= 5)
        return int(np.count_nonzero(mask & (direct | inverse)))

    empty, full = load("pcbase"), load("full")
    mask = delta(full, empty) > 40
    result = {"pixels": int(mask.sum()), "tests": {}}
    for name in ("slit", "other", "ikey", "ialt", "isolid", "bkey", "blow"):
        frame = load(name)
        result["tests"][name] = [
            int(np.count_nonzero(mask & (delta(frame, ref) <= 5)))
            for ref in (empty, full)
        ]
    result["reversed"] = reversals(mask, full, load("slit"), load("other"))
    solid = load("isolid")
    indexed = delta(solid, empty) > 40
    result["indexed"] = [
        int(indexed.sum()),
        reversals(indexed, solid, load("ikey"), load("ialt")),
    ]
    if not result["pixels"] or not result["indexed"][0]:
        raise ValueError(
            "A solid panel did not change the scene. Check the camera and mod paths."
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    create = commands.add_parser(
        "build", help="Write a local nine-level episode and private mod folder"
    )
    create.add_argument("game", choices=SCENES)
    create.add_argument("episode", type=Path, help="JK1MP.GOB or JKM_MP.GOO")
    create.add_argument("resources", type=Path, help="Res2.gob or JKMRES.GOO")
    create.add_argument(
        "output", type=Path, help="New directory outside source control"
    )
    create.set_defaults(run=build)
    measure = commands.add_parser("compare", help="Compare nine matched PNG captures")
    measure.add_argument("directory", type=Path)
    measure.set_defaults(run=compare)
    opts = vars(parser.parse_args())
    action = opts.pop("run")
    print(json.dumps(action(**opts), indent=2))
