"""Review one original level, then write the reviewed replacement as a new MAT."""

from __future__ import annotations

from PIL import Image
from PySide6.QtWidgets import QCheckBox, QFileDialog

from . import archives, planes
from .core import save_bytes
from .library_ui import integer
from .recipes import stem
from .tool_ui import Workbench, browse, line, note, panel, row, scroll
from .widgets import Canvas, button, combo, label


class MipDesk(Workbench):
    def __init__(self, owner):
        if not owner.output or not owner.output.textures:
            raise ValueError("Choose a textured material or finish encoding first.")
        super().__init__(owner, "Stored mip editor", "ONE LEVEL")
        self.mat = owner.output
        self.pal = owner.pal or self.mat.palette
        self.profile = owner.profiles.currentData()
        self.result = None
        self.before = None
        self.stage = None
        self.name = stem(owner.name)
        i = max(0, owner.frames.currentRow())
        if self.mat.cels[i].texture is None:
            i = next(
                (n for n, c in enumerate(self.mat.cels) if c.texture is not None), 0
            )
        self.cel = integer(0, len(self.mat.cels) - 1, i)
        self.mip = integer(0, 30, max(0, owner.mip.currentIndex()))
        bar, controls = panel()
        bar.setMinimumWidth(280)
        bar.setMaximumWidth(370)
        controls.addWidget(label("SOURCE PLANE", "section"))
        controls.addLayout(
            row(
                label("Cel", "muted"),
                (self.cel, 1),
                label("Mip", "muted"),
                (self.mip, 1),
            )
        )
        self.append = QCheckBox("Append next smaller level")
        self.append.toggled.connect(self.select)
        controls.addWidget(self.append)
        self.summary = note("")
        controls.addWidget(self.summary)
        self.export_button = button("Export original PNG or BMP…", self.export)
        controls.addWidget(self.export_button)
        controls.addSpacing(10)
        controls.addWidget(label("REPLACEMENT", "section"))
        self.image = line("Image at original dimensions")
        controls.addLayout(
            row((self.image, 1), browse(self, self.image, "Choose one image"))
        )
        self.indices = QCheckBox("Use palette numbers directly")
        self.indices.setToolTip(
            "Paletted or grayscale image. Its color table is ignored."
        )
        self.indices.setEnabled(self.mat.bpp == 8)
        self.dither = QCheckBox("Dither colors")
        self.alpha = QCheckBox("Read reserved BMP bits as alpha")
        self.detach = QCheckBox("Edit this cel independently")
        self.detach.setToolTip(
            "Duplicate a shared texture record so other cels keep their stored levels."
        )
        for opt in (self.indices, self.dither, self.alpha, self.detach):
            controls.addWidget(opt)
            opt.toggled.connect(self.invalidate)
        self.preview_button = button("Preview replacement", self.preview)
        controls.addWidget(self.preview_button)
        controls.addWidget(
            note(
                "Save writes the previewed level. Other mip pixels stay intact. Mip 0 is the base texture."
            )
        )
        controls.addStretch()
        self.save_button = button("Save MAT copy…", self.save, "primary")
        controls.addWidget(self.save_button)
        view, col = panel()
        self.mode = combo(["Wipe", "Difference", "Source", "Output"])
        self.mode.setToolTip(
            "Compare the stored level with its encoded replacement. Difference magnifies errors 8×."
        )
        self.tile = QCheckBox("Tile")
        self.canvas = Canvas()
        col.addLayout(
            row((self.mode, 1), self.tile, button("Fit", self.canvas.fit, "text"))
        )
        col.addWidget(self.canvas, 1)
        self.readout = label("", "mono")
        col.addWidget(self.readout)
        self.canvas.sample.connect(self.readout.setText)
        left = scroll(bar)
        left.setMinimumWidth(313)
        left.setMaximumWidth(360)
        self.body.addLayout(row(left, (view, 1), spacing=12), 1)
        self.mode.currentIndexChanged.connect(self.render)
        self.tile.toggled.connect(self.render)
        self.image.textChanged.connect(self.invalidate)
        self.cel.valueChanged.connect(self.select)
        self.mip.valueChanged.connect(self.select)
        self.select()

    def select(self):
        t = self.mat.cels[self.cel.value()].texture
        self.mip.blockSignals(True)
        self.mip.setMaximum(
            len(self.mat.textures[t].levels) - 1 if t is not None else 0
        )
        self.mip.blockSignals(False)
        self.mip.setEnabled(not self.append.isChecked())
        self.canvas.fit()
        self.before = None
        self.stage = None
        if t is not None:
            cel, mip = self.cel.value(), self.mip.value()
            if self.append.isChecked():
                try:
                    interim, mip = planes.extended(self.mat, cel, self.profile)
                except ValueError as exc:
                    self.summary.setText(str(exc))
                    self.export_button.setEnabled(False)
                    self.detach.setEnabled(False)
                    self.invalidate()
                    return
                self.stage = planes.binding(interim, cel, mip)
                self.before = self.mat.image(cel, mip - 1, self.pal, light=None).resize(
                    interim.textures[t].size(mip), Image.Resampling.LANCZOS
                )
            else:
                self.stage = planes.binding(self.mat, cel, mip)
                self.before = self.mat.image(cel, mip, self.pal, light=None)
            shared = self.stage["affected_cels"]
            refs = ", ".join(map(str, shared[:8])) + (" …" if len(shared) > 8 else "")
            self.summary.setText(
                f"Texture {t}  ·  mip {mip}  ·  {self.before.width} × {self.before.height}  ·  {self.mat.format}\nBound to {len(shared)} cel(s)  ·  {refs}"
            )
        else:
            self.summary.setText("Solid cel. Select a textured cel.")
        self.detach.setEnabled(
            bool(self.stage and len(self.stage["affected_cels"]) > 1)
        )
        self.export_button.setEnabled(
            self.before is not None and not self.append.isChecked()
        )
        self.invalidate()

    def invalidate(self):
        self.result = None
        self.last = None
        self.details.setEnabled(False)
        self.save_button.setEnabled(False)
        self.dither.setEnabled(not self.indices.isChecked())
        self.alpha.setEnabled(not self.indices.isChecked())
        self.preview_button.setEnabled(
            self.before is not None and bool(self.image.text().strip())
        )
        self.message(
            "Source shows a scaled reference from the last mip."
            if self.append.isChecked() and self.before
            else "The selected mip is shown without scene lighting."
        )
        self.render()

    def render(self):
        self.readout.clear()
        if self.before is None:
            self.canvas.clear_image()
            return
        c, m = self.cel.value(), self.stage["mip"]
        current = self.result or self.mat
        out = current.image(c, m, self.pal, light=None) if self.result else self.before
        key = self.mode.currentText() if self.result else "Source"
        indices = (
            current.textures[current.cels[c].texture].levels[m]
            if current.bpp == 8 and (self.result or not self.append.isChecked())
            else None
        )
        self.canvas.show_image(
            self.before, out, key, "RGBA", self.tile.isChecked(), indices
        )

    def preview(self):
        mat, pal = self.mat, self.pal
        name = self.image.text().strip()
        c, m = self.cel.value(), self.stage["mip"]
        raw = self.indices.isChecked()
        opts = {
            "indices": raw,
            "dither": not raw and self.dither.isChecked(),
            "bmp_alpha": not raw and self.alpha.isChecked(),
            "append": self.append.isChecked(),
            "detach": self.detach.isEnabled() and self.detach.isChecked(),
            "profile": self.profile,
        }
        self.invalidate()

        def receive(value):
            self.result, self.last = value
            self.render()
            self.save_button.setEnabled(True)
            self.message(
                "Identical stored bytes."
                if self.last["byte_exact"]
                else (self.last["warnings"] or ["Ready to save a new MAT."])[0],
                bool(self.last["warnings"]),
            )

        self.submit(
            "Encoding and verifying one level…",
            lambda: planes.patched(mat, archives.read_bytes(name), pal, c, m, **opts),
            receive,
        )

    def export(self):
        c, m = self.cel.value(), self.mip.value()
        path = QFileDialog.getSaveFileName(
            self,
            "New unlit image",
            f"{self.name}-c{c}-m{m}.png",
            "Images (*.png *.bmp)",
        )[0]
        if path:
            try:
                info = planes.export_plane(self.mat, path, self.pal, c, m)
                self.message(
                    "Exported  ·  " + path + "   " + " ".join(info["warnings"])
                )
            except (OSError, ValueError, TypeError) as exc:
                self.message(str(exc), True)

    def save(self):
        if self.result:
            dest = QFileDialog.getSaveFileName(
                self, "Save new material", self.name + "-edited.mat", "MAT (*.mat)"
            )[0]
            if dest:
                self.save_to(dest)

    def save_to(self, dest):
        try:
            receipt = save_bytes(dest, self.result.to_bytes())
            self.last.update(receipt)
            self.message("Saved  ·  " + receipt["output"])
        except (OSError, ValueError) as exc:
            self.message(str(exc), True)
