"""Small independent fixtures for the workshop cache and the two CMP stages."""

import json
import subprocess
import sys
from dataclasses import replace

import pytest
from PIL import Image

from prism import archives, codec, droid
from prism.operations import droid_paint, droid_parts


def material(plane, more=(), bindings=(0,)):
    return codec.Material(
        50,
        2,
        (0, 8) + (0,) * 12,
        tuple(codec.Cel(i, 42, flags=8) for i in bindings),
        tuple(codec.Texture(2, 2, (p,), reserved=999) for p in (plane, *more)),
        tail=b"vendor",
    )


@pytest.fixture
def kit(tmp_path):
    base = material(bytes([0, 1, 2, 3]), (bytes([3, 2, 1, 0]),), (1, 0, 1)).to_bytes()
    mask = material(bytes([96, 31, 96, 17])).to_bytes()
    colors = [(255 - i, i, 255 - i) for i in range(256)]
    colors[:4] = [(255, 0, 200), (15, 128, 255), (9, 250, 50), (99, 255, 10)]
    lights = bytes((s * 3 + i) % 256 for s in range(64) for i in range(256))
    tex = codec.Palette(colors, lights).to_bytes()
    workshop = codec.Palette(
        colors[::-1], bytes((255 - i) for _ in range(64) for i in range(256))
    ).to_bytes()
    archives.write_archive(
        tmp_path / "DWcd.GOB",
        {
            "misc/TEXTURES.cmp": tex,
            "misc/Workshop2.cmp": workshop,
            "mission/mat/dflt.mat": base,
            "mission/mat/orphan.mat": base,
        },
    )
    model = b"SECTION: HEADER\nMATERIALS 2\n0: hULl.mat\n1: missing.mat\nEND\n"
    hd = archives.write_archive(
        tmp_path / "dwHD.gob",
        {
            "parts/MAT/Hull.MAT": base,
            "parts/mat/dfltCOLOR.mat": mask,
            "parts/3do/drive.3do": model,
            "parts/mat/orphan1color.mat": mask,
        },
    )
    archives.write_archive(tmp_path / "dwMin.gob", {"parts/mat/hullCOLOR.mat": mask})
    return str(hd) + "::parts/MAT/Hull.MAT"


def test_red_pair_isolation(tmp_path, kit):
    assets = droid_parts(kit)
    mask = next(p["mask"] for p in assets["parts"] if p["name"] == "hull.mat")
    review = archives.write_archive(
        tmp_path / "my review.gob",
        {
            "parts/mat/hullcolor.mat": archives.read_bytes(mask),
            "misc/cmp/preview.cmp": archives.read_bytes(assets["workshop"]),
            "parts/mat/hull.mat": archives.read_bytes(kit),
            "misc/textures.cmp": archives.read_bytes(assets["palette"]),
        },
    )
    for filename in ("hull.mat", "hullcolor.mat", "textures.cmp", "preview.cmp"):
        (tmp_path / filename).write_bytes(b"unrelated loose override")
    package = str(review.resolve())
    data = droid_parts(package)
    assert data["pairs"] == 1 and not data["shadowed"]
    assert data["review_scene"] == package + "::misc/cmp/preview.cmp"
    assert data["workshop"] is None
    row = data["parts"][0]
    for ref in (row["source"], row["mask"], package):
        doc = droid.load_part(ref)
        assert doc.name == "hull.mat"
        assert doc.counts == {96: 2, 31: 1, 17: 1}
        assert all(v["source"].startswith(package + "::") for v in doc.inputs.values())
        assert doc.inputs["scene"]["source"] == data["review_scene"]
    override = droid.load_part(package, scene=data["palette"])
    assert override.inputs["scene"]["source"] == data["palette"]
    with pytest.raises(ValueError, match="workshop2"):
        droid.load_part(package, scene="workshop")
    with pytest.raises(ValueError, match="mask"):
        droid.load_part(row["mask"], mask=mask)
    with pytest.raises(ValueError):
        droid.load_part(str(tmp_path / "dwHD.gob"))


def test_incomplete_review_keeps_missing_inputs_missing(tmp_path, kit):
    base = archives.read_bytes(kit)
    review = archives.write_archive(
        tmp_path / "missing.gob",
        {
            "misc/prism/profile.txt": b"droidworks\n",
            "parts/mat/hull.mat": base,
            "misc/cmp/preview.cmp": archives.read_bytes(droid_parts(kit)["palette"]),
        },
    )
    data = droid_parts(str(review), include_plain=True)
    assert (data["pairs"], data["plain"], data["palette"]) == (0, 1, None)
    with pytest.raises(ValueError, match="textures.cmp"):
        droid.load_part(data["parts"][0]["source"])


def test_case_and_model(tmp_path, kit):
    data = droid_parts(str(tmp_path))
    assert (data["pairs"], data["matches"], data["plain"]) == (2, 2, 1)
    assert data["orphans"] == [
        str(tmp_path.resolve() / "dwHD.gob") + "::parts/mat/orphan1color.mat"
    ]
    assert (
        droid_parts(kit, query="ULL")["parts"][0]["source"].casefold() == kit.casefold()
    )
    assert (
        droid_parts(kit, include_plain=True, offset=2, limit=1)["parts"][0]["mask"]
        is None
    )
    ref = kit.split("::")[0] + "::parts/3do/drive.3do"
    data = droid_parts(ref)
    assert data["matches"] == 1 and data["parts"][0]["name"] == "hull.mat"
    assert data["missing"] == ["missing.mat"]
    assert droid_parts(str(tmp_path), model=ref)["parts"] == data["parts"]
    with pytest.raises(ValueError):
        droid_parts(kit, offset=-1)


def test_precedence_and_ambiguity(tmp_path, kit):
    loose = tmp_path / "hull.mat"
    loose.write_bytes(archives.read_bytes(kit))
    data = droid_parts(str(tmp_path), query="hull")
    assert data["parts"][0]["source"] == str(loose.resolve())
    assert len(data["shadowed"]["hull.mat"]) == 1
    assert "::" in droid_parts(kit, query="hull")["parts"][0]["source"]
    folder = tmp_path / "MAT"
    folder.mkdir()
    raw = material(bytes([2] * 4)).to_bytes()
    mask = folder / "hullcolor.mat"
    mask.write_bytes(raw)
    (tmp_path / "HullCOLOR.mat").write_bytes(raw)
    assert len(droid_parts(kit)["ambiguous"]["hullcolor.mat"]) == 2
    with pytest.raises(ValueError, match="Ambiguous"):
        droid.load_part(kit)
    assert droid.load_part(kit, mask=str(mask)).counts == {2: 4}


def test_physical_textures_cel_order_and_swaps(kit, tmp_path):
    # Green 0,128,250,255 maps to light rows 0,31,61,63.
    output = tmp_path / "export"
    args = {
        "source": kit,
        "output": str(output),
        "edits": {"96": 31, "31": 96},
        "scene": "workshop",
        "flatten": True,
    }
    plan = droid_paint(**args, dry_run=True)
    assert not output.exists() and plan["changed_mask_pixels"] == 3
    assert plan["merged_regions"] == {}
    result = droid_paint(**args)
    assert (
        result
        == json.loads((output / "paint.json").read_bytes())
        == {**plan, "dry_run": False}
    )
    base = archives.read_bytes(kit)
    assert (output / "parts/mat/Hull.MAT").read_bytes() == base
    new_mask = codec.read_mat(output / "parts/mat/Hullcolor.mat")
    assert new_mask == material(bytes([31, 96, 31, 17]))
    flat = codec.read_mat(output / "standalone/Hull.MAT")
    assert flat == material(
        bytes([31, 189, 214, 206]), (bytes([220, 23, 124, 17]),), (1, 0, 1)
    )
    for i, j in enumerate((1, 0, 1)):
        with Image.open(output / "painted" / f"{i:04d}.png") as im:
            assert im.mode == "P" and im.tobytes() == flat.textures[j].levels[0]
            assert (
                bytes(im.getpalette())
                == codec.read_cmp(
                    archives.read_bytes(result["inputs"]["scene"]["source"])
                ).rgb_bytes()
            )
    with pytest.raises(FileExistsError):
        droid_paint(**args)
    assert archives.read_bytes(kit) == base


def test_lighting_and_merges(kit, tmp_path):
    part = droid.load_part(kit, scene="workshop")
    plan = part.paint({"31": 17})
    assert plan.report()["merged_regions"] == {"17": [17, 31]}
    unlit = plan.preview()
    lit = plan.preview(light=41)
    assert lit.tobytes() == unlit.tobytes()
    assert (
        lit.convert("RGB").getpixel((0, 0))
        == part.scene.colors[255 - unlit.getpixel((0, 0))]
    )
    for light in (-1, 64):
        with pytest.raises(ValueError):
            plan.export(tmp_path / "out", light=light)
        assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("mode", ["L", "P"])
def test_exact_labels_and_new_masks(tmp_path, kit, mode):
    p = tmp_path / "label.png"
    im = Image.frombytes(mode, (2, 2), bytes([3, 1, 14, 0]))
    if mode == "P":
        im.putpalette(bytes(768))  # every RGB value is the same
    im.save(p)
    doc = droid.load_part(kit, labels=str(p))
    assert doc.variant == material(im.tobytes())
    unpaired = tmp_path / "newpart.mat"
    unpaired.write_bytes(archives.read_bytes(kit))
    output = tmp_path / "paint"
    droid_paint(str(unpaired), str(output), labels=str(p), edits={"0": 255})
    new = codec.read_mat(output / "parts/mat/newpartcolor.mat")
    assert new.textures[0].levels[0] == bytes([3, 1, 14, 255])
    assert len(new.cels) == 1
    with Image.open(output / "mask.png") as inp:
        assert inp.mode == "P" and inp.tobytes() == new.textures[0].levels[0]
    with pytest.raises(ValueError, match="COLOR.mat"):
        droid.load_part(str(unpaired))


@pytest.mark.parametrize(
    "edits",
    [{"2": 5}, {"31": True}, {"031": 5}, {"96": -1}, {"96": 256}, {"31": "2"}, [0]],
)
def test_invalid_edits(kit, tmp_path, edits):
    output = tmp_path / "paint"
    with pytest.raises(ValueError):
        droid_paint(kit, str(output), edits)
    assert not output.exists()


def test_bad_input(kit, tmp_path):
    other = tmp_path / "other.mat"
    doc = material(bytes([7] * 4))
    for invalid in (
        codec.solid_mat([2]),
        codec.build_mat([Image.new("RGB", (2, 2))]),
        replace(doc, textures=(codec.Texture(1, 2, (bytes(2),)),)),
        replace(doc, textures=(replace(doc.textures[0], transparent=True),)),
        replace(doc, textures=(codec.Texture(2, 2, (bytes(4), bytes(1))),)),
        replace(doc, cels=doc.cels * 2),
    ):
        other.write_bytes(invalid.to_bytes())
        with pytest.raises(ValueError):
            droid.load_part(kit, mask=str(other))
    bad = tmp_path / "labels.png"
    for im in (Image.new("RGB", (2, 2)), Image.new("L", (2, 1))):
        im.save(bad)
        with pytest.raises(ValueError, match="PNG"):
            droid.load_part(kit, labels=str(bad))
    bad.write_bytes(archives.read_bytes(droid_parts(kit)["palette"])[:832])
    with pytest.raises(ValueError, match="64"):
        droid.load_part(kit, palette=str(bad))


def test_examples(tmp_path):
    samples = droid_parts("sample:all")
    assert samples["pairs"] == 5
    for item in samples["parts"]:
        dest = tmp_path / item["name"][:-4]
        report = droid_paint(item["source"], str(dest))
        assert report["cels"] == (4 if item["name"] == "iris.mat" else 1)
        assert len(report["regions"]) >= 2
        reopened = droid.load_part(str(dest / "parts/mat" / item["name"])).paint()
        assert report["painted_sha256"] == reopened.report()["painted_sha256"]


def test_cli(kit, tmp_path):
    dest = tmp_path / "out"
    cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "prism",
            "droid-paint",
            kit,
            str(dest),
            "--edits",
            '{"31":17}',
            "--scene",
            "workshop",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        timeout=35,
        check=True,
    )
    assert (
        json.loads(cli.stdout)["merged_regions"] == {"17": [17, 31]}
        and not dest.exists()
    )
