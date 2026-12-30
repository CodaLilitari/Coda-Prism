"""Locate native material dependencies and prepare portable consumer kits."""

from __future__ import annotations

import hashlib
import json
import ntpath
import re
import struct
import time
from collections import Counter, defaultdict
from dataclasses import replace
from importlib import resources
from itertools import chain
from pathlib import Path, PureWindowsPath

from . import archives
from .codec import Cel, read_cmp, read_mat
from .core import new_directory

# Only search the specified folder and known resource folders. No game installs
# or user home directories are inferred from filenames inside a project.
_DOCS = {".3do", ".jkl", ".ndy", ".spr", ".par", ".cog", ".tpl", ".ai"}
_FOLDERS = ("3do", "jkl", "ndy", "spr", "par", "cog", "misc", "ai")
_MAT = re.compile(r"(?i)(?<![\w.~$+@/\\-])([\w.~$+@/\\-]+\.mat)(?![\w.])")
_ROW = re.compile(r"^(\d+)\s*:\s*(.*)$")
_TABLE = re.compile(r"(?i)^(?:world\s+)?(materials|faces|surfaces)\s+(\d+)\s*$")
_MAX_ROWS = 50_000


def red_profile(library, names):
    """Read only RED's four literal game identifiers in a small review GOB."""
    if not 2 <= len(names) <= 5:
        return None
    marker = "misc/prism/profile.txt"
    paths = {n.replace("\\", "/").casefold() for n in names}
    if marker not in paths:
        return None
    mats = paths - {marker, "misc/textures.cmp", "misc/cmp/preview.cmp"}
    if not 1 <= len(mats) <= 2 or any(
        not re.fullmatch(r"(?:3do/|mission/|mission/3do/|parts/)?mat/[^/]+\.mat", name)
        for name in mats
    ):
        return None
    if library.entry(marker).size > 11:
        return None
    return {
        b"jkdf2\n": "jk",
        b"mots\n": "mots",
        b"ijim\n": "indy",
        b"droidworks\n": "droid",
    }.get(library.read(marker))


def _take(path: str | Path, limit: int) -> bytes:
    if "::" in str(path):
        data = archives.read_bytes(path)
        if len(data) > limit:
            raise ValueError(f"Member exceeds the {limit} byte limit.")
        return data
    path = Path(path)
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f"Expected a file of at most {limit} bytes at {path}")
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"File grew beyond the size limit at {path}")
    return data


def _entries(root: Path, folders: tuple[str, ...], deadline: float):
    """Index immediate entries only. Never follow a link or a directory junction."""
    count = 0
    for directory in chain([root], (root / sub for sub in folders)):
        if not directory.is_dir() or directory.is_symlink() or directory.is_junction():
            continue
        if not directory.resolve().is_relative_to(root):
            continue
        for item in directory.iterdir():
            count += 1
            if count > 50_000 or time.monotonic() >= deadline:
                raise ValueError(
                    "Scan limit reached. Select a smaller resource folder."
                )
            if not item.is_symlink() and item.is_file():
                yield item


def _scan(data: bytes, name: str, rows: list, warnings: list, deadline: float):
    def record(material, **details):
        if len(rows) >= _MAX_ROWS:
            raise ValueError("More than 50,000 MAT references. Select fewer documents.")
        rows.append(dict(file=name, material=material, **details))

    if data.startswith(b"LDOM"):
        # Grim MODL puts N fixed-width names immediately after magic and count.
        if len(data) < 8:
            raise ValueError(f"Truncated MODL header in {name}")
        (count,) = struct.unpack_from("<I", data, 4)
        if count * 32 > len(data) - 8:
            raise ValueError(f"Truncated MODL material names in {name}")
        for i in range(count):
            start = 8 + 32 * i
            token = data[start : start + 32].split(b"\0", 1)[0].decode("ascii")
            record(token, offset=start, slot=i)
        return
    if b"\0" in data:
        raise ValueError(f"Unsupported binary document {name}")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    slots, used = {}, Counter()
    table, left = "", 0
    start = len(rows)
    for line, content in enumerate(text.splitlines(), 1):
        if len(content) > 1_048_576 or (
            not line % 1024 and time.monotonic() >= deadline
        ):
            raise ValueError("Document scan timed out. Select a smaller resource.")
        body = content.split("#", 1)[0].split("//", 1)[0].strip()
        if not body:
            continue
        if match := _TABLE.match(body):
            table, left = match[1].lower(), int(match[2])
            continue
        if body.upper() == "END" or body.upper().startswith("SECTION:"):
            table, left = "", 0
            continue
        row = _ROW.match(body)
        if row and left:
            left -= 1
            if table in ("faces", "surfaces"):
                if index := re.match(r"(\d+)(?:\s|$)", row[2]):
                    used[int(index[1])] += 1
                continue
            if table == "materials":
                slot = int(row[1])
                if slot in slots:
                    warnings.append(f"{name} line {line} repeats material slot {slot}")
                slots[slot] = line
                token = re.sub(r"(?i)^mat\s*:\s*", "", row[2]).strip()
                if token:
                    record(token.split()[0].strip('"'), slot=slot, line=line)
                continue
        for match in _MAT.finditer(body):
            record(match[1], line=line)
    for item in rows[start:]:
        if "slot" in item:
            item["uses"] = used[item["slot"]]
    for slot in sorted(set(used) - slots.keys()):
        warnings.append(
            f"{name} uses undeclared material slot {slot} ({used[slot]} rows)"
        )


def references(source: str | Path, material_dir: str | Path | None = None) -> dict:
    """Find direct MAT references and, optionally, resolve loose files by name."""
    archive_member = "::" in str(source)
    deadline = time.monotonic() + 20
    if not archive_member:
        source = Path(source).resolve(strict=True)
    if not archive_member and source.is_dir():
        docs = sorted(
            p for p in _entries(source, _FOLDERS, deadline) if p.suffix.lower() in _DOCS
        )
        if not docs or len(docs) > 4096:
            raise ValueError(
                "Select a resource folder containing 1 to 4096 supported documents."
            )
    elif Path(source).suffix.lower() in _DOCS:
        docs = [source]
    else:
        raise ValueError(
            "Expected a project directory or one of " + ", ".join(sorted(_DOCS))
        )

    inventory = defaultdict(list)
    if material_dir is not None:
        if str(material_dir).lower().endswith(archives.ARCHIVE_SUFFIXES):
            root = str(material_dir)
            for name in archives.list_members(root):
                if name.lower().endswith(".mat"):
                    key = Path(name.split("::")[-1]).name.casefold()
                    inventory[key].append(name)
        else:
            root = Path(material_dir).resolve(strict=True)
            if not root.is_dir():
                raise ValueError("Expected a material folder or archive.")
            for item in _entries(root, ("mat", "3do/mat"), deadline):
                if item.suffix.lower() == ".mat":
                    inventory[item.name.casefold()].append(
                        item.relative_to(root).as_posix()
                    )
        for names in inventory.values():
            names.sort()

    rows, warnings = [], []
    remaining = 256 << 20
    for doc in docs:
        if time.monotonic() >= deadline:
            raise ValueError("Scan timed out. Select fewer documents.")
        raw = _take(doc, min(remaining, 64 << 20))
        remaining -= len(raw)
        if archive_member:
            name = str(doc).split("::")[-1]
        else:
            name = doc.relative_to(source).as_posix() if doc != source else doc.name
        _scan(raw, name, rows, warnings, deadline)

    missing, ambiguous = set(), set()
    match_count = 0
    for item in rows:
        if material_dir is None:
            continue
        # Never open an input-provided path. Compare against the inventory only.
        key = item["material"].replace("\\", "/").rsplit("/", 1)[-1].casefold()
        matches = inventory.get(key, [])
        match_count += len(matches)
        if match_count > 100_000:
            raise ValueError(
                "Excessively ambiguous material lookup. Narrow the material source."
            )
        if not matches:
            missing.add(key)
        elif len(matches) > 1:
            ambiguous.add(key)
        item["matches"] = matches
    return {
        "source": str(source),
        "documents": len(docs),
        "references": rows,
        "material_dir": str(root) if material_dir is not None else None,
        "missing": sorted(missing),
        "ambiguous": sorted(ambiguous),
        "warnings": warnings,
    }


def _adaptation(mat, target):
    if mat.version != 50:
        return "Consumer requires a version 50 MAT"
    if mat.palette is not None:
        return "Consumer requires an external palette"
    if mat.kind == 0:
        return "Solid-color cels expanded for preview"
    if mat.bpp > 8 and (not mat.color_info[0] or not any(mat.color_info[2:5])):
        return "Explicit channel masks required by the consumer"
    if (
        mat.bpp > 8
        and not mat.color_info[11]
        and any(t.transparent for t in mat.textures)
    ):
        return "True-color key expanded to an alpha channel"
    if len(mat.cels) != len(mat.textures) or any(
        c.texture != i for i, c in enumerate(mat.cels)
    ):
        return "Consumer expects texture order to match cel order"
    if target in ("red", "both"):
        if mat.kind != 2 or mat.bpp == 24:
            return "RED expects a type 2 texture with 8, 16 or 32 bits per pixel"
        if mat.bpp == 8 and any(t.transparent and t.key for t in mat.textures):
            return "RED uses index zero for keyed previews"
    return None


def _ordered_lamp(mat):
    """Only the bindings need adapting. Adding an alpha channel prevents a RED ray bake."""
    if (
        mat.version != 50
        or mat.kind != 2
        or not 2 <= len(mat.cels) <= 16
        or mat.format not in ("indexed", "rgb565")
        or mat.color_info[11]
        or any(c.texture is None for c in mat.cels)
        or any(t.transparent or t.extra_flags for t in mat.textures)
    ):
        return None
    # Preserve every packed level and the cel metadata. The original keeps
    # any unused textures and opaque trailer tied to the old record order.
    ordered = replace(
        mat,
        cels=tuple(replace(c, texture=i) for i, c in enumerate(mat.cels)),
        textures=tuple(mat.textures[c.texture] for c in mat.cels),
        tail=b"",
    )
    return ordered if _adaptation(ordered, "red") is None else None


def _editor_copy(mat, palette):
    """Flatten the cel map into RGBA without resampling authored mip levels."""
    from .codec import build_mat

    textures = []
    for i, cel in enumerate(mat.cels):
        count = 1 if cel.texture is None else len(mat.textures[cel.texture].levels)
        levels = []
        for level in range(count):
            img = mat.image(i, level, palette, light=None)
            single = build_mat([img], format="rgba32", mips=1)
            if not level:
                top = single.textures[0]
            levels.append(single.textures[0].levels[0])
        textures.append(replace(top, levels=tuple(levels)))
    return replace(
        single,
        cels=tuple(Cel(texture=i) for i in range(len(textures))),
        textures=tuple(textures),
    )


def handoff(
    source: str | Path,
    output: str | Path,
    palette: str | Path | None = None,
    target: str = "both",
) -> dict:
    """Write a self-contained, hash-bound exchange without starting an executable."""
    if target not in ("both", "blender", "red"):
        raise ValueError("Target must be red, blender or both.")
    name = Path(str(source).replace("\\", "/").split("::")[-1]).name
    out = Path(output).absolute()
    if out.exists() or out.is_symlink():
        raise FileExistsError(
            f"Choose a new handoff directory. Already exists at {out}"
        )
    if not name.lower().endswith(".mat"):
        raise ValueError("Handoff requires a MAT file.")
    reserved = (
        ntpath.isreserved(name)
        if hasattr(ntpath, "isreserved")
        else PureWindowsPath(name).is_reserved()
    )
    if (
        re.search(r'[:*?"<>|\x00-\x1f]', name)
        or reserved
        or len(name.encode("utf-8")) > 63
    ):
        raise ValueError("Choose a portable MAT basename of at most 63 UTF-8 bytes.")
    raw = _take(source, 256 << 20)
    mat = read_mat(raw)
    cmp_raw = _take(palette, 4 << 20) if palette is not None else None
    colors = read_cmp(cmp_raw) if cmp_raw is not None else mat.palette
    if (mat.bpp == 8 or mat.kind == 0) and colors is None:
        raise ValueError("Supply a CMP for indexed or solid-color exchange.")
    pixels = sum(
        mat.textures[c.texture].width * mat.textures[c.texture].height
        if c.texture is not None
        else 1024
        for c in mat.cels
    )
    if not mat.cels or len(mat.cels) > 1024 or pixels > 32_000_000:
        raise ValueError(
            "Handoff supports 1–1024 cels and up to 32 million top-level pixels."
        )

    reason = _adaptation(mat, target)
    editor = mat
    if reason:
        ordered = _ordered_lamp(mat) if target in ("red", "both") else None
        if ordered is None:
            editor = _editor_copy(mat, colors)
        else:
            editor = ordered
            reason = "Packed opaque textures placed in cel order for RED ray lighting"
    editor_bytes = editor.to_bytes() if reason else raw
    cmp_name = "misc/palette.cmp" if cmp_raw is not None else None
    manifest = {
        "schema": "prism.exchange/1",
        "target": target,
        "material": f"mat/{name}",
        "palette": cmp_name,
        "format": editor.format,
        "source_format": mat.format,
        "adaptation": reason,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "files": {},
        "cels": [],
    }

    with new_directory(out) as kit:

        def store(name, payload):
            dest = kit / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payload)
            manifest["files"][name] = hashlib.sha256(payload).hexdigest()

        if reason:
            store(f"original/{name}", raw)
        if cmp_name:
            store(cmp_name, cmp_raw)
        store(manifest["material"], editor_bytes)
        store(
            "sith_exchange.py",
            resources.files("bridges").joinpath("sith_exchange.py").read_bytes(),
        )
        for texture in editor.textures:
            manifest["cels"].append(
                {
                    "width": texture.width,
                    "height": texture.height,
                    "level_sha256": [
                        hashlib.sha256(level).hexdigest() for level in texture.levels
                    ],
                }
            )
        (kit / "exchange.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
    return {"output": str(out), "manifest": str(out / "exchange.json"), **manifest}
