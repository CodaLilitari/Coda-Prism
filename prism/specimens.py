"""Original procedural texture studies. No filesystem or game resources."""

from functools import lru_cache

import numpy as np
from PIL import Image

STUDIES = ("Iris relay", "Tidal glass", "Service hatch", "Vector grid", "Dusk alloy")


@lru_cache(maxsize=5)
def specimen(index=0):
    return tuple(_paint(index, n) for n in range(4 if index == 0 else 1))


def _paint(index, n):
    # Work in the texture plane. Metallic highlights use a fixed upper-left key.
    size = 512
    y, x = np.mgrid[-1 : 1 : complex(size), -1 : 1 : complex(size)].astype(np.float32)
    r = np.hypot(x, y)
    a = np.arctan2(y, x)
    glow = np.array([(77, 230, 244), (91, 143, 255), (172, 116, 255), (248, 106, 167)])[
        n
    ]
    light = np.cos(a + 2.23)
    grain = np.random.default_rng(65).normal(0, 2.3, x.shape)
    rgb = np.zeros((*r.shape, 3), dtype=np.float32)

    def layer(mask, val, power=1.0):
        arr = np.asarray(val) * np.asarray(power)[..., None]
        rgb[mask] = arr if arr.ndim == 1 else arr[mask]

    def ring(radius, width, val, power=1.0):
        layer(abs(r - radius) < width, val, power)

    def bloom(dist, width, strength, color=glow):
        rgb[:] += (
            np.exp(-((dist / width) ** 2))[..., None]
            * color
            * np.asarray(strength)[..., None]
        )

    if index == 1:
        for i in range(5):
            y += np.sin(x * 4 + i * 0.95 + y * 3) * 0.11
            x += np.cos(y * 3 - i * 0.6) * 0.12
        v = (np.cos(14 * x - 9 * y) + np.sin(18 * y + x)) / 2
        layer(r >= 0, (68, 55, 146), 1 + 0.68 * v)
        bloom(abs(v - 0.3), 0.36, 0.72)
        bloom(abs(v + 0.4), 0.09, 0.95, (196, 113, 187))
    elif index == 3:
        layer(r >= 0, (20, 19, 40))
        t = np.abs((x + y) % 0.35 - 0.175)
        u = np.abs((x - y) % 0.35 - 0.175)
        bloom(np.minimum(t, u), 0.02, 0.28)
        bloom(np.hypot(t, u), 0.012, 0.9)
    elif index == 4:
        v = np.maximum(np.cos(x * 33 + y * 17), np.sin(y * 39 - x * 22))
        layer(r >= 0, (72, 72, 110), (0.88 - y * 0.42) * (v * 0.18 + 1))
        bloom(v - 0.1, 0.1, 0.15)
    else:
        u, v = abs(x), abs(y)
        edge = np.maximum(np.maximum(u, v), (u + v - 0.48) / 1.29)
        layer(r >= 0, (38, 40, 59), 1 - 0.24 * y)
        layer(edge > 0.948, (11, 12, 22))
        layer((edge > 0.912) & (edge < 0.94), (87, 86, 112), 1 + y * 0.38)
        layer(abs(u - v) < 0.016, (13, 14, 23))
        layer((u + v > 1.3) & (abs(u - v) > 0.15), (75, 77, 96), 1 - 0.3 * y)
        bolt = np.hypot(u - 0.79, v - 0.79)
        layer(bolt < 0.073, (90, 96, 123))
        layer(bolt < 0.064, (11, 12, 17))
        layer(bolt < 0.046, (69, 75, 100))
        layer((bolt < 0.04) & (abs(u - v) < 0.012), (17, 18, 25))
        if index == 2:
            layer((v < 0.68) & (u < 0.68), (17, 16, 32))
            layer(
                (v < 0.63) & (u < 0.63) & (y % 0.16 > 0.055),
                (89, 80, 131),
                0.8 - 0.26 * y,
            )
            layer((u < 0.58) & (v < 0.61) & (y % 0.16 > 0.116), (34, 30, 58))
            layer((u > 0.74) & (u < 0.78) & (v < 0.48), glow)
            bloom(u - 0.76, 0.06, (v < 0.48) * 0.35)
        else:
            layer(r < 0.85, (9, 10, 20))
            ring(0.812, 0.019, (104, 115, 151), 0.88 + 0.55 * light)
            ring(0.75, 0.047, (57, 57, 87), 1 + 0.41 * light)
            ring(0.781, 0.006, (133, 144, 177), 0.72 + 0.53 * light)
            teeth = np.cos(48 * a) > 0.62
            layer(teeth & (r > 0.73) & (r < 0.758), (154, 166, 202))
            ring(0.689, 0.01, (107, 95, 162), 1 - 0.51 * light)
            layer((r < 0.66) & (r > 0.59), (52, 48, 89), 1 + 0.8 * light)
            segment = (a + np.pi / 2) % (np.pi / 3)
            bright = (segment > 0.05) & (segment < 0.99)
            layer((abs(r - 0.628) < 0.019) & bright, glow, 1.12)
            bloom(r - 0.628, 0.063, 0.38 * bright)
            layer(r < 0.565, (87, 89, 128), 1 - 0.68 * light)
            layer(r < 0.537, (20, 19, 38))
            f = (a + r * 1.46) % (np.pi / 5)
            layer(
                (r < 0.51) & (f > 0.026),
                (86, 77, 148),
                0.31 + 0.78 * (f / 0.63) + 0.27 * light,
            )
            layer((r < 0.51) & (f > 0.601), (133, 142, 202), 0.82 + 0.38 * light)
            layer(r < 0.34, (13, 14, 29))
            ring(0.318, 0.009, glow, 0.83)
            layer(r < 0.30, (27, 28, 60), 1 - 0.32 * y)
            # Three facets and the negative space of an offset prism.
            tri = (y > 1.74 * u - 0.224) & (y < 0.155)
            layer(tri & (x < 0), glow, 1.13)
            layer(tri & (x >= 0), (182, 145, 255))
            layer(tri & (y > 0.57 * u + 0.02), (235, 234, 255))
            layer((y > 1.74 * u - 0.063) & (y < 0.063), (18, 19, 40))
            bloom(r - 0.29, 0.1, 0.19)
            bloom(r, 0.45, 0.19, (136, 84, 236))
            ring(0.845, 0.003, (144, 138, 183))
    return (
        Image.fromarray(np.clip(rgb + grain[..., None], 0, 255).astype(np.uint8))
        .resize((256, 256), Image.Resampling.LANCZOS)
        .convert("RGBA")
    )
