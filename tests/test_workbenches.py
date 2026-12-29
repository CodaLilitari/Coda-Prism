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
        r.type.setCurrentIndex(r.type.findData("archive"))
        assert r.level.text() == studio.library_path and r.relayout.isVisible()
        copy = tmp_path / "patched.gob"
        r.start(str(copy))
        wait(lambda: not r.busy)
        assert copy.is_file() and r.last["verified"] == 1, r.info.text()
        assert r.last["members"]["3do/mat/skin.mat"]["output_sha256"]
        assert (
            ops.inspect(f"{path}::3do/mat/skin.mat")["sha256"]
            == ops.inspect(f"{copy}::3do/mat/skin.mat")["sha256"]
        )
    finally:
        r.close()


def test_large_picture_verdict(studio, tmp_path):
    path = tmp_path / "wall.png"
    Image.radial_gradient("L").resize((512, 512)).convert("RGB").save(path)
    studio.changed = False
    studio.open_paths([str(path)])
    select(studio.profiles, "fork")
    wait(lambda: studio.output)
    assert studio.levels.currentData() == 0
    assert len(studio.output.textures[0].levels) == 1
    assert "Within profile" in studio.verdict.text()
    select(studio.levels, 4)
    wait(lambda: studio.output)
    assert studio.verdict.text() == "Grows with distance"
    assert studio.remark.text().startswith("Texture 0 grows with distance.")
    # It is a warning. The file can still be saved.
    assert studio.save.isEnabled()
    select(studio.profiles, "openjk")
    wait(lambda: studio.output)
    assert "Within profile" in studio.verdict.text()


def test_library_offers_to_redraw_mips(studio, tmp_path):
    from prism.library_ui import RebuildDesk

    workspace = tmp_path / "export"
    ops.export_library(str(studio.library_path), str(workspace))
    Image.new("RGB", (16, 16), "gold").save(
        workspace / "00000-skin/texture-000-mip-00.png"
    )
    r = hidden(RebuildDesk(studio))
    try:
        r.folder.setText(str(workspace))
        r.start(None)
        wait(lambda: not r.busy)
        assert r.last["edited"][0]["outdated_mips"][0]["kept"] == [1, 2, 3]
        assert "1 material keeps smaller mips" in r.info.text()
        assert "Redraw" in r.info.text()
        r.redraw.setChecked(True)
        assert r.last is None  # the check no longer matches the settings
        path = tmp_path / "gold.gob"
        r.start(str(path))
        wait(lambda: not r.busy)
        assert path.is_file() and r.last["edited"][0]["redrawn_mips"], r.info.text()
        assert "keeps" not in r.info.text()
    finally:
        r.close()
    doc = codec.read_mat(ops.archives.read_bytes(f"{path}::3do/mat/skin.mat"))
    assert doc.image(0, 3).getpixel((0, 0)) == doc.image(0, 0).getpixel((0, 0))


@pytest.mark.parametrize("answer", ["Yes", "No", "Cancel"])
def test_rebuild_asks_about_smaller_mips(studio, tmp_path, monkeypatch, answer):
    from prism import gui

    folder, out = tmp_path / "edit", tmp_path / "new.mat"
    ops.unpack(str(tmp_path / "skin.mat"), str(folder))
    asked, reports = [], []

    def question(*args):
        asked.append(args[2])
        return getattr(gui.QMessageBox.StandardButton, answer)

    monkeypatch.setattr(
        gui.QFileDialog, "getExistingDirectory", lambda *a, **k: str(folder)
    )
    monkeypatch.setattr(
        gui.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), "")
    )
    monkeypatch.setattr(gui.QMessageBox, "question", question)
    monkeypatch.setattr(studio, "show_report", lambda title, data: reports.append(data))
    monkeypatch.setattr(studio, "fail", lambda e: pytest.fail(str(e)))
    studio.rebuild()
    assert not asked and reports.pop()["byte_exact"]  # nothing repainted
    out.unlink()
    Image.new("RGB", (16, 16), "gold").save(folder / "texture-000-mip-00.png")
    studio.rebuild()
    assert len(asked) == 1 and "3 smaller mips" in asked[0]
    if answer == "Cancel":
        assert not reports and not out.exists()
    else:
        key = "redrawn_mips" if answer == "Yes" else "outdated_mips"
        assert reports[0][key][0]["kept"] == [1, 2, 3] and out.is_file()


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


def test_desktop_color_authoring(studio, tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QInputDialog

    from prism.color_ui import ColorDesk

    source = tmp_path / "blue.cmp"
    op = ops.edit_palette(str(source), edits={"101": "89c8ee"}, blend_percent=35)
    studio.load_palette(str(source))
    original = studio.pal
    tool = hidden(ColorDesk(studio))
    try:
        QTest.mouseClick(
            tool.master, Qt.MouseButton.LeftButton, pos=tool.master.cell(100).center()
        )
        QTest.keyClick(tool.master, Qt.Key.Key_Right)
        assert tool.index.value() == 101 and tool.hex.text() == "#89C8EE"
        tool.hex.setText("5555FF")
        assert tool.apply_hex()
        tool.level.setValue(12)
        tool.target.setValue(2)
        tool.set_cell()
        assert tool.current.lights[12 * 256 + 101] == 2
        tool.clear_cell()
        assert tool.current.lights == original.lights
        tool.relight.setChecked(True)
        tool.locked.setChecked(True)
        assert tool.current.lights[101::256] == bytes([101]) * 64
        path = tmp_path / "copy.cmp"
        tool.write(str(path))
        wait(lambda: not tool.busy)
        edited = codec.read_cmp(path)
        assert tool.last["changed_indices"] == [101]
        assert edited.colors[101] == (85, 85, 255)
        assert edited.blend == original.blend
        assert (
            studio.pal is original and studio.palettes.findData(str(path.resolve())) > 0
        )
        assert digest(source.read_bytes()) == op["sha256"]
        tool.new()
        assert tool.current.colors[101] == (0, 0, 0)
        assert tool.relight.isChecked() and not tool.relight.isEnabled()
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog

        monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#EF825C"))
        tool.fill()
        assert tool.current.colors == ((239, 130, 92),) * 256
        tool.hex.setText("#ABCDEF")
        tool.hex.editingFinished.emit()
        assert tool.colors[0] == (171, 205, 239)
        tool.reset()
        assert set(tool.colors) == {(0, 0, 0)}
    finally:
        tool.close()
    studio.black.setChecked(True)
    assert studio.options().black
    studio.black.setChecked(False)
    wait(lambda: studio.output is not None)
    out = tmp_path / "bitmap"
    notices = []
    monkeypatch.setattr(studio, "destination", lambda *args: str(out))
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: (args[3][3], True))
    monkeypatch.setattr(studio, "show_report", lambda t, r: notices.append(r))
    monkeypatch.setattr(studio, "fail", lambda msg: pytest.fail(str(msg)))
    studio.stage("jkpaint")
    assert notices[-1]["levels"] == 4 and len(list(out.glob("*.bmp"))) == 4


def test_sequence_editor_and_independent_mip(studio, tmp_path):
    from PySide6.QtTest import QTest

    from prism.mip_ui import MipDesk
    from prism.sequence_ui import SequenceDesk

    path = tmp_path / "repeat.mat"
    d = hidden(SequenceDesk(studio))
    try:
        d.duplicate()
        d.levels.setValue(2)
        assert d.save_button.isEnabled() and d.last["bindings"] == [0, 0]
        d.source.selectAll()
        QTest.keyClicks(d.source, "0 8")
        assert not d.save_button.isEnabled()
        d.apply()
        assert not d.save_button.isEnabled()
        d.source.setText("0,0")
        d.apply()
        d.write(str(path))
        wait(lambda: not d.busy)
        assert d.last["sha256"] == digest(path.read_bytes())
    finally:
        d.close()
    mat = codec.read_mat(path)
    assert len(mat.textures[0].levels) == 2
    studio.load(str(path), path.name, [mat.image(i) for i in range(2)], mat)
    studio.frames.setCurrentRow(1)
    edit = hidden(MipDesk(studio))
    try:
        edit.append.setChecked(True)
        edit.detach.setChecked(True)
        assert edit.detach.isEnabled() and not edit.mip.isEnabled()
        assert edit.before.size == (4, 4) and not edit.export_button.isEnabled()
        image = tmp_path / "tiny.png"
        Image.new("RGB", (4, 4), "lime").save(image)
        edit.image.setText(str(image))
        edit.preview()
        wait(lambda: not edit.busy)
        assert edit.last["affected_cels"] == [1], edit.info.text()
        assert edit.last["detached"] and edit.last["appended"]
        copy = tmp_path / "unique.mat"
        edit.save_to(str(copy))
        updated = codec.read_mat(copy)
        assert [len(t.levels) for t in updated.textures] == [2, 3]
        assert updated.textures[0] == mat.textures[0]
        assert updated.image(1, 2).getpixel((0, 0)) == (0, 255, 0, 255)
    finally:
        edit.close()


def test_16bit_preview_and_proof(studio, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    src = Image.new("RGBA", (8, 8), (24, 255, 230, 255))
    src.putpixel((0, 0), (255, 0, 0, 0))
    mat = codec.build_mat([src], "rgba5551")
    studio.load(None, "low.mat", [mat.image()], mat)
    studio.mode.setCurrentText("JK wipe")
    assert studio.canvas.mode == "Wipe" and studio.delta.text() == "−63  /  +1 px"
    studio.mode.setCurrentText("Visibility")
    assert not studio.channel.isEnabled()
    path = tmp_path / "proof.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    studio.save_png()
    with Image.open(path) as image:
        assert image.getpixel((1, 1))[:3] == (255, 128, 72)
        assert image.getpixel((0, 0))[:3] == (87, 224, 238)
    studio.mode.setCurrentText("JK upload")
    assert studio.channel.isEnabled()
    studio.channel.setCurrentText("Alpha")
    path = tmp_path / "alpha.png"
    studio.save_png()
    with Image.open(path) as image:
        assert image.getpixel((1, 1)) == 0 and image.getpixel((0, 0)) == 255


def test_explicit_replacement_backups(studio, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from prism.browser_ui import desktop_save

    dest = tmp_path / "saved.mat"
    old = (tmp_path / "skin.mat").read_bytes()
    changed = codec.solid_mat([12]).to_bytes()
    assert not studio.preferences.backup.isChecked()
    assert desktop_save(dest, changed, False) is None
    studio.preferences.backup.setChecked(True)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(dest), ""))
    studio.save_mat()
    backup = next(tmp_path.glob("saved.mat.*.bak"))
    assert backup.read_bytes() == changed and dest.read_bytes() == old
    assert backup.name in studio.status.text()
    assert desktop_save(dest, old, True) is None
    dest.write_bytes(changed)
    assert desktop_save(dest, old, True) == backup
    dest.write_bytes(changed)
    backup.write_bytes(b"keep this")
    with pytest.raises(ValueError, match="backup path"):
        desktop_save(dest, old, True)
    assert dest.read_bytes() == changed and backup.read_bytes() == b"keep this"


@pytest.mark.parametrize(
    "wire,key",
    [("jkdf2", "jk"), ("ijim", "indy"), ("mots", "mots"), ("droidworks", "droid")],
)
def test_red_profile_is_bound_to_review(studio, tmp_path, wire, key):
    from prism import archives, droid

    original = (
        droid.load_part("sample:iris").base.to_bytes()
        if key == "droid"
        else (tmp_path / "skin.mat").read_bytes()
    )
    dest = tmp_path / "generic.gob"
    tag = "misc/prism/profile.txt"
    archives.write_archive(
        dest, {"3do/mat/generic.mat": original, tag: (wire + "\n").encode()}
    )
    result = ops.browse(str(dest))
    assert result["review_profile"] == key and result["total"] == 1
    studio.preferences.keep_output.setChecked(False)
    studio.open_paths([str(dest)])
    assert studio.profiles.currentData() == key
    assert studio.original.to_bytes() == original
    studio.examples()
    assert not studio.review_profile
    for idx, bad in enumerate((b"custom\n", b"../x\n", b"ijim\nextra", b"i" * 4096)):
        extra = archives.write_archive(
            tmp_path / f"other-{idx}.gob", {"mat/x.mat": original, tag: bad}
        )
        assert not ops.browse(str(extra)).get("review_profile")


def test_red_droid_review_in_studio(studio, tmp_path):
    from prism import archives, droid
    from prism.droid_ui import DroidDesk

    doc = droid.load_part("sample:iris")
    kit = archives.write_archive(
        tmp_path / "color review.gob",
        {
            "parts/mat/iriscolor.mat": doc.variant.to_bytes(),
            "misc/cmp/preview.cmp": doc.scene.to_bytes(),
            "parts/mat/iris.mat": doc.base.to_bytes(),
            "misc/textures.cmp": doc.palette.to_bytes(),
        },
    )
    studio.preferences.keep_output.setChecked(False)
    studio.open_paths([str(kit)])
    assert studio.ref.endswith("::parts/mat/iriscolor.mat")
    assert not studio.browser.guessing
    wait(lambda: studio.output)
    assert studio.profiles.currentData() == "droid"
    assert studio.pal_ref.endswith("::misc/cmp/preview.cmp")
    desk = hidden(DroidDesk(studio))
    try:
        wait(lambda: not desk.busy)
        assert desk.part and desk.part.name == "iris.mat"
        assert desk.part.inputs["scene"]["source"] == studio.pal_ref
        assert desk.part.inputs["palette"]["source"].endswith("::misc/textures.cmp")
        assert desk.part.inputs["mask"]["source"] == studio.ref
    finally:
        desk.close()


def test_droid_picker_and_export(studio, tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    from prism.droid_ui import DroidDesk

    studio.ref = None
    studio.library_path = None
    desk = DroidDesk(studio)
    desk.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    desk.show()
    monkeypatch.setattr(desk, "confirm", lambda: True)
    try:
        wait(lambda: not desk.busy)
        assert desk.part and desk.list.count() == 5, desk.info.text()
        assert desk.part.name == "iris.mat"
        desk.canvas.grab()
        rect = desk.canvas.box
        center = rect.center()
        QTest.mouseClick(desk.canvas, Qt.MouseButton.LeftButton, pos=center)
        assert desk.index == 241
        QTest.mouseClick(
            desk.canvas,
            Qt.MouseButton.LeftButton,
            pos=center + QPoint(round(0.314 * rect.width()), 0),
        )
        assert desk.index == 246
        QTest.mouseClick(
            desk.chips, Qt.MouseButton.LeftButton, pos=desk.chips.cell(253).center()
        )
        assert desk.edits == {246: 253} and desk.value.value() == 253
        desk.value.setValue(241)
        assert desk.last["merged_regions"] == {"241": [241, 246]}
        desk.revert.click()
        assert desk.edits == {246: 253}
        desk.cel.setValue(2)
        desk.light.setValue(26)
        for mode in ("Base", "Original", "Mask", "Region", "Wipe", "Painted"):
            desk.mode.setCurrentText(mode)
            assert desk.canvas.im.size == (256, 256)
        expected = desk.canvas.im.tobytes()
        desk.flat.setChecked(True)
        dest = tmp_path / "painted kit"
        desk.write(str(dest))
        wait(lambda: not desk.busy)
        assert desk.saved_edits == desk.edits and desk.last["changed_mask_pixels"] > 0
        assert (dest / "standalone/iris.mat").is_file()
        with Image.open(dest / "painted/0002.png") as f:
            assert expected == f.convert("RGBA").tobytes()
        desk.reset()
        monkeypatch.setattr(desk, "confirm", lambda: False)
        desk.select_part(desk.list.item(1))
        assert desk.part.name == "iris.mat" and not desk.busy
        monkeypatch.setattr(desk, "confirm", lambda: True)
        desk.select_part(desk.list.item(1))
        wait(lambda: not desk.busy)
        assert desk.part.name == "tidal.mat" and not desk.edits
        desk.origin.setText(str(dest))
        assert not desk.save_button.isEnabled() and not desk.list.isEnabled()
        desk.origin.setText("sample:all")
        assert desk.save_button.isEnabled() and desk.list.isEnabled()
        desk.origin.setText(str(dest))
        desk.scan()
        wait(lambda: not desk.busy)
        assert desk.part.name == "iris.mat" and desk.list.count() == 1
        assert (
            desk.part.labels
            == codec.read_mat(dest / "parts/mat/iriscolor.mat").textures[0].levels[0]
        )
    finally:
        wait(lambda: not desk.busy)
        monkeypatch.setattr(desk, "confirm", lambda: True)
        desk.reject()


def test_report_copies_only_verified_indy_arguments(studio, monkeypatch):
    import json
    from unittest.mock import Mock

    from PySide6.QtWidgets import QDialog, QPushButton

    clipboard = Mock()
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    seen = []

    def inspect_dialog(dialog):
        buttons = [
            b
            for b in dialog.findChildren(QPushButton)
            if b.text() == "Copy Indy test arguments"
        ]
        seen.append(len(buttons))
        if buttons:
            clipboard.setText.assert_not_called()
            buttons[0].click()

    monkeypatch.setattr(QDialog, "exec", inspect_dialog)
    sha = "8e" * 32
    payload = {"tool": "indy_run", "arguments": {"level_sha256": sha}}
    report = {
        "openjedaii": payload,
        "sha256": sha,
        "written": True,
        "output": "private.cnd",
    }
    studio.show_report("Plain report", {})
    studio.show_report("Dry run", report | {"written": False})
    studio.show_report("Wrong build", report | {"sha256": "4" * 64})
    studio.show_report("Actual build", report)
    assert seen == [0, 0, 0, 1]
    clipboard.setText.assert_called_once()
    assert json.loads(clipboard.setText.call_args.args[0]) == {"level_sha256": sha}

    clipboard.reset_mock()
    args = {"level_sha256": sha, "level": "16_jep.cnd"}
    for bad in (
        args | {"level": "unknown.cnd"},
        args | {"level": "ndy/16_jep.cnd"},
        args | {"level": ["16_jep.cnd"]},
        args | {"file": "private.cnd"},
        args | {"keys": []},
    ):
        studio.show_report(
            "Noncanonical", report | {"openjedaii": payload | {"arguments": bad}}
        )
    assert seen[-5:] == [0] * 5
    studio.show_report("Jeep", report | {"openjedaii": payload | {"arguments": args}})
    clipboard.setText.assert_called_once()
    assert json.loads(clipboard.setText.call_args.args[0]) == args


def test_patch_archive(studio, tmp_path, monkeypatch):
    from prism import archives
    from prism.patch_ui import PatchDesk

    desk = PatchDesk(studio)
    desk.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    monkeypatch.setattr(desk, "confirm", lambda: True)
    desk.show()
    try:
        wait(lambda: not desk.busy)
        assert desk.active == "3do/mat/skin.mat" and desk.use_current.isEnabled()
        assert desk.before.im.size == (16, 16) and not desk.export.isEnabled()
        desk.use_current.click()
        wait(lambda: not desk.busy)
        assert desk.after.im.size == (16, 16) and desk.queued
        desk.remove.click()
        assert not desk.queued and not desk.export.isEnabled()
        update = tmp_path / "new.mat"
        data = codec.build_mat([Image.new("RGB", (8, 4), "steelblue")]).to_bytes()
        update.write_bytes(data)
        desk.queue(str(update), from_file=True)
        wait(lambda: not desk.busy)
        update.write_bytes(b"changed since selection")
        assert desk.queued[desk.active] == data
        desk.only.click()
        assert desk.rows.rowCount() == 1
        desk.check.click()
        wait(lambda: not desk.busy)
        assert desk.last["dry_run"]
        out = tmp_path / "patch.gob"
        desk.run(str(out))
        wait(lambda: not desk.busy)
        assert desk.last["verified"] == 1 and desk.saved == desk.queued
        assert archives.read_bytes(f"{out}::3do/mat/skin.mat") == data
        assert archives.read_bytes(studio.ref) != (data)
        desk.path_field.setText(str(out))
        assert not desk.export.isEnabled()
        desk.load()
        wait(lambda: not desk.busy)
        assert not desk.queued
    finally:
        wait(lambda: not desk.busy)
        desk.reject()
