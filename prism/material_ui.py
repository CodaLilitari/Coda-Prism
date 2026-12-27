"""Explicit tools for mip count repairs, flag normalization and Mat16 masks."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QFormLayout, QPlainTextEdit, QSlider

from . import codec, emission
from . import operations as ops
from .core import digest, images_from, save_bytes
from .library_ui import integer
from .tool_ui import Workbench, browse, line, note, panel, row
from .widgets import Canvas, button, combo, label


def _fix_copy(source, dest, operation, plan):
    path = Path(dest)
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        staged = Path(scratch) / path.name
        result = operation(source, str(staged))
        if any(
            result.get(key) != plan.get(key)
            for key in ("sha256", "changes", "issues", "total")
        ):
            raise ValueError("Input changed. Check the file again before publishing.")
        if not staged.is_file():
            raise ValueError("No unambiguous repairs to publish")
        if os.name == "nt":
            os.rename(staged, path)
        else:
            os.link(staged, path)
        return result | {"output": str(path)}


class RepairDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "Material repairs", "COPY ONLY")
        self.resize(820, 540)
        view, col = panel()
        self.task = combo(
            [("Overstated mip counts", "mips"), ("JK cutouts and alpha flags", "alpha")]
        )
        self.input = line("A MAT, GOB, GOO or archive::member.mat")
        col.addLayout(
            row(
                self.task,
                (self.input, 1),
                browse(
                    self,
                    self.input,
                    "Select material or archive",
                    "Materials (*.mat *.gob *.goo)",
                ),
            )
        )
        self.text = note("")
        col.addWidget(self.text)
        self.entries = QPlainTextEdit()
        self.entries.setReadOnly(True)
        self.entries.setStyleSheet(
            "font:13px Consolas; padding:8px; background:#12121b"
        )
        col.addWidget(self.entries, 1)
        self.run_button = button("Save new copy…", self.save, "primary")
        col.addLayout(row(None, button("Check", self.check), self.run_button))
        self.body.addWidget(view)
        self.task.currentIndexChanged.connect(self.kind)
        self.input.textChanged.connect(self.clear)
        self.kind()

    def clear(self):
        self.plan = None
        self.last = None
        self.entries.clear()
        self.run_button.setEnabled(False)
        self.details.setEnabled(False)
        self.message("Run Check to review a proposed repair.")

    def kind(self):
        alpha = self.task.currentData() == "alpha"
        self.op = ops.normalize_alpha if alpha else ops.repair
        self.text.setText(
            "Convert RGBA5551 or keyed RGB565 to high-bit ARGB1555, or repair missing flags. Keeps stored mips. RGB565 loses one green bit. Excludes glow masks."
            if alpha
            else "Check for a single texture ending on an exact mip boundary. Only the stored count changes. A GOB or GOO produces a sparse overlay. Incomplete pixels stay untouched."
        )
        ref = self.owner.ref
        path = self.owner.library_path or ""
        if not alpha and path.lower().endswith((".gob", ".goo")):
            self.input.setText(path)
        elif isinstance(ref, str) and ref.lower().endswith(".mat"):
            self.input.setText(ref)
        else:
            self.input.clear()
        self.clear()

    def check(self):
        self.clear()
        source = self.input.text().strip()
        if not source:
            return self.message("Select a source first.", True)
        op = self.op
        archive = source.lower().endswith((".gob", ".goo"))
        if archive and op == ops.normalize_alpha:
            return self.message("Choose the specific MAT to normalize.", True)
        self.suffix = Path(source).suffix.lower() if archive else ".mat"
        proposed = "review" + self.suffix
        self.submit(
            "Checking material records…",
            lambda: op(source, proposed, dry_run=True),
            self.show_plan,
        )

    def show_plan(self, result):
        self.last = self.plan = result
        if "changes" in result:
            changes = result["changes"]
            issues = result["issues"]
            rows = [
                f"{e['name']}    {e['declared']} → {e['present']} levels    byte {e['count_offset']}"
                for e in changes
            ]
            rows.extend(f"{e['name']}    {e['error']}" for e in issues)
            self.entries.setPlainText("\n".join(rows) or "No damaged mip counts found.")
            ready = bool(changes and not issues)
            self.message(
                f"{result['total']} checked  ·  {len(changes)} repairable  ·  {len(issues)} unresolved"
                + ("   •   Select a single member to proceed." if issues else ""),
                bool(issues),
            )
        else:
            ready = bool(result["changed_flags"] or result["from"] != result["to"])
            self.entries.setPlainText(
                f"{result['from']} → {result['to']}\n{result['textures']} textures  ·  {result['mips']} mips  ·  {result['changed_flags']} flags to restore\n\nBefore   ·   {result['before']['lost']} lost    {result['before']['gained']} gained\nAfter   ·   {result['after']['lost']} lost    {result['after']['gained']} gained\n{' '.join(result['warnings'])}\n\nOutput SHA256\n{result['sha256']}"
            )
            self.message(
                "Ready to normalize."
                if ready
                else "The alpha orientation and flags already match."
            )
        self.run_button.setEnabled(ready)

    def save(self):
        ext = self.suffix
        dest = QFileDialog.getSaveFileName(
            self, "New repaired copy", "repaired" + ext, "Copy (*" + ext + ")"
        )[0]
        if dest:
            self.save_to(dest)

    def save_to(self, dest):
        if (
            not self.plan
            or not self.run_button.isEnabled()
            or not dest.lower().endswith(self.suffix)
        ):
            return self.message(
                "Review the proposed repair and use the matching file extension.", True
            )
        src, op, plan = self.input.text().strip(), self.op, self.plan

        def done(result):
            self.last = result
            self.message("Saved " + dest)

        self.submit(
            "Rechecking and saving the reviewed edits…",
            lambda: _fix_copy(src, dest, op, plan),
            done,
        )


class MaskDesk(Workbench):
    def __init__(self, owner):
        super().__init__(owner, "Emissive material", "MAT16")
        self.result = None
        self.frames = list(owner.images)
        self.settings, col = panel()
        self.settings.setFixedWidth(345)
        self.mask = line("Use source alpha")
        col.addWidget(label("GRAYSCALE MASK", "section"))
        col.addLayout(
            row((self.mask, 1), browse(self, self.mask, "Select a grayscale mask"))
        )
        form = QFormLayout()
        self.format = combo(
            [
                ("ARGB 1555", "rgba1555"),
                ("RGBA 4444", "rgba4444low"),
                ("RGBA 5551", "rgba5551"),
                ("ARGB 4444", "rgba4444"),
            ]
        )
        self.levels = integer(0, 31, 0)
        self.levels.setSpecialValueText("Automatic")
        self.threshold = integer(0, 255, owner.threshold.value())
        form.addRow("Format", self.format)
        form.addRow("Mip levels", self.levels)
        form.addRow("1-bit threshold", self.threshold)
        col.addLayout(form)
        col.addWidget(
            note(
                "A white mask glows. Black receives normal lighting. The mask takes the place of opacity on every cel. Use JKGM for OpenJKDF2 glow."
            )
        )
        col.addStretch()
        col.addWidget(button("Preview mask", self.compute))
        self.write = button("Save MAT…", self.save, "primary")
        col.addWidget(self.write)
        preview, controls = panel()
        self.entry = integer(0, len(self.frames) - 1, max(0, owner.frames.currentRow()))
        self.mode = combo(
            [("Light study", "lit"), ("Mask", "mask"), ("Albedo", "base")]
        )
        controls.addLayout(row(label("Cel", "section"), self.entry, (self.mode, 1)))
        self.canvas = Canvas()
        controls.addWidget(self.canvas, 1)
        self.light = QSlider(Qt.Orientation.Horizontal)
        self.light.setRange(0, 63)
        self.light.setValue(9)
        self.shade = label("09", "mono")
        controls.addLayout(row(label("Light", "muted"), (self.light, 1), self.shade))
        self.body.addLayout(row(self.settings, (preview, 1)), 1)
        for sig in (
            self.mask.textChanged,
            self.levels.valueChanged,
            self.threshold.valueChanged,
            self.format.currentIndexChanged,
        ):
            sig.connect(self.clear)
        for sig in (
            self.entry.valueChanged,
            self.mode.currentIndexChanged,
            self.light.valueChanged,
        ):
            sig.connect(self.refresh)
        self.clear()

    def clear(self):
        self.result = None
        self.write.setEnabled(False)
        self.details.setEnabled(False)
        self.message("Preview the current source cels before saving.")
        self.refresh()

    def compute(self):
        self.clear()
        path = self.mask.text().strip()
        frames = self.frames
        fmt, levels, threshold = (
            self.format.currentData(),
            self.levels.value(),
            self.threshold.value(),
        )

        def work():
            masks = images_from(path) if path else []
            return codec.read_mat(
                emission.build_emissive(
                    frames, masks, fmt, levels, threshold
                ).to_bytes()
            )

        def receive(mat):
            self.result = mat
            self.last = mat.info()
            self.message(
                f"{len(mat.cels)} cels   ·   texture flag 2   ·   "
                + digest(mat.to_bytes())[:16]
            )
            self.write.setEnabled(True)
            self.refresh()

        self.submit("Encoding glow masks…", work, receive)

    def refresh(self):
        i = self.entry.value()
        img = self.frames[i]
        self.shade.setText(f"{self.light.value():02}")
        if self.result:
            raw = self.result.image(i, light=None)
            mode = self.mode.currentData()
            if mode == "lit":
                img = emission.lit_mask(raw, self.light.value())
            elif mode == "mask":
                img = raw.getchannel("A").convert("RGBA")
            else:
                img = raw.convert("RGB").convert("RGBA")
        self.canvas.show_image(img, img, "Output", "RGBA", False)

    def save(self):
        if self.result:
            dest = QFileDialog.getSaveFileName(
                self, "Save material with mask", "glow.mat", "MAT (*.mat)"
            )[0]
            if dest:
                try:
                    if not dest.lower().endswith(".mat"):
                        raise ValueError("Choose a new .mat file")
                    save_bytes(dest, self.result.to_bytes())
                    self.message("Saved " + dest)
                except (OSError, ValueError) as exc:
                    self.message(str(exc), True)
