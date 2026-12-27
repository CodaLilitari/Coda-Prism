"""Plan a native cel order with a preview of each physical binding."""

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QFileDialog, QListWidget, QListWidgetItem

from . import sequence
from .core import PROFILES, save_bytes
from .library_ui import integer
from .recipes import stem
from .tool_ui import Workbench, line, note, panel, row
from .widgets import Canvas, button, combo, label


class SequenceDesk(Workbench):
    def __init__(self, owner):
        if (
            not owner.output
            or owner.output.kind not in (0, 2)
            or owner.output.version != 50
        ):
            raise ValueError("Choose a v50 MAT with an external palette.")
        super().__init__(owner, "Cel sequence", "NATIVE MAT")
        self.mat = owner.output
        self.pal = owner.pal or self.mat.palette
        self.name = stem(owner.name)
        self.profile = owner.profiles.currentData()
        self.order = []
        self.preview = None
        self.textures = combo(
            [
                ("Keep original texture table", "keep"),
                ("Remove unused textures", "compact"),
                ("Independent texture per cel", "independent"),
                ("Merge identical textures", "merge"),
            ]
        )
        self.textures.setToolTip(
            "Keep, prune or rebuild the binding table. No stored pixels are re-encoded."
        )
        self.levels = integer(0, PROFILES[self.profile].levels, 0)
        self.levels.setSpecialValueText("All")
        self.levels.setMinimumWidth(84)
        self.levels.setToolTip(
            "Keep at most this many existing levels. The base counts as one."
        )
        self.save_button = button("Save sequence…", self.save, "primary")
        self.body.addLayout(
            row(
                label("Texture records", "muted"),
                (self.textures, 1),
                label("Mip cap", "muted"),
                self.levels,
                self.save_button,
            )
        )
        left, col = panel()
        self.list = QListWidget()
        self.list.setIconSize(QSize(48, 48))
        self.list.setSpacing(2)
        self.list.setAccessibleName("Output sequence")
        col.addLayout(
            row(label("SEQUENCE", "section"), None, button("Reset", self.reset))
        )
        col.addWidget(self.list, 1)
        col.addLayout(
            row(
                button("↑", lambda: self.shift(-1), "", "Move up"),
                button("↓", lambda: self.shift(1), "", "Move down"),
                button("Repeat", self.duplicate),
                button("Remove", self.remove),
                button("Reverse", self.reverse),
            )
        )
        self.source = line("0 1 2 1")
        self.source.setToolTip("Source cel numbers, starting at 0")
        col.addWidget(label("SOURCE ORDER   /   ZERO BASED", "section"))
        col.addLayout(row((self.source, 1), button("Apply", self.apply)))
        right, view = panel()
        self.summary = note("")
        self.image = Canvas()
        self.foot = note("")
        self.mip = integer(0, 30, 0)
        view.addLayout(
            row(
                label("Preview", "brand"),
                None,
                label("Mip", "muted"),
                self.mip,
                button("Fit", self.image.fit, "text"),
            )
        )
        view.addWidget(self.image, 1)
        view.addWidget(self.summary)
        view.addWidget(self.foot)
        self.body.addLayout(row((left, 4), (right, 6)), 1)
        self.list.currentRowChanged.connect(self.show_cel)
        self.mip.valueChanged.connect(self.show_cel)
        self.source.textEdited.connect(self.pending)
        self.source.returnPressed.connect(self.apply)
        self.textures.currentIndexChanged.connect(self.plan)
        self.levels.valueChanged.connect(self.plan)
        for b in self.findChildren(type(self.save_button)):
            b.setAutoDefault(False)
        self.reset()

    def pending(self):
        self.save_button.setEnabled(False)
        self.message("Apply the typed source order to preview and save it.")

    def reset(self):
        self.levels.setValue(0)
        self.textures.setCurrentIndex(2 if self.profile in ("indy", "grim") else 0)
        self.set_order(
            list(range(len(self.mat.cels))), max(0, self.owner.frames.currentRow())
        )

    def apply(self):
        try:
            order = [int(s) for s in self.source.text().replace(",", " ").split()]
        except ValueError:
            self.message("Enter source cel numbers separated by spaces.", True)
            return
        self.set_order(order, 0)

    def set_order(self, order, selected):
        if (
            not order
            or len(order) > max(len(self.mat.cels), PROFILES[self.profile].frames)
            or any(not 0 <= i < len(self.mat.cels) for i in order)
        ):
            self.pending()
            self.message(
                f"Choose up to {PROFILES[self.profile].frames} cels from 0 to {len(self.mat.cels) - 1}.",
                True,
            )
            return
        self.order = order
        self.source.setText(self.text())
        self.list.blockSignals(True)
        self.list.clear()
        for i, n in enumerate(order):
            item = QListWidgetItem(
                self.owner.frames.item(n).icon(), f"{i:02}     /     source {n:02}"
            )
            self.list.addItem(item)
        self.list.setCurrentRow(selected)
        self.list.blockSignals(False)
        self.plan()

    def text(self):
        return " ".join(map(str, self.order))

    def shift(self, step):
        i = self.list.currentRow()
        j = i + step
        if 0 <= j < len(self.order):
            order = self.order.copy()
            order[i], order[j] = order[j], order[i]
            self.set_order(order, j)

    def duplicate(self):
        i = self.list.currentRow()
        self.set_order(self.order[: i + 1] + self.order[i:], i + 1)

    def remove(self):
        i = self.list.currentRow()
        if len(self.order) > 1:
            self.set_order(self.order[:i] + self.order[i + 1 :], max(0, i - 1))

    def reverse(self):
        self.set_order(self.order[::-1], len(self.order) - self.list.currentRow() - 1)

    def settings(self):
        return (
            self.mat,
            self.order[:],
            self.textures.currentData(),
            self.levels.value() or None,
            self.profile,
        )

    def plan(self):
        if not self.order:
            return
        self.last = None
        self.details.setEnabled(False)
        self.save_button.setEnabled(False)
        try:
            self.preview, self.last = sequence.planned(*self.settings())
        except ValueError as exc:
            self.preview = None
            self.image.clear_image()
            self.summary.setText("")
            self.message(str(exc), True)
            return
        out = self.last
        self.summary.setText(
            f"{len(self.order)} cels   ·   {out['source_textures']} → {out['texture_count']} textures   ·   {out['output_bytes']:,} bytes"
        )
        self.details.setEnabled(True)
        self.show_cel()
        if self.source.text() != self.text():
            self.pending()
            return
        self.save_button.setEnabled(out["check"]["ok"])
        self.message(
            (
                out["check"]["errors"]
                or out["warnings"]
                or ["All selected pixel data is preserved."]
            )[0],
            not out["check"]["ok"],
        )

    def show_cel(self):
        i = self.list.currentRow()
        if not self.preview or i < 0:
            return
        c = self.preview.cels[i]
        tex = self.preview.textures[c.texture] if c.texture is not None else None
        self.mip.blockSignals(True)
        self.mip.setMaximum(len(tex.levels) - 1 if tex else 0)
        self.mip.blockSignals(False)
        m = self.mip.value()
        im = self.preview.image(i, m, self.pal, light=None)
        data = tex.levels[m] if tex and self.preview.bpp == 8 else None
        self.image.show_image(im, im, "Output", "RGBA", False, data)
        binding = (
            f"Texture {c.texture}   ·   {im.width} × {im.height}"
            if tex
            else f"Solid   ·   color {c.color}"
        )
        refs = [
            str(n)
            for n, b in enumerate(self.preview.cels)
            if tex and b.texture == c.texture and n != i
        ]
        if refs:
            binding += (
                "   ·   shared with "
                + ", ".join(refs[:6])
                + ("…" if len(refs) > 6 else "")
            )
        self.foot.setText(binding)

    def save(self):
        dest = QFileDialog.getSaveFileName(
            self, "Save sequence copy", self.name + "-sequence.mat", "MAT (*.mat)"
        )[0]
        if dest:
            self.write(dest)

    def write(self, dest):
        if not self.save_button.isEnabled():
            return
        args = self.settings()

        def export():
            data, result = sequence.verified(*args)
            if not result["ok"]:
                raise ValueError(result["check"]["errors"][0])
            return result | save_bytes(dest, data)

        self.submit("Checking every record…", export, self.saved)

    def saved(self, result):
        self.last = result
        self.message("Saved   ·   " + result["output"])
