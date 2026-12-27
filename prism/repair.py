"""Repair overstated mip counts only when the stored planes prove the correction."""

from __future__ import annotations

import struct
from pathlib import Path

from . import archives, codec
from .core import digest, save_bytes


def _fix(data: bytes) -> tuple[bytes, dict] | None:
    """Return a corrected MAT or None if it is already readable.

    Changing a count is unambiguous only for a single texture with no embedded
    palette: a later record or palette could otherwise look like pixel data.
    Require the file to end exactly after a complete plane. Strictly reparse
    before accepting the four-byte edit, including all cel bindings.
    """
    try:
        codec.read_mat(data)
        return None
    except ValueError as error:
        reason = str(error)

    def reject(problem: str):
        raise ValueError(f"{reason}. Cannot repair: {problem}")

    if len(data) < 76:
        reject("incomplete header")
    magic, version, kind, cels, textures, _, depth = struct.unpack_from("<4s6I", data)
    if (
        (magic, version, kind, textures) != (b"MAT ", 50, 2, 1)
        or not 1 <= cels <= codec.MAX_RECORDS
        or depth not in (8, 16, 24, 32)
    ):
        reject("expected a type 2 v50 MAT with a single texture")

    cursor = 76
    for _ in range(cels):
        if cursor + 24 > len(data):
            reject("incomplete cel records")
        (flags,) = struct.unpack_from("<I", data, cursor)
        cursor += 40 if flags & 8 else 24
    if cursor + 24 > len(data):
        reject("incomplete texture header")
    width, height, _, _, _, declared = struct.unpack_from("<6I", data, cursor)
    if (
        not 1 <= width <= 65536
        or not 1 <= height <= 65536
        or width * height > codec.MAX_PIXELS
        or not 2 <= declared <= max(width, height).bit_length()
    ):
        reject("invalid dimensions or mip count")
    offset = cursor + 20
    end = cursor + 24
    for mip in range(declared - 1):
        end += max(1, width >> mip) * max(1, height >> mip) * (depth // 8)
        if end == len(data):
            present = mip + 1
            fixed = data[:offset] + struct.pack("<I", present) + data[offset + 4 :]
            parsed = codec.read_mat(fixed)
            if parsed.tail or parsed.to_bytes() != fixed:
                reject("corrected file failed strict round trip")
            return fixed, {
                "declared": declared,
                "present": present,
                "count_offset": offset,
                "source_sha256": digest(data),
                "output_sha256": digest(fixed),
            }
    reject("file does not end at a complete mip boundary")


def repair(source: str, output: str, dry_run: bool = False) -> dict:
    """Correct overstated mip counts in a MAT or new GOB/GOO overlay. Preserve all pixels."""
    source, output = str(source), str(output)
    if "::" in output:
        raise ValueError("Choose a new loose file as output")
    target = Path(output)
    batch = "::" not in source and Path(source).suffix.lower() in (".gob", ".goo")
    if batch and target.suffix.lower() not in (".gob", ".goo"):
        raise ValueError("Choose a new .gob or .goo overlay for an archive repair")
    if not batch and target.suffix.lower() != ".mat":
        raise ValueError("Choose a new .mat file for a single material")
    if not dry_run and target.exists():
        raise FileExistsError(target)

    changes, issues = [], []
    ready = {}
    total = staged = 0

    def consider(name, read):
        nonlocal total, staged
        total += 1
        try:
            candidate = _fix(read(name))
        except (ValueError, OSError) as error:
            issues.append({"name": name, "error": str(error)})
            return
        if candidate is None:
            return
        fixed, report = candidate
        changes.append({"name": name, **report})
        staged += len(fixed)
        if staged > codec.MAX_BYTES:
            raise ValueError(
                "Repairs exceed 512 MiB. Select individual archive members."
            )
        if not dry_run:
            ready[name] = fixed

    if batch:
        with archives.open_archive(source) as library:
            for name in library.names():
                if name.lower().endswith(".mat") and "::" not in name:
                    consider(name, library.read)
    else:
        consider(source, archives.read_bytes)

    result = {
        "ok": total > 0 and not issues,
        "source": source,
        "output": output,
        "dry_run": dry_run,
        "total": total,
        "unchanged": total - len(issues) - len(changes),
        "repairable": len(changes),
        "changes": changes,
        "issues": issues,
        "written": False,
        "verified": 0,
    }
    if not ready or issues:
        return result

    if batch:
        archives.write_archive(target, ready)
        with archives.open_archive(target) as library:
            if library.names() != list(ready) or any(
                library.read(k) != v for k, v in ready.items()
            ):
                raise ValueError(f"Overlay readback failed at {target}")
    else:
        save_bytes(target, ready[source])
        if archives.read_bytes(target) != ready[source]:
            raise ValueError(f"MAT readback failed at {target}")
    return result | {"written": True, "verified": len(ready)}
