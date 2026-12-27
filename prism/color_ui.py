"""Edit a v30 colormap or create one from scratch, without touching the active MAT."""

from pathlib import Path

from PySide6.QtCore import QRect, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QFileDialog,
    QSlider,
    QSpinBox,
    QWidget,
)

from . import cmp_tools
from .core import palette_for
from .library_ui import PALETTE_FILES
from .tool_ui import Workbench, line, note, panel, row, scroll
from .widgets import button, label


def _number(maximum):
    value = QSpinBox()
    value.setRange(0, maximum)
    return value


def _hex(rgb):
    return "#" + bytes(rgb).hex().upper()


class Swatches(QWidget):
    """Keyboard and pointer navigation share the same selected index."""

    picked = Signal(int)
    edit = Signal()

    def __init__(self, ramp=False):
        super().__init__()
        self.ramp = ramp
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Light row" if ramp else "Palette index")
        self.setMinimumSize(256, 35 if ramp else 256)
        if ramp:
            self.setFixedHeight(38)
        self.colors = ()
        self.locked = set()
        self.selected = 0

    def display(self, colors, selected, locked=()):
        self.colors, self.selected, self.locked = colors, selected, locked
        self.update()

    def cell(self, i):
        cols, rows = (64, 1) if self.ramp else (16, 16)
        h, w = self.height(), self.width()
        left, top = (0, 0)
        if not self.ramp:
            edge = min(h, w)
            left, top = (w - edge) // 2, (h - edge) // 2
            w = h = edge
        y, x = divmod(i, cols)
        x0 = x * w // cols
        y0 = y * h // rows
        return QRect(
            left + x0, top + y0, (x + 1) * w // cols - x0, (y + 1) * h // rows - y0
        )

    def paintEvent(self, event):
        if not self.colors:
            return
        p = QPainter(self)
        for i, c in enumerate(self.colors):
            r = self.cell(i)
            p.fillRect(r if self.ramp else r.adjusted(1, 1, -1, -1), QColor(*c))
            if i in self.locked:
                p.fillRect(r.x() + 2, r.y() + 2, 6, 6, QColor("#14121b"))
                p.fillRect(r.x() + 3, r.y() + 3, 4, 4, QColor("#ffe79a"))
        r = self.cell(self.selected).adjusted(0, 0, -1, -1)
        p.setPen(QPen(QColor("#08070d"), 1))
        p.drawRect(r)
        p.setPen(
            QPen(
                QColor("#ffe58a" if self.hasFocus() else "#ffffff"),
                1 if self.ramp else 2,
            )
        )
        p.drawRect(r.adjusted(1, 1, -1, -1))
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            for i in range(len(self.colors)):
                if self.cell(i).contains(event.position().toPoint()):
                    self.picked.emit(i)
                    break

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.cell(
            self.selected
        ).contains(event.position().toPoint()):
            self.edit.emit()

    def keyPressEvent(self, event):
        step = 1 if self.ramp else 16
        d = {
            Qt.Key.Key_Left: -1,
            Qt.Key.Key_Right: 1,
            Qt.Key.Key_Up: -step,
            Qt.Key.Key_Down: step,
        }
        if event.key() in d:
            self.picked.emit(
                max(0, min(len(self.colors) - 1, self.selected + d[event.key()]))
            )
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.edit.emit()
        else:
            super().keyPressEvent(event)


class ColorDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "Colormap editor", "CMP  /  30")
        self.base = None
        self.current = None
        self.master = Swatches()
        self.ramp = Swatches(True)
        self.name = label("", "muted")
        self.name.setMinimumWidth(48)
        self.reset_action = button("Restore source", self.reset)
        self.body.addLayout(
            row(
                (self.name, 1),
                self.reset_action,
                button("Open…", self.open_source),
                button("New", self.new),
                button("Fill…", self.fill),
                button("Import colors…", self.import_colors),
                button("Save copy…", self.save, "primary"),
            )
        )
        left, grid = panel()
        grid.addWidget(self.master, 1)
        self.legend = note(
            "Select a color or use the arrow keys. Double-click to edit. A gold dot marks an index that holds its own color at every light level."
        )
        grid.addWidget(self.legend)
        right, settings = panel()
        self.index = _number(255)
        self.hex = line("#RRGGBB")
        self.hex.setMaxLength(7)
        self.hex.setMinimumWidth(98)
        self.chip = button("Pick…", self.pick)
        self.chip.setMinimumWidth(72)
        settings.addLayout(
            row(
                label("Master color", "brand"),
                None,
                label("Index", "muted"),
                self.index,
            )
        )
        settings.addLayout(
            row(
                self.chip,
                (self.hex, 1),
                button("Apply", self.apply_hex),
                button("Revert", self.revert),
            )
        )
        self.status = note("")
        settings.addWidget(self.status)
        self.level = _number(63)
        self.level.setValue(63)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 63)
        self.slider.setValue(63)
        self.target = _number(255)
        settings.addSpacing(8)
        settings.addLayout(
            row(label("Light ramp", "brand"), None, label("Row", "muted"), self.level)
        )
        settings.addWidget(self.ramp)
        settings.addWidget(self.slider)
        self.clear = button("Undo cell", self.clear_cell)
        settings.addLayout(
            row(
                label("Output index", "muted"),
                self.target,
                button("Set cell", self.set_cell),
                self.clear,
            )
        )
        self.relight = QCheckBox("Rebuild all 64 light rows")
        self.locked = QCheckBox("Keep this index fullbright")
        self.blend = QCheckBox("Build blend table")
        self.percent = _number(100)
        self.percent.setSuffix(" %")
        self.percent.setValue(50)
        self.percent.setEnabled(False)
        settings.addSpacing(7)
        settings.addWidget(self.relight)
        settings.addWidget(self.locked)
        settings.addLayout(
            row(self.blend, None, label("Foreground", "muted"), self.percent)
        )
        self.tables = note("")
        settings.addWidget(self.tables)
        settings.addStretch()
        view = scroll(right)
        view.setMinimumWidth(371)
        self.body.addLayout(row((left, 11), (view, 10)), 1)
        self.master.picked.connect(self.index.setValue)
        self.master.edit.connect(self.pick)
        self.ramp.picked.connect(self.level.setValue)
        self.ramp.edit.connect(self.target.setFocus)
        self.level.valueChanged.connect(self.slider.setValue)
        self.slider.valueChanged.connect(self.level.setValue)
        self.level.valueChanged.connect(self.sync_light)
        self.index.valueChanged.connect(self.sync_master)
        self.relight.toggled.connect(self.refresh)
        self.blend.toggled.connect(self.percent.setEnabled)
        self.blend.toggled.connect(self.sync_tables)
        self.locked.toggled.connect(self.toggle_fixed)
        self.hex.editingFinished.connect(self.apply_hex)
        for b in self.findChildren(type(self.chip)):
            b.setAutoDefault(False)
        try:
            self.load(owner.pal, owner.pal_ref)
        except ValueError:
            if (
                not owner.pal
                or not owner.pal.header
                or (owner.pal.version == 30 and owner.pal.lights)
            ):
                raise
            self.new()
            self.message(
                "The active palette has no editable v30 light table. Starting a new CMP. Import colors to reuse its master colors.",
                True,
            )

    def load(self, pal, ref):
        if pal and pal.header and (pal.version != 30 or not pal.lights):
            raise ValueError(
                "Use a complete v30 CMP. To reuse these colors, open a new CMP and import the palette."
            )
        self.base = pal
        self.title = (
            Path(str(ref).split("::")[-1]).name
            if ref
            else ("Active palette" if pal else "New colormap")
        )
        self.name.setText(self.title if len(self.title) < 31 else self.title[:26] + "…")
        self.name.setToolTip(str(ref or self.title))
        self.reset()

    def reset(self):
        base = self.base
        self.initial = base.colors if base else ((0, 0, 0),) * 256
        self.colors = list(self.initial)
        self.manual = {}
        self.fixed = (
            {i for i in base.fullbright if base.lights[i] == i}
            if base and base.lights
            else set()
        )
        with QSignalBlocker(self.relight):
            self.relight.setChecked(not (base and base.header))
            self.relight.setEnabled(not self.relight.isChecked())
        with QSignalBlocker(self.index):
            self.index.setValue(0)
        self.blend.setChecked(False)
        self.percent.setValue(50)
        self.last = None
        self.details.setEnabled(False)
        self.refresh()
        self.message(
            "Save a new CMP to add it to the studio palette list. The active selection stays in place."
        )

    def new(self):
        self.load(None, None)

    def fill(self):
        choice = QColorDialog.getColor(
            QColor(*self.colors[self.index.value()]), self, "Fill all 256 master colors"
        )
        if choice.isValid():
            self.colors = [choice.getRgb()[:3]] * 256
            self.refresh()
            self.message(
                "Filled every master color. Restore source resets the entire edit."
            )

    def open_source(self):
        path = QFileDialog.getOpenFileName(
            self, "Open colormap or palette", "", PALETTE_FILES
        )[0]
        if path:
            try:
                self.load(palette_for(path), path)
            except (ValueError, OSError) as exc:
                self.message(str(exc), True)

    def import_colors(self):
        path = QFileDialog.getOpenFileName(
            self, "Replace all master colors", "", PALETTE_FILES
        )[0]
        if path:
            try:
                self.colors = list(palette_for(path).colors)
                self.refresh()
                self.message(
                    f"Imported 256 colors from {Path(path).name}. Check light and blend settings before saving."
                )
            except (ValueError, OSError) as exc:
                self.message(str(exc), True)

    def refresh(self):
        relight = self.relight.isChecked()
        self.current = cmp_tools.compose(
            self.base,
            colors=self.colors,
            relight=relight,
            fullbright=sorted(self.fixed) if relight else None,
            light_edits=self.manual,
        )
        self.identity = {
            i for i in self.current.fullbright if self.current.lights[i] == i
        }
        self.sync_master()
        self.sync_tables()

    def sync_master(self):
        i = self.index.value()
        self.master.display(self.colors, i, self.identity)
        color = self.colors[i]
        hex_rgb = _hex(color)
        self.hex.setText(hex_rgb)
        ink = (
            "#101019"
            if 299 * color[0] + 587 * color[1] + 114 * color[2] > 140000
            else "white"
        )
        self.chip.setStyleSheet(f"background-color:{hex_rgb}; color:{ink}")
        self.status.setText(
            f"RGB  {color[0]}  /  {color[1]}  /  {color[2]}     ·     Original  {_hex(self.initial[i])}"
        )
        with QSignalBlocker(self.locked):
            self.locked.setChecked(i in self.fixed)
            self.locked.setEnabled(self.relight.isChecked())
        self.sync_light()

    def pick(self):
        i = self.index.value()
        choice = QColorDialog.getColor(
            QColor(*self.colors[i]), self, "Master color " + str(i)
        )
        if choice.isValid():
            self.colors[i] = choice.getRgb()[:3]
            self.refresh()

    def apply_hex(self):
        try:
            rgb = cmp_tools._color(self.hex.text().strip())
        except ValueError as exc:
            self.message(str(exc), True)
            return False
        i = self.index.value()
        if rgb != self.colors[i]:
            self.colors[i] = rgb
            self.refresh()
            self.message(f"Color {i} updated. Save a copy to use the new table.")
        return True

    def revert(self):
        i = self.index.value()
        self.colors[i] = self.initial[i]
        self.refresh()

    def toggle_fixed(self, state):
        (self.fixed.add if state else self.fixed.discard)(self.index.value())
        self.refresh()

    def cell(self):
        return f"{self.level.value()},{self.index.value()}"

    def set_cell(self):
        self.manual[self.cell()] = self.target.value()
        self.refresh()

    def clear_cell(self):
        self.manual.pop(self.cell(), None)
        self.refresh()

    def sync_light(self):
        i = self.index.value()
        values = self.current.lights[i::256]
        j = self.level.value()
        self.ramp.display([self.colors[n] for n in values], j)
        self.target.setValue(values[j])
        self.clear.setEnabled(self.cell() in self.manual)
        self.ramp.setToolTip(
            f"Light {j}   ·   index {i} → {values[j]}   ·   {_hex(self.colors[values[j]])}"
        )

    def sync_tables(self):
        changes = sum(a != b for a, b in zip(self.initial, self.colors))
        action = "Recalculate" if self.relight.isChecked() else "Keep source"
        mix = (
            "recalculate"
            if self.blend.isChecked()
            else ("keep source" if self.base and self.base.blend else "none")
        )
        self.tables.setText(
            f"Colors changed   {changes}   ·   Fixed indices   {len(self.identity)}\n{action} light rows   ·   Manual edits   {len(self.manual)}\nBlend table   ·   {mix}"
        )

    def save(self):
        if not self.apply_hex():
            return
        path = QFileDialog.getSaveFileName(
            self,
            "Save new colormap",
            Path(self.title).stem + "-edit.cmp",
            "Colormap (*.cmp)",
        )[0]
        if path:
            self.write(path)

    def write(self, path):
        if not path.lower().endswith(".cmp"):
            self.message("Choose a .cmp destination", True)
            return
        base = self.base
        current = self.current
        blend = self.percent.value() if self.blend.isChecked() else None

        def work():
            out = (
                current
                if blend is None
                else cmp_tools.compose(current, blend_percent=blend)
            )
            return cmp_tools.publish(out, base, path, False)

        self.submit("Writing and checking the new CMP…", work, self.saved)

    def saved(self, report):
        self.last = report
        self.owner.add_palette(report["output"])
        self.message(
            f"Saved {Path(report['output']).name}. "
            + (
                "Review the table warnings in Report."
                if report["warnings"]
                else "Added to the palette list."
            )
        )
