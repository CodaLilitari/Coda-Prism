"""DroidWorks workshop. Pick mask regions on the current cel and preview a kit."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from . import droid
from .color_ui import Swatches
from .library_ui import integer
from .tool_ui import Workbench, browse, line, note, panel, row
from .widgets import Canvas, button, combo, label, pixmap


class PickCanvas(Canvas):
    picked = Signal(int)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self.start = (
            event.position() if event.button() == Qt.MouseButton.LeftButton else None
        )

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        p = event.position()
        start, self.start = getattr(self, "start", None), None
        if (
            not self.im
            or start is None
            or self.wiping
            or (p - start).manhattanLength() >= 4
            or not self.box.contains(p.toPoint())
        ):
            return
        x = int((p.x() - self.box.x()) * self.im.width / self.box.width())
        y = int((p.y() - self.box.y()) * self.im.height / self.box.height())
        if 0 <= x < self.im.width and 0 <= y < self.im.height:
            self.picked.emit(y * self.im.width + x)


def chip(rgb):
    tile = QPixmap(14, 14)
    tile.fill(QColor(*rgb))
    return QIcon(tile)


def configure(owner, settings):
    dlg = QDialog(owner)
    dlg.setWindowTitle("Workshop inputs")
    layout = QVBoxLayout(dlg)
    layout.addWidget(label("Part inputs", "brand"))
    layout.addWidget(
        note(
            "Use loose files or archive::member paths. Labels replace the mask with exact PNG index values. "
            "Leave the display blank to preview with the texture palette."
        )
    )
    form = QFormLayout()
    layout.addLayout(form)
    fields = {}
    for title, key, pattern, hint in [
        ("Base MAT", "source", "Material (*.mat)", "Required"),
        ("COLOR mask", "mask", "Material (*.mat)", "Find automatically or use labels"),
        (
            "Label PNG",
            "labels",
            "PNG (*.png)",
            "Optional 8-bit grayscale or indexed PNG",
        ),
        ("Texture CMP", "palette", "CMP (*.cmp)", "Find textures.cmp"),
        ("Display CMP", "scene", "CMP (*.cmp)", "Optional scene CMP or workshop"),
    ]:
        field = fields[key] = line(hint, settings.get(key) or "")
        form.addRow(title, row((field, 1), browse(dlg, field, title, pattern)))
    controls = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    controls.accepted.connect(dlg.accept)
    controls.rejected.connect(dlg.reject)
    layout.addWidget(controls)
    dlg.resize(650, dlg.sizeHint().height())
    if dlg.exec():
        return {k: v.text().strip() or None for k, v in fields.items()}


class DroidDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "DroidWorks paint", "COLOR MASK")
        self.setMinimumSize(840, 580)
        self.resize(1120, 722)
        self.sample_button = button(
            "Examples", self.sample, "text", "Try original part studies"
        )
        self.heading.addWidget(self.sample_button)
        self.catalog = self.part = self.plan = None
        self.edits = {}
        self.saved_edits = {}
        self.active = {}
        self.selected = None
        self.rows = {}
        self.undo = []
        self.origin = line("Open a folder, ISO, GOB, 3DO or base MAT")
        self.origin.setAccessibleName("DroidWorks source")
        self.origin.returnPressed.connect(self.scan)
        self.body.addLayout(
            row(
                (self.origin, 1),
                button("File…", self.choose),
                button("Folder…", self.folder),
                button("Find parts", self.scan),
                button(
                    "Inputs…",
                    self.custom,
                    "",
                    "Select an explicit mask, label PNG and colormaps",
                ),
            )
        )
        library, col = panel(margin=12)
        library.setMinimumWidth(164)
        library.setMaximumWidth(254)
        self.count = label("", "good")
        col.addLayout(row(label("PARTS", "section"), None, self.count))
        self.search = line("Filter names")
        self.search.textChanged.connect(self.filter_parts)
        col.addWidget(self.search)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setAccessibleName("Paintable parts")
        self.list.itemClicked.connect(self.select_part)
        self.list.itemActivated.connect(self.select_part)
        col.addWidget(self.list, 1)
        self.library_note = note("Matching base and COLOR pairs appear here.")
        col.addWidget(self.library_note)
        self.view, mid = panel(margin=12)
        self.title = label("No part selected", "good")
        self.cel = integer(0, 0, 0)
        self.cel.setAccessibleName("Preview cel")
        self.cel.valueChanged.connect(self.preview)
        self.mode = combo(["Painted", "Wipe", "Original", "Base", "Mask", "Region"])
        self.mode.setToolTip("Wipe compares the original paint with the current edit")
        self.mode.currentIndexChanged.connect(self.preview)
        mid.addLayout(
            row(
                self.title,
                None,
                label("Cel", "muted"),
                self.cel,
                self.mode,
                button("Fit", self.fit, "text"),
            )
        )
        self.canvas = PickCanvas()
        self.canvas.setToolTip(
            "Click to select a region  •  drag to pan  •  scroll to zoom  •  double-click to fit"
        )
        self.canvas.picked.connect(self.pick)
        self.pixel = label("Pick a region on the image", "mono")
        self.canvas.sample.connect(self.pixel.setText)
        mid.addWidget(self.canvas, 1)
        mid.addWidget(self.pixel)
        self.display = label("", "muted")
        self.light = integer(-1, 63, -1)
        self.light.setSpecialValueText("Raw")
        self.light.setAccessibleName("Additional scene light")
        self.light.setToolTip("Raw uses the scene colors without a second light lookup")
        self.light.valueChanged.connect(self.preview)
        mid.addLayout(
            row(self.display, None, label("Scene light", "muted"), self.light)
        )
        self.legend = note("")
        mid.addWidget(self.legend)
        self.paint_panel, right = panel(margin=12)
        self.paint_panel.setFixedWidth(292)
        self.revert = button("Undo", self.undo_edit, "text")
        self.clear = button("Reset", self.reset, "text")
        right.addLayout(row(label("REGIONS", "section"), None, self.revert, self.clear))
        self.regions = QTreeWidget()
        self.regions.setColumnCount(3)
        self.regions.setHeaderLabels(["Mask", "Paint", "Pixels"])
        self.regions.setRootIsDecorated(False)
        self.regions.setAlternatingRowColors(True)
        self.regions.setStyleSheet("QTreeWidget {alternate-background-color:#1f1e2d;}")
        self.regions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.regions.header().setStretchLastSection(False)
        self.regions.setMinimumHeight(78)
        self.regions.setAccessibleName("Select original mask index")
        self.regions.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.regions.currentItemChanged.connect(self.region)
        right.addWidget(self.regions, 1)
        self.rank = label("PAINT", "section")
        self.value = integer(0, 255, 0)
        self.value.setAccessibleName("Replacement index")
        self.value.setKeyboardTracking(False)
        self.value.valueChanged.connect(self.apply_color)
        self.rgb = label("", "mono")
        right.addLayout(row(self.rank, None, self.rgb, self.value))
        self.chips = Swatches()
        self.chips.setMinimumSize(180, 180)
        self.chips.setMaximumHeight(268)
        self.chips.picked.connect(self.apply_color)
        self.chips.setToolTip(
            "Select a paint index from textures.cmp. Arrow keys also work."
        )
        right.addWidget(self.chips, 2)
        self.body.addLayout(row((library, 2), (self.view, 5), self.paint_panel), 1)
        self.flat = QCheckBox("Include standalone MAT")
        self.flat.setToolTip(
            "Save a second, pre-painted MAT in its own directory for use without a COLOR mask."
        )
        self.save_button = button("Export part…", self.save, "primary")
        self.note = note(
            "Choose a part, pick a region, then select its new paint index."
        )
        self.body.addLayout(row((self.note, 1), self.flat, self.save_button))
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.catalog_source = None
        self.origin.textChanged.connect(self.sync_source)
        self.enabled(False)
        ref = owner.ref if isinstance(owner.ref, str) else ""
        source = ref if ref.lower().endswith((".mat", ".3do")) else owner.library_path
        if source and (
            str(source).lower().endswith((".mat", ".3do", ".gob", ".iso"))
            or Path(source).is_dir()
        ):
            self.origin.setText(str(source))
            self.scan()
        else:
            self.sample()

    def enabled(self, ready):
        for w in (self.view, self.paint_panel, self.save_button, self.flat):
            w.setEnabled(ready)

    def sync_source(self):
        current = self.origin.text().strip() == self.catalog_source
        self.list.setEnabled(current)
        self.search.setEnabled(current)
        self.enabled(current and self.part is not None)
        if not current:
            self.message(
                "Use Find parts to load this path or restore the original source.", True
            )
        elif self.part:
            self.message("Selected part   ·   " + self.part.name)

    def sample(self):
        if not self.busy:
            self.origin.setText("sample:all")
            self.scan()

    def choose(self):
        path = QFileDialog.getOpenFileName(
            self, "DroidWorks source", "", "DroidWorks (*.iso *.gob *.3do *.mat)"
        )[0]
        if path:
            self.origin.setText(path)
            self.scan()

    def folder(self):
        path = QFileDialog.getExistingDirectory(
            self, "Select the folder containing the game archives"
        )
        if path:
            self.origin.setText(path)
            self.scan()

    def confirm(self):
        if self.edits == self.saved_edits:
            return True
        return (
            QMessageBox.question(
                self,
                "Unsaved paint",
                "Discard the unexported paint changes?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Discard
        )

    def done(self, code):
        if not self.busy and self.confirm():
            super().done(code)

    def scan(self):
        source = self.origin.text().strip()
        if not source:
            return self.message("Enter a DroidWorks library or part.", True)
        if not self.confirm():
            if self.catalog_source:
                self.origin.setText(self.catalog_source)
            return

        def inventory():
            data = droid.droid_parts(source, limit=100_000)
            previews = {}
            if source == "sample:all":
                for item in data["parts"]:
                    image = (
                        droid.load_part(item["source"])
                        .paint()
                        .preview()
                        .convert("RGBA")
                    )
                    previews[item["name"]] = image.resize((72, 72))
            return data, previews

        self.submit(
            "Finding part pairs…",
            inventory,
            lambda result: self.show_parts(source, *result),
        )

    def show_parts(self, source, data, previews):
        self.catalog = self.last = data
        self.catalog_source = source
        self.sync_source()
        self.edits = {}
        self.saved_edits = {}
        self.active = {}
        self.part = self.plan = self.selected = None
        self.canvas.clear_image()
        self.title.setText("No part selected")
        self.legend.clear()
        self.display.clear()
        self.pixel.clear()
        self.note.setText("Choose a part or use Inputs to supply a custom mask.")
        self.regions.clear()
        self.chips.display((), 0)
        self.enabled(False)
        self.list.clear()
        self.search.clear()
        key = droid.basename(source).lower()
        if key.endswith("color.mat"):
            key = key[:-9] + ".mat"
        self.count.setText(str(data["matches"]))
        self.list.setIconSize(QSize(36, 36) if previews else QSize(16, 16))
        pick = None
        for i, info in enumerate(data["parts"]):
            item = QListWidgetItem(info["name"])
            item.setData(Qt.ItemDataRole.UserRole, i)
            if previews:
                item.setIcon(QIcon(pixmap(previews[info["name"]])))
                item.setToolTip(info["source"])
            else:
                item.setToolTip(info["source"] + "\n" + info["mask"])
            self.list.addItem(item)
            if info["name"] == key:
                pick = item
        self.library_note.setText(
            f"Unpaired masks  {len(data['orphans'])}    ·    Ambiguous  {len(data['ambiguous'])}"
        )
        if previews:
            self.library_note.setText(
                "Original examples   ·   Each export includes the study palette."
            )
        if pick is None and self.list.count() and not key.endswith(".mat"):
            pick = self.list.item(0)
        if pick is not None:
            self.list.setCurrentItem(pick)
            self.select_part(pick)
        else:
            if key.endswith(".mat"):
                self.active = {"source": source, "palette": data.get("palette")}
            self.message(
                "No matching pair. Use Inputs to specify a mask or a PNG label map."
            )

    def filter_parts(self, query):
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(query.casefold() not in item.text().casefold())

    def select_part(self, item):
        if self.busy or item == self.selected:
            return
        if not self.confirm():
            self.list.setCurrentItem(self.selected)
            return
        entry = self.catalog["parts"][item.data(Qt.ItemDataRole.UserRole)]
        settings = {
            "source": entry["source"],
            "mask": entry["mask"],
            "palette": self.catalog["palette"],
            "scene": self.catalog["review_scene"] or self.catalog["workshop"],
        }
        self.open_part(settings, item)

    def custom(self):
        fields = (
            self.active.copy() if self.active.get("source") not in droid.SAMPLES else {}
        )
        if self.origin.text().strip() != self.catalog_source:
            fields = {}
        if not fields and self.origin.text().lower().endswith(".mat"):
            fields["source"] = self.origin.text()
        settings = configure(self, fields)
        if settings:
            if not settings["source"]:
                return self.message("Choose a base MAT.", True)
            if self.confirm():
                self.open_part(settings)

    def open_part(self, settings, item=None):
        # Keep the loaded part visible and selected if a new input fails validation.
        self.list.setCurrentItem(self.selected)
        self.submit(
            "Reading texture and mask…",
            lambda: droid.load_part(**settings),
            lambda part: self.loaded(part, settings, item),
            keep_report=True,
        )

    def loaded(self, part, settings, item=None):
        self.part, self.active, self.selected = part, settings, item
        if item is None:
            # Custom inputs are explicit. Keep the library available for browsing.
            self.origin.setText(self.catalog_source or settings["source"])
        self.list.setCurrentItem(item)
        if item:
            self.list.scrollToItem(item)
        self.enabled(True)
        self.title.setText(part.name)
        self.title.setToolTip(part.inputs["base"]["source"])
        display = part.inputs.get("scene", part.inputs["palette"])["source"]
        self.display.setText(
            "textures.cmp" if display in droid.SAMPLES else droid.basename(display)
        )
        self.display.setToolTip(display)
        self.undo = []
        self.edits = {}
        self.saved_edits = {}
        self.before = part.paint()
        self.plan = self.before
        self.rows = {}
        with (
            QSignalBlocker(self.cel),
            QSignalBlocker(self.light),
            QSignalBlocker(self.regions),
        ):
            self.cel.setRange(0, len(part.base.cels) - 1)
            self.cel.setValue(0)
            self.light.setValue(-1)
            self.light.setEnabled(bool(part.scene.lights))
            self.regions.clear()
            for i, count in sorted(part.counts.items(), key=lambda r: (-r[1], r[0])):
                entry = QTreeWidgetItem([str(i), str(i), f"{count:,}"])
                entry.setIcon(0, chip(part.palette.colors[i]))
                self.rows[i] = entry
                self.regions.addTopLevelItem(entry)
        self.canvas.fit()
        self.pixel.setText("Click a pixel to select its region")
        self.regions.setCurrentItem(self.regions.topLevelItem(0))
        self.refresh()
        self.message(
            f"{part.size[0]} × {part.size[1]}   ·   {len(part.base.cels)} cels   ·   {len(part.counts)} regions"
        )

    def pick(self, position):
        if self.part:
            self.regions.setCurrentItem(self.rows[self.part.labels[position]])

    def fit(self):
        self.canvas.fit()

    def region(self, item):
        if not item or not self.part:
            return
        self.index = int(item.text(0))
        self.update_color()
        self.preview()

    def update_color(self):
        replacement = self.plan.table[self.index]
        with QSignalBlocker(self.value):
            self.value.setValue(replacement)
        self.rank.setText(f"{self.index:03}   →")
        colors = self.part.palette.colors
        self.chips.display(colors, replacement)
        self.rgb.setText("#" + bytes(colors[replacement]).hex().upper())

    def apply_color(self, value):
        if not self.part or value == self.plan.table[self.index]:
            return
        self.undo.append(self.edits.copy())
        if self.index == value:
            self.edits.pop(self.index, None)
        else:
            self.edits[self.index] = value
        self.refresh()

    def undo_edit(self):
        if self.undo:
            self.edits = self.undo.pop()
            self.refresh()

    def reset(self):
        if self.edits:
            self.undo.append(self.edits)
            self.edits = {}
            self.refresh()

    def refresh(self):
        self.plan = self.part.paint(self.edits)
        self.last = self.plan.report()
        self.revert.setEnabled(bool(self.undo))
        self.clear.setEnabled(bool(self.edits))
        for i, item in self.rows.items():
            target = self.plan.table[i]
            item.setIcon(1, chip(self.part.palette.colors[target]))
            item.setText(1, str(target))
        self.update_color()
        self.preview()
        count = self.last["changed_mask_pixels"]
        merges = self.last["merged_regions"]
        if merges:
            self.note.setText("Merged IDs in exported mask   ·   " + ", ".join(merges))
            self.note.setStyleSheet("color:#ffbf92")
        else:
            self.note.setText(
                f"{count:,} mask pixels changed   ·   Base stays byte-identical"
            )
            self.note.setStyleSheet("")
        if self.edits != self.saved_edits:
            self.message("Unexported changes   ·   Pick any region to keep editing.")
        else:
            self.message("Ready to export an independent part folder.")

    def preview(self):
        if not self.plan:
            return
        cel = self.cel.value()
        level = self.light.value()
        light = level if level >= 0 else None
        mode = self.mode.currentText()
        part = self.part
        before = self.before.preview(cel, light)
        if mode == "Base":
            after = part.base.indexed_image(cel, palette=part.palette, light=None)
        elif mode == "Mask":
            after = self.plan.variant.indexed_image(palette=part.palette, light=None)
        elif mode == "Region":
            after = part.variant.indexed_image(palette=part.palette, light=None)
            after.putpalette(
                bytes(
                    v
                    for i in range(256)
                    for v in ((117, 231, 212) if i == self.index else (35, 32, 53))
                )
            )
        elif mode == "Original":
            after = before
        else:
            after = self.plan.preview(cel, light)
        self.canvas.show_image(
            before.convert("RGBA"),
            after.convert("RGBA"),
            "Wipe" if mode == "Wipe" else "Output",
            "RGBA",
            False,
            after.tobytes(),
        )
        self.legend.setText(
            {
                "Wipe": "Original paint on the left   ·   Drag the divider to compare",
                "Base": "Raw base indices   ·   Green determines the shade",
                "Original": "Original mask with the base shading applied",
                "Mask": "New mask indices in the texture palette",
                "Region": f"Original mask region {self.index} in teal",
            }.get(mode, "Base shading with the current paint applied")
        )

    def save(self):
        dest = self.destination(
            "Export painted part", Path(self.part.name).stem + "-paint"
        )
        if dest:
            self.write(dest)

    def write(self, dest):
        plan, level, flat = self.plan, self.light.value(), self.flat.isChecked()
        self.submit(
            "Writing part kit…",
            lambda: plan.export(
                dest, light=level if level >= 0 else None, flatten=flat
            ),
            self.saved,
        )

    def saved(self, result):
        self.last = result
        self.saved_edits = self.edits.copy()
        self.message("Saved part kit   ·   " + result["output"])
