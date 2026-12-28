"""Verified, copy-only resource patches. All edit offsets refer to the input."""

from __future__ import annotations

import hashlib
import itertools
import json
import re
import struct
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import archives, codec, core
from .archives import ArchiveError, _lookup, _name, _read


@dataclass(frozen=True)
class _Change:
    start: int
    size: int
    data: bytes

    @property
    def delta(self):
        return len(self.data) - self.size


def _size(start, value):
    if not 0 <= value <= 0x7FFF_FFFF:
        raise ArchiveError(
            "The new resource would exceed the signed 32-bit size limit."
        )
    return _Change(start, 4, struct.pack("<I", value))


def _layout(mat, entry, relayout):
    """CND stores a channel descriptor and consecutive texels, no MAT cel headers."""
    n = entry.layout[2]
    if (
        mat.version != 50
        or mat.kind != 2
        or len(mat.cels) != n
        or len(mat.textures) != n
        or any(c.texture != i for i, c in enumerate(mat.cels))
    ):
        raise ArchiveError(
            f"{entry.name} needs {n} ordered, independently stored textured cels."
        )
    first = mat.textures[0]
    shape = first.width, first.height, len(first.levels)
    if any((t.width, t.height, len(t.levels)) != shape for t in mat.textures):
        raise ArchiveError(
            f"All cels in {entry.name} need the same dimensions and mip count."
        )
    layout = (first.width, first.height, n, len(first.levels), *mat.color_info)
    if layout != entry.layout:
        if not relayout:
            raise ArchiveError(
                f"Layout change for {entry.name}. Enable relayout to change size, mips or packed format."
            )
        verdict = core.check(mat, "indy")
        if not verdict["ok"] or mat.bpp != 16 or entry.layout[5] != 16:
            raise ArchiveError(
                f"Use an indy-compatible 16-bit replacement for {entry.name}. "
                + " ".join(verdict["errors"])
            )
    if any(
        (t.extra_flags or (t.transparent and not mat.color_info[11]))
        for t in mat.textures
    ):
        raise ArchiveError(
            "CND cannot retain a keyed surface or additional texture flags."
        )
    return layout


def _cnd_changes(stream, level, members, relayout, report):
    table = archives._index(archives._cnd(stream, level), stream)
    if not table:
        raise ArchiveError(f"{level.name} has no stored material planes.")
    changes = []
    delta = 0
    for name, (key, data) in members.items():
        entry = _lookup(table, name)
        mat = codec.read_mat(data)
        layout = _layout(mat, entry, relayout)
        pixels = b"".join(raw for t in mat.textures for raw in t.levels)
        if len(pixels) != sum(archives._level_sizes(layout)) * layout[2]:
            raise ArchiveError(f"Pixel buffer mismatch for {entry.name}")
        copies = (entry, *entry.aliases)
        for slot in copies:
            if layout != slot.layout:
                changes.append(_Change(slot.record, 72, struct.pack("<18I", *layout)))
            change = _Change(slot.offset, slot.size, pixels)
            changes.append(change)
            delta += change.delta
        report[key].update(
            cnd_slots=[slot.slot for slot in copies],
            before=list(entry.layout[:4]),
            color_info=list(mat.color_info),
            # Only descriptor and pixels are stored in the level.
            mat_headers_omitted=bool(
                mat.tail
                or mat.palette
                or any(
                    c != codec.Cel(texture=i, flags=8) for i, c in enumerate(mat.cels)
                )
                or any(t.key or t.reserved or t.transparent for t in mat.textures)
            ),
            after=list(layout[:4]),
            layout_changed=layout != entry.layout,
            pixel_sha256=core.digest(pixels),
            stored_bytes=len(pixels),
        )
    if delta:
        start = level.offset
        (declared,) = struct.unpack("<I", _read(stream, start, 4))
        if declared != level.size:
            raise ArchiveError(
                f"{level.name} reports a different file size. Cannot resize the material buffer."
            )
        # The material block follows the sound bank. Entries with no payload
        # still consume descriptors and must keep their original indices.
        (count,) = struct.unpack("<I", _read(stream, start + 1368, 4))
        first = min(e.offset for e in table.values())
        prefix = first - count * archives._CND_ENTRY.size - 4
        (before,) = struct.unpack("<I", _read(stream, prefix, 4))
        changes.extend(
            (_size(prefix, before + delta), _size(start, level.size + delta))
        )
    return changes


def _outer_changes(lib, path, size, direct, nested, relayout, report):
    """Shift payloads and a front or trailing directory without re-encoding names."""
    stream = lib._stream
    lab = path.suffix.lower() == ".lab"
    if lib.dark_forces:
        raise ArchiveError("Dark Forces GOB files are read-only.")
    read_rows = archives._lab if lab else archives._gob
    entries = list(read_rows(stream, size))
    # Handle identical logical aliases at different offsets, e.g. DroidWorks.
    # A physical alias can only be changed as a unit, with no cross-name edits.
    occupied = {}
    for e in entries:
        if e.size:
            at = occupied.setdefault(e.offset, e)
            if at.size != e.size or at.name.casefold() != e.name.casefold():
                raise ArchiveError(
                    "Shared payload offsets prevent independent archive edits."
                )
    ordered = sorted(occupied.values(), key=lambda e: e.offset)
    if any(a.offset + a.size > b.offset for a, b in itertools.pairwise(ordered)):
        raise ArchiveError(
            "Overlapping archive members cannot be edited independently."
        )
    shifts, ends, changes = [0], [], []
    lengths = {}
    for e in ordered:
        key = e.name.casefold()
        if key in direct:
            edits = [_Change(e.offset, e.size, direct[key][1])]
        elif key in nested:
            edits = _cnd_changes(stream, e, nested[key], relayout, report)
        else:
            continue
        changes.extend(edits)
        delta = sum(c.delta for c in edits)
        if delta:
            lengths[e.offset] = e.size + delta
            ends.append(e.offset + e.size)
            shifts.append(shifts[-1] + delta)

    def move(offset):
        return offset + shifts[bisect_right(ends, offset)]

    if not lab:
        (directory,) = struct.unpack("<I", _read(stream, 8, 4))
        if move(directory) != directory:
            changes.append(_size(8, move(directory)))
    for e in entries:
        if move(e.offset) != e.offset:
            changes.append(_size(e.record, move(e.offset)))
        if e.size and e.offset in lengths:
            changes.append(_size(e.record + 4, lengths[e.offset]))
    return changes


def _plan(lib, source, assets, profile, relayout, expected):
    if not assets or len(assets) > 10000:
        raise ArchiveError("Choose between one and 10,000 replacements.")
    direct, nested, report = {}, defaultdict(dict), {}
    seen = set()
    total = 0
    for ref, data in assets.items():
        total += len(data)
        if total > codec.MAX_BYTES:
            raise ArchiveError("Limit replacements to 512 MiB.")
        parts = tuple(_name(p) for p in ref.split("::"))
        key = "::".join(parts)
        folded = key.casefold()
        if folded in seen:
            raise ArchiveError(f"Duplicate replacement for {key}")
        seen.add(folded)
        if len(parts) > 2 or (
            len(parts) == 2 and (lib._level or not parts[0].lower().endswith(".cnd"))
        ):
            raise ArchiveError(
                "Use a MAT or CMP name, or level.cnd::texture.mat in a GOB."
            )
        cnd = lib._level is not None or len(parts) == 2
        if cnd and not folded.endswith(".mat"):
            raise ArchiveError("CND edits require MAT inputs.")
        original = lib.read(key)
        if expected is not None and core.digest(original) != expected.get(ref):
            raise ArchiveError(
                f"{key} changed since it was selected. Reload the source."
            )
        entry = _lookup(lib._entries, parts[0])
        if not entry.size:
            raise ArchiveError(f"Cannot replace a zero-length placeholder in {key}.")
        if folded.endswith(".mat"):
            mat = codec.read_mat(data)
            verdict = core.check(mat, profile)
            if not verdict["ok"] and data != original:
                raise ArchiveError(f"{key} • " + " ".join(verdict["errors"]))
            fmt = mat.format
        elif folded.endswith(".cmp"):
            before = codec.read_cmp(original)
            after = codec.read_cmp(data)
            if after.version != before.version or (before.lights and not after.lights):
                raise ArchiveError(
                    f"{key} requires the same CMP family and light support."
                )
            fmt = f"CMP v{after.version}"
        else:
            raise ArchiveError(f"{key} is not a MAT or CMP member.")
        report[key] = {
            "original_sha256": core.digest(original),
            "input_sha256": core.digest(data),
            "format": fmt,
        }
        if cnd:
            outer = parts[0].casefold() if len(parts) == 2 else None
            nested[outer][parts[-1]] = (key, data)
        else:
            direct[folded] = (key, data)
    stream = lib._stream
    if lib._level:
        start, size = lib._level.offset, lib._level.size
        changes = _cnd_changes(stream, lib._level, nested[None], relayout, report)
    else:
        start, size = 0, lib._size
        changes = _outer_changes(
            lib, Path(source), size, direct, nested, relayout, report
        )
    changes.sort(key=lambda c: c.start)
    cursor = start
    for change in changes:
        if change.start < cursor or change.start + change.size > start + size:
            raise ArchiveError("Overlapping edits in the archive.")
        cursor = change.start + change.size
    after = size + sum(c.delta for c in changes)
    if after > 0x7FFF_FFFF:
        raise ArchiveError("Patched archive exceeds the signed 32-bit size limit.")
    return (
        start,
        size,
        changes,
        {"before_bytes": size, "bytes": after, "members": report},
    )


def _transfer(stream, out, start, size, changes):
    """Predict or write every byte, including gaps, padding and opaque trailers."""
    cursor = start
    written = hashlib.sha256()

    def emit(data):
        if out is not None:
            out.write(data)
        written.update(data)

    for edit in [*changes, _Change(start + size, 0, b"")]:
        while cursor < edit.start:
            data = _read(stream, cursor, min(edit.start - cursor, 1024 * 1024))
            emit(data)
            cursor += len(data)
        emit(edit.data)
        cursor += edit.size
    return written.hexdigest()


def _write(stream, out, start, size, changes):
    written = _transfer(stream, out, start, size, changes)
    out.flush()
    out.seek(0)
    actual = hashlib.sha256()
    while data := out.read(1024 * 1024):
        actual.update(data)
    if actual.hexdigest() != written:
        raise ArchiveError("Staged archive differs from the planned byte stream.")
    return actual.hexdigest()


# OpenJedaii's campaign order. Only an identifier from this table crosses
# the boundary, even when the CND carries an internal resource path.
_INDY_LEVELS = (
    "00_cyn.cnd",
    "01_bab.cnd",
    "02_riv.cnd",
    "03_shs.cnd",
    "05_lag.cnd",
    "06_vol.cnd",
    "07_tem.cnd",
    "16_jep.cnd",
    "08_teo.cnd",
    "09_olv.cnd",
    "10_sea.cnd",
    "11_pyr.cnd",
    "12_sol.cnd",
    "13_nub.cnd",
    "14_inf.cnd",
    "15_aet.cnd",
    "17_pru.cnd",
)


def _indy_args(level, sha):
    # Preserve the 1.6 opening-level request. Other levels require 1.7.
    args = {"level_sha256": sha}
    if level != _INDY_LEVELS[0]:
        args["level"] = level
    return args


def _indy_check(stream, size, sha):
    """Select a campaign mission by the internal name of the verified CND."""
    if not archives._CND_HEADER <= size <= 128 * 1024**2:
        return None
    header = _read(stream, 0, archives._CND_HEADER)
    field, nul, _ = header[1220:1284].partition(b"\0")
    if (
        not nul
        or struct.unpack_from("<I", header, 0)[0] != size
        or struct.unpack_from("<I", header, 1288)[0] != 3
    ):
        return None
    level = field.replace(b"\\", b"/").rsplit(b"/", 1)[-1].lower().decode("latin-1")
    if level not in _INDY_LEVELS:
        return None
    return {"tool": "indy_run", "arguments": _indy_args(level, sha)}


def indy_test_arguments(report):
    """Return only the exact campaign arguments for a completed write."""
    if not isinstance(report, dict) or report.get("written") is not True:
        return None
    sha = report.get("sha256")
    payload = report.get("openjedaii")
    if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{64}", sha):
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("arguments"), dict):
        return None
    level = payload["arguments"].get("level", _INDY_LEVELS[0])
    if level not in _INDY_LEVELS:
        return None
    expected = _indy_args(level, sha)
    if payload == {"tool": "indy_run", "arguments": expected}:
        return expected
    return None


def apply_bytes(
    source,
    output,
    assets,
    profile="custom",
    relayout=False,
    dry_run=False,
    *,
    expected=None,
    expected_plan=None,
    overwrite=False,
    cnd_only=False,
):
    profile = core.profile_name(profile)
    path = Path(output)
    with archives.open_archive(source) as lib:
        ext = ".cnd" if lib._level else Path(source).suffix.lower()
        if ext == ".iso":
            raise ArchiveError(
                "Disc images are read-only. Select disc.iso::Resource/CD1.GOB to write a separate GOB."
            )
        if (cnd_only and not lib._level) or ext not in archives.ARCHIVE_SUFFIXES:
            raise ArchiveError("Choose an original CND or a GOB::level.cnd.")
        if path.suffix.lower() != ext or "::" in str(path):
            raise ArchiveError(f"Choose a new loose {ext} destination.")
        if path.exists() and not overwrite:
            raise FileExistsError(path)
        start, size, changes, result = _plan(
            lib, source, assets, profile, relayout, expected
        )
        result.update(
            output=str(path),
            replaced=list(assets),
            dry_run=dry_run,
            written=False,
            verified=0,
        )

        def bind(digest):
            # Bind the reviewed members as well as the entire prospective file.
            # Omitting the destination allows a GUI check before Save As.
            identity = [1, profile, relayout, result["members"], digest]
            plan = core.digest(
                json.dumps(identity, sort_keys=True, separators=(",", ":")).encode(
                    "utf8"
                )
            )
            if expected_plan is not None and expected_plan != plan:
                raise ArchiveError(
                    "Patch plan changed. Inspect a new dry run before saving."
                )
            result.update(planned_sha256=digest, plan_sha256=plan)

        if dry_run:
            bind(_transfer(lib._stream, None, start, size, changes))
            return result
        with archives._output(path, overwrite, source) as out:
            sha = _write(lib._stream, out, start, size, changes)
            bind(sha)
            if out.tell() != result["bytes"]:
                raise ArchiveError("Unexpected output size.")
            staged = archives.Library(out, path)
            for key, row in result["members"].items():
                data = staged.read(key)
                if "pixel_sha256" in row:
                    slot = staged.entry(key)
                    mat = codec.read_mat(data)
                    pixels = b"".join(raw for t in mat.textures for raw in t.levels)
                    if (
                        core.digest(pixels) != row["pixel_sha256"]
                        or mat.format != row["format"]
                        or list(mat.color_info) != row["color_info"]
                        or [slot.slot, *(s.slot for s in slot.aliases)]
                        != row["cnd_slots"]
                        or [
                            *mat.textures[0].size(),
                            len(mat.cels),
                            len(mat.textures[0].levels),
                        ]
                        != row["after"]
                    ):
                        raise ArchiveError(f"CND readback differs for {key}")
                elif core.digest(data) != row["input_sha256"]:
                    raise ArchiveError(f"Archive readback differs for {key}")
                row["output_sha256"] = core.digest(data)
                result["verified"] += 1
            result.update(sha256=sha, written=True)
            if ext == ".cnd":
                check = _indy_check(out, result["bytes"], sha)
                if check:
                    result["openjedaii"] = check
    return result


def patch_library(
    source: str,
    output: str,
    members: dict[str, str],
    profile: str = "custom",
    relayout: bool = False,
    dry_run: bool = False,
    expected_plan: str | None = None,
) -> dict:
    """Replace existing MAT/CMP assets in a new GOB, GOO, LAB or CND. Map member names to replacement paths. Use level.cnd::texture.mat for nested edits. Relayout permits new CND dimensions, mip counts or 16-bit formats. Set expected_plan to plan_sha256 from a dry run. Verified standalone campaign CNDs include openjedaii.arguments for indy_run."""
    assets = {}
    size = 0
    if not isinstance(members, dict):
        raise ArchiveError("Map member names to replacement file paths.")
    for name, path in members.items():
        data = archives.read_bytes(path)
        size += len(data)
        if size > codec.MAX_BYTES:
            raise ArchiveError("Limit replacements to 512 MiB.")
        assets[name] = data
    return apply_bytes(
        source, output, assets, profile, relayout, dry_run, expected_plan=expected_plan
    )
