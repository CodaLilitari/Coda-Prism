"""Coda Prism desktop. The viewport reads the serialized output, never an approximation."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from PIL import Image
from PySide6.QtCore import (
    QObject,
    QPoint,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QFontMetrics, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import archives, codec, droid, interop, jk16, patches
from . import operations as ops
from .browser_ui import Browser, Preferences, desktop_save
from .color_ui import ColorDesk
from .core import (
    ARCHIVES,
    IMAGE_EXT,
    PROFILES,
    Options,
    check,
    decode_all,
    encode,
    images_from,
    metrics,
    palette_for,
    save_bytes,
)
from .darkforces import PALETTES, read_bm
from .droid_ui import DroidDesk
from .emission import lit_mask
from .library_ui import LibraryDesk, RebuildDesk
from .lightdesk import LightDesk
from .material_ui import MaskDesk, RepairDesk
from .mip_ui import MipDesk
from .pack_ui import PackDesk
from .palette_ui import PaletteDesk
from .patch_ui import PatchDesk
from .recipes import read_recipe, stem
from .sequence_ui import SequenceDesk
from .specimens import STUDIES, specimen
from .tool_ui import captured_palette
from .updater_ui import UpdatePanel
from .widgets import THEME, Canvas, Swatches, button, combo, label, mark, pixmap

H = Qt.Orientation.Horizontal
USER = Qt.ItemDataRole.UserRole
FILTER = (
    "Materials and images ("
    + " ".join(
        "*" + s
        for s in (".mat", ".bm", ".mat16s", ".mtm") + PALETTES + IMAGE_EXT + ARCHIVES
    )
    + ");;All files (*)"
)
PICTURES = "Images (" + " ".join("*" + s for s in IMAGE_EXT) + ")"
TITLES = {
    "indexed": "Indexed 8  ·  CMP",
    "rgb565": "RGB 565",
    "rgba1555": "ARGB 1555 · 5/5/5/1",
    "rgba4444": "ARGB 4444",
    "rgb555": "RGB 555",
    "rgb24": "RGB 24",
    "rgba32": "ARGB 8888",
    "rgba32low": "RGBA 8888 · low alpha",
    "abgr4444": "ABGR 4444",
    "rgba5551": "RGBA 5551 · low alpha",
    "rgba4444low": "RGBA 4444 · low alpha",
    "abgr1555": "ABGR 1555",
}


def box(vertical=False, role="", margin=0, spacing=8):
    w = QWidget()
    w.setObjectName(role)
    lay = (QVBoxLayout if vertical else QHBoxLayout)(w)
    lay.setContentsMargins(margin, margin, margin, margin)
    lay.setSpacing(spacing)
    return w, lay


def row(parent, *items):
    line, layout = box()
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, tuple):
            layout.addWidget(*item)
        else:
            layout.addWidget(item)
    parent.addWidget(line)
    return line


def rule(parent):
    w = QFrame()
    w.setObjectName("rule")
    parent.addWidget(w)


def cut(w, text, n):
    w.setText(QFontMetrics(w.font()).elidedText(text, Qt.TextElideMode.ElideMiddle, n))
    w.setToolTip(text)


def select(widget, value):
    i = widget.findData(value)
    if i >= 0:
        widget.setCurrentIndex(i)


def thumbnail(image):
    small = image.copy()
    small.thumbnail((64, 64))
    return QIcon(pixmap(small))


class Events(QObject):
    done = Signal(int, object)


class Bake(QRunnable):
    def __init__(self, events, revision, images, settings, palette):
        super().__init__()
        self.events = events
        self.rev = revision
        self.args = (images, settings, palette)

    def run(self):
        try:
            result = encode(*self.args)
        except Exception as e:
            result = str(e)
        self.events.done.emit(self.rev, result)


class Studio(QMainWindow):
    def __init__(self, source=None):
        super().__init__()
        self.setWindowTitle("Coda Prism   /   Material Studio")
        self.setWindowIcon(QIcon(mark(96)))
        self.setAcceptDrops(True)
        self.resize(1376, 874)
        self.busy = True
        self.edited = False
        self.changed = False
        self.original = self.output = self.pal = self.pal_ref = self.ref = None
        self.parked_palette = None
        self.source_cmp = None
        self.candidates = []
        self.browser = Browser(self)
        self.collection = []
        self.library_path = None
        self.indy_library = False
        self.review_profile = None
        self.images = []
        self.history = []
        self.revision = 0
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.events = Events()
        self.events.done.connect(self.baked)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.start_bake)
        base, col = box(True, spacing=0)
        self.setCentralWidget(base)
        top, bar = box(role="top", spacing=10)
        bar.setContentsMargins(18, 11, 18, 11)
        logo = label("")
        logo.setPixmap(mark(36))
        bar.addWidget(logo)
        bar.addWidget(label("Coda Prism", "brand"))
        bar.addSpacing(3)
        self.studio_tag = label("MAT STUDIO", "tag")
        self.studio_tag.hide()
        bar.addWidget(self.studio_tag)
        bar.addStretch()
        bar.addWidget(
            button(
                "Open…", self.browse, "", "Open image, MAT, CMP or archive  ·  Ctrl+O"
            )
        )
        bar.addWidget(
            button(
                "Library",
                lambda: self.workbench(LibraryDesk),
                "",
                "Filter and export a collection  ·  Ctrl+L",
            )
        )
        bar.addWidget(
            button(
                "JKGM",
                lambda: self.workbench(PackDesk),
                "",
                "Build or inspect a replacement pack  ·  Ctrl+J",
            )
        )
        self.tools = button("Tools", lambda: None)
        self.menu = QMenu(self)
        self.preferences = Preferences(self, self.menu)
        stock = self.menu.addMenu("Libraries and projects")
        for title, fn in [
            ("Open folder…", self.folder),
            ("Search and export…", lambda: self.workbench(LibraryDesk)),
            ("Rebuild a library…", lambda: self.workbench(RebuildDesk)),
            ("Patch an archive…", lambda: self.workbench(PatchDesk)),
            ("Scan current archive or folder", self.audit),
            ("Repair mip counts or alpha flags…", lambda: self.workbench(RepairDesk)),
            ("Export Mat16 project…", lambda: self.stage("mat16s")),
            ("Export MatMaster project…", lambda: self.stage("mtm")),
            ("Export JKPaint bitmaps…", lambda: self.stage("jkpaint")),
            ("Export editable mip folder…", lambda: self.stage("unpack")),
            ("Rebuild edited folder…", self.rebuild),
            ("Batch convert images…", self.batch),
        ]:
            stock.addAction(title, fn)
        cmp_menu = self.menu.addMenu("Colormaps")
        for title, fn in [
            ("Create or edit CMP…", lambda: self.workbench(ColorDesk)),
            ("Compare and fit scene CMPs…", lambda: self.workbench(PaletteDesk)),
            ("Inspect light and blend tables…", self.light_desk),
            ("Export lit palette…", self.export_palette),
            ("Audit fills and luminous texels…", lambda: self.index_action("audit")),
            ("Average visible fill colors…", lambda: self.index_action("average")),
            ("Edit cel fills as a copy…", lambda: self.index_action("fill")),
            ("Remap to another CMP…", lambda: self.index_action("remap")),
            ("Tint the selected master CMP…", self.tint_palette),
            ("Generate CMP from image…", self.generate_palette),
        ]:
            cmp_menu.addAction(title, fn)
        emission = self.menu.addMenu("Emission")
        emission.addAction("Create Mat16 glow mask…", lambda: self.workbench(MaskDesk))
        emission.addAction(
            "Split albedo, mask and glow…", lambda: self.stage("split_glow")
        )
        for title, fn in [
            ("Built-in studies", self.examples),
            ("New color MAT…", self.solid),
            ("Find model / level references…", self.refs),
            ("Import from clipboard", self.paste),
            ("Copy preview", self.copy),
            ("Arrange native cels…", lambda: self.workbench(SequenceDesk)),
            ("Replace selected cel…", self.replace_cel),
            ("Export or replace a stored mip…", lambda: self.workbench(MipDesk)),
            (
                "Mirror selected cel",
                lambda: self.transform(Image.Transpose.FLIP_LEFT_RIGHT),
            ),
            ("Rotate selected cel", lambda: self.transform(Image.Transpose.ROTATE_270)),
            ("Undo cel edit", self.undo),
            ("Export animation or contact sheet…", self.proof),
            ("Stage for RED + Blender-Sith…", lambda: self.stage("handoff")),
            ("DroidWorks paint…", lambda: self.workbench(DroidDesk)),
            ("JKGM replacement packs…", lambda: self.workbench(PackDesk)),
            ("Stage JK Zone archive…", lambda: self.stage("zone")),
            ("Inspect material…", self.report),
            ("Shortcuts and help", self.help),
        ]:
            self.menu.addAction(title, fn)
        self.updates = UpdatePanel(self)
        self.menu.addSeparator()
        self.menu.addAction("Updates…", self.updates.show)
        self.tools.setMenu(self.menu)
        bar.addWidget(self.tools)
        self.export_png = button("Export image", self.save_png)
        self.save = button(
            "Save MAT…",
            self.save_mat,
            "primary",
            "Save displayed output as a new material  ·  Ctrl+Shift+S",
        )
        bar.addWidget(self.export_png)
        bar.addWidget(self.save)
        col.addWidget(top)
        body, panels = box(spacing=1)
        col.addWidget(body, 1)
        self.left(panels)
        self.center(panels)
        self.right(panels)
        foot, status = box(role="foot")
        status.setContentsMargins(18, 7, 18, 7)
        self.status = label("Ready", "muted")
        self.status.setMinimumWidth(50)
        self.pixel = label("", "mono")
        status.addWidget(self.status, 1)
        status.addWidget(self.pixel)
        status.addSpacing(12)
        status.addWidget(self.updates.badge)
        self.canvas.sample.connect(self.pixel.setText)
        self.swatches.hover.connect(self.pixel.setText)
        col.addWidget(foot)
        for key, fn in [
            ("Ctrl+O", self.browse),
            ("Ctrl+L", lambda: self.workbench(LibraryDesk)),
            ("Ctrl+J", lambda: self.workbench(PackDesk)),
            ("Ctrl+Shift+S", self.save_mat),
            ("Ctrl+S", self.save_mat),
            ("Ctrl+E", self.save_png),
            ("Ctrl+Z", self.undo),
            ("Ctrl+V", self.paste),
            ("Ctrl+C", self.copy),
            ("F", self.canvas.fit),
            ("Space", self.toggle),
            ("T", self.tile.toggle),
            ("F1", self.help),
        ]:
            QShortcut(QKeySequence(key), self, activated=fn)
        self.busy = False
        self.examples()
        if source:
            self.open_paths([source])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "studio_tag"):
            self.studio_tag.setVisible(self.width() >= 1210)

    def left(self, panels):
        panel, lay = box(True, "panel", 14, 11)
        panel.setFixedWidth(226)
        panels.addWidget(panel)
        row(
            lay,
            label("LIBRARY", "section"),
            None,
            button("+", self.folder, "text", "Add a folder"),
        )
        self.library_title = label("", "muted")
        lay.addWidget(self.library_title)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter materials…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        lay.addWidget(self.search)
        self.files = QListWidget()
        self.files.setIconSize(QSize(36, 36))
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files.itemClicked.connect(self.choose)
        self.files.itemActivated.connect(self.choose)
        self.files.currentRowChanged.connect(self.navigate)
        lay.addWidget(self.files, 1)
        self.count = label("", "muted")
        lay.addWidget(self.count)
        rule(lay)
        row(
            lay,
            label("COLORMAP", "section"),
            None,
            button(
                "Load",
                self.pick_palette,
                "text",
                "Load CMP, JASC-PAL or a palette inside a GOB",
            ),
        )
        self.auto_cmp = QCheckBox("Suggest scene CMP")
        self.auto_cmp.setToolTip(
            "Estimate a colormap when browsing an indexed library. A manual selection turns this off."
        )
        self.auto_cmp.setChecked(self.preferences.automatic)
        self.auto_cmp.toggled.connect(self.automatic_changed)
        lay.addWidget(self.auto_cmp)
        self.palettes = combo([("No CMP selected", None)])
        self.palettes.activated.connect(self.choose_palette)
        lay.addWidget(self.palettes)
        self.keep_source = QCheckBox("Lock source colors")
        self.keep_source.setToolTip(
            "Capture this MAT’s current colors. Further CMP choices apply only to the encoded output. Reset restores the source palette."
        )
        self.keep_source.toggled.connect(self.pin_source)
        lay.addWidget(self.keep_source)
        self.swatches = Swatches()
        self.swatches.select.connect(self.select_key)
        self.swatches.setToolTip(
            "Hover to sample • click to set an indexed transparency key"
        )
        lay.addWidget(self.swatches)
        self.light = QSlider(H)
        self.light.setRange(0, 63)
        self.light.setValue(63)
        self.light.valueChanged.connect(self.refresh)
        self.lightnum = label("63", "mono")
        row(lay, label("Light", "muted"), (self.light, 1), self.lightnum)
        self.light.setEnabled(False)
        self.library_timer = QTimer(self)
        self.library_timer.setSingleShot(True)
        self.library_timer.timeout.connect(
            lambda: self.choose(self.files.currentItem())
        )
        self.icon_timer = QTimer(self)
        self.icon_timer.setSingleShot(True)
        self.icon_timer.timeout.connect(self.visible_icons)
        self.files.verticalScrollBar().valueChanged.connect(
            lambda: self.icon_timer.start(140)
        )

    def visible_icons(self):
        if not self.library_path or not (
            self.library_path.lower().endswith(ARCHIVES)
            or Path(self.library_path).is_dir()
        ):
            return
        viewport = self.files.viewport()
        visible = {
            self.files.indexAt(viewport.rect().topLeft() + QPoint(8, y)).row()
            for y in range(6, viewport.height(), 16)
        }
        todo = []
        for i in sorted(visible):
            item = self.files.item(i)
            if i < 0 or not item or item.data(USER + 1) == self.pal_ref_or_default():
                continue
            ref = item.data(USER)
            if ref.lower().endswith((".mat", ".bm")):
                todo.append((i, ref))
        if todo:
            self.browser.load(self.library_path, todo[:8])

    def automatic_changed(self, enabled):
        self.preferences.settings.setValue("automatic", enabled)
        if enabled:
            self.browser.guess()

    def pal_ref_or_default(self):
        return (
            self.parked_palette[0] if self.parked_palette else self.pal_ref
        ) or "grayscale"

    def center(self, panels):
        panel, lay = box(True, margin=16, spacing=10)
        panels.addWidget(panel, 1)
        self.title = label("", "file")
        self.subtitle = label("", "mono")
        self.title.setMinimumWidth(100)
        row(lay, (self.title, 1), self.subtitle)
        self.canvas = Canvas()
        self.canvas.set_fuchsia(self.preferences.fuchsia.isChecked())
        self.preferences.fuchsia.toggled.connect(self.canvas.set_fuchsia)
        self.mode = combo(
            [
                "Output",
                "Source",
                "Wipe",
                "Difference",
                "JK upload",
                "JK wipe",
                "Visibility",
            ]
        )
        self.mode.setToolTip(
            "Difference magnifies errors 8× including alpha. For 16-bit output, JK wipe compares the declared format (left) with the simulated classic upload (right). Visibility shows lost pixels in orange and gained pixels in cyan."
        )
        self.channel = combo(["RGBA", "RGB", "Red", "Green", "Blue", "Alpha"])
        self.mip = combo(["Base"])
        self.tile = button(
            "Tile", lambda: None, "", "Toggle a 3 × 3 seam preview  ·  T"
        )
        self.tile.setCheckable(True)
        self.tile.toggled.connect(self.refresh)
        self.zoom = button("100%", lambda: self.canvas.fit(1), "text", "View at 1:1")
        self.canvas.scale_changed.connect(self.zoom.setText)
        for w in (self.mode, self.channel, self.mip):
            w.currentIndexChanged.connect(self.refresh)
        row(
            lay,
            self.mode,
            self.channel,
            self.tile,
            None,
            self.mip,
            self.zoom,
            button("Fit", self.canvas.fit, "text"),
        )
        lay.addWidget(self.canvas, 1)
        self.detail = label("", "mono")
        self.detail.setMinimumWidth(160)
        self.delta = label("", "mono")
        row(lay, (self.detail, 1), self.delta)
        rule(lay)
        self.frame_title = label("CELS", "section")
        self.frame_title.setMinimumWidth(42)
        self.play = button("▶  Play", self.toggle)
        self.fps = QSpinBox()
        self.fps.setRange(1, 60)
        self.fps.setValue(5)
        self.fps.setSuffix(" fps")
        self.fps.valueChanged.connect(lambda n: self.timer.setInterval(round(1000 / n)))
        row(
            lay,
            self.frame_title,
            None,
            self.play,
            self.fps,
            button("←", lambda: self.shift(-1), "text", "Move left"),
            button("→", lambda: self.shift(1), "text", "Move right"),
            button("+ Add", self.add),
            button("−", self.remove, "", "Remove selected cel"),
        )
        self.frames = QListWidget()
        self.frames.setObjectName("frames")
        self.frames.setViewMode(QListView.ViewMode.IconMode)
        self.frames.setMovement(QListView.Movement.Static)
        self.frames.setWrapping(False)
        self.frames.setIconSize(QSize(48, 48))
        self.frames.setFixedHeight(94)
        self.frames.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.frames.currentRowChanged.connect(self.cel_changed)
        lay.addWidget(self.frames)

    def right(self, panels):
        outer, stack = box(True, "panel", 0, 0)
        outer.setFixedWidth(287)
        panels.addWidget(outer)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel, lay = box(True, "panel", 17, 11)
        scroll.setWidget(panel)
        stack.addWidget(scroll)
        row(
            lay,
            label("OUTPUT", "section"),
            None,
            button("Reset", self.reset, "text", "Restore the opened material"),
        )
        self.profiles = combo([(v.title, k) for k, v in PROFILES.items()])
        self.format = combo([])
        self.resize_mode = combo(
            [
                ("Keep dimensions", "reject"),
                ("Nearest power of two", "nearest"),
                ("Round down", "down"),
                ("Pad  ·  top left", "pad"),
            ]
        )
        self.levels = combo(
            [("Automatic", 0)]
            + [(f"{n} level" + ("s" if n != 1 else ""), n) for n in range(1, 15)]
        )
        self.levels.setToolTip(
            "Automatic stores one level over 256 px for OpenJKDF2, OpenJedaii and JK Zone."
        )
        for title, w in (
            ("Game profile", self.profiles),
            ("Pixel format", self.format),
            ("Image size", self.resize_mode),
            ("Mip levels", self.levels),
        ):
            lay.addWidget(label(title, "muted"))
            lay.addWidget(w)
        self.dither = combo(
            [
                ("No dithering", "none"),
                ("Ordered  ·  8 × 8", "ordered"),
                ("Floyd–Steinberg  ·  8 bit", "diffusion"),
            ]
        )
        self.dither.setToolTip(
            "Use ordered dithering for tiling. Floyd–Steinberg diffuses error across an indexed image."
        )
        lay.addWidget(self.dither)
        rule(lay)
        lay.addWidget(label("TRANSPARENCY", "section"))
        self.transparency = combo(
            [
                ("Detect from alpha", None),
                ("Force color key", True),
                ("Force opaque", False),
            ]
        )
        self.threshold = QSlider(H)
        self.threshold.setRange(0, 255)
        self.threshold.setValue(128)
        self.thnum = label("128", "mono")
        lay.addWidget(self.transparency)
        row(lay, label("Cutoff", "muted"), (self.threshold, 1), self.thnum)
        self.key = QSpinBox()
        self.key.setRange(0, 255)
        self.magenta = QCheckBox("Magenta")
        self.magenta.setToolTip("Make pure magenta (#FF00FF) transparent")
        self.black = QCheckBox("Black")
        self.black.setToolTip("Make pure black (#000000) transparent")
        row(lay, self.magenta, self.black, None, label("Index", "muted"), self.key)
        self.glow = combo(
            [
                ("Use all colors", "allow"),
                ("Exclude fixed light", "exclude"),
                ("Only fixed light", "only"),
            ]
        )
        lay.addWidget(self.glow)
        rule(lay)
        row(
            lay,
            label("PREFLIGHT", "section"),
            None,
            button("Details", self.report, "text"),
        )
        self.verdict = label("", "good")
        self.remark = label("", "muted")
        self.remark.setWordWrap(True)
        self.remark.setMaximumWidth(244)
        lay.addWidget(self.verdict)
        lay.addWidget(self.remark)
        lay.addStretch()
        self.profiles.currentIndexChanged.connect(self.profile_changed)
        self.sync_format("rgb565")
        for w in (
            self.format,
            self.resize_mode,
            self.levels,
            self.glow,
            self.dither,
            self.transparency,
        ):
            w.currentIndexChanged.connect(self.modify)
        for w in (self.key, self.threshold):
            w.valueChanged.connect(self.modify)
        self.magenta.toggled.connect(self.modify)
        self.black.toggled.connect(self.modify)

    def browse(self):
        files = QFileDialog.getOpenFileNames(
            self, "Open materials and images", "", FILTER
        )[0]
        if files:
            self.open_paths(files)

    def folder(self):
        name = QFileDialog.getExistingDirectory(self, "Open material folder")
        if name:
            self.open_paths([name])

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and all(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open_paths([u.toLocalFile() for u in e.mimeData().urls()])

    def fail(self, error):
        QMessageBox.warning(self, "Coda Prism", str(error))

    def allow_change(self):
        if not self.changed:
            return True
        return (
            QMessageBox.question(
                self,
                "Unsaved edit",
                "Discard current material edits?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Discard
        )

    def examples(self):
        if self.allow_change():
            self.set_collection(None, list(range(len(STUDIES))), "Studio studies")

    def set_collection(self, src, items, title, *, review_profile=None):
        self.library_timer.stop()
        self.library_path = src
        self.collection = items
        self.review_profile = review_profile
        self.indy_library = any(".cnd::" in str(ref).lower() for ref in items)
        self.search.clear()
        self.files.blockSignals(True)
        self.files.clear()
        cut(self.library_title, title, 194)
        for path in items:
            if isinstance(path, int):
                item = QListWidgetItem(thumbnail(specimen(path)[0]), STUDIES[path])
            else:
                short = path.replace("\\", "/").split("::")[-1].split("/")[-1]
                item = QListWidgetItem(short)
                item.setToolTip(path)
            item.setData(USER, path)
            self.files.addItem(item)
        self.files.setCurrentRow(0)
        self.files.blockSignals(False)
        self.filter("")
        if items:
            self.choose(self.files.item(0), True)

    def filter(self, text):
        count = 0
        for i in range(self.files.count()):
            it = self.files.item(i)
            hide = (
                text.casefold()
                not in (it.text() + " " + it.toolTip().split("::", 1)[-1]).casefold()
            )
            it.setHidden(hide)
            count += int(not hide)
        self.icon_timer.start(90)
        self.count.setText(f"{count:,} material" + ("s" if count != 1 else ""))

    def open_paths(self, paths):
        try:
            path = str(paths[0])
            if path.lower().endswith(PALETTES):
                self.load_palette(path)
                self.auto_cmp.setChecked(False)
                return
            if not self.allow_change():
                return
            review = None
            if Path(path).is_dir():
                names = [str(p) for p in sorted(Path(path).iterdir()) if p.is_file()]
            elif path.lower().endswith(ARCHIVES):
                with archives.open_archive(path) as library:
                    members = library.names()
                    if path.lower().endswith(".gob") and len(members) <= 4:
                        all_files = library.names(all_files=True)
                        review = interop.red_profile(library, all_files)
                        if not review and droid.review_layout(all_files):
                            review = "droid"
                names = [path + "::" + s for s in members]
            else:
                names = [str(p) for p in paths]
            palette_refs = [s for s in names if s.lower().endswith(PALETTES)]
            materials = [
                s
                for s in names
                if s.lower().endswith((".mat", ".bm", ".mtm", ".mat16s") + IMAGE_EXT)
            ]
            if any(n.lower().endswith(".bm") for n in materials):
                for external in ("DARK.GOB", "dark.gob"):
                    base = Path(path.split("::")[0]).with_name(external)
                    if base.is_file() and str(base) != path:
                        palette_refs.extend(
                            str(base) + "::" + s
                            for s in archives.list_members(base)
                            if s.lower().endswith((".pal", ".cmp"))
                        )
                        break
            previous_palette = (self.pal_ref, self.pal, self.parked_palette)
            if materials and path.lower().endswith(ARCHIVES) and not palette_refs:
                self.load_palette(None, repaint=False)
            if palette_refs:
                for ref in palette_refs:
                    self.add_palette(ref)
                preview = next(
                    (
                        r
                        for r in palette_refs
                        if review
                        and r.lower()
                        .replace("\\", "/")
                        .endswith("::misc/cmp/preview.cmp")
                    ),
                    None,
                )
                self.load_palette(
                    preview
                    or next(
                        (
                            r
                            for r in palette_refs
                            if r.lower().endswith(
                                ("dflt.cmp", "textures.cmp", "secbase.pal")
                            )
                        ),
                        palette_refs[0],
                    ),
                    repaint=not materials,
                )
            if materials:
                try:
                    self.candidates = (
                        palette_refs
                        if Path(path).is_dir() or path.lower().endswith(ARCHIVES)
                        else []
                    )
                    self.set_collection(
                        path,
                        materials,
                        Path(path).name
                        if Path(path).is_dir() or path.lower().endswith(ARCHIVES)
                        else "Opened files",
                        review_profile=review,
                    )
                    self.preferences.record(path)
                except Exception:
                    self.pal_ref, self.pal, self.parked_palette = previous_palette
                    self.palettes.blockSignals(True)
                    self.palettes.setCurrentIndex(
                        max(0, self.palettes.findData(self.pal_ref))
                    )
                    self.palettes.blockSignals(False)
                    self.palettes.setToolTip(self.pal_ref or "No CMP selected")
                    raise
            elif not palette_refs:
                raise ValueError(
                    "No readable MATs, images or palettes in this selection."
                )
        except Exception as exc:
            self.fail(exc)

    def navigate(self, n):
        if n >= 0:
            self.library_timer.start(160)

    def choose(self, item, force=False):
        self.library_timer.stop()
        if not item:
            return
        ref = item.data(USER)
        if not force and (ref == self.ref or not self.allow_change()):
            for i, path in enumerate(self.collection):
                if path == self.ref:
                    self.files.blockSignals(True)
                    self.files.setCurrentRow(i)
                    self.files.blockSignals(False)
                    break
            return
        try:
            mat = None
            meta = {}
            active = self.parked_palette or (self.pal_ref, self.pal)
            if isinstance(ref, int):
                frames = list(specimen(ref))
            elif ref.lower().endswith((".mat", ".bm", ".mtm", ".mat16s")):
                if ref.lower().endswith(".bm"):
                    mat, meta = read_bm(archives.read_bytes(ref))
                elif ref.lower().endswith((".mtm", ".mat16s")):
                    mat, _, _ = read_recipe(ref, active[1])
                else:
                    mat = codec.read_mat(archives.read_bytes(ref))
                frames = decode_all(mat, None if mat.palette else active[1])
            else:
                frames = images_from(ref, active[1])
            if mat and mat.palette and active[1]:
                # Hide the external CMP for this cel set. Keep its captured colors
                # when navigating back to another material in the same collection.
                self.bind_palette(None, None, repaint=False)
                self.parked_palette = active
            elif self.parked_palette:
                self.bind_palette(*active, repaint=False)
            self.load(ref, item.text(), frames, mat)
            self.browser.guess()
            if meta.get("fps"):
                self.fps.setValue(meta["fps"])
            item.setIcon(thumbnail(frames[0]))
        except Exception as exc:
            self.files.blockSignals(True)
            self.files.setCurrentRow(
                self.collection.index(self.ref) if self.ref in self.collection else -1
            )
            self.files.blockSignals(False)
            if force:
                raise
            self.fail(exc)

    def load(self, ref, title, frames, mat=None):
        self.timer.stop()
        self.play.setText("▶  Play")
        self.ref = ref
        self.name = title
        cut(self.title, title, 230)
        self.setWindowTitle(title + "   /   Coda Prism")
        self.original = mat
        self.original_images = frames
        self.canvas.fit(
            self.canvas.zoom if self.preferences.keep_zoom.isChecked() else 0
        )
        self.reset(loading=True)

    def reset(self, loading=False):
        self.busy = True
        self.edited = self.changed = False
        self.history = []
        self.images = list(self.original_images)
        self.keep_source.blockSignals(True)
        self.keep_source.setChecked(False)
        self.keep_source.blockSignals(False)
        self.keep_source.setToolTip("Preserve this source when choosing another CMP.")
        if self.source_cmp and not loading:
            self.bind_palette(*self.source_cmp, repaint=False)
        self.source_cmp = None
        if (
            loading
            and self.preferences.keep_output.isChecked()
            and not self.original
            and not isinstance(self.ref, int)
        ):
            self.busy = False
            self.show_frames()
            self.schedule()
            return
        self.dither.setCurrentIndex(0)
        self.magenta.setChecked(False)
        self.black.setChecked(False)
        self.glow.setCurrentIndex(0)
        self.transparency.setCurrentIndex(0)
        self.threshold.setValue(128)
        self.key.setValue(0)
        self.levels.setCurrentIndex(0)
        if not loading or not self.preferences.keep_light.isChecked():
            self.light.setValue(63)
        self.resize_mode.setCurrentIndex(0)
        self.mip.setCurrentIndex(0)
        self.mode.setCurrentIndex(0)
        self.channel.setCurrentIndex(0)
        if self.original:
            fmt = self.original.format
            if (
                loading
                and isinstance(self.ref, str)
                and not self.preferences.keep_output.isChecked()
            ):
                containers = self.ref.lower().replace("\\", "/").split("::")[:-1]
                if self.review_profile:
                    select(self.profiles, self.review_profile)
                elif self.indy_library or any(n.endswith(".cnd") for n in containers):
                    select(self.profiles, "indy")
                elif any(n.endswith(".lab") for n in containers):
                    select(self.profiles, "grim")
                elif any(
                    n.rsplit("/", 1)[-1] in ("dwcd.gob", "dwhd.gob", "dwmin.gob")
                    for n in containers
                ):
                    select(self.profiles, "droid")
                elif any(n.endswith(".goo") for n in containers):
                    select(self.profiles, "mots")
            if fmt not in PROFILES[self.profiles.currentData()].formats:
                select(self.profiles, "custom")
            self.sync_format(fmt)
            if self.original.textures:
                t = self.original.textures[0]
                self.key.setValue(min(255, t.key))
                select(self.levels, len(t.levels))
        else:
            self.sync_format(
                ("rgba5551" if self.profiles.currentData() == "indy" else "rgba1555")
                if any(frame.getextrema()[3][0] < 255 for frame in self.images)
                else "rgb565"
            )
            select(self.resize_mode, "nearest")
        self.busy = False
        self.show_frames()
        self.schedule()

    def sync_format(self, wanted):
        cfg = PROFILES[self.profiles.currentData()]
        self.format.blockSignals(True)
        self.format.clear()
        for key in cfg.formats:
            self.format.addItem(TITLES.get(key, key), key)
        select(self.format, wanted)
        self.format.blockSignals(False)

    def profile_changed(self):
        if self.busy:
            return
        self.sync_format(self.format.currentData())
        self.levels.blockSignals(True)
        self.levels.setCurrentIndex(0)
        self.levels.blockSignals(False)
        self.modify()

    def modify(self):
        if not self.busy:
            self.edited = self.changed = True
            self.schedule()

    def select_key(self, i):
        if self.key.isEnabled():
            self.key.setValue(i)

    def options(self):
        indexed = self.format.currentData() == "indexed"
        return Options(
            self.profiles.currentData(),
            self.format.currentData(),
            self.levels.currentData(),
            self.resize_mode.currentData(),
            self.dither.currentData() == "ordered",
            self.threshold.value(),
            self.key.value() if indexed else 0,
            self.magenta.isChecked(),
            self.glow.currentData() if indexed else "allow",
            self.transparency.currentData() if self.transparency.isEnabled() else None,
            diffusion=indexed and self.dither.currentData() == "diffusion",
            black=self.black.isChecked(),
        )

    def schedule(self):
        self.debounce.stop()
        self.pool.clear()
        self.revision += 1
        self.output = None
        self.save.setEnabled(False)
        self.export_png.setEnabled(False)
        self.thnum.setText(str(self.threshold.value()))
        fmt = self.format.currentData()
        self.dither.model().item(2).setEnabled(fmt == "indexed")
        if fmt != "indexed" and self.dither.currentData() == "diffusion":
            self.dither.blockSignals(True)
            self.dither.setCurrentIndex(0)
            self.dither.blockSignals(False)
        self.keep_source.setEnabled(
            bool(
                self.original
                and self.original.bpp == 8
                and self.original.textures
                and (self.pal or self.original.palette or self.source_cmp)
            )
        )
        self.key.setEnabled(fmt == "indexed")
        self.glow.setEnabled(fmt == "indexed" and bool(self.pal and self.pal.lights))
        self.transparency.setEnabled(fmt in ("indexed", "rgb565", "rgb555", "rgb24"))
        mask = bool(
            self.original
            and not self.edited
            and any(t.extra_flags & 2 for t in self.original.textures)
        )
        self.light.setEnabled(
            mask or bool(self.pal and self.pal.lights and fmt == "indexed")
        )
        self.swatches.key = self.key.value() if fmt == "indexed" else -1
        if self.original and not self.edited:
            self.baked(
                self.revision,
                (
                    self.original,
                    self.images,
                    check(self.original, self.profiles.currentData()),
                ),
            )
            return
        self.verdict.setText("Encoding…")
        self.remark.setText("")
        self.status.setText("Building the output preview…")
        self.debounce.start(70)

    def start_bake(self):
        if (
            self.original
            and self.original.kind == 0
            and self.format.currentData() == "indexed"
        ):
            self.baked(
                self.revision,
                (
                    self.original,
                    self.images,
                    check(self.original, self.profiles.currentData()),
                ),
            )
            return
        if (
            self.original
            and self.original.bpp == 8
            and not (self.pal or self.original.palette)
        ):
            self.baked(
                self.revision, "Load a matching CMP before converting indexed colors."
            )
            return
        self.pool.start(
            Bake(
                self.events,
                self.revision,
                list(self.images),
                self.options(),
                self.pal or (self.original and self.original.palette),
            )
        )

    @Slot(int, object)
    def baked(self, revision, result):
        if revision != self.revision:
            return
        if isinstance(result, str):
            self.verdict.setStyleSheet("color:#ffbd8b")
            self.verdict.setText("Check settings")
            self.remark.setText(result)
            self.status.setText("Showing source only")
            self.detail.setText("Source")
            self.delta.clear()
            self.subtitle.clear()
            im = self.images[max(0, self.frames.currentRow())]
            self.canvas.show_image(im, im, "Source", "RGBA", False)
            self.update_colors()
            return
        self.output, self.prepared, self.validation = result
        valid = self.validation["ok"]
        grows = valid and self.validation.get("grows_with_distance")
        self.verdict.setText(
            "Grows with distance"
            if grows
            else "✓   Within profile"
            if valid
            else "Outside profile"
        )
        self.verdict.setStyleSheet(
            "color:" + ("#7ce1d4" if valid and not grows else "#ffbd8b")
        )
        msg = self.validation["errors"] + self.validation["warnings"]
        indexed = self.output.bpp == 8 and not (self.pal or self.output.palette)
        if indexed:
            msg.insert(
                0,
                "Index values shown in grayscale. Load the matching CMP to see color.",
            )
        self.remark.setText(" ".join(msg) or "Ready to save.")
        self.save.setEnabled(valid or not self.edited)
        self.export_png.setEnabled(True)
        size = len(self.output.to_bytes())
        self.subtitle.setText(f"{self.output.bpp} bit   /   {size / 1024:,.1f} KiB")
        self.status.setText(
            (
                "Original bytes preserved"
                if self.original and not self.edited
                else "Encoded preview"
            )
            + ("    ·    Grayscale indices" if indexed else "")
            + "    ·    "
            + PROFILES[self.profiles.currentData()].title
        )
        self.cel_changed()

    def cel_changed(self):
        if self.busy or not self.output:
            return
        i = max(0, self.frames.currentRow())
        if i >= len(self.output.cels):
            return
        c = self.output.cels[i]
        levels = (
            len(self.output.textures[c.texture].levels) if c.texture is not None else 1
        )
        last = max(0, self.mip.currentIndex())
        self.mip.blockSignals(True)
        self.mip.clear()
        self.mip.addItems(["Base"] + [f"Mip {k}" for k in range(1, levels)])
        self.mip.setCurrentIndex(min(levels - 1, last))
        self.mip.blockSignals(False)
        self.refresh()

    def update_colors(self):
        pal = self.pal or (self.output and self.output.palette)
        light = self.light.value() if self.light.isEnabled() else 63
        self.lightnum.setText(str(light))
        if pal:
            self.swatches.colors = pal.lit(light if pal.lights else 63)
            self.swatches.full = pal.fullbright
        else:
            self.swatches.colors = [(i, i, i) for i in range(256)]
            self.swatches.full = ()
        self.swatches.update()

    def refresh(self):
        if self.busy:
            return
        self.update_colors()
        if not self.output:
            return
        n = max(0, self.frames.currentRow())
        m = max(0, self.mip.currentIndex())
        light = self.light.value() if self.light.isEnabled() else 63
        out = self.output.image(n, m, self.pal, light)
        binding = self.output.cels[n].texture
        can_simulate = binding is not None and self.output.bpp == 16
        for index in range(4, self.mode.count()):
            self.mode.model().item(index).setEnabled(can_simulate)
        if not can_simulate and self.mode.currentIndex() >= 4:
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(0)
            self.mode.blockSignals(False)
        display = self.mode.currentText()
        special = display in ("JK upload", "JK wipe", "Visibility")
        if (
            not special
            and binding is not None
            and self.output.textures[binding].extra_flags & 2
            and self.channel.currentText() != "Alpha"
        ):
            out = lit_mask(out, light)
        src = self.prepared[n]
        channel = self.channel.currentText()
        self.channel.setEnabled(display != "Visibility")
        self.export_png.setText("Export proof" if special else "Export image")
        if special:
            src = out
            if display == "Visibility":
                out = jk16.image(self.output, n, m, "jk16-changes").convert("RGBA")
                channel = "RGBA"
            else:
                out = jk16.image(self.output, n, m)
        if out.size != src.size:
            src = src.resize(out.size, Image.Resampling.BOX)
        indices = None
        if self.output.bpp == 8:
            indices = (
                self.output.textures[binding].levels[m]
                if binding is not None
                else bytes([self.output.cels[n].color]) * (out.width * out.height)
            )
        self.canvas.show_image(
            src,
            out,
            "Wipe" if display == "JK wipe" else display,
            channel,
            self.tile.isChecked(),
            indices,
        )
        self.detail.setText(
            f"{out.width} × {out.height}   /   {self.output.format.upper()}   /   {self.mip.count()} LV"
        )
        if special:
            tex = self.output.textures[binding]
            loss = jk16.counts(self.output, tex, tex.levels[m])
            self.detail.setText(
                "Orange · lost   /   Cyan · gained"
                if display == "Visibility"
                else f"{self.output.format.upper()}  →  JK {jk16.layout(tex).upper()}"
            )
            self.delta.setText(f"−{loss['lost']:,}  /  +{loss['gained']:,} px")
            self.delta.setToolTip(
                "Visibility changes at alpha 128 before filtering, blending and lighting. Emission is excluded."
            )
            return
        self.delta.setToolTip("")
        measure = metrics(src, out)
        self.delta.setText(
            "Exact" if measure["exact"] else f"RGB MAE  {measure['rgb_mae']:.2f}"
        )

    def show_frames(self, n=0):
        self.frames.blockSignals(True)
        self.frames.clear()
        for i, im in enumerate(self.images):
            item = QListWidgetItem(thumbnail(im), f"{i:02}")
            item.setToolTip(f"Cel {i} (frame {i + 1} of {len(self.images)})")
            self.frames.addItem(item)
        self.frames.setCurrentRow(min(n, len(self.images) - 1))
        self.frames.blockSignals(False)
        self.frame_title.setText(f"CELS  {len(self.images):02}")
        self.play.setEnabled(len(self.images) > 1)

    def toggle(self):
        if self.timer.isActive():
            self.timer.stop()
            self.play.setText("▶  Play")
        elif len(self.images) > 1:
            self.timer.start(round(1000 / self.fps.value()))
            self.play.setText("Ⅱ  Pause")

    def step(self):
        self.frames.setCurrentRow((self.frames.currentRow() + 1) % len(self.images))

    def rearrange(self, frames, n):
        if self.original and self.original.kind == 0:
            return self.fail(
                "Use New color MAT to enter a new sequence of palette indices."
            )
        if self.timer.isActive():
            self.toggle()
        self.history = (
            self.history
            + [(self.images, self.frames.currentRow(), self.edited, self.options())]
        )[-16:]
        self.images = frames
        self.show_frames(n)
        self.modify()

    def undo(self):
        if self.history:
            self.images, n, was_edited, prior = self.history.pop()
            self.edited = was_edited or self.options() != prior
            self.changed = True
            self.show_frames(n)
            self.schedule()

    def add(self):
        files = QFileDialog.getOpenFileNames(
            self, "Append animation cels", "", PICTURES + ";;Material (*.mat)"
        )[0]
        if files:
            try:
                more = [im for f in files for im in images_from(f, self.pal)]
                self.rearrange(self.images + more, len(self.images))
            except Exception as e:
                self.fail(e)

    def replace_cel(self):
        name = QFileDialog.getOpenFileName(self, "Replace selected cel", "", PICTURES)[
            0
        ]
        if not name:
            return
        try:
            i = max(0, self.frames.currentRow())
            self.rearrange(
                self.images[:i] + images_from(name, self.pal) + self.images[i + 1 :], i
            )
        except Exception as exc:
            self.fail(exc)

    def transform(self, op):
        i = max(0, self.frames.currentRow())
        self.rearrange(
            self.images[:i] + [self.images[i].transpose(op)] + self.images[i + 1 :], i
        )

    def remove(self):
        n = self.frames.currentRow()
        if n >= 0 and len(self.images) > 1:
            self.rearrange(self.images[:n] + self.images[n + 1 :], n)

    def shift(self, direction):
        i = self.frames.currentRow()
        j = i + direction
        if 0 <= j < len(self.images):
            images = list(self.images)
            images[i], images[j] = images[j], images[i]
            self.rearrange(images, j)

    def pick_palette(self):
        path = QFileDialog.getOpenFileName(
            self,
            "Choose colormap",
            "",
            "Palettes (*.cmp *.pal *.gpl *.vga *.act *.gob *.goo *.lab *.iso)",
        )[0]
        if not path:
            return
        try:
            if path.lower().endswith(ARCHIVES):
                refs = [
                    p
                    for p in archives.list_members(path)
                    if p.lower().endswith(PALETTES)
                ]
                if not refs:
                    raise ValueError("No palettes in this library.")
                for r in refs:
                    self.add_palette(path + "::" + r)
                self.load_palette(
                    path
                    + "::"
                    + next((r for r in refs if r.lower().endswith("dflt.cmp")), refs[0])
                )
            else:
                self.load_palette(path)
            self.auto_cmp.setChecked(False)
        except Exception as exc:
            self.fail(exc)

    def export_palette(self):
        pal = self.pal or (self.output and self.output.palette)
        if not pal:
            return self.fail("Select a colormap first.")
        dest = QFileDialog.getSaveFileName(
            self,
            "Export palette at the current light level",
            "palette",
            "Swatches (*.png);;Photoshop (*.act);;JASC (*.pal);;GIMP (*.gpl);;VGA (*.vga)",
        )[0]
        if dest:
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    data = ops.palette(
                        captured_palette(tmp, pal),
                        dest,
                        self.light.value() if self.light.isEnabled() else 63,
                    )
                    self.status.setText("Exported  ·  " + data["output"])
            except (ValueError, OSError) as exc:
                self.fail(exc)

    def add_palette(self, path):
        if path and self.palettes.findData(path) < 0:
            self.palettes.addItem(
                path.replace("\\", "/").split("::")[-1].split("/")[-1], path
            )
            self.palettes.setItemData(
                self.palettes.count() - 1, path, Qt.ItemDataRole.ToolTipRole
            )

    def choose_palette(self):
        if not self.busy:
            try:
                self.load_palette(self.palettes.currentData())
                self.auto_cmp.setChecked(False)
            except Exception as e:
                self.fail(e)
                self.palettes.blockSignals(True)
                select(self.palettes, self.pal_ref)
                self.palettes.blockSignals(False)

    def pin_source(self, active):
        if active:
            self.auto_cmp.setChecked(False)
            self.source_cmp = (self.pal_ref, self.pal)
            self.keep_source.setToolTip(
                "Locked to "
                + (self.pal_ref or "embedded palette")
                + ". Choose a target CMP to requantize. Reset restores the source."
            )
        else:
            self.source_cmp = None
            self.keep_source.setToolTip(
                "Preserve this source when choosing another CMP."
            )
            self.bind_palette(self.pal_ref, self.pal, True)

    def load_palette(self, ref, repaint=True):
        self.bind_palette(ref, palette_for(ref), repaint)

    def bind_palette(self, ref, pal, repaint):
        self.parked_palette = None
        self.pal_ref = ref
        self.pal = pal
        self.add_palette(ref)
        self.palettes.blockSignals(True)
        self.palettes.setCurrentIndex(self.palettes.findData(ref) if ref else 0)
        self.palettes.blockSignals(False)
        self.palettes.setToolTip(ref or "No CMP selected")
        self.icon_timer.start(100)
        if repaint:
            if self.source_cmp:
                if self.format.currentData() == "indexed" and self.source_cmp != (
                    ref,
                    pal,
                ):
                    self.edited = self.changed = True
                self.schedule()
                return
            if self.original and self.original.bpp == 8:
                rebound = decode_all(self.original, pal)
                replacements = {id(a): b for a, b in zip(self.original_images, rebound)}

                def rebind(frames):
                    return [replacements.get(id(frame), frame) for frame in frames]

                self.images = rebind(self.images)
                self.history = [
                    (rebind(frames), i, edited, opt)
                    for frames, i, edited, opt in self.history
                ]
                self.original_images = rebound
                self.show_frames(max(0, self.frames.currentRow()))
            if self.edited and (
                self.format.currentData() == "indexed"
                or (self.original and self.original.bpp == 8)
            ):
                self.changed = True
            self.schedule()

    def copy(self):
        if self.canvas.im is not None:
            QApplication.clipboard().setPixmap(pixmap(self.canvas.im))

    def paste(self):
        im = QApplication.clipboard().image()
        if not im.isNull() and self.allow_change():
            im = im.convertToFormat(im.Format.Format_RGBA8888)
            self.load(
                None,
                "Clipboard",
                [
                    Image.frombytes(
                        "RGBA", (im.width(), im.height()), bytes(im.constBits())
                    )
                ],
            )
            self.changed = True

    def publish_desktop(self, path, data, title="Saved"):
        backup = desktop_save(path, data, self.preferences.backup.isChecked())
        self.status.setText(
            f"{title}  ·  {path}"
            + (f"   /   Backup  ·  {backup.name}" if backup else "")
        )

    def save_mat(self):
        if self.output and self.save.isEnabled():
            path = QFileDialog.getSaveFileName(
                self, "Save material", Path(self.name).stem + ".mat", "Material (*.mat)"
            )[0]
            if path:
                try:
                    self.publish_desktop(path, self.output.to_bytes())
                    self.changed = False
                except Exception as e:
                    self.fail(e)

    def save_png(self):
        if self.output:
            path = QFileDialog.getSaveFileName(
                self,
                "Export output cel",
                Path(self.name).stem + ".png",
                "Images (*.png *.bmp *.tga *.tif *.tiff *.webp *.jpg *.jpeg *.gif)",
            )[0]
            if path:
                try:
                    mat = self.output
                    if self.mode.currentText() in (
                        "JK upload",
                        "JK wipe",
                        "Visibility",
                    ):
                        chan = (
                            "jk16-changes"
                            if self.mode.currentText() == "Visibility"
                            else (
                                "jk16-alpha"
                                if self.channel.currentText() == "Alpha"
                                else "jk16"
                            )
                        )
                        sample = jk16.image(
                            mat,
                            max(0, self.frames.currentRow()),
                            self.mip.currentIndex(),
                            chan,
                        )
                        if chan == "jk16":
                            key = self.channel.currentText()
                            if key == "RGB":
                                sample = sample.convert("RGB")
                            elif key != "RGBA":
                                sample = sample.getchannel(key[0])
                        self.publish_desktop(
                            path, ops.image_bytes(sample, path), "Saved JK upload proof"
                        )
                        return
                    fn = mat.indexed_image if mat.bpp == 8 else mat.image
                    data = ops.image_bytes(
                        fn(
                            max(0, self.frames.currentRow()),
                            self.mip.currentIndex(),
                            self.pal,
                            self.light.value() if self.light.isEnabled() else 63,
                        ),
                        path,
                    )
                    self.publish_desktop(path, data)
                except Exception as e:
                    self.fail(e)

    def solid(self):
        text, ok = QInputDialog.getText(
            self,
            "Color-only material",
            "Palette indices in cel order (0–255)",
            text="1, 2, 3",
        )
        if ok and self.allow_change():
            try:
                mat = codec.solid_mat([int(i.strip()) for i in text.split(",")])
                self.load(None, "Solid.mat", decode_all(mat, self.pal), mat)
                self.changed = True
            except Exception as e:
                self.fail(e)

    def show_report(self, title, data, parent=None):
        dialog = QDialog(parent or self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setStyleSheet("font:13px Consolas; padding:12px;")
        text.setReadOnly(True)
        text.setPlainText(json.dumps(data, indent=2, ensure_ascii=False))
        layout.addWidget(text)
        arguments = patches.indy_test_arguments(data)
        if arguments:

            def copy_arguments():
                QApplication.clipboard().setText(json.dumps(arguments))
                copy.setText("Copied Indy test arguments")

            copy = button("Copy Indy test arguments", copy_arguments)
            target = arguments.get("level", "00_cyn.cnd")
            copy.setToolTip(
                f"OpenJedaii MCP 1.7 · {target} · Set indy_test_level to this saved file, "
                "then use the copied JSON with indy_inspect or indy_run. No paths are copied."
            )
            layout.addWidget(copy)
        layout.addWidget(button("Done", dialog.accept))
        dialog.resize(670, 520)
        dialog.exec()

    def report(self):
        if self.output:
            self.show_report(
                "Material details", {"preflight": self.validation, **self.output.info()}
            )

    def audit(self):
        path = self.library_path
        if not path or not (path.lower().endswith(ARCHIVES) or Path(path).is_dir()):
            return self.fail("Open a folder or game archive to scan it.")
        try:
            self.show_report(
                "Library inspection", ops.audit(path, self.profiles.currentData())
            )
        except Exception as e:
            self.fail(e)

    def refs(self):
        source = QFileDialog.getOpenFileName(
            self,
            "Find material references",
            "",
            "Models and levels (*.3do *.jkl *.ndy)",
        )[0]
        if source:
            folder = QFileDialog.getExistingDirectory(
                self, "Select MAT directory, or cancel to list references only"
            )
            try:
                self.show_report(
                    "Material dependencies", ops.references(source, folder or None)
                )
            except Exception as e:
                self.fail(e)

    def destination(self, title, stem, parent=None):
        parent = parent or self
        root = QFileDialog.getExistingDirectory(
            parent, title + "  ·  choose parent directory"
        )
        if not root:
            return None
        name, ok = QInputDialog.getText(parent, title, "New folder name", text=stem)
        if ok:
            if (
                not name.strip()
                or name in (".", "..")
                or Path(name).name != name
                or ":" in name
            ):
                raise ValueError("Choose one new folder name.")
            return str(Path(root) / name)

    def workbench(self, tool):
        self.timer.stop()
        self.play.setText("▶  Play")
        try:
            panel = tool(self)
            panel.exec()
            panel.deleteLater()
        except Exception as exc:
            self.fail(exc)

    def stage(self, task):
        if not self.output:
            return self.fail("Wait for a valid output first.")
        try:
            filename = stem(self.name) + ".mat"
            dest = self.destination(task.title(), Path(filename).stem + "-" + task)
            if not dest:
                return
            with tempfile.TemporaryDirectory() as d:
                src = str(Path(d) / filename)
                save_bytes(src, self.output.to_bytes())
                pal = None
                if self.pal and (self.output.bpp == 8 or task == "jkpaint"):
                    if task == "handoff" and not self.pal.header:
                        raise ValueError(
                            "Use a native CMP for an indexed editor exchange."
                        )
                    pal = captured_palette(d, self.pal)
                if task == "zone":
                    folder, ok = QInputDialog.getItem(
                        self,
                        "JK Zone",
                        "Game resource folder",
                        ["mat", "3do/mat"],
                        0,
                        False,
                    )
                    if not ok:
                        return
                    game, ok = QInputDialog.getItem(
                        self,
                        "JK Zone",
                        "Game",
                        ["jk", "mots"],
                        int(self.profiles.currentData() == "mots"),
                        False,
                    )
                    if not ok:
                        return
                    result = ops.zone([src], dest, game, folder)
                elif task == "jkpaint":
                    selected = max(0, self.frames.currentRow())
                    options = {
                        "All cels   ·   indexed 8-bit": ("jkpaint8", None),
                        "All cels   ·   RGB 24-bit": ("jkpaint24", None),
                        f"Cel {selected + 1}   ·   indexed 8-bit": (
                            "jkpaint8",
                            selected,
                        ),
                        f"Cel {selected + 1}   ·   RGB 24-bit": ("jkpaint24", selected),
                    }
                    choice, ok = QInputDialog.getItem(
                        self,
                        "Export JKPaint bitmaps",
                        "Include all stored mip levels for",
                        list(options),
                        int(self.output.bpp != 8),
                        False,
                    )
                    if not ok:
                        return
                    style, cel = options[choice]
                    result = ops.unpack(src, dest, pal, style=style, cel=cel)
                elif task in ("mat16s", "mtm"):
                    result = ops.recipe(src, dest, pal, style=task)
                elif task == "split_glow":
                    result = ops.split_glow(
                        src, dest, pal, light=self.light.value(), all_mips=True
                    )
                else:
                    result = ops.COMMANDS[task](src, dest, pal)
            self.show_report("Created  ·  " + task, result)
        except Exception as e:
            self.fail(e)

    def proof(self):
        if not self.output:
            return self.fail("Choose a valid material first.")
        path = QFileDialog.getSaveFileName(
            self,
            "Export current mip for all cels",
            Path(self.name).stem + ".webp",
            "Looping WebP (*.webp);;Looping GIF (*.gif);;PNG contact sheet (*.png)",
        )[0]
        if not path:
            return
        try:
            with tempfile.TemporaryDirectory() as folder:
                source = str(Path(folder) / "proof.mat")
                save_bytes(source, self.output.to_bytes())
                ops.proof(
                    source,
                    path,
                    self.pal_ref,
                    self.mip.currentIndex(),
                    self.light.value() if self.light.isEnabled() else 63,
                    self.fps.value(),
                )
            self.status.setText("Exported  ·  " + path)
        except Exception as exc:
            self.fail(exc)

    def rebuild(self):
        source = QFileDialog.getExistingDirectory(
            self, "Choose the folder containing prism.json"
        )
        if source:
            path = QFileDialog.getSaveFileName(
                self, "Create a new material", "rebuilt.mat", "Material (*.mat)"
            )[0]
            if path:
                try:
                    redraw = self.ask_redraw(source)
                    if redraw is not None:
                        self.show_report(
                            "Rebuilt", ops.rebuild(source, path, redraw, self.pal_ref)
                        )
                except Exception as e:
                    self.fail(e)

    def ask_redraw(self, source):
        """Offer to redraw mips that a repainted one left behind. None cancels."""
        _, report = ops._rebuild_data(source)
        count = sum(len(r["kept"]) for r in report.get("outdated_mips", ()))
        if not count:
            return False
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,
            "Smaller mips",
            f"{count} smaller mip{'s' if count > 1 else ''} still show{'' if count > 1 else 's'} the old picture. Redraw from the repainted one?",
            buttons.Yes | buttons.No | buttons.Cancel,
            buttons.Yes,
        )
        return None if answer == buttons.Cancel else answer == buttons.Yes

    def batch(self):
        files = QFileDialog.getOpenFileNames(
            self, "Convert one MAT per image", "", PICTURES
        )[0]
        if files:
            try:
                dest = self.destination("Batch with current settings", "Materials")
                if dest:
                    from dataclasses import asdict

                    self.show_report(
                        "Batch conversion",
                        ops.batch(
                            files,
                            dest,
                            asdict(self.options()) | {"palette": self.pal_ref},
                        ),
                    )
            except Exception as e:
                self.fail(e)

    def light_desk(self):
        if not self.pal or not self.pal.lights:
            return self.fail("Open a native CMP with a light table first.")
        LightDesk(
            self, self.pal, Path(self.pal_ref).name, self.key.value() & 255
        ).exec()

    def tint_palette(self):
        if not self.pal or not self.pal.lights:
            return self.fail("Load a neutral master CMP first.")
        entry, ok = QInputDialog.getText(
            self, "Tint master CMP", "Red, green and blue gains", text="1 0.8 0.65"
        )
        if not ok:
            return
        try:
            r, g, b = map(float, entry.replace(",", " ").split())
            path = QFileDialog.getSaveFileName(
                self, "Create new tinted CMP", "tinted.cmp", "Colormap (*.cmp)"
            )[0]
            if path:
                ops.tint(self.pal_ref, path, r, g, b)
                self.load_palette(path)
        except Exception as e:
            self.fail(e)

    def index_action(self, task):
        if (
            not self.output
            or self.output.version != 50
            or self.output.bpp != 8
            or self.output.kind not in (0, 2)
        ):
            return self.fail("Choose an indexed v50 MAT with external palette.")
        if task != "fill" and not (self.pal and (self.pal.lights or task == "average")):
            return self.fail("Load the source CMP first.")
        try:
            with tempfile.TemporaryDirectory() as directory:
                src = str(Path(directory) / "current.mat")
                save_bytes(src, self.output.to_bytes())
                pal = captured_palette(directory, self.pal)
                if task == "audit":
                    return self.show_report("Lighting audit", ops.light_audit(src, pal))
                if task == "fill":
                    fills = " ".join(str(c.color) for c in self.output.cels)
                    entry, ok = QInputDialog.getText(
                        self, "Cel fill colors", "One index per cel (0–255)", text=fills
                    )
                    if not ok:
                        return
                    indices = list(map(int, entry.replace(",", " ").split()))
                elif task == "remap":
                    choices = [
                        self.palettes.itemData(i) for i in range(self.palettes.count())
                    ]
                    choices = [
                        s
                        for s in choices
                        if s and s.lower().endswith(".cmp") and s != self.pal_ref
                    ]
                    target = None
                    if choices:
                        target, ok = QInputDialog.getItem(
                            self,
                            "Remap light ramps",
                            "Target CMP",
                            ["Browse…"] + choices,
                            1,
                            False,
                        )
                        if not ok:
                            return
                    if not target or target == "Browse…":
                        target = QFileDialog.getOpenFileName(
                            self, "Choose the target CMP", "", "Colormap (*.cmp)"
                        )[0]
                    if not target:
                        return
                path = QFileDialog.getSaveFileName(
                    self,
                    "Write a new material",
                    Path(self.name).stem + "-" + task + ".mat",
                    "Material (*.mat)",
                )[0]
                if path:
                    if task == "fill":
                        result = ops.fill(src, path, indices)
                    elif task == "average":
                        result = ops.average_fill(src, pal, path)
                    else:
                        result = ops.remap(src, pal, target, path)
                    self.show_report("Saved a new material", result)
        except Exception as exc:
            self.fail(exc)

    def generate_palette(self):
        source = QFileDialog.getOpenFileName(
            self, "Choose a palette source", "", PICTURES
        )[0]
        if source:
            dest = QFileDialog.getSaveFileName(
                self, "Create a new CMP", Path(source).stem + ".cmp", "Colormap (*.cmp)"
            )[0]
            if dest:
                try:
                    ops.make_palette(source, dest)
                    self.load_palette(dest)
                except Exception as e:
                    self.fail(e)

    def help(self):
        QMessageBox.information(
            self,
            "Using Coda Prism",
            "Open a MAT, image, archive or ISO, or drag files into the studio. Choose a matching CMP for indexed color. "
            "A newly opened MAT keeps its original bytes. Adjusting settings rebuilds all textures and mip levels from the visible source cels. "
            "Use an editable mip folder for individual levels. Under Libraries and projects, patch a copy of an archive to preserve other resources.\n\n"
            "Ctrl+O   Open     Ctrl+S   Save MAT     Ctrl+E   Export PNG\n"
            "Space   Play     T   Tile     F   Fit     Ctrl+Z   Undo cel change\n"
            "Wheel   Zoom     Drag   Pan     Double-click   Fit\n\n"
            "Wipe compares the resized source and decoded output. Difference shows absolute error multiplied by eight. "
            "Select the 1-level option for skies. Profile checks describe file rules only.",
        )

    def closeEvent(self, e):
        if not self.allow_change():
            e.ignore()
            return
        self.debounce.stop()
        self.pool.clear()
        self.pool.waitForDone()
        self.icon_timer.stop()
        self.library_timer.stop()
        self.timer.stop()
        self.browser.close()
        e.accept()


def main(source=None):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Coda Prism")
    app.setStyle("Fusion")
    app.setStyleSheet(THEME)
    if source is None and len(sys.argv) > 1 and sys.argv[1] != "gui":
        source = sys.argv[1]
    if source == "--studio-proof":
        # Draw only this application's original study, with no desktop capture.
        import time

        from PySide6.QtCore import QBuffer, QIODevice

        if len(sys.argv) != 3:
            return 2
        window = Studio()
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        window.resize(1360, 865)
        window.show()
        end = time.monotonic() + 12
        while window.output is None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        if window.output is None:
            return 3
        app.processEvents()
        img = window.grab().scaledToWidth(
            1360, Qt.TransformationMode.SmoothTransformation
        )
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not img.save(buf, "PNG"):
            return 4
        save_bytes(sys.argv[2], bytes(buf.data()))
        window.close()
        return 0
    window = Studio(source)
    QTimer.singleShot(1500, window.updates.background)
    size = app.primaryScreen().availableGeometry().size()
    window.resize(min(size.width() - 20, 1376), min(size.height() - 58, 874))
    window.show()
    return app.exec()
