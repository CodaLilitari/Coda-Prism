"""Data-only exchange with Mat16 and MatMaster bitmap recipes."""

from __future__ import annotations

import io
import json
import re
import struct
from dataclasses import replace
from pathlib import Path

from PIL import Image

from . import archives, codec
from .core import check, digest, json_bytes, new_directory, palette_for, save_bytes

LABELS = {
    "rgb565": "16-bit RGB565",
    "rgba1555": "16-bit ARGB1555",
    "rgba4444low": "16-bit RGBA4444",
    "rgba5551": "16-bit RGBA5551",
    "rgb24": "24-bit RGB",
    "rgba32low": "32-bit RGBA",
    "indexed": "8-bit INDEXED",
    "color": "8-bit COLOR",
}
ALIASES = {
    "rgba32": "rgba32low",
    "rgba4444": "rgba4444low",
    "abgr4444": "rgba4444low",
    "rgb555": "rgb565",
    "abgr1555": "rgba1555",
}
INDEXED = {
    "8-bit indexed",
    "8-bit trans indexed",
    "8-bit indexed int cmp",
    "8-bit indexed trans int cmp",
}


def stem(name):
    short = Path(str(name).split("::")[-1].replace("\\", "/")).stem
    leaf = re.sub(r"[^a-zA-Z0-9_-]+", "_", short)[:72] or "material"
    return (
        "_" + leaf
        if re.fullmatch("con|prn|aux|nul|com[1-9]|lpt[1-9]", leaf, re.IGNORECASE)
        else leaf
    )


def _bitmap(im, fmt):
    if fmt in ("indexed", "color", "rgb24"):
        with io.BytesIO() as buf:
            im.info.clear()
            (im.convert("RGB") if fmt == "rgb24" else im).save(buf, "BMP")
            return buf.getvalue()
    if fmt in ("rgb565", "rgba1555"):
        t = codec.build_mat([im], fmt, transparent=False).textures[0]
        w, h = im.size
        bits = t.levels[0]
        pixels = b"".join(
            bits[i : i + w * 2] + bytes(2 * (w % 2))
            for i in range((h - 1) * w * 2, -1, -w * 2)
        )
        masks = (
            (0xF800, 0x7E0, 0x1F, 0)
            if fmt == "rgb565"
            else (0x7C00, 0x3E0, 0x1F, 0x8000)
        )
        offset = 122
        return (
            struct.pack("<2sI4xI", b"BM", offset + len(pixels), offset)
            + struct.pack(
                "<IiiHHIIiiII", 108, w, h, 1, 16, 3, len(pixels), 3780, 3780, 0, 0
            )
            + struct.pack("<5I48x", *masks, 0x73524742)
            + pixels
        )
    return codec.bmp_bytes(im)


def _export(data, name, folder, pal, style, preserve):
    if style not in ("mat16s", "mtm"):
        raise ValueError("Choose mat16s or mtm")
    mat = codec.read_mat(data)
    if style == "mtm" and mat.bpp != 8:
        raise ValueError("Use mat16s for packed color, or convert to indexed first")
    mixed = any(c.texture is None for c in mat.cels) and bool(mat.textures)
    if mixed:
        raise ValueError("Use unpack for mixed solid and textured cels")
    fmt = ALIASES.get(mat.format, mat.format) if mat.textures else "color"
    if fmt not in LABELS:
        raise ValueError("Use unpack for custom bit layouts")
    pal = pal or mat.palette
    label = LABELS[fmt]
    flags = {t.extra_flags & 2 for t in mat.textures}
    if len(flags) > 1:
        raise ValueError("Use unpack for mixed glow and opacity")
    trans = any(t.transparent for t in mat.textures)
    if fmt == "indexed":
        if mat.palette:
            label = "8-bit INDEXED trans int CMP" if trans else "8-bit INDEXED int CMP"
        elif trans:
            label = "8-bit trans INDEXED"
    if flags == {2}:
        label += " emissive"
    title = stem(name)
    header = ["MATM" if style == "mtm" else "MAT16", f"FILENAME: {title}.mat"]
    warnings = []
    if style == "mtm":
        header.append("")
        if trans:
            warnings.append(
                "In MatMaster, check transparency on import. Prism retains flags via the companion file."
            )
    else:
        header.append(f"FORMAT: {label}")
        if trans:
            header.append("TRANSPARENT: 1")
    solid = style == "mtm" and fmt == "color"
    header.append(("COLORS: " if solid else "TEXTURES: ") + str(len(mat.cels)))
    hashes = {}
    for i, c in enumerate(mat.cels):
        if solid:
            header.append(str(c.color))
            continue
        count = 1 if c.texture is None else len(mat.textures[c.texture].levels)
        if style == "mtm" and count > 4:
            raise ValueError("MatMaster uses up to four mip levels")
        names = []
        for m in range(count):
            if style == "mtm":
                suffix = "-" + chr(97 + m) if count > 1 else ""
                file = f"{title}-{i}{suffix}.bmp"
            else:
                file = f"{title}_Cell{i}" + (f"_Mip{m - 1}" if m else "") + ".bmp"
            image = (mat.indexed_image if mat.bpp == 8 else mat.image)(i, m, pal, None)
            blob = _bitmap(image, fmt)
            (folder / file).write_bytes(blob)
            hashes[file] = digest(blob)
            names.append(file)
        header.append("|".join(names))
    script = title + "." + style
    text = ("\r\n".join(header) + "\r\n").encode("ascii")
    (folder / script).write_bytes(text)
    if preserve:
        (folder / (script + ".original")).write_bytes(data)
        manifest = {
            "schema": 1,
            "original": digest(data),
            "script": digest(text),
            "planes": hashes,
        }
        (folder / (script + ".json")).write_bytes(json_bytes(manifest))
    if fmt != mat.format and mat.textures:
        warnings.append(
            f"External editor uses {fmt}. The Prism companion retains the original {mat.format} layout."
        )
    if mat.bpp == 8 and not pal:
        warnings.append("No CMP selected. Grayscale BMPs retain the original indices.")
    if not preserve:
        warnings.append(
            "External scripts cannot retain all MAT metadata and shared bindings."
        )
    return {
        "script": script,
        "planes": len(hashes),
        "cels": len(mat.cels),
        "warnings": warnings,
    }


def recipe(
    source: str,
    output: str,
    palette: str | None = None,
    style: str = "mat16s",
    preserve: bool = True,
) -> dict:
    """Export Mat16S or indexed MTM, editable BMPs and optional byte-preserving Prism companions to a new directory."""
    data = archives.read_bytes(source)
    with new_directory(output) as folder:
        result = _export(data, source, folder, palette_for(palette), style, preserve)
    return result | {"output": output}


def _parse(text):
    if len(text) > 2 * 1024**2:
        raise ValueError("Oversized material definition")
    try:
        data = text.decode("utf-8-sig")
    except UnicodeDecodeError:
        data = text.decode("cp1252")
    lines = [line.strip() for line in data.splitlines() if line.strip()]
    if not lines or lines[0].upper() not in ("MAT16", "MATM"):
        raise ValueError("Expected a MAT16 or MATM recipe")
    attrs = {}
    for i, line in enumerate(lines[1:], 1):
        key, sep, value = line.partition(":")
        key = key.upper()
        if not sep or key in attrs:
            raise ValueError("Invalid or duplicate recipe field")
        attrs[key] = value.strip()
        if key in ("COLORS", "TEXTURES"):
            rows = lines[i + 1 :]
            if not 1 <= len(rows) == int(value) <= 256:
                raise ValueError("Recipe count must match its 1–256 rows")
            break
    else:
        raise ValueError("Recipe has no cel definitions")
    if key == "COLORS":
        return codec.solid_mat([int(r) for r in rows])
    label = attrs.get(
        "FORMAT", "8-bit INDEXED" if lines[0].upper() == "MATM" else ""
    ).lower()
    glow = label.endswith(" emissive")
    label = label.removesuffix(" emissive")
    fmt = (
        "indexed"
        if label in INDEXED
        else next((k for k, v in LABELS.items() if v.lower() == label), None)
    )
    if not fmt or glow and fmt not in ("rgba1555", "rgba5551", "rgba4444low"):
        raise ValueError("Unsupported Mat16 format")
    transparent = attrs.get("TRANSPARENT", "0") == "1" or " trans " in label
    return fmt, glow, transparent, "int cmp" in label, [r.split("|") for r in rows]


def _read_sibling(path, name):
    if (
        not name
        or name in (".", "..")
        or re.search(r'[\x00-\x1f/:\\<>|?*"]', name)
        or not name.lower().endswith(".bmp")
    ):
        raise ValueError("Recipes use adjacent BMP filenames only")
    file = path.parent / name
    if file.is_symlink() or not file.resolve().is_relative_to(path.parent.resolve()):
        raise ValueError("Expected an adjacent bitmap")
    return archives.read_bytes(file)


def _bmp(data, fmt):
    if len(data) < 54 or data[:2] != b"BM":
        raise ValueError("Expected BMP image data")
    if fmt in ("color", "indexed") and data[28:30] == b"\x08\x00":
        with Image.open(io.BytesIO(data), formats=("BMP",)) as image:
            codec._dimensions(*image.size)
            if image.mode not in ("L", "P"):
                raise ValueError("Use a paletted BMP")
            pixels = image.tobytes()
            pal = image.getpalette()
            rgb = bytes(pal) if pal else bytes(x for x in range(256) for _ in range(3))
            if len(rgb) != 768:
                raise ValueError("Expected exactly 256 palette entries")
            return (
                image.size,
                pixels,
                codec.Palette(tuple(struct.iter_unpack("3B", rgb))),
            )
    return codec.bmp_image(
        data, use_reserved=fmt not in ("rgb24", "rgb565", "indexed", "color")
    )


def _companion(path, text):
    """The original MAT behind an unchanged script, with the digests of its bitmaps."""
    side = Path(str(path) + ".json")
    backup = Path(str(path) + ".original")
    if not (side.is_file() and backup.is_file()):
        return None, {}
    if side.is_symlink() or backup.is_symlink() or side.stat().st_size > 4 * 1024**2:
        raise ValueError("Invalid recipe companion")
    receipt = json.loads(side.read_bytes())
    if receipt.get("schema") != 1 or receipt.get("script") != digest(text):
        return None, {}
    data = archives.read_bytes(backup)
    if digest(data) != receipt["original"]:
        raise ValueError("Companion original differs from recipe")
    return codec.read_mat(data), receipt["planes"]


def settle_recipe(source, mat, pal, redraw, name=""):
    """Compare an edited recipe with its companion. Without one nothing is known."""
    from .planes import settle

    path = Path(source)
    before, _ = _companion(path, archives.read_bytes(path))
    if before is None or len(before.textures) != len(mat.textures):
        return mat, {}
    data, notes = settle(before, mat.to_bytes(), pal, redraw, name)
    return codec.read_mat(data), notes


def read_recipe(source, pal=None, keep=True):
    path = Path(source)
    text = archives.read_bytes(path)
    parsed = _parse(text)
    orig, hashes = _companion(path, text) if keep else (None, {})
    if isinstance(parsed, codec.Material):
        # MTM COLORS has no BMPs. Its companion can still hold legacy header
        # fields, per-cel metadata and trailing bytes absent from the script.
        if orig is not None:
            if orig.textures or [c.color for c in orig.cels] != [
                c.color for c in parsed.cels
            ]:
                raise ValueError("Companion has different swatches")
            return orig, [], True
        return parsed, [], False
    fmt, glow, trans, internal, rows = parsed
    if orig and len(orig.cels) != len(rows):
        raise ValueError("Companion cel count does not match the recipe")
    edited = []
    textures = []
    solids = []
    replacements = {}
    total = 0
    embedded = None
    for i, row in enumerate(rows):
        if not 1 <= len(row) <= 31 or (fmt == "color" and len(row) != 1):
            raise ValueError("Invalid number of mip levels")
        old = orig.cels[i].texture if orig else None
        texture = orig.textures[old] if old is not None else None
        fmt_out = orig.format if texture else fmt
        levels = []
        for m, file in enumerate(row):
            file = file.strip()
            data = _read_sibling(path, file)
            total += len(data)
            if total > 512 * 1024**2:
                raise ValueError("Recipe exceeds 512 MiB")
            if orig and hashes.get(file) == digest(data):
                if texture:
                    if not m:
                        width, height = texture.size()
                    levels.append(texture.levels[m])
                else:
                    solids.append(orig.cels[i].color)
                continue
            edited.append(file)
            bmp = _bmp(data, fmt)
            if isinstance(bmp, tuple):
                size, pixels, rgb = bmp
                if fmt == "color":
                    if len(set(pixels)) != 1:
                        raise ValueError("Use one palette index for a solid cel")
                    solids.append(pixels[0])
                    continue
                if internal:
                    if embedded and embedded.colors != rgb.colors:
                        raise ValueError("Embedded BMP palettes differ")
                    embedded = rgb
            else:
                if fmt == "color":
                    raise ValueError("Use 8-bit indexed BMPs for solids")
                size = bmp.size
                if fmt == "indexed" and not pal:
                    raise ValueError(
                        "Use an indexed BMP or select a destination palette"
                    )
                pixels = (
                    codec.build_mat(
                        [bmp],
                        fmt_out,
                        palette=pal,
                        transparent=(texture.transparent if texture else trans),
                        key=texture.key if texture and texture.transparent else 0,
                    )
                    .textures[0]
                    .levels[0]
                )
            if not m:
                width, height = size
            if size != (max(1, width >> m), max(1, height >> m)) or (
                texture and texture.size(m) != size
            ):
                raise ValueError(f"Wrong mip dimensions in {file}")
            levels.append(pixels)
        if fmt == "color":
            continue
        if texture:
            for m, raw in enumerate(levels):
                if (
                    raw != texture.levels[m]
                    and replacements.setdefault((old, m), raw) != raw
                ):
                    raise ValueError("Conflicting edits to shared texture")
        else:
            textures.append(
                codec.Texture(
                    width,
                    height,
                    tuple(levels),
                    not glow and (trans or fmt == "rgba1555"),
                    0,
                    2 if glow else 0,
                )
            )
    if orig and not edited:
        return orig, [], True
    if solids:
        mat = codec.solid_mat(solids)
        if orig:
            mat = replace(
                orig,
                cels=tuple(
                    replace(c, color=solids[i]) for i, c in enumerate(orig.cels)
                ),
            )
    elif orig:
        if orig.version != 50:
            raise ValueError("Convert a legacy MAT before editing it")
        mat = replace(
            orig,
            textures=tuple(
                replace(
                    t,
                    levels=tuple(
                        replacements.get((i, m), raw) for m, raw in enumerate(t.levels)
                    ),
                )
                for i, t in enumerate(orig.textures)
            ),
        )
    else:
        info = codec._FORMATS[fmt]
        mat = codec.Material(
            50,
            3 if internal else 2,
            info,
            tuple(codec.Cel(i) for i in range(len(rows))),
            tuple(textures),
            (embedded or pal) if internal else None,
        )
    mat.validate()
    return mat, edited, False


def compile_recipe(
    source: str,
    output: str,
    palette: str | None = None,
    profile: str = "custom",
    preserve: bool = True,
    dry_run: bool = False,
    redraw: bool = False,
) -> dict:
    """Rebuild a .mtm or .mat16s. FILENAME is descriptive only. Use preserve=False to ignore Prism companions. With a companion, reports outdated_mips below a repainted level. Use redraw to reduce them from it."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination")
    pal = palette_for(palette)
    mat, changes, exact = read_recipe(source, pal, preserve)
    notes = {}
    if preserve and not exact:
        mat, notes = settle_recipe(source, mat, pal, redraw)
    report = check(mat, profile)
    if not report["ok"] and not (exact and profile == "custom"):
        raise ValueError(", ".join(report["errors"]))
    data = mat.to_bytes()
    result = {
        "dry_run": dry_run,
        "format": mat.format,
        "cels": len(mat.cels),
        "byte_exact": exact,
        "changed_or_new": changes,
        "sha256": digest(data),
    }
    result |= notes | {"warnings": report["warnings"] + notes.get("warnings", [])}
    if not dry_run:
        result.update(save_bytes(output, data))
    return result
