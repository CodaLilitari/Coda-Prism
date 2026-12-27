"""Cel records, binding edits and appending planes without requantizing the rest."""

from dataclasses import replace

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops
from prism.core import digest


def sample(folder):
    mat = codec.build_mat(
        [Image.new("RGB", (8, 8), col) for col in ("red", "blue", "red")], mips=2
    )
    cels = (
        replace(mat.cels[0], color=52, extra=(11, 44, 37)),
        mat.cels[1],
        codec.Cel(None, 18),
        mat.cels[2],
    )
    mat = replace(mat, cels=cels, tail=b"trailing data")
    src = folder / "original.mat"
    src.write_bytes(mat.to_bytes())
    return str(src), codec.read_mat(src)


@pytest.mark.parametrize(
    ("mode", "refs", "records"),
    [
        ("keep", [2, 0, 1, 2, None], 3),
        ("compact", [0, 1, 2, 0, None], 3),
        ("independent", [0, 1, 2, 3, None], 4),
        ("merge", [0, 0, 1, 0, None], 2),
    ],
)
def test_reorder_and_repeat(tmp_path, mode, refs, records):
    source, mat = sample(tmp_path)
    order = [3, 0, 1, 3, 2]
    dest = tmp_path / "edited.mat"
    dry = ops.arrange(source, str(dest), order, mode, dry_run=True)
    assert dry["bindings"] == refs and dry["texture_count"] == records
    assert dry["ok"] and not dest.exists() and not dry["written"]
    report = ops.arrange(source, str(dest), order, mode)
    assert report["sha256"] == dry["sha256"] and report["written"]
    new = codec.read_mat(dest)
    assert new.tail == mat.tail
    for i, b in enumerate(order):
        assert new.cels[i] == replace(mat.cels[b], texture=refs[i])
        if refs[i] is not None:
            assert new.textures[refs[i]] == mat.textures[mat.cels[b].texture]


def test_trimming_is_explicit_and_metadata_prevents_merging(tmp_path):
    source, mat = sample(tmp_path)
    dest = str(tmp_path / "trimmer.mat")
    assert ops.arrange(source, dest, dry_run=True)["byte_exact"]
    t = mat.textures
    newer = replace(mat, textures=(*t[:2], replace(t[2], reserved=12)))
    path = tmp_path / "custom.mat"
    path.write_bytes(newer.to_bytes())
    report = ops.arrange(str(path), dest, [0, 3, 0], "merge", levels=1)
    assert report["bindings"] == [0, 1, 0] and report["shared"] == {"0": [0, 2]}
    new = codec.read_mat(dest)
    assert new.textures == (
        replace(t[0], levels=t[0].levels[:1]),
        replace(t[2], levels=t[2].levels[:1], reserved=12),
    )
    dst = tmp_path / "solid.mat"
    out = ops.arrange(source, str(dst), [2, 2], "compact")
    assert out["bindings"] == [None, None] and codec.read_mat(dst).kind == 0


def test_record_guards(tmp_path):
    source, _ = sample(tmp_path)
    path = tmp_path / "test.mat"
    for order in ([], [-1], [0] * 17, [4], [True]):
        with pytest.raises(ValueError):
            ops.arrange(source, str(path), order)
    for mode in ("unknown", ""):
        with pytest.raises(ValueError):
            ops.arrange(source, str(path), textures=mode)
    bad = ops.arrange(source, str(path), [1, 0, 1], profile="indy")
    assert not bad["ok"] and not bad["written"] and not path.exists()
    good = ops.arrange(
        source, str(path), [1, 0, 1], textures="independent", profile="indy"
    )
    assert good["bindings"] == [0, 1, 2] and good["ok"]


def test_detach_append_and_shared_edit(tmp_path):
    source, _ = sample(tmp_path)
    ordered = tmp_path / "repeated.mat"
    ops.arrange(source, str(ordered), [0, 1, 0], "compact")
    mat = codec.read_mat(ordered)
    img = tmp_path / "next.png"
    Image.new("RGB", (2, 2), "lime").save(img)
    final = tmp_path / "extended.mat"
    args = [str(ordered), str(img), str(final)]
    report = ops.replace_mip(*args, cel=2, append=True, detach=True, dry_run=True)
    assert (
        report["mip"] == 2
        and not final.exists()
        and report["previous_plane_sha256"] is None
    )
    assert report["original_cels"] == [0, 2] and report["affected_cels"] == [2]
    assert report["detached"] and report["texture"] == 2 and not report["byte_exact"]
    ops.replace_mip(*args, cel=2, append=True, detach=True)
    out = codec.read_mat(final)
    assert out.textures[:2] == mat.textures and out.cels[:2] == mat.cels[:2]
    assert out.textures[2].levels[:2] == mat.textures[0].levels and out.tail == mat.tail
    assert out.image(2, 2).getpixel((1, 1)) == (0, 255, 0, 255)
    assert digest(out.to_bytes()) == report["sha256"]
    report = ops.replace_mip(*args, append=True, dry_run=True)
    assert (
        report["affected_cels"] == [0, 2]
        and not report["detached"]
        and report["warnings"]
    )
    Image.new("RGB", (4, 4), "green").save(img)
    with pytest.raises(ValueError, match="Size mismatch"):
        ops.replace_mip(*args, append=True, dry_run=True)
    info = ops.replace_mip(*args, mip=1, detach=True, dry_run=True)
    assert info["previous_plane_sha256"] == digest(mat.textures[0].levels[1])
    assert not info["appended"] and info["affected_cels"] == [0]


def test_append_observes_game_budget(tmp_path):
    for side in (1, 16):
        src = tmp_path / f"{side}.mat"
        mat = codec.build_mat(
            [Image.new("RGB", (side, side))], mips=1 if side == 1 else 4
        )
        src.write_bytes(mat.to_bytes())
        extra = tmp_path / "extra.bmp"
        Image.new("RGB", (1, 1)).save(extra)
        with pytest.raises(ValueError):
            ops.replace_mip(
                str(src), str(extra), str(tmp_path / "more.mat"), append=True
            )
        if side > 1:
            rep = ops.replace_mip(
                str(src),
                str(extra),
                str(tmp_path / "long.mat"),
                append=True,
                profile="fork",
                dry_run=True,
            )
            assert rep["mip"] == 4
