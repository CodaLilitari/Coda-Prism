"""Read or change one physical mip without regenerating its neighbors."""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path

from PIL import Image

from . import archives, codec
from .core import check, digest, palette_for, png, save_bytes
from .recipes import _bitmap


def binding(mat, cel, mip):
    c = mat.cels[codec._integer(cel, "Cel", 0, len(mat.cels) - 1)]
    if c.texture is None:
        raise ValueError("This is a solid cel. Use fill to edit its color.")
    t = c.texture
    w, h = mat.textures[t].size(mip)
    return {
        "cel": cel,
        "texture": t,
        "mip": mip,
        "width": w,
        "height": h,
        "affected_cels": [i for i, item in enumerate(mat.cels) if item.texture == t],
    }


def export_plane(mat, output, pal, cel, mip):
    info = binding(mat, cel, mip)
    tex = mat.textures[info["texture"]]
    fn = mat.indexed_image if mat.bpp == 8 else mat.image
    im = fn(cel, mip, pal, light=None)
    ext = Path(output).suffix.lower()
    warnings = []
    if ext == ".png":
        data = png(im)
    elif ext == ".bmp":
        fmt = mat.format
        if mat.bpp == 8:
            if tex.transparent:
                warnings.append(
                    f"Indexed BMP stores indices. The MAT supplies color key {tex.key}."
                )
        elif tex.transparent and not codec._resolve(mat.color_info, True)[11]:
            fmt = "rgba32"
        data = _bitmap(im, fmt)
        info["bmp_bits"] = int.from_bytes(data[28:30], "little")
    else:
        raise ValueError("Choose .png or .bmp")
    return save_bytes(output, data) | info | {"warnings": warnings}


def export_mip(
    source: str, output: str, cel: int = 0, mip: int = 0, palette: str | None = None
) -> dict:
    """Export one unlit stored plane as indexed or truecolor PNG or BMP. Reports all cels sharing it."""
    mat = codec.read_mat(archives.read_bytes(source))
    return export_plane(mat, output, palette_for(palette), cel, mip)


def encode_level(
    mat, tex, mip, data, pal, name, *, indices=False, dither=False, bmp_alpha=False
):
    """Preserve original index numbers on matching indexed edits. Never rescale."""
    if mat.version != 50:
        raise ValueError("Convert legacy material to version 50 before editing.")
    if data[:2] == b"BM" and (bmp_alpha or data[28:30] == b"\x10\x00") and not indices:
        source = codec.bmp_image(data, use_reserved=bmp_alpha)
    else:
        source = Image.open(io.BytesIO(data))
    with source as im:
        if im.size != tex.size(mip):
            w, h = tex.size(mip)
            raise ValueError(f"Size mismatch in {name}. Expected {w} × {h}.")
        if getattr(im, "is_animated", False):
            raise ValueError("Choose a single image for one mip.")
        if indices:
            if mat.bpp != 8 or im.mode not in ("P", "L"):
                raise ValueError(
                    "Raw indices need a paletted or grayscale image and an indexed MAT."
                )
            if dither:
                raise ValueError("Dithering would change the requested indices.")
            return im.tobytes()
        if mat.bpp == 8 and (im.mode == "P" or im.mode == "L" and im.format == "BMP"):
            # BMP carries no color key. Compare just its RGB, but require PNG tRNS too.
            values = im.tobytes()
            mapped = Image.frombytes("P", im.size, values)
            mapped.putpalette(
                pal.rgb_bytes()
                if pal
                else bytes(n for n in range(256) for _ in range(3))
            )
            if tex.transparent:
                mapped.info["transparency"] = tex.key
            mode = "RGB" if im.format == "BMP" else "RGBA"
            if im.convert(mode).tobytes() != mapped.convert(mode).tobytes():
                raise ValueError(
                    f"{name} uses a different palette or transparency. Preserve the table, convert to RGBA with the source CMP, or explicitly import raw indices."
                )
            return values
        resolved = codec._resolve(mat.color_info, tex.transparent)
        fmt = next(
            (
                k
                for k, v in codec._FORMATS.items()
                if v[1] == mat.bpp and codec._channels(v) == codec._channels(resolved)
            ),
            None,
        )
        if not fmt:
            raise ValueError("Custom layout. Use convert to bake a fresh MAT.")
        if mat.bpp == 8 and not pal:
            raise ValueError("Load the source CMP before quantizing an RGB edit.")
        return (
            codec.build_mat(
                [im.convert("RGBA")],
                fmt,
                palette=pal,
                transparent=tex.transparent,
                key=tex.key if tex.transparent and not resolved[11] else 0,
                dither=dither,
            )
            .textures[0]
            .levels[0]
        )


def extended(mat, cel, profile):
    """Plan one additional physical level. Its blank pixels are strictly temporary."""
    details = binding(mat, cel, 0)
    t = details["texture"]
    tex = mat.textures[t]
    m = len(tex.levels)
    if m >= max(tex.width, tex.height).bit_length():
        raise ValueError("The mip chain is already at 1 × 1")
    area = max(1, tex.width >> m) * max(1, tex.height >> m)
    blank = bytes(area * (mat.bpp // 8))
    textures = list(mat.textures)
    textures[t] = replace(tex, levels=(*tex.levels, blank))
    new = replace(mat, textures=tuple(textures))
    verdict = check(new, profile)
    if not verdict["ok"]:
        raise ValueError(
            "Cannot append for this profile. " + " ".join(verdict["errors"])
        )
    return new, m


def patched(
    mat,
    data,
    pal,
    cel,
    mip,
    *,
    indices=False,
    dither=False,
    bmp_alpha=False,
    append=False,
    detach=False,
    profile="jk",
):
    original = mat
    prior = binding(mat, cel, 0)
    detached = detach and len(prior["affected_cels"]) > 1
    if detached:
        if mat.version != 50 or mat.kind != 2:
            raise ValueError("Detach requires a type 2, v50 MAT")
        cels = list(mat.cels)
        cels[cel] = replace(cels[cel], texture=len(mat.textures))
        mat = replace(
            mat,
            cels=tuple(cels),
            textures=(*mat.textures, mat.textures[prior["texture"]]),
        )
    if append:
        mat, next_mip = extended(mat, cel, profile)
        if mip not in (0, next_mip):
            raise ValueError(f"The next level is {next_mip}. Omit mip when appending.")
        mip = next_mip
    details = binding(mat, cel, mip)
    t = details["texture"]
    tex = mat.textures[t]
    old = tex.levels[mip]
    plane = encode_level(
        mat,
        tex,
        mip,
        data,
        pal or mat.palette,
        "new mip" if append else "replacement",
        indices=indices,
        dither=dither,
        bmp_alpha=bmp_alpha,
    )
    levels = list(tex.levels)
    levels[mip] = plane
    textures = list(mat.textures)
    textures[t] = replace(tex, levels=tuple(levels))
    updated = replace(mat, textures=tuple(textures))
    if detached and not append:
        verdict = check(updated, profile)
        if not verdict["ok"]:
            raise ValueError(
                "Cannot detach for this profile. " + " ".join(verdict["errors"])
            )
    blob = updated.to_bytes()
    if codec.read_mat(blob).to_bytes() != blob or len(plane) != len(old):
        raise ValueError("The replacement could not be verified.")
    return updated, details | {
        "format": mat.format,
        "byte_exact": updated == original,
        "appended": append,
        "detached": detached,
        "original_texture": prior["texture"],
        "original_cels": prior["affected_cels"],
        "image_sha256": digest(data),
        "previous_plane_sha256": None if append else digest(old),
        "plane_sha256": digest(plane),
        "sha256": digest(blob),
        "bytes": len(blob),
        "warnings": ["All cels bound to this texture will change together."]
        if len(details["affected_cels"]) > 1 and (append or plane != old)
        else [],
    }


def replace_mip(
    source: str,
    image: str,
    output: str,
    cel: int = 0,
    mip: int = 0,
    palette: str | None = None,
    indices: bool = False,
    dither: bool = False,
    bmp_alpha: bool = False,
    dry_run: bool = False,
    append: bool = False,
    detach: bool = False,
    profile: str = "jk",
) -> dict:
    """Replace one exact-size plane or append the next smaller level. Detach to edit a shared cel alone. The selected profile gates structural changes."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination")
    raw = archives.read_bytes(source)
    updated, report = patched(
        codec.read_mat(raw),
        archives.read_bytes(image),
        palette_for(palette),
        cel,
        mip,
        indices=indices,
        dither=dither,
        bmp_alpha=bmp_alpha,
        append=append,
        detach=detach,
        profile=profile,
    )
    report.update(source_sha256=digest(raw), dry_run=dry_run)
    return report if dry_run else report | save_bytes(output, updated.to_bytes())
