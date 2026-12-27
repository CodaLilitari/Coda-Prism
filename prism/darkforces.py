"""Read Dark Forces BM textures and palette exchange files.

Keep the original palette indices until display or an explicit conversion.
The game stores a column at a time, starting at the lower left.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from . import codec

BM = b"BM \x1e"
PALETTES = (".pal", ".vga", ".act", ".gpl", ".cmp")


def exchange_palette(data: bytes, source) -> codec.Palette:
    """Identify by header, then by file extension for unlabelled triplets."""
    suffix = Path(str(source).split("::")[-1]).suffix.lower()
    if data.startswith(b"CMP "):
        return codec.read_cmp(data)
    if suffix == ".cmp" and len(data) == 8320:
        return df_colormap(data, source)
    if len(data) > 1024**2:
        raise ValueError("Expected a palette of at most 1 MiB")
    if data.startswith(b"JASC-PAL"):
        lines = data.decode("ascii").splitlines()
        if lines[1:3] != ["0100", "256"]:
            raise ValueError("Expected JASC-PAL 0100 with 256 entries")
        rows = [line.split() for line in lines[3:] if line.strip()]
    elif data.startswith(b"GIMP Palette"):
        rows = []
        for line in data.decode("utf8").splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith(("#", "Name:", "Columns:")):
                continue
            rows.append(line.split()[:3])
    elif suffix == ".act":
        if len(data) not in (768, 772) or (
            len(data) == 772 and struct.unpack_from(">H", data, 768)[0] not in (0, 256)
        ):
            raise ValueError("Expected a 256-entry Photoshop ACT")
        rows = np.frombuffer(data[:768], np.uint8).reshape(256, 3)
    elif suffix in (".vga", ".pal") and len(data) == 768:
        values = np.frombuffer(data, np.uint8)
        if values.max() > 63:
            raise ValueError(
                "A Dark Forces palette uses six bits per channel. Use .act for raw 8-bit RGB."
            )
        rows = ((values << 2) | (values >> 4)).reshape(256, 3)
    else:
        raise ValueError("Expected a CMP, JASC-PAL, VGA palette, GIMP GPL or ACT")
    if len(rows) != 256 or any(len(c) != 3 for c in rows):
        raise ValueError("Expected 256 RGB triplets")
    return codec.Palette(tuple(tuple(map(int, row)) for row in rows))


def _pixels(data, w, h, mode, size):
    if not mode:
        if len(data) < w * h:
            raise ValueError("Truncated BM pixels")
        return data[: w * h]
    if not 0 < size <= len(data) - 4 * w:
        raise ValueError("Truncated BM column table")
    offsets = struct.unpack_from(f"<{w}I", data, size)
    if max(offsets) >= size:
        raise ValueError("BM column starts outside its data")
    unique = sorted(set(offsets))
    limits = dict(zip(unique, unique[1:] + [size]))
    pixels = bytearray()
    for cursor in offsets:
        stop = limits[cursor]
        remaining = h
        while remaining:
            if cursor >= stop:
                raise ValueError("Truncated BM column")
            tag = data[cursor]
            cursor += 1
            count = tag if tag <= 128 else tag - 128
            if not 1 <= count <= remaining:
                raise ValueError("Invalid BM run length")
            take = count if tag <= 128 else int(mode == 1)
            if cursor + take > stop:
                raise ValueError("BM run extends beyond the column")
            if tag <= 128:
                pixels.extend(data[cursor : cursor + take])
            else:
                pixels.extend(bytes([data[cursor] if mode == 1 else 0]) * count)
            cursor += take
            remaining -= count
    return pixels


def read_bm(data: bytes):
    """Return an indexed working material plus BM metadata, never a synthetic BM round trip."""
    if len(data) < 32 or data[:4] != BM:
        raise ValueError("Expected a Dark Forces BM header")
    w, h, u, count, flags, _, mode, size = struct.unpack_from("<HHhhBBHI", data, 4)
    if mode not in (0, 1, 2):
        raise ValueError("Unknown BM compression")
    multi = w == 1 and h != 1
    fps = None
    if multi:
        if (
            u != -2
            or mode
            or not 1 <= count <= 256
            or len(data) < 34 + count * 4
            or data[33] != 2
        ):
            raise ValueError("Invalid BM switch or animation table")
        fps = data[32]
        offsets = [34 + offset for offset in struct.unpack_from(f"<{count}I", data, 34)]
        if min(offsets) < 34 + count * 4 or max(offsets) > len(data) - 28:
            raise ValueError("BM animation offset outside file")
        unique = sorted(set(offsets))
        limits = dict(zip(unique, unique[1:] + [len(data)]))
    else:
        offsets = [0]
        limits = {0: len(data)}
    textures = []
    total = 0
    for pos in offsets:
        if multi:
            if limits[pos] < pos + 28:
                raise ValueError("Overlapping BM frame headers")
            w, h, size, flags, mode = struct.unpack_from("<HH4xI12xBxH", data, pos)
            if mode not in (0, 1, 2):
                raise ValueError("Unknown BM frame compression")
        start = pos + (28 if multi else 32)
        total += w * h
        if not w or not h or w > 32767 or h > 32767 or total > codec.MAX_PIXELS:
            raise ValueError("BM texture dimensions outside the pixel budget")
        pixels = _pixels(memoryview(data)[start : limits[pos]], w, h, mode, size)
        raster = np.frombuffer(pixels, np.uint8).reshape(w, h).T[::-1].tobytes()
        textures.append(codec.Texture(w, h, (raster,), bool(flags & 8)))
    mat = codec.Material(
        50,
        2,
        codec.solid_mat([0]).color_info,
        tuple(codec.Cel(i) for i in range(len(textures))),
        tuple(textures),
    )
    mat.validate()
    return mat, {
        "container": "Dark Forces BM",
        "fps": fps,
        "switch": fps == 0,
        "compression": ("multiple" if multi else ("raw", "rle", "rle0")[mode]),
        "cels": len(textures),
        "palette_required": True,
        "frames": [
            {"width": t.width, "height": t.height, "transparent": t.transparent}
            for t in textures
        ],
    }


def df_colormap(data, source):
    """A DF CMP stores light indices, not colors. Pair with a same-stem PAL."""
    if len(data) != 8320:
        raise ValueError("Expected a Dark Forces CMP with 32 shade rows")
    from . import archives

    base, sep, member = str(source).partition("::")
    candidates = []
    name = Path(member if sep else base).stem
    if sep:
        candidate = str(Path(member).with_suffix(".PAL")).replace("\\", "/")
        candidates.append(base + "::" + candidate)
        for p in ("DARK.GOB", "dark.gob"):
            lib = Path(base).with_name(p)
            if lib.is_file() and str(lib) != base:
                candidates.append(str(lib) + "::" + name + ".PAL")
    else:
        candidates = [str(Path(base).with_suffix(ext)) for ext in (".PAL", ".pal")]
    for ref in candidates:
        try:
            raw = archives.read_bytes(ref)
        except (OSError, archives.ArchiveError):
            continue
        pal = exchange_palette(raw, ref)
        lights = b"".join(data[i : i + 256] * 2 for i in range(0, 8192, 256))
        return codec.Palette(pal.colors, lights)
    raise ValueError(
        f"Dark Forces CMP requires the matching {name}.PAL in this folder or DARK.GOB."
    )


def bm_import(
    source: str, output: str, profile: str = "jk", dry_run: bool = False
) -> dict:
    """Keep BM indices and switch/animation cels exactly. Choose a PAL or remap before use in JK."""
    from . import archives
    from .core import check, digest, save_bytes

    if not output.lower().endswith(".mat"):
        raise ValueError("Choose a new .mat destination")
    mat, info = read_bm(archives.read_bytes(source))
    raw = mat.to_bytes()
    verdict = check(mat, profile)
    info.update(
        check=verdict,
        sha256=digest(raw),
        dry_run=dry_run,
        note="The MAT retains indices. Supply the same colors in a CMP or remap explicitly. Animation timing is external to MAT.",
    )
    if not dry_run:
        if not verdict["ok"]:
            raise ValueError("; ".join(verdict["errors"]))
        info.update(save_bytes(output, raw))
    return info
