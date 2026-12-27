"""Compare suggested CMPs visually or fit one MAT for several selected scenes."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFileDialog, QSlider

from . import library, multicmp
from .core import palette_for
from .library_ui import PALETTE_FILES, PICK_ARCHIVE, table
from .recipes import stem
from .tool_ui import Workbench, captured_palette, note, panel, row
from .widgets import Canvas, button, label


def _fit(mat, filename, pal, dest, targets, strict, cel):
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / (stem(filename) + ".mat")
        src.write_bytes(mat.to_bytes())
        result = multicmp.fit_palettes(
            str(src), captured_palette(tmp, pal), dest, targets, strict, cel
        )
    with Image.open(Path(dest) / "comparison.png") as im:
        return result, im.convert("RGBA")


class PaletteDesk(Workbench):
    def __init__(self, owner):
        if not owner.output or owner.output.bpp != 8 or not owner.output.textures:
            raise ValueError("Open an indexed texture first.")
        super().__init__(owner, "Scene colormaps", "CMP")
        self.base = owner.output
        self.cel = max(0, owner.frames.currentRow())
        self.pal = owner.pal or self.base.palette
        self.name = owner.name
        self.paths = list(
            dict.fromkeys(
                owner.candidates
                or [
                    owner.palettes.itemData(i) for i in range(1, owner.palettes.count())
                ]
            )
        )
        self.hint = note(
            "Rank by visible magenta, color collapse, edge contrast and filename. Lower scores are suggestions. The level determines the correct CMP."
        )
        self.body.addWidget(self.hint)
        left, col = panel()
        col.addLayout(
            row(
                button("Files…", self.files),
                button("Archive…", self.archive),
                button("Reset list", self.reset),
                None,
                button("Rank", self.rank),
            )
        )
        self.data, self.table = table(
            [("Colormap", "name"), ("Score", "score"), ("Pink %", "magenta_percent")]
        )
        self.table.setColumnWidth(1, 94)
        self.table.setSortingEnabled(False)
        self.table.selectionModel().selectionChanged.connect(self.refresh)
        col.addWidget(self.table, 1)
        self.strict = QCheckBox("Preserve fullbrights across scenes")
        self.strict.setChecked(True)
        col.addWidget(self.strict)
        col.addWidget(
            note(
                "Select several CMPs to reduce the worst color shift across their 64 light levels. Include the original CMP to keep it in the fit."
            )
        )
        self.choose = button("Use CMP", self.apply)
        self.make = button("Fit to selection…", self.save, "primary")
        col.addLayout(row(self.choose, self.make))
        right, view = panel()
        self.caption = note("", "good")
        view.addWidget(self.caption)
        self.canvas = Canvas()
        view.addWidget(self.canvas, 1)
        self.light = QSlider(Qt.Orientation.Horizontal)
        self.light.setRange(0, 63)
        self.light.setValue(owner.light.value())
        self.light.valueChanged.connect(self.repaint_preview)
        self.shade = label("63", "mono")
        self.wipe = QCheckBox("Wipe")
        self.wipe.setChecked(self.pal is not None)
        self.wipe.toggled.connect(self.repaint_preview)
        view.addLayout(
            row(
                self.wipe,
                label("Light", "muted"),
                (self.light, 1),
                self.shade,
                button("Fit", self.canvas.fit, "text"),
            )
        )
        self.metrics = note("Choose a suggested scene to compare it to the reference.")
        view.addWidget(self.metrics)
        self.body.addLayout(row((left, 5), (right, 6)), 1)
        self.current = None
        self.clear()
        if self.paths:
            self.rank()

    def clear(self):
        self.data.replace([])
        self.ranking = None
        self.current = None
        self.caption.setText("Reference   ·   " + self.name)
        self.repaint_preview()
        self.choose.setEnabled(False)
        self.make.setEnabled(False)
        self.message("Add palette files or a game archive to rank candidates.")

    def reset(self):
        self.paths = []
        self.clear()

    def files(self):
        paths = QFileDialog.getOpenFileNames(
            self, "Select candidate palettes", "", PALETTE_FILES
        )[0]
        if paths:
            self.paths = list(dict.fromkeys(self.paths + paths))
            self.rank()

    def archive(self):
        path = QFileDialog.getOpenFileName(
            self, "Add candidate archive", "", PICK_ARCHIVE
        )[0]
        if path:
            self.paths = list(dict.fromkeys(self.paths + [path]))
            self.rank()

    def rank(self):
        self.clear()
        if not self.paths:
            return
        doc, paths, cel, name = self.base, self.paths.copy(), self.cel, self.name
        self.submit(
            "Scoring visible palette entries…",
            lambda: library.rank_palettes(doc, name, paths, cel, 256, None),
            self.ranked,
        )

    def ranked(self, result):
        self.last = self.ranking = result
        self.data.replace(
            [
                r | {"name": Path(r["source"].split("::")[-1]).name}
                for r in result["ranked"]
            ]
        )
        self.table.selectRow(0)
        self.message(
            f"{len(result['ranked'])} candidates    ·    {result['visible']:,} visible pixels    ·    {len(result['issues'])} unreadable"
        )

    def selected(self):
        return [
            self.data.items[idx.row()]
            for idx in self.table.selectionModel().selectedRows()
        ]

    def refresh(self):
        rows = self.selected()
        self.choose.setEnabled(len(rows) == 1)
        self.make.setEnabled(
            1 <= len(rows) <= 32
            and self.pal is not None
            and self.pal.version == 30
            and bool(self.pal.lights)
            and self.base.kind == 2
        )
        if not rows:
            return
        first = rows[0]
        try:
            self.current = palette_for(first["source"])
            self.caption.setText(
                first["name"]
                if len(rows) == 1
                else f"{len(rows)} selected   ·   previewing {first['name']}"
            )
            self.metrics.setText(
                f"Magenta {first['magenta_percent']:.2f}%    ·    Collapsed colors {100 * first['color_collapse']:.2f}%    ·    Edge cost {first['edge_cost']:.3f}"
            )
            self.repaint_preview()
        except (ValueError, OSError) as exc:
            self.message(str(exc), True)

    def repaint_preview(self):
        pal = self.current or self.pal
        self.light.setEnabled(bool(pal and pal.lights))
        self.wipe.setEnabled(bool(self.current and self.pal))
        n = self.light.value() if self.light.isEnabled() else 63
        self.shade.setText(str(n))
        after = self.base.image(self.cel, palette=pal, light=n)
        before = self.base.image(
            self.cel, palette=self.pal, light=n if self.pal and self.pal.lights else 63
        )
        self.canvas.show_image(
            before,
            after,
            "Wipe" if self.wipe.isEnabled() and self.wipe.isChecked() else "Output",
            "RGBA",
            False,
        )

    def apply(self):
        if len(self.selected()) != 1:
            return
        try:
            self.owner.load_palette(self.selected()[0]["source"])
            self.owner.auto_cmp.setChecked(False)
            self.accept()
        except (ValueError, OSError) as exc:
            self.message(str(exc), True)

    def save(self):
        dest = self.destination("Fit to scene palettes", stem(self.name) + "-scenes")
        if dest:
            self.fit_to(dest)

    def fit_to(self, dest):
        scenes = [r["source"] for r in self.selected()]
        settings = (
            self.base,
            self.name,
            self.pal,
            dest,
            scenes,
            self.strict.isChecked(),
            self.cel,
        )

        def show(value):
            self.last, im = value
            self.current = None
            self.light.setEnabled(False)
            self.wipe.setEnabled(False)
            self.canvas.fit()
            self.canvas.show_image(im, im, "Output", "RGBA", False)
            self.caption.setText(
                f"Worst RGB error   ·   {self.last['worst_before']:.2f} → {self.last['worst_after']:.2f}"
            )
            self.metrics.setText(
                f"{self.last['changed_texels']:,} texels and {self.last['changed_fills']:,} fills remapped. Scroll to zoom into the comparisons."
            )
            self.message("Saved the fitted MAT, comparison and report in " + dest)

        self.submit(
            "Comparing 64 light levels per scene…", lambda: _fit(*settings), show
        )
