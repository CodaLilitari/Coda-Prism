"""Exercise only the application's own widgets. Never opens a dialog or uses desktop input."""

import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from prism import codec
from prism import operations as ops
from prism.gui import THEME, Studio, select


def test_studio(tmp_path):
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(THEME)
    w = Studio()
    problems = []
    w.fail = lambda e: problems.append(str(e))
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    w.resize(1160, 710)
    w.show()

    def wait():
        until = time.time() + 7
        while not w.output and time.time() < until:
            app.processEvents()
            time.sleep(0.01)
        assert w.output, (w.remark.text(), problems)
        app.processEvents()

    try:
        wait()
        assert w.output.format == "rgb565" and len(w.output.cels) == 4
        assert w.width() <= 1160
        w.step()
        w.mode.setCurrentIndex(2)
        w.tile.setChecked(True)
        w.mip.setCurrentIndex(2)
        assert w.canvas.im.size == (64, 64) and w.frames.currentRow() == 1
        app.processEvents()
        screen = w.canvas.grab().toImage()
        # A tiled wipe must preserve previously painted source tiles.
        box = w.canvas.box
        ratio = screen.devicePixelRatio()
        for x in (1, 5):
            for y in (1, 3, 5):
                color = screen.pixelColor(
                    int((box.x() + x * box.width() / 6) * ratio),
                    int((box.y() + y * box.height() / 6) * ratio),
                )
                assert color.blue() > 75, color.name()
        w.shift(-1)
        wait()
        w.undo()
        wait()
        assert w.changed
        w.reset()
        path = tmp_path / "reactor.png"
        w.images[0].save(path)
        pal = str(tmp_path / "studio.cmp")
        ops.make_palette(str(path), pal)
        cmp = codec.read_cmp(pal)
        from prism.lightdesk import LightDesk

        desk = LightDesk(w, cmp, "Test CMP", 27)
        desk.light.setValue(13)
        assert "Level 13" in desk.txt.text() and desk.bar.pixmap().width() == 640
        desk.close()
        mat = codec.build_mat(w.images[:2], "indexed", palette=cmp, mips=3)
        source = tmp_path / "a.mat"
        source.write_bytes(mat.to_bytes())
        w.open_paths([str(source)])
        wait()
        assert w.output.to_bytes() == source.read_bytes()
        w.shift(1)
        w.load_palette(pal)
        wait()
        assert w.images[0].tobytes() == mat.image(1, palette=cmp, light=None).tobytes()
        select(w.format, "rgb565")
        w.undo()
        wait()
        assert w.output.format == "rgb565"
        w.reset()
        w.light.setValue(19)
        assert w.canvas.im.tobytes() == mat.image(0, palette=cmp, light=19).tobytes()
        w.reset()
        broken = tmp_path / "bad.mat"
        broken.write_bytes(b"")
        other = tmp_path / "other.cmp"
        other.write_bytes(Path(pal).read_bytes())
        w.open_paths([str(broken), str(other)])
        assert len(problems) == 1 and w.pal_ref == pal and w.ref == str(source)
        assert w.files.currentRow() == -1
    finally:
        w.changed = False
        w.close()
