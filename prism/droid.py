"""DroidWorks part discovery, region painting and native indexed previews."""

from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image

from . import archives, codec, interop
from .core import check, digest, json_bytes, new_directory, png

# The DW MAT and CMP extension tables share this order. A loose file or a
# user-selected custom GOB is an overlay. Never pick among same-rank matches.
_GOBS = ("dwcd.gob", "dwhd.gob", "dwmin.gob")
_COLORS = "color.mat"


def basename(ref):
    return str(ref).split("::")[-1].replace("\\", "/").rsplit("/", 1)[-1]


def _loose(root):
    """Look in the selected folder and standard unpacked locations only."""
    for path in root.iterdir():
        if path.is_file():
            yield path
        elif path.is_dir() and not path.is_symlink():
            directory = path.name.casefold()
            if directory in ("mat", "misc"):
                yield from (item for item in path.iterdir() if item.is_file())
            elif directory == "parts":
                for sub in path.iterdir():
                    if (
                        sub.name.casefold() == "mat"
                        and sub.is_dir()
                        and not sub.is_symlink()
                    ):
                        yield from (item for item in sub.iterdir() if item.is_file())


def review_layout(names):
    """Recognize a bounded RED review by its complete member layout."""
    if not 2 <= len(names) <= 4:
        return False
    entries = {n.replace("\\", "/").casefold() for n in names}
    palettes = entries & {"misc/cmp/preview.cmp", "misc/textures.cmp"}
    mats = entries - palettes
    if not palettes or not 1 <= len(mats) <= 2:
        return False
    if len(mats) == 1:
        return bool(
            re.fullmatch(
                r"(?:parts/mat|mission/(?:3do/)?mat)/[^/]+\.mat", next(iter(mats))
            )
        )
    return any(
        re.fullmatch(r"parts/mat/[^/]+\.mat", n) and n[:-4] + _COLORS in mats
        for n in mats
    )


class Catalog:
    """Keep full references and diagnostics for basename-level resolution."""

    def __init__(self, source):
        p = Path(str(source).split("::", 1)[0]).resolve(strict=True)
        root = p if p.is_dir() else p.parent
        if not p.is_dir() and p.suffix.lower() not in (".gob", ".mat", ".3do", ".iso"):
            raise ValueError("Choose a DroidWorks folder, ISO, GOB, MAT or 3DO.")
        # Support reopening an exported pair with misc/textures.cmp at its root.
        if root.name.casefold() == "mat" and root.parent.name.casefold() == "parts":
            root = root.parent.parent
        files = defaultdict(list)
        count = 0

        def add(ref, rank):
            nonlocal count
            key = basename(ref).casefold()
            if key.endswith((".mat", ".cmp")):
                count += 1
                if count > 100_000:
                    raise ValueError("Too many assets. Select a smaller parts library.")
                files[key].append((rank, str(ref)))

        # Keep a review self-contained even beside an installed game or an
        # unpacked override. Ordinary retail archives still work as a set.
        self.review = False
        selected = None
        if p.is_file() and p.suffix.casefold() == ".gob":
            with archives.open_archive(p) as library:
                selected = library.names(all_files=True)
                self.review = bool(
                    interop.red_profile(library, selected)
                ) or review_layout(selected)
        if self.review:
            for name in selected:
                add(f"{p}::{name}", 0)
        elif p.suffix.casefold() == ".iso":
            with archives.open_archive(p) as disc:
                for name in disc.names():
                    first, sep, _ = name.partition("::")
                    leaf = basename(first).casefold()
                    if not sep:
                        add(f"{p}::{name}", 0)
                    elif leaf in _GOBS:
                        add(f"{p}::{name}", 2 + _GOBS.index(leaf))
        isolated = self.review or p.suffix.casefold() == ".iso"
        for entry in () if isolated else _loose(root):
            key = entry.name.casefold()
            if key in _GOBS or (entry == p and key.endswith(".gob")):
                rank = 2 + _GOBS.index(key) if key in _GOBS else 1
                names = (
                    selected
                    if entry == p
                    else archives.list_members(entry, all_files=True)
                )
                for name in names:
                    add(f"{entry}::{name}", rank)
            else:
                add(entry, 0)
        # A selected MAT is explicit, even when an overlay shadows its name.
        if str(source).lower().endswith(".mat"):
            key = basename(source).casefold()
            _, sep, member = str(source).partition("::")
            explicit = f"{p}::{member}" if sep else str(p)
            existing = files[key]
            files[key] = [(-1, explicit)] + [
                (r, v) for r, v in existing if v != explicit
            ]
        self.refs = {}
        self.ambiguous = {}
        self.shadowed = {}
        for key, items in files.items():
            items.sort()
            top = [ref for priority, ref in items if priority == items[0][0]]
            if len(top) != 1:
                self.ambiguous[key] = top
            else:
                self.refs[key] = top[0]
            if len(items) > len(top):
                self.shadowed[key] = [ref for _, ref in items[len(top) :]]

    def resolve(self, name):
        key = name.casefold()
        if key in self.ambiguous:
            raise ValueError(
                f"Ambiguous {name}. Choose a specific archive member or file."
            )
        return self.refs.get(key)


def droid_parts(
    source: str,
    query: str = "",
    model: str | None = None,
    include_plain: bool = False,
    offset: int = 0,
    limit: int = 100,
) -> dict:
    """Find DroidWorks MAT/COLOR pairs in a folder, GOB or ISO. Filter by name or 3DO (also accepts a 3DO as source)."""
    if offset < 0 or not 1 <= limit <= 100_000:
        raise ValueError("Use a non-negative offset and a limit from 1 to 100000.")
    if source == "sample:all":
        if model:
            raise ValueError("Choose a real library when filtering by model.")
        rows = [
            {"name": s[7:] + ".mat", "source": s, "mask": None}
            for s in SAMPLES
            if query.casefold() in s[7:] + ".mat"
        ]
        return {
            "pairs": len(SAMPLES),
            "plain": 0,
            "palette": None,
            "workshop": None,
            "review_scene": None,
            "orphans": [],
            "ambiguous": {},
            "shadowed": {},
            "model": None,
            "missing": [],
            "matches": len(rows),
            "offset": offset,
            "parts": rows[offset : offset + limit],
        }
    lib = Catalog(source)
    if model is None and str(source).lower().endswith(".3do"):
        model = source
    wanted = None
    if model:
        if not str(model).lower().endswith(".3do"):
            raise ValueError("Choose a 3DO model or a GOB::member.3do.")
        wanted = {
            basename(r["material"]).casefold()
            for r in interop.references(model)["references"]
        }
    refs = lib.refs
    masks = {k for k in refs if k.endswith(_COLORS)}
    bases = {k for k in refs if k.endswith(".mat") and k not in masks}
    paired = {k: k[:-4] + _COLORS for k in bases if k[:-4] + _COLORS in masks}
    rows = [
        {"name": key, "source": refs[key], "mask": refs.get(key[:-4] + _COLORS)}
        for key in sorted(bases if include_plain else paired)
        if query.casefold() in key and (wanted is None or key in wanted)
    ]
    return {
        "palette": refs.get("textures.cmp"),
        "workshop": refs.get("workshop2.cmp"),
        "review_scene": refs.get("preview.cmp") if lib.review else None,
        "pairs": len(paired),
        "plain": len(bases) - len(paired),
        "orphans": [
            refs[m]
            for m in sorted(masks - set(paired.values()))
            if m[:-9] + ".mat" not in lib.ambiguous
        ],
        "ambiguous": lib.ambiguous,
        "shadowed": lib.shadowed,
        "model": str(model) if model else None,
        "missing": sorted((wanted or set()) - refs.keys() - lib.ambiguous.keys()),
        "matches": len(rows),
        "offset": offset,
        "parts": rows[offset : offset + limit],
    }


def _validate(mat, role):
    errors = check(mat, "droid")["errors"]
    if not mat.textures or any(c.texture is None for c in mat.cels):
        errors.append("Workshop parts require textured cels.")
    if any(t.transparent for t in mat.textures):
        errors.append("Use opaque index planes for workshop painting.")
    if errors:
        raise ValueError(f"{role}: " + " ".join(errors))


def _label_plane(raw, size):
    with Image.open(io.BytesIO(raw), formats=("PNG",)) as im:
        if im.size != size or im.mode not in ("L", "P") or im.n_frames != 1:
            raise ValueError(
                f"Use a single {size[0]}×{size[1]} indexed or grayscale 8-bit PNG for labels."
            )
        # Never pass region IDs through RGB or palette matching.
        return im.tobytes()


def _edit_table(counts, edits):
    if edits is not None and not isinstance(edits, dict):
        raise ValueError(
            "Edits must be an object mapping region IDs to palette indices."
        )
    mapping = list(range(256))
    for key, value in (edits or {}).items():
        if not re.fullmatch(r"0|[1-9][0-9]{0,2}", str(key)) or int(key) not in counts:
            raise ValueError(f"Region {key!r} is not present in the source mask.")
        if type(value) is not int or not 0 <= value <= 255:
            raise ValueError("Each paint value must be an integer from 0 to 255.")
        mapping[int(key)] = value
    return bytes(mapping)


@dataclass(frozen=True)
class Part:
    name: str
    base: codec.Material
    variant: codec.Material
    palette: codec.Palette
    scene: codec.Palette
    inputs: dict
    counts: dict[int, int]

    @property
    def labels(self):
        return self.variant.textures[0].levels[0]

    @property
    def size(self):
        return self.variant.textures[0].size()

    def paint(self, edits=None):
        """Apply all substitutions to the original mask at once, including swaps."""
        table = _edit_table(self.counts, edits)
        mask = self.labels.translate(table)
        texture = replace(self.variant.textures[0], levels=(mask,))
        new_mask = replace(self.variant, textures=(texture,))
        shades = np.array(
            [g * 63 // 255 for _, g, _ in self.palette.colors], dtype=np.uint8
        )
        lookup = np.frombuffer(self.palette.lights, dtype=np.uint8).reshape(64, 256)
        regions = np.frombuffer(mask, dtype=np.uint8)
        planes = []
        for t in self.base.textures:
            source = np.frombuffer(t.levels[0], dtype=np.uint8)
            out = lookup[shades[source], regions].tobytes()
            planes.append(replace(t, levels=(out,)))
        painted = replace(self.base, textures=tuple(planes))
        return Paint(self, new_mask, painted, table)


SAMPLES = (
    "sample:iris",
    "sample:tidal",
    "sample:hatch",
    "sample:vector",
    "sample:alloy",
)


def _sample(source):
    """An original studio study with an authored region plane."""
    from .specimens import specimen

    hues = (
        (255, 255, 255),
        (226, 230, 255),
        (179, 184, 227),
        (160, 127, 246),
        (142, 98, 241),
        (108, 144, 253),
        (58, 212, 252),
        (68, 247, 224),
        (104, 234, 171),
        (181, 236, 127),
        (239, 215, 118),
        (255, 164, 96),
        (248, 105, 105),
        (252, 139, 177),
        (246, 113, 204),
        (228, 134, 248),
    )
    colors = tuple(
        tuple(round(c * l / 15) for c in hue) for l in range(16) for hue in hues
    )
    lights = bytes(
        16 * ((l * s + 31) // 63) + h
        for s in range(64)
        for l in range(16)
        for h in range(16)
    )
    pal = codec.Palette(colors, lights)
    widths = (0, 8) + (0,) * 12
    frames = []
    edge = 256
    for im in specimen(SAMPLES.index(source)):
        art = np.asarray(
            im.convert("RGB").resize((edge, edge), Image.Resampling.LANCZOS)
        )
        values = np.rint(art.max(axis=2).astype(np.float32) / 17).astype(np.uint8) * 16
        frames.append(codec.Texture(edge, edge, (values.tobytes(),)))
    base = codec.Material(
        50, 2, widths, tuple(codec.Cel(i) for i in range(len(frames))), tuple(frames)
    )
    y, x = np.mgrid[:edge, :edge]
    r = np.hypot(x - 127.5, y - 127.5) / 128
    mask = np.select(
        [r < 0.305, r < 0.349, r < 0.565, r < 0.687, r < 0.80, r < 0.855],
        [241, 247, 243, 246, 242, 245],
        226,
    ).astype(np.uint8)
    if source == "sample:hatch":
        u, v = np.abs(x - 127.5), np.abs(y - 127.5)
        mask = np.select(
            [(u < 87) & (v < 87), (u > 93) & (u < 102) & (v < 65), u + v > 165],
            [245, 247, 242],
            227,
        ).astype(np.uint8)
    elif source != "sample:iris":
        # Assign regions from the original hue and intensity ranges.
        red, green, blue = art.astype(np.int16).transpose(2, 0, 1)
        mask = np.select(
            [green > 145, red > 165, blue > red + 70, blue < 55, red > green + 30],
            [247, 253, 245, 226, 244],
            243,
        ).astype(np.uint8)
    variant = codec.Material(
        50, 2, widths, (codec.Cel(0),), (codec.Texture(edge, edge, (mask.tobytes(),)),)
    )
    inputs = {
        k: {"source": source, "sha256": digest(v.to_bytes())}
        for k, v in (("base", base), ("mask", variant), ("palette", pal))
    }
    return Part(
        source.split(":")[1] + ".mat",
        base,
        variant,
        pal,
        pal,
        inputs,
        dict(Counter(mask.tobytes())),
    )


def load_part(source, mask=None, palette=None, labels=None, scene=None):
    if source in SAMPLES:
        if any((mask, palette, labels, scene)):
            raise ValueError(
                "Export the sample to a folder before changing its input files."
            )
        return _sample(source)
    name = basename(source)
    lib = None
    if name.casefold().endswith(".gob") and "::" not in str(source):
        lib = Catalog(source)
        pairs = [
            k
            for k in lib.refs
            if k.endswith(".mat")
            and not k.endswith(_COLORS)
            and k[:-4] + _COLORS in lib.refs
        ]
        if not lib.review or len(pairs) != 1:
            raise ValueError(
                "Choose one part from droid-parts or a paired RED review GOB."
            )
        source = lib.refs[pairs[0]]
        name = basename(source)
    if name.casefold().endswith(_COLORS):
        if mask:
            raise ValueError("Supply the COLOR mask once or choose a base MAT.")
        lib = Catalog(source)
        mask = source
        source = lib.resolve(name[: -len(_COLORS)] + ".mat")
        if not source:
            raise ValueError("The selected COLOR mask has no matching base MAT.")
        name = basename(source)
    if not name.lower().endswith(".mat") or name.lower().endswith(_COLORS):
        raise ValueError("Choose a matching base MAT.")
    if re.fullmatch(
        r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])", name.split(".")[0], re.IGNORECASE
    ):
        raise ValueError("Choose a portable MAT filename.")
    if not re.fullmatch(
        r"[A-Za-z0-9_+-][A-Za-z0-9_.+-]{0,21}\.mat", name, re.IGNORECASE | re.ASCII
    ):
        raise ValueError(
            "Use a workshop part name with a short ASCII stem (up to 22 characters)."
        )
    if not mask or not palette or scene == "workshop" or lib is not None:
        lib = lib or Catalog(source)
        mask = mask or lib.resolve(name[:-4] + _COLORS)
        if lib.review and not scene:
            scene = lib.resolve("preview.cmp")
        palette = palette or lib.resolve("textures.cmp")
        if scene == "workshop":
            scene = lib.resolve("workshop2.cmp")
            if not scene:
                raise ValueError(
                    "Choose workshop2.cmp explicitly for the workshop preview."
                )
    if not palette:
        raise ValueError("Select textures.cmp with its 64 light rows.")
    if not mask and not labels:
        raise ValueError(
            "Select a matching COLOR.mat or supply a label PNG to create a mask."
        )
    inputs = {}

    def read(key, ref):
        data = archives.read_bytes(ref)
        inputs[key] = {"source": str(ref), "sha256": digest(data)}
        return data

    tex = codec.read_cmp(read("palette", palette))
    if not tex.lights:
        raise ValueError("Painting requires textures.cmp with all 64 light rows.")
    display = codec.read_cmp(read("scene", scene)) if scene else tex
    base = codec.read_mat(read("base", source))
    _validate(base, "Base")
    size = base.textures[0].size()
    if any(t.size() != size for t in base.textures):
        raise ValueError("Every base texture must match the single mask size.")
    if mask:
        variant = codec.read_mat(read("mask", mask))
        _validate(variant, "Mask")
        if (
            len(variant.textures) != 1
            or len(variant.cels) != 1
            or variant.textures[0].size() != size
        ):
            raise ValueError(
                "The COLOR mask needs a single cel and texture matching the base dimensions."
            )
    if labels:
        plane = _label_plane(read("labels", labels), size)
        if mask:
            variant = replace(
                variant, textures=(replace(variant.textures[0], levels=(plane,)),)
            )
        else:
            variant = codec.Material(
                50,
                2,
                base.color_info,
                (codec.Cel(0),),
                (codec.Texture(*size, (plane,)),),
            )
    return Part(
        name,
        base,
        variant,
        tex,
        display,
        inputs,
        dict(Counter(variant.textures[0].levels[0])),
    )


@dataclass(frozen=True)
class Paint:
    part: Part
    variant: codec.Material
    painted: codec.Material
    table: bytes

    def preview(self, cel=0, light=None):
        return self.painted.indexed_image(cel=cel, palette=self.part.scene, light=light)

    def report(self):
        counts = self.part.counts
        groups = defaultdict(list)
        for i in sorted(counts):
            groups[self.table[i]].append(i)
        return {
            "part": self.part.name,
            "size": list(self.part.size),
            "cels": len(self.painted.cels),
            "textures": len(self.painted.textures),
            "inputs": self.part.inputs,
            "regions": [
                {"index": i, "pixels": counts[i], "paint": self.table[i]}
                for i in sorted(counts)
            ],
            "changed_mask_pixels": sum(
                n for i, n in counts.items() if self.table[i] != i
            ),
            "merged_regions": {str(k): v for k, v in groups.items() if len(v) > 1},
            "painted_sha256": [digest(t.levels[0]) for t in self.painted.textures],
        }

    def export(self, output, *, light=None, flatten=False, dry_run=False):
        dest = Path(output).resolve()
        if dest.exists():
            raise FileExistsError(f"Choose an unused output directory: {dest}")
        part = self.part
        base = part.base.to_bytes()
        if digest(base) != part.inputs["base"]["sha256"]:
            raise ValueError("The base could not be preserved byte for byte.")
        mask = self.variant.to_bytes()
        files = {
            f"parts/mat/{part.name}": base,
            f"parts/mat/{part.name[:-4]}{_COLORS}": mask,
            "mask.png": png(
                self.variant.indexed_image(palette=part.palette, light=None)
            ),
        }
        if part.inputs["base"]["source"] in SAMPLES:
            files["misc/textures.cmp"] = part.palette.to_bytes()
        if flatten:
            files[f"standalone/{part.name}"] = self.painted.to_bytes()
        for index in range(len(self.painted.cels)):
            files[f"painted/{index:04d}.png"] = png(self.preview(index, light))
        result = dict(
            self.report(),
            output=str(dest),
            light=light,
            dry_run=dry_run,
            files={k: {"sha256": digest(v), "bytes": len(v)} for k, v in files.items()},
        )
        if not dry_run:
            with new_directory(dest) as stage:
                for path, data in files.items():
                    target = stage / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                (stage / "paint.json").write_bytes(json_bytes(result))
        return result


def droid_paint(
    source: str,
    output: str,
    edits: dict[str, int] | None = None,
    mask: str | None = None,
    palette: str | None = None,
    labels: str | None = None,
    scene: str | None = None,
    light: int | None = None,
    flatten: bool = False,
    dry_run: bool = False,
) -> dict:
    """Repaint a DroidWorks base, COLOR mask, RED review GOB or sample:iris in a fresh directory. Map original mask IDs to indices with edits. Optional L/P PNG labels replace the mask. Scene is a display CMP or 'workshop'. Flatten adds a standalone MAT."""
    part = load_part(source, mask, palette, labels, scene)
    return part.paint(edits).export(
        output, light=light, flatten=flatten, dry_run=dry_run
    )
