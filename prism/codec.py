"""Lossless Sith MAT / CMP documents and an image encoder.

All decoded images start in the upper left. No row padding is stored. Keep
cel records separate from pixel storage: animation can reuse textures and
some cels are simply indices. Unknown fields remain unsigned words so even
uninitialized floats in original assets survive an open/save cycle.
"""

from __future__ import annotations

import io
import operator
import struct
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

Source = str | Path | bytes | bytearray | memoryview
MAX_BYTES = 512 * 1024 * 1024
MAX_PIXELS = 8192**2
MAX_RECORDS = 65536
_HEADER = struct.Struct("<4s18I")
_BASE = struct.Struct("<6I")
_EXT = struct.Struct("<4I")
_ONE = 0x3F800000


def _layout(bpp, widths, shifts, *, mode=None):
    r, g, b, a = widths
    x, y, z, w = shifts
    return (
        mode if mode is not None else (2 if a else 1),
        bpp,
        r,
        g,
        b,
        x,
        y,
        z,
        8 - r,
        8 - g,
        8 - b,
        a,
        w,
        8 - a if a else 0,
    )


_FORMATS = {
    "indexed": (0, 8) + (0,) * 12,
    "rgb565": _layout(16, (5, 6, 5, 0), (11, 5, 0, 0)),
    "rgb555": _layout(16, (5, 5, 5, 0), (10, 5, 0, 0)),
    "rgba1555": _layout(16, (5, 5, 5, 1), (10, 5, 0, 15), mode=1),
    "rgba4444": _layout(16, (4, 4, 4, 4), (8, 4, 0, 12)),
    "abgr1555": _layout(16, (5, 5, 5, 1), (0, 5, 10, 15)),
    "abgr4444": _layout(16, (4, 4, 4, 4), (0, 4, 8, 12)),
    "rgba4444low": _layout(16, (4, 4, 4, 4), (12, 8, 4, 0)),
    "rgba5551": _layout(16, (5, 5, 5, 1), (11, 6, 1, 0)),
    "rgb24": _layout(24, (8, 8, 8, 0), (16, 8, 0, 0)),
    "rgba32low": _layout(32, (8, 8, 8, 8), (24, 16, 8, 0)),
    "rgba32": _layout(32, (8, 8, 8, 8), (16, 8, 0, 24)),
}
FORMATS = tuple(_FORMATS)


def _integer(value, name, minimum, maximum):
    try:
        n = operator.index(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not minimum <= n <= maximum:
        raise ValueError(f"{name} must be in {minimum}..{maximum}, got {n}")
    return n


def _read(src: Source, limit=MAX_BYTES) -> bytes:
    if isinstance(src, (bytes, bytearray, memoryview)):
        if memoryview(src).nbytes <= limit:
            return bytes(src)
    else:
        path = Path(src)
        size = path.stat().st_size
        if size <= limit:
            with path.open("rb") as f:
                data = f.read(size + 1)
            if len(data) == size:
                return data
            raise ValueError("File size changed during read")
    raise ValueError(f"File exceeds {limit} bytes")


@dataclass(frozen=True)
class Palette:
    """256 RGB triples, plus optional native CMP light and blend tables."""

    colors: tuple[tuple[int, int, int], ...]
    lights: bytes | None = field(default=None, repr=False)
    version: int | None = None
    header: bytes = field(default=b"", repr=False)
    tail: bytes = field(default=b"", repr=False)

    def __post_init__(self):
        rgb = np.asarray(self.colors)
        if (
            rgb.shape != (256, 3)
            or rgb.dtype.kind not in "ui"
            or rgb.min() < 0
            or rgb.max() > 255
        ):
            raise ValueError("Palette must have 256 RGB byte triples")
        object.__setattr__(self, "colors", tuple(map(tuple, rgb.tolist())))
        if self.lights is not None:
            if len(self.lights) != 16384:
                raise ValueError("Expected 64 light rows of 256 palette indices")
            object.__setattr__(self, "lights", bytes(self.lights))

    @property
    def fullbright(self) -> tuple[int, ...]:
        if self.lights is None:
            return ()
        rows = np.frombuffer(self.lights, np.uint8).reshape(64, 256)
        return tuple(np.flatnonzero((rows == rows[0]).all(axis=0)).tolist())

    @property
    def blend(self) -> bytes | None:
        if (
            self.version == 30
            and len(self.tail) >= 65536
            and self.header
            and struct.unpack_from("<I", self.header, 8)[0] & 1
        ):
            return self.tail[:65536]
        return None

    def rgb_bytes(self) -> bytes:
        return np.asarray(self.colors, np.uint8).tobytes()

    def to_bytes(self) -> bytes:
        """Serialize a CMP without inventing a missing light or blend table."""
        if not self.header and self.lights is None:
            raise ValueError(
                "A standalone RGB palette has no CMP header or light table"
            )
        head = self.header or struct.pack("<4sII3f40x", b"CMP ", 30, 0, 1.0, 1.0, 1.0)
        return head + self.rgb_bytes() + (self.lights or b"") + self.tail

    def lit(self, level: int | None = 63) -> tuple[tuple[int, int, int], ...]:
        if level is None:
            return self.colors
        level = _integer(level, "Light level", 0, 63)
        if self.lights is None:
            if level != 63:
                raise ValueError(
                    "Light preview requires a CMP with its full light table"
                )
            return self.colors
        return tuple(
            self.colors[n] for n in self.lights[level * 256 : (level + 1) * 256]
        )


def _palette(data):
    return tuple(struct.iter_unpack("3B", data))


def read_cmp(src: Source) -> Palette:
    data = _read(src, 4 * 1024 * 1024)
    if len(data) < 832 or data[:4] != b"CMP ":
        raise ValueError("Missing CMP signature, header or palette")
    (version,) = struct.unpack_from("<I", data, 4)
    if version not in (20, 30):
        raise ValueError(f"Unsupported CMP version {version}")
    # Grim CMPs have a different tail. Never infer JK light levels from it.
    stop = 832 + 16384 if version == 30 and len(data) >= 832 + 16384 else 832
    return Palette(
        _palette(data[64:832]), data[832:stop] or None, version, data[:64], data[stop:]
    )


@dataclass(frozen=True)
class Cel:
    texture: int | None = None
    color: int = 0
    flags: int | None = None
    scales: tuple[int, ...] = (_ONE,) * 4
    extra: tuple[int, ...] = (0, 0, 0)

    @property
    def tag(self):
        return (
            (8 if self.texture is not None else 0) if self.flags is None else self.flags
        )


def _dimensions(width, height):
    _integer(width, "Width", 1, 65536)
    _integer(height, "Height", 1, 65536)
    if width * height > MAX_PIXELS:
        raise ValueError(f"Texture exceeds {MAX_PIXELS} pixels")


def bmp_bytes(image: Image.Image) -> bytes:
    """Write a Windows V4 BMP with explicit BGRA bit masks and sRGB color space.

    A 40-byte BI_RGB DIB has no alpha mask. Writing alpha into its reserved
    byte would silently lose transparency in many readers, including Pillow.
    """
    width, height = image.size
    _dimensions(width, height)
    pixels = image.convert("RGBA").tobytes("raw", "BGRA", 0, -1)
    offset = 14 + 108
    file_header = struct.pack("<2sI4xI", b"BM", offset + len(pixels), offset)
    dib = struct.pack(
        "<IiiHHIIiiII", 108, width, height, 1, 32, 3, len(pixels), 3780, 3780, 0, 0
    )
    masks = struct.pack("<5I48x", 0xFF0000, 0xFF00, 0xFF, 0xFF000000, 0x73524742)
    return file_header + dib + masks + pixels


def bmp_image(data: Source, use_reserved: bool = False) -> Image.Image:
    """Decode BMP to RGBA. Treat the legacy BI_RGB high byte as alpha only on request."""
    raw = _read(data)
    if len(raw) < 26 or raw[:2] != b"BM":
        raise ValueError("Invalid BMP header")
    if len(raw) >= 54 and struct.unpack_from("<H", raw, 28)[0] == 16:
        offset, dib, width, height, planes, bits, compression = struct.unpack_from(
            "<IIiiHHI", raw, 10
        )
        rows = abs(height)
        _dimensions(width, rows)
        stride = (2 * width + 3) & ~3
        if (
            dib < 40
            or offset < 14 + dib
            or offset + rows * stride > len(raw)
            or planes != 1
        ):
            raise ValueError("Invalid 16-bit BMP header")
        info = _FORMATS["rgba1555" if use_reserved else "rgb555"]
        if compression in (3, 6):
            if offset < 66:
                raise ValueError("Missing BMP bit masks")
            masks = struct.unpack_from("<III", raw, 54)
            alpha = (
                struct.unpack_from("<I", raw, 66)[0]
                if offset >= 70 and (dib >= 56 or compression == 6)
                else 0
            )
            matches = [
                fmt
                for fmt in _FORMATS.values()
                if fmt[1] == 16
                and tuple(((1 << n) - 1) << s for n, s in _channels(fmt)[:3]) == masks
            ]
            matches = [
                fmt
                for fmt in matches
                if not alpha or ((1 << fmt[11]) - 1) << fmt[12] == alpha
            ]
            if not matches:
                raise ValueError("Unsupported 16-bit BMP masks")
            info = matches[-1 if use_reserved else 0]
        elif compression != 0:
            raise ValueError("Unsupported 16-bit BMP compression")
        grid = np.frombuffer(raw, np.uint8, rows * stride, offset).reshape(
            rows, stride
        )[:, : width * 2]
        return _unpack(
            (grid[::-1] if height > 0 else grid).tobytes(), (width, rows), info, None
        )
    if use_reserved and len(raw) >= 54:
        offset, dib, width, height, planes, bits, compression = struct.unpack_from(
            "<IIiiHHI", raw, 10
        )
        if (dib, planes, bits, compression) == (40, 1, 32, 0):
            _dimensions(width, abs(height))
            end = offset + 4 * width * abs(height)
            if offset < 54 or end > len(raw):
                raise ValueError("Invalid legacy BMP pixel range")
            direction = -1 if height > 0 else 1
            return Image.frombytes(
                "RGBA",
                (width, abs(height)),
                raw[offset:end],
                "raw",
                "BGRA",
                0,
                direction,
            )
    with Image.open(io.BytesIO(raw), formats=("BMP",)) as source:
        _dimensions(*source.size)
        return source.convert("RGBA")


@dataclass(frozen=True)
class Texture:
    width: int
    height: int
    levels: tuple[bytes, ...] = field(repr=False)
    transparent: bool = False
    key: int = 0
    extra_flags: int = 0
    reserved: int = 0

    def size(self, mip=0) -> tuple[int, int]:
        mip = _integer(mip, "Mip", 0, len(self.levels) - 1)
        return max(1, self.width >> mip), max(1, self.height >> mip)


def _channels(info):
    return tuple(zip((*info[2:5], info[11]), (*info[5:8], info[12])))


def _resolve(info, keyed=False):
    if len(info) != 14 or info[0] not in (0, 1, 2) or info[1] not in (8, 16, 24, 32):
        raise ValueError("Unsupported MAT color descriptor")
    bpp = info[1]
    if bpp == 8:
        # Original indexed MATs often contain unrelated memory in the unused words.
        return _FORMATS["indexed"]
    if bpp == 16 and not any(info[2:5]):
        return _FORMATS["rgba1555" if keyed else "rgb565"]
    used = 0
    for i, (bits, shift) in enumerate(_channels(info)):
        if i == 3 and not bits:
            break
        if not 1 <= bits <= 8 or not 0 <= shift <= bpp - bits:
            raise ValueError(f"Invalid MAT channel {i} at {bpp} bpp")
        mask = ((1 << bits) - 1) << shift
        if mask & used:
            raise ValueError("Overlapping MAT color channels")
        used |= mask
    return info


def _unpack(data, size, info, key):
    bpp = info[1]
    if bpp == 24:
        pixels = np.frombuffer(data, np.uint8).reshape(-1, 3)
        # Add a zero byte to each little-endian 24-bit word.
        words = np.zeros(len(pixels), "<u4")
        words.view(np.uint8).reshape(-1, 4)[:, :3] = pixels
    else:
        words = np.frombuffer(data, f"<u{bpp // 8}")
    rgba = np.empty((len(words), 4), np.uint8)
    for channel, (bits, shift) in enumerate(_channels(info)):
        if bits:
            maximum = (1 << bits) - 1
            channel_data = (words >> shift) & maximum
            rgba[:, channel] = (channel_data * 255 + maximum // 2) // maximum
        else:
            rgba[:, channel] = 255
    if key is not None and not info[11]:
        rgba[words == key, 3] = 0
    return Image.fromarray(rgba.reshape(size[1], size[0], 4))


@dataclass(frozen=True)
class Material:
    version: int
    kind: int
    color_info: tuple[int, ...]
    cels: tuple[Cel, ...]
    textures: tuple[Texture, ...]
    palette: Palette | None = None
    tail: bytes = field(default=b"", repr=False)
    legacy_prefix: bytes = field(default=b"", repr=False)

    @property
    def bpp(self):
        return self.color_info[1]

    @property
    def format(self):
        info = _resolve(
            self.color_info, bool(self.textures and self.textures[0].transparent)
        )
        if info[1] == 8:
            return "indexed"
        for name, descriptor in _FORMATS.items():
            if info[1] == descriptor[1] and _channels(info) == _channels(descriptor):
                return name
        return f"custom{self.bpp}"

    def validate(self):
        if self.version == 10:
            _validate_legacy(self)
            return
        if self.version != 50 or self.kind not in (0, 1, 2, 3) or self.legacy_prefix:
            raise ValueError("Expected MAT version 50 and type 0, 1, 2 or 3")
        _resolve(self.color_info)
        count = len(self.textures)
        _integer(len(self.cels), "Cel count", 1, MAX_RECORDS)
        _integer(count, "Texture count", 0, MAX_RECORDS)
        if bool(count) != bool(self.kind & 2):
            raise ValueError("MAT type and texture count disagree")
        if self.palette and not self.kind & 1:
            raise ValueError("MAT type does not allow embedded palette")
        if self.kind == 1 and not self.palette:
            raise ValueError("Missing embedded palette for MAT type 1")
        for i, cel in enumerate(self.cels):
            if cel.texture is None:
                _integer(cel.color, f"Color for cel {i}", 0, 255)
            else:
                _integer(cel.texture, f"Texture for cel {i}", 0, count - 1)
            compact = self.kind == 3 and i == 0 and cel.tag == 0 and cel.texture == 0
            if not compact and bool(cel.tag & 8) != (cel.texture is not None):
                raise ValueError(f"Cel {i} flags disagree with its texture binding")
        for i, tex in enumerate(self.textures):
            _dimensions(tex.width, tex.height)
            _integer(
                len(tex.levels), "Mip count", 1, max(tex.width, tex.height).bit_length()
            )
            if tex.transparent:
                _integer(tex.key, f"Color key for texture {i}", 0, (1 << self.bpp) - 1)
            for m, data in enumerate(tex.levels):
                w, h = tex.size(m)
                if len(data) != w * h * (self.bpp // 8):
                    raise ValueError(
                        f"Texture {i} mip {m} size disagrees with {w}x{h}x{self.bpp}"
                    )

    def info(self) -> dict:
        return {
            "version": self.version,
            "kind": self.kind,
            "format": self.format,
            "bpp": self.bpp,
            "color_info": list(self.color_info),
            "embedded_palette": self.palette is not None,
            "layout": "legacy-v10-single-indexed" if self.version == 10 else "v50",
            "trailing_bytes": len(self.tail),
            "cel_count": len(self.cels),
            "texture_count": len(self.textures),
            "cels": [
                {"texture": c.texture, "color": c.color, "flags": c.tag}
                for c in self.cels
            ],
            "textures": [
                {
                    "width": t.width,
                    "height": t.height,
                    "mips": len(t.levels),
                    "transparent": t.transparent,
                    "flags": t.extra_flags | int(t.transparent),
                    "emissive_mask": bool(t.extra_flags & 2),
                    "key": t.key,
                    "levels": [
                        {
                            "width": t.size(m)[0],
                            "height": t.size(m)[1],
                            "bytes": len(level),
                        }
                        for m, level in enumerate(t.levels)
                    ],
                }
                for t in self.textures
            ],
            "palette_required": self.bpp == 8 and not self.palette,
        }

    def indexed_image(self, cel=0, mip=0, palette=None, light=63) -> Image.Image:
        """Return mode P retaining original index values. A missing CMP shows indices in gray."""
        entry = self.cels[_integer(cel, "Cel", 0, len(self.cels) - 1)]
        pal = palette or self.palette
        if pal is None:
            if light not in (None, 63):
                raise ValueError(
                    "Light preview requires a CMP with its full light table"
                )
            rgb = bytes(n for n in range(256) for _ in range(3))
        else:
            rgb = np.asarray(pal.lit(light), np.uint8).tobytes()
        if entry.texture is None:
            _integer(mip, "Mip for a solid cel", 0, 0)
            image = Image.new("P", (32, 32), entry.color)
        else:
            if self.bpp != 8:
                raise ValueError("This texture does not store palette indices")
            t = self.textures[entry.texture]
            image = Image.frombytes("P", t.size(mip), t.levels[mip])
            if t.transparent:
                image.info["transparency"] = t.key
        image.putpalette(rgb)
        return image

    def image(self, cel=0, mip=0, palette=None, light=63) -> Image.Image:
        """Return a PIL RGBA preview. Use light=None for raw, unlit RGB triples."""
        entry = self.cels[_integer(cel, "Cel", 0, len(self.cels) - 1)]
        if entry.texture is None or self.bpp == 8:
            return self.indexed_image(cel, mip, palette, light).convert("RGBA")
        tex = self.textures[entry.texture]
        size = tex.size(mip)
        return _unpack(
            tex.levels[mip],
            size,
            _resolve(self.color_info, tex.transparent),
            tex.key if tex.transparent else None,
        )

    def to_bytes(self) -> bytes:
        self.validate()
        if self.version == 10:
            return (
                self.legacy_prefix
                + self.textures[0].levels[0]
                + self.palette.rgb_bytes()
            )
        try:
            parts = [
                _HEADER.pack(
                    b"MAT ",
                    self.version,
                    self.kind,
                    len(self.cels),
                    len(self.textures),
                    *self.color_info,
                )
            ]
            for c in self.cels:
                parts.append(_BASE.pack(c.tag, c.color, *c.scales))
                if c.tag & 8:
                    parts.append(_EXT.pack(*c.extra, c.texture))
            for t in self.textures:
                flags = (t.extra_flags & ~1) | int(t.transparent)
                parts.append(
                    _BASE.pack(
                        t.width, t.height, flags, t.reserved, t.key, len(t.levels)
                    )
                )
                parts.extend(t.levels)
        except struct.error as exc:
            raise ValueError(f"Invalid MAT record: {exc}") from exc
        if self.palette:
            parts.append(self.palette.rgb_bytes())
        parts.append(self.tail)
        if sum(map(len, parts)) > MAX_BYTES:
            raise ValueError(f"MAT exceeds {MAX_BYTES} bytes")
        return b"".join(parts)


def _legacy_dimensions(prefix: bytes) -> tuple[int, int]:
    """Only the v10 shape observed in the MotS resource 01narsky.mat.

    The v50 ColorInfo and 24-byte texture header do not apply to this layout.
    Preserve unknown bytes, without interpreting them as channel widths.
    """
    if (
        len(prefix) != 132
        or struct.unpack_from("<4s4I", prefix) != (b"MAT ", 10, 3, 1, 1)
        or struct.unpack_from("<I", prefix, 68)[0] != 8
    ):
        raise ValueError("Unsupported legacy MAT v10 layout")
    width, height, flags, levels = struct.unpack_from("<4I", prefix, 116)
    _dimensions(width, height)
    if flags != 0 or levels != 1:
        raise ValueError("Only single-plane opaque v10 textures are understood")
    return width, height


def _validate_legacy(doc: Material):
    width, height = _legacy_dimensions(doc.legacy_prefix)
    if (
        doc.kind != 3
        or doc.color_info != _FORMATS["indexed"]
        or doc.tail
        or not doc.palette
        or doc.cels != (Cel(texture=0),)
        or len(doc.textures) != 1
    ):
        raise ValueError("Re-encode legacy MAT to v50 before changing its structure")
    tex = doc.textures[0]
    if (
        len(tex.levels) != 1
        or len(tex.levels[0]) != width * height
        or tex != Texture(width, height, tex.levels)
    ):
        raise ValueError(
            "Re-encode legacy MAT to v50 before changing its texture layout"
        )


def read_mat(src: Source) -> Material:
    data = _read(src)
    pos = 0

    def take(size):
        nonlocal pos
        start = pos
        if start + size > len(data):
            raise ValueError(f"Truncated MAT at byte {start}, expected {size} bytes")
        pos += size
        return data[start:pos]

    magic, version, kind, nc, nt, *info = _HEADER.unpack(take(_HEADER.size))
    if magic == b"MAT " and version == 10:
        prefix = data[:132]
        w, h = _legacy_dimensions(prefix)
        if len(data) != 132 + w * h + 768:
            raise ValueError("Invalid legacy MAT pixel or palette length")
        return Material(
            10,
            3,
            _FORMATS["indexed"],
            (Cel(texture=0),),
            (Texture(w, h, (data[132:-768],)),),
            Palette(_palette(data[-768:])),
            legacy_prefix=prefix,
        )
    if magic != b"MAT " or version != 50 or kind not in (0, 1, 2, 3):
        raise ValueError(f"Invalid MAT signature, version {version} or type {kind}")
    _integer(nc, "Cel count", 1, MAX_RECORDS)
    _integer(nt, "Texture count", 0, MAX_RECORDS)
    _resolve(info)
    if (nt + nc) * _BASE.size > len(data) - pos:
        raise ValueError("Truncated MAT records")
    cels = []
    for i in range(nc):
        tag, color, *scales = _BASE.unpack(take(_BASE.size))
        if tag & 8:
            x, y, z, ref = _EXT.unpack(take(_EXT.size))
            cels.append(Cel(ref, color, tag, tuple(scales), (x, y, z)))
        else:
            # Some Grim textures use a compact first cel with no explicit reference.
            ref = 0 if kind == 3 and i == 0 and tag == 0 and nt else None
            cels.append(Cel(ref, color, tag, tuple(scales)))
    textures = []
    for _ in range(nt):
        w, h, flags, reserved, key, count = _BASE.unpack(take(_BASE.size))
        _dimensions(w, h)
        _integer(count, "Mip count", 1, max(w, h).bit_length())
        levels = tuple(
            take(max(1, w >> m) * max(1, h >> m) * (info[1] // 8)) for m in range(count)
        )
        textures.append(
            Texture(w, h, levels, bool(flags & 1), key, flags & ~1, reserved)
        )
    palette = None
    if kind & 1 and (kind == 1 or pos < len(data)):
        palette = Palette(_palette(take(768)))
    doc = Material(
        version, kind, tuple(info), tuple(cels), tuple(textures), palette, data[pos:]
    )
    doc.validate()
    return doc


def _bayer():
    """Centered ordered thresholds tied to texel coordinates for stable animation."""
    tile = np.zeros((1, 1), dtype=np.int16)
    for _ in range(3):
        tile = np.block([[4 * tile, 4 * tile + 2], [4 * tile + 3, 4 * tile + 1]])
    return 2 * tile + 1


_BAYER = _bayer()


class _Quantizer:
    """Exact nearest palette search in RGB byte space with bounded work buffers.

    Each row of the three lookup tables gives the squared distance from one
    input component to every allowed palette entry. A 4096-color batch uses
    at most 4 MiB for its distance matrix, independent of source resolution.
    """

    def __init__(self, palette, reserved, fullbright, dither):
        self.colors = np.asarray(palette.colors, np.int32)
        available = np.ones(256, bool)
        self.bright = np.zeros(256, bool)
        self.bright[list(palette.fullbright)] = True
        if fullbright != "allow":
            if palette.lights is None:
                raise ValueError("Fullbright selection needs a CMP light table")
            available &= self.bright if fullbright == "only" else ~self.bright
        if reserved is not None:
            available[reserved] = False
        if not available.any():
            raise ValueError(
                "No palette colors remain after reserving transparency and fullbrights"
            )
        self.indices = np.flatnonzero(available).astype(np.uint8)
        self.dither = dither and len(self.indices) > 1
        values = np.arange(256, dtype=np.int32)[:, None]
        self.tables = [
            (values - channel) ** 2 for channel in self.colors[self.indices].T
        ]

    def _choices(self, codes):
        r, g, b = self.tables
        first = np.empty(len(codes), np.uint8)
        second = np.empty_like(first)
        share = np.zeros_like(first)
        same_light = self.bright[self.indices]
        for start in range(0, len(codes), 4096):
            part = slice(start, start + 4096)
            chunk = codes[part]
            rr, gg, bb = chunk & 255, (chunk >> 8) & 255, chunk >> 16
            distance = r[rr]
            distance += g[gg]
            distance += b[bb]
            winner = distance.argmin(axis=1)
            first[part] = self.indices[winner]
            if not self.dither:
                continue
            # Dithering never adds an emissive speck to a shadeable surface.
            distance[same_light[winner, None] != same_light] = 1_000_000
            distance[np.arange(len(chunk)), winner] = 1_000_000
            alternate = distance.argmin(axis=1)
            missing = distance.min(axis=1) == 1_000_000
            alternate[missing] = winner[missing]
            second[part] = self.indices[alternate]
            # Project source onto the segment between the two entries. Limit
            # the minority coverage to 50% and leave exact matches untouched.
            a = self.colors[first[part]]
            direction = self.colors[second[part]] - a
            delta = np.column_stack((rr, gg, bb)).astype(np.int32) - a
            numerator = (delta * direction).sum(axis=1)
            denominator = (direction * direction).sum(axis=1).clip(min=1)
            share[part] = ((128 * numerator + denominator // 2) // denominator).clip(
                0, 64
            )
        return first, second, share

    def diffuse(self, rgba, threshold, key):
        # Pillow's Floyd–Steinberg path quantizes against a fixed RGB table.
        # A full 256-entry LUT maps even padded slots to *allowed* indices.
        lut = np.pad(self.indices, (0, 256 - len(self.indices)), mode="edge")
        palette = Image.new("P", (1, 1))
        palette.putpalette(self.colors[lut].astype(np.uint8).tobytes())
        rgb = rgba[:, :, :3].copy()
        if key is not None:
            mask = rgba[:, :, 3] < threshold
            # RGB hidden by the key must not diffuse into its neighbors.
            rgb[mask] = self.colors[lut[0]]
        quantized = Image.fromarray(rgb).quantize(
            palette=palette, dither=Image.Dither.FLOYDSTEINBERG
        )
        result = lut[np.asarray(quantized)]
        if key is not None:
            result[mask] = key
        return result.tobytes()

    def encode(self, rgba, threshold, key):
        h, w = rgba.shape[:2]
        result = np.empty((h, w), np.uint8)
        rows = max(1, 262144 // w)
        for top in range(0, h, rows):
            band = rgba[top : top + rows]
            codes = band.view("<u4").reshape(-1) & 0xFFFFFF
            unique, inverse = np.unique(codes, return_inverse=True)
            first, second, share = self._choices(unique)
            output = first[inverse].reshape(band.shape[:2])
            if self.dither:
                pattern = _BAYER[
                    (np.arange(len(band))[:, None] + top) % 8, np.arange(w) % 8
                ]
                minority = share[inverse].reshape(output.shape) >= pattern
                output[minority] = second[inverse].reshape(output.shape)[minority]
            if key is not None:
                output[band[..., 3] < threshold] = key
            result[top : top + rows] = output
        return result.tobytes()


def _pack_pixels(rgba, info, threshold, key, dither):
    h, w = rgba.shape[:2]
    bpp = info[1]
    if info == _FORMATS["rgba32low"]:
        return rgba[..., [3, 2, 1, 0]].tobytes()
    if bpp in (24, 32) and key is None:
        return rgba[..., [2, 1, 0, 3][: bpp // 8]].tobytes()
    out = np.empty((h, w, bpp // 8), np.uint8)
    for top in range(0, h, 256):
        band = rgba[top : top + 256]
        packed = np.zeros(band.shape[:2], "<u4")
        for i, (bits, shift) in enumerate(_channels(info)):
            if not bits:
                continue
            channel = band[..., i]
            if i == 3 and bits == 1:
                values = (channel >= threshold).astype(np.uint32)
            else:
                scaled = channel.astype(np.uint32) * ((1 << bits) - 1)
                if dither and bits < 8 and i < 3:
                    pattern = _BAYER[
                        np.arange(len(band))[:, None] % 8, np.arange(w) % 8
                    ]
                    values = (scaled * 128 + pattern.astype(np.uint32) * 255) // (
                        128 * 255
                    )
                else:
                    values = (scaled + 127) // 255
            packed |= values << shift
        if key is not None:
            # Move opaque collisions by one blue step, preserving their opacity.
            packed[packed == key] ^= 1
            packed[band[..., 3] < threshold] = key
        out[top : top + 256] = packed.view(np.uint8).reshape(len(band), w, 4)[
            ..., : bpp // 8
        ]
    return out.tobytes()


def build_mat(
    images: Iterable[Image.Image],
    format="rgb565",
    *,
    palette: Palette | None = None,
    mips=1,
    dither=False,
    threshold=128,
    key=0,
    fullbright="allow",
    kind=2,
    version=50,
    transparent: bool | None = None,
    embedded=False,
    diffusion=False,
) -> Material:
    """Build one texture per PIL image. Set mips=0 for a full chain to 1x1.

    For keyed encodings, transparent=None reserves the key only in cels
    with cutout pixels. False forces opaque RGB. RGBA encodings store an
    alpha channel instead. Set embedded=True to append a 768-byte palette,
    or kind=3, embedded=False to author a Grim texture.
    """
    if format not in _FORMATS:
        raise ValueError(f"Unknown MAT encoding {format!r}")
    if diffusion and (format != "indexed" or dither):
        raise ValueError(
            "Floyd–Steinberg requires indexed output with ordered dithering off."
        )
    if kind not in (2, 3) or version != 50:
        raise ValueError("Texture writer requires MAT v50, type 2 or 3")
    if transparent is not None and not isinstance(transparent, bool):
        raise ValueError("transparent must be true, false or null")
    if fullbright not in ("allow", "exclude", "only"):
        raise ValueError("fullbright must be allow, exclude or only")
    if format == "indexed":
        if palette is None:
            raise ValueError("Indexed encoding requires a palette")
    elif embedded or kind == 3 or fullbright != "allow":
        raise ValueError(
            "Grim, embedded palettes and fullbright filtering require indexed output"
        )
    if kind == 3 and not embedded and (mips != 1 or key != 0):
        raise ValueError("Grim textures require one stored mip and key zero")
    info = _FORMATS[format]
    threshold = _integer(threshold, "Alpha threshold", 0, 255)
    key = _integer(key, "Color key", 0, (1 << info[1]) - 1)
    mips = _integer(mips, "Mip count", 0, 31)
    quantizers = {}
    textures = []
    total = _HEADER.size + 768 * int(bool(embedded))
    for image in images:
        _integer(len(textures) + 1, "Cel count", 1, MAX_RECORDS)
        w, h = image.size
        _dimensions(w, h)
        maximum = max(w, h).bit_length()
        count = _integer(mips or maximum, "Mip count", 1, maximum)
        total += 64 + sum(
            max(w >> n, 1) * max(h >> n, 1) * (info[1] // 8) for n in range(count)
        )
        if total > MAX_BYTES:
            raise ValueError(f"MAT exceeds {MAX_BYTES} bytes")
        level = image.convert("RGBA")
        alpha = level.getextrema()[3][0]
        keyed = not info[11] and (
            alpha < threshold if transparent is None else transparent
        )
        reserved = key if keyed else None
        if not keyed and not info[11] and alpha < 255:
            # Alpha discarded at the base must also be discarded for mip filtering.
            level.putalpha(255)
        if format == "indexed" and reserved not in quantizers:
            quantizers[reserved] = _Quantizer(palette, reserved, fullbright, dither)
        levels = []
        for m in range(count):
            if m:
                # Pillow resizes RGBA in premultiplied space, avoiding dark fringes.
                level = level.resize(
                    (max(1, w >> m), max(1, h >> m)), Image.Resampling.BOX
                )
            rgba = np.asarray(level)
            if format == "indexed":
                quant = quantizers[reserved]
                raw = (quant.diffuse if diffusion else quant.encode)(
                    rgba, threshold, reserved
                )
            else:
                raw = _pack_pixels(rgba, info, threshold, reserved, dither)
            levels.append(raw)
        # OpenJKDF2 selects RGB565 vs ARGB1555 from texture flag 1,
        # independently of the channel descriptor, even for opaque planes.
        alpha_flag = keyed or bool(info[11] and info[1] == 16)
        textures.append(Texture(w, h, tuple(levels), alpha_flag, key if keyed else 0))
    cels = tuple(Cel(texture=n) for n in range(len(textures)))
    doc = Material(
        version,
        3 if embedded else kind,
        info,
        cels,
        tuple(textures),
        Palette(palette.colors) if embedded else None,
    )
    doc.validate()
    return doc


def solid_mat(indices: Iterable[int]) -> Material:
    """Create animated color-only cels with no dummy texture payload."""
    cels = tuple(Cel(color=_integer(index, "Color", 0, 255)) for index in indices)
    doc = Material(50, 0, _FORMATS["indexed"], cels, ())
    doc.validate()
    return doc
