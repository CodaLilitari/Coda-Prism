"""Interactive sector light and blend display."""

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QSlider, QSpinBox, QVBoxLayout

from .colormaps import describe
from .widgets import button, label, pixmap


class LightDesk(QDialog):
    def __init__(self, parent, palette, title, index=0):
        super().__init__(parent)
        self.setWindowTitle("Coda Prism   /   Colormap")
        p = palette
        meta = describe(p)
        if not p.lights:
            raise ValueError("Choose a CMP with all 64 lighting rows")
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(24, 24, 24, 24)
        head = QHBoxLayout()
        head.addWidget(label(title, "brand"))
        head.addStretch()
        head.addWidget(label(f"CMP  {p.version}", "tag"))
        layout.addLayout(head)
        layout.addWidget(
            label(
                f"{len(p.fullbright)} constant    ·    {len(meta['identity'])} unchanged at every level    ·    {meta['row63_changed']} remapped at full light",
                "muted",
            )
        )
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.idx = QSpinBox()
        self.bg = QSpinBox()
        for field in (self.idx, self.bg):
            field.setRange(0, 255)
        self.idx.setValue(index)
        self.bg.setValue(32)
        self.bg.setEnabled(bool(p.blend))
        controls.addWidget(label("Source index", "section"))
        controls.addWidget(self.idx)
        self.kind = label("", "good")
        controls.addWidget(self.kind)
        controls.addStretch()
        controls.addWidget(label("Background", "section"))
        controls.addWidget(self.bg)
        layout.addWidget(label("LIGHT TABLE     /     0 – 63", "section"))
        self.bar = label("")
        layout.addWidget(self.bar)
        self.light = QSlider(Qt.Orientation.Horizontal)
        self.light.setRange(0, 63)
        self.light.setValue(63)
        layout.addWidget(self.light)
        self.txt = label("", "mono")
        layout.addWidget(self.txt)
        self.mix = label("")
        self.info = label("", "mono")
        if p.blend:
            layout.addWidget(
                label("TRANSLUCENCY     /     LIT SOURCE OVER BACKGROUND", "section")
            )
            layout.addWidget(self.mix)
            layout.addWidget(self.info)
        else:
            layout.addWidget(
                label(
                    "This CMP has no blend table. The CLI can sample a master CMP.",
                    "muted",
                )
            )

        def strip(indices):
            colors = bytes(v for i in indices for v in p.colors[i])
            return pixmap(
                Image.frombytes("RGB", (64, 1), colors).resize(
                    (640, 54), Image.Resampling.NEAREST
                )
            )

        def update():
            i = self.idx.value()
            b = self.bg.value()
            level = self.light.value()
            values = p.lights[i::256]
            n = values[level]
            self.kind.setText(
                "Identity"
                if i in meta["identity"]
                else "Constant remap"
                if i in p.fullbright
                else "Shaded"
            )
            self.bar.setPixmap(strip(values))
            self.txt.setText(
                f"Level {level:02}      {i}  →  {n}      RGB {p.colors[n]}      Unlit RGB {p.colors[i]}"
            )
            if p.blend:
                indices = [p.blend[x * 256 + b] for x in values]
                self.mix.setPixmap(strip(indices))
                self.info.setText(
                    f"Level {level:02}      {n} over {b}  →  {indices[level]}      RGB {p.colors[indices[level]]}"
                )

        for widget in (self.light, self.idx, self.bg):
            widget.valueChanged.connect(update)
        update()
        foot = QHBoxLayout()
        foot.addWidget(
            label(
                "Tint   " + "   ".join(f"{f:.3g}" for f in meta["tint"])
                if meta["tint"]
                else "Unknown tint",
                "mono",
            )
        )
        foot.addStretch()
        foot.addWidget(button("Done", self.accept, "primary"))
        layout.addLayout(foot)
