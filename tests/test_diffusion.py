import io

import pytest
from PIL import Image

from prism import codec
from prism import operations as ops
from prism.core import Options, encode


def test_diffusion_excludes_fullbright_and_key(tmp_path):
    # Keep only black + white as lit indices. Everything else is constant.
    ramp = bytearray(range(256))
    ramp[1:3] = bytes([0, 0])
    table = bytes(ramp) * 63 + bytes(range(256))
    colors = [(255, 0, 0), (0, 0, 0), (255, 255, 255)] + [(125, 125, 125)] * 253
    palette = codec.Palette(tuple(colors), table)
    img = Image.new("RGBA", (64, 64), (126, 126, 126, 255))
    img.putpixel((10, 8), (12, 245, 82, 0))
    pal = tmp_path / "clean.cmp"
    pal.write_bytes(palette.to_bytes())
    src = tmp_path / "alpha.png"
    img.save(src)
    out = tmp_path / "diffused.mat"
    report = ops.convert(
        [str(src)],
        str(out),
        format="indexed",
        palette=str(pal),
        fullbright="exclude",
        diffusion=True,
        key=0,
    )
    assert report["settings"]["diffusion"]
    tex = codec.read_mat(out).textures[0]
    data = tex.levels[0]
    assert set(data) == {0, 1, 2}
    assert data.count(0) == 1 and data[8 * 64 + 10] == 0
    assert 0.43 < data.count(2) / 4096 < 0.57
    img.putpixel((10, 8), (250, 0, 0, 0))
    same = codec.build_mat(
        [img], "indexed", palette=palette, fullbright="exclude", diffusion=True
    )
    assert same.textures[0].levels[0] == data
    with pytest.raises(ValueError, match="Floyd"):
        encode([img], Options(format="indexed", dither=True, diffusion=True), palette)
    with pytest.raises(ValueError, match="Floyd"):
        codec.build_mat([img], "rgb565", diffusion=True)


@pytest.mark.parametrize("ext", ["png", "bmp", "gif", "jpg", "tga", "tif", "webp"])
def test_export_formats(ext):
    im = Image.new("RGBA", (16, 16), (100, 50, 30, 255))
    im.putpixel((3, 7), (10, 51, 100, 0))
    data = ops.image_bytes(im, "cel." + ext)
    with Image.open(io.BytesIO(data)) as out:
        assert out.size == im.size
        if ext != "jpg":
            assert out.convert("RGBA").getpixel((3, 7))[3] == 0
            assert out.convert("RGBA").getpixel((0, 0))[3] == 255


def test_palette_and_output_locks(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    import time

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from prism.gui import Studio, select
    from prism.pack_ui import PackDesk

    monkeypatch.setenv("PRISM_NO_UPDATE", "1")
    monkeypatch.setenv("PRISM_PREFERENCES", str(tmp_path / "prefs.ini"))
    app = QApplication.instance() or QApplication([])

    def wait_for_output():
        end = time.monotonic() + 8
        while not w.output:
            app.processEvents()
            if time.monotonic() > end:
                pytest.fail(w.remark.text())
            time.sleep(0.005)

    pal1 = codec.Palette(tuple((n, n, n) for n in range(256)), bytes(range(256)) * 64)
    pal2 = codec.Palette(tuple(reversed(pal1.colors)), bytes(range(256)) * 64)
    refs = []
    for n, pal in enumerate((pal1, pal2)):
        ref = tmp_path / f"scene{n}.cmp"
        ref.write_bytes(pal.to_bytes())
        refs.append(str(ref))
    im = Image.new("RGB", (16, 16), (73, 73, 73))
    src = tmp_path / "indexed.mat"
    src.write_bytes(codec.build_mat([im], "indexed", palette=pal1).to_bytes())
    w = Studio(str(src))
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.show()
    try:
        w.load_palette(refs[0])
        assert w.keep_source.isEnabled()
        w.keep_source.setChecked(True)
        w.load_palette(refs[1])
        wait_for_output()
        assert w.output.textures[0].levels[0][0] == 182
        assert w.prepared[0].getpixel((0, 0))[0] == 73
        assert w.canvas.output.getpixel((0, 0))[0] == 73
        d = PackDesk(w)
        assert d.colors.colors == pal1.colors
        d.close()
        w.reset()
        assert w.pal_ref == refs[0] and w.output.to_bytes() == src.read_bytes()
        assert w.canvas.fuchsia is False
        w.preferences.fuchsia.setChecked(True)
        assert w.canvas.fuchsia and not w.changed
        assert w.output.to_bytes() == src.read_bytes()
        w.preferences.keep_output.setChecked(True)
        im.save(tmp_path / "import.png")
        w.open_paths([str(tmp_path / "import.png")])
        wait_for_output()
        assert w.output.format == "indexed" and len(w.output.textures[0].levels) == 1
        select(w.dither, "diffusion")
        wait_for_output()
        assert w.options().diffusion
        select(w.format, "rgb565")
        wait_for_output()
        assert not w.options().diffusion
    finally:
        w.changed = False
        w.close()
