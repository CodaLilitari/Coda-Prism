"""Run from a Prism exchange kit, using Python or Blender's --python option."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def member(manifest, field, suffix):
    name = manifest[field]
    path = (KIT / name).resolve(strict=True)
    if (
        not path.is_relative_to(KIT)
        or path.suffix.lower() != suffix
        or not path.is_file()
    ):
        raise ValueError(f"Invalid {field} path")
    if digest(path) != manifest["files"][name]:
        raise ValueError(
            f"{field} differs from the recorded handoff. Prepare a new kit."
        )
    return path


def fresh(path, suffix=None):
    if path is None:
        return None
    path = path.absolute()
    if path.exists() or path.is_symlink() or (suffix and path.suffix.lower() != suffix):
        raise ValueError(f"Choose a new {suffix or 'directory'} path, currently {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def red(args, manifest, material, palette):
    exe = args.executable.resolve(strict=True)
    png = fresh(args.png_dir)

    def call(command, *values):
        proc = subprocess.run(
            [str(exe), command, str(material), *map(str, values)],
            cwd=exe.parent,
            check=False,
            capture_output=True,
            timeout=60,
        )
        if proc.returncode:
            raise RuntimeError(
                (proc.stdout or proc.stderr)[:2048].decode(errors="replace")
            )
        result = json.loads(proc.stdout)
        if not result.get("ok"):
            raise RuntimeError(f"RED failed during {command}")
        return result

    inspected = call("mat-inspect")
    actual = [(c["width"], c["height"], c["mipmaps"]) for c in inspected["cels"]]
    expected = [
        (c["width"], c["height"], len(c["level_sha256"])) for c in manifest["cels"]
    ]
    if actual != expected:
        raise ValueError("RED reports different cel dimensions or mip counts")
    result = {
        "executable": str(exe),
        "executable_sha256": digest(exe),
        "inspection": inspected,
    }
    if png:
        exports = {}
        with tempfile.TemporaryDirectory(dir=png.parent, prefix=".prism-") as temp:
            folder = Path(temp) / "png"
            folder.mkdir()
            for i in range(len(expected)):
                path = folder / f"cel-{i:04}.png"
                call("mat-export-png", path, i, *([palette] if palette else []))
                exports[path.name] = digest(path)
            folder.rename(png)
        result.update(png_dir=str(png), png_sha256=exports)
    return result


def blender(args, manifest, material, palette):
    addon = args.addon.resolve(strict=True)
    if addon.name != "sith" or not (addon / "material" / "mat.py").is_file():
        raise ValueError("--addon must point to the sith add-on directory")
    if args.bpy_site:
        sys.path.insert(0, str(args.bpy_site.resolve(strict=True)))
    sys.path.insert(0, str(addon.parent))
    import bpy
    import sith
    from sith.material import mat, matExporter
    from sith.material.cmp import ColorMap

    if Path(sith.__file__).resolve().parent != addon:
        raise RuntimeError(
            "A different Blender-Sith is already loaded. Use a fresh process."
        )

    save = fresh(args.save_blend, ".blend")
    send_back = fresh(args.return_mat, ".mat")
    if args.edited and (save or not send_back):
        raise ValueError("Use --edited with --return-mat only")
    if not bpy.app.background:
        raise RuntimeError("Run the bridge in a dedicated background process")
    sith.register()
    try:
        source = mat.readMatRaw(material)
        actual = [
            {
                "width": c.header.width,
                "height": c.header.height,
                "level_sha256": [
                    hashlib.sha256(level).hexdigest() for level in c.levels
                ],
            }
            for c in source.cels
        ]
        if actual != manifest["cels"]:
            raise ValueError("Blender-Sith read different mip bytes or dimensions")
        result = {
            "bpy": bpy.app.version_string,
            "addon": str(addon),
            "reader_sha256": digest(Path(mat.__file__)),
            "cels": actual,
        }
        if args.edited:
            path = args.edited.resolve(strict=True)
            if path.suffix.lower() != ".blend":
                raise ValueError("Select the edited .blend file")
            bpy.ops.wm.open_mainfile(
                filepath=str(path), load_ui=False, use_scripts=False
            )
            native = bpy.data.materials[material.name]
            result.update(edited=str(path), edited_sha256=digest(path))
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            # In 1.4.1 a new image may default to an RGB PNG backing store even
            # when alpha is present in memory. Pre-bind RGBA buffers so cutouts
            # survive reopening the packed file. The add-on fills and wires them.
            holder = bpy.data.materials.new(material.name)
            for index, cel in enumerate(actual):
                holder[mat.kMatCelImagePrefix + str(index)] = bpy.data.images.new(
                    f"{material.stem} {index:02}",
                    width=cel["width"],
                    height=cel["height"],
                    alpha=True,
                )
            native = mat.importMat(
                material, ColorMap.load(palette) if palette else None
            )
            native.use_fake_user = True
        images = []
        for index, cel in enumerate(actual):
            image = native.get(mat.kMatCelImagePrefix + str(index))
            if not isinstance(image, bpy.types.Image) or image.get(
                mat.kMatMissingPixels
            ):
                raise ValueError(f"Missing Blender image for cel {index}")
            # Packed images in reopened files may load lazily on first size access.
            if list(image.size) != [cel["width"], cel["height"]]:
                raise ValueError(f"Cel {index} image dimensions changed")
            if save and not image.packed_file:
                image.pack()
            images.append(image.name)
        result["images"] = images
        if save:
            if "FINISHED" not in bpy.ops.wm.save_as_mainfile(
                filepath=str(save), check_existing=True
            ):
                raise RuntimeError("Blender did not save the requested file")
            result.update(blend=str(save), blend_sha256=digest(save))
        if send_back:
            # The exchange format avoids palette loss. Prism selects final game encoding.
            if not matExporter.exportMat(
                native, send_back, "RGBA32", generateMipmaps=False
            ):
                raise RuntimeError("Blender-Sith did not export a material")
            reread = mat.readMatRaw(send_back)
            if len(reread.cels) != len(images):
                raise ValueError("Unexpected number of cels on return")
            result.update(return_mat=str(send_back), return_sha256=digest(send_back))
        return result
    finally:
        sith.unregister()


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="consumer", required=True)
    check = sub.add_parser(
        "red", help="Inspect with RED and optionally export every cel"
    )
    check.add_argument(
        "--executable", type=Path, required=True, help="Path to red-agent"
    )
    check.add_argument(
        "--png-dir", type=Path, help="New directory for RED's decoded PNGs"
    )
    scene = sub.add_parser(
        "blender", help="Verify every stored mip and import using Blender-Sith"
    )
    scene.add_argument(
        "--addon", type=Path, required=True, help="Verified sith package directory"
    )
    scene.add_argument(
        "--bpy-site", type=Path, help="Python site directory for standalone bpy"
    )
    scene.add_argument("--save-blend", type=Path, help="New .blend with packed images")
    scene.add_argument(
        "--return-mat", type=Path, help="New RGBA32 MAT with one mip per cel"
    )
    scene.add_argument(
        "--edited", type=Path, help="Use a saved revision of the packed .blend"
    )
    args = parser.parse_args(argv)
    manifest = json.loads((KIT / "exchange.json").read_text(encoding="utf-8"))
    if manifest["schema"] != "prism.exchange/1" or manifest["target"] not in (
        "both",
        args.consumer,
    ):
        raise ValueError("Regenerate the kit for the selected consumer")
    material = member(manifest, "material", ".mat")
    palette = member(manifest, "palette", ".cmp") if manifest["palette"] else None
    run = red if args.consumer == "red" else blender
    result = run(args, manifest, material, palette)
    result.update(
        consumer=args.consumer, material=str(material), material_sha256=digest(material)
    )
    print("PRISM_EXCHANGE " + json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
