"""Sith v20 GOB/GOO libraries, Jones3D v3 CND materials and Grim LABs.

An archive reference looks like archive.gob::ndy/level.cnd::floor.mat.
Directory names are identifiers only. They never become output paths.
"""

from __future__ import annotations

import os
import struct
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


class ArchiveError(ValueError):
    """Bad archive structure, ambiguous member, or incompatible replacement."""


ARCHIVE_SUFFIXES = (".gob", ".goo", ".cnd", ".lab")
_MAX_ENTRIES = 100_000
_READ_LIMIT = 512 * 1024 * 1024
_GOB_ENTRY = struct.Struct("<II128s")
_CND_ENTRY = struct.Struct("<64s4I14I")
_CND_HEADER = 1568


def _name(name: str) -> str:
    name = name.replace("\\", "/")
    if any(c in ':*?"<>|' or ord(c) < 32 for c in name) or any(
        not part or part.endswith((" ", ".")) for part in name.split("/")
    ):
        raise ArchiveError(f"Invalid archive member name {name!r}")
    return name


def _decode_name(field: bytes) -> str:
    # Some community GOO files use a leading backslash for root-level files.
    name = field.split(b"\0", 1)[0].decode("latin-1").removeprefix("\\")
    return _name(name)


def _read(stream: BinaryIO, offset: int, size: int) -> bytes:
    if size > _READ_LIMIT:
        raise ArchiveError("Selected file exceeds the 512 MiB read limit")
    stream.seek(offset)
    data = stream.read(size)
    if len(data) != size:
        raise ArchiveError("Unexpected end of archive")
    return data


@dataclass(frozen=True, slots=True)
class _Entry:
    name: str
    offset: int
    size: int
    # Only CND material records have a layout. GOB contents are opaque bytes.
    layout: tuple[int, ...] = ()


def _gob(stream: BinaryIO, size: int) -> Iterator[_Entry]:
    tag, version, directory = struct.unpack("<4sII", _read(stream, 0, 12))
    if tag == b"GOB\n":
        directory = version
        start = 8
        record = struct.Struct("<II13s")
    elif tag == b"GOB " and version == 20:
        start = 12
        record = _GOB_ENTRY
    else:
        raise ArchiveError("Expected a Sith GOB or GOO with version 20")
    if not start <= directory <= size - 4:
        raise ArchiveError("GOB directory outside file")
    (count,) = struct.unpack("<I", _read(stream, directory, 4))
    end = directory + 4 + count * record.size
    if count > _MAX_ENTRIES or end > size:
        raise ArchiveError("Invalid GOB directory count")
    records = _read(stream, directory + 4, count * record.size)
    for offset, length, field in record.iter_unpack(records):
        if offset + length > size or (
            length
            and (offset < start or (offset < end and offset + length > directory))
        ):
            raise ArchiveError("GOB payload overlaps metadata or lies outside the file")
        yield _Entry(_decode_name(field), offset, length)


def _lab(stream: BinaryIO, size: int) -> Iterator[_Entry]:
    """Original Grim Fandango LABN format with a plain name table."""
    tag, _, count, strings = struct.unpack("<4sIII", _read(stream, 0, 16))
    start = 16 * (1 + count)
    end = start + strings
    if (
        tag != b"LABN"
        or count > _MAX_ENTRIES
        or strings > 16 * 1024 * 1024
        or end > size
    ):
        raise ArchiveError("Invalid Grim LAB header or directory")
    names = _read(stream, start, strings)
    entries = _read(stream, 16, 16 * count)
    for index, offset, length, _ in struct.iter_unpack("<4I", entries):
        stop = names.find(b"\0", index, index + 1024)
        if stop < 0 or offset + length > size or (length and offset < end):
            raise ArchiveError("Invalid Grim LAB name or payload location")
        yield _Entry(_decode_name(names[index:stop]), offset, length)


def _level_sizes(layout: tuple[int, ...]) -> tuple[int, ...]:
    width, height, cels, mips, _, bpp = layout[:6]
    if (
        not 1 <= width <= 65536
        or not 1 <= height <= 65536
        or not 1 <= cels <= 65536
        or not 1 <= mips <= min(width, height).bit_length()
        or bpp not in (8, 16, 24, 32)
    ):
        raise ArchiveError(
            "Invalid CND texture dimensions, depth, cel count or mip count"
        )
    return tuple((width >> i) * (height >> i) * (bpp // 8) for i in range(mips))


def _cnd(stream: BinaryIO, level: _Entry) -> Iterator[_Entry]:
    """Walk just the material table. All offsets stay within the level slice."""
    start, end = level.offset, level.offset + level.size
    if level.size < _CND_HEADER:
        raise ArchiveError(f"Truncated CND header in {level.name}")
    header = _read(stream, start, _CND_HEADER)
    if struct.unpack_from("<I", header, 1288)[0] != 3:
        raise ArchiveError(f"Expected Jones3D CND version 3 in {level.name}")
    (count,) = struct.unpack_from("<I", header, 1368)
    if not count:
        return
    pos = start + _CND_HEADER
    if count > _MAX_ENTRIES or pos + 8 > end:
        raise ArchiveError("Invalid CND material table or sound bank")
    sounds, sound_bytes = struct.unpack("<II", _read(stream, pos, 8))
    # Two counts, 48 bytes per sound descriptor, samples, next handle.
    pos += 8 + 48 * sounds + sound_bytes + 4
    first = pos + 4 + _CND_ENTRY.size * count
    if first > end:
        raise ArchiveError("CND material headers exceed level size")
    (pixel_bytes,) = struct.unpack("<I", _read(stream, pos, 4))
    if first + pixel_bytes > end:
        raise ArchiveError("CND material buffer exceeds level size")
    records = _read(stream, pos + 4, count * _CND_ENTRY.size)
    cursor = first
    for field, *values in _CND_ENTRY.iter_unpack(records):
        if not values[2] or not values[3]:
            continue  # No stored pixels, e.g. a reference to a shared material.
        layout = tuple(values)
        length = sum(_level_sizes(layout)) * layout[2]
        if cursor + length > first + pixel_bytes:
            raise ArchiveError("CND texture exceeds material buffer")
        yield _Entry(_decode_name(field), cursor, length, layout)
        cursor += length
    if cursor != first + pixel_bytes:
        raise ArchiveError("CND material sizes do not account for all stored pixels")


def _material(stream: BinaryIO, entry: _Entry) -> bytes:
    """Synthesize a Jones3D MAT header around packed pixels without requantizing."""
    from .codec import Cel, Material, Texture

    width, height, count = entry.layout[:3]
    sizes = _level_sizes(entry.layout)
    if entry.size > _READ_LIMIT:
        raise ArchiveError("CND texture exceeds the 512 MiB read limit")
    stream.seek(entry.offset)
    textures = []
    for _ in range(count):
        levels = tuple(stream.read(size) for size in sizes)
        if tuple(map(len, levels)) != sizes:
            raise ArchiveError("Truncated CND texture")
        textures.append(Texture(width, height, levels))
    return Material(
        version=50,
        kind=2,
        color_info=entry.layout[4:],
        cels=tuple(Cel(texture=i) for i in range(count)),
        textures=tuple(textures),
    ).to_bytes()


def _index(entries: Iterator[_Entry], stream: BinaryIO) -> dict[str, _Entry]:
    table = {}
    compare_budget = _READ_LIMIT
    for entry in entries:
        key = entry.name.casefold()
        if key in table:
            # DroidWorks ships duplicate images. Collapse exact aliases only.
            previous = table[key]
            if previous.size != entry.size or previous.layout or entry.layout:
                raise ArchiveError(f"Ambiguous archive member {entry.name!r}")
            if previous.offset != entry.offset:
                compare_budget -= entry.size
                if compare_budget < 0:
                    raise ArchiveError("Archive aliases exceed the comparison budget")
                for i in range(0, entry.size, 1024 * 1024):
                    length = min(1024 * 1024, entry.size - i)
                    if _read(stream, previous.offset + i, length) != _read(
                        stream, entry.offset + i, length
                    ):
                        raise ArchiveError(f"Ambiguous archive member {entry.name!r}")
            continue
        table[key] = entry
    return table


def _lookup(table: dict[str, _Entry], name: str) -> _Entry:
    try:
        return table[_name(name).casefold()]
    except KeyError:
        raise ArchiveError(f"Member {name!r} not found in archive") from None


class Library:
    """Read multiple members through one file handle using open_archive()."""

    def __init__(self, stream: BinaryIO, path: Path, level: str | None = None) -> None:
        self._stream = stream
        self.dark_forces = (
            path.suffix.lower() == ".gob" and _read(stream, 0, 4) == b"GOB\n"
        )
        self._levels: dict[str, dict[str, _Entry]] = {}
        self._level: _Entry | None = None
        size = stream.seek(0, os.SEEK_END)
        if path.suffix.lower() == ".cnd":
            if level is not None:
                raise ArchiveError("Only a GOB/GOO can contain a CND level")
            self._level = _Entry(path.name, 0, size)
        else:
            decoder = _lab if path.suffix.lower() == ".lab" else _gob
            self._entries = _index(decoder(stream, size), stream)
            if level is not None:
                self._level = _lookup(self._entries, level)
        if self._level is not None:
            self._entries = self._inside(self._level)

    def _inside(self, level: _Entry) -> dict[str, _Entry]:
        if not level.name.lower().endswith(".cnd") or level.layout:
            raise ArchiveError(f"Expected a CND level, got {level.name!r}")
        if level.name not in self._levels:
            self._levels[level.name] = _index(_cnd(self._stream, level), self._stream)
        return self._levels[level.name]

    def names(self, *, all_files: bool = False) -> list[str]:
        """List MAT/CMP assets, including embedded CND assets, in original order."""
        result = []
        for entry in self._entries.values():
            name = entry.name
            if (
                all_files
                or name.lower().endswith((".mat", ".cmp"))
                or entry.layout
                or (self.dark_forces and name.lower().endswith((".bm", ".pal")))
            ):
                result.append(name)
            if name.lower().endswith(".cnd") and not entry.layout:
                result.extend(
                    f"{name}::{mat.name}" for mat in self._inside(entry).values()
                )
            if len(result) > _MAX_ENTRIES:
                raise ArchiveError("Expanded archive contains too many entries")
        return result

    def read(self, name: str) -> bytes:
        first, sep, last = name.partition("::")
        entry = _lookup(self._entries, first)
        if sep:
            entry = _lookup(self._inside(entry), last)
        if entry.layout:
            return _material(self._stream, entry)
        return _read(self._stream, entry.offset, entry.size)


@contextmanager
def open_archive(path: str | Path) -> Iterator[Library]:
    """Open a GOB, GOO, LAB, loose CND, or GOB::level.cnd for repeated reads."""
    base, sep, level = str(path).partition("::")
    source = Path(base)
    with source.open("rb") as stream:
        yield Library(stream, source, level if sep else None)


def list_members(path: str | Path, *, all_files: bool = False) -> list[str]:
    with open_archive(path) as library:
        return library.names(all_files=all_files)


def read_bytes(ref: str | Path) -> bytes:
    """Read a loose file or a material, palette or other member by reference."""
    path, sep, name = str(ref).partition("::")
    if not sep:
        with Path(path).open("rb") as stream:
            return _read(stream, 0, os.fstat(stream.fileno()).st_size)
    with open_archive(path) as library:
        return library.read(name)


@contextmanager
def _output(
    path: Path, overwrite: bool, source: str | Path | None = None
) -> Iterator[BinaryIO]:
    if "::" in str(path):
        raise ArchiveError("Output must be a loose file")
    if path.exists():
        if source and path.samefile(str(source).partition("::")[0]):
            raise ArchiveError("The original archive cannot be the output")
        if not overwrite:
            raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".prism-", delete=False
    ) as stream:
        temp = Path(stream.name)
        try:
            yield stream
            stream.close()
            if overwrite:
                os.replace(temp, path)
            elif os.name == "nt":
                os.rename(
                    temp, path
                )  # On Windows this refuses to replace an existing file.
            else:
                os.link(temp, path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def extract(
    ref: str | Path, destination: str | Path, *, overwrite: bool = False
) -> Path:
    """Extract one member to an explicit file path, never to a member-supplied path."""
    if "::" not in str(ref):
        raise ArchiveError("Expected a path::member reference")
    path = Path(destination)
    data = read_bytes(ref)
    with _output(path, overwrite, ref) as output:
        output.write(data)
    return path


def write_archive(
    path: str | Path, members: Mapping[str, bytes], *, overwrite: bool = False
) -> Path:
    """Create a deterministic v20 GOB/GOO with a front directory in supplied order."""
    path = Path(path)
    if path.suffix.lower() not in (".gob", ".goo"):
        raise ArchiveError("Output must end in .gob or .goo")
    if not 1 <= len(members) <= _MAX_ENTRIES:
        raise ArchiveError("Supply one to 100,000 members")
    cursor = 16 + len(members) * _GOB_ENTRY.size
    directory = bytearray(struct.pack("<4sIII", b"GOB ", 20, 12, len(members)))
    seen = set()
    for key, payload in members.items():
        name = _name(key)
        if name.casefold() in seen:
            raise ArchiveError(f"Duplicate member {name!r}")
        seen.add(name.casefold())
        if not name.isascii() or len(name) > 127:
            raise ArchiveError("GOB names require 1 to 127 ASCII characters")
        if not isinstance(payload, bytes):
            raise ArchiveError("Each GOB value must be bytes")
        if cursor + len(payload) > 0x7FFF_FFFF:
            raise ArchiveError("Archive exceeds signed 32-bit seek range")
        directory.extend(
            _GOB_ENTRY.pack(
                cursor, len(payload), name.replace("/", "\\").encode("ascii")
            )
        )
        cursor += len(payload)
    with _output(path, overwrite) as output:
        output.write(directory)
        for payload in members.values():
            output.write(payload)
    return path


def replace_cnd(
    ref: str | Path,
    replacements: Mapping[str, bytes],
    destination: str | Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Copy a level with selected same-layout MAT pixels replaced. Never edit in place."""
    from .codec import read_mat

    path = Path(destination)
    if not replacements or path.suffix.lower() != ".cnd":
        raise ArchiveError("Provide replacements and a .cnd destination")
    with open_archive(ref) as library:
        level = library._level
        if level is None:
            raise ArchiveError("Select a loose CND or a GOB::level.cnd")
        changes = {}
        for name, data in replacements.items():
            entry = _lookup(library._entries, name)
            mat = read_mat(data)
            width, height, count, mips = entry.layout[:4]
            if (
                entry.offset in changes
                or mat.version != 50
                or mat.kind != 2
                or tuple(mat.color_info) != entry.layout[4:]
                or len(mat.cels) != count
                or len(mat.textures) != count
                or any(cel.texture != i for i, cel in enumerate(mat.cels))
                or any(
                    (tex.width, tex.height, len(tex.levels)) != (width, height, mips)
                    for tex in mat.textures
                )
            ):
                raise ArchiveError(
                    f"Expected one matching Jones3D MAT layout for {name}"
                )
            pixels = b"".join(plane for tex in mat.textures for plane in tex.levels)
            if len(pixels) != entry.size:
                raise ArchiveError(f"Stored pixel length does not match {name}")
            changes[entry.offset] = pixels
        with _output(path, overwrite, ref) as output:
            cursor = level.offset
            for offset in [*sorted(changes), level.offset + level.size]:
                while cursor < offset:
                    block = _read(
                        library._stream, cursor, min(1024 * 1024, offset - cursor)
                    )
                    output.write(block)
                    cursor += len(block)
                if offset in changes:
                    cursor += output.write(changes[offset])
    return path
