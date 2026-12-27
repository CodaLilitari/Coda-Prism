"""Common, modal workbench controls. Workers receive only captured data."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .core import IMAGE_EXT
from .widgets import button, label

ART = "Images (" + " ".join("*" + x for x in IMAGE_EXT) + ")"


def row(*parts, spacing=8):
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for item in parts:
        if item is None:
            layout.addStretch()
        elif isinstance(item, tuple):
            layout.addWidget(*item)
        else:
            layout.addWidget(item)
    return layout


def panel(role="panel", margin=16):
    body = QWidget()
    body.setObjectName(role)
    col = QVBoxLayout(body)
    col.setContentsMargins(margin, margin, margin, margin)
    col.setSpacing(9)
    return body, col


def scroll(widget):
    view = QScrollArea()
    view.setWidgetResizable(True)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setWidget(widget)
    return view


def note(text, role="muted"):
    item = label(text, role)
    item.setWordWrap(True)
    item.setMinimumWidth(90)
    return item


def line(placeholder="", value=""):
    field = QLineEdit()
    field.setText(value)
    field.setPlaceholderText(placeholder)
    field.setClearButtonEnabled(True)
    return field


def browse(owner, field, title, pattern=ART):
    def choose():
        val = QFileDialog.getOpenFileName(owner, title, "", pattern)[0]
        if val:
            field.setText(val)

    return button("…", choose, "", title)


def captured_palette(folder, pal):
    """Use the in-memory colormap, even if its original archive has changed."""
    if not pal:
        return None
    native = bool(pal.header or pal.lights)
    dest = Path(folder) / ("selected.cmp" if native else "selected.act")
    dest.write_bytes(pal.to_bytes() if native else pal.rgb_bytes())
    return str(dest)


class _Result(QObject):
    ready = Signal(object)


class _Job(QRunnable):
    def __init__(self, signal, fn):
        super().__init__()
        self.signal, self.fn = signal, fn

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:
            result = str(exc) or type(exc).__name__
            self.signal.ready.emit((False, result))
        else:
            self.signal.ready.emit((True, result))


class Workbench(QDialog):
    """One outstanding disk/CPU operation. Never discard a pending write."""

    def __init__(self, owner, title, tag):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle(title + "   /   Coda Prism")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(780, 500)
        self.resize(990, 678)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(15, 14, 15, 12)
        self.root.setSpacing(12)
        self.heading = row(label(title, "brand"), label(tag, "tag"), None)
        self.root.addLayout(self.heading)
        self.content, self.body = panel("", 0)
        self.root.addWidget(self.content, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(84, 4)
        self.bar.hide()
        self.info = note("")
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.last = None
        self.details = button("Report", self.report)
        self.details.setEnabled(False)
        self.close_button = button("Done", self.accept)
        self.root.addLayout(
            row(self.bar, (self.info, 1), self.details, self.close_button)
        )
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.busy = False
        self.events = _Result()
        self.events.ready.connect(self.completed)
        self.callback = None

    def report(self):
        self.owner.show_report(self.windowTitle(), self.last, parent=self)

    def message(self, text, error=False):
        self.info.setStyleSheet("color:#ffbf92" if error else "color:#c3c0d8")
        self.info.setText(text)
        self.info.setToolTip(text)

    def submit(self, text, work, callback, *, keep_report=False):
        if self.busy:
            return
        self.message(text)
        self.busy = True
        if not keep_report:
            self.last = None
        self.details.setEnabled(False)
        self.close_button.setEnabled(False)
        self.content.setEnabled(False)
        self.bar.show()
        self.callback = callback
        self.pool.start(_Job(self.events, work))

    @Slot(object)
    def completed(self, reply):
        callback, self.callback = self.callback, None
        self.busy = False
        self.content.setEnabled(True)
        self.close_button.setEnabled(True)
        self.bar.hide()
        ok, value = reply
        if not ok:
            self.details.setEnabled(self.last is not None)
            self.message(value, True)
            return
        try:
            callback(value)
            self.details.setEnabled(self.last is not None)
        except Exception as exc:
            self.message(str(exc), True)

    def destination(self, title, stem):
        try:
            return self.owner.destination(title, stem, parent=self)
        except (OSError, ValueError) as exc:
            self.message(str(exc), True)
            return None

    def done(self, code):
        if not self.busy:
            super().done(code)

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
        else:
            super().closeEvent(event)
