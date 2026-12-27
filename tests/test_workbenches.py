"""Drive the actual hidden desktop workbenches without opening system dialogs."""

import time

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from prism import codec
from prism import operations as ops
from prism.core import digest
from prism.gui import THEME, Studio, select
from prism.pack_ui import PackDesk, material_path


def wait(ready):
    end = time.monotonic() + 10
    while not ready():
        QApplication.processEvents()
        time.sleep(0.005)
        if time.monotonic() >= end:
            pytest.fail("Workbench did not complete")
    QApplication.processEvents()


@pytest.fixture()
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("PRISM_NO_UPDATE", "1")
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(THEME)
    art = Image.new("RGBA", (16, 16), (125, 40, 0, 255))
    original = codec.build_mat([art], "rgb565", mips=4)
    mat = tmp_path / "skin.mat"
    mat.write_bytes(original.to_bytes())
    package = tmp_path / "model.gob"
    ops.pack(str(package), {"3do/mat/skin.mat": str(mat)})
    window = Studio(str(package))
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    try:
        assert window.output.to_bytes() == mat.read_bytes()
        yield window
    finally:
        window.changed = False
        window.close()


def hidden(tool):
    tool.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    tool.show()
    QApplication.processEvents()
    return tool


def test_one_mip_copy_is_bound_to_preview(studio, tmp_path):
    from prism.mip_ui import MipDesk

    studio.mip.setCurrentIndex(1)
    d = hidden(MipDesk(studio))
    try:
        assert (d.before.size, d.mip.value()) == ((8, 8), 1)
        src = tmp_path / "new.png"
        Image.new("RGB", (8, 8), "blue").save(src)
        d.image.setText(str(src))
        d.preview()
        wait(lambda: not d.busy)
        assert d.result and d.canvas.mode == "Wipe" and d.save_button.isEnabled()
        assert d.result.image(0, 1).getpixel((0, 0))[:3] == (0, 0, 255)
        original = d.result.to_bytes()
        Image.new("RGB", (8, 8), "green").save(src)
        out = tmp_path / "updated.mat"
        d.save_to(str(out))
        assert out.read_bytes() == original
        assert d.last["sha256"] == digest(original)
        assert studio.output.to_bytes() == (tmp_path / "skin.mat").read_bytes()
        d.mip.setValue(2)
        assert not d.result and not d.save_button.isEnabled()
        d.preview()
        wait(lambda: not d.busy)
        assert not d.result and "Size mismatch" in d.info.text()
    finally:
        d.close()


def test_pack_lookup_uses_original_after_edit(studio, tmp_path):
    select(studio.format, "rgba1555")
    wait(lambda: studio.output)
    assert studio.output.format == "rgba1555"
    d = hidden(PackDesk(studio))
    try:
        assert d.path.text() == "3do/mat/skin.mat"
        assert material_path(r"D:\work\mat\tech\art.MAT", "x") == "mat/tech/art.MAT"
        assert material_path("edit.3do", "My art.png") == "mat/My_art.mat"
        assert d.base.format == "rgb565"
        normal = tmp_path / "normal.png"
        Image.new("RGB", (16, 16), (128, 128, 255)).save(normal)
        d.maps["normal"].setText(str(normal))
        d.factor["roughness_factor"].setText("0.3")
        d.factor["albedo_factor"].setText("1 0 1 1")
        dest = str(tmp_path / "enhanced")
        d.generate(dest, False)
        wait(lambda: not d.busy)
        assert d.last and d.picture, d.info.text()
        assert d.last["base_sha256"] == digest((tmp_path / "skin.mat").read_bytes())
        assert d.last["lookup"]["matches"][0]["match"] == "signature"
        assert d.picture.getpixel((0, 0))[1] == 0
        assert d.last["lookup"]["maps"] == 2
        d.wipe.setChecked(True)
        select(d.channel, "normal")
        d.preview()
        wait(lambda: not d.busy)
        assert d.canvas.mode == "Wipe"
        assert d.picture.getpixel((1, 1))[:3] == (128, 128, 255)
        report = d.last
        select(d.channel, "emissive")
        d.preview()
        wait(lambda: not d.busy)
        assert "absent" in d.info.text()
        assert d.last is report and d.details.isEnabled()
        assert d.picture is None and d.canvas.im is None
        select(d.channel, "lit")
        d.preview()
        wait(lambda: not d.busy)
        assert d.picture and "absent" not in d.info.text()
        d.inspect()
        wait(lambda: not d.busy)
        assert d.last["ok"] and d.last["matches"][0]["match"] == "signature"
        target = tmp_path / "fallback.mat"
        d.bake_to(str(target))
        wait(lambda: not d.busy)
        assert "normal" in d.last["lost_channels"]
        d.compare_loaders()
        wait(lambda: not d.busy)
        assert d.last["targets"]["fork"]["complete"]
        assert not d.last["targets"]["openjk"]["valid"]
        assert "Incompatible" in d.coverage_rows["openjk"].text()
        d.zone_to(str(tmp_path / "ZoneTest"))
        wait(lambda: not d.busy)
        assert (
            d.last["verified"] == 1
            and d.last["members"][0]["name"] == "3do/mat/skin.mat"
        )
        assert "normal" in d.last["lost_channels"]
        d.tabs.setCurrentIndex(0)
        assert codec.read_mat(target).image(0).getpixel((1, 1))[1] == 0
        select(d.target, "openjk")
        assert "normal" not in d.settings() and "roughness_factor" not in d.settings()
        d.trial()
        wait(lambda: not d.busy)
        assert d.last["lookup"]["maps"] == 1
        select(d.target, "jkgfxmod")
        assert d.mips.isChecked()
        d.trial()
        wait(lambda: not d.busy)
        assert d.last["lookup"]["signatures"] == 4
        select(d.target, "jkzone")
        assert d.matching.count() == 1 and d.settings()["matching"] == "path"
        d.trial()
        wait(lambda: not d.busy)
        assert "saber19" in d.info.text()
        d.path.setText("3do/mat/bry_e11.mat")
        d.trial()
        wait(lambda: not d.busy)
        assert d.last["lookup"]["matches"][0]["match"] == "path", d.info.text()
    finally:
        d.close()


def test_library_to_sparse_overlay(studio, tmp_path):
    from prism.library_ui import LibraryDesk, RebuildDesk

    d = hidden(LibraryDesk(studio))
    workspace = tmp_path / "export"
    try:
        d.bounds["min_mips"].setValue(4)
        d.search()
        wait(lambda: not d.busy)
        assert d.names() == ["3do/mat/skin.mat"]
        d.table.selectRow(0)
        assert d.send.isEnabled()
        d.export_to(str(workspace))
        wait(lambda: not d.busy)
        assert d.last["count"] == 1, d.info.text()
    finally:
        d.close()
    r = hidden(RebuildDesk(studio))
    try:
        r.folder.setText(str(workspace))
        r.start(None)
        wait(lambda: not r.busy)
        assert r.last["byte_exact"] == 1 and not r.last["selected"]
        Image.new("RGB", (2, 2), "gold").save(
            workspace / "00000-skin/texture-000-mip-03.png"
        )
        path = tmp_path / "skin-override.gob"
        r.start(str(path))
        wait(lambda: not r.busy)
        assert path.is_file() and r.last["verified"] == 1, r.info.text()
        assert ops.browse(str(path))["total"] == 1
    finally:
        r.close()


def test_palette_choice_history_thumbnails_and_navigation(studio, tmp_path):
    from prism.archives import write_archive
    from prism.browser_ui import _small
    from prism.core import palette_for
    from prism.gui import USER

    pal1 = codec.Palette(tuple((i, i, i) for i in range(256)), bytes(range(256)) * 64)
    pal2 = codec.Palette(
        tuple((255, 0, 255) for i in range(256)), bytes(range(256)) * 64
    )
    mat = codec.build_mat(
        [Image.new("RGB", (16, 8), (42, 42, 42))], "indexed", palette=pal1
    )
    archive = tmp_path / "level.gob"
    write_archive(
        archive,
        {
            "misc/cmp/dflt.cmp": pal2.to_bytes(),
            "misc/cmp/01test.cmp": pal1.to_bytes(),
            "mat/01door.mat": mat.to_bytes(),
            "mat/01tile.mat": mat.to_bytes(),
            "mat/embedded.mat": codec.build_mat(
                [mat.image(0, palette=pal1)], "indexed", palette=pal1, embedded=True
            ).to_bytes(),
        },
    )
    studio.open_paths([str(archive)])
    wait(lambda: studio.pal_ref.endswith("01test.cmp") and not studio.browser.guessing)
    assert (
        studio.pal.colors == palette_for(str(archive) + "::misc/cmp/01test.cmp").colors
    )
    studio.light.setValue(24)
    studio.canvas.fit(2.5)
    studio.choose(studio.files.item(1))
    assert studio.light.value() == 24 and studio.canvas.zoom == 2.5
    studio.palettes.setCurrentIndex(
        studio.palettes.findData(str(archive) + "::misc/cmp/dflt.cmp")
    )
    studio.choose_palette()
    assert not studio.auto_cmp.isChecked()
    studio.choose(studio.files.item(2))
    assert studio.pal is None and studio.original.palette.colors == pal1.colors
    studio.choose(studio.files.item(0))
    assert studio.pal_ref.endswith("dflt.cmp")
    studio.visible_icons()
    wait(lambda: studio.files.item(1).data(USER + 1) == studio.pal_ref)
    thumb = studio.files.item(1).icon().pixmap(36, 36).toImage()
    assert not thumb.isNull() and thumb.pixelColor(thumb.rect().center()).red() == 255
    assert studio.canvas.indices == mat.textures[0].levels[0]
    from prism.palette_ui import PaletteDesk

    d = hidden(PaletteDesk(studio))
    try:
        wait(lambda: not d.busy)
        assert d.selected()[0]["name"] == "01test.cmp"
        d.table.selectAll()
        assert d.make.isEnabled()
        fit = tmp_path / "fitted"
        d.strict.setChecked(False)
        d.fit_to(str(fit))
        wait(lambda: not d.busy)
        assert len(d.last["scenes"]) == 2, d.info.text()
        assert (fit / "01door.mat").exists()
        d.table.selectRow(0)
        d.apply()
        assert studio.pal_ref.endswith("01test.cmp")
    finally:
        d.close()
    settings = studio.preferences
    assert settings.recent("archives")[0] == str(archive)
    settings.record(str(tmp_path))
    settings.populate()
    assert len(settings.recent("folders")) == 1
    settings.remember.setChecked(False)
    settings.record(str(archive))
    assert not settings.recent("folders") and not settings.recent("archives")
    big = codec.build_mat(
        [Image.new("RGBA", (2048, 512), (255, 0, 0, 255))], "rgba5551"
    )
    small = _small(big.to_bytes(), "x.mat", None)
    assert small.size == (64, 16) and small.getpixel((0, 0)) == (255, 0, 0, 255)


def test_mask_and_reviewed_repairs(studio, tmp_path):
    from prism.material_ui import MaskDesk, RepairDesk

    m = hidden(MaskDesk(studio))
    try:
        mask = tmp_path / "mask.png"
        im = Image.new("L", (16, 16), 0)
        im.putpixel((2, 4), 255)
        im.save(mask)
        m.mask.setText(str(mask))
        m.compute()
        wait(lambda: not m.busy)
        assert m.result and m.write.isEnabled(), m.info.text()
        select(m.mode, "mask")
        assert m.canvas.im.getpixel((2, 4))[0] == 255
        assert m.canvas.im.getpixel((1, 1))[0] == 0
        m.threshold.setValue(14)
        assert not m.write.isEnabled()
    finally:
        m.close()

    r = hidden(RepairDesk(studio))
    try:
        mat = tmp_path / "skin.mat"
        broken = tmp_path / "short.mat"
        broken.write_bytes(mat.read_bytes()[:-8])
        r.input.setText(str(broken))
        r.check()
        wait(lambda: not r.busy)
        assert r.plan["repairable"] == 1
        damaged = bytearray(broken.read_bytes())
        damaged[-1] ^= 1
        broken.write_bytes(damaged)
        dest = tmp_path / "fixed.mat"
        r.save_to(str(dest))
        wait(lambda: not r.busy)
        assert not dest.exists() and "changed" in r.info.text()
        r.check()
        wait(lambda: not r.busy)
        r.save_to(str(dest))
        wait(lambda: not r.busy)
        assert len(codec.read_mat(dest).textures[0].levels) == 3
        select(r.task, "alpha")
        alpha = tmp_path / "low.mat"
        alpha.write_bytes(codec.build_mat(studio.images, "rgba5551").to_bytes())
        r.input.setText(str(alpha))
        r.check()
        wait(lambda: not r.busy)
        assert r.plan["to"] == "rgba1555"
        high = tmp_path / "high.mat"
        r.save_to(str(high))
        wait(lambda: not r.busy)
        assert codec.read_mat(high).format == "rgba1555"
    finally:
        r.close()
