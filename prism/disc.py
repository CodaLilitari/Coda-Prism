"""Read supported game resources straight from a plain ISO 9660 data image."""

from __future__ import annotations

import os
import struct
from pathlib import Path

from .archives import (
    _MAX_ENTRIES,
    ArchiveError,
    Library,
    _Entry,
    _index,
    _lookup,
    _name,
    _read,
)

_BLOCK = 2048
_CONTAINERS = (".gob", ".goo", ".lab", ".cnd")
_ASSETS = (
    ".mat",
    ".cmp",
    ".pal",
    ".bm",
    ".3do",
    ".jkl",
    ".ndy",
    ".spr",
    ".par",
    ".tpl",
    ".ai",
    ".cog",
)


class _Slice:
    """A seekable view whose offsets and short reads stay inside one file."""

    def __init__(self, stream, entry):
        self.stream = stream
        self.entry = entry
        self.pos = 0

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_END:
            offset += self.entry.size
        elif whence == os.SEEK_CUR:
            offset += self.pos
        elif whence != os.SEEK_SET:
            raise ValueError("Invalid seek mode.")
        if not 0 <= offset <= self.entry.size:
            raise ArchiveError("Seek outside the disc member.")
        self.pos = offset
        return self.pos

    def read(self, size=-1):
        left = self.entry.size - self.pos
        take = left if size < 0 else min(size, left)
        data = _read(self.stream, self.entry.offset + self.pos, take)
        self.pos += len(data)
        return data

    def tell(self):
        return self.pos


def _both(data, pos):
    le = struct.unpack_from("<I", data, pos)[0]
    if le != struct.unpack_from(">I", data, pos + 4)[0]:
        raise ArchiveError("Inconsistent ISO extent or byte count.")
    return le


def _record(data, pos):
    length = data[pos]
    if length < 34 or pos + length > len(data) or pos % _BLOCK + length > _BLOCK:
        raise ArchiveError("Invalid ISO directory record.")
    entry = data[pos : pos + length]
    stop = 33 + entry[32]
    if stop > length or stop == 33:
        raise ArchiveError("Invalid ISO filename length.")
    start = (_both(entry, 2) + entry[1]) * _BLOCK
    return (
        pos + length,
        entry[33:stop],
        start,
        _both(entry, 10),
        entry[25],
        entry[26:28],
    )


def _resources(stream, size):
    for sector in range(16, 64):
        header = _read(stream, sector * _BLOCK, _BLOCK)
        if header[1:7] != b"CD001\x01" or header[0] == 255:
            raise ArchiveError(
                "Expected a plain ISO 9660 data image with 2048-byte sectors."
            )
        if header[0] == 1:
            break
    else:
        raise ArchiveError("Missing ISO primary volume descriptor.")
    if header[128:132] != b"\x00\x08\x08\x00":
        raise ArchiveError("Only ISO 9660 images with 2048-byte blocks are supported.")
    _, _, root, n, flags, _ = _record(header, 156)
    if not flags & 2:
        raise ArchiveError("Invalid ISO root directory.")
    pending = [("", root, n)]
    visited = set()
    budget = 64 * 1024 * 1024
    count = 0
    while pending:
        base, start, length = pending.pop()
        if start in visited:
            raise ArchiveError("Repeated ISO directory extent.")
        visited.add(start)
        budget -= length
        if (
            budget < 0
            or length > 8 * 1024 * 1024
            or len(visited) > 4096
            or start + length > size
        ):
            raise ArchiveError("ISO directory exceeds its bounds.")
        data = _read(stream, start, length)
        cursor = 0
        while cursor < len(data):
            if data[cursor] == 0:
                cursor = (cursor // _BLOCK + 1) * _BLOCK
                continue
            cursor, name, offset, extent, flags, interleave = _record(data, cursor)
            if name in (b"\0", b"\1"):
                continue
            count += 1
            if count > _MAX_ENTRIES:
                raise ArchiveError("Too many ISO directory entries.")
            leaf = name.split(b";", 1)[0].decode("latin-1").removesuffix(".")
            directory = bool(flags & 2)
            if not directory and not leaf.lower().endswith(_CONTAINERS + _ASSETS):
                continue
            if flags & 0x80 or interleave != b"\0\0":
                raise ArchiveError(
                    "Multi-extent and interleaved ISO resources are unsupported."
                )
            if "/" in leaf or "\\" in leaf:
                raise ArchiveError("Invalid ISO path component.")
            key = _name(base + leaf)
            if offset + extent > size:
                raise ArchiveError(f"ISO resource {key} exceeds the image size.")
            if directory:
                pending.append((key + "/", offset, extent))
            else:
                yield _Entry(key, offset, extent)


class Disc(Library):
    """Resource-only view. Do not list or extract installers, movies or audio."""

    def __init__(self, stream):
        self._stream = stream
        self._size = stream.seek(0, os.SEEK_END)
        self._entries = _index(_resources(stream, self._size), stream)
        self._level = None
        self.dark_forces = False
        self._children = {}

    def containers(self):
        return [
            e.name
            for e in self._entries.values()
            if e.name.lower().endswith(_CONTAINERS)
        ]

    def select(self, ref):
        parent, sep, inner = ref.partition("::")
        entry = _lookup(self._entries, parent)
        if not entry.name.lower().endswith(_CONTAINERS):
            raise ArchiveError("Select a GOB, GOO, LAB or CND on the disc.")
        key = entry.name, inner.casefold()
        if key not in self._children:
            self._children[key] = Library(
                _Slice(self._stream, entry), Path(entry.name), inner if sep else None
            )
        return self._children[key]

    def names(self, *, all_files=False):
        names = []
        for entry in self._entries.values():
            name = entry.name
            if all_files or name.lower().endswith((".mat", ".cmp", ".bm", ".pal")):
                names.append(name)
            if name.lower().endswith(_CONTAINERS):
                child = self.select(name)
                names.extend(
                    name + "::" + member for member in child.names(all_files=all_files)
                )
            if len(names) > _MAX_ENTRIES:
                raise ArchiveError("Expanded ISO contains too many entries.")
        return names

    def entry(self, name):
        parent, sep, inner = name.partition("::")
        return (
            self.select(parent).entry(inner) if sep else _lookup(self._entries, parent)
        )

    def read(self, name):
        parent, sep, inner = name.partition("::")
        if sep:
            return self.select(parent).read(inner)
        entry = _lookup(self._entries, parent)
        return _read(self._stream, entry.offset, entry.size)
