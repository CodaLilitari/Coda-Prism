"""Edit cel records without decoding pixel data. Keep the original file as evidence."""

from __future__ import annotations

from dataclasses import replace

from . import archives, codec
from .core import check, digest, save_bytes
from .core import profile as preset

MODES = ("keep", "compact", "independent", "merge")


def planned(mat, order=None, textures="keep", levels=None, profile="jk"):
    if mat.version != 50 or mat.kind not in (0, 2):
        raise ValueError("Use a v50 color or texture material with external palette")
    if textures not in MODES:
        raise ValueError("Use keep, compact, independent or merge for texture records")
    cfg = preset(profile)
    if order is None:
        order = list(range(len(mat.cels)))
    if not isinstance(order, list) or not 1 <= len(order) <= cfg.frames:
        raise ValueError(f"Choose 1–{cfg.frames} cels for {profile}")
    if any(type(i) is not int or not 0 <= i < len(mat.cels) for i in order):
        raise ValueError("Use valid zero-based source cel numbers")
    if levels is not None and (
        type(levels) is not int or not 1 <= levels <= cfg.levels
    ):
        raise ValueError(f"Keep 1–{cfg.levels} levels including the base for {profile}")
    original = mat.textures
    source = (
        tuple(replace(t, levels=t.levels[:levels]) for t in original)
        if levels
        else original
    )
    staged = list(source) if textures == "keep" else []
    cels = []
    seen = {}
    for i in order:
        c = mat.cels[i]
        if c.texture is not None and textures != "keep":
            tex = source[c.texture]
            key = tex if textures == "merge" else c.texture
            if textures == "independent" or key not in seen:
                seen[key] = len(staged)
                staged.append(tex)
            c = replace(c, texture=seen[key])
        cels.append(c)
    size = sum(codec._BASE.size + sum(map(len, t.levels)) for t in staged)
    size += (
        codec._HEADER.size
        + len(mat.tail)
        + sum(
            codec._BASE.size + (codec._EXT.size if c.texture is not None else 0)
            for c in cels
        )
    )
    if size > codec.MAX_BYTES:
        raise ValueError("The assembled material exceeds the file size limit")
    out = replace(
        mat, cels=tuple(cels), textures=tuple(staged), kind=2 if staged else 0
    )
    out.validate()
    verdict = check(out, profile)
    refs = [c.texture for c in cels]
    unused = sorted(set(range(len(staged))) - set(refs))
    warnings = verdict["warnings"].copy()
    if unused:
        warnings.append("Unbound texture records retained. Use compact to remove them.")
    shared = {
        str(n): [j for j, k in enumerate(refs) if k == n]
        for n in sorted(set(refs) - {None})
        if refs.count(n) > 1
    }
    if shared:
        warnings.append(
            "Repeated bindings share future pixel edits. Choose independent for separate records."
        )
    if not staged and mat.kind == 2:
        warnings.append("Only solid cels remain. Output type is color.")
    return out, {
        "output_bytes": size,
        "order": order,
        "policy": textures,
        "bindings": refs,
        "shared": shared,
        "unbound": unused,
        "texture_count": len(staged),
        "source_textures": len(original),
        "trimmed_textures": [
            i
            for i, (a, b) in enumerate(zip(original, source))
            if len(a.levels) != len(b.levels)
        ],
        "check": verdict,
        "warnings": warnings,
    }


def verified(mat, order=None, textures="keep", levels=None, profile="jk"):
    out, report = planned(mat, order, textures, levels, profile)
    data = out.to_bytes()
    if len(data) != report["output_bytes"] or codec.read_mat(data).to_bytes() != data:
        raise ValueError("Cel sequence failed readback")
    report.update(
        byte_exact=out == mat,
        sha256=digest(data),
        bytes=len(data),
        ok=report["check"]["ok"],
    )
    return data, report


def arrange(
    source: str,
    output: str,
    order: list[int] | None = None,
    textures: str = "keep",
    levels: int | None = None,
    profile: str = "jk",
    dry_run: bool = False,
) -> dict:
    """Reorder or repeat cels without re-encoding. Texture policies are keep, compact, independent or merge. Levels caps the number of existing mips retained per texture."""
    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a .mat destination")
    raw = archives.read_bytes(source)
    data, report = verified(codec.read_mat(raw), order, textures, levels, profile)
    report.update(source_sha256=digest(raw), dry_run=dry_run, written=False)
    if not dry_run and report["ok"]:
        report.update(save_bytes(output, data), written=True)
    return report
