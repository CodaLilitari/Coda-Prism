"""Indexed color authoring. All table regeneration is explicit on native CMPs."""

from __future__ import annotations

import re
import struct
from dataclasses import replace

import numpy as np

from . import codec
from .colormaps import _indexed, describe
from .core import digest, palette_for, save_bytes


def _color(text):
    if not isinstance(text, str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", text):
        raise ValueError("Colors use six hexadecimal digits, e.g. #56CAB3")
    return tuple(bytes.fromhex(text.removeprefix("#")))


def _index(key):
    if isinstance(key, str) and key.isascii() and key.isdecimal() and len(key) <= 3:
        key = int(key)
    if type(key) is not int or not 0 <= key <= 255:
        raise ValueError("Use palette indices 0–255")
    return key


def nearest(rgb, palette, allowed=None):
    """Nearest squared RGB distance, with exact integer math and bounded buffers."""
    table = np.asarray(palette, np.int32)
    ids = np.asarray(range(256) if allowed is None else allowed, np.int32)
    if not len(ids):
        raise ValueError("No eligible colors remain")
    colors = table[ids]
    square = np.einsum("ij,ij->i", colors, colors)
    target = np.asarray(rgb, np.int32).reshape(-1, 3)
    answer = np.empty(len(target), np.uint8)
    for start in range(0, len(target), 1024):
        block = target[start : start + 1024]
        # The squared length of the target is constant across each row.
        dist = square - 2 * (block @ colors.T)
        answer[start : start + len(block)] = ids[dist.argmin(axis=1)]
    return answer


def light_rows(colors, fixed):
    rgb = np.asarray(colors, np.int32)
    values = (np.arange(64, dtype=np.int32)[:, None, None] * rgb + 31) // 63
    shades = [i for i in range(256) if i not in fixed or not any(rgb[i])]
    if not shades:
        rows = np.tile(np.arange(256, dtype=np.uint8), (64, 1))
    else:
        rows = nearest(values, rgb, shades).reshape(64, 256)
    rows[63] = np.arange(256, dtype=np.uint8)
    for i in fixed:
        rows[:, i] = i
    return rows.tobytes()


def blend_table(colors, percent):
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("Use a foreground weight of 0–100 percent")
    rgb = np.asarray(colors, np.int32)
    values = (rgb[:, None] * percent + rgb[None, :] * (100 - percent) + 50) // 100
    result = nearest(values, rgb).reshape(256, 256)
    # Keep identity for exact endpoint mixes even with duplicate colors.
    ids = np.arange(256, dtype=np.uint8)
    if percent == 0:
        result[:] = ids
    elif percent == 100:
        result[:] = ids[:, None]
    np.fill_diagonal(result, ids)
    return result.tobytes()


def compose(
    palette,
    edits=None,
    *,
    colors=None,
    background="000000",
    relight=False,
    fullbright=None,
    blend_percent=None,
    light_edits=None,
):
    """Change raw colors first, then regenerate requested tables, then apply manual light cells."""
    base = palette
    fresh = not base or not base.header
    if base and base.header and base.version != 30:
        raise ValueError(
            "Choose a JK v30 CMP or import a color table for a new v30 file"
        )
    if not fresh and not base.lights:
        raise ValueError("The source CMP has an incomplete light table")
    entries = list(colors or (base.colors if base else (_color(background),) * 256))
    seen = set()
    for key, text in (edits or {}).items():
        i = _index(key)
        if i in seen:
            raise ValueError("Duplicate color index")
        entries[i] = _color(text)
        seen.add(i)
    if not fresh and fullbright is not None and not relight:
        raise ValueError("Select relight to change fullbright indices")
    if fullbright is not None:
        fixed = {_index(n) for n in fullbright}
    elif base and base.lights:
        fixed = {i for i in base.fullbright if base.lights[i] == i}
    else:
        fixed = set()
    if fresh or relight:
        lights = light_rows(entries, fixed)
    else:
        lights = base.lights
    if light_edits:
        rows = bytearray(lights)
        cells = set()
        for key, value in light_edits.items():
            if not isinstance(key, str) or not re.fullmatch(
                r"[0-9]{1,2},[0-9]{1,3}", key
            ):
                raise ValueError("A light cell uses 'row,index'")
            level, index = map(int, key.split(","))
            if level > 63 or (level, index) in cells:
                raise ValueError("Use a distinct light cell at level 0–63")
            cells.add((level, index))
            rows[256 * level + _index(index)] = _index(value)
        lights = bytes(rows)
    head = bytearray(
        base.header
        if not fresh
        else struct.pack("<4sII3f40x", b"CMP ", 30, 0, 1.0, 1.0, 1.0)
    )
    flags = struct.unpack_from("<I", head, 8)[0]
    tail = b"" if fresh else base.tail
    if blend_percent is not None:
        if flags & 1:
            if len(tail) < (3 if flags & 4 else 1) * 65536:
                raise ValueError(
                    "Incomplete auxiliary tables. Start from a complete CMP or a color palette."
                )
            tail = tail[65536:]
        elif flags & 4 or tail:
            raise ValueError(
                "Cannot insert a blend table before an unclassified CMP tail"
            )
        tail = blend_table(entries, blend_percent) + tail
        struct.pack_into("<I", head, 8, flags | 1)
    return codec.Palette(tuple(entries), lights, 30, bytes(head), tail)


def edit_palette(
    output: str,
    source: str | None = None,
    edits: dict[str, str] | None = None,
    import_colors: str | None = None,
    background: str = "000000",
    relight: bool = False,
    fullbright: list[int] | None = None,
    blend_percent: int | None = None,
    light_edits: dict[str, int] | None = None,
    dry_run: bool = False,
) -> dict:
    """Create or edit a CMP v30. Pass {index: hex RGB} edits and optional {'row,index': target} light edits. Preserve existing tables unless requested."""
    if not output.lower().endswith(".cmp"):
        raise ValueError("Choose a .cmp destination")
    base = palette_for(source)
    donor = palette_for(import_colors)
    new = compose(
        base,
        edits,
        colors=donor.colors if donor else None,
        background=background,
        relight=relight,
        fullbright=fullbright,
        blend_percent=blend_percent,
        light_edits=light_edits,
    )
    return publish(new, base, output, dry_run)


def publish(new, base, output, dry_run):
    raw = new.to_bytes()
    check = codec.read_cmp(raw)
    if check != new or check.to_bytes() != raw:
        raise ValueError("CMP readback failed")
    report = describe(check)
    if base and base.header:
        changed = [i for i, (a, b) in enumerate(zip(base.colors, new.colors)) if a != b]
        report.update(
            changed_indices=changed,
            lights_changed=base.lights != new.lights,
            blend_changed=base.blend != new.blend,
        )
        if changed and base.lights == new.lights:
            report["warnings"].append(
                "Original light indices retained. Check their new colors."
            )
        if changed and base.blend and base.blend == new.blend:
            report["warnings"].append(
                "Original blend indices retained. Check translucent surfaces."
            )
        if base.header[8] & 4 and (changed or base.blend != new.blend):
            report["warnings"].append(
                "Additional auxiliary tables were preserved unchanged."
            )
    report.update(sha256=digest(raw), bytes=len(raw), dry_run=dry_run)
    if not dry_run:
        report.update(save_bytes(output, raw))
    return report


def average_fill(
    source: str,
    palette: str,
    output: str,
    dry_run: bool = False,
    allow_glow: bool = False,
) -> dict:
    """Choose each cel's nearest mean visible color for distant fill. Preserve solid and fully transparent cels."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination")
    mat = _indexed(source)
    pal = palette_for(palette)
    if not pal:
        raise ValueError("Choose the source palette")
    avoid = set()
    if not allow_glow and pal.lights:
        avoid = {i for i in pal.fullbright if any(pal.colors[pal.lights[i]])}
    table = np.asarray(pal.colors, np.int64)
    cache = {}
    changes = []
    cels = []
    for index, c in enumerate(mat.cels):
        color = c.color
        if c.texture is not None:
            tex = mat.textures[c.texture]
            if c.texture not in cache:
                hist = np.bincount(
                    np.frombuffer(tex.levels[0], np.uint8), minlength=256
                ).astype(np.int64)
                if tex.transparent:
                    hist[tex.key] = 0
                n = int(hist.sum())
                if n:
                    rgb = (hist @ table + n // 2) // n
                    eligible = [
                        i
                        for i in range(256)
                        if i not in avoid
                        and (not tex.transparent or i not in {tex.key, 0})
                    ]
                    cache[c.texture] = int(nearest(rgb, table, eligible)[0])
                else:
                    cache[c.texture] = None
            if cache[c.texture] is not None:
                color = cache[c.texture]
        if color != c.color:
            changes.append(index)
        cels.append(replace(c, color=color))
    raw = replace(mat, cels=tuple(cels)).to_bytes()
    readback = codec.read_mat(raw)
    if readback.textures != mat.textures or readback.to_bytes() != raw:
        raise ValueError("Unexpected change to texture data")
    result = {
        "changed_cels": changes,
        "before": [c.color for c in mat.cels],
        "after": [c.color for c in cels],
        "dry_run": dry_run,
        "sha256": digest(raw),
        "bytes": len(raw),
        "warnings": []
        if pal.lights or allow_glow
        else ["No light rows. Cannot identify fullbright indices."],
    }
    return result if dry_run else result | save_bytes(output, raw)
