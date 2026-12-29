"""Automation operations. Files are never implicitly overwritten."""

from __future__ import annotations

import io
import json
import struct
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
from PIL import Image

from . import archives, bitmap_set, codec, interop, jk16
from .cmp_tools import average_fill, edit_palette
from .colormaps import describe, fill, light_audit, ramp, remap, tint
from .core import (
    PROFILE_ALIASES,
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
    profile_name,
    save_bytes,
)
from .darkforces import BM, PALETTES, bm_import, read_bm
from .droid import droid_paint, droid_parts
from .emission import emissive, glow_mask, lit_mask, split_glow
from .jkgm import _signature as _signature  # noqa: PLC0414  (0.1 script compatibility)
from .jkgm import (
    jkgm_audit,
    jkgm_compile,
    jkgm_coverage,
    jkgm_fallback,
    jkgm_preview,
    jkgm_signatures,
    overrides,
)
from .library import export_library, find, rebuild_library, suggest_palette
from .multicmp import fit_palettes
from .patches import patch_library
from .planes import encode_level, export_mip, replace_mip, settle
from .recipes import compile_recipe, recipe
from .repair import repair
from .sequence import arrange
from .updates import update_status
from .zone import zone, zone_bake


def profiles() -> dict:
    """Return the supported target policies and encoder settings."""
    return {
        k: {
            **asdict(v),
            "aliases": [a for a, key in PROFILE_ALIASES.items() if key == k],
        }
        for k, v in PROFILES.items()
    }


def inspect(source: str, profile: str = "jk") -> dict:
    """Inspect a MAT or CMP, validate the selected target and verify lossless reserialization."""
    path, sep, key = str(source).partition("::")
    slots = []
    if sep:
        with archives.open_archive(path) as lib:
            entry = lib.entry(key)
            if entry.layout:
                slots = [s.slot for s in (entry, *entry.aliases)]
            data = lib.read(key)
    else:
        data = archives.read_bytes(source)
    out = {"source": source, "bytes": len(data), "sha256": digest(data)}
    if slots:
        out["cnd_slots"] = slots
    if data[:4] == BM:
        return out | read_bm(data)[1]
    if data[:4] != b"CMP " and str(source).lower().endswith(PALETTES):
        p = palette_for(source)
        return out | {
            "palette": True,
            "colors": len(p.colors),
            "light_table": bool(p.lights),
        }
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
    if mat.bpp == 16 and mat.textures:
        out["jk16_upload"] = jk16.report(mat)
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
    """List archive or ISO members. Use archive::member or disc.iso::library.gob::level.cnd::texture.mat as input to other tools."""
    if offset < 0 or not 1 <= limit <= 10000:
        raise ValueError("Use a nonnegative offset and limit 1–10000.")
    with archives.open_archive(source) as lib:
        metadata = (
            {"containers": lib.containers()}
            if str(source).lower().endswith(".iso")
            else {}
        )
        members = lib.names(all_files=all_files)
        if str(source).lower().endswith(".gob") and len(members) <= 5:
            profile = interop.red_profile(
                lib, members if all_files else lib.names(all_files=True)
            )
            if profile:
                metadata["review_profile"] = profile
        names = [m for m in members if search.casefold() in m.casefold()]
    return {
        **metadata,
        "source": source,
        "total": len(names),
        "offset": offset,
        "members": names[offset : offset + limit],
    }


def audit(source: str, profile: str = "jk", search: str = "") -> dict:
    """Check all MATs in one archive or one directory without writing any files. For openjk, fork and jkzone, grows_with_distance names large pictures whose smaller levels are drawn too large."""

    def run(items, reader):
        counts = {}
        issues = []
        growing = []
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
                verdict = check(mat, profile)
                errors = verdict["errors"]
                if verdict.get("grows_with_distance"):
                    growing.append(name)
                if mat.to_bytes() != data:
                    errors.append("Round trip changed bytes")
                else:
                    unchanged += 1
                counts[mat.format] = counts.get(mat.format, 0) + 1
            except (ValueError, OSError) as exc:
                errors = [str(exc)]
            if errors:
                issues.append({"name": name, "errors": errors})
        report = {
            "profile": profile,
            "total": count,
            "passed": count - len(issues),
            "byte_exact": unchanged,
            "formats": counts,
            "issues": issues,
            "ok": count > 0 and not issues,
        }
        if PROFILES[profile].large:
            report["grows_with_distance"] = growing
        return report

    profile = profile_name(profile)
    if Path(source).is_dir():
        return run(
            sorted(p.name for p in Path(source).iterdir() if p.is_file()),
            lambda n: archives.read_bytes(Path(source) / n),
        )
    with archives.open_archive(source) as lib:
        names = lib.names()
        report = run(names, lib.read)
        aliases = {}
        for name in names:
            if name.lower().endswith(".mat") and search.casefold() in name.casefold():
                entry = lib.entry(name)
                if entry.aliases and entry.layout:
                    aliases[name] = [s.slot for s in (entry, *entry.aliases)]
        if aliases:
            report["cnd_aliases"] = aliases
        return report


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


def patch_cnd(
    source: str,
    output: str,
    members: dict[str, str],
    relayout: bool = False,
    dry_run: bool = False,
    expected_plan: str | None = None,
) -> dict:
    """Create a new Jones CND with named MAT replacements. Relayout permits resizing, mip or format changes while keeping the cel count. Set expected_plan to plan_sha256 from a dry run. Verified campaign CND outputs include openjedaii.arguments for indy_run."""
    if not source.lower().endswith(".cnd"):
        raise ValueError("Select a loose or archived CND level.")
    return patch_library(
        source,
        output,
        members,
        relayout=relayout,
        dry_run=dry_run,
        expected_plan=expected_plan,
    )


def render(source, palette=None, cel=0, mip=0, light=63, channel="rgba", tile=1):
    data = archives.read_bytes(source)
    mat = read_bm(data)[0] if data[:4] == BM else codec.read_mat(data)
    pal = palette_for(palette)
    if channel in ("jk16", "jk16-alpha", "jk16-changes"):
        im = jk16.image(mat, cel, mip, channel)
    elif channel == "glow":
        im = glow_mask(mat, cel, pal, mip)
    elif channel == "indices":
        im = mat.indexed_image(cel, mip, pal, light)
    else:
        im = mat.image(cel, mip, pal, light)
        binding = mat.cels[cel].texture
        if channel == "lit":
            if binding is not None and mat.textures[binding].extra_flags & 2:
                im = lit_mask(im, light)
        elif channel == "rgb":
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
    """Export a MAT cel/mip to PNG, BMP, GIF, TGA, TIFF, WebP or JPEG. Use indices for lossless indexed PNG, or jk16, jk16-alpha and jk16-changes to simulate classic 16-bit uploads."""
    im = render(source, palette, cel, mip, light, channel, tile)
    return save_bytes(output, image_bytes(im, output)) | {
        "width": im.width,
        "height": im.height,
        "index_grayscale": not palette and inspect(source)["palette_required"],
    }


def image_bytes(im, output):
    """Encode a single exported image. Keep palette indices on PNG and BMP."""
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
        ".gif": "GIF",
    }.get(ext)
    if not fmt:
        raise ValueError("Choose PNG, BMP, GIF, TGA, TIFF, WebP or JPEG.")
    buf = io.BytesIO()
    if fmt == "JPEG":
        im = im.convert("RGB")
    if fmt == "BMP" and im.mode != "P":
        return codec.bmp_bytes(im)
    if fmt == "BMP":
        im = im.copy()
        im.info.clear()
    if fmt == "GIF" and im.mode == "RGBA":
        alpha = im.getchannel("A")
        im = im.convert("RGB").quantize(colors=255)
        im.paste(255, mask=alpha.point(lambda a: 255 if a < 128 else 0))
        im.info["transparency"] = 255
    if fmt == "WEBP":
        im.save(buf, fmt, lossless=True, exact=True)
    else:
        im.save(buf, fmt)
    return buf.getvalue()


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
    diffusion: bool = False,
    black: bool = False,
) -> dict:
    """Bake images or MATs in order into one material. Zero mips selects the profile limit, or one level over 256 px for openjk, fork and jkzone. Dry run computes without writing."""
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
        diffusion,
        black,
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
            "settings": asdict(opt) | {"format": mat.format},
            "requested_format": format,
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


def normalize_alpha(source: str, output: str, dry_run: bool = False) -> dict:
    """Make a flagged ARGB1555 copy from high-bit, low-bit or keyed RGB565 words. Keep existing mips. A 565 conversion rounds green from 6 to 5 bits."""
    mat = codec.read_mat(archives.read_bytes(source))
    source_format = mat.format
    keyed = source_format == "rgb565" and any(t.transparent for t in mat.textures)
    if not mat.textures or not (keyed or source_format in ("rgba5551", "rgba1555")):
        raise ValueError(
            "Expected a textured RGBA5551, ARGB1555 or keyed RGB565 material"
        )
    if any(
        codec._channels(codec._resolve(mat.color_info, t.transparent))
        != codec._channels(codec._FORMATS[source_format])
        for t in mat.textures
    ):
        raise ValueError("The channel layout differs between textures.")
    if any(t.extra_flags & 2 for t in mat.textures):
        raise ValueError(
            "This material uses alpha for glow. Split its emissive mask first."
        )
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination")

    def rotate(raw):
        words = np.frombuffer(raw, "<u2")
        return ((words >> 1) | (words << 15)).astype("<u2").tobytes()

    def from_key(raw, t):
        words = np.frombuffer(raw, "<u2")
        # Bound scratch storage even for long custom texture planes.
        result = np.empty_like(words)
        for start in range(0, len(words), 262144):
            w = words[start : start + 262144]
            green = (((w >> 5) & 63) * 31 + 31) // 63
            bits = ((w & 0xF800) >> 1) | (green << 5) | (w & 31)
            bits |= 0x8000
            if t.transparent:
                bits[w == t.key] = 0
            result[start : start + len(w)] = bits
        return result.tobytes()

    before = jk16.report(mat)["totals"]
    planes = []
    for t in mat.textures:
        if keyed:
            levels = tuple(from_key(b, t) for b in t.levels)
        elif source_format == "rgba5551":
            levels = tuple(rotate(b) for b in t.levels)
        else:
            levels = t.levels
        planes.append(
            replace(t, levels=levels, transparent=True, key=0 if keyed else t.key)
        )
    fixed = replace(mat, color_info=codec._FORMATS["rgba1555"], textures=tuple(planes))
    data = fixed.to_bytes()
    verified = codec.read_mat(data)
    if verified.to_bytes() != data:
        raise ValueError("Normalized material failed readback")
    result = {
        "from": source_format,
        "before": before,
        "after": jk16.report(verified)["totals"],
        "warnings": [
            "RGB565 color keys become cutouts. Green rounds from six bits to five."
        ]
        if keyed
        else [],
        "to": verified.format,
        "textures": len(planes),
        "mips": sum(len(t.levels) for t in planes),
        "changed_flags": sum(not t.transparent for t in mat.textures),
        "sha256": digest(data),
        "dry_run": dry_run,
    }
    return result if dry_run else result | save_bytes(output, data)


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


def unpack(
    source: str,
    output: str,
    palette: str | None = None,
    style: str = "png",
    cel: int | None = None,
) -> dict:
    """Export a native PNG workspace, or numbered jkpaint8 / jkpaint24 BMPs for all cels or one selected cel."""
    raw = archives.read_bytes(source)
    if style != "png":
        return bitmap_set.export(raw, source, output, palette_for(palette), style, cel)
    if cel is not None:
        raise ValueError(
            "Use jkpaint8 or jkpaint24 for cel selection. Native workspaces preserve every physical mip."
        )
    with new_directory(output) as dest:
        info = _workspace(raw, dest, palette_for(palette))
    return {
        "output": output,
        "levels": len(info["levels"]),
        "source_sha256": digest(raw),
    }


def _workspace(raw, dest, palette):
    mat = codec.read_mat(raw)
    pal = palette or mat.palette
    info = {"schema": 1, "sha256": digest(raw), "material": mat.info(), "levels": []}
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
    return info


def rebuild(
    source: str, output: str, redraw: bool = False, palette: str | None = None
) -> dict:
    """Reassemble an unpacked folder, updating only touched PNG or BMP levels, retaining original metadata and shared bindings. Reports outdated_mips below a repainted level. Use redraw to reduce them from it. A CMP keeps redrawn indices from glowing."""
    data, changes = _rebuild_data(source, redraw, palette_for(palette))
    return save_bytes(output, data) | changes


def _rebuild_data(source, redraw=False, lit=None, title=""):
    root = Path(source)
    manifest = json.loads((root / "prism.json").read_text("utf-8"))
    raw = archives.read_bytes(root / "original.mat")
    if manifest.get("schema") not in (1, 2) or digest(raw) != manifest["sha256"]:
        raise ValueError("Original material differs from manifest.")
    mat = codec.read_mat(raw)
    pal = None
    if "palette" in manifest:
        rgb = (root / "palette.rgb").read_bytes()
        if digest(rgb) != manifest["palette"] or len(rgb) != 768:
            raise ValueError("Palette differs from manifest.")
        pal = codec.Palette(tuple(struct.iter_unpack("3B", rgb)))
    # The workspace keeps colors only. The level's own CMP knows which ones glow.
    if lit and (pal is None or lit.colors == pal.colors):
        full = lit
    else:
        full = pal
    if manifest["schema"] == 2:
        data, changes = bitmap_set.restore(root, manifest, mat, pal)
        data, notes = settle(mat, data, full, redraw, title)
        return data, changes | notes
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
            levels[m] = encode_level(mat, tex, m, data, pal, name)
            changed.append(name)
        textures[t] = replace(tex, levels=tuple(levels))
    data = replace(mat, textures=tuple(textures)).to_bytes() if changed else raw
    data, notes = settle(mat, data, full, redraw, title)
    return data, {"edited": changed, "byte_exact": raw == data} | notes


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
    """Export lit swatches as PNG, JASC-PAL, GPL, ACT or six-bit VGA. Report fixed-light indices."""
    p = palette_for(source)
    if not 1 <= scale <= 128:
        raise ValueError("Choose a swatch size between 1 and 128")
    colors = p.lit(light)
    if output.lower().endswith(".pal"):
        data = (
            "JASC-PAL\r\n0100\r\n256\r\n"
            + "".join(f"{r} {g} {b}\r\n" for r, g, b in colors)
        ).encode("ascii")
    elif output.lower().endswith(".act"):
        data = np.asarray(colors, dtype=np.uint8).tobytes()
    elif output.lower().endswith(".gpl"):
        data = (
            "GIMP Palette\nName: Prism\nColumns: 16\n#\n"
            + "".join(
                f"{r:3} {g:3} {b:3}\tIndex {i}\n" for i, (r, g, b) in enumerate(colors)
            )
        ).encode("ascii")
    elif output.lower().endswith(".vga"):
        data = (np.asarray(colors, dtype=np.uint8) >> 2).tobytes()
    elif output.lower().endswith(".png"):
        grid = Image.fromarray(np.array(colors, dtype=np.uint8).reshape(16, 16, 3))
        data = png(grid.resize((16 * scale, 16 * scale), Image.Resampling.NEAREST))
    else:
        raise ValueError("Choose a .pal, .act, .gpl, .vga or .png destination")
    return save_bytes(output, data) | {"light": light, "fullbright": p.fullbright}


COMMANDS = {
    fn.__name__: fn
    for fn in (
        profiles,
        update_status,
        inspect,
        browse,
        find,
        suggest_palette,
        export_library,
        rebuild_library,
        audit,
        extract,
        pack,
        patch_cnd,
        patch_library,
        preview,
        convert,
        solid,
        arrange,
        normalize_alpha,
        droid_parts,
        droid_paint,
        bm_import,
        recipe,
        compile_recipe,
        emissive,
        split_glow,
        batch,
        unpack,
        export_mip,
        replace_mip,
        rebuild,
        make_palette,
        edit_palette,
        average_fill,
        ramp,
        remap,
        fit_palettes,
        fill,
        tint,
        light_audit,
        overrides,
        jkgm_signatures,
        jkgm_compile,
        jkgm_coverage,
        jkgm_audit,
        jkgm_preview,
        jkgm_fallback,
        references,
        handoff,
        repair,
        zone,
        zone_bake,
        proof,
        palette,
    )
}
