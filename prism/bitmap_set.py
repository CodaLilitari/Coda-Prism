"""JKPaint-style numbered BMP sets, with Prism metadata for a reversible return."""

import io
import re
from dataclasses import replace

import numpy as np
from PIL import Image

from . import archives, codec
from .cmp_tools import nearest
from .core import digest, json_bytes, new_directory, png
from .planes import encode_level
from .recipes import _bitmap, stem

STYLES = ("jkpaint8", "jkpaint24")


def _plan(mat, name, cel):
    if not isinstance(name, str) or not re.fullmatch(r"[0-9A-Za-z_-]{1,73}", name):
        raise ValueError("Invalid bitmap prefix")
    if cel is not None and (type(cel) is not int or not 0 <= cel < len(mat.cels)):
        raise ValueError("Select an existing cel")
    count = pixels = 0
    for i in range(len(mat.cels)) if cel is None else [cel]:
        t = mat.cels[i].texture
        tex = mat.textures[t] if t is not None else None
        levels = len(tex.levels) if tex else 1
        if levels > 26:
            raise ValueError("JKPaint uses one letter per level")
        for m in range(levels):
            w, h = tex.size(m) if tex else (32, 32)
            count += 1
            pixels += w * h
            if count > 16384 or pixels > 128 * 1024**2:
                raise ValueError("Use one cel or a native workspace for this set")
            yield i, t, m, f"{name}{i + 1}{chr(65 + m)}.bmp"


def _frame(mat, cel, mip, pal, style, quant):
    if mat.bpp == 8 or mat.cels[cel].texture is None:
        image = mat.indexed_image(cel, mip, pal, None)
    else:
        image = mat.image(cel, mip, pal, None)
    if style == "jkpaint24":
        return image.convert("RGB")
    if image.mode == "P":
        return image
    if not pal:
        raise ValueError("Select a destination palette for 8-bit BMP output")
    if quant is None:
        raise ValueError("Missing bitmap quantizer")
    data = quant.encode(np.asarray(image), 0, None)
    im = Image.frombytes("P", image.size, data)
    im.putpalette(pal.rgb_bytes())
    return im


def _settings(mat, style, pal):
    if style not in STYLES:
        raise ValueError("Choose png, jkpaint8 or jkpaint24")
    if (
        style == "jkpaint24"
        and (mat.bpp == 8 or any(c.texture is None for c in mat.cels))
        and not pal
    ):
        raise ValueError("Choose a palette for truecolor BMP output")
    if style == "jkpaint8" and mat.bpp != 8:
        if not pal:
            raise ValueError("Select a destination palette for 8-bit BMP output")
        return codec._Quantizer(pal, None, "allow", False)
    return None


def export(raw, source, output, pal, style, cel):
    mat = codec.read_mat(raw)
    pal = mat.palette or pal
    quant = _settings(mat, style, pal)
    name = stem(source)
    plan = list(_plan(mat, name, cel))
    info = {
        "schema": 2,
        "style": style,
        "prefix": name,
        "cel": cel,
        "sha256": digest(raw),
        "levels": [],
    }
    with new_directory(output) as folder:
        (folder / "original.mat").write_bytes(raw)
        if pal:
            (folder / "palette.rgb").write_bytes(pal.rgb_bytes())
            info["palette"] = digest(pal.rgb_bytes())
        for i, t, m, file in plan:
            im = _frame(mat, i, m, pal, style, quant)
            data = _bitmap(im, "indexed" if style == "jkpaint8" else "rgb24")
            (folder / file).write_bytes(data)
            info["levels"].append(
                {"cel": i, "texture": t, "mip": m, "file": file, "sha256": digest(data)}
            )
        (folder / "prism.json").write_bytes(json_bytes(info))
    warnings = []
    if style == "jkpaint24" or mat.bpp != 8:
        warnings.append(
            "BMP contains colors only. Prism preserves the original opacity or glow plane on return."
        )
    if mat.bpp != 8 and style == "jkpaint8":
        warnings.append(
            "BMP is reduced to the selected palette. Unedited pixels retain the original packed words."
        )
    return {
        "output": output,
        "levels": len(plan),
        "source_sha256": digest(raw),
        "style": style,
        "cels": len(mat.cels) if cel is None else 1,
        "warnings": warnings,
    }


def restore(root, manifest, mat, pal):
    name = manifest["prefix"]
    style = manifest["style"]
    plan = list(_plan(mat, name, manifest["cel"]))
    entries = manifest["levels"]
    if len(entries) != len(plan):
        raise ValueError("Invalid bitmap manifest")
    quant = _settings(mat, style, pal)
    changes = {}
    cels = list(mat.cels)
    edited = []
    for (i, t, m, file), entry in zip(plan, entries, strict=True):
        if (entry["cel"], entry["texture"], entry["mip"], entry["file"]) != (
            i,
            t,
            m,
            file,
        ):
            raise ValueError("Unexpected bitmap filename or binding")
        data = archives.read_bytes(root / file)
        if digest(data) == entry["sha256"]:
            continue
        if mat.version != 50:
            raise ValueError("Convert legacy files to v50 before editing")
        ref = _frame(mat, i, m, pal, style, quant)
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "BMP" or image.size != ref.size:
                raise ValueError(f"Keep the original BMP dimensions for {file}")
            if style == "jkpaint8":
                if image.mode not in ("P", "L"):
                    raise ValueError(f"Retain the indexed palette of {file}")
                raw = image.tobytes()
                expected = Image.frombytes("P", image.size, raw)
                expected.putpalette(
                    pal.rgb_bytes()
                    if pal
                    else bytes(n for n in range(256) for _ in range(3))
                )
                if image.convert("RGB").tobytes() != expected.convert("RGB").tobytes():
                    raise ValueError(f"Keep the original palette of {file}")
            if t is None:
                if (
                    style == "jkpaint24"
                    and image.convert("RGB").tobytes() == ref.tobytes()
                ):
                    continue
                values = image.getcolors(1)
                if not values:
                    raise ValueError("A solid cel needs one uniform color")
                value = (
                    raw[0]
                    if style == "jkpaint8"
                    else int(
                        nearest(image.convert("RGB").getpixel((0, 0)), pal.colors)[0]
                    )
                )
                cels[i] = replace(cels[i], color=value)
                edited.append(file)
                continue
            tex = mat.textures[t]
            old = tex.levels[m]
            if style == "jkpaint8" and mat.bpp == 8:
                packed = raw
            else:
                rgb = image.convert("RGB")
                dirty = np.any(
                    np.asarray(ref.convert("RGB")) != np.asarray(rgb), axis=-1
                ).ravel()
                if not dirty.any():
                    continue
                rgb.putalpha(mat.image(i, m, pal, None).getchannel("A"))
                packed = encode_level(mat, tex, m, png(rgb), pal, file)
                w = mat.bpp // 8
                before = np.frombuffer(old, np.uint8).reshape(-1, w).copy()
                before[dirty] = np.frombuffer(packed, np.uint8).reshape(-1, w)[dirty]
                packed = before.tobytes()
        if packed == old:
            continue
        if (t, m) in changes and packed != changes[t, m]:
            raise ValueError(
                "Conflicting edits to a shared texture. Keep one version of the changed plane."
            )
        changes[t, m] = packed
        edited.append(file)
    textures = tuple(
        replace(
            tex, levels=tuple(changes.get((i, m), b) for m, b in enumerate(tex.levels))
        )
        for i, tex in enumerate(mat.textures)
    )
    raw = replace(mat, cels=tuple(cels), textures=textures).to_bytes()
    if codec.read_mat(raw).to_bytes() != raw:
        raise ValueError("Bitmap project failed readback")
    affected = {k[0] for k in changes}
    return raw, {
        "edited": edited,
        "byte_exact": digest(raw) == manifest["sha256"],
        "affected_cels": [
            i for i, c in enumerate(cels) if c != mat.cels[i] or c.texture in affected
        ],
    }
