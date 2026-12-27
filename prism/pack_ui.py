"""Build, inspect and preview JKGM packs against a captured material."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QSlider,
    QSpinBox,
    QTabWidget,
)

from . import jkgm
from .core import PROFILES, digest, png, save_bytes
from .recipes import stem
from .tool_ui import Workbench, browse, captured_palette, line, note, panel, row, scroll
from .widgets import Canvas, button, combo, label

LOADERS = [
    ("OpenJKDF2  ·  MotS Fixes", "fork"),
    ("OpenJKDF2  ·  upstream", "openjk"),
    ("JkGfxMod", "jkgfxmod"),
    ("JK Zone  ·  MotS flashes", "jkzone"),
]
HINTS = {
    "fork": "Signature first, then path and cel. Supports normal, roughness and metallic maps.",
    "openjk": "Signature first, then path and cel. PBR extensions are disabled.",
    "jkgfxmod": "Original compiler signatures, including mips. Use the original level colormaps.",
    "jkzone": "The MotS browser importer keeps saber19 flash replacements only. For other surfaces, bake a fallback MAT.",
}


def material_path(ref, name):
    """Prefer the complete resource name captured by RED or the selected archive."""
    path = str(ref).replace("\\", "/").split("::")[-1]
    if path.lower().endswith(".mat"):
        parts = path.split("/")
        for i in range(len(parts) - 2, -1, -1):
            if parts[i].lower() == "mat":
                if i and parts[i - 1].lower() == "3do":
                    i -= 1
                return "/".join(parts[i:])
        return "mat/" + parts[-1]
    return "mat/" + stem(Path(name).stem) + ".mat"


def _base(folder, mat, colors):
    path = Path(folder) / "base.mat"
    path.write_bytes(mat.to_bytes())
    return str(path), captured_palette(folder, colors)


def _build(material, palette, opts, output):
    with tempfile.TemporaryDirectory() as tmp:
        source, pal = _base(tmp, material, palette)
        result = jkgm.overrides(source, output, palette=pal, **opts)
        audit = jkgm.jkgm_audit(output, opts["target"], source, pal, opts["path"])
        result["lookup"] = audit
        result["base_sha256"] = digest(material.to_bytes())
        return result


def _inspect(material, palette, path, source, target):
    with tempfile.TemporaryDirectory() as tmp:
        base, pal = _base(tmp, material, palette)
        return jkgm.jkgm_audit(source, target, base, pal, path)


def _fallback(material, palette, opts):
    with tempfile.TemporaryDirectory() as tmp:
        base, pal = _base(tmp, material, palette)
        return jkgm.jkgm_fallback(base=base, palette=pal, **opts)


class PackDesk(Workbench):
    def __init__(self, owner):
        if not owner.output:
            raise ValueError("Open a base material first.")
        super().__init__(owner, "Replacement packs", "JKGM")
        self.base = owner.original or owner.output
        self.colors = (
            owner.source_cmp[1] if owner.source_cmp else owner.pal
        ) or self.base.palette
        self.working = None
        self.root_path = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview)

        self.target = combo(LOADERS)
        start = owner.profiles.currentData()
        if start in jkgm.TARGETS:
            self.target.setCurrentIndex(self.target.findData(start))
        self.path = line(
            "Exact path inside the game", material_path(owner.ref, owner.name)
        )
        self.body.addLayout(
            row(
                label("Loader", "section"),
                self.target,
                label("Base", "section"),
                (self.path, 1),
            )
        )
        self.hint = note("")
        self.body.addWidget(self.hint)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(360)
        self.tabs.setMaximumWidth(450)
        self.build_tab()
        self.inspection_tab()
        self.coverage_tab()
        view, col = panel()
        self.entry = QSpinBox()
        self.entry.setRange(0, 0)
        self.channel = combo(
            [("Light study", "lit")] + [(key.title(), key) for key in jkgm.CHANNELS]
        )
        self.wipe = QCheckBox("Wipe")
        col.addLayout(
            row(label("Entry", "section"), self.entry, (self.channel, 1), self.wipe)
        )
        self.canvas = Canvas()
        im = self.base.image(0, palette=self.colors, light=None)
        col.addWidget(self.canvas, 1)
        self.light = QSlider(Qt.Orientation.Horizontal)
        self.light.setRange(0, 200)
        self.light.setValue(100)
        self.level = label("100%", "mono")
        col.addLayout(
            row(
                label("Light", "muted"),
                (self.light, 1),
                self.level,
                button("Fit", self.canvas.fit, "text"),
            )
        )
        self.proof = note("")
        self.match = note("", "good")
        col.addWidget(self.proof)
        col.addWidget(self.match)
        self.body.addLayout(row((self.tabs, 5), (view, 6), spacing=12), 1)
        self.target.currentIndexChanged.connect(self.loader_changed)
        self.loader_changed()
        self.canvas.show_image(im, im, "Output", "RGBA", False)
        self.proof.setText(
            "Original base • Build a preview or check an existing pack for a light study."
        )
        for signal in (
            self.light.valueChanged,
            self.entry.valueChanged,
            self.channel.currentIndexChanged,
            self.wipe.toggled,
        ):
            signal.connect(self.schedule)
        self.message(
            ("Opened MAT" if owner.original else "Current output")
            + "  ·  "
            + str(len(self.base.cels))
            + " cels  ·  "
            + digest(self.base.to_bytes())[:16]
        )
        self.map_cels = {}
        self.picture = None

    def build_tab(self):
        page, col = panel(margin=14)
        self.name = line("Pack folder", stem(self.owner.name))
        self.matching = combo([])
        self.mips = QCheckBox("All mips")
        self.extras = []
        self.pal_button = button(
            "+ CMP",
            self.palettes,
            "",
            "Add extra scene palettes for indexed signatures",
        )
        col.addLayout(row((self.name, 1), self.pal_button))
        col.addLayout(row((self.matching, 1), self.mips))
        self.maps = {}
        self.derive = QCheckBox("Derive emission from the base")
        self.factor = {}
        self.options = QTabWidget()
        maps, lay = panel(margin=8)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for key in jkgm.CHANNELS:
            field = line("From base" if key == "albedo" else "Optional")
            field.setMinimumWidth(48)
            self.maps[key] = field
            widget, body = panel("", 0)
            body.addLayout(
                row((field, 1), browse(self, field, key.title() + " map"), spacing=4)
            )
            form.addRow(key.title(), widget)
        lay.addLayout(form)
        lay.addWidget(self.derive)
        self.derive.toggled.connect(self.maps["emissive"].parentWidget().setDisabled)
        lay.addStretch()
        self.options.addTab(scroll(maps), "Maps")
        props, fields = panel(margin=8)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for key, title, hint in [
            ("albedo_factor", "Albedo", "1 1 1 1"),
            ("emissive_factor", "Emission", "R G B"),
            ("strength", "Height", "0.05"),
            ("roughness_factor", "Roughness", "0.04 to 1"),
            ("metallic_factor", "Metallic", "0 to 1"),
        ]:
            field = line(hint)
            self.factor[key] = field
            form.addRow(title, field)
        self.mode = combo([("Blend", "blend"), ("Mask", "mask")])
        self.cutoff = line("0.5")
        self.cutoff.setEnabled(False)
        self.mode.currentIndexChanged.connect(lambda i: self.cutoff.setEnabled(i == 1))
        form.addRow("Alpha", self.mode)
        form.addRow("Cutoff", self.cutoff)
        self.description = line("Optional")
        form.addRow("Description", self.description)
        fields.addLayout(form)
        fields.addWidget(
            note(
                "Use space-separated RGB or RGBA multipliers. The light study approximates albedo and emission."
            )
        )
        fields.addStretch()
        self.options.addTab(scroll(props), "Factors")
        col.addWidget(self.options, 1)
        col.addLayout(
            row(
                button("Preview", self.trial),
                (button("Build pack…", self.build, "primary"), 1),
            )
        )
        self.tabs.addTab(page, "Author")

    def inspection_tab(self):
        page, col = panel()
        self.source = line("Pack folder or metadata.json")
        self.source.textChanged.connect(self.invalidate)
        self.path.textChanged.connect(self.invalidate)
        col.addWidget(self.source)
        col.addLayout(
            row(
                button("Folder…", self.pick),
                browse(self, self.source, "Choose metadata", "JSON (*.json)"),
                (button("Check pack", self.inspect, "primary"), 1),
            )
        )
        col.addWidget(
            note(
                "Check all matches and conflicts. Select a single pack for interactive previews or a materials root for a combined audit."
            )
        )
        col.addSpacing(8)
        col.addWidget(label("FALLBACK MATERIAL", "section"))
        self.profile = combo([(v.title, k) for k, v in PROFILES.items()])
        self.profile.setCurrentIndex(
            self.profile.findData(self.owner.profiles.currentData())
        )
        self.format = combo(
            [
                ("Automatic  ·  565 or 1555", "auto"),
                ("Indexed 8", "indexed"),
                ("RGB 565", "rgb565"),
                ("ARGB 1555", "rgba1555"),
            ]
        )
        self.glow = QCheckBox("Bake emission into color")
        for widget in (self.profile, self.format, self.glow):
            col.addWidget(widget)
        col.addWidget(
            note(
                "Uses the original dimensions. Review the report for unmatched cels and channels the MAT cannot store."
            )
        )
        col.addStretch()
        col.addLayout(
            row(
                button("Preview PNG…", self.save),
                (button("Bake MAT…", self.bake, "primary"), 1),
            )
        )
        self.game = combo([("JK  ·  GOB", "jk"), ("MotS  ·  GOO", "mots")])
        self.game.setCurrentIndex(int(self.owner.profiles.currentData() == "mots"))
        col.addLayout(
            row((self.game, 1), button("Stage JK Zone…", self.zone_destination))
        )
        col.addWidget(
            note(
                "Zone uses its own preset and includes only ordinary MATs. It keeps the selected format and emission options."
            )
        )
        self.tabs.addTab(scroll(page), "Inspect + bake")

    def compare_loaders(self):
        source = self.source.text().strip() or self.root_path
        if not source:
            return self.message("Choose a pack or build a preview first.", True)
        base, pal, path = self.base, self.colors, self.path.text().strip()
        extras = list(self.extras) if self.base.bpp == 8 else None

        def work():
            with tempfile.TemporaryDirectory() as tmp:
                ref, colors = _base(tmp, base, pal)
                result = jkgm.jkgm_coverage(source, ref, colors, path, extras)
                for report in result["targets"].values():
                    for scene in report["scenes"]:
                        if colors and scene["palette"] == colors:
                            scene["palette"] = "Studio palette"
                return result

        def receive(report):
            self.last = report
            count = 0
            for label0, key in LOADERS:
                item = report["targets"][key]
                x = item["totals"]
                message = f"{x['signature']} by ID   ·   {x['path']} by path   ·   {x['unmatched']} missed"
                if x["ambiguous"]:
                    message += f"   ·   {x['ambiguous']} ambiguous"
                color = "#7ce1d4" if item["complete"] else "#ffbd8b"
                count += int(item["complete"])
                field = self.coverage_rows[key]
                field.setStyleSheet("color:" + color)
                field.setText(
                    message
                    if item["valid"]
                    else "Incompatible  ·  " + item["errors"][0]
                )
                field.setToolTip(
                    label0 + "\n" + "\n".join(item["errors"] + item["warnings"])
                )
            self.message(
                f"{count} / {len(LOADERS)} loaders cover all tested cels. Report lists each scene."
            )

        self.tabs.setCurrentIndex(2)
        self.submit("Reading pack metadata and resolving each scene…", work, receive)

    def coverage_tab(self):
        page, col = panel()
        col.addWidget(
            note(
                "Compare the current preview or the pack selected under Inspect + bake. Includes the active palette and additional Author CMPs."
            )
        )
        self.coverage_rows = {}
        for title, key in LOADERS:
            col.addWidget(label(title, "section"))
            field = note("Unchecked")
            self.coverage_rows[key] = field
            col.addWidget(field)
        col.addWidget(
            note(
                "Checks base-level lookup and metadata. The game decides how a matched material renders."
            )
        )
        col.addStretch()
        col.addWidget(button("Compare loaders", self.compare_loaders, "primary"))
        self.tabs.addTab(scroll(page), "Coverage")

    def zone_destination(self):
        if not self.source.text().strip() and not self.root_path:
            return self.message("Choose a pack or build a preview.", True)
        folder = self.destination("Bake ordinary JK Zone mod", "PrismPack")
        if folder:
            self.zone_to(folder)

    def zone_to(self, folder):
        from .zone import zone_bake

        mat, pal = self.base, self.colors
        name = self.path.text().strip()
        game = self.game.currentData()
        source = self.source.text().strip() or self.root_path
        opts = {
            "game": game,
            "format": self.format.currentData(),
            "bake_glow": self.glow.isChecked(),
            "target": self.target.currentData(),
        }

        def work():
            with tempfile.TemporaryDirectory() as tmp:
                base, colors = _base(tmp, mat, pal)
                return zone_bake(source, {name: base}, folder, palette=colors, **opts)

        def done(result):
            self.last = result
            self.message(
                "Staged  ·  "
                + result["archive"]
                + "  ·  "
                + result["mod_fingerprint"][:16]
                + "  ·  Dropped channels  "
                + (", ".join(result["lost_channels"]) or "none")
            )

        self.submit("Baking and checking the JK Zone archive…", work, done)

    def invalidate(self):
        self.timer.stop()
        self.root_path = None
        self.map_cels = {}
        self.picture = None
        for field in self.coverage_rows.values():
            field.setText("Unchecked")
            field.setToolTip("")
        self.match.clear()
        self.canvas.clear_image()
        self.proof.setText("Check or preview the pack again to refresh the lookup.")

    def loader_changed(self):
        if hasattr(self, "match"):
            self.invalidate()
        k = self.target.currentData()
        self.hint.setText(HINTS[k])
        self.matching.clear()
        for desc, v in [
            ("Signature + path", "both"),
            ("Signature", "signature"),
            ("Path + cel", "path"),
        ]:
            if k == "jkzone" and v != "path" or k == "jkgfxmod" and v == "path":
                continue
            self.matching.addItem(desc, v)
        self.name.setEnabled(k != "jkzone")
        self.mips.setChecked(k == "jkgfxmod")
        self.mips.setEnabled(k != "jkzone")
        self.pal_button.setEnabled(k != "jkzone" and self.base.bpp == 8)
        for key in ("normal", "roughness", "metallic"):
            self.maps[key].parentWidget().setEnabled(k == "fork")
        for key in ("roughness_factor", "metallic_factor"):
            self.factor[key].setEnabled(k == "fork")

    def palettes(self):
        selected = QFileDialog.getOpenFileNames(
            self,
            "Additional source colormaps",
            "",
            "Palettes (*.cmp *.pal *.act *.gpl)",
        )[0]
        if selected:
            self.extras = selected
            self.invalidate()
            self.pal_button.setText(f"{len(selected)} CMP")
            self.pal_button.setToolTip("\n".join(selected))

    def settings(self):
        opts = {
            "target": self.target.currentData(),
            "name": self.name.text().strip(),
            "path": self.path.text().strip(),
            "all_mips": self.mips.isChecked(),
            "matching": self.matching.currentData(),
            "alpha_mode": self.mode.currentData(),
            "glow": self.derive.isChecked(),
            "description": self.description.text(),
        }
        if self.cutoff.isEnabled() and self.cutoff.text().strip():
            opts["alpha_cutoff"] = float(self.cutoff.text())
        for key, item in self.factor.items():
            val = item.text().strip()
            if item.isEnabled() and val:
                opts[key] = (
                    [float(x) for x in val.replace(",", " ").split()]
                    if key in ("albedo_factor", "emissive_factor")
                    else float(val)
                )
        for key, field in self.maps.items():
            if field.isEnabled() and field.text().strip():
                opts[key] = field.text().strip()
        if self.pal_button.isEnabled() and self.extras:
            opts["palettes"] = list(self.extras)
        return opts

    def trial(self):
        self.source.clear()
        self.invalidate()
        if self.working is not None:
            self.working.cleanup()
        self.working = tempfile.TemporaryDirectory(prefix="prism-pack-")
        self.generate(str(Path(self.working.name) / "preview"), True)

    def build(self):
        dest = self.destination(
            "Build replacement pack", stem(self.name.text()) + "-jkgm"
        )
        if dest:
            self.generate(dest, False)

    def generate(self, dest, preview):
        try:
            opts = self.settings()
        except ValueError as exc:
            return self.message(str(exc), True)
        self.invalidate()
        base, pal = self.base, self.colors

        def receive(result):
            if not preview:
                self.source.setText(dest)
            self.present(dest, result, result["lookup"], preview)

        self.submit(
            "Building and checking the pack…",
            lambda: _build(base, pal, opts, dest),
            receive,
        )

    def pick(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Choose pack, materials root or game folder"
        )
        if folder:
            self.source.setText(folder)
            self.inspect()

    def inspect(self):
        source = self.source.text().strip()
        if not source:
            return self.message("Choose a pack or metadata.json.", True)
        self.invalidate()
        target, base, pal, path = (
            self.target.currentData(),
            self.base,
            self.colors,
            self.path.text().strip(),
        )
        self.submit(
            "Checking PNGs and resolving cels…",
            lambda: _inspect(base, pal, path, source, target),
            lambda r: self.present(source, r, r),
        )

    def present(self, source, result, audit, preview=False):
        self.last = result
        if not audit["ok"]:
            self.message(" • ".join(audit["errors"][:2]), True)
            return
        self.root_path = source
        matches = audit["matches"]
        hits = sum(bool(m["candidate"]) for m in matches)
        self.match.setText(
            f"{hits} / {len(matches)} cels matched   ·   {audit['maps']} maps   ·   {audit['signatures']} signatures"
        )
        msgs = list(dict.fromkeys(result["warnings"] + audit["warnings"]))
        self.pack_status = (
            ("Preview ready" if preview else str(source))
            + ("  ·  " + msgs[0] if msgs else ""),
            bool(msgs),
        )
        self.message(*self.pack_status)
        if len(audit["packs"]) != 1:
            self.proof.setText("Choose one pack for the light study.")
            self.root_path = None
            return
        self.map_cels = {}
        for m in matches:
            for option in m["candidate"]:
                self.map_cels.setdefault(int(option.rsplit("#", 1)[1]), m)
        self.entry.setMaximum(max(0, audit["materials"] - 1))
        self.preview()

    def schedule(self):
        self.level.setText(f"{self.light.value()}%")
        if self.root_path:
            self.timer.start(125)

    def preview(self):
        self.timer.stop()
        if not self.root_path or self.busy:
            return
        source, n, light, key = (
            self.root_path,
            self.entry.value(),
            self.light.value() / 100,
            self.channel.currentData(),
        )
        m = self.map_cels.get(n)
        show_wipe = self.wipe.isChecked() and m
        base, pal = self.base, self.colors

        def work():
            im = jkgm.preview_image(source, n, light, key)
            original = im
            if show_wipe:
                original = base.image(m["cel"], palette=pal, light=None).resize(
                    im.size, Image.Resampling.NEAREST
                )
            return im, original

        def receive(result):
            self.picture, orig = result
            self.canvas.show_image(
                orig, self.picture, "Wipe" if show_wipe else "Output", "RGBA", False
            )
            match = (
                f"Cel {m['cel']} matched by {m['match']}"
                if m
                else "No base cel matched"
            )
            self.proof.setText(
                f"{self.picture.width} × {self.picture.height}  ·  {match}  ·  2D study"
            )
            self.message(*self.pack_status)

        self.picture = None
        self.canvas.clear_image()
        self.proof.setText(f"Entry {n}  ·  {self.channel.currentText()}")
        self.submit("Rendering the selected map…", work, receive, keep_report=True)

    def save(self):
        if not self.picture:
            return self.message("Preview one entry first.", True)
        name = QFileDialog.getSaveFileName(
            self, "Save new preview", "study.png", "PNG (*.png)"
        )[0]
        if name:
            try:
                save_bytes(name, png(self.picture))
                self.message(name)
            except OSError as exc:
                self.message(str(exc), True)

    def bake(self):
        if not self.source.text().strip():
            return self.message("Choose the pack to bake.", True)
        dest = QFileDialog.getSaveFileName(
            self, "Save fallback", "fallback.mat", "MAT (*.mat)"
        )[0]
        if dest:
            self.bake_to(dest)

    def bake_to(self, dest):
        args = {
            "source": self.source.text().strip(),
            "output": dest,
            "target": self.target.currentData(),
            "profile": self.profile.currentData(),
            "path": self.path.text().strip(),
            "format": self.format.currentData(),
            "bake_glow": self.glow.isChecked(),
        }
        base, pal = self.base, self.colors

        def done(result):
            self.last = result
            self.message(
                "Saved "
                + dest
                + "   ·   Dropped channels  "
                + (", ".join(result["lost_channels"]) or "none")
            )

        self.submit(
            "Baking MAT at the original dimensions…",
            lambda: _fallback(base, pal, args),
            done,
        )

    def done(self, code):
        if not self.busy:
            self.timer.stop()
            if self.working:
                self.working.cleanup()
                self.working = None
        super().done(code)
