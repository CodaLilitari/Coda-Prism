"""File-independent policy and image pipeline shared by every frontend."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageOps, ImageSequence

from . import archives, codec, mips

IMAGE_EXT = (
    ".png",
    ".jpg",
    ".jpeg",
    ".bmp",
    ".gif",
    ".tga",
    ".tif",
    ".tiff",
    ".webp",
    ".dds",
    ".ico",
)
ARCHIVES = archives.ARCHIVE_SUFFIXES
JK = ("indexed", "rgb565", "rgba1555")


@dataclass(frozen=True)
class Profile:
    title: str
    formats: tuple[str, ...]
    edge: int
    levels: int
    frames: int = 16
    pot: bool = True
    kind: int = 2
    note: str = ""
    # Automatic stores this many levels over 256 px. None keeps the full chain.
    large: int | None = None


PROFILES = {
    "jk": Profile("Jedi Knight  ·  Retail", JK, 256, 4),
    "mots": Profile("Mysteries of the Sith  ·  Retail", JK, 512, 4),
    "droid": Profile(
        "DroidWorks",
        ("indexed",),
        256,
        1,
        note="Single level matches disc textures. Use DroidWorks paint for COLOR masks.",
    ),
    "indy": Profile(
        "Infernal Machine",
        (
            "rgb565",
            "rgba5551",
            "rgba4444low",
            "rgba1555",
            "rgba4444",
            "abgr1555",
            "abgr4444",
        ),
        512,
        10,
        17,
        note="Jones3D uses one sequential texture per cel.",
    ),
    "openjk": Profile(
        "OpenJKDF2",
        JK,
        4096,
        13,
        note="Use a build with disk mip tail support for more than four levels.",
        large=1,
    ),
    "jkzone": Profile(
        "JK Zone  ·  JKWeb",
        JK,
        1024,
        4,
        note="Web size budget is a Prism preset. Confirm capacity on the deployed client.",
        large=1,
    ),
    "fork": Profile(
        "OpenJedaii  ·  JK / MotS",
        JK,
        4096,
        13,
        note="Longer chains can be read from disk. Only resident levels render.",
        large=1,
    ),
    "grim": Profile(
        "Grim Fandango  ·  Grime",
        ("indexed",),
        1024,
        1,
        64,
        False,
        2,
        "Related format. Use the scene CMP even when the MAT includes colors.",
    ),
    "custom": Profile(
        "Custom  ·  Extended MAT",
        tuple(codec.FORMATS),
        8192,
        14,
        256,
        False,
        note="For tools and custom readers. Runtime support varies.",
    ),
}


PROFILE_ALIASES = {
    "jkdf2": "jk",
    "droidworks": "droid",
    "ijim": "indy",
    "openjedaii": "fork",
    "openjkdf2-mots-fixes": "fork",
}


def profile_name(name: str) -> str:
    """Use one encoder and plan identity across project and engine aliases."""
    key = name.lower() if isinstance(name, str) and name.isascii() else ""
    key = PROFILE_ALIASES.get(key, key)
    if key not in PROFILES:
        raise ValueError(
            f"Unknown profile {name!r}. Choose from {', '.join(PROFILES)}."
        )
    return key


@dataclass(frozen=True)
class Options:
    profile: str = "jk"
    format: str = "rgb565"
    mips: int = 0
    resize: str = "reject"
    dither: bool = False
    threshold: int = 128
    key: int = 0
    magenta: bool = False
    fullbright: str = "allow"
    transparent: bool | None = None
    embedded: bool = False
    diffusion: bool = False
    black: bool = False

    def __post_init__(self):
        object.__setattr__(self, "profile", profile_name(self.profile))


def profile(name):
    return PROFILES[profile_name(name)]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save_bytes(output, data, overwrite=False):
    """Publish a complete file. An existing file requires explicit opt-in."""
    dest = Path(output)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if overwrite:
            os.replace(tmp, dest)
        else:
            # Atomic, including when another client creates dest after planning.
            if os.name == "nt":
                os.rename(tmp, dest)
            else:
                os.link(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return {"output": str(dest.resolve()), "bytes": len(data), "sha256": digest(data)}


@contextmanager
def new_directory(output):
    dest = Path(output).resolve()
    if dest.exists():
        raise FileExistsError(f"Choose an unused output directory: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        stage = Path(d) / "content"
        stage.mkdir()
        yield stage
        if dest.exists():
            raise FileExistsError(dest)
        stage.rename(dest)


def json_bytes(data):
    return (
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode()


def png(image):
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def palette_for(source=None):
    if not source:
        return None
    from .darkforces import exchange_palette

    return exchange_palette(archives.read_bytes(source), source)


def images_from(source, palette=None, bmp_alpha=False):
    data = archives.read_bytes(source)
    from .darkforces import BM, read_bm

    if data[:4] == BM:
        if palette is None:
            raise ValueError("Select a Dark Forces PAL before converting the BM.")
        return decode_all(read_bm(data)[0], palette)
    if data[:4] == b"MAT ":
        mat = codec.read_mat(data)
        if mat.bpp == 8 and not (palette or mat.palette):
            raise ValueError("Select the source CMP before converting an indexed MAT.")
        return decode_all(mat, palette)
    if data[:2] == b"BM" and (bmp_alpha or data[28:30] == b"\x10\x00"):
        return [codec.bmp_image(data, use_reserved=bmp_alpha)]
    with Image.open(io.BytesIO(data)) as im:
        out = []
        for frame in ImageSequence.Iterator(im):
            if (
                len(out) >= 256
                or (len(out) + 1) * frame.width * frame.height > 64 * 1024**2
            ):
                raise ValueError(
                    "Use at most 256 cels and 64 megapixels per operation."
                )
            out.append(ImageOps.exif_transpose(frame.convert("RGBA")))
        return out


def decode_all(mat, palette=None):
    if (
        sum(
            mat.textures[c.texture].width * mat.textures[c.texture].height
            if c.texture is not None
            else 1024
            for c in mat.cels
        )
        > 64 * 1024**2
    ):
        raise ValueError(
            "Open an individual cel instead of decoding more than 64 megapixels."
        )
    return [mat.image(i, palette=palette, light=None) for i in range(len(mat.cels))]


def check(mat, name="jk"):
    name = profile_name(name)
    cfg = PROFILES[name]
    errors, warnings = [], []
    if mat.version != 50:
        errors.append(f"Expected MAT version 50, found {mat.version}")
    if mat.kind != cfg.kind and not (
        mat.kind == 0
        and name not in ("indy", "grim")
        or name == "custom"
        or (name == "grim" and mat.kind == 3)
    ):
        errors.append(f"MAT type {mat.kind} is outside this profile")
    if mat.format not in cfg.formats:
        errors.append(f"{mat.format} is outside this profile")
    if not (1 <= len(mat.cels) <= cfg.frames):
        errors.append(f"Use 1–{cfg.frames} cels")
    if name == "indy" and (
        len(mat.cels) != len(mat.textures)
        or any(c.texture != i for i, c in enumerate(mat.cels))
    ):
        errors.append("Jones3D expects a one-to-one sequence of cels and textures")
    if (
        name == "indy"
        and len({(t.width, t.height, len(t.levels)) for t in mat.textures}) > 1
    ):
        errors.append("Use matching dimensions and mip counts for Jones3D cels")
    if (
        name == "indy"
        and mat.format == "rgb565"
        and any(t.transparent for t in mat.textures)
    ):
        errors.append(
            "Use RGBA5551 or RGBA4444 for Jones3D alpha instead of a keyed RGB565 surface"
        )
    if name == "grim" and (
        len(mat.cels) != len(mat.textures)
        or any(
            c.texture != i or (c.tag != 8 and not (i == 0 and c.tag == 0))
            for i, c in enumerate(mat.cels)
        )
    ):
        errors.append(
            "Grim needs one sequential texture per cel and a standard first record"
        )
    for i, t in enumerate(mat.textures):
        if cfg.pot and any(d & (d - 1) for d in (t.width, t.height)):
            errors.append(f"Texture {i} needs power-of-two dimensions")
        if max(t.width, t.height) > cfg.edge:
            errors.append(f"Texture {i} exceeds the {cfg.edge}px preset")
        if name == "grim" and len(t.levels) > 1 and i == len(mat.textures) - 1:
            warnings.append(
                "Grim reads the last texture's base only. Its trailing mips are preserved."
            )
        elif len(t.levels) > cfg.levels:
            errors.append(
                f"Texture {i} has {len(t.levels)} levels, preset permits {cfg.levels} including base"
            )
        if (
            name in ("indy", "jk", "mots", "jkzone", "droid")
            and len(t.levels) > min(t.width, t.height).bit_length()
        ):
            errors.append(f"Texture {i} has levels past the short axis")
        if name in ("openjk", "fork", "jkzone", "jk", "mots"):
            if mat.format == "rgba1555" and not t.transparent:
                errors.append(
                    f"Texture {i} lacks the ARGB1555 flag. Use normalize-alpha for JK-style cutouts."
                )
            if mat.format == "rgb565" and t.transparent:
                warnings.append(
                    f"Texture {i} is keyed RGB565. On tested JK, MotS and OpenJK paths the red high bit can determine visibility. Use rgba1555 for cutouts."
                )
            if t.extra_flags & 2:
                warnings.append(
                    f"Texture {i} has a Mat16 emissive mask. Export it to JKGM for enhanced lighting."
                )
        if mat.bpp == 8 and t.transparent and t.key and name != "custom":
            warnings.append(
                f"Texture {i} uses a nonzero key. Some consumers always key index zero."
            )
    growing = mips.grows(mat) if cfg.large else []
    for i in growing:
        warnings.append(
            f"Texture {i} grows with distance. Over 256 px, OpenJKDF2, JKWeb and OpenJedaii through 2026.12.27.1 draw the smaller levels 2–8× too large. Store one level, or repeat the picture inside them."
        )
    if name == "indy" and any(
        max(t.width, t.height) > 256 or len(t.levels) > 4 for t in mat.textures
    ):
        warnings.append(
            "The retail night sky has a 512px base. Check larger textures and extended mip chains on your renderer."
        )
    if name == "mots" and any(max(t.width, t.height) > 256 for t in mat.textures):
        warnings.append(
            "Some stock MotS textures exceed 256 px. Verify UV scale and renderer support."
        )
    if mat.bpp > 8 and name in ("jk", "mots"):
        warnings.append(
            "Use an accelerated renderer with true-color support. Software targets need an indexed edition."
        )
    if cfg.note:
        warnings.append(cfg.note)
    report = {
        "profile": name,
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
    }
    return report | {"grows_with_distance": growing} if cfg.large else report


def prepare(frames, opt):
    cfg = profile(opt.profile)
    if not 1 <= len(frames) <= cfg.frames:
        raise ValueError(f"Use 1–{cfg.frames} cels for {cfg.title}.")
    if opt.format not in cfg.formats:
        raise ValueError(f"{cfg.title} supports {', '.join(cfg.formats)} in Prism.")
    if opt.resize not in ("reject", "nearest", "pad", "down"):
        raise ValueError("Resize must be reject, nearest, pad or down")
    if not 0 <= opt.threshold <= 255 or not 0 <= opt.key <= 255:
        raise ValueError("Threshold and index must be between 0 and 255.")
    if opt.profile == "grim" and opt.key != 0:
        raise ValueError("Use index zero for Grim transparency")
    if opt.embedded and (
        opt.profile not in ("custom", "grim") or opt.format != "indexed"
    ):
        raise ValueError("Embedded palettes require custom or Grim indexed output.")

    def target(x):
        if opt.resize == "reject":
            if x > cfg.edge or (cfg.pot and x & (x - 1)):
                raise ValueError(
                    f"Choose a resize mode for this source (limit {cfg.edge}px"
                    + (", power of two)." if cfg.pot else ").")
                )
            return x
        if opt.resize == "pad":
            n = 1 << (x - 1).bit_length()
            if n > cfg.edge:
                raise ValueError(
                    "Source exceeds padding limit. Choose nearest or down."
                )
            return n
        return min(
            cfg.edge,
            1 << (x.bit_length() - 1 if opt.resize == "down" else round(math.log2(x))),
        )

    result = []
    pixels = 0
    for im in frames:
        size = tuple(target(x) for x in im.size)
        pixels += math.prod(size)
        if pixels > 64 * 1024**2:
            raise ValueError("Process fewer than 64 megapixels at a time.")
        im = im.convert("RGBA")
        if opt.magenta or opt.black:
            a = np.array(im)
            if opt.magenta:
                a[np.all(a[:, :, :3] == (255, 0, 255), axis=-1), 3] = 0
            if opt.black:
                a[np.all(a[:, :, :3] == 0, axis=-1), 3] = 0
            im = Image.fromarray(a)
        if size != im.size:
            if opt.resize == "pad":
                im = ImageOps.expand(
                    im, (0, 0, size[0] - im.width, size[1] - im.height)
                )
            else:
                im = im.resize(size, Image.Resampling.LANCZOS)
        result.append(im)
    return result


def encode(frames, opt, palette=None):
    cfg = profile(opt.profile)
    requested = opt.format
    if requested == "argb1555" or (
        requested in ("rgb5551", "rgba5551")
        and opt.profile in ("jk", "mots", "openjk", "fork", "jkzone")
    ):
        opt = replace(opt, format="rgba1555")
    images = prepare(frames, opt)
    limit = min(
        cfg.levels,
        min(
            (max if opt.profile in ("custom", "openjk", "fork") else min)(
                im.size
            ).bit_length()
            for im in images
        ),
    )
    if not 0 <= opt.mips <= limit:
        raise ValueError(
            f"Use 1–{limit} levels including the base, or 0 for automatic."
        )
    levels = opt.mips or limit
    if cfg.large and not opt.mips and any(max(im.size) > mips.UNITS for im in images):
        levels = min(limit, cfg.large)
    if opt.format == "indexed" and not palette:
        raise ValueError("Select a destination palette to encode indexed color.")
    kwargs = asdict(opt)
    for k in ("format", "profile", "magenta", "black", "resize", "mips"):
        kwargs.pop(k)
    mat = codec.build_mat(
        images,
        opt.format,
        palette=palette,
        mips=levels,
        kind=cfg.kind,
        **kwargs,
    )
    if opt.profile == "indy" and mat.color_info[11]:
        # Jones3D chooses alpha from the descriptor. Its writer zeroes
        # the texture flags that the OpenJKDF2 loader relies on.
        mat = replace(
            mat,
            color_info=(2, *mat.color_info[1:]),
            textures=tuple(replace(t, transparent=False) for t in mat.textures),
        )
    raw = mat.to_bytes()
    # The preview and report describe the actual file the engine would read.
    mat = codec.read_mat(raw)
    result = check(mat, opt.profile)
    if requested != opt.format:
        result["warnings"].append(
            f"{requested} resolved to rgba1555 with alpha in bit 15. Use custom rgba5551 for literal low-bit alpha."
        )
    if not result["ok"]:
        raise ValueError(" · ".join(result["errors"]))
    if any(im.getextrema()[3][0] < 255 for im in images) and opt.format in (
        "rgb565",
        "rgb555",
        "rgb24",
    ):
        result["warnings"].append(
            "For cutout transparency prefer RGBA1555. Color keys vary by renderer."
        )
    return mat, images, result


def metrics(before, after):
    if before.size != after.size:
        raise ValueError("Compare images of equal dimensions.")
    delta = ImageChops.difference(before.convert("RGBA"), after.convert("RGBA"))
    from PIL import ImageStat

    stat = ImageStat.Stat(delta)
    mse = sum(v * v for v in stat.rms[:3]) / 3
    return {
        "rgb_mae": round(sum(stat.mean[:3]) / 3, 4),
        "rgb_psnr_db": None if mse == 0 else round(10 * math.log10(255**2 / mse), 3),
        "alpha_mae": round(stat.mean[3], 4),
        "exact": not delta.getbbox(alpha_only=False),
    }
