"""Build a local single-archive JKZone mod directory and a separate JSON receipt."""

from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

from . import archives, codec, core

_MAX_BYTES = 512 * 1024 * 1024
_MAX_ENTRIES = 50_000
_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)", re.IGNORECASE)


def _member_name(source: str, folder: str) -> str:
    name = source.rsplit("::", 1)[-1].replace("\\", "/").split("/")[-1]
    rel = f"{folder}/{name}"
    if (
        not name.lower().endswith(".mat")
        or name.startswith((".", " "))
        or len(rel) > 127
        or _RESERVED.match(name)
        or any(not 32 <= ord(c) <= 126 or c in '\\:*?"<>|' for c in name)
    ):
        raise ValueError(
            f"Choose a shareable ASCII MAT name with a path of at most 127 bytes: {name!r}"
        )
    return rel


def _fingerprints(path: Path) -> tuple[str, str]:
    """SHA-256 of the archive and the one-file mod as serialized by JKZone."""
    size = path.stat().st_size
    archive_hash = hashlib.sha256()
    mod_hash = hashlib.sha256(struct.pack("<4sII", b"GOB ", 20, 12 + size))
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            archive_hash.update(block)
            mod_hash.update(block)
    mod_hash.update(struct.pack("<III128s", 1, 12, size, path.name.encode("ascii")))
    return archive_hash.hexdigest(), mod_hash.hexdigest()


def zone(
    sources: list[str],
    output: str,
    game: str = "jk",
    folder: str = "mat",
    pack_name: str = "prism",
) -> dict:
    """Stage selected MATs in a new JKZone -path directory. No upload or game launch."""
    if game not in ("jk", "mots") or folder not in ("mat", "3do/mat"):
        raise ValueError("Use game jk or mots and folder mat or 3do/mat")
    if not isinstance(sources, list) or not 1 <= len(sources) <= _MAX_ENTRIES:
        raise ValueError(f"Choose 1 to {_MAX_ENTRIES:,} individual MAT files")
    items = (
        (_member_name(str(src), folder), archives.read_bytes(src)) for src in sources
    )
    return _stage(items, len(sources), output, game, pack_name)


def zone_bake(
    source: str,
    members: dict[str, str],
    output: str,
    game: str = "jk",
    pack_name: str = "prism",
    target: str = "fork",
    palette: str | None = None,
    format: str = "auto",
    bake_glow: bool = False,
    dry_run: bool = False,
) -> dict:
    """Flatten JKGM materials into one verified Zone GOB or GOO. Map exact engine paths to original MAT files or archive members. No JKGM files are transferred."""
    from . import jkgm

    if not isinstance(members, dict) or not 1 <= len(members) <= _MAX_ENTRIES:
        raise ValueError(f"Choose 1 to {_MAX_ENTRIES:,} engine MAT paths")
    pack = jkgm._scan(source, target)
    if not pack[0]["ok"]:
        raise ValueError(", ".join(pack[0]["errors"][:5]))
    colors = core.palette_for(palette)
    manifest = []

    def baked():
        for k, ref in sorted(members.items()):
            name = jkgm._path(k)
            folder = name.rsplit("/", 1)[0]
            if folder not in ("mat", "3do/mat") or _member_name(name, folder) != name:
                raise ValueError(
                    "Use mat/name.mat or 3do/mat/name.mat as the engine path"
                )
            raw = archives.read_bytes(ref)
            data, info = jkgm._fallback(
                pack, codec.read_mat(raw), name, colors, "jkzone", format, bake_glow
            )
            manifest.append(
                info
                | {
                    "name": name,
                    "base_sha256": core.digest(raw),
                    "sha256": core.digest(data),
                }
            )
            yield name, data

    result = _stage(baked(), len(members), output, game, pack_name, dry_run)
    result["bakes"] = manifest
    result["warnings"] = sorted(
        set(result["warnings"]).union(*(b["warnings"] for b in manifest))
    )
    result["lost_channels"] = sorted(
        set().union(*(b["lost_channels"] for b in manifest))
    )
    result["dry_run"] = dry_run
    return result


def _stage(resources, count, output, game, pack_name, dry_run=False):
    if game not in ("jk", "mots"):
        raise ValueError("Use game jk or mots")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", pack_name) or _RESERVED.match(
        pack_name
    ):
        raise ValueError(
            "Choose a portable pack name with 1–60 ASCII letters, digits, hyphens or underscores"
        )
    root = Path(output)
    leaf = pack_name + (".gob" if game == "jk" else ".goo")
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", root.name)
        or root.name.endswith(".")
        or _RESERVED.match(root.name)
        or len(root.name) + 1 + len(leaf) > 127
    ):
        raise ValueError("Choose a short output folder name without spaces for -path")
    if root.exists() or root.is_symlink():
        raise FileExistsError(root)

    members = {}
    seen = set()
    receipts = []
    warnings = set()
    # JKZone transfers this entire inner archive as one file. Include its table.
    size = 16 + 136 * count
    for name, data in resources:
        if name.lower() in seen:
            raise ValueError(f"Several inputs resolve to {name}")
        seen.add(name.lower())
        size += len(data)
        if size > _MAX_BYTES:
            raise ValueError(
                "JKZone mod exceeds 512 MiB including the GOB/GOO directory"
            )
        mat = codec.read_mat(data)
        report = core.check(mat, "jkzone")
        if not report["ok"]:
            raise ValueError(f"{name}: {', '.join(report['errors'])}")
        if mat.tail or mat.to_bytes() != data:
            raise ValueError(
                f"{name} has trailing data or failed a byte-exact round trip"
            )
        warnings.update(report["warnings"])
        members[name] = data
        receipts.append(
            {
                "name": name,
                "format": mat.format,
                "bytes": len(data),
                "sha256": core.digest(data),
                "cels": len(mat.cels),
            }
            | {k: report[k] for k in ("grows_with_distance",) if report[k]}
        )

    ordered = dict(sorted(members.items()))
    if dry_run:
        return {
            "ok": True,
            "game": game,
            "archive": leaf,
            "profile": "jkzone",
            "bytes": size,
            "members": receipts,
            "warnings": sorted(warnings),
            "transferred": False,
            "verified": 0,
        }
    with core.new_directory(root) as stage:
        archive = archives.write_archive(stage / leaf, ordered)
        if list(stage.iterdir()) != [archive] or archive.stat().st_size != size:
            raise ValueError("Unexpected JKZone package contents")
        with archives.open_archive(archive) as library:
            if library.names(all_files=True) != list(ordered) or any(
                library.read(name) != payload for name, payload in ordered.items()
            ):
                raise ValueError("JKZone archive readback failed")
        sha256, fingerprint = _fingerprints(archive)

    return {
        "ok": True,
        "game": game,
        "profile": "jkzone",
        "output": str(root.resolve()),
        "archive": leaf,
        "bytes": size,
        "sha256": sha256,
        "mod_fingerprint": fingerprint,
        "members": sorted(receipts, key=lambda m: m["name"]),
        "verified": len(ordered),
        "warnings": sorted(warnings),
        "transferred": False,
    }
