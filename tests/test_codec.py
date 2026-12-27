"""Format tests using hand-packed fixtures. No commercial assets are required."""

import io
import struct
import unittest
from dataclasses import replace

import numpy as np
from PIL import Image

from prism.codec import (
    FORMATS,
    Cel,
    Palette,
    bmp_bytes,
    bmp_image,
    build_mat,
    read_cmp,
    read_mat,
    solid_mat,
)


def words(*items):
    return struct.pack(f"<{len(items)}I", *items)


def header(kind=2, cels=1, textures=1, descriptor=None):
    descriptor = descriptor or [0, 8, *([0xDEADBEEF] * 12)]
    return b"MAT " + words(50, kind, cels, textures, *descriptor)


def ref(texture):
    return words(8, 37, 0xF001, 2, 3, 4, 5, 6, 7, texture)


def texture(data=b"\x01\x07\x00\xff", *, flags=1, key=7):
    return words(2, 2, flags, 42, key, 1) + data


def cmp_bytes():
    # Index 34 is constant throughout. Index 100 has matching endpoints
    # but takes another value at intermediate levels.
    levels = np.tile(np.arange(256, dtype=np.uint8), (64, 1))
    levels[:63, :] //= 2
    levels[0, 100] = 100
    levels[:, 34] = 34
    return (
        b"CMP "
        + words(30, 1)
        + bytes(52)
        + bytes(i for i in range(256) for _ in range(3))
        + levels.tobytes()
        + bytes(range(256)) * 256
        + b"tail"
    )


def pil(pixels):
    return Image.fromarray(np.array([pixels], dtype=np.uint8))


class TestDocuments(unittest.TestCase):
    def test_mots_v10_single_plane_preserves_unknown_header(self):
        prefix = (
            b"MAT "
            + words(10, 3, 1, 1)
            + bytes(48)
            + words(8)
            + bytes(44)
            + words(2, 1, 0, 1)
        )
        raw = prefix + bytes((1, 255)) + bytes(range(256)) * 3
        doc = read_mat(raw)
        self.assertEqual(doc.info()["layout"], "legacy-v10-single-indexed")
        self.assertEqual(doc.to_bytes(), raw)
        self.assertEqual(doc.image().getpixel((0, 0)), (3, 4, 5, 255))
        for bad in (raw[:-1], raw + b"x", raw[:16] + words(2) + raw[20:]):
            with self.assertRaises(ValueError):
                read_mat(bad)
        with self.assertRaises(ValueError):
            replace(doc, cels=(Cel(0), Cel(0))).to_bytes()
        with self.assertRaises(ValueError):
            replace(doc, version=50).to_bytes()

    def test_opaque_metadata_stays_bit_exact(self):
        # Garbage in indexed descriptors, nonzero reserved fields and unknown
        # flag bits are common in stock assets. No rewriting on a plain save.
        raw = header() + ref(0) + texture(flags=0x81) + b"extension"
        doc = read_mat(raw)
        self.assertEqual(doc.to_bytes(), raw)
        self.assertEqual(doc.info()["trailing_bytes"], 9)
        self.assertEqual(doc.image().getpixel((1, 0)), (7, 7, 7, 0))
        self.assertEqual(doc.image().getpixel((0, 1)), (0, 0, 0, 255))
        self.assertEqual(doc.indexed_image().tobytes(), b"\x01\x07\x00\xff")
        edit = replace(doc, textures=(replace(doc.textures[0], transparent=False),))
        self.assertEqual(edit.to_bytes(), raw[:124] + words(0x80) + raw[128:])
        self.assertEqual(edit.image().getpixel((1, 0)), (7, 7, 7, 255))

    def test_cels_can_be_solid_reordered_and_shared(self):
        raw = (
            header(2, 4, 2)
            + ref(1)
            + words(0, 8, 0, 0, 0, 0)
            + ref(0)
            + ref(1)
            + texture()
            + texture(bytes([3]) * 4)
        )
        mat = read_mat(raw)
        self.assertEqual(mat.to_bytes(), raw)
        self.assertEqual([c.texture for c in mat.cels], [1, None, 0, 1])
        self.assertEqual(
            [mat.image(i).getpixel((0, 0))[0] for i in range(4)], [3, 8, 1, 3]
        )
        self.assertEqual(mat.image(1).size, (32, 32))
        with self.assertRaises(ValueError):
            mat.image(1, 1)
        with self.assertRaises(ValueError):
            replace(mat, cels=(Cel(texture=2),)).to_bytes()

    def test_solid_and_embedded(self):
        mat = read_mat(solid_mat([15, 31]).to_bytes())
        self.assertEqual(mat.kind, 0)
        self.assertEqual(mat.textures, ())
        colors = Palette([(255 - i, i, 0) for i in range(256)])
        solid = replace(mat, kind=1, palette=colors)
        self.assertEqual(
            read_mat(solid.to_bytes()).image(1).getpixel((0, 0)), (224, 31, 0, 255)
        )
        encoded = build_mat(
            [pil([[254, 1, 0]])], "indexed", palette=colors, embedded=True
        )
        raw = encoded.to_bytes()
        self.assertEqual(raw[140], 1)
        self.assertEqual(read_mat(raw).to_bytes(), raw)
        self.assertEqual(read_mat(raw).image().getpixel((0, 0)), (254, 1, 0, 255))
        with self.assertRaises(ValueError):
            read_mat(raw[:-1])

    def test_grim_first_compact_cel(self):
        raw = (
            header(3, 2, 2)
            + words(0, 12, 1, 2, 3, 4)
            + ref(1)
            + texture()
            + texture(bytes([8]) * 4)
        )
        mat = read_mat(raw)
        self.assertEqual(mat.to_bytes(), raw)
        self.assertEqual(mat.image(0).size, (2, 2))
        self.assertEqual(mat.image(1).getpixel((0, 0))[0], 8)
        with self.assertRaises(ValueError):
            build_mat(
                [mat.image(0)], "indexed", kind=3, mips=2, palette=read_cmp(cmp_bytes())
            )

    def test_packed_rgb_raw_header_and_top_row(self):
        desc = (1, 16, 5, 6, 5, 11, 5, 0, 3, 2, 3, 0, 0, 0)
        tex = words(2, 2, 0, 0, 0, 1) + struct.pack("<4H", 0xF800, 0x7E0, 0x1F, 0xFFFF)
        data = header(descriptor=desc) + ref(0) + tex
        mat = read_mat(data)
        decoded = mat.image()
        self.assertEqual(
            list(decoded.convert("RGB").tobytes()),
            [255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255],
        )
        self.assertEqual(build_mat([decoded]).to_bytes()[116:], tex)
        involution = read_mat(data[:40] + words(0, 5, 11) + data[52:])
        self.assertEqual(involution.format, "custom16")
        self.assertEqual(involution.image().getpixel((0, 0)), (0, 0, 255, 255))
        self.assertEqual(involution.to_bytes()[116:], tex)

    def test_reject_bad_channels_size_reference_count_and_truncation(self):
        data = header() + ref(0) + texture()
        for end in range(len(data)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                read_mat(data[:end])
        for offset, value in [
            (0, 0),
            (4, 32),
            (8, 4),
            (12, 0),
            (16, 2**31),
            (24, 64),
            (112, 1),
            (116, 0xFFFF),
            (120, 0),
            (132, 256),
            (136, 3),
        ]:
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                read_mat(data[:offset] + words(value) + data[offset + 4 :])
        rgb = build_mat([Image.new("RGB", (1, 1))]).to_bytes()
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            read_mat(rgb[:40] + words(5) + rgb[44:])
        with self.assertRaisesRegex(ValueError, "channel"):
            read_mat(rgb[:40] + words(2**31) + rgb[44:])


class TestColor(unittest.TestCase):
    def test_bitmap_alpha_and_orientation(self):
        pixels = np.array(
            [[[1, 2, 3, 0], [10, 11, 12, 74]], [[14, 15, 16, 127], [42, 39, 37, 255]]],
            dtype=np.uint8,
        )
        source = Image.fromarray(pixels)
        native = bmp_bytes(source)
        self.assertEqual(native[14:18], words(108))
        self.assertEqual(native[54:70], words(0xFF0000, 0xFF00, 0xFF, 0xFF000000))
        self.assertEqual(bmp_image(native).tobytes(), pixels.tobytes())
        legacy = io.BytesIO()
        source.save(legacy, "BMP")
        raw = legacy.getvalue()
        self.assertEqual(bmp_image(raw).getchannel("A").getextrema(), (255, 255))
        self.assertEqual(bmp_image(raw, use_reserved=True).tobytes(), pixels.tobytes())
        inverted = raw[:22] + struct.pack("<i", -2) + raw[26:]
        self.assertEqual(bmp_image(inverted, True).tobytes(), pixels[::-1].tobytes())
        with self.assertRaises(ValueError):
            bmp_image(raw[:-1], use_reserved=True)

    def test_abgr_distinct_from_argb(self):
        red = Image.new("RGBA", (1, 1), (255, 0, 0, 255))
        for fmt, bits in (
            ("rgba1555", 0xFC00),
            ("abgr1555", 0x801F),
            ("rgba4444", 0xFF00),
            ("abgr4444", 0xF00F),
        ):
            mat = read_mat(build_mat([red], fmt).to_bytes())
            self.assertEqual(mat.format, fmt)
            self.assertEqual(mat.textures[0].levels[0], struct.pack("<H", bits))
            self.assertEqual(mat.image().tobytes(), red.tobytes())

    def test_cmp_tables_and_grim(self):
        raw = cmp_bytes()
        palette = read_cmp(raw)
        self.assertEqual(palette.fullbright, (0, 34))
        self.assertEqual(palette.blend, bytes(range(256)) * 256)
        self.assertEqual(palette.to_bytes(), raw)
        self.assertEqual(
            solid_mat([100]).image(palette=palette, light=31).getpixel((0, 0))[0], 50
        )
        grim = read_cmp(raw[:4] + words(20) + raw[8:])
        self.assertIsNone(grim.lights)
        with self.assertRaises(ValueError):
            grim.lit(42)
        self.assertIsNone(read_cmp(raw[:832]).lights)
        for invalid in [raw[:831], raw[:4] + words(1) + raw[8:], b"PNG " + raw[4:]]:
            with self.assertRaises(ValueError):
                read_cmp(invalid)
        for colors in [[(0, 0, 0)] * 255, [(256, 0, 0)] * 256]:
            with self.assertRaises(ValueError):
                Palette(colors)

    def test_packed_widths_alpha_quantization_and_threshold(self):
        image = pil([[255, 0, 255, 127], [0, 255, 255, 128]])
        for name, expected in {
            "rgba1555": struct.pack("<HH", 0x7C1F, 0x83FF),
            "rgba5551": struct.pack("<HH", 0xF83E, 0x07FF),
            "rgba4444": struct.pack("<HH", 0x7F0F, 0x80FF),
            "rgb24": bytes([255, 0, 255, 255, 255, 0]),
            "rgba32": bytes([255, 0, 255, 127, 255, 255, 0, 128]),
        }.items():
            with self.subTest(format=name):
                mat = build_mat([image], name, transparent=False)
                self.assertEqual(mat.textures[0].levels[0], expected)
        mat = build_mat([image], "rgba1555", threshold=127)
        self.assertEqual(mat.image().getpixel((0, 0))[3], 255)
        self.assertEqual(
            build_mat([image], "rgba32").image().tobytes(), image.tobytes()
        )

    def test_transparent_reservation_and_no_accidental_holes(self):
        palette = read_cmp(cmp_bytes())
        image = pil([[7, 7, 7, 255], [0, 0, 0, 0], [0, 0, 0, 255]])
        doc = build_mat([image], "indexed", palette=palette, key=7)
        # A tie in RGB distance selects the lowest eligible entry.
        self.assertEqual(doc.textures[0].levels[0], bytes([6, 7, 0]))
        opaque = build_mat([image], "indexed", palette=palette, transparent=False)
        self.assertEqual(opaque.textures[0].levels[0], bytes([7, 0, 0]))
        self.assertFalse(opaque.textures[0].transparent)
        for fmt in ("indexed", "rgb555", "rgb565", "rgb24"):
            with self.subTest(format=fmt):
                mat = build_mat([image], fmt, palette=palette)
                self.assertEqual(
                    mat.image().getchannel("A").tobytes(), bytes([255, 0, 255])
                )

    def test_mips_for_non_square_animation_and_no_alpha_fringe(self):
        frames = [
            Image.new("RGBA", (7, 2), (8, 9, 10, 255)),
            pil([[255, 255, 255, 255], [0, 0, 0, 0]]),
        ]
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                doc = build_mat(frames, fmt, mips=0, palette=read_cmp(cmp_bytes()))
                material = read_mat(doc.to_bytes())
                self.assertEqual(material.format, fmt)
                self.assertEqual([len(t.levels) for t in material.textures], [3, 2])
                self.assertEqual(material.image(0, 1).size, (3, 1))
                self.assertEqual(material.image(0, 2).size, (1, 1))
                self.assertEqual(
                    material.image(1, 1).getpixel((0, 0))[:3], (255, 255, 255)
                )

    def test_ordered_dither_reproducible_and_respects_light_policy(self):
        pal = read_cmp(cmp_bytes())
        image = Image.new("RGB", (17, 17), (19, 19, 19))
        animated = build_mat(
            [image, image], "indexed", palette=pal, fullbright="only", dither=True
        )
        a, b = (tex.levels[0] for tex in animated.textures)
        self.assertEqual(a, b)
        self.assertEqual(set(a), {0, 34})
        for policy in ("allow", "exclude"):
            image = Image.new("RGB", (8, 8), (34, 34, 34))
            doc = build_mat(
                [image], "indexed", palette=pal, fullbright=policy, dither=True
            )
            indices = set(doc.textures[0].levels[0])
            if policy == "allow":
                self.assertEqual(indices, {34})
            else:
                self.assertFalse(indices.intersection(pal.fullbright))
        with self.assertRaisesRegex(ValueError, "light table"):
            build_mat(
                [image], "indexed", palette=Palette(pal.colors), fullbright="exclude"
            )
        quantized = build_mat([image], "rgb565", dither=True)
        self.assertGreater(
            len(set(struct.iter_unpack("<H", quantized.textures[0].levels[0]))), 1
        )


if __name__ == "__main__":
    unittest.main()
