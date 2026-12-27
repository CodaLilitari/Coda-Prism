"""Create local marker fixtures for the controlled checks in docs/runtime.md."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from prism import operations as ops
from prism.core import new_directory


def generate(output, jk, mots):
    art = Image.new("RGB", (128, 128), (25, 236, 244))
    pen = ImageDraw.Draw(art)
    for x in (0, 64):
        for y in (0, 64):
            pen.rectangle((x, y, x + 31, y + 31), fill=(244, 23, 217))
            pen.rectangle((x + 32, y + 32, x + 63, y + 63), fill=(244, 23, 217))
            pen.rectangle((x + 23, y + 23, x + 40, y + 40), fill=(255, 206, 7))
    results = {}
    with new_directory(output) as root:
        marker = root / "marker.png"
        art.save(marker)
        for game, name, cm, library in [
            ("jk", "01wblkhd.mat", "01narsh.cmp", jk),
            ("mots", "06wcon1b.mat", "06baron.cmp", mots),
        ]:
            for fmt in ("indexed", "rgb565"):
                key = f"{game}_{fmt}"
                path = str(root / "materials" / key / name)
                pal = f"{library}::misc/cmp/{cm}" if fmt == "indexed" else None
                mat = ops.convert(
                    [str(marker)], path, profile=game, format=fmt, palette=pal
                )
                package = ops.zone([path], str(root / key), game=game)
                results[key] = {"mat": mat["sha256"], "package": package["sha256"]}
        from prism.core import digest

        path = str(root / "materials/jk_1555/01wblkhd.mat")
        flagged = ops.convert(
            [str(marker)], path, profile="fork", format="rgb5551", mips=4
        )
        results["jk_1555"] = {
            "mat": flagged["sha256"],
            "package": ops.zone([path], str(root / "jk_1555"))["sha256"],
        }
        source = f"{jk}::mat/01wblkhd.mat"
        cmp = f"{jk}::misc/cmp/01narsh.cmp"
        for case in ("positive", "negative"):
            dest = root / ("jkgm_" + case)
            ops.overrides(
                source,
                str(dest),
                cmp,
                albedo=str(marker),
                matching="signature",
                name="PrismProof",
            )
            file = dest / "jkgm/materials/PrismProof/metadata.json"
            data = file.read_bytes()
            sig = json.loads(data)["materials"][0]["replaces_signatures"][0]
            if case == "negative":
                # Change one nibble of the reference. Neither control has a path fallback.
                new = sig[:-1] + format(int(sig[-1], 16) ^ 1, "x")
                data = data.replace(sig.encode(), new.encode(), 1)
                file.write_bytes(data)
            audit = ops.jkgm_coverage(str(dest), source, cmp, targets=["fork"])
            if audit["ok"] != (case == "positive"):
                raise ValueError("Unexpected replacement binding")
            results[case] = {
                "metadata_sha256": digest(data),
                "source_signature": sig,
                "match": audit["targets"]["fork"]["scenes"][0]["matches"][0]["match"],
            }
        zone = ops.zone_bake(
            str(root / "jkgm_positive"),
            {"mat/01wblkhd.mat": source},
            str(root / "zone_fallback"),
            palette=cmp,
        )
        if zone["sha256"] != results["jk_rgb565"]["package"]:
            raise ValueError("Mismatch between the baked and direct marker")
        results["zone_fallback"] = {
            "package": zone["sha256"],
            "fingerprint": zone["mod_fingerprint"],
        }

        large = root / "large.png"
        art.resize((512, 512), Image.Resampling.NEAREST).save(large)
        path = str(root / "materials/jk_extended/01wblkhd.mat")
        mat = ops.convert([str(large)], path, profile="fork", format="rgb565", mips=10)
        archive = root / "jk_extended/long.gob"
        archive.parent.mkdir()
        ops.pack(str(archive), {"mat/01wblkhd.mat": path})
        results["jk_extended"] = {
            "mat": mat["sha256"],
            "package": digest(archive.read_bytes()),
        }
        (root / "hashes.json").write_text(
            json.dumps(results, indent=2), encoding="utf-8"
        )
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    parser.add_argument("--jk", type=Path, required=True)
    parser.add_argument("--mots", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(generate(args.output, args.jk, args.mots), indent=2))
