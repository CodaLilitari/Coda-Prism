"""Opt-in regression for an installed RED and Blender-Sith. Run from source."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops

from prism.codec import Palette, build_mat, read_cmp, read_mat, solid_mat
from prism.interop import handoff


def fixtures(folder):
    palette = Palette(
        tuple((n, 255 - n, n // 2) for n in range(256)), bytes(range(256)) * 64
    )
    cmp = folder / "synthetic.cmp"
    cmp.write_bytes(palette.to_bytes())
    a = Image.new("RGBA", (16, 8), (100, 155, 50, 255))
    a.putpixel((2, 3), (0, 255, 0, 0))
    b = Image.new("RGBA", (16, 8), (200, 55, 100, 255))
    b.putpixel((4, 5), (50, 90, 150, 85))
    cases = {
        "indexed": build_mat([a, b], "indexed", palette=palette, mips=4),
        "key5": build_mat([a, b], "indexed", palette=palette, key=5, mips=4),
        "rgb24": build_mat([b.convert("RGB")], "rgb24", mips=4),
        "solid": solid_mat([22, 23]),
        "rgba1555": build_mat([a, b], "rgba1555", mips=4),
        "rgba4444": build_mat([a, b], "rgba4444", mips=4),
        "rgba32": build_mat([a, b], "rgba32", mips=4),
        "rgb565": build_mat([a.convert("RGB")], "rgb565", mips=4),
    }
    for name, mat in cases.items():
        source = folder / f"{name}.mat"
        source.write_bytes(mat.to_bytes())
        yield source, cmp if mat.bpp == 8 else None


def compare(args, work, source, cmp):
    script = work / "kit" / "sith_exchange.py"
    kit = handoff(source, script.parent, cmp)

    def execute(*command):
        completed = subprocess.run(
            [*command], check=False, capture_output=True, timeout=120
        )
        if completed.returncode:
            raise RuntimeError(
                (completed.stderr + completed.stdout)[-2048:].decode(errors="replace")
            )
        return next(
            json.loads(s[15:])
            for s in completed.stdout.splitlines()
            if s.startswith(b"PRISM_EXCHANGE ")
        )

    png = work / "png"
    scene = work / "packed.blend"
    before = work / "before.mat"
    after = work / "after.mat"
    red = execute(
        sys.executable,
        "-I",
        "-B",
        script,
        "red",
        "--executable",
        args.red,
        "--png-dir",
        png,
    )
    if args.blender:
        runner = [
            args.blender,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            script,
            "--",
        ]
    else:
        runner = [args.python, "-I", "-B", script]
    runner.extend(["blender", "--addon", args.addon])
    if args.bpy_site:
        runner.extend(["--bpy-site", args.bpy_site])
    direct = execute(*runner, "--save-blend", scene, "--return-mat", before)
    reopened = execute(*runner, "--edited", scene, "--return-mat", after)
    material = read_mat(source)
    palette = read_cmp(cmp) if cmp else None
    returned = [read_mat(p) for p in (before, after)]
    errors = []
    for i in range(len(material.cels)):
        reference = material.image(i, palette=palette, light=None)
        with Image.open(png / f"cel-{i:04}.png") as image:
            results = [image.convert("RGBA"), *(m.image(i) for m in returned)]
        if any(im.size != reference.size for im in results):
            raise ValueError("Editor changed dimensions")
        errors.append(
            {
                name: [
                    high
                    for _, high in ImageChops.difference(reference, im).getextrema()
                ]
                for name, im in zip(("red", "direct", "reopened"), results)
            }
        )
    return {
        "file": source.name,
        "kit": kit,
        "red": red,
        "direct": direct,
        "reopened": reopened,
        "max_rgba_error": errors,
        "exact": all(not any(r) for e in errors for r in e.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--red", required=True, type=Path)
    parser.add_argument("--addon", required=True, type=Path)
    parser.add_argument(
        "--blender", type=Path, help="Blender executable instead of standalone bpy"
    )
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--bpy-site", type=Path)
    parser.add_argument("--source", type=Path, help="Additional loose MAT to compare")
    parser.add_argument("--palette", type=Path, help="CMP for the additional loose MAT")
    parser.add_argument(
        "--report", type=Path, required=True, help="New private JSON receipt"
    )
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Please choose a new report path")
    with tempfile.TemporaryDirectory(prefix="prism-consumers-") as scratch:
        folder = Path(scratch)
        cases = list(fixtures(folder))
        if args.source:
            cases.append((args.source, args.palette))
        results = [
            compare(args, folder / str(i), *case) for i, case in enumerate(cases)
        ]
    report = {
        "scratch_retained": False,
        "source_file": str(args.source) if args.source else None,
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "results": results,
        "exact": all(r["exact"] for r in results),
    }
    with args.report.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    for r in results:
        print(r["file"], "Exact" if r["exact"] else r["max_rgba_error"])
    return 0 if report["exact"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
