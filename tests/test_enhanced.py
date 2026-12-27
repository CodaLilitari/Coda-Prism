import hashlib
import json
import struct
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops
from prism.core import check


@pytest.fixture
def example(tmp_path):
    art = Image.new("RGBA", (16, 8), "red")
    art.putpixel((2, 3), (0, 255, 255, 0))
    art.save(tmp_path / "base.png")
    path = str(tmp_path / "wall.mat")
    ops.convert([str(tmp_path / "base.png")], path, format="rgba1555")
    return path, str(tmp_path / "base.png")


def test_alpha_hardware_flags_and_word_rotation(example, tmp_path):
    base, src = example
    correct = codec.read_mat(base)
    t = correct.textures[0]
    assert t.transparent and t.levels[0][:2] == bytes.fromhex("00fc")
    assert correct.image().getpixel((2, 3)) == (0, 255, 255, 0)
    legacy = replace(correct, textures=(replace(t, transparent=False),))
    assert not check(legacy, "fork")["ok"]
    for profile in ["jk", "mots", "openjk", "fork", "jkzone"]:
        plan = ops.convert([src], base, profile, "rgba5551", dry_run=True)
        assert (
            plan["settings"]["format"] == "rgba1555"
            and "bit 15" in plan["warnings"][-1]
        )
    low = codec.build_mat([Image.open(src)], "rgba5551", mips=4)
    for i, mat in enumerate([legacy, low]):
        file = tmp_path / f"source-{i}.mat"
        file.write_bytes(mat.to_bytes())
        out = tmp_path / f"fixed-{i}.mat"
        ops.normalize_alpha(str(file), str(out))
        assert out.read_bytes() == correct.to_bytes()


def test_two_indexed_signature_rules():
    t = codec.Texture(2, 1, (b"\x00\x01",), True)
    pal = codec.Palette(tuple((128, 96, 8) for _ in range(256)))

    def key(a, b):
        return hashlib.md5(
            struct.pack("<IIHH", 2, 1, a, b), usedforsecurity=False
        ).hexdigest()

    assert ops._signature(t, 8, pal) == key(0x0B10, 0x0B10)
    assert ops._signature(t, 8, pal, target="jkgfxmod") == key(0, 0xC181)
    assert ops._signature(
        replace(t, transparent=False), 8, pal, target="jkgfxmod"
    ) == key(0x8301, 0x8301)


def test_glow_preserves_dark_rgb(tmp_path):
    src = tmp_path / "base.png"
    art = Image.new("RGBA", (2, 1), (255, 0, 0, 0))
    art.putpixel((1, 0), (0, 0, 255, 255))
    art.save(src)
    base = str(tmp_path / "glow.mat")
    ops.emissive(str(src), base, mips=2)
    mat = codec.read_mat(base)
    assert mat.textures[0].extra_flags == 2 and not mat.textures[0].transparent
    assert mat.image(0, 1).getpixel((0, 0))[0] >= 123
    assert ops.render(base, light=0, channel="lit").getpixel((0, 0)) == (0, 0, 0, 255)
    assert ops.render(base, light=63, channel="lit").getpixel((0, 0)) == (
        255,
        0,
        0,
        255,
    )
    assert ops.render(base, channel="glow").tobytes() == b"\x00\xff"
    dest = tmp_path / "split"
    ops.split_glow(base, str(dest), all_mips=True)
    assert len(list(dest.iterdir())) == 8
    hd = tmp_path / "hd"
    ops.overrides(base, str(hd), glow=True)
    maps = hd / "jkgm/materials/Prism"
    with Image.open(maps / "cel-000-emissive.png") as im:
        assert im.getpixel((1, 0)) == (0, 0, 255, 255)
        assert im.getpixel((0, 0)) == (0, 0, 0, 255)
    with pytest.raises(ValueError, match="glow"):
        ops.normalize_alpha(base, "bad.mat")


def test_fork_pbr_audit_and_fallback(example, tmp_path):
    base, src = example
    out = str(tmp_path / "Pack")
    opts = {
        "normal": src,
        "roughness": src,
        "metallic": src,
        "albedo": src,
        "displacement": src,
        "emissive": src,
        "roughness_factor": 0.5,
        "metallic_factor": 0.4,
        "emissive_factor": [2, 1, 1],
    }
    with pytest.raises(ValueError, match="PBR"):
        ops.overrides(base, out, target="openjk", **opts)
    ops.overrides(base, out, **opts)
    assert not ops.jkgm_audit(out, target="openjk")["ok"]
    report = ops.jkgm_audit(out, base=base)
    assert (
        report["ok"]
        and report["maps"] == 6
        and report["matches"][0]["match"] == "signature"
    )
    converted = str(tmp_path / "flat.mat")
    receipt = ops.jkgm_fallback(out, base, converted)
    assert "metallic" in receipt["lost_channels"]
    assert Path(converted).read_bytes() == Path(base).read_bytes()
    ops.jkgm_preview(out, str(tmp_path / "lit.png"), light=0.5)
    file = Path(out) / "jkgm/materials/Prism/metadata.json"
    doc = json.loads(file.read_bytes())
    doc["materials"][0]["albedo_map"] = "../private.png"
    file.write_text(json.dumps(doc))
    assert not ops.jkgm_audit(out)["ok"]


@pytest.mark.parametrize("name", ("OpenJedaii", "openjedaii", "openjkdf2-mots-fixes"))
def test_openjedaii_loader_compatibility(name, example, tmp_path):
    base, src = example
    out = str(tmp_path / "OpenJedaii")
    assert ops.jkgm_signatures(base, target=name) == ops.jkgm_signatures(base)
    built = ops.overrides(base, out, target=name, normal=src, albedo=src)
    assert built["target"] == "fork"
    assert ops.jkgm_audit(out, name, base) == ops.jkgm_audit(out, "fork", base)
    coverage = ops.jkgm_coverage(out, base, targets=[name, "fork"])
    assert list(coverage["targets"]) == ["fork"] and coverage["ok"]
    with pytest.raises(ValueError):
        ops.jkgm_audit(out, "droidworks", base)


def test_flash_filter_and_collisions(example, tmp_path):
    base, src = example
    dest = str(tmp_path / "Pack")
    with pytest.raises(ValueError, match="JKWeb"):
        ops.overrides(base, dest, target="jkzone", albedo=src)
    ops.overrides(base, dest, target="jkzone", albedo=src, path="3do/mat/bry_e11.mat")
    report = ops.jkgm_audit(dest, "jkzone", base, path="3do/mat/bry_e11.mat")
    assert (
        report["ok"]
        and report["matches"][0]["match"] == "path"
        and not report["signatures"]
    )
    pair = str(tmp_path / "pair.mat")
    ops.convert([base, base], pair, format="rgba1555")
    dest2 = str(tmp_path / "Pair")
    assert ops.overrides(pair, dest2)["warnings"]
    assert not ops.jkgm_audit(dest2)["signatures"]
    with pytest.raises(ValueError, match="ambiguous"):
        ops.overrides(pair, str(tmp_path / "Original"), target="jkgfxmod")


def test_definition_scopes_override_and_mip_ids(example, tmp_path):
    base, src = example
    gob = str(tmp_path / "first.gob")
    ops.pack(gob, {"mat/wall.mat": base})
    override = tmp_path / "game/mat"
    override.mkdir(parents=True)
    path = override / "wall.mat"
    ops.convert([src], str(path), format="rgb565")
    recipe = tmp_path / "pack.json"
    recipe.write_text(
        json.dumps(
            {
                "name": "Glass",
                "description": "a demo",
                "materials": [
                    {
                        "name": "window",
                        "replaces": [["mat/wall.mat", 0]],
                        "albedo_map": "base.png",
                        "alpha_mode": "mask",
                        "alpha_cutoff": 0.45,
                    }
                ],
            }
        )
    )
    out = str(tmp_path / "Demo")
    result = ops.jkgm_compile(str(recipe), out, [gob, str(override.parent)])
    assert result["signatures"] == 4
    oj = ops.jkgm_compile(
        str(recipe),
        str(tmp_path / "OJ"),
        [gob, str(override.parent)],
        target="openjedaii",
    )
    assert oj["target"] == "fork" and oj["signatures"] == 4
    report = ops.jkgm_audit(out, "jkgfxmod", str(path))
    assert report["ok"] and report["matches"][0]["match"] == "signature"
    assert ops.jkgm_audit(out, "jkgfxmod", base)["matches"][0]["match"] == "unmatched"
    with Image.open(Path(out) / "jkgm/materials/Glass/window.albedo.png") as im:
        assert im.getpixel((2, 3)) == (0, 0, 0, 0)


def test_cross_loader_coverage_and_exact_keys(example, tmp_path):
    base, _ = example
    package = tmp_path / "a.gob"
    ops.pack(str(package), {"3do/mat/wall.mat": base})
    member = str(package) + "::3do/mat/wall.mat"
    out = str(tmp_path / "Pack")
    assert ops.overrides(member, out)["path"] == "3do/mat/wall.mat"
    card = ops.jkgm_coverage(out, member)
    targets = card["targets"]
    assert not card["ok"] and not targets["jkzone"]["valid"]
    assert targets["fork"]["complete"] and targets["openjk"]["totals"]["signature"] == 1
    assert targets["jkgfxmod"]["complete"]
    file = Path(out) / "jkgm/materials/Prism/metadata.json"
    doc = json.loads(file.read_bytes())
    entry = doc["materials"][0]
    entry["replaces_signatures"] = [s.upper() for s in entry["replaces_signatures"]]
    file.write_text(json.dumps(doc))
    assert ops.jkgm_audit(out, "openjk", member)["matches"][0]["match"] == "path"
    entry["replaces"][0]["name"] = r"3do\mat\wall.mat"
    file.write_text(json.dumps(doc))
    checked = ops.jkgm_audit(out, "fork", member)
    assert checked["matches"][0]["match"] == "unmatched"
    assert any("backslashes" in w for w in checked["warnings"])


def test_indexed_scene_matrix(tmp_path):
    palettes = []
    art = Image.new("RGB", (16, 16), (0, 255, 0))
    for i in (0, 64):
        pal = codec.Palette(
            tuple((n, (255 - n + i) % 256, n) for n in range(256)),
            bytes(range(256)) * 64,
        )
        ref = tmp_path / f"p{i}.cmp"
        ref.write_bytes(pal.to_bytes())
        palettes.append(str(ref))
    base = str(tmp_path / "scene.mat")
    art.save(tmp_path / "art.png")
    ops.convert(
        [str(tmp_path / "art.png")], base, format="indexed", palette=palettes[0]
    )
    out = str(tmp_path / "Pack")
    ops.overrides(base, out, palette=palettes[0], matching="signature")
    coverage = ops.jkgm_coverage(
        out, base, palettes=palettes, targets=["fork", "openjk", "jkgfxmod"]
    )
    assert not coverage["ok"]
    scores = coverage["targets"]
    assert scores["fork"]["totals"] == {
        "signature": 1,
        "path": 0,
        "ambiguous": 0,
        "unmatched": 1,
    }
    assert scores["openjk"]["scenes"][1]["matches"][0]["match"] == "unmatched"
    assert scores["jkgfxmod"]["totals"]["unmatched"] == 2
    with pytest.raises(ValueError, match="64"):
        ops.jkgm_coverage(out, base, palettes=[str(n) for n in range(65)])


def test_zone_archive_from_replacement_pack(example, tmp_path):
    from prism.archives import list_members, read_bytes

    base, art = example
    out = str(tmp_path / "Pack")
    ops.overrides(base, out, albedo=art, normal=art)
    dst = tmp_path / "Stage"
    members = {"3do/mat/wall.mat": base, "mat/flat.mat": base}
    preview = ops.zone_bake(out, members, str(dst), game="mots", dry_run=True)
    assert (
        not dst.exists()
        and preview["verified"] == 0
        and preview["lost_channels"] == ["normal"]
    )
    report = ops.zone_bake(out, members, str(dst), game="mots")
    archive = dst / "prism.goo"
    assert list_members(archive, all_files=True) == sorted(members)
    assert report["verified"] == 2 and not report["transferred"]
    assert report["bytes"] == preview["bytes"] == archive.stat().st_size
    assert preview["bakes"] == report["bakes"]
    for k in members:
        assert read_bytes(f"{archive}::{k}") == Path(base).read_bytes()
    for key in ("a/b.mat", "mat/a/image.mat", "mat/.private.mat", "mat/../x.mat"):
        with pytest.raises(ValueError):
            ops.zone_bake(out, {key: base}, str(tmp_path / "bad"))
        assert not (tmp_path / "bad").exists()
