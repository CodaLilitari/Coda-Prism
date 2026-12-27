"""Qt controls for previewing real encoded pixels."""

from PIL import ImageChops
from PySide6.QtCore import QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QWidget

THEME = """
QWidget { color:#dedeea; font: 13px 'Segoe UI'; }
QMainWindow, QDialog, QMessageBox { background:#101018; }
QWidget#panel { background:#191923; }
QWidget#top { background:#161620; border-bottom:1px solid #30303e; }
QWidget#foot { background:#171722; border-top:1px solid #30303e; }
QWidget#box { background:#20202e; border-radius:7px; }
QLabel#brand { font-size:21px; font-weight:650; letter-spacing:-.5px; color:#f1edf9; }
QLabel#file { font-weight:600; font-size:15px; }
QLabel#section { font-weight:700; color:#a5a2bc; font-size:11px; letter-spacing:1.6px; }
QLabel#muted, QCheckBox:disabled { color:#a09eb5; font-size:12px; }
QLabel#mono { font:12px 'Consolas';color:#b5b2ce; }
QLabel#good { color:#77e4d9; font-weight:600; }
QLabel#warning { color:#ffbf92; }
QLabel#tag { color:#bdaaff; background:#292540; border-radius:4px; padding:4px 8px; font-size:11px; font-weight:600; }
QPushButton, QComboBox, QSpinBox, QLineEdit, QToolButton {
  background:#252534; border:1px solid #38384b; border-radius:6px; padding:6px 10px; min-height:17px; }
QComboBox { padding-right:19px; }
QComboBox::drop-down { width:0px; border:0; }
QCheckBox::indicator { width:13px; height:13px; border:1px solid #70688c; border-radius:3px; background:#282638; }
QCheckBox::indicator:checked { border:2px solid #a694f5; background:#c4b1ff; } 
QComboBox:disabled, QSpinBox:disabled { color:#848097; }
QPushButton { font-weight:550; }
QPushButton:hover, QComboBox:hover, QLineEdit:focus { background:#302f45; border-color:#74659f; }
QPushButton:pressed, QPushButton:checked { background:#383153; color:#e2d8ff; border-color:#7862be; }
QPushButton#primary { background:#baabff; color:#181129; border:none; padding:8px 17px; font-weight:650; }
QPushButton#primary:hover { background:#d0c1ff; }
QPushButton#text { background:transparent; border:1px solid transparent; padding:5px 7px; color:#c5c2d7; }
QPushButton#text:hover { background:#2b2a40; color:white; }
QPushButton:disabled, QPushButton#primary:disabled { background:#20202d; color:#69687d; }
QListWidget, QTreeView, QListView, QTextEdit, QPlainTextEdit, QAbstractItemView { background:#191923; outline:none; border:none; selection-color:white; selection-background-color:#383052; }
QListWidget::item { padding:5px; border:1px solid transparent; border-radius:6px; margin-bottom:3px; }
QListWidget::item:hover { background:#272637; }
QListWidget::item:selected { background:#312b4b; border:1px solid #514574; color:white; }
QListWidget#frames::item { background:#20202f; border:1px solid #303045; margin:0 6px 2px 0; }
QListWidget#frames::item:selected { border:1px solid #b59afa; background:#39304e; }
QListWidget#frames { background:transparent; }
QSlider::groove:horizontal { height:4px; background:#38384a; border-radius:2px; }
QSlider::sub-page:horizontal { background:#9380d9; border-radius:2px; }
QSlider::handle:horizontal { width:12px; margin:-4px 0; background:#c4aeff; border-radius:6px; }
QScrollArea { border:none; background:transparent; }
QScrollBar:vertical, QScrollBar:horizontal { background:transparent; width:9px; height:9px; }
QScrollBar::handle { background:#444259; border-radius:4px; min-height:24px; min-width:24px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QMenu, QComboBox QAbstractItemView { background:#222230; color:#e0dff0; border:1px solid #403c52; padding:5px; }
QTabWidget::pane { border:1px solid #323248; background:#191923; }
QTabBar::tab { background:#20202d; color:#b5b2ce; padding:8px 13px; border-bottom:2px solid #20202d; }
QTabBar::tab:selected { color:#f4efff; background:#302b43; border-color:#b7a8ff; }
QHeaderView::section { background:#242433; color:#c6c3d9; border:0; padding:7px; }
QTableView { background:#191923; alternate-background-color:#1d1d29; border:0; selection-background-color:#3e355c; }
QProgressBar { background:#2c293a; border:0; }
QProgressBar::chunk { background:#73d7d6; }
QMenu::item { padding:7px 16px; }
QMenu::item:selected { background:#433964; }
QMenu::separator { height:1px; background:#3a364b; margin:4px; }
QToolTip { color:#f1effe; background:#35304c; padding:4px; border:1px solid #554f6d; }
QFrame#rule { background:#30303f; max-height:1px; min-height:1px; }
"""


def pixmap(im):
    im = im.convert("RGBA")
    return QPixmap.fromImage(
        QImage(
            im.tobytes(),
            im.width,
            im.height,
            im.width * 4,
            QImage.Format.Format_RGBA8888,
        ).copy()
    )


def mark(size=64):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 40, size / 40)
    p.setPen(Qt.PenStyle.NoPen)
    for color, points in (
        ("#71e4ed", [(1, 35), (19, 3), (19, 17), (9, 35)]),
        ("#b9a5ff", [(21, 3), (39, 35), (30, 35), (21, 17)]),
        ("#e2d9ff", [(12, 35), (16, 28), (24, 28), (28, 35)]),
    ):
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(*x) for x in points]))
    p.end()
    return pm


def label(text, role=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(role)
    return w


def button(text, fn, role="", tip=""):
    b = QPushButton(text)
    b.setObjectName(role)
    b.clicked.connect(lambda checked=False: fn())
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    return b


class Select(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#b0abc6"), 1.6))
        p.translate(self.width() - 14, self.height() / 2)
        p.drawPolyline(
            QPolygonF([QPointF(-3, -1.5), QPointF(0, 1.5), QPointF(3, -1.5)])
        )
        p.end()

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def combo(items):
    w = Select()
    for x in items:
        if isinstance(x, tuple):
            w.addItem(*x)
        else:
            w.addItem(x, x)
    return w


class Canvas(QWidget):
    sample = Signal(str)
    scale_changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(270, 190)
        self.setMouseTracking(True)
        self.im = None
        self.mode = "Output"
        self.fuchsia = False
        self.zoom = 0
        self.pan = QPointF()
        self.split = 0.5
        self.tiled = False
        self.drag = None
        self.box = QRect()
        self.setToolTip(
            "Scroll to zoom • drag to pan • double-click to fit • drag the comparison line to wipe"
        )

    def set_fuchsia(self, enabled):
        self.fuchsia = bool(enabled)
        self.update()

    def clear_image(self):
        self.orig = self.output = self.im = self.src = self.dst = self.indices = None
        self.drag = None
        self.update()

    def show_image(self, src, out, mode, channel, tiled, indices=None):
        self.indices = indices
        self.mode = mode
        self.tiled = tiled

        def process(im):
            if channel == "RGB":
                return im.convert("RGB")
            if channel != "RGBA":
                return im.getchannel(channel[0])
            return im

        self.orig = src
        self.output = out
        self.im = out
        if mode == "Difference":
            d = ImageChops.difference(src, out)
            self.im = (
                ImageChops.lighter(d.convert("RGB"), d.getchannel("A").convert("RGB"))
                .point(lambda x: min(255, x * 8))
                .convert("RGBA")
            )
        if mode == "Source":
            self.im = src
        self.src = pixmap(process(src))
        self.dst = pixmap(process(self.im))
        self.update()

    def fit(self, scale=0):
        self.pan = QPointF()
        self.zoom = scale
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101018"))
        p.setPen(QColor("#242332"))
        for y in range(10, self.height(), 18):
            for x in range(10, self.width(), 18):
                p.drawPoint(x, y)
        if self.im is None:
            p.end()
            return
        w, h = self.im.size
        n = 3 if self.tiled else 1
        s = self.zoom or min(
            (self.width() - 58) / (w * n), (self.height() - 42) / (h * n)
        )
        self.s = s
        self.scale_changed.emit(f"{round(100 * s)}%")
        tw, th = max(1, round(w * s)), max(1, round(h * s))
        self.box = QRect(
            round((self.width() - n * tw) / 2 + self.pan.x()),
            round((self.height() - n * th) / 2 + self.pan.y()),
            tw * n,
            th * n,
        )
        p.setClipRect(self.box)
        tile = QPixmap(24, 24)
        q = QPainter(tile)
        q.fillRect(tile.rect(), QColor("#2e2d3c"))
        for off in (0, 12):
            q.fillRect(off, off, 12, 12, QColor("#373647"))
        q.end()
        if self.fuchsia:
            tile.fill(QColor("#ff00ff"))
        p.drawTiledPixmap(self.rect(), tile)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, s < 1)
        cut = self.box.left() + round(self.box.width() * self.split)
        for i in range(n):
            for j in range(n):
                dest = QRect(self.box.left() + i * tw, self.box.top() + j * th, tw, th)
                p.drawPixmap(dest, self.dst)
                if self.mode == "Wipe":
                    p.save()
                    p.setClipRect(
                        dest.intersected(
                            QRect(
                                self.box.x(),
                                self.box.y(),
                                cut - self.box.left(),
                                self.box.height(),
                            )
                        )
                    )
                    p.drawTiledPixmap(self.rect(), tile)
                    p.drawPixmap(dest, self.src)
                    p.restore()
        p.setClipping(False)
        p.setPen(QPen(QColor("#555266"), 1))
        p.drawRect(self.box.adjusted(-1, -1, 0, 0))
        if self.mode == "Wipe":
            p.setPen(QPen(QColor("#dcd6f5"), 2))
            p.drawLine(cut, self.box.top(), cut, self.box.bottom())
            p.setBrush(QColor("#b6a5ff"))
            p.drawEllipse(QPointF(cut, self.box.center().y()), 6, 6)
        p.end()

    def wheelEvent(self, e):
        if self.im:
            s = self.s
            self.zoom = max(0.025, min(128, s * (1.25 ** (e.angleDelta().y() / 120))))
            cursor = e.position() - QPointF(self.rect().center())
            self.pan = cursor + (self.pan - cursor) * (self.zoom / s)
            self.update()

    def mouseDoubleClickEvent(self, e):
        self.fit()

    def mousePressEvent(self, e):
        self.drag = e.position()
        self.wiping = (
            self.mode == "Wipe"
            and abs(e.position().x() - self.box.x() - self.box.width() * self.split)
            < 16
        )

    def mouseReleaseEvent(self, e):
        self.drag = None

    def mouseMoveEvent(self, e):
        if not self.im or self.box.width() < 1:
            return
        pos = e.position()
        if self.drag is not None:
            if self.wiping:
                self.split = max(0, min(1, (pos.x() - self.box.x()) / self.box.width()))
            else:
                self.pan += pos - self.drag
            self.drag = pos
            self.update()
        if self.box.contains(pos.toPoint()):
            n = 3 if self.tiled else 1
            fx = (pos.x() - self.box.x()) / self.box.width()
            fy = (pos.y() - self.box.y()) / self.box.height()
            x = int((fx * n % 1) * self.im.width)
            y = int((fy * n % 1) * self.im.height)
            pix = (
                self.orig if self.mode == "Wipe" and fx < self.split else self.im
            ).getpixel((x, y))
            index = ""
            if (
                self.indices
                and self.mode not in ("Difference", "Source")
                and not (self.mode == "Wipe" and fx < self.split)
            ):
                index = f"   idx {self.indices[y * self.im.width + x]}"
            self.sample.emit(
                f"x {x:>4}   y {y:>4}      #{bytes(pix[:3]).hex().upper()}    α {pix[3]}"
                + index
            )


class Swatches(QWidget):
    hover = Signal(str)
    select = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFixedHeight(66)
        self.colors = ()
        self.full = ()
        self.key = -1

    def paintEvent(self, event):
        p = QPainter(self)
        w = self.width() / 32
        for i, c in enumerate(self.colors):
            box = QRect(
                round(i % 32 * w),
                i // 32 * 8,
                round((i % 32 + 1) * w) - round(i % 32 * w) - 1,
                7,
            )
            p.fillRect(box, QColor(*c))
            if i == self.key:
                p.setPen(QColor("#ffffff"))
                p.drawRect(box)
        p.end()

    def cell(self, e):
        return min(
            255,
            max(
                0,
                int(e.position().x() / self.width() * 32)
                + int(e.position().y() // 8) * 32,
            ),
        )

    def mouseMoveEvent(self, e):
        if self.colors:
            i = self.cell(e)
            self.hover.emit(
                f"Index {i:03}    #{bytes(self.colors[i]).hex().upper()}    "
                + ("Fixed light" if i in self.full else "")
            )

    def mousePressEvent(self, e):
        if self.colors:
            self.select.emit(self.cell(e))
