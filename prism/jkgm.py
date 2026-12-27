"""JKGM compiler, resolver and material pack inspector.

The stock JkGfxMod compiler and the OpenJKDF2 GL renderer use different
indexed signatures. Keep those operations separate and report the target.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from PIL import Image

from . import archives, codec
from .core import (
    PROFILE_ALIASES,
    digest,
    images_from,
    json_bytes,
    new_directory,
    palette_for,
    png,
    save_bytes,
)

CHANNELS = ("albedo", "emissive", "displacement", "normal", "roughness", "metallic")
TARGETS = ("fork", "openjk", "jkgfxmod", "jkzone")
# Tristamus web-mp, packaging/wasm/index.html, keepFlashGlows.
FLASH = frozenset(
    (
        "bry_e11.mat",
        "bry_flsh.mat",
        "repeat_flsh.mat",
        "bow_flsh.mat",
        "conc_flsh.mat",
        "radicon.mat",
        "3rdflsh_red.mat",
        "3rdflsh_yellow.mat",
        "3rdflsh_green.mat",
        "3rdflsh_blue.mat",
    )
)


def _web_entry(folder, refs, entry):
    if (
        folder != "saber19"
        or not refs
        or any(_ref(r)[0].rsplit("/", 1)[-1].lower() not in FLASH for r in refs)
    ):
        raise ValueError(
            "JKWeb imports only MotS saber19 flash replacements. Use jkgm-fallback or zone for ordinary surfaces."
        )
    if any(
        "/" in _relative(entry[k + "_map"]) for k in CHANNELS if k + "_map" in entry
    ):
        raise ValueError("JKWeb keeps only PNG files directly inside saber19")


MAX_MAP_PIXELS = 64 * 1024**2


def _target(target):
    key = target.lower() if isinstance(target, str) and target.isascii() else ""
    key = PROFILE_ALIASES.get(key, key)
    if key not in TARGETS:
        raise ValueError("Choose openjedaii (fork), openjk, jkzone or jkgfxmod")
    return key


def _relative(name):
    if not isinstance(name, str):
        raise TypeError("Expected a relative resource name")
    name = name.replace("\\", "/")
    if any(
        part in ("", ".", "..") or part.endswith((" ", ".")) for part in name.split("/")
    ) or re.search(r'[\x00-\x1f<>:"|?*]', name):
        raise ValueError(f"Invalid relative asset name {name!r}")
    return name


def _path(name):
    name = _relative(name)
    if not name.lower().endswith(".mat"):
        raise ValueError("Use an exact engine MAT path (e.g. 3do/mat/mask.mat)")
    return name


def _local(folder, name):
    path = (folder / _relative(name)).resolve(strict=True)
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError("Map must be inside the specified folder")
    return path


def _read(path):
    if path.stat().st_size > 32 * 1024**2:
        raise ValueError("Metadata exceeds 32 MiB")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("materials"), list)
        or not 1 <= len(data["materials"]) <= 65536
    ):
        raise ValueError("Expected a nonempty materials array")
    return data


def _name(name):
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 96
        or "/" in _relative(name)
        or "\\" in name
    ):
        raise ValueError("Use a single short pack or material name")
    if re.fullmatch(
        r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", name, re.IGNORECASE
    ):
        raise ValueError("Reserved name")
    return name


def _signature(t, bpp, pal, level=0, target="fork", transparency=0):
    """The file format's non-security texture ID over little-endian dimensions and words."""
    target = _target(target)
    w, h = t.size(level)
    if bpp == 8:
        if not pal:
            raise ValueError("An indexed base needs a scene colormap")
        r, g, b = np.asarray(pal.colors, dtype="<u2").T
        if target == "jkgfxmod":
            if t.transparent or t.extra_flags:
                table = 0x8000 | ((r >> 3) << 10) | ((g >> 3) << 5) | (b >> 3)
                if 0 <= transparency <= 255:
                    table[transparency] = 0
            else:
                table = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
        elif t.transparent:
            table = (r >> 3) | ((g >> 2) << 5) | ((b >> 3) << 11)
        else:
            table = (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)
            table[1:] |= 0x8000
        pixels = table[np.frombuffer(t.levels[level], np.uint8)].astype("<u2").tobytes()
    elif bpp == 16:
        pixels = t.levels[level]
    else:
        raise ValueError("JKGM supports only 8- and 16-bit base materials")
    ident = hashlib.md5(struct.pack("<II", w, h), usedforsecurity=False)
    ident.update(pixels)
    return ident.hexdigest()


def _ids(mat, cel, palettes, target, all_mips):
    if (
        isinstance(cel, bool)
        or not isinstance(cel, int)
        or not 0 <= cel < len(mat.cels)
    ):
        raise ValueError(f"Missing replacement cel {cel}")
    num = mat.cels[cel].texture
    if num is None:
        raise ValueError("A solid cel has no texture signature")
    tex = mat.textures[num]
    palettes = palettes or [mat.palette] if mat.bpp == 8 else [None]
    if len(palettes) * len(tex.levels) > 8192:
        raise ValueError("Use fewer palettes or mip levels per texture")
    return list(
        dict.fromkeys(
            _signature(tex, mat.bpp, pal, m, target, mat.color_info[0])
            for m in range(len(tex.levels) if all_mips else 1)
            for pal in palettes
        )
    )


def _palettes(palette, palettes):
    return [
        palette_for(x)
        for x in dict.fromkeys(([palette] if palette else []) + (palettes or []))
    ]


def jkgm_signatures(
    source: str,
    palette: str | None = None,
    palettes: list[str] | None = None,
    target: str = "fork",
    all_mips: bool = True,
) -> dict:
    """List signatures per cel for the chosen engine, colormaps and mip range. The first ID uses the first palette and base level."""
    mat = codec.read_mat(archives.read_bytes(source))
    colors = _palettes(palette, palettes)
    target = _target(target)
    return {
        "target": target,
        "source": source,
        "cels": [
            {"cel": i, "signatures": _ids(mat, i, colors, target, all_mips)}
            for i in range(len(mat.cels))
        ],
    }


def _number(n, key, low=0, high=1):
    if (
        isinstance(n, bool)
        or not isinstance(n, (int, float))
        or not math.isfinite(n)
        or not low <= n <= high
    ):
        raise ValueError(f"{key} must be between {low} and {high}")
    return n


def _params(entry, target):
    result = {}
    for key, size in (("albedo_factor", 4), ("emissive_factor", 3)):
        if key in entry:
            vector = entry[key]
            if not isinstance(vector, (list, tuple)) or len(vector) != size:
                raise ValueError(f"Expected {size} numbers for {key}")
            result[key] = [
                _number(x, key, 0, 1 if i == 3 else 65504) for i, x in enumerate(vector)
            ]
    for key, lo, hi in (
        ("displacement_factor", 0, 1),
        ("roughness_factor", 0.04, 1),
        ("metallic_factor", 0, 1),
        ("alpha_cutoff", 0, 1),
    ):
        if key in entry:
            result[key] = _number(entry[key], key, lo, hi)
    mode = entry.get("alpha_mode", "blend")
    if mode not in ("mask", "blend") or ("alpha_cutoff" in entry and mode != "mask"):
        raise ValueError("Use blend or mask. A cutoff requires mask mode")
    if "alpha_mode" in entry:
        result["alpha_mode"] = mode
    if target != "fork" and any(
        k in entry
        for k in (
            "normal_map",
            "metallic_map",
            "roughness_map",
            "roughness_factor",
            "metallic_factor",
        )
    ):
        raise ValueError("Choose fork for PBR extensions")
    return result


def _map(im, key, target):
    if im.width * im.height > MAX_MAP_PIXELS:
        raise ValueError("Map exceeds 64 megapixels")
    if target == "jkgfxmod":
        if any(x & (x - 1) for x in im.size):
            raise ValueError("JkGfxMod maps must have power-of-two dimensions")
        # JkGfxMod expects RGB premultiplied in linear light. Scalar channels
        # including displacement remain linear data.
        if key in ("albedo", "emissive") and im.getchannel("A").getextrema()[0] < 255:
            a = np.array(im.convert("RGBA"))
            for y in range(0, len(a), 256):
                chunk = a[y : y + 256]
                rgb = chunk[:, :, :3].astype(np.float32) / 255
                linear = np.where(
                    rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4
                )
                linear *= chunk[:, :, 3:4] / 255
                srgb = np.where(
                    linear <= 0.0031308,
                    linear * 12.92,
                    1.055 * linear ** (1 / 2.4) - 0.055,
                )
                chunk[:, :, :3] = np.rint(srgb.clip(0, 1) * 255).astype(np.uint8)
            im = Image.fromarray(a)
    return png(im)


def _finish(folder, doc, target, output):
    signatures = defaultdict(list)
    refs = set()
    warnings = []
    for e in doc["materials"]:
        if target == "jkzone":
            _web_entry(folder.name, e["replaces"], e)
        if target in ("openjk", "jkzone") and "albedo_map" not in e:
            raise ValueError("Supply an albedo PNG for this loader")
        for ref in e["replaces"]:
            pair = (ref["name"], ref["cel"])
            if pair in refs:
                raise ValueError(f"Duplicate path and cel {pair}")
            refs.add(pair)
        for sig in e["replaces_signatures"]:
            signatures[sig].append(e)
    collisions = [sig for sig, group in signatures.items() if len(group) > 1]
    if collisions:
        if target == "jkgfxmod":
            raise ValueError(
                f"{len(collisions)} ambiguous signatures. Group identical sources into one replacement or narrow the palettes and mips"
            )
        bad = set(collisions)
        for e in doc["materials"]:
            e["replaces_signatures"] = [
                s for s in e["replaces_signatures"] if s not in bad
            ]
        warnings.append(
            f"Removed {len(bad)} ambiguous signatures. The affected matches use their paths and cel numbers."
        )
    if target == "jkzone":
        warnings.append(
            "MotS resource importer only. Use saber19 in a complete pack. General JKWeb mods need MAT files."
        )
    if target != "jkgfxmod" and any(
        e.get("alpha_mode") == "mask" for e in doc["materials"]
    ):
        warnings.append(
            "alpha_mode and alpha_cutoff are JkGfxMod metadata. OpenJKDF2 uses its own surface flags."
        )
    (folder / "metadata.json").write_bytes(json_bytes(doc))
    return {
        "output": output,
        "target": target,
        "pack": folder.name,
        "materials": len(doc["materials"]),
        "paths": len(refs),
        "signatures": len(signatures) - len(collisions),
        "warnings": warnings,
    }


def overrides(
    source: str,
    output: str,
    palette: str | None = None,
    name: str = "Prism",
    path: str | None = None,
    albedo: str | None = None,
    emissive: str | None = None,
    displacement: str | None = None,
    strength: float = 0.05,
    normal: str | None = None,
    roughness: str | None = None,
    metallic: str | None = None,
    roughness_factor: float | None = None,
    metallic_factor: float | None = None,
    albedo_factor: list[float] | None = None,
    emissive_factor: list[float] | None = None,
    target: str = "fork",
    palettes: list[str] | None = None,
    all_mips: bool | None = None,
    alpha_mode: str = "blend",
    alpha_cutoff: float | None = None,
    description: str = "",
    comment: str = "",
    matching: str = "both",
    glow: bool = False,
) -> dict:
    """Build a JKGM replacement pack from the original MAT. Supply one map or an animated image per channel. Fork supports PBR. Matching can be both, path or signature."""
    target = _target(target)
    if target == "jkzone":
        name = "saber19"
        if matching == "signature":
            raise ValueError("JKWeb requires path and cel")
        matching = "path"
    name = _name(name)
    if matching not in ("both", "path", "signature") or (
        target == "jkgfxmod" and matching == "path"
    ):
        raise ValueError("Use both, signature or (for OpenJKDF2) path")
    if all_mips is None:
        all_mips = target == "jkgfxmod"
    mat = codec.read_mat(archives.read_bytes(source))
    colors = _palettes(palette, palettes)
    pal = colors[0] if colors else mat.palette
    path = _base_path(source, path)
    inputs = {
        "albedo": albedo,
        "emissive": emissive,
        "displacement": displacement,
        "normal": normal,
        "roughness": roughness,
        "metallic": metallic,
    }
    maps = {}
    pixels = 0
    for k, v in inputs.items():
        if not v:
            continue
        imgs = images_from(v)
        pixels += sum(im.width * im.height for im in imgs)
        if len(imgs) not in (1, len(mat.cels)) or pixels > MAX_MAP_PIXELS * 2:
            raise ValueError(
                "Use a still or one frame per cel and at most 128 megapixels of input maps"
            )
        maps[k] = imgs
    if glow and emissive:
        raise ValueError("Choose derived glow or a supplied emissive map")
    factors = {
        "albedo_factor": albedo_factor if albedo_factor is not None else [1, 1, 1, 1],
        "alpha_mode": alpha_mode,
    }
    if displacement:
        factors["displacement_factor"] = strength
    if emissive or glow or emissive_factor is not None:
        factors["emissive_factor"] = (
            emissive_factor if emissive_factor is not None else [1, 1, 1]
        )
    for k, v in (
        ("roughness_factor", roughness_factor),
        ("metallic_factor", metallic_factor),
        ("alpha_cutoff", alpha_cutoff),
    ):
        if v is not None:
            factors[k] = v
    params = _params(factors | {k + "_map": True for k in maps}, target)
    entries = []
    with new_directory(output) as stage:
        folder = stage / "jkgm/materials" / name
        folder.mkdir(parents=True)
        for i, c in enumerate(mat.cels):
            if c.texture is None:
                raise ValueError("Choose a textured base material")
            ids = [] if matching == "path" else _ids(mat, i, colors, target, all_mips)
            refs = [] if matching == "signature" else [{"name": path, "cel": i}]
            e = {
                "name": f"cel-{i:03}",
                "replaces": refs,
                "replaces_signatures": ids,
                **params,
            }
            channels = {k: imgs[i % len(imgs)] for k, imgs in maps.items()}
            if "albedo" not in channels:
                if mat.bpp == 8 and not pal:
                    raise ValueError(
                        "Choose the source CMP or supply a replacement albedo"
                    )
                channels["albedo"] = mat.image(i, palette=pal, light=None)
            tex = mat.textures[c.texture]
            if tex.extra_flags & 2 and "albedo" not in maps:
                channels["albedo"].putalpha(255)
            if glow:
                from .emission import glow_mask

                mask = glow_mask(mat, i, pal).resize(
                    channels["albedo"].size, Image.Resampling.NEAREST
                )
                channels["emissive"] = Image.composite(
                    channels["albedo"].convert("RGB"), Image.new("RGB", mask.size), mask
                ).convert("RGBA")
            for key, im in channels.items():
                if im.size != channels["albedo"].size:
                    raise ValueError("Use maps with matching dimensions")
                file = f"cel-{i:03}-{key}.png"
                (folder / file).write_bytes(_map(im, key, target))
                e[key + "_map"] = file
            entries.append(e)
        doc = {
            "name": name,
            "description": description,
            "comment": comment,
            "materials": entries,
        }
        result = _finish(folder, doc, target, output)
        if matching == "signature" and any(
            not e["replaces_signatures"] for e in entries
        ):
            raise ValueError(
                "Signature-only matching cannot distinguish identical cels"
            )
    return result | {"path": path, "cels": len(entries)}


def _sources(roots, stack):
    index = {}
    if not 1 <= len(roots) <= 128:
        raise ValueError("Supply 1–128 roots, lowest to highest priority")

    def mount(src):
        a = stack.enter_context(archives.open_archive(src))
        for n in a.names():
            index[n.replace("\\", "/").casefold()] = (a, n)

    for root in roots:
        folder = Path(root)
        if not folder.is_dir():
            mount(root)
            continue
        for file in sorted(folder.iterdir()):
            if file.suffix.lower() in (".gob", ".goo") and file.is_file():
                mount(file)
        for n, item in enumerate(folder.rglob("*")):
            if n > 250000:
                raise ValueError("Choose narrower game resource roots")
            if (
                item.suffix.lower() in (".mat", ".cmp")
                and item.is_file()
                and item.resolve().is_relative_to(folder.resolve())
            ):
                index[item.relative_to(folder).as_posix().casefold()] = (None, item)
    return index


def _asset(index, key):
    if key.casefold() not in index:
        raise ValueError(f"Missing source {key!r}")
    a, n = index[key.casefold()]
    return a.read(n) if a else archives.read_bytes(n)


def _ref(raw):
    if isinstance(raw, str):
        return _path(raw), 0
    if isinstance(raw, dict):
        raw = [raw.get("name"), raw.get("cel")]
    if (
        not isinstance(raw, list)
        or len(raw) != 2
        or type(raw[1]) is not int
        or raw[1] < 0
    ):
        raise ValueError("Use a MAT name, a [name, cel] pair or a compiled reference")
    return _path(raw[0]), raw[1]


def jkgm_compile(
    script: str,
    output: str,
    resources: list[str],
    target: str = "jkgfxmod",
    palettes: list[str] | None = None,
    all_mips: bool = True,
    folder_name: str | None = None,
) -> dict:
    """Compile a JkGfxMod definition JSON. Later resource directories or GOB/GOO archives override earlier paths. Resolve maps relative to the script."""
    target = _target(target)
    path = Path(script)
    spec = _read(path)
    pack = "saber19" if target == "jkzone" else _name(folder_name or spec.get("name"))
    doc = {key: spec[key] for key in ("name", "description", "comment") if key in spec}
    if not isinstance(doc.get("name"), str) or any(
        not isinstance(v, str) for v in doc.values()
    ):
        raise ValueError("Pack name and descriptive fields must be strings")
    entries = doc["materials"] = []
    used = set()
    copied = {}
    with ExitStack() as stack, new_directory(output) as stage:
        index = _sources(resources, stack)
        colors = _palettes(None, palettes)
        if not colors:
            seen = set()
            for key in sorted(index):
                if key.endswith(".cmp"):
                    p = codec.read_cmp(_asset(index, key))
                    if p.rgb_bytes() not in seen:
                        colors.append(p)
                        seen.add(p.rgb_bytes())
        folder = stage / "jkgm/materials" / pack
        folder.mkdir(parents=True)
        for definition in spec["materials"]:
            if not isinstance(definition, dict):
                raise TypeError("Expected a material object")
            name = _name(definition.get("name"))
            if name.casefold() in used:
                raise ValueError(f"Duplicate material name {name}")
            used.add(name.casefold())
            refs = definition.get("replaces")
            if not isinstance(refs, list) or not refs:
                raise ValueError(f"No replacements for {name}")
            result = {"name": name, "replaces": [], **_params(definition, target)}
            ids = {}
            for ref in refs:
                key, cel = _ref(ref)
                base = codec.read_mat(_asset(index, key))
                if target == "jkzone":
                    if cel >= len(base.cels):
                        raise ValueError("Missing replacement cel")
                else:
                    ids.update(dict.fromkeys(_ids(base, cel, colors, target, all_mips)))
                result["replaces"].append({"name": key, "cel": cel})
            result["replaces_signatures"] = list(ids)
            for key in CHANNELS:
                field = key + "_map"
                if field not in definition:
                    continue
                source = _local(path.parent, definition[field])
                marker = (source, key in ("albedo", "emissive"))
                if marker not in copied:
                    imgs = images_from(str(source))
                    if len(imgs) != 1:
                        raise ValueError("Use individual still maps for definitions")
                    leaf = f"{name}.{key}.png"
                    (folder / leaf).write_bytes(_map(imgs[0], key, target))
                    copied[marker] = leaf
                result[field] = copied[marker]
            entries.append(result)
        report = _finish(folder, doc, target, output)
        report["colormaps"] = len(colors)
        return report


def _metadata_paths(root):
    if root.is_file():
        return [root]
    if (root / "metadata.json").is_file():
        return [root / "metadata.json"]
    for base in (root / "jkgm/materials", root / "materials", root):
        if base.is_dir():
            files = sorted(base.glob("*/metadata.json"))
            if files:
                if len(files) > 2048 or any(
                    not file.resolve().is_relative_to(root.resolve()) for file in files
                ):
                    raise ValueError("Invalid pack directory")
                return files
    raise ValueError("Choose metadata.json, a pack folder or its materials root")


def _scan(source, target, verify_png=True):
    target = _target(target)
    errors = []
    warnings = []
    sigs = defaultdict(set)
    paths = defaultdict(set)
    packs = []
    known = {}
    documents = {}
    for file in _metadata_paths(Path(source)):
        doc = _read(file)
        num = len(doc["materials"])
        pack = file.parent.name
        documents[pack] = (file, doc)
        packs.append({"folder": pack, "name": doc.get("name"), "materials": num})
        for i, e in enumerate(doc["materials"]):
            tag = f"{pack}#{i}"
            try:
                if not isinstance(e, dict):
                    raise TypeError("Expected a material object")
                _params(e, target)
                refs = e.get("replaces", [])
                ids = e.get("replaces_signatures", [])
                if (
                    not isinstance(ids, list)
                    or not isinstance(refs, list)
                    or not (refs or ids)
                ):
                    raise ValueError("No usable replacements")
                if target == "jkzone":
                    _web_entry(pack, refs, e)
                if target in ("openjk", "jkzone") and "albedo_map" not in e:
                    errors.append(f"{tag} requires an albedo PNG")
                if not ids and target == "jkgfxmod":
                    errors.append(f"{tag} needs JkGfxMod signatures")
                for raw in refs:
                    key, cel = _ref(raw)
                    if (
                        isinstance(raw, dict)
                        and key != raw["name"]
                        and target != "jkgfxmod"
                    ):
                        warnings.append(
                            f"{tag} path uses backslashes. OpenJKDF2 compares the stored key with forward slashes."
                        )
                    else:
                        paths[key, cel].add(tag)
                    if not isinstance(raw, dict):
                        errors.append(f"{tag} needs a compiled name/cel object")
                for sig in ids:
                    if not isinstance(sig, str) or not re.fullmatch(
                        "[0-9a-fA-F]{32}", sig
                    ):
                        raise ValueError(f"Invalid signature {sig!r}")
                    if target in ("fork", "openjk") and sig != sig.lower():
                        warnings.append(
                            f"{tag} signature uses uppercase. The GL lookup is case sensitive."
                        )
                    sigs[sig.lower() if target == "jkgfxmod" else sig].add(tag)
                if not any(
                    k in e for k in ("albedo_map", "albedo_factor", "emissive_map")
                ):
                    warnings.append(f"{tag} has no albedo or emissive input")
                if "displacement_map" in e and "displacement_factor" not in e:
                    warnings.append(f"{tag} displacement is disabled without a factor")
                dims = set()
                for key in CHANNELS:
                    field = key + "_map"
                    if field not in e:
                        continue
                    asset = _local(file.parent, e[field])
                    if asset not in known:
                        with Image.open(asset) as im:
                            if (
                                im.format != "PNG"
                                or im.width * im.height > MAX_MAP_PIXELS
                                or getattr(im, "is_animated", False)
                            ):
                                raise ValueError(
                                    "Expected one static PNG of at most 64 megapixels"
                                )
                            if target == "jkgfxmod" and any(
                                d & (d - 1) for d in im.size
                            ):
                                raise ValueError(
                                    "JkGfxMod needs power-of-two dimensions"
                                )
                            size = im.size
                            if verify_png:
                                im.verify()
                        if verify_png:
                            with Image.open(asset) as im:
                                im.load()
                        known[asset] = size
                    dims.add(known[asset])
                if len(dims) > 1:
                    warnings.append(f"{tag} uses different map sizes")
            except (
                OSError,
                ValueError,
                TypeError,
                SyntaxError,
                Image.DecompressionBombError,
            ) as exc:
                errors.append(f"{tag} {exc}")
    for table, label in ((sigs, "signature"), (paths, "lookup")):
        for item, owners in table.items():
            if len(owners) > 1:
                errors.append(
                    f"Ambiguous {label} {item} in {', '.join(sorted(owners))}"
                )
    return (
        {
            "ok": not errors,
            "target": target,
            "packs": packs,
            "materials": sum(p["materials"] for p in packs),
            "maps": len(known),
            "paths": len(paths),
            "signatures": len(sigs),
            "errors": errors,
            "warnings": warnings,
            "matches": [],
        },
        sigs,
        paths,
        documents,
    )


def _lookup(index, mat, name, colors):
    report, sigs, paths, _ = index
    warnings = report["warnings"].copy()
    target = report["target"]
    matches = []
    for i, c in enumerate(mat.cels):
        key = (name, i)
        ids = (
            []
            if target == "jkzone"
            or c.texture is None
            or (mat.bpp == 8 and not colors and not mat.palette)
            else _ids(mat, i, colors, target, False)
        )
        hashed = set().union(*(sigs.get(sig, set()) for sig in ids))
        named = paths.get(key, set()) if target != "jkgfxmod" else set()
        if hashed and named and hashed != named:
            warnings.append(f"Cel {i} has conflicting path and signature matches")
        if not ids and target != "jkzone":
            warnings.append(
                f"No signature checked for cel {i}. Check the source CMP and binding."
            )
        choice = hashed or named
        mode = (
            "signature"
            if choice and choice == hashed
            else "path"
            if choice
            else "unmatched"
        )
        matches.append(
            {
                "cel": i,
                "match": mode,
                "candidate": sorted(choice),
                "signature": sorted(hashed),
                "path": sorted(named),
            }
        )
        if not choice:
            warnings.append(f"Missing replacement for {name} cel {i}")
    return report | {"matches": matches, "warnings": warnings}


def jkgm_audit(
    source: str,
    target: str = "fork",
    base: str | None = None,
    palette: str | None = None,
    path: str | None = None,
    verify_png: bool = True,
) -> dict:
    """Check pack metadata, referenced PNGs, conflicts and optional lookup for a particular MAT. Includes path vs signature resolution per cel."""
    index = _scan(source, target, verify_png)
    if not base:
        return index[0]
    mat = codec.read_mat(archives.read_bytes(base))
    return _lookup(index, mat, _base_path(base, path), _palettes(palette, None))


def _base_path(base, path=None):
    if path:
        return _path(path)
    local = str(base).replace(chr(92), "/").split("::")[-1]
    parts = local.split("/")
    for i in range(len(parts) - 2, -1, -1):
        if parts[i].lower() == "mat":
            if i and parts[i - 1].lower() == "3do":
                i -= 1
            return _path("/".join(parts[i:]))
    return _path("mat/" + parts[-1])


def jkgm_coverage(
    source: str,
    base: str,
    palette: str | None = None,
    path: str | None = None,
    palettes: list[str] | None = None,
    targets: list[str] | None = None,
) -> dict:
    """Resolve every cel of one base by loader and scene CMP. Reports missing, ambiguous and path-only matches without writing or launching a game."""
    name = _base_path(base, path)
    raw = archives.read_bytes(base)
    mat = codec.read_mat(raw)
    loaders = list(dict.fromkeys(_target(t) for t in (targets or TARGETS)))
    refs = list(dict.fromkeys(([palette] if palette else []) + (palettes or [])))
    if len(refs) > 64 or len(mat.cels) * len(loaders) * max(1, len(refs)) > 32768:
        raise ValueError("Use at most 64 CMPs and 32,768 cel comparisons.")
    scenes = [(ref, [palette_for(ref)]) for ref in refs] if refs else [(None, [])]
    by_target = {}
    for loader in loaders:
        index = _scan(source, loader)
        audit = index[0]
        entries = []
        totals = {"signature": 0, "path": 0, "unmatched": 0, "ambiguous": 0}
        for ref, colors in scenes:
            resolved = _lookup(index, mat, name, colors)
            for item in resolved["matches"]:
                mode = "ambiguous" if len(item["candidate"]) > 1 else item["match"]
                totals[mode] += 1
            entries.append(
                {
                    "palette": ref,
                    "matches": resolved["matches"],
                    "warnings": resolved["warnings"][len(audit["warnings"]) :],
                }
            )
        by_target[loader] = {
            "valid": audit["ok"],
            "complete": audit["ok"]
            and not (totals["unmatched"] or totals["ambiguous"]),
            "errors": audit["errors"],
            "warnings": audit["warnings"],
            "totals": totals,
            "scenes": entries,
        }
    return {
        "ok": all(t["complete"] for t in by_target.values()),
        "base_sha256": digest(raw),
        "path": name,
        "cels": len(mat.cels),
        "targets": by_target,
    }


def jkgm_preview(
    source: str,
    output: str,
    material: int = 0,
    light: float = 1.0,
    channel: str = "lit",
) -> dict:
    """Export an individual JKGM map or a lit albedo plus emission preview. This is a 2D authoring aid, not a game shader."""
    if not output.lower().endswith(".png"):
        raise ValueError("Choose a .png destination")
    im = preview_image(source, material, light, channel)
    return save_bytes(output, png(im)) | {
        "material": material,
        "channel": channel,
        "size": list(im.size),
    }


def preview_image(source, material=0, light=1.0, channel="lit"):
    files = _metadata_paths(Path(source))
    if len(files) != 1:
        raise ValueError("Select one material pack")
    file = files[0]
    items = _read(file)["materials"]
    if not 0 <= material < len(items) or channel not in ("lit", *CHANNELS):
        raise ValueError("Choose a valid material index and map channel or lit")
    e = items[material]
    params = _params(e, "fork")

    def read(key):
        return images_from(str(_local(file.parent, e[key + "_map"])))[0]

    if channel != "lit":
        if channel + "_map" not in e:
            raise ValueError("Requested map is absent")
        im = read(channel)
    else:
        _number(light, "light", 0, 8)
        glow = read("emissive") if "emissive_map" in e else None
        base = (
            read("albedo")
            if "albedo_map" in e
            else Image.new("RGBA", glow.size if glow else (64, 64), "white")
        )
        if glow is not None and glow.size != base.size:
            glow = glow.resize(base.size, Image.Resampling.BILINEAR)
        glow_rgb = np.asarray(glow)[:, :, :3] if glow else None
        out = np.array(base)
        mul = np.array(params.get("albedo_factor", [1] * 4), dtype=np.float32)
        add = np.array(
            params.get("emissive_factor", [1 if glow else 0] * 3), dtype=np.float32
        )
        for y in range(0, len(out), 256):
            part = out[y : y + 256]
            rgb = part[:, :, :3].astype(np.float32) * mul[:3] * light
            rgb += (glow_rgb[y : y + 256] if glow is not None else 255) * add
            part[:, :, :3] = np.rint(rgb.clip(0, 255)).astype(np.uint8)
            part[:, :, 3] = np.rint(part[:, :, 3] * mul[3]).astype(np.uint8)
        im = Image.fromarray(out)
    return im


def jkgm_fallback(
    source: str,
    base: str,
    output: str,
    palette: str | None = None,
    path: str | None = None,
    target: str = "fork",
    profile: str = "jkzone",
    format: str = "auto",
    bake_glow: bool = False,
    premultiplied: bool | None = None,
) -> dict:
    """Rebake an enhanced replacement as an ordinary MAT at the original dimensions. Keep untouched cels and flag unrepresentable map data."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a MAT destination")
    original = codec.read_mat(archives.read_bytes(base))
    data, receipt = _fallback(
        _scan(source, target),
        original,
        _base_path(base, path),
        palette_for(palette),
        profile,
        format,
        bake_glow,
        premultiplied,
    )
    return save_bytes(output, data) | receipt


def _fallback(
    index, original, name, pal, profile, format, bake_glow, premultiplied=None
):
    from .core import Options, encode

    report = _lookup(index, original, name, [pal] if pal else [])
    target = report["target"]
    if not report["ok"]:
        raise ValueError(", ".join(report["errors"][:5]))
    if not any(x["candidate"] for x in report["matches"]):
        raise ValueError(
            "No replacement matches this base. Check the path, palette and target."
        )
    files = index[3]
    pal = pal or original.palette
    if premultiplied is None:
        premultiplied = target == "jkgfxmod"
    if (
        len(original.cels) > 256
        or sum(
            original.textures[c.texture].width * original.textures[c.texture].height
            for c in original.cels
            if c.texture is not None
        )
        > MAX_MAP_PIXELS
    ):
        raise ValueError(
            "Use at most 256 cels and 64 megapixels in one fallback material."
        )
    frames = []
    lost = set()
    for item in report["matches"]:
        i = item["cel"]
        binding = original.cels[i].texture
        if binding is None:
            raise ValueError("A solid cel has no surface dimensions")
        size = original.textures[binding].size()
        if not item["candidate"]:
            if original.bpp == 8 and not pal:
                raise ValueError("Choose a CMP for unmatched cels")
            frames.append(original.image(i, palette=pal, light=None))
            continue
        pack, n = item["candidate"][0].rsplit("#", 1)
        file, metadata = files[pack]
        entry = metadata["materials"][int(n)]
        for key in ("normal", "roughness", "metallic", "displacement", "emissive"):
            if key + "_map" in entry or key + "_factor" in entry:
                lost.add(key)

        def channel(name, file=file, entry=entry, size=size):
            image = images_from(str(_local(file.parent, entry[name + "_map"])))[0]
            return (
                np.asarray(image.resize(size, Image.Resampling.LANCZOS), np.float32)
                / 255
            )

        rgba = (
            channel("albedo")
            if "albedo_map" in entry
            else np.ones((size[1], size[0], 4), np.float32)
        )
        if premultiplied:
            rgb = rgba[:, :, :3]
            linear = np.where(
                rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4
            )
            linear = (linear / np.maximum(rgba[:, :, 3:4], 1 / 255)).clip(0, 1)
            rgba[:, :, :3] = np.where(
                linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055
            )
        rgba *= np.asarray(entry.get("albedo_factor", [1] * 4), np.float32)
        if bake_glow and ("emissive_map" in entry or "emissive_factor" in entry):
            glow = channel("emissive")[:, :, :3] if "emissive_map" in entry else 1
            rgba[:, :, :3] += glow * np.asarray(
                entry.get("emissive_factor", [1 if "emissive_map" in entry else 0] * 3),
                np.float32,
            )
        if entry.get("alpha_mode") == "mask":
            rgba[:, :, 3] = rgba[:, :, 3] >= entry.get("alpha_cutoff", 0.5)
        frames.append(Image.fromarray(np.rint(rgba.clip(0, 1) * 255).astype(np.uint8)))
    if format == "auto":
        format = (
            "rgba1555"
            if any(im.getextrema()[3][0] < 255 for im in frames)
            else "rgb565"
        )
    mat, _, check = encode(frames, Options(profile=profile, format=format), pal)
    return mat.to_bytes(), {
        "profile": check["profile"],
        "format": mat.format,
        "cels": len(frames),
        "matches": report["matches"],
        "lost_channels": sorted(lost),
        "baked_emission": bake_glow and "emissive" in lost,
        "warnings": report["warnings"] + check["warnings"],
    }
