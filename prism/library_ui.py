"""Search results, editable libraries and palette comparison for the desktop."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QInputDialog,
    QSpinBox,
    QTableView,
)

from . import archives, codec, library
from .core import ARCHIVES, PROFILES, json_bytes, save_bytes
from .tool_ui import Workbench, captured_palette, line, note, panel, row, scroll
from .widgets import button, combo, label

PICK_ARCHIVE = "Game archives (" + " ".join("*" + x for x in ARCHIVES) + ")"
PALETTE_FILES = "Colormaps (*.cmp *.pal *.act *.gpl *.vga)"
FIND = [
    ("Resource", "name"),
    ("Format", "format"),
    ("Width", "width"),
    ("Height", "height"),
    ("Cels", "cels"),
    ("Mips", "mips"),
    ("Hits", "indexed_pixels"),
]


class Rows(QAbstractTableModel):
    def __init__(self, columns):
        super().__init__()
        self.columns = columns
        self.items = []

    def replace(self, items):
        self.beginResetModel()
        self.items = list(items)
        self.endResetModel()

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.items)

    def columnCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
        ):
            return self.columns[section][0]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        field = self.columns[index.column()][1]
        if role == Qt.ItemDataRole.DisplayRole:
            return str(item[field])
        if role == Qt.ItemDataRole.ToolTipRole:
            return item.get("source", item.get("name", ""))
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column():
            return Qt.AlignmentFlag.AlignCenter
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if not 0 <= column < len(self.columns):
            return
        field = self.columns[column][1]
        self.replace(
            sorted(
                self.items,
                key=lambda row: row[field],
                reverse=order == Qt.SortOrder.DescendingOrder,
            )
        )


def table(columns, multi=True):
    data = Rows(columns)
    view = QTableView()
    view.setModel(data)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(
        QAbstractItemView.SelectionMode.ExtendedSelection
        if multi
        else QAbstractItemView.SelectionMode.SingleSelection
    )
    view.setAlternatingRowColors(True)
    view.setShowGrid(False)
    view.verticalHeader().hide()
    view.verticalHeader().setDefaultSectionSize(29)
    view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    view.horizontalHeader().setMinimumSectionSize(42)
    for i in range(1, len(columns)):
        view.setColumnWidth(i, 86 if i == 1 or i == len(columns) - 1 else 62)
    view.setSortingEnabled(True)
    view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    return data, view


def integer(lo, hi, n):
    field = QSpinBox()
    field.setRange(lo, hi)
    field.setValue(n)
    return field


def choose_disc(owner, path):
    if not path.lower().endswith(".iso"):
        return path
    try:
        with archives.open_archive(path) as disc:
            parts = disc.containers()
    except (OSError, ValueError) as exc:
        owner.message(str(exc), True)
        return None
    if not parts:
        owner.message("The disc contains no patchable libraries.", True)
        return None
    chosen, ok = QInputDialog.getItem(
        owner,
        "Disc library",
        "Select a resource to copy out of the image",
        parts,
        0,
        False,
    )
    return path + "::" + chosen if ok else None


def current_archive(owner):
    path = str(owner.library_path or "")
    if path.lower().endswith(".iso"):
        parts = str(owner.ref).split("::")
        if len(parts) >= 3 and parts[0] == path:
            return "::".join(parts[:2])
    return path if path.lower().endswith(ARCHIVES) else ""


def collection(owner):
    source = owner.library_path or ""
    if source.lower().endswith(ARCHIVES) or source and Path(source).is_dir():
        return source
    return ""


def _export(source, dest, palette, style, names):
    with tempfile.TemporaryDirectory() as tmp:
        return library.export_library(
            source, dest, captured_palette(tmp, palette), style=style, members=names
        )


def _rebuild(opts, palette):
    with tempfile.TemporaryDirectory() as tmp:
        return library.rebuild_library(**opts, palette=captured_palette(tmp, palette))


class LibraryDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "Material library", "SEARCH")
        self.source = line("Open an archive or a directory", collection(owner))
        self.body.addLayout(
            row(
                (self.source, 1),
                button("Archive…", self.archive),
                button("Folder…", self.folder),
            )
        )
        filters, col = panel(margin=12)
        self.query = line("Name contains…", owner.search.text())
        self.formats = combo(
            [("Any format", None), ("Solid", "solid")]
            + [(f.upper(), f) for f in codec.FORMATS]
        )
        col.addWidget(self.query)
        col.addWidget(self.formats)
        self.alpha = combo(
            [("Any transparency", None), ("Transparent", True), ("Opaque", False)]
        )
        self.glow = combo(
            [("Any glow flag", None), ("Mat16 emission", True), ("No glow flag", False)]
        )
        col.addWidget(self.alpha)
        col.addWidget(self.glow)
        self.bounds = {}
        col.addSpacing(4)
        col.addWidget(label("RANGES", "section"))
        form = QFormLayout()
        for title, key, lo, hi in (
            ("Width", "width", 0, 65536),
            ("Height", "height", 0, 65536),
            ("Cels", "cels", 1, 65536),
            ("Mips", "mips", 0, 32),
            ("Index", "index", 0, 255),
        ):
            a, b = integer(lo, hi, lo), integer(lo, hi, hi)
            self.bounds["min_" + key if key != "index" else "index_min"] = a
            self.bounds["max_" + key if key != "index" else "index_max"] = b
            form.addRow(title, row((a, 1), (b, 1), spacing=4))
        self.hits = integer(0, 2_000_000_000, 0)
        form.addRow("Min hits", self.hits)
        col.addLayout(form)
        col.addWidget(
            note(
                "Hits count visible base pixels in the index range. Set Min hits to 1 to require a match."
            )
        )
        self.recursive = QCheckBox("Include subfolders")
        self.recursive.setChecked(True)
        col.addWidget(self.recursive)
        col.addStretch()
        left, stack = panel("", 0)
        stack.addWidget(scroll(filters), 1)
        stack.addWidget(button("Search", self.search, "primary"))
        left.setFixedWidth(282)
        area, results = panel(margin=12)
        self.summary = note(
            "Select rows for export or double-click a material to open it."
        )
        self.data, self.table = table(FIND)
        self.table.doubleClicked.connect(self.open_selected)
        self.table.selectionModel().selectionChanged.connect(self.selection)
        self.data.modelReset.connect(self.selection)
        self.selected = label("", "muted")
        self.style = combo(
            [
                ("PNG workspace", "png"),
                ("Mat16 project", "mat16s"),
                ("MatMaster project", "mtm"),
                ("JKPaint BMP 8", "jkpaint8"),
                ("JKPaint BMP 24", "jkpaint24"),
            ]
        )
        self.save = button("Export…", self.export, "primary")
        self.send = button("Open", self.open_selected)
        self.list_btn = button("Save list…", self.save_list)
        results.addLayout(row((self.summary, 1), self.list_btn, self.send))
        results.addWidget(self.table, 1)
        results.addLayout(row((self.selected, 1), self.style, self.save))
        self.body.addLayout(row(left, (area, 1)), 1)
        self.query.returnPressed.connect(self.search)
        self.source.textChanged.connect(self.reset)
        self.reset()
        self.message("Search for MAT or BM assets by layout, flags and palette use.")

    def reset(self):
        self.report_data = None
        self.data.replace([])
        self.summary.setText("Run a search to list materials.")
        self.selection()

    def selection(self):
        count = len(self.table.selectionModel().selectedRows())
        found = len(self.data.items)
        self.selected.setText(
            f"{count:,} selected" if count else f"All {found:,} shown"
        )
        self.send.setEnabled(count == 1)
        self.save.setEnabled(found > 0)
        self.list_btn.setEnabled(bool(self.report_data))

    def folder(self):
        path = QFileDialog.getExistingDirectory(self, "Select a material directory")
        if path:
            self.source.setText(path)
            self.search()

    def archive(self):
        path = QFileDialog.getOpenFileName(self, "Choose an archive", "", PICK_ARCHIVE)[
            0
        ]
        if path:
            self.source.setText(path)
            self.search()

    def search(self):
        path = self.source.text().strip()
        if not path:
            return self.message("Select a directory or game archive first.", True)
        opts = {k: v.value() for k, v in self.bounds.items()}
        fmt = self.formats.currentData()
        opts.update(
            search=self.query.text().strip(),
            formats=[fmt] if fmt else None,
            transparent=self.alpha.currentData(),
            emissive=self.glow.currentData(),
            min_pixels=self.hits.value(),
            recursive=self.recursive.isChecked(),
            limit=10000,
        )
        self.reset()
        self.submit(
            "Reading material headers and counting visible indices…",
            lambda: library.find(path, **opts),
            self.found,
        )

    def found(self, result):
        self.last = self.report_data = result
        self.data.replace(result["matches"])
        header = self.table.horizontalHeader()
        self.data.sort(header.sortIndicatorSection(), header.sortIndicatorOrder())
        self.summary.setText(
            f"{result['total']:,} matched   ·   {result['scanned']:,} checked   ·   {result['issues_total']:,} issues"
        )
        self.selection()
        prefix = (
            "First 10,000 hits shown. Refine filters for the rest. "
            if len(result["matches"]) < result["total"]
            else ""
        )
        self.message(
            prefix
            + "Select rows to limit the export. Double-click to open a result. See Report for damaged entries."
        )

    def names(self):
        rows = sorted(
            index.row() for index in self.table.selectionModel().selectedRows()
        )
        return (
            [self.data.items[i]["name"] for i in rows]
            if rows
            else [item["name"] for item in self.data.items]
        )

    def save_list(self):
        path = QFileDialog.getSaveFileName(
            self,
            "Save visible results",
            "results.json",
            "Report (*.json);;Names (*.txt)",
        )[0]
        if path:
            names = self.names()
            try:
                if path.lower().endswith(".txt"):
                    data = "".join(n + "\n" for n in names).encode("utf8")
                else:
                    lookup = {x["name"]: x for x in self.data.items}
                    data = json_bytes(
                        self.report_data
                        | {"matches": [lookup[n] for n in names], "listed": len(names)}
                    )
                save_bytes(path, data)
                self.message("Saved " + path)
            except OSError as exc:
                self.message(str(exc), True)

    def open_selected(self):
        paths = self.names()
        if len(paths) != 1:
            return
        source = self.report_data["source"]
        ref = (
            str(Path(source) / paths[0])
            if Path(source).is_dir()
            else source + "::" + paths[0]
        )
        self.accept()
        self.owner.open_paths([ref])

    def export(self):
        dest = self.destination("Export editable materials", "Prism-materials")
        if dest:
            self.export_to(dest)

    def export_to(self, dest):
        source, names, style, pal = (
            self.report_data["source"],
            self.names(),
            self.style.currentData(),
            self.owner.pal,
        )

        def finished(report):
            self.last = report
            self.message(f"Exported {report['count']:,} editable materials to {dest}")

        self.submit(
            f"Preparing {len(names):,} material folders…",
            lambda: _export(source, dest, pal, style, names),
            finished,
        )


class RebuildDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "Rebuild library", "READBACK")
        self.resize(810, 515)
        panel_body, col = panel()
        self.folder = line("Workspace containing library.json")
        col.addLayout(row((self.folder, 1), button("Choose folder…", self.choose)))
        self.type = combo(
            [
                ("Jedi Knight  ·  GOB", "gob"),
                ("Mysteries of the Sith  ·  GOO", "goo"),
                ("Infernal Machine  ·  CND", "cnd"),
                ("Patch a copy of the original", "archive"),
            ]
        )
        self.profile = combo([(v.title, k) for k, v in PROFILES.items()])
        self.sparse = QCheckBox("Write changed materials only")
        self.sparse.setChecked(True)
        col.addLayout(row((self.type, 1), (self.profile, 1)))
        col.addWidget(self.sparse)
        self.level = line("Original level.cnd or resource.gob::ndy/level.cnd")
        self.select_level = button("Level…", self.choose_level)
        col.addLayout(row((self.level, 1), self.select_level))
        self.redraw = QCheckBox("Redraw smaller mips of repainted materials")
        self.redraw.setToolTip(
            "Reduces each repainted mip into the smaller ones you left alone."
        )
        col.addWidget(self.redraw)
        self.relayout = QCheckBox("Allow CND size, mip or 16-bit format changes")
        self.relayout.setToolTip(
            "Changing texture dimensions may require matching UV edits."
        )
        col.addWidget(self.relayout)
        self.type.currentIndexChanged.connect(self.kind)
        if owner.profiles.currentData() in ("mots", "indy"):
            self.type.setCurrentIndex(
                1 if owner.profiles.currentData() == "mots" else 2
            )
        if owner.profiles.currentData() in ("droid", "grim"):
            self.type.setCurrentIndex(self.type.findData("archive"))
        self.kind()
        self.info_text = note(
            "Check the edited workspace before building. Prism reads each output material back from the new archive. If a sparse build has no changes, no archive is created."
        )
        col.addWidget(self.info_text)
        col.addStretch()
        self.changes = note("", "good")
        col.addWidget(self.changes)
        col.addLayout(
            row(
                None,
                button("Check edits", lambda: self.start(None)),
                button("Build copy…", self.build, "primary"),
            )
        )
        self.body.addWidget(panel_body)
        self.review = None
        for event in (
            self.folder.textChanged,
            self.level.textChanged,
            self.type.currentIndexChanged,
            self.profile.currentIndexChanged,
            self.sparse.toggled,
            self.redraw.toggled,
            self.relayout.toggled,
        ):
            event.connect(self.invalidate)
        self.message("The original files remain untouched.")

    def invalidate(self):
        self.review = self.last = None
        self.details.setEnabled(False)
        self.changes.clear()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a library workspace")
        if path:
            self.folder.setText(path)
            self.changes.clear()

    def choose_level(self):
        path = QFileDialog.getOpenFileName(
            self,
            "Choose original resource",
            "",
            PICK_ARCHIVE if self.type.currentData() == "archive" else "Level (*.cnd)",
        )[0]
        if path and (chosen := choose_disc(self, path)):
            self.level.setText(chosen)

    def kind(self):
        fmt = self.type.currentData()
        full = fmt == "archive"
        self.level.setEnabled(full or fmt == "cnd")
        self.select_level.setEnabled(full or fmt == "cnd")
        self.select_level.setText("Original…" if full else "Level…")
        self.level.setPlaceholderText(
            "GOB, GOO, LAB, CND or disc.iso::resource/archive.gob"
            if full
            else "Original level.cnd or resource.gob::ndy/level.cnd"
        )
        self.relayout.setVisible(full)
        self.relayout.setChecked(False)
        self.sparse.setText(
            "Apply only changed materials to the copy"
            if full
            else "Write changed materials only"
        )
        if full and not self.level.text():
            self.level.setText(current_archive(self.owner))
        target = {"gob": "jk", "goo": "mots", "cnd": "indy"}.get(
            fmt, self.owner.profiles.currentData()
        )
        self.profile.setCurrentIndex(self.profile.findData(target))
        if hasattr(self, "changes"):
            self.changes.clear()

    def output_type(self):
        if self.type.currentData() != "archive":
            return self.type.currentData()
        source = self.level.text().strip()
        if source.lower().endswith(".iso"):
            if not (source := choose_disc(self, source)):
                return None
            self.level.setText(source)
        suffix = Path(source).suffix.lower().lstrip(".")
        if suffix not in ("gob", "goo", "lab", "cnd"):
            self.message("Choose the original archive to patch.", True)
            return None
        return suffix

    def build(self):
        suffix = self.output_type()
        if not suffix:
            return
        path = QFileDialog.getSaveFileName(
            self, "Choose a new file", "edits." + suffix, f"Resource (*.{suffix})"
        )[0]
        if path:
            self.start(path)

    def start(self, dest):
        suffix = self.output_type()
        if not suffix:
            return
        full = self.type.currentData() == "archive"
        level = self.level.text().strip() if self.type.currentData() == "cnd" else None
        folder = self.folder.text().strip()
        if not folder or (not full and suffix == "cnd" and not level):
            return self.message(
                "Choose the workspace and the required source level.", True
            )
        if dest and not dest.lower().endswith("." + suffix):
            return self.message("Expected a new ." + suffix + " file.", True)
        opts = {
            "source": folder,
            "changed_only": self.sparse.isChecked(),
            "profile": self.profile.currentData(),
            "output": dest or "check." + suffix,
            "dry_run": not dest,
            "level": level,
            "archive": self.level.text().strip() if full else None,
            "relayout": full and self.relayout.isChecked(),
            "redraw": self.redraw.isChecked(),
            "expected_plan": self.review if full and dest else None,
        }
        pal = self.owner.pal
        self.changes.clear()
        self.submit(
            "Verifying each edited material…", lambda: _rebuild(opts, pal), self.receive
        )

    def receive(self, result):
        self.last = result
        self.review = result.get("plan_sha256")
        self.changes.setText(
            f"{result['byte_exact']:,} byte-exact   ·   {result['selected']:,} selected   ·   {result['verified']:,} verified after writing"
        )
        behind = sum("outdated_mips" in item for item in result["edited"])
        if behind:
            saved = f"   ·   {result['output']}" if result.get("written") else ""
            self.message(
                f"{behind:,} material{'s keep' if behind > 1 else ' keeps'} smaller mips with the old picture. Redraw them above, or see Report.{saved}",
                True,
            )
            return
        if "openjedaii" in result:
            self.message(f"Report → Copy Indy test arguments   ·   {result['output']}")
            return
        self.message(
            result.get("output")
            or (
                "Check complete."
                if result["dry_run"]
                else "No changed entries. Nothing written."
            )
        )
