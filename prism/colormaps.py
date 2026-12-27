"""Native indexed editing and analysis of JK-style 64-row light maps."""

import math
import struct
from dataclasses import replace

import numpy as np

from . import archives, codec
from .core import digest, save_bytes


def describe(p):
    info = {"tail_bytes": len(p.tail), "warnings": []}
    if p.version != 30:
        return info
    flags, *channels = struct.unpack_from("<I3f", p.header, 8)
    valid = all(math.isfinite(f) and f >= 0 for f in channels)
    info.update(flags=flags, tint=channels if valid else None)
    if not valid:
        info["warnings"].append("Invalid tint in header")
    if not p.lights:
        info["warnings"].append("Incomplete light table")
        return info
    expected = (3 if flags & 4 else 1) if flags & 1 else 0
    info["declared_auxiliary_tables"] = expected
    info["complete_auxiliary_tables"] = min(expected, len(p.tail) // 65536)
    info["opaque_bytes"] = len(p.tail) - 65536 * info["complete_auxiliary_tables"]
    if len(p.tail) < expected * 65536:
        info["warnings"].append("Missing or short auxiliary table")
    info["light_sha256"] = digest(p.lights)
    info["constant_count"] = len(p.fullbright)
    info["identity"] = [i for i in p.fullbright if p.lights[i] == i]
    info["constant_nonblack"] = [i for i in p.fullbright if any(p.colors[p.lights[i]])]
    info["row63_changed"] = sum(i != j for i, j in enumerate(p.lights[-256:]))
    return info


def _cmp(path):
    p = codec.read_cmp(archives.read_bytes(path))
    if not p.lights or p.version != 30:
        raise ValueError("A complete v30 CMP light table is required")
    return p


def ramp(
    source: str, index: int, master: str | None = None, background: int | None = None
) -> dict:
    """Trace an index across 64 light levels, optionally through the software blend table and a master CMP."""
    if not 0 <= index < 256 or (background is not None and not 0 <= background < 256):
        raise ValueError("Index and background must be in 0–255")
    p = _cmp(source)
    base = _cmp(master) if master else p
    mapping = list(p.lights[index::256])
    result = {
        "index": index,
        "constant": index in p.fullbright,
        "identity": all(n == index for n in mapping),
        "raw": p.colors[index],
        "indices": mapping,
        "rgb": [base.colors[n] for n in mapping],
    }
    if background is not None:
        blend = p.blend or base.blend
        if not blend:
            raise ValueError("No blend table in the sector or master CMP")
        mixes = [blend[n * 256 + background] for n in mapping]
        result.update(
            blend_from="sector" if p.blend else "master",
            blended=mixes,
            blended_rgb=[base.colors[n] for n in mixes],
        )
    return result


def tint(source: str, output: str, red: float, green: float, blue: float) -> dict:
    """Multiply the lit RGB of a neutral master CMP and project onto its palette. Preserve any auxiliary tables."""
    p = _cmp(source)
    meta = describe(p)
    if meta["warnings"] or meta["tint"] != [1, 1, 1]:
        raise ValueError("Choose a complete neutral master CMP with tint 1 1 1")
    gains = [red, green, blue]
    if not all(math.isfinite(c) and 0 <= c <= 3.4028234e38 for c in gains):
        raise ValueError("Use three finite nonnegative float32 factors")
    header = bytearray(p.header)
    struct.pack_into("<3f", header, 12, *gains)
    factors = struct.unpack_from("<3f", header, 12)
    rgb = np.asarray(p.colors, dtype=np.float64)
    # Subtract the common squared length of the target to avoid overflow.
    scores = (rgb**2).sum(axis=1) - 2 * (rgb * factors) @ rgb.T
    table = scores.argmin(axis=1).astype(np.uint8).tobytes()
    lights = p.lights if factors == (1, 1, 1) else p.lights.translate(table)
    data = replace(p, header=bytes(header), lights=lights).to_bytes()
    return save_bytes(output, data) | describe(codec.read_cmp(data))


def _indexed(source):
    doc = codec.read_mat(archives.read_bytes(source))
    if doc.version != 50 or doc.bpp != 8 or doc.palette or doc.kind not in (0, 2):
        raise ValueError("Use a v50, type 0 or 2 indexed MAT with external CMP")
    return doc


def _publish(doc, output, dry_run=False):
    data = doc.to_bytes()
    if codec.read_mat(data).to_bytes() != data:
        raise ValueError("Edited material could not be read back exactly")
    if dry_run:
        return {"dry_run": True, "bytes": len(data), "sha256": digest(data)}
    return save_bytes(output, data)


def fill(source: str, output: str, indices: list[int]) -> dict:
    """Set one fill index per cel of an external indexed MAT while retaining all existing texture records."""
    doc = _indexed(source)
    if len(indices) != len(doc.cels) or any(not 0 <= i <= 255 for i in indices):
        raise ValueError(f"Supply {len(doc.cels)} fill indices in the range 0–255")
    edited = replace(
        doc, cels=tuple(replace(c, color=n) for c, n in zip(doc.cels, indices))
    )
    return _publish(edited, output) | {
        "before": [c.color for c in doc.cels],
        "after": indices,
    }


def light_audit(source: str, palette: str) -> dict:
    """Count constant nonblack texels on every stored level and examine the dark response of each cel's fill."""
    mat = _indexed(source)
    p = _cmp(palette)
    indices = describe(p)["constant_nonblack"]

    def measure(t):
        levels = []
        for data in t.levels:
            counts = np.bincount(np.frombuffer(data, np.uint8), minlength=256)
            if t.transparent:
                counts[t.key] = 0
            levels.append(
                {
                    "visible": int(counts.sum()),
                    "constant_nonblack": int(counts[indices].sum()),
                }
            )
        return levels

    fills = [
        {
            "index": c.color,
            "texture": c.texture,
            "dark_rgb": p.colors[p.lights[c.color]] if 0 <= c.color < 256 else None,
        }
        for c in mat.cels
    ]
    return {
        "fills": fills,
        "last_fill_dark_rgb": fills[-1]["dark_rgb"],
        "textures": [measure(t) for t in mat.textures],
        "constant_nonblack": indices,
    }


def _columns(p):
    rows = np.frombuffer(p.lights, np.uint8).reshape(64, 256)
    rgb = np.asarray(p.colors, dtype=np.float64)[rows.T].reshape(256, -1)
    return rgb, (rows == rows[0]).all(axis=0)


def remap(
    source: str,
    source_palette: str,
    palette: str,
    output: str,
    preserve_glow: bool = True,
    dry_run: bool = False,
) -> dict:
    """Match full 64-level RGB ramps across two CMPs. Translate indexed pixels, stored mips and fills in place in a new MAT."""
    mat = _indexed(source)
    a, constant_a = _columns(_cmp(source_palette))
    b, constant_b = _columns(_cmp(palette))
    distances = (a * a).sum(axis=1)[:, None] + (b * b).sum(axis=1) - 2 * a @ b.T
    if preserve_glow:
        distances[constant_a[:, None] != constant_b] = np.inf
    # Preserve key zero in keyed planes for software readers, as well as the declared key.
    cache = {}

    def translate(key=None):
        if key in cache:
            return cache[key]
        scores = distances.copy()
        if key is not None:
            for k in {0, key}:
                scores[:, k] = np.inf
                scores[k, :] = np.inf
                scores[k, k] = 0
        lut = scores.argmin(axis=1)
        best = scores.min(axis=1)
        same = scores.diagonal() == best
        lut[same] = np.arange(256)[same]
        cache[key] = (
            lut.astype(np.uint8).tobytes(),
            np.flatnonzero(~np.isfinite(best)).tolist(),
        )
        return cache[key]

    lut, missing = translate()
    cels = []
    for c in mat.cels:
        if c.color in missing:
            raise ValueError(
                "No target for a fill in its lighting class. Review preserve_glow."
            )
        cels.append(replace(c, color=lut[c.color]) if 0 <= c.color < 256 else c)
    textures = []
    changed = 0
    for t in mat.textures:
        table, bad = translate(t.key if t.transparent else None)
        levels = []
        for data in t.levels:
            counts = np.bincount(np.frombuffer(data, np.uint8), minlength=256)
            if counts[bad].any():
                raise ValueError(
                    "No eligible target in a used lighting class. Review preserve_glow."
                )
            changed += int(
                counts[np.frombuffer(table, np.uint8) != np.arange(256)].sum()
            )
            levels.append(data.translate(table))
        textures.append(replace(t, levels=tuple(levels)))
    doc = replace(mat, textures=tuple(textures), cels=tuple(cels))
    return _publish(doc, output, dry_run) | {
        "changed_texels": changed,
        "changed_fills": sum(x.color != y.color for x, y in zip(cels, mat.cels)),
        "preserve_glow": preserve_glow,
    }
