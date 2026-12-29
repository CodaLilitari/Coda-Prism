"""Search physical planes, edit a selection as a batch and compare plausible palettes."""

from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import archives, bitmap_set, codec, recipes
from .core import (
    ARCHIVES,
    check,
    digest,
    json_bytes,
    new_directory,
    palette_for,
    png,
    save_bytes,
)
from .darkforces import PALETTES, read_bm
from .repair import _fix


def _plain(path):
    return not path.is_symlink() and not (
        hasattr(path, "is_junction") and path.is_junction()
    )


def _files(folder, recursive, extensions):
    def fail(exc):
        raise exc

    count = 0
    for parent, dirs, names in os.walk(folder, onerror=fail):
        dirs[:] = (
            sorted([d for d in dirs if _plain(Path(parent) / d)], key=str.casefold)
            if recursive
            else []
        )
        for name in sorted(names, key=str.casefold):
            path = Path(parent) / name
            if path.suffix.lower() in extensions and _plain(path) and path.is_file():
                count += 1
                if count > 100000:
                    raise ValueError("Narrow the selection to at most 100,000 files")
                yield path.relative_to(folder).as_posix()


@contextmanager
def _collection(source, recursive=True):
    path = Path(source)
    if path.is_dir():
        yield (
            _files(path, recursive, (".mat", ".bm")),
            lambda n: archives.read_bytes(path / n),
        )
    else:
        with archives.open_archive(source) as lib:
            yield (
                (n for n in lib.names() if n.lower().endswith((".mat", ".bm"))),
                lib.read,
            )


def _material(name, data):
    return read_bm(data)[0] if name.lower().endswith(".bm") else codec.read_mat(data)


def _summary(name, m, low, high):
    flags = {t.transparent for t in m.textures}
    hits = 0
    if m.bpp == 8:
        for t in m.textures:
            indices = np.frombuffer(t.levels[0], np.uint8)
            hist = np.bincount(indices, minlength=256)
            if t.transparent:
                hist[t.key] = 0
            hits += int(hist[low : high + 1].sum())
    return {
        "name": name,
        "format": m.format if m.textures else "solid",
        "width": max((t.width for t in m.textures), default=0),
        "height": max((t.height for t in m.textures), default=0),
        "cels": len(m.cels),
        "textures": len(m.textures),
        "mips": max((len(t.levels) for t in m.textures), default=0),
        "transparent": True in flags,
        "emissive": any(t.extra_flags & 2 for t in m.textures),
        "indexed_pixels": hits,
        "embedded": bool(m.palette),
    }


def find(
    source: str,
    search: str = "",
    formats: list[str] | None = None,
    recursive: bool = True,
    transparent: bool | None = None,
    emissive: bool | None = None,
    min_cels: int = 1,
    max_cels: int = 65536,
    min_width: int = 0,
    max_width: int = 65536,
    min_height: int = 0,
    max_height: int = 65536,
    min_mips: int = 0,
    max_mips: int = 32,
    index_min: int = 0,
    index_max: int = 255,
    min_pixels: int = 0,
    offset: int = 0,
    limit: int = 200,
    output: str | None = None,
) -> dict:
    """Search folders or archives. Count visible base pixels once per stored texture. Output an optional JSON or text list."""
    if not (
        0 <= index_min <= index_max <= 255
        and 0 <= min_width <= max_width
        and 0 <= min_height <= max_height
        and 0 <= min_mips <= max_mips
        and 1 <= min_cels <= max_cels
        and 0 <= min_pixels
        and offset >= 0
        and 1 <= limit <= 10000
    ):
        raise ValueError("Check size, cel, mip, palette, pixel and result ranges")
    choices = {x.lower() for x in formats or ()}
    found = []
    issues = []
    seen = 0
    with _collection(source, recursive) as (names, read):
        for name in names:
            if search.casefold() not in name.casefold():
                continue
            seen += 1
            data = None
            try:
                data = read(name)
                item = _summary(name, _material(name, data), index_min, index_max)
            except (ValueError, OSError) as exc:
                issue = {"name": name, "error": str(exc)}
                if data and name.lower().endswith(".mat"):
                    try:
                        fix = _fix(data)
                        if fix:
                            issue["repair"] = {
                                k: fix[1][k] for k in ("declared", "present")
                            }
                    except ValueError:
                        pass
                issues.append(issue)
                continue
            if (
                choices
                and item["format"] not in choices
                or transparent is not None
                and item["transparent"] != transparent
                or emissive is not None
                and item["emissive"] != emissive
                or not min_cels <= item["cels"] <= max_cels
                or not min_width <= item["width"] <= max_width
                or not min_height <= item["height"] <= max_height
                or not min_mips <= item["mips"] <= max_mips
                or item["indexed_pixels"] < min_pixels
            ):
                continue
            found.append(item)
    report = {
        "source": str(source),
        "scanned": seen,
        "total": len(found),
        "issues_total": len(issues),
    }
    if output:
        if output.lower().endswith(".txt"):
            raw = "".join(x["name"] + "\n" for x in found).encode("utf8")
        elif output.lower().endswith(".json"):
            raw = json_bytes(report | {"matches": found, "issues": issues})
        else:
            raise ValueError("Choose a .txt or .json report")
        report.update(save_bytes(output, raw))
    return report | {
        "matches": found[offset : offset + limit],
        "offset": offset,
        "issues": issues[:limit],
    }


def export_library(
    source: str,
    output: str,
    palette: str | None = None,
    style: str = "png",
    search: str = "",
    recursive: bool = True,
    members: list[str] | None = None,
) -> dict:
    """Write one organized workspace per selected MAT or BM. Choose png, jkpaint8, jkpaint24, mat16s or mtm. Preserves original MATs by default."""
    from .operations import _workspace

    if style not in ("png", "mat16s", "mtm", *bitmap_set.STYLES):
        raise ValueError("Use png, jkpaint8, jkpaint24, mat16s or mtm")
    pal = palette_for(palette)
    entries = []
    total = 0
    todo = {n.casefold() for n in members} if members is not None else None
    with _collection(source, recursive) as (names, read), new_directory(output) as root:
        for n in names:
            if search.casefold() not in n.casefold() or (
                todo is not None and n.casefold() not in todo
            ):
                continue
            if todo is not None:
                todo.remove(n.casefold())
            if len(entries) >= 10000:
                raise ValueError("Select at most 10,000 materials at a time")
            data = read(n)
            if n.lower().endswith(".bm"):
                data = read_bm(data)[0].to_bytes()
            total += len(data)
            if total > codec.MAX_BYTES:
                raise ValueError("Select at most 512 MiB of material data")
            leaf = f"{len(entries):05}-{recipes.stem(n)}"
            dest = root / leaf
            if style not in bitmap_set.STYLES:
                dest.mkdir()
            row = {"name": n, "folder": leaf, "sha256": digest(data)}
            try:
                if style == "png":
                    _workspace(data, dest, pal)
                elif style in bitmap_set.STYLES:
                    info = bitmap_set.export(data, n, str(dest), pal, style, None)
                    row.update(warnings=info["warnings"])
                else:
                    info = recipes._export(data, n, dest, pal, style, True)
                    row.update(script=info["script"], warnings=info["warnings"])
            except (ValueError, OSError) as exc:
                raise ValueError(f"{n}: {exc}") from exc
            entries.append(row)
        if todo or not entries:
            raise ValueError("Selected member missing or no matching materials")
        (root / "library.json").write_bytes(
            json_bytes({"schema": 1, "style": style, "entries": entries})
        )
    return {
        "output": str(output),
        "style": style,
        "count": len(entries),
        "source_bytes": total,
    }


def _member(n, level=False):
    container, separator, leaf = n.partition("::")
    if separator and container.lower().endswith((".gob", ".goo", ".lab")):
        n = leaf
        container, separator, leaf = n.partition("::")
    if separator:
        if not archives._name(container).lower().endswith(".cnd"):
            raise ValueError("Expected a CND material")
        n = leaf
    n = archives._name(n)
    if level:
        if not n.lower().endswith(".mat"):
            raise ValueError("Only MATs can be applied to a CND")
        return n
    if n.lower().endswith(".bm"):
        return "mat/" + recipes.stem(n) + ".mat"
    if not n.lower().endswith(".mat"):
        raise ValueError("Only MATs may be rebuilt")
    return n if "/" in n else "mat/" + n


def _original_member(name, archive):
    """Retain the level path, even for duplicate basenames on the same disc."""
    parts = [archives._name(n) for n in name.split("::")]
    if len(parts) > 1:
        # A disc workspace can retain a GOB path and a CND path. Strip only
        # the verified enclosing prefix for the selected copy destination.
        chosen = str(archive).replace("\\", "/").casefold().split("::")
        prefix = 0
        if parts[0].lower().endswith((".gob", ".goo", ".lab")):
            prefix = 1
        if chosen[-1].endswith(".cnd") and parts[prefix].lower().endswith(".cnd"):
            prefix += 1
        for index, member in enumerate(reversed(parts[:prefix]), 1):
            if index > len(chosen):
                raise ValueError("Include the enclosing archive path for this level.")
            if index == len(chosen):
                match = Path(member).name.casefold() == Path(chosen[0]).name
            else:
                match = member.casefold() == chosen[-index]
            if not match:
                raise ValueError(
                    "Export members from the selected source archive only."
                )
        parts = parts[prefix:]
    if len(parts) > 2 or (len(parts) > 1 and not parts[0].lower().endswith(".cnd")):
        raise ValueError("Unexpected archive path in the workspace.")
    if not parts or not parts[-1].lower().endswith(".mat"):
        raise ValueError("Only MAT workspaces can be applied to an original archive.")
    return "::".join(parts)


def _layout(mat):
    return (
        mat.version,
        mat.kind,
        mat.color_info,
        mat.cels,
        mat.palette,
        mat.tail,
        tuple(
            (
                t.width,
                t.height,
                tuple(map(len, t.levels)),
                t.transparent,
                t.key,
                t.extra_flags,
            )
            for t in mat.textures
        ),
    )


def rebuild_library(
    source: str,
    output: str,
    profile: str = "custom",
    changed_only: bool = False,
    palette: str | None = None,
    dry_run: bool = False,
    level: str | None = None,
    archive: str | None = None,
    relayout: bool = False,
    expected_plan: str | None = None,
    redraw: bool = False,
) -> dict:
    """Build a GOB/GOO overlay or patch a verified copy of the original archive including nested CND levels. Use level for a same-layout CND copy. With archive, relayout permits changing CND size, mip count or 16-bit format. Reports each edited material and the smaller mips that still show the old picture. Use redraw to reduce those from the repainted one."""
    from .operations import _rebuild_data
    from .patches import apply_bytes

    if archive is not None:
        if level is not None or not archive.lower().endswith(
            (".gob", ".goo", ".lab", ".cnd")
        ):
            raise ValueError(
                "Choose either a source level or one original GOB, GOO, LAB or CND archive."
            )
        if Path(output).suffix.lower() != Path(archive).suffix.lower() or "::" in str(
            output
        ):
            raise ValueError(
                "Choose a loose output with the same extension as the original archive."
            )
    elif relayout or expected_plan is not None:
        raise ValueError("Relayout or expected_plan needs an original archive.")
    folder = Path(source)
    index = folder / "library.json"
    if not _plain(index) or not index.is_file() or index.stat().st_size > 16 * 1024**2:
        raise ValueError("Expected a local library.json")
    doc = json.loads(index.read_bytes())
    style = doc["style"]
    if (
        doc.get("schema") != 1
        or style not in ("png", "mat16s", "mtm", *bitmap_set.STYLES)
        or not isinstance(doc["entries"], list)
        or not 1 <= len(doc["entries"]) <= 10000
    ):
        raise ValueError("Invalid library manifest")
    pal = palette_for(palette)
    values = {}
    seen = set()
    bases = {}
    edited = []
    warnings = []
    if level and (
        not level.lower().endswith(".cnd") or not output.lower().endswith(".cnd")
    ):
        raise ValueError("Choose a CND source level and a new .cnd output")
    total = exact = 0
    for i, row in enumerate(doc["entries"]):
        name = (
            _original_member(row["name"], archive)
            if archive
            else _member(row["name"], bool(level))
        )
        if level or archive:
            bases[name] = row["sha256"]
        if name.casefold() in seen:
            raise ValueError(f"Conflicting paths for {name}")
        seen.add(name.casefold())
        base = recipes.stem(row["name"])
        if row["folder"] != f"{i:05}-{base}":
            raise ValueError("Invalid workspace folder")
        child = folder / row["folder"]
        if (
            not _plain(child)
            or not child.is_dir()
            or any(not _plain(x) for x in child.iterdir())
        ):
            raise ValueError("Each material needs an ordinary local directory")
        if style in ("png", *bitmap_set.STYLES):
            data, notes = _rebuild_data(child, redraw, pal, name)
            files = notes["edited"]
        else:
            script = base + "." + style
            if row["script"] != script:
                raise ValueError("Invalid recipe name")
            notes = {}
            mat, files, unchanged = recipes.read_recipe(child / script, pal)
            if not unchanged:
                mat, notes = recipes.settle_recipe(
                    child / script, mat, pal, redraw, name
                )
            data = mat.to_bytes()
        total += len(data)
        if total > codec.MAX_BYTES:
            raise ValueError("Limit a rebuilt library to 512 MiB")
        same = digest(data) == row["sha256"]
        exact += int(same)
        if files and not same:
            keys = ("outdated_mips", "redrawn_mips")
            edited.append(
                {"name": name, "files": files}
                | {k: notes[k] for k in keys if k in notes}
            )
            warnings.extend(notes.get("warnings", []))
        if same and changed_only:
            continue
        verdict = check(codec.read_mat(data), profile)
        if not verdict["ok"] and not (same and profile == "custom"):
            raise ValueError(name + " • " + ", ".join(verdict["errors"]))
        values[name] = data
    result = {
        "total": len(seen),
        "selected": len(values),
        "byte_exact": exact,
        "dry_run": dry_run,
        "written": False,
        "verified": 0,
        "edited": edited,
        "warnings": warnings,
    }
    if level or archive:
        # Require the exact reviewed material, even for a sparse rebuild. Other
        # level sections may have changed independently in the editor.
        with archives.open_archive(level or archive) as src:
            if src.dark_forces:
                raise ValueError("Dark Forces GOBs are read-only.")
            for name, expected in bases.items():
                original = src.read(name)
                if digest(original) != expected:
                    raise ValueError(
                        f"{name} differs from the reviewed source material"
                    )
                if (
                    level
                    and name in values
                    and _layout(codec.read_mat(original))
                    != _layout(codec.read_mat(values[name]))
                ):
                    raise ValueError(f"{name} changes the CND material layout")
    if archive and values:
        return result | apply_bytes(
            archive,
            output,
            values,
            profile,
            relayout,
            dry_run,
            expected=bases,
            expected_plan=expected_plan,
        )
    if expected_plan is not None:
        raise ValueError("Patch plan changed. No edits are selected.")
    if not values or dry_run:
        return result
    path = Path(output)
    if not level and path.suffix.lower() not in (".gob", ".goo"):
        raise ValueError("Choose a new GOB or GOO")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        if level:
            staged = Path(tmp) / "checked.cnd"
            patch = apply_bytes(level, staged, values, cnd_only=True)
            if path.suffix.lower() == ".cnd" and "openjedaii" in patch:
                result.update(sha256=patch["sha256"], openjedaii=patch["openjedaii"])
        else:
            staged = Path(tmp) / "checked.gob"
            archives.write_archive(staged, values)
        with archives.open_archive(staged) as lib:
            if (not level and lib.names() != list(values)) or any(
                lib.read(n) != data for n, data in values.items()
            ):
                raise ValueError("Archive readback differs")
        if os.name == "nt":
            os.rename(staged, path)
        else:
            os.link(staged, path)
    return result | {"written": True, "output": str(path), "verified": len(values)}


def _candidates(paths):
    for ref in paths:
        if Path(ref).is_dir():
            for name in _files(Path(ref), False, PALETTES):
                yield str(Path(ref) / name)
        elif ref.lower().endswith(ARCHIVES):
            for n in archives.list_members(ref):
                if n.lower().endswith(PALETTES):
                    yield ref + "::" + n
        else:
            yield ref


def suggest_palette(
    source: str,
    candidates: list[str],
    cel: int = 0,
    limit: int = 8,
    output: str | None = None,
) -> dict:
    """Rank plausible palettes from files, folders or libraries. An optional sheet shows alternatives. Always a heuristic."""
    if not 1 <= limit <= 64:
        raise ValueError("Choose 1 to 64 suggestions")
    mat = _material(source, archives.read_bytes(source))
    return rank_palettes(mat, source, candidates, cel, limit, output)


def rank_palettes(mat, source, candidates, cel, limit, output):
    if mat.bpp != 8 or not 0 <= cel < len(mat.cels) or mat.cels[cel].texture is None:
        raise ValueError("Choose an indexed texture cel")
    tex = mat.textures[mat.cels[cel].texture]
    pixels = np.frombuffer(tex.levels[0], np.uint8).reshape(tex.height, tex.width)
    visible = (
        (pixels != tex.key) if tex.transparent else np.ones_like(pixels, dtype=bool)
    )
    hist = np.bincount(pixels[visible], minlength=256)
    total = int(hist.sum())
    if not total:
        raise ValueError("No visible pixels in this cel")
    # Score all visible colors and a bounded, evenly-spaced sample of neighboring pairs.
    stride = max(1, int(np.ceil((pixels.size / 65536) ** 0.5)))
    edges = []
    for plane, mask in ((pixels, visible), (pixels.T, visible.T)):
        keep = mask[::stride, :-1:stride] & mask[::stride, 1::stride]
        edges.append(
            (plane[::stride, :-1:stride][keep], plane[::stride, 1::stride][keep])
        )
    found = []
    issues = []
    prefix = re.match(r"\d+", Path(source.split("::")[-1]).stem)
    for i, path in enumerate(_candidates(candidates)):
        if i >= 256:
            raise ValueError("Select up to 256 palette candidates")
        try:
            pal = palette_for(path)
            colors = np.asarray(pal.colors, dtype=np.float32)
            miss = (
                int(
                    hist[
                        (colors[:, 0] >= 220)
                        & (colors[:, 1] <= 35)
                        & (colors[:, 2] >= 220)
                    ].sum()
                )
                / total
            )
            rough = sum(
                float(np.abs(colors[a] - colors[b]).sum()) for a, b in edges
            ) / (765 * max(1, sum(len(a) for a, b in edges)))
            match = bool(
                prefix
                and re.match(r"\d+", Path(path.split("::")[-1]).stem)
                and re.match(r"\d+", Path(path.split("::")[-1]).stem).group()
                == prefix.group()
            )
            # Reject degenerate "smoothness" when many different indices collapse into one color.
            used = hist > 0
            collapse = 1 - len(np.unique(colors[used], axis=0)) / int(used.sum())
            score = 6 * miss + rough + 0.35 * collapse - 0.06 * match
            found.append(
                {
                    "source": path,
                    "score": round(score, 6),
                    "prefix": match,
                    "magenta_percent": round(100 * miss, 3),
                    "edge_cost": round(rough, 5),
                    "color_collapse": round(collapse, 5),
                }
            )
        except (ValueError, OSError) as e:
            issues.append({"source": path, "error": str(e)})
    if not found:
        raise ValueError("No readable palette candidates")
    found.sort(key=lambda r: (r["score"], r["source"].casefold()))
    result = {
        "heuristic": True,
        "visible": total,
        "ranked": found[:limit],
        "issues": issues,
        "margin": round(found[1]["score"] - found[0]["score"], 6)
        if len(found) > 1
        else None,
    }
    if output:
        if not output.lower().endswith(".png"):
            raise ValueError("Choose a PNG comparison sheet")
        cols = min(4, len(result["ranked"]))
        sheet = Image.new(
            "RGB",
            (cols * 226, ((len(result["ranked"]) + cols - 1) // cols) * 206),
            "#14161e",
        )
        draw = ImageDraw.Draw(sheet)
        for i, item in enumerate(result["ranked"]):
            x = i % cols * 226
            y = i // cols * 206
            view = mat.image(cel, palette=palette_for(item["source"]), light=None)
            scale = min(208 / view.width, 157 / view.height)
            view = view.resize(
                (max(1, int(scale * view.width)), max(1, int(scale * view.height))),
                Image.Resampling.NEAREST,
            )
            sheet.paste(
                view, (x + (226 - view.width) // 2, y + (172 - view.height) // 2), view
            )
            title = Path(item["source"].split("::")[-1]).name[:28]
            draw.text((x + 10, y + 170), f"{i + 1}   {title}", fill="#e9ecf3")
            draw.text(
                (x + 10, y + 185),
                f"Magenta {item['magenta_percent']:.1f}%     Score {item['score']:.3f}",
                fill="#77ddce",
            )
        result.update(save_bytes(output, png(sheet)))
    return result
