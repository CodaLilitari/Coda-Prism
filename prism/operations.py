"""Automation operations. Files are never implicitly overwritten."""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
from PIL import Image

from . import archives, codec, interop
from .colormaps import describe, fill, light_audit, ramp, remap, tint
from .core import (
    PROFILES,
    Options,
    check,
    digest,
    encode,
    images_from,
    json_bytes,
    metrics,
    new_directory,
    palette_for,
    png,
    save_bytes,
)
from .repair import repair
from .zone import zone


def profiles() -> dict:
    """Return the supported target policies and encoder settings."""
    return {k: asdict(v) for k, v in PROFILES.items()}


def inspect(source: str, profile: str = "jk") -> dict:
    """Inspect a MAT or CMP, validate the selected target and verify lossless reserialization."""
    data = archives.read_bytes(source)
    out = {"source": source, "bytes": len(data), "sha256": digest(data)}
    if data[:4] == b"CMP ":
        p = codec.read_cmp(data)
        return (
            out
            | describe(p)
            | {
                "version": p.version,
                "colors": len(p.colors),
                "light_table": bool(p.lights),
                "fullbright": list(p.fullbright),
                "blend_table": bool(p.blend),
                "lossless": p.to_bytes() == data,
            }
        )
    mat = codec.read_mat(data)
    return (
        out
        | mat.info()
        | {"check": check(mat, profile), "lossless": mat.to_bytes() == data}
    )


def browse(
    source: str,
    search: str = "",
    offset: int = 0,
    limit: int = 100,
    all_files: bool = False,
) -> dict:
    """List archive members. Use archive::member as an input to other tools."""
    if offset < 0 or not 1 <= limit <= 10000:
        raise ValueError("Use a nonnegative offset and limit 1–10000.")
    names = [
        m
        for m in archives.list_members(source, all_files=all_files)
        if search.casefold() in m.casefold()
    ]
    return {
        "source": source,
        "total": len(names),
        "offset": offset,
        "members": names[offset : offset + limit],
    }


def audit(source: str, profile: str = "jk", search: str = "") -> dict:
    """Check all MATs in one archive or one directory without writing any files."""

    def run(items, reader):
        counts = {}
        issues = []
        count = 0
        unchanged = 0
        for name in items:
            if (
                not name.lower().endswith(".mat")
                or search.casefold() not in name.casefold()
            ):
                continue
            count += 1
            try:
                data = reader(name)
                mat = codec.read_mat(data)
                errors = check(mat, profile)["errors"]
                if mat.to_bytes() != data:
                    errors.append("Round trip changed bytes")
                else:
                    unchanged += 1
                counts[mat.format] = counts.get(mat.format, 0) + 1
            except (ValueError, OSError) as exc:
                errors = [str(exc)]
            if errors:
                issues.append({"name": name, "errors": errors})
        return {
            "profile": profile,
            "total": count,
            "passed": count - len(issues),
            "byte_exact": unchanged,
            "formats": counts,
            "issues": issues,
            "ok": count > 0 and not issues,
        }

    if profile not in PROFILES:
        raise ValueError("Unknown target profile")
    if Path(source).is_dir():
        return run(
            sorted(p.name for p in Path(source).iterdir() if p.is_file()),
            lambda n: archives.read_bytes(Path(source) / n),
        )
    with archives.open_archive(source) as lib:
        return run(lib.names(), lib.read)


def extract(source: str, output: str) -> dict:
    """Extract a single archive member to a new file."""
    if "::" not in source:
        raise ValueError("Use archive::member")
    return save_bytes(output, archives.read_bytes(source))


def pack(output: str, members: dict[str, str]) -> dict:
    """Build a new GOB or GOO. Map internal member names to loose paths or archive references."""
    if not members or any(not k.lower().endswith((".mat", ".cmp")) for k in members):
        raise ValueError("Supply at least one MAT or CMP member.")
    assets = {}
    for k, v in members.items():
        data = archives.read_bytes(v)
        (codec.read_mat if k.lower().endswith(".mat") else codec.read_cmp)(data)
        assets[k] = data
    archives.write_archive(output, assets)
    with archives.open_archive(output) as lib:
        if any(lib.read(k) != v for k, v in assets.items()):
            raise ValueError("Failed archive readback")
    return {"output": output, "verified": len(assets)}


def patch_cnd(source: str, output: str, members: dict[str, str]) -> dict:
    """Create a new Jones CND with named layout-compatible MAT replacements."""
    archives.replace_cnd(
        source, {k: archives.read_bytes(v) for k, v in members.items()}, output
    )
    return {"output": output, "replaced": list(members)}


def render(source, palette=None, cel=0, mip=0, light=63, channel="rgba", tile=1):
    mat = codec.read_mat(archives.read_bytes(source))
    pal = palette_for(palette)
    if channel == "indices":
        im = mat.indexed_image(cel, mip, pal, light)
    else:
        im = mat.image(cel, mip, pal, light)
        if channel == "rgb":
            im = im.convert("RGB")
        elif channel in ("r", "g", "b", "a"):
            im = im.getchannel(channel.upper())
        elif channel != "rgba":
            raise ValueError("Unknown channel")
    if tile == 1:
        return im
    if not 1 <= tile <= 8 or tile * tile * im.width * im.height > 64 * 1024**2:
        raise ValueError("Tile count must be 1–8 within the 64 megapixel budget.")
    if im.mode == "P":
        im = im.convert("RGBA")
    result = Image.new(im.mode, (tile * im.width, tile * im.height))
    for i in range(tile):
        for j in range(tile):
            result.paste(im, (i * im.width, j * im.height))
    return result


def preview(
    source: str,
    output: str,
    palette: str | None = None,
    cel: int = 0,
    mip: int = 0,
    light: int = 63,
    channel: str = "rgba",
    tile: int = 1,
) -> dict:
    """Export a MAT cel/mip to PNG, BMP, TGA, TIFF, WebP or JPEG. Use indices for lossless indexed PNG."""
    im = render(source, palette, cel, mip, light, channel, tile)
    ext = Path(output).suffix.lower()
    fmt = {
        ".png": "PNG",
        ".bmp": "BMP",
        ".tga": "TGA",
        ".tif": "TIFF",
        ".tiff": "TIFF",
        ".webp": "WEBP",
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
    }.get(ext)
    if not fmt:
        raise ValueError("Choose PNG, BMP, TGA, TIFF, WebP or JPEG.")
    buf = io.BytesIO()
    if fmt == "JPEG":
        im = im.convert("RGB")
    if fmt == "BMP":
        buf.write(codec.bmp_bytes(im))
    else:
        im.save(buf, fmt)
    return save_bytes(output, buf.getvalue()) | {
        "width": im.width,
        "height": im.height,
        "index_grayscale": not palette and inspect(source)["palette_required"],
    }


def convert(
    sources: list[str],
    output: str,
    profile: str = "jk",
    format: str = "rgb565",
    palette: str | None = None,
    source_palette: str | None = None,
    mips: int = 0,
    resize: str = "reject",
    dither: bool = False,
    threshold: int = 128,
    key: int = 0,
    magenta: bool = False,
    fullbright: str = "allow",
    transparent: bool | None = None,
    embedded: bool = False,
    dry_run: bool = False,
    bmp_alpha: bool = False,
) -> dict:
    """Bake images or MATs in order into one material. Zero mips selects the profile limit. Dry run computes without writing."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination.")
    opt = Options(
        profile,
        format,
        mips,
        resize,
        dither,
        threshold,
        key,
        magenta,
        fullbright,
        transparent,
        embedded,
    )
    dest = palette_for(palette)
    src = palette_for(source_palette) if source_palette else dest
    frames = []
    for path in sources:
        frames.extend(images_from(path, src, bmp_alpha))
        if (
            len(frames) > 256
            or sum(im.width * im.height for im in frames) > 64 * 1024**2
        ):
            raise ValueError("Too many cels or source pixels. Split the job.")
    mat, images, result = encode(frames, opt, dest)
    raw = mat.to_bytes()
    result.update(
        {
            "dry_run": dry_run,
            "sha256": digest(raw),
            "bytes": len(raw),
            "output": output,
            "settings": asdict(opt),
            "material": mat.info(),
            "quality": [
                metrics(im, mat.image(i, palette=dest, light=None))
                for i, im in enumerate(images)
            ],
        }
    )
    if not dry_run:
        result.update(save_bytes(output, raw))
    return result


def solid(indices: list[int], output: str, profile: str = "jk") -> dict:
    """Create color-only MAT cels from palette indices."""
    mat = codec.solid_mat(indices)
    report = check(mat, profile)
    if not report["ok"]:
        raise ValueError(", ".join(report["errors"]))
    return save_bytes(output, mat.to_bytes()) | mat.info()


def batch(sources: list[str], output: str, settings: dict | None = None) -> dict:
    """Convert one MAT per input into a new folder. Writes a JSON receipt only if every item succeeds."""
    if not sources:
        raise ValueError("An input list is required.")
    settings = settings or {}
    if {"sources", "output", "dry_run"}.intersection(settings):
        raise ValueError("Pass encoder settings only")
    reports = []
    seen = set()
    with new_directory(output) as dest:
        for s in sources:
            leaf = Path(s.split("::")[-1].replace("\\", "/")).stem
            if not leaf or ":" in leaf or leaf.casefold() in seen:
                raise ValueError("Inputs need distinct valid stems")
            seen.add(leaf.casefold())
            path = dest / (leaf + ".mat")
            report = convert([s], str(path), **settings)
            report.update(source=s, output=path.name)
            reports.append(report)
        (dest / "receipt.json").write_bytes(json_bytes(reports))
    return {
        "output": output,
        "count": len(reports),
        "receipt": str(Path(output) / "receipt.json"),
    }


def unpack(source: str, output: str, palette: str | None = None) -> dict:
    """Export an editable folder with each texture/mip as PNG plus original bytes and a manifest."""
    raw = archives.read_bytes(source)
    mat = codec.read_mat(raw)
    pal = palette_for(palette) or mat.palette
    info = {"schema": 1, "sha256": digest(raw), "material": mat.info(), "levels": []}
    with new_directory(output) as dest:
        (dest / "original.mat").write_bytes(raw)
        if pal:
            (dest / "palette.rgb").write_bytes(pal.rgb_bytes())
            info["palette"] = digest(pal.rgb_bytes())
        for t, tex in enumerate(mat.textures):
            # Address physical textures including those referenced by more than one cel.
            view = replace(mat, cels=(codec.Cel(texture=t),))
            for m in range(len(tex.levels)):
                im = (view.indexed_image if mat.bpp == 8 else view.image)(
                    0, m, pal, light=None
                )
                name = f"texture-{t:03}-mip-{m:02}.png"
                data = png(im)
                (dest / name).write_bytes(data)
                info["levels"].append(
                    {"texture": t, "mip": m, "file": name, "sha256": digest(data)}
                )
        (dest / "prism.json").write_bytes(json_bytes(info))
    return {
        "output": output,
        "levels": len(info["levels"]),
        "source_sha256": digest(raw),
    }


def rebuild(source: str, output: str) -> dict:
    """Reassemble an unpacked folder, updating only touched PNG levels, retaining original metadata and shared bindings."""
    root = Path(source)
    manifest = json.loads((root / "prism.json").read_text("utf-8"))
    raw = archives.read_bytes(root / "original.mat")
    if manifest.get("schema") != 1 or digest(raw) != manifest["sha256"]:
        raise ValueError("Original material differs from manifest.")
    mat = codec.read_mat(raw)
    pal = None
    if "palette" in manifest:
        rgb = (root / "palette.rgb").read_bytes()
        if digest(rgb) != manifest["palette"] or len(rgb) != 768:
            raise ValueError("Palette differs from manifest.")
        pal = codec.Palette(tuple(struct.iter_unpack("3B", rgb)))
    textures = list(mat.textures)
    changed = []
    records = iter(manifest["levels"])
    for t, tex in enumerate(mat.textures):
        levels = list(tex.levels)
        for m in range(len(levels)):
            name = f"texture-{t:03}-mip-{m:02}.png"
            entry = next(records, None)
            if not entry or entry["file"] != name:
                raise ValueError("Invalid level manifest")
            data = archives.read_bytes(root / name)
            if digest(data) == entry["sha256"]:
                continue
            if mat.version != 50:
                raise ValueError(
                    "Convert legacy material to version 50 before editing."
                )
            with Image.open(io.BytesIO(data)) as im:
                if im.size != tex.size(m):
                    raise ValueError(f"Size mismatch in {name}")
                if im.mode == "P" and mat.bpp == 8:
                    # A PNG optimizer may reorder PLTE or tRNS without changing the picture.
                    raw_indices = im.tobytes()
                    bound = Image.frombytes("P", im.size, raw_indices)
                    bound.putpalette(
                        pal.rgb_bytes()
                        if pal
                        else bytes(n for n in range(256) for _ in range(3))
                    )
                    if tex.transparent:
                        bound.info["transparency"] = tex.key
                    if im.convert("RGBA").tobytes() != bound.convert("RGBA").tobytes():
                        raise ValueError(
                            f"{name} uses a different palette or transparency. Preserve the PNG color table or convert the edit to RGBA and supply the original CMP during unpack."
                        )
                    levels[m] = raw_indices
                else:
                    if (
                        mat.format not in codec.FORMATS
                        or mat.bpp != 8
                        and mat.color_info
                        != codec.build_mat(
                            [Image.new("RGBA", (1, 1))], mat.format, palette=pal
                        ).color_info
                    ):
                        raise ValueError(
                            "Custom layout. Use convert to bake a fresh MAT."
                        )
                    edited = codec.build_mat(
                        [im.convert("RGBA")],
                        mat.format,
                        palette=pal,
                        transparent=tex.transparent,
                        key=tex.key if tex.transparent else 0,
                    )
                    levels[m] = edited.textures[0].levels[0]
            changed.append(name)
        textures[t] = replace(tex, levels=tuple(levels))
    data = replace(mat, textures=tuple(textures)).to_bytes() if changed else raw
    codec.read_mat(data)
    return save_bytes(output, data) | {"edited": changed, "byte_exact": raw == data}


def make_palette(source: str, output: str, glow: int = 0) -> dict:
    """Generate a CMP v30 with 64 nearest-color lighting rows and reserved black index 0. Glow locks the brightest N entries."""
    if not 0 <= glow <= 254:
        raise ValueError("Choose 0–254 protected bright colors")
    frame = images_from(source)[0]
    frame.thumbnail((1024, 1024))
    rgb = np.asarray(frame)
    rgb = rgb[rgb[:, :, 3] >= 128, :3]
    if not len(rgb):
        raise ValueError("Image has no opaque pixels")
    im = Image.fromarray(rgb.reshape(-1, 1, 3)).quantize(255)
    colors = np.asarray(im.getpalette()[:765], dtype=np.int32).reshape(-1, 3)
    colors = colors[np.argsort(colors @ np.array([299, 587, 114]))]
    colors = np.pad(colors, ((256 - len(colors), 0), (0, 0)))
    rows = []
    for n in range(64):
        target = (colors * n + 31) // 63
        row = (
            ((target[:, None] - colors[None, :]) ** 2)
            .sum(axis=2)
            .argmin(axis=1)
            .astype("uint8")
        )
        if glow:
            row[-glow:] = np.arange(256 - glow, 256)
        if n == 63:
            row = np.arange(256, dtype="uint8")
        rows.append(row.tobytes())
    p = codec.Palette(tuple(map(tuple, colors.tolist())), b"".join(rows))
    data = p.to_bytes()
    codec.read_cmp(data)
    return save_bytes(output, data) | {
        "fullbright": list(p.fullbright),
        "light_rows": 64,
    }


def _signature(t, bpp, pal):
    """OpenJKDF2-MotS-Fixes: exact scene palette lookup and little-endian pixel stream."""
    if bpp == 8:
        if not pal:
            return None
        first, g, last = np.asarray(pal.colors, dtype="<u2").T
        if t.transparent:
            lut = (first >> 3) | ((g >> 2) << 5) | ((last >> 3) << 11)
        else:
            lut = (first >> 3) | ((g >> 3) << 5) | ((last >> 3) << 10)
            lut[1:] |= 0x8000
        pixels = lut[np.frombuffer(t.levels[0], np.uint8)].astype("<u2").tobytes()
    elif bpp == 16:
        pixels = t.levels[0]
    else:
        raise ValueError("JKGM needs an 8- or 16-bit base.")
    return hashlib.md5(
        struct.pack("<II", t.width, t.height) + pixels, usedforsecurity=False
    ).hexdigest()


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
) -> dict:
    """Stage a JKGM pack for OpenJKDF2. Supply one still map or one animated frame per cel. Set path to the engine MAT lookup path."""
    if not re.fullmatch("[A-Za-z0-9_-]{1,60}", name):
        raise ValueError(
            "Choose a pack name with letters, digits, underscores or hyphens."
        )
    mat = codec.read_mat(archives.read_bytes(source))
    pal = palette_for(palette) or mat.palette
    if mat.bpp == 8 and not pal:
        raise ValueError("Choose the scene CMP for indexed signature matching.")
    if not 0 <= strength <= 1:
        raise ValueError("Use a displacement strength between 0 and 1.")
    path = (
        path or "mat/" + Path(source.replace("\\", "/").split("::")[-1]).name
    ).replace("\\", "/")
    if (
        not path.lower().endswith(".mat")
        or ".." in path
        or path.startswith("/")
        or ":" in path
    ):
        raise ValueError("Use a relative engine lookup path such as 3do/mat/mask.mat")
    maps = {
        k: images_from(v)
        for k, v in {
            "albedo": albedo,
            "emissive": emissive,
            "displacement": displacement,
        }.items()
        if v
    }
    if any(len(x) not in (1, len(mat.cels)) for x in maps.values()):
        raise ValueError("Use one map or one per cel")
    entries = []
    seen = set()
    warnings = []
    with new_directory(output) as stage:
        folder = stage / "jkgm" / "materials" / name
        folder.mkdir(parents=True)
        for i, c in enumerate(mat.cels):
            if c.texture is None:
                raise ValueError("A solid has no base texture signature.")
            tex = mat.textures[c.texture]
            sig = _signature(tex, mat.bpp, pal)
            if sig in seen:
                warnings.append(
                    "Repeated texture signature. Path-only matching for duplicate cels."
                )
            seen.add(sig)
            e = {
                "replaces": [{"name": path, "cel": i}],
                "replaces_signatures": [sig],
                "albedo_factor": [1, 1, 1, 1],
            }
            channels = {k: imgs[i % len(imgs)] for k, imgs in maps.items()}
            if "albedo" not in channels:
                channels["albedo"] = mat.image(i, palette=pal, light=None)
            for key, im in channels.items():
                if im.size != channels["albedo"].size:
                    raise ValueError("Use maps with matching dimensions.")
                file = f"cel-{i:03}-{key}.png"
                (folder / file).write_bytes(png(im))
                e[key + "_map"] = file
            if "emissive" in channels:
                e["emissive_factor"] = [1, 1, 1]
            if "displacement" in channels:
                e["displacement_factor"] = strength
            entries.append(e)
        if warnings:
            for e in entries:
                e["replaces_signatures"] = []
        (folder / "metadata.json").write_bytes(
            json_bytes({"name": name, "materials": entries})
        )
    return {
        "output": output,
        "pack": name,
        "path": path,
        "cels": len(entries),
        "warnings": warnings,
    }


def references(source: str, material_dir: str | None = None) -> dict:
    """Find MAT references in a 3DO, JKL or NDY and report missing files."""
    return interop.references(source, material_dir)


def handoff(
    source: str, output: str, palette: str | None = None, target: str = "both"
) -> dict:
    """Stage native materials and scripts for RED and/or Blender-Sith in a new folder."""
    return interop.handoff(source, output, palette, target)


def proof(
    source: str,
    output: str,
    palette: str | None = None,
    mip: int = 0,
    light: int = 63,
    fps: int = 6,
    columns: int = 4,
) -> dict:
    """Make a cel contact sheet (.png) or looping animation (.gif/.webp). FPS is a preview choice."""
    if not 1 <= fps <= 60 or not 1 <= columns <= 32:
        raise ValueError("Choose 1–60 fps and 1–32 columns.")
    mat = codec.read_mat(archives.read_bytes(source))
    pal = palette_for(palette) or mat.palette
    if mat.bpp == 8 and not pal:
        raise ValueError("Select a CMP for the preview.")
    sizes = [
        mat.textures[c.texture].size(mip) if c.texture is not None else (32, 32)
        for c in mat.cels
    ]
    width = max(w for w, _ in sizes)
    height = max(h for _, h in sizes)
    count = len(mat.cels)
    columns = min(count, columns)
    rows = (count + columns - 1) // columns
    if width * height * rows * columns > 64 * 1024**2 or count > 512:
        raise ValueError("Try a lower-resolution mip or fewer cels.")
    ext = Path(output).suffix.lower()
    if ext == ".png":
        sheet = Image.new("RGBA", (width * columns, height * rows))
        for i in range(count):
            sheet.paste(
                mat.image(i, mip, pal, light),
                ((i % columns) * width, (i // columns) * height),
            )
        data = png(sheet)
    elif ext in (".gif", ".webp"):
        frames = []
        for i in range(count):
            im = Image.new("RGBA", (width, height))
            im.paste(mat.image(i, mip, pal, light))
            frames.append(im)
        buf = io.BytesIO()
        kwargs = {"disposal": 2} if ext == ".gif" else {"lossless": True}
        frames[0].save(
            buf,
            ext[1:].upper(),
            save_all=True,
            append_images=frames[1:],
            duration=round(1000 / fps),
            loop=0,
            **kwargs,
        )
        data = buf.getvalue()
    else:
        raise ValueError("Use .png, .gif or .webp for a proof.")
    return save_bytes(output, data) | {"cels": count, "mip": mip, "light": light}


def palette(source: str, output: str, light: int = 63, scale: int = 16) -> dict:
    """Export a CMP as a lit swatch PNG or a 256-entry JASC-PAL. Report fixed-light indices."""
    p = palette_for(source)
    if not 1 <= scale <= 128:
        raise ValueError("Choose a swatch size between 1 and 128")
    colors = p.lit(light)
    if output.lower().endswith(".pal"):
        data = (
            "JASC-PAL\r\n0100\r\n256\r\n"
            + "".join(f"{r} {g} {b}\r\n" for r, g, b in colors)
        ).encode("ascii")
    elif output.lower().endswith(".png"):
        grid = Image.fromarray(np.array(colors, dtype=np.uint8).reshape(16, 16, 3))
        data = png(grid.resize((16 * scale, 16 * scale), Image.Resampling.NEAREST))
    else:
        raise ValueError("Choose a .pal or .png destination")
    return save_bytes(output, data) | {"light": light, "fullbright": p.fullbright}


COMMANDS = {
    fn.__name__: fn
    for fn in (
        profiles,
        inspect,
        browse,
        audit,
        extract,
        pack,
        patch_cnd,
        preview,
        convert,
        solid,
        batch,
        unpack,
        rebuild,
        make_palette,
        ramp,
        remap,
        fill,
        tint,
        light_audit,
        overrides,
        references,
        handoff,
        repair,
        zone,
        proof,
        palette,
    )
}
