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
        select(d.channel, "lit")
        d.inspect()
        wait(lambda: not d.busy)
        assert d.last["ok"] and d.last["matches"][0]["match"] == "signature"
        target = tmp_path / "fallback.mat"
        d.bake_to(str(target))
        wait(lambda: not d.busy)
        assert "normal" in d.last["lost_channels"]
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
