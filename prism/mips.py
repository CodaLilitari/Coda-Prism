"""How the stored levels of one texture relate to the size they are drawn at."""

from __future__ import annotations

import numpy as np

# OpenJKDF2 and its relatives let a picture cover 256 units at most and render
# the first four stored levels.
UNITS = 256
RESIDENT = 4


def _holds(raw, size, depth, count, axis):
    """Whether packed pixels hold `count` equal parts, across (0) or down (1)."""
    a = np.frombuffer(raw, np.uint8).reshape(size[1], size[0], depth)
    if axis == 0:
        a = a.transpose(1, 0, 2)
    part, rest = divmod(len(a), count)
    return bool(part) and not rest and np.array_equal(a[part:], a[:-part])


def _stretch(side, mip):
    """How much too large these renderers measure one side of a smaller level.

    Each level counts as its own width, capped at 256 and doubled per step. Level 1
    of a 512 px picture is 256 px wide and counts 512 units, twice the base.
    """
    return (min(side >> mip, UNITS) << mip) / min(side, UNITS)


def copies(tex, depth, mip):
    """How often a level repeats the picture to make up for that, across and down."""
    result = []
    for axis, side in enumerate((tex.width, tex.height)):
        count = _stretch(side, mip)
        if mip and count > 1 and count.is_integer():
            # A tiled picture repeats itself in ordinary levels as well.
            own = 1
            while _holds(tex.levels[0], tex.size(), depth, own * 2, axis):
                own *= 2
            if _holds(tex.levels[mip], tex.size(mip), depth, int(count) * own, axis):
                result.append(int(count))
                continue
        result.append(1)
    return tuple(result)


def grows(mat):
    """Textures over 256 px that OpenJKDF2, JKWeb and older OpenJedaii draw larger with distance."""
    found = []
    for i, tex in enumerate(mat.textures):
        sides = (tex.width, tex.height)
        depth = mat.bpp // 8
        # An even color looks the same at any size.
        seen = [
            side > UNITS and not _holds(tex.levels[0], sides, depth, side, axis)
            for axis, side in enumerate(sides)
        ]
        if not any(seen):
            continue
        for mip in range(1, min(len(tex.levels), RESIDENT, min(sides).bit_length())):
            held = copies(tex, depth, mip)
            if any(
                s and _stretch(side, mip) > n
                for s, side, n in zip(seen, sides, held, strict=True)
            ):
                found.append(i)
                break
    return found
