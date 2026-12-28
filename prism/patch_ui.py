"""Review, queue and verify copy-only archive edits."""

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QMessageBox,
    QPushButton,
)

from . import archives, codec, core, patches
from .library_ui import choose_disc, current_archive, table
from .tool_ui import Workbench, line, note, panel, row
from .widgets import Canvas, button, combo, label


def _preview(key, data, palette):
    if key.lower().endswith(".cmp"):
        cmp = codec.read_cmp(data)
        rows = cmp.lights or bytes(range(256)) * 64
        image = Image.frombytes("P", (256, 80), bytes(range(256)) * 16 + rows)
        image.putpalette(cmp.rgb_bytes())
        return image.convert("RGBA"), f"CMP v{cmp.version}   ·   " + (
            "64 light rows" if cmp.lights else "Palette only"
        )
    mat = codec.read_mat(data)
    image = mat.image(palette=palette, light=None)
    fmt = mat.format
    if mat.bpp == 8 and not (palette or mat.palette):
        fmt = "indices in gray"
    summary = f"{image.width} × {image.height}   ·   {fmt}   ·   {len(mat.cels)} cels"
    image.thumbnail((1024, 1024))
    return image, summary


def _list(path):
    with archives.open_archive(path) as library:
        if library.dark_forces:
            raise ValueError("Dark Forces GOBs are read-only.")
        return [n for n in library.names() if n.lower().endswith((".mat", ".cmp"))]


class PatchDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "Patch an archive", "COPY ONLY")
        self.resize(1090, 690)
        self.setMinimumSize(852, 574)
        self.path = None
        self.keys = []
        self.queued = {}
        self.expected = {}
        self.saved = {}
        self.active = None
        self.stored = None
        self.path_field = line(
            "Choose a source GOB, GOO, CND, LAB or archive.gob::level.cnd"
        )
        self.path_field.setAccessibleName("Original resource")
        self.path_field.returnPressed.connect(self.load)
        self.path_field.textChanged.connect(self.sync)
        self.profile = combo([(v.title, k) for k, v in core.PROFILES.items()])
        self.profile.setAccessibleName("Replacement profile")
        self.profile.setCurrentIndex(
            self.profile.findData(owner.profiles.currentData())
        )
        self.body.addLayout(
            row(
                (self.path_field, 1),
                button("Source…", self.choose),
                button("Load", self.load),
                self.profile,
            )
        )
        left, col = panel(margin=12)
        self.search = line("Filter member paths")
        self.only = QCheckBox("Queued only")
        col.addLayout(row((self.search, 1), self.only))
        self.rows, self.view = table(
            [("Archive member", "name"), ("Plan", "status")], multi=False
        )
        self.view.setAccessibleName("Materials and palettes in source archive")
        self.view.setStyleSheet("QTableView { alternate-background-color:#1f1e2d; }")
        self.view.setSortingEnabled(False)
        self.view.setColumnWidth(1, 68)
        self.search.textChanged.connect(self.filter)
        self.only.toggled.connect(self.filter)
        self.view.selectionModel().currentRowChanged.connect(self.select)
        col.addWidget(self.view, 1)
        self.count = label("", "muted")
        self.remove = button("Remove edit", self.unqueue)
        col.addLayout(row(self.count, None, self.remove))
        right, center = panel(margin=12)
        self.name = note("Select a material or palette.", "good")
        center.addWidget(self.name)
        self.before = Canvas()
        self.after = Canvas()
        for image in (self.before, self.after):
            image.setMinimumSize(157, 150)
        center.addLayout(
            row(
                (label("IN ARCHIVE", "section"), 1),
                (label("REPLACEMENT", "section"), 1),
            )
        )
        center.addLayout(row((self.before, 1), (self.after, 1)), 1)
        self.old_info = note("")
        self.new_info = note("")
        center.addLayout(row((self.old_info, 1), (self.new_info, 1)))
        self.use_current = button("Use studio MAT", self.studio)
        self.use_file = button("Choose file…", self.file)
        center.addLayout(
            row(self.use_current, self.use_file, None, button("Fit", self.fit, "text"))
        )
        self.description = note(
            "Choose a member and queue a replacement. Indexed previews use the open studio palette when available."
        )
        center.addWidget(self.description)
        self.body.addLayout(row((left, 4), (right, 6)), 1)
        self.relayout = QCheckBox("Allow CND size, mip or format changes")
        self.relayout.setToolTip(
            "Keep cel counts. Check model UVs, animation and shared material sizes before distribution."
        )
        self.review = None
        self.relayout.toggled.connect(self.invalidate)
        self.profile.currentIndexChanged.connect(self.invalidate)
        self.check = button("Check edits", lambda: self.run(None))
        self.export = button("Build copy…", self.save, "primary")
        self.body.addLayout(row(self.relayout, None, self.check, self.export))
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.message(
            "The original stays untouched. Check each replacement before building."
        )
        self.sync()
        start = current_archive(owner)
        if start:
            self.path_field.setText(start)
            if not start.lower().endswith(".iso"):
                self.load()

    def confirm(self):
        return (
            self.queued == self.saved
            or not self.queued
            or QMessageBox.question(
                self,
                "Pending archive edits",
                "Discard the queued edits?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Discard
        )

    def done(self, code):
        if not self.busy and self.confirm():
            super().done(code)

    def choose(self):
        path = QFileDialog.getOpenFileName(
            self, "Original resource", "", "Libraries (*.gob *.goo *.cnd *.lab *.iso)"
        )[0]
        if path:
            self.path_field.setText(path)
            self.load()

    def load(self):
        path = self.path_field.text().strip()
        if not path:
            return self.message("Choose the source archive.", True)
        if not (path := choose_disc(self, path)):
            return
        self.path_field.setText(path)
        if self.confirm():
            self.submit(
                "Reading the directory…",
                lambda: _list(path),
                lambda names: self.loaded(path, names),
            )

    def invalidate(self):
        self.review = self.last = None
        self.details.setEnabled(False)

    def loaded(self, path, names):
        self.invalidate()
        self.path = path
        self.keys = names
        self.queued.clear()
        self.expected.clear()
        self.saved.clear()
        self.relayout.setChecked(False)
        with QSignalBlocker(self.only), QSignalBlocker(self.search):
            self.only.setChecked(False)
            self.search.clear()
        fmt = Path(path).suffix.lower()
        target = {".goo": "mots", ".lab": "grim", ".cnd": "indy"}.get(fmt)
        if any("::" in n for n in names):
            target = "indy"
        if Path(path.split("::")[-1]).name.casefold() in (
            "dwhd.gob",
            "dwmin.gob",
            "dwcd.gob",
        ):
            target = "droid"
        self.profile.setCurrentIndex(
            self.profile.findData(target or self.owner.profiles.currentData())
        )
        ref = str(self.owner.ref)
        preferred = ref[len(path) + 2 :] if ref.startswith(path + "::") else None
        self.filter()
        self.message(
            "Only queued members change. Other payloads keep their original bytes."
        )
        if preferred in self.keys:
            self.view.setCurrentIndex(self.rows.index(self.keys.index(preferred), 0))

    def sync(self):
        loaded = bool(self.path and self.path_field.text().strip() == self.path)
        selected = bool(loaded and self.active and self.stored is not None)
        cmp = bool(self.active and self.active.lower().endswith(".cmp"))
        self.view.setEnabled(loaded)
        self.relayout.setEnabled(
            loaded
            and (
                self.path.lower().endswith(".cnd")
                or any("::" in key for key in self.keys)
            )
        )
        self.remove.setEnabled(loaded and self.active in self.queued)
        self.use_current.setText("Use studio CMP" if cmp else "Use studio MAT")
        self.use_current.setEnabled(
            selected and bool(self.owner.pal if cmp else self.owner.output)
        )
        self.use_file.setEnabled(selected)
        self.export.setEnabled(loaded and bool(self.queued))
        self.check.setEnabled(loaded and bool(self.queued))
        self.count.setText(
            f"{len(self.rows.items):,} shown   ·   {len(self.queued):,} queued"
        )
        if self.path and not loaded:
            self.message(
                "Load the new path or restore the original source field.", True
            )

    def reset_views(self):
        self.active = self.stored = None
        self.name.setText("Select a material or palette.")
        self.before.clear_image()
        self.after.clear_image()
        self.old_info.clear()
        self.new_info.clear()
        self.sync()

    def filter(self):
        query = self.search.text().casefold()
        self.rows.replace(
            {"name": k, "status": "Queued" if k in self.queued else ""}
            for k in self.keys
            if query in k.casefold() and (not self.only.isChecked() or k in self.queued)
        )
        self.reset_views()

    def select(self, index):
        self.reset_views()
        if not index.isValid() or self.busy:
            return
        key = self.rows.items[index.row()]["name"]
        path, palette = self.path, self.owner.pal
        replacement = self.queued.get(key)

        def read():
            original = archives.read_bytes(path + "::" + key)
            try:
                old = _preview(key, original, palette)
            except ValueError:
                old = (None, "Unreadable original")
            new = (
                _preview(key, replacement, palette) if replacement is not None else None
            )
            return core.digest(original), old, new

        self.submit(
            "Reading " + key + "…",
            read,
            lambda pair: self.show_pair(key, *pair),
            keep_report=True,
        )

    def fit(self):
        self.before.fit()
        self.after.fit()

    def show_pair(self, key, sha, old, new):
        self.active, self.stored = key, sha
        self.name.setText(key)
        self.old_info.setText(old[1])
        if old[0]:
            self.before.show_image(old[0], old[0], "Output", "RGBA", False)
        if new:
            self.set_image(new)
        self.fit()
        self.sync()
        self.message(f"Source SHA-256   ·   {sha[:20]}…   ·   First cel, base mip")

    def set_image(self, new):
        self.after.show_image(new[0], new[0], "Output", "RGBA", False)
        self.new_info.setText(new[1])
        self.after.fit()

    def studio(self):
        try:
            doc = (
                self.owner.pal
                if self.active.lower().endswith(".cmp")
                else self.owner.output
            )
            self.queue(doc.to_bytes())
        except ValueError as exc:
            self.message(str(exc), True)

    def file(self):
        ext = Path(self.active).suffix.lower()
        path = QFileDialog.getOpenFileName(
            self, "Select replacement", "", "Replacement (*" + ext + ")"
        )[0]
        if path:
            self.queue(path, from_file=True)

    def queue(self, value, from_file=False):
        key, palette = self.active, self.owner.pal
        size = sum(len(d) for k, d in self.queued.items() if k != key)

        def capture():
            data = archives.read_bytes(value) if from_file else value
            if size + len(data) > codec.MAX_BYTES:
                raise ValueError("Limit replacements to 512 MiB.")
            return data, _preview(key, data, palette)

        self.submit("Capturing replacement…", capture, self.captured)

    def captured(self, result):
        self.invalidate()
        data, image = result
        self.queued[self.active] = data
        self.expected[self.active] = self.stored
        self.set_image(image)
        self.refresh_row("Queued")
        self.message("Queued from a snapshot. Check edits to review the full plan.")

    def refresh_row(self, text):
        i = self.view.currentIndex().row()
        self.rows.items[i]["status"] = text
        index = self.rows.index(i, 1)
        self.rows.dataChanged.emit(index, index)
        self.sync()

    def unqueue(self):
        self.queued.pop(self.active)
        self.expected.pop(self.active)
        self.after.clear_image()
        self.new_info.clear()
        self.invalidate()
        if self.only.isChecked():
            self.filter()
        else:
            self.refresh_row("")
        self.message("Removed from the queue.")

    def save(self):
        name = Path(self.path.split("::")[-1])
        dest = QFileDialog.getSaveFileName(
            self,
            "Choose a new resource",
            name.stem + "-edited" + name.suffix,
            "Resource (*" + name.suffix + ")",
        )[0]
        if dest:
            self.run(dest)

    def run(self, dest):
        path, assets, expected = self.path, self.queued.copy(), self.expected.copy()
        profile = self.profile.currentData()
        relayout = self.relayout.isEnabled() and self.relayout.isChecked()
        output = dest or ".prism-check" + Path(path).suffix
        review = self.review if dest else None

        def apply():
            return patches.apply_bytes(
                path,
                output,
                assets,
                profile,
                relayout,
                not dest,
                expected=expected,
                expected_plan=review,
            )

        self.submit(
            "Checking the archive and queued edits…"
            if not dest
            else "Writing and reopening the copy…",
            apply,
            self.finished_patch,
        )

    def finished_patch(self, result):
        self.last = result
        self.review = result["plan_sha256"]
        if result["written"]:
            self.saved = self.queued.copy()
            hint = (
                "Report → Copy Indy test arguments   ·   "
                if "openjedaii" in result
                else ""
            )
            self.message(
                f"{result['verified']} verified   ·   {hint}{result['output']}"
            )
        else:
            n = sum(bool(r.get("layout_changed")) for r in result["members"].values())
            self.message(
                f"{len(result['replaced'])} approved by file checks   ·   {n} CND layout changes   ·   {result['before_bytes']:,} → {result['bytes']:,} bytes"
            )
