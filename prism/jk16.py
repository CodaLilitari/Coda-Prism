"""Classic JK-style 16-bit upload model. This is a word interpretation, not a frame renderer."""

import numpy as np
from PIL import Image

from . import codec


def layout(tex):
    # The classic GL upload switches on the texture flag independently of
    # the author's channel offsets. Keep those offsets intact in the MAT.
    return "rgba1555" if tex.transparent else "rgb565"


def _states(mat, tex, data):
    words = np.frombuffer(data, "<u2")
    declared = codec._resolve(mat.color_info, tex.transparent)
    bits, shift = declared[11:13]
    if bits:
        visible = (words & (1 << (bits - 1 + shift))) != 0
    elif tex.transparent:
        visible = words != tex.key
    else:
        visible = np.ones(words.shape, bool)
    uploaded = (words & 0x8000) != 0 if tex.transparent else np.ones(words.shape, bool)
    return visible, uploaded


def counts(mat, tex, data):
    counts = {
        "pixels": len(data) // 2,
        "declared_visible": 0,
        "upload_visible": 0,
        "lost": 0,
        "gained": 0,
    }
    for i in range(0, len(data), 2**20):
        a, b = _states(mat, tex, memoryview(data)[i : i + 2**20])
        counts["declared_visible"] += int(np.count_nonzero(a))
        counts["upload_visible"] += int(np.count_nonzero(b))
        counts["lost"] += int(np.count_nonzero(a & ~b))
        counts["gained"] += int(np.count_nonzero(b & ~a))
    return counts


def report(mat):
    """Count size, coverage and cutout disagreements per stored level, once per texture."""
    if mat.bpp != 16:
        raise ValueError("JK upload analysis requires 16-bit textures")
    totals = {"lost": 0, "gained": 0, "pixels": 0}
    textures = []
    for i, tex in enumerate(mat.textures):
        declared = codec._resolve(mat.color_info, tex.transparent)
        upload = layout(tex)
        levels = []
        for j, data in enumerate(tex.levels):
            row = counts(mat, tex, data)
            for field in totals:
                totals[field] += row[field]
            levels.append({"mip": j, **row})
        textures.append(
            {
                "texture": i,
                "upload_format": upload,
                "channel_layout_matches": codec._channels(declared)
                == codec._channels(codec._FORMATS[upload]),
                "emissive_mask": bool(tex.extra_flags & 2),
                "levels": levels,
            }
        )
    return {
        "model": "Classic JK 16-bit upload, before lighting and filtering",
        "alpha_cutoff": 128,
        "textures": textures,
        "totals": totals,
    }


def image(mat, cel, mip, channel="jk16"):
    entry = mat.cels[codec._integer(cel, "Cel", 0, len(mat.cels) - 1)]
    if mat.bpp != 16 or entry.texture is None:
        raise ValueError("Select a 16-bit textured cel for JK upload preview")
    tex = mat.textures[entry.texture]
    size = tex.size(mip)
    raw = tex.levels[mip]
    if channel == "jk16-changes":
        a, b = _states(mat, tex, raw)
        pixels = np.full((len(a), 3), (20, 18, 31), np.uint8)
        pixels[a & ~b] = (255, 128, 72)
        pixels[b & ~a] = (87, 224, 238)
        return Image.fromarray(pixels.reshape(size[1], size[0], 3))
    value = codec._unpack(raw, size, codec._FORMATS[layout(tex)], None)
    if channel == "jk16-alpha":
        return value.getchannel("A")
    if channel != "jk16":
        raise ValueError("Choose jk16, jk16-alpha or jk16-changes")
    return value
