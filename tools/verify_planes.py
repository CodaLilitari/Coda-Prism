"""Read-only local corpus check. No source images or paths enter the result."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

from prism import archives, codec, core, planes, recipes


def verify(archive, palette=None):
    counts = Counter()
    errors = []
    with Path(archive).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with archives.open_archive(archive) as lib:
        names = lib.names()
        maps = [n for n in names if n.lower().endswith(".cmp")]
        if palette:
            colors = core.palette_for(palette)
        elif maps:
            name = next((n for n in maps if n.lower().endswith("dflt.cmp")), maps[0])
            colors = codec.read_cmp(lib.read(name))
        else:
            colors = None
        for n in maps:
            data = lib.read(n)
            if codec.read_cmp(data).to_bytes() != data:
                errors.append({"member": n, "error": "CMP round trip"})
            counts["cmp"] += 1
        for n in names:
            if not n.lower().endswith(".mat"):
                continue
            raw = lib.read(n)
            if not raw:
                counts["empty"] += 1
                try:
                    codec.read_mat(raw)
                except ValueError:
                    continue
                errors.append({"member": n, "error": "Accepted an empty MAT"})
                continue
            try:
                mat = codec.read_mat(raw)
                if mat.to_bytes() != raw:
                    raise ValueError("MAT round trip")
                counts["mat"] += 1
                counts[mat.format] += 1
                if mat.version != 50:
                    counts["legacy"] += 1
                    continue
                pal = mat.palette or colors
                for t, texture in enumerate(mat.textures):
                    view = replace(mat, cels=(codec.Cel(texture=t),))
                    render = view.indexed_image if mat.bpp == 8 else view.image
                    for i, old in enumerate(texture.levels):
                        image = render(0, i, pal, light=None)
                        counts["planes"] += 1
                        fmt = mat.format
                        if (
                            mat.bpp > 8
                            and texture.transparent
                            and not codec._resolve(mat.color_info, True)[11]
                        ):
                            fmt = "rgba32"
                        for ext, data in (
                            ("png", core.png(image)),
                            ("bmp", recipes._bitmap(image, fmt)),
                        ):
                            packed = planes.encode_level(mat, texture, i, data, pal, n)
                            if old != packed:
                                errors.append(
                                    {
                                        "member": n,
                                        "texture": t,
                                        "mip": i,
                                        "error": ext + " changed bytes",
                                    }
                                )
                            else:
                                counts[ext] += 1
            except (ValueError, OSError, IndexError, OverflowError) as exc:
                errors.append({"member": n, "error": str(exc)})
    return {
        "archive_sha256": digest,
        "counts": dict(counts),
        "ok": not errors,
        "errors": errors,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archives", type=Path, nargs="+")
    p.add_argument(
        "--palette",
        help="Optional diagnostic palette. Otherwise use dflt.cmp or the first available CMP.",
    )
    args = p.parse_args()
    reports = [verify(file, args.palette) for file in args.archives]
    print(json.dumps(reports, indent=2))
    raise SystemExit(int(not all(r["ok"] for r in reports)))
