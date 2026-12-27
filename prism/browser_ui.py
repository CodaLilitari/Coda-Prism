"""Local browsing preferences and bounded asynchronous archive previews."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QFontMetrics, QIcon

from . import archives, codec, library
from .core import ARCHIVES, digest, save_bytes
from .darkforces import read_bm
from .widgets import pixmap

USER = Qt.ItemDataRole.UserRole


def desktop_save(path, data, backup):
    """Save from an explicit native dialog, preserving every distinct old edit if requested."""
    dest = Path(path)
    saved = None
    existed = dest.exists()
    if backup and existed:
        current = dest.stat()
        before = codec._read(dest)
        if before != data:
            saved = dest.with_name(f"{dest.name}.{digest(before)[:12]}.bak")
            try:
                save_bytes(saved, before)
            except FileExistsError:
                if saved.is_symlink() or codec._read(saved) != before:
                    raise ValueError(
                        f"Another file occupies the backup path. Choose a new name: {saved}"
                    ) from None
            now = dest.stat()
            if (now.st_size, now.st_mtime_ns, now.st_ino) != (
                current.st_size,
                current.st_mtime_ns,
                current.st_ino,
            ):
                raise ValueError(
                    "The destination changed while making a backup. Save a new copy."
                )
    save_bytes(dest, data, existed)
    return saved


class Preferences:
    def __init__(self, studio, menu):
        self.studio = studio
        root = os.environ.get("PRISM_PREFERENCES")
        self.settings = (
            QSettings(root, QSettings.Format.IniFormat)
            if root
            else QSettings(
                QSettings.Format.IniFormat, QSettings.Scope.UserScope, "Coda", "Prism"
            )
        )
        self.menu = menu.addMenu("Open recent")
        self.menu.aboutToShow.connect(self.populate)
        options = menu.addMenu("Browsing")
        self.keep_output = options.addAction("Keep output settings on image import")
        self.keep_output.setCheckable(True)
        self.keep_output.setToolTip(
            "Use the current encoder settings for new images in this session."
        )
        self.fuchsia = self.toggle(
            options, "Preview transparency in fuchsia", "fuchsia", False
        )
        self.keep_zoom = self.toggle(options, "Keep zoom between materials", "zoom")
        self.keep_light = self.toggle(
            options, "Keep light level between materials", "light"
        )
        self.backup = self.toggle(
            options, "Back up replaced MATs and images", "backup", False
        )
        self.backup.setToolTip(
            "Keep a .bak copy beside a file when Save MAT or Export image would change it."
        )
        self.remember = self.toggle(
            options, "Remember folders and archives", "remember"
        )
        self.remember.toggled.connect(self.policy)
        options.addAction("Clear recent history", self.clear)
        self.automatic = self.settings.value("automatic", True, type=bool)

    def toggle(self, menu, text, key, default=True):
        action = menu.addAction(text)
        action.setCheckable(True)
        action.setChecked(self.settings.value(key, default, type=bool))
        action.toggled.connect(lambda value: self.settings.setValue(key, value))
        return action

    def policy(self, enabled):
        if not enabled:
            self.clear()

    def clear(self):
        for group in ("archives", "folders"):
            self.settings.remove(group)
        self.settings.sync()
        self.menu.clear()

    def recent(self, group):
        values = self.settings.value(group, [])
        if isinstance(values, str):
            values = [values]
        return [v for v in values if isinstance(v, str) and v][:10]

    def record(self, path):
        if not self.remember.isChecked() or not path:
            return
        if Path(path).is_dir():
            group = "folders"
        elif path.lower().endswith(ARCHIVES):
            group = "archives"
        else:
            return
        path = os.path.abspath(path)
        paths = [path] + [
            p
            for p in self.recent(group)
            if os.path.normcase(p) != os.path.normcase(path)
        ]
        self.settings.setValue(group, paths[:10])
        self.settings.sync()

    def populate(self):
        self.menu.clear()
        metrics = QFontMetrics(self.menu.font())
        for title, group in (("Archives", "archives"), ("Folders", "folders")):
            entries = self.recent(group)
            sub = self.menu.addMenu(title)
            sub.setEnabled(bool(entries))
            for path in entries:
                name = metrics.elidedText(
                    path, Qt.TextElideMode.ElideMiddle, 390
                ).replace("&", "&&")
                action = sub.addAction(name)
                action.setToolTip(path)
                action.triggered.connect(
                    lambda checked=False, p=path: self.studio.open_paths([p])
                )
        self.menu.addSeparator()
        self.menu.addAction("Clear history", self.clear)


def _small(data, name, pal):
    mat = read_bm(data)[0] if name.lower().endswith(".bm") else codec.read_mat(data)
    entry = mat.cels[0]
    mip = 0
    if entry.texture is not None:
        tex = mat.textures[entry.texture]
        while mip + 1 < len(tex.levels) and max(tex.size(mip)) > 96:
            mip += 1
        # Sample the stored plane first. A 4K, single-level texture should
        # never allocate a full RGBA buffer just to paint a 36px library icon.
        width, height = tex.size(mip)
        if max(width, height) > 192:
            from dataclasses import replace

            import numpy as np

            step = (max(width, height) + 127) // 128
            raw = np.frombuffer(tex.levels[mip], np.uint8).reshape(
                height, width, mat.bpp // 8
            )
            view = raw[::step, ::step]
            small = replace(
                tex, width=view.shape[1], height=view.shape[0], levels=(view.tobytes(),)
            )
            mat = replace(mat, cels=(replace(entry, texture=0),), textures=(small,))
            mip = 0
    image = mat.image(0, mip, mat.palette or pal, light=None)
    image.thumbnail((64, 64))
    return image


class PreviewJob(QRunnable):
    def __init__(self, receiver, source, key, requests, pal):
        super().__init__()
        self.receiver = receiver
        self.source = source
        self.key = key
        self.requests = requests
        self.pal = pal

    def run(self):
        from contextlib import nullcontext

        folder = Path(self.source).is_dir()
        results = []
        try:
            with nullcontext() if folder else archives.open_archive(self.source) as lib:
                for i, ref in self.requests:
                    try:
                        raw = (
                            archives.read_bytes(ref)
                            if folder
                            else lib.read(ref[len(self.source) + 2 :])
                        )
                        results.append((i, ref, _small(raw, ref, self.pal)))
                    except (OSError, ValueError, IndexError, OverflowError) as exc:
                        results.append((i, ref, str(exc)))
        except (OSError, ValueError) as exc:
            results = [(i, ref, str(exc)) for i, ref in self.requests]
        self.receiver.finished.emit((self.source, self.key, results))


class Guess(QRunnable):
    def __init__(self, receiver, rev, ref, mat, candidates):
        super().__init__()
        self.receiver, self.rev, self.ref, self.mat, self.candidates = (
            receiver,
            rev,
            ref,
            mat,
            candidates,
        )

    def run(self):
        try:
            report = library.rank_palettes(
                self.mat, self.ref, self.candidates, 0, 2, None
            )
        except (ValueError, OSError, IndexError, OverflowError):
            report = None
        self.receiver.guessed.emit((self.rev, report))


class Browser(QObject):
    finished = Signal(object)
    guessed = Signal(object)

    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.pending = False
        self.closed = False
        self.wanted = None
        self.guessing = False
        self.finished.connect(self.paint)
        self.guessed.connect(self.suggest)

    def load(self, source, todo):
        if not self.closed and not self.pending:
            self.pending = True
            self.pool.start(
                PreviewJob(
                    self,
                    source,
                    self.studio.pal_ref_or_default(),
                    todo,
                    (self.studio.parked_palette or (None, self.studio.pal))[1],
                )
            )

    @Slot(object)
    def paint(self, result):
        self.pending = False
        if self.closed:
            return
        source, key, rows = result
        w = self.studio
        if w.library_path == source and w.pal_ref_or_default() == key:
            for i, ref, image in rows:
                item = w.files.item(i)
                if item is None or item.data(USER) != ref:
                    continue
                item.setData(USER + 1, key)
                if isinstance(image, str):
                    item.setToolTip(ref + "\n" + image)
                else:
                    item.setToolTip(ref)
                    item.setIcon(QIcon(pixmap(image)))
        w.icon_timer.start(45)

    def guess(self):
        w = self.studio
        if (
            self.closed
            or w.review_profile
            or not w.auto_cmp.isChecked()
            or w.edited
            or not w.original
            or w.original.bpp != 8
            or w.original.palette
            or not isinstance(w.ref, str)
            or not w.ref.lower().endswith(".mat")
            or w.original.cels[0].texture is None
            or not 2 <= len(w.candidates) <= 256
        ):
            return
        request = (w.revision, w.ref, w.original, w.candidates.copy())
        self.wanted = request
        if not self.guessing:
            self.next_guess()

    def next_guess(self):
        self.guessing = True
        self.pool.start(Guess(self, *self.wanted), 1)
        self.wanted = None

    @Slot(object)
    def suggest(self, result):
        self.guessing = False
        if self.closed:
            return
        if self.wanted:
            self.next_guess()
        revision, report = result
        w = self.studio
        if (
            not report
            or revision != w.revision
            or w.edited
            or w.changed
            or w.review_profile
            or not w.auto_cmp.isChecked()
        ):
            return
        first = report["ranked"][0]
        if report["margin"] is None or report["margin"] <= 0:
            return
        try:
            if first["source"] != w.pal_ref:
                w.load_palette(first["source"])
            w.palettes.setToolTip(
                first["source"]
                + "\nSuggested from visible indices and name. Check the level CMP."
            )
            w.status.setText(
                "Suggested CMP   ·   "
                + w.palettes.currentText()
                + "   ·   Select manually to pin"
            )
        except (ValueError, OSError) as exc:
            w.status.setText(str(exc))

    def close(self):
        self.closed = True
        self.wanted = None
        self.pool.clear()
        self.pool.waitForDone()
