"""Keep a single indexed asset legible across multiple scene colormaps."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import codec
from .colormaps import _cmp, _columns, _indexed
from .core import digest, json_bytes, new_directory, png
from .recipes import stem


def _class(palette):
    classes = np.zeros(256, np.uint8)
    for i in palette.fullbright:
        classes[i] = 2 if any(palette.colors[palette.lights[i]]) else 1
    return classes


def _costs(source, targets, preserve):
    # 64 light rows x RGB. Integer-valued sums fit exactly in float64.
    a, _ = _columns(source)
    classes = _class(source)
    choices = np.ones((256, 256), bool)
    costs = []
    for pal in targets:
        b, _ = _columns(pal)
        square = (
            (a * a).sum(1)[:, None] + (b * b).sum(1) - 2 * np.einsum("ic,jc->ij", a, b)
        )
        costs.append(square / a.shape[1])
        if preserve:
            choices &= classes[:, None] == _class(pal)
    costs = np.asarray(costs)
    worst = costs.max(0)
    # Strict priority: lowest worst error, lowest sum, then prefer no change.
    sums = costs.sum(0)
    order = np.lexsort((~np.eye(256, dtype=bool), sums, worst), axis=1)
    return costs, choices, order


def fit(mat, original, scenes, preserve_glow=True):
    """Return the candidate MAT and scene error report. Count a shared plane once."""
    costs, eligible, order = _costs(original, scenes, preserve_glow)
    identity = np.arange(256)
    tables = {}
    counts = {}
    changed = 0

    def lookup(key):
        if key not in tables:
            legal = eligible.copy()
            if key is not None:
                for reserved in {0, key}:
                    legal[:, reserved] = False
                    legal[reserved, :] = False
                    legal[reserved, reserved] = True
            sorted_validity = np.take_along_axis(legal, order, axis=1)
            lut = order[identity, sorted_validity.argmax(axis=1)]
            tables[key] = (lut, ~legal.any(axis=1))
            counts[key] = np.zeros(256, np.int64)
        return tables[key]

    def require(bad):
        if np.any(bad):
            idx = int(np.flatnonzero(bad)[0])
            raise ValueError(
                f"Index {idx} has no common replacement in its lighting class. Try fewer scenes or disable preserve_glow."
            )

    textures = []
    for tex in mat.textures:
        key = tex.key if tex.transparent else None
        lut, bad = lookup(key)
        table = lut.astype(np.uint8).tobytes()
        levels = []
        for raw in tex.levels:
            hist = np.bincount(np.frombuffer(raw, np.uint8), minlength=256)
            require((hist > 0) & bad)
            changed += int(hist[lut != identity].sum())
            if key is not None:
                hist[key] = 0
            counts[key] += hist
            levels.append(raw.translate(table))
        textures.append(replace(tex, levels=tuple(levels)))
    fill_lut, bad = lookup(None)
    cels = []
    for c in mat.cels:
        if 0 <= c.color <= 255:
            require(bad & (identity == c.color))
            if c.texture is None:
                counts[None][c.color] += 1
            c = replace(c, color=int(fill_lut[c.color]))
        cels.append(c)
    candidate = replace(mat, textures=tuple(textures), cels=tuple(cels))
    total = sum(int(c.sum()) for c in counts.values())
    aggregate = np.zeros((len(scenes), 2))
    peaks = np.zeros_like(aggregate)
    for key, hist in counts.items():
        used = hist > 0
        if used.any():
            for col, table in enumerate((identity, tables[key][0])):
                error = costs[:, identity, table]
                aggregate[:, col] += error @ hist
                peaks[:, col] = np.maximum(peaks[:, col], error[:, used].max(1))
    rms = np.sqrt(aggregate / max(1, total)).round(4)
    worst = np.sqrt(peaks).round(4)
    result = {
        "visible_samples": total,
        "changed_texels": changed,
        "changed_fills": sum(
            a.color != b.color for a, b in zip(mat.cels, cels, strict=True)
        ),
        "preserve_glow": preserve_glow,
        "worst_before": float(worst[:, 0].max()),
        "worst_after": float(worst[:, 1].max()),
        "scenes": [
            {
                "rms_before": float(r[0]),
                "rms_after": float(r[1]),
                "worst_before": float(w[0]),
                "worst_after": float(w[1]),
            }
            for r, w in zip(rms, worst, strict=True)
        ],
    }
    return candidate, result


def _sample(mat, cel):
    c = mat.cels[cel]
    if c.texture is None:
        return np.full((120, 120), c.color, np.uint8), None
    t = mat.textures[c.texture]
    size = (t.width, t.height)
    scale = min(184 / t.width, 120 / t.height)
    im = Image.frombytes("P", size, t.levels[0]).resize(
        (max(1, int(t.width * scale)), max(1, int(t.height * scale))),
        Image.Resampling.NEAREST,
    )
    return np.asarray(im), t.key if t.transparent else None


def comparison(original, edited, source, scenes, titles, cel):
    a, key = _sample(original, cel)
    b, _ = _sample(edited, cel)
    mask = (
        Image.fromarray(((a != key) * 255).astype(np.uint8))
        if key is not None
        else None
    )
    canvas = Image.new("RGB", (1000, 52 + 168 * len(scenes)), "#12121b")
    draw = ImageDraw.Draw(canvas)
    for j, name in enumerate(
        (
            "Reference at 63",
            "Before at 63",
            "Fitted at 63",
            "Fitted at 16",
            "Error over 64 levels",
        )
    ):
        draw.text((12 + 200 * j, 12), name, fill="#e6dbff")
    reference = _columns(source)[0]
    for i, (palette, title) in enumerate(zip(scenes, titles, strict=True)):
        y = 37 + i * 168
        draw.text((12, y), f"{i + 1:02}  {title[:110]}", fill="#7ce1d4")
        colors = np.asarray(palette.lit(63), np.uint8)
        # Compute all 256 x 256 errors once per scene, keeping the sheet bounded.
        active = _columns(palette)[0]
        dist = np.sqrt(
            np.maximum(
                0,
                (
                    (reference * reference).sum(1)[:, None]
                    + (active * active).sum(1)
                    - 2 * np.einsum("ic,jc->ij", reference, active)
                )
                / 192,
            )
        )
        ramp = (dist[a, b] / 64).clip(0, 1)[:, :, None]
        heat = (np.array([20, 29, 45]) + ramp * np.array([230, 65, 65])).astype(
            np.uint8
        )
        planes = (
            np.asarray(source.lit(63), np.uint8)[a],
            colors[a],
            colors[b],
            np.asarray(palette.lit(16), np.uint8)[b],
            heat,
        )
        for j, plane in enumerate(planes):
            im = Image.fromarray(plane)
            canvas.paste(
                im,
                (j * 200 + (200 - im.width) // 2, y + 21 + (120 - im.height) // 2),
                mask,
            )
        draw.line((10, y + 152, 989, y + 152), fill="#343444")
    draw.text(
        (12, canvas.height - 16),
        "One row per scene   /   red reaches full intensity at 64 RGB units RMS",
        fill="#beb8d2",
    )
    return canvas


def fit_palettes(
    source: str,
    source_palette: str,
    output: str,
    palettes: list[str],
    preserve_glow: bool = True,
    cel: int = 0,
    dry_run: bool = False,
) -> dict:
    """Fit one indexed MAT to 1–32 target CMPs. Minimize the worst 64-level RGB ramp error per index. Write a MAT, report and comparison sheet in a new directory."""
    mat = _indexed(source)
    targets = list(dict.fromkeys(palettes))
    if not 1 <= len(targets) <= 32 or not 0 <= cel < len(mat.cels):
        raise ValueError("Choose 1–32 scene CMPs and an existing cel for comparison")
    base = _cmp(source_palette)
    scenes = [_cmp(ref) for ref in targets]
    edited, report = fit(mat, base, scenes, preserve_glow)
    raw = edited.to_bytes()
    if codec.read_mat(raw).to_bytes() != raw:
        raise ValueError("The fitted MAT failed readback")
    names = [Path(ref.replace("\\", "/").split("::")[-1]).name for ref in targets]
    for name, item, palette in zip(names, report["scenes"], scenes, strict=True):
        item.update(name=name, sha256=digest(palette.to_bytes()))
    report.update(
        reference_sha256=digest(base.to_bytes()),
        source_sha256=digest(mat.to_bytes()),
        sha256=digest(raw),
        file=stem(source) + ".mat",
        cel=cel,
    )
    if not dry_run:
        with new_directory(output) as dest:
            (dest / report["file"]).write_bytes(raw)
            (dest / "report.json").write_bytes(json_bytes(report))
            (dest / "comparison.png").write_bytes(
                png(comparison(mat, edited, base, scenes, names, cel))
            )
    return report | {"output": output, "dry_run": dry_run}
