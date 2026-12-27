"""Keep Mat16 glow masks, palette fullbrights and transparency distinct."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from PIL import Image, ImageChops

from . import archives, codec
from .core import images_from, new_directory, palette_for, png, save_bytes


def glow_mask(mat, cel, pal=None, mip=0):
    binding = mat.cels[cel].texture
    if mat.bpp == 8:
        pal = pal or mat.palette
        if not pal or not pal.lights:
            raise ValueError("Provide the full scene CMP for indexed glow")
        im = mat.indexed_image(cel, mip, pal, None)
        table = np.zeros(256, np.uint8)
        for idx in pal.fullbright:
            if any(pal.colors[pal.lights[idx]]):
                table[idx] = 255
        if binding is not None and mat.textures[binding].transparent:
            table[mat.textures[binding].key] = 0
        return Image.fromarray(table[np.asarray(im)])
    if (
        binding is None
        or not mat.textures[binding].extra_flags & 2
        or not mat.color_info[11]
    ):
        raise ValueError(
            "Expected a Mat16 mask (flag 2 with alpha bits) or a lit indexed material"
        )
    return mat.image(cel, mip, pal, None).getchannel("A")


def lit_mask(image, light=63):
    """Display a packed mask as opaque color under neutral incident light."""
    if not 0 <= light <= 63:
        raise ValueError("Choose a light level from 0 to 63")
    rgb = image.convert("RGB")
    dim = rgb.point(lambda n: n * light / 63)
    return Image.composite(rgb, dim, image.getchannel("A")).convert("RGBA")


def emissive(
    source: str,
    output: str,
    mask: str | None = None,
    format: str = "rgba1555",
    mips: int = 0,
    threshold: int = 128,
    bmp_alpha: bool = False,
) -> dict:
    """Encode Mat16 flag 2. A grayscale mask or source alpha controls glow. One still mask may serve all cels."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination")
    frames = images_from(source, bmp_alpha=bmp_alpha)
    masks = images_from(mask) if mask else []
    final = build_emissive(frames, masks, format, mips, threshold)
    data = final.to_bytes()
    return save_bytes(output, data) | {
        "material": codec.read_mat(data).info(),
        "warnings": ["Flag 2 is a Mat16 extension. Use JKGM for OpenJKDF2 glow."],
    }


def build_emissive(frames, masks, format, mips, threshold):
    if not frames:
        raise ValueError("Provide an image")
    if format not in ("rgba1555", "rgba4444low", "rgba5551", "rgba4444"):
        raise ValueError("Choose rgba1555, rgba4444low, rgba5551 or rgba4444")
    if masks and len(masks) not in (1, len(frames)):
        raise ValueError("Supply one mask or one per cel")
    textures = []
    for i, im in enumerate(frames):
        selected = masks[i % len(masks)].convert("L") if masks else im.getchannel("A")
        if selected.size != im.size:
            raise ValueError("Use masks at the same dimensions as the art")
        levels = []
        color = im.convert("RGB")
        count = mips or min(im.size).bit_length()
        if not 1 <= count <= max(im.size).bit_length():
            raise ValueError("Invalid number of mip levels")
        for level in range(count):
            size = tuple(max(1, x >> level) for x in im.size)
            if level:
                # Glow is data. An unlit pixel still contributes to RGB in every mip.
                color = color.resize(size, Image.Resampling.BOX)
                selected = selected.resize(size, Image.Resampling.BOX)
            rgba = color.copy()
            rgba.putalpha(selected)
            mat = codec.build_mat([rgba], format, threshold=threshold)
            levels.append(mat.textures[0].levels[0])
        textures.append(codec.Texture(*im.size, tuple(levels), False, 0, 2))
    final = replace(
        mat,
        textures=tuple(textures),
        cels=tuple(codec.Cel(texture=i) for i in range(len(frames))),
    )
    return final


def split_glow(
    source: str,
    output: str,
    palette: str | None = None,
    light: int = 0,
    all_mips: bool = False,
) -> dict:
    """Split packed masks or constant nonblack CMP indices to albedo, grayscale mask, emissive PNG and a light study."""
    mat = codec.read_mat(archives.read_bytes(source))
    pal = palette_for(palette) or mat.palette
    report = []
    with new_directory(output) as folder:
        for i, c in enumerate(mat.cels):
            count = (
                len(mat.textures[c.texture].levels)
                if all_mips and c.texture is not None
                else 1
            )
            for m in range(count):
                mask = glow_mask(mat, i, pal, m)
                base = mat.image(i, m, pal, None)
                if mat.bpp == 8:
                    study = mat.image(i, m, pal, light)
                    emitted = mat.image(i, m, pal, 0)
                else:
                    study = lit_mask(base, light)
                    base.putalpha(255)
                    emitted = base
                glow = ImageChops.multiply(emitted.convert("RGB"), mask.convert("RGB"))
                for key, im in (
                    ("albedo", base),
                    ("mask", mask),
                    ("emissive", glow),
                    ("lit", study),
                ):
                    (folder / f"cel-{i:03}-mip-{m:02}-{key}.png").write_bytes(png(im))
                report.append(
                    {
                        "cel": i,
                        "mip": m,
                        "lit_pixels": sum(mask.histogram()[1:]),
                        "size": list(mask.size),
                    }
                )
    return {"output": output, "levels": report, "light": light}
