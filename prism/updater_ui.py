"""Nonblocking opt-in update controls. No edits are interrupted for a restart."""

from __future__ import annotations

import threading
from queue import Empty, SimpleQueue

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from . import __version__, updates
from .widgets import button, combo, label


class UpdatePanel(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Coda Prism   /   Updates")
        self.setMinimumWidth(515)
        self.badge = button("v" + __version__, self.show, "", "Updates and rollback")
        self.badge.setParent(parent)
        self.badge.setStyleSheet("padding:2px 9px;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(14)
        layout.addWidget(label("RELEASES   /   STABLE", "section"))
        self.version = label("", "brand")
        layout.addWidget(self.version)
        self.policy = combo(
            [
                "Off  ·  manual only",
                "Notify when a release is available",
                "Automatically stage verified updates",
            ]
        )
        layout.addWidget(self.policy)
        info = label(
            "When enabled, Prism checks GitHub on studio launch at most once a day. Signed updates install beside this copy and take effect next time you launch. Your work stays open.",
            "muted",
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.result = label("", "mono")
        self.result.setWordWrap(True)
        self.result.setMinimumHeight(54)
        layout.addWidget(self.result)
        actions = QHBoxLayout()
        self.undo = button("Roll back", self.rollback)
        self.manual = button("Check now", lambda: self.run(False, False))
        self.apply = button("Stage update", lambda: self.run(True, False), "primary")
        self.apply.setEnabled(False)
        for item in (self.undo, self.manual, self.apply):
            actions.addWidget(item)
        layout.addLayout(actions)
        self.queue = SimpleQueue()
        self.timer = QTimer(self)
        self.timer.setInterval(125)
        self.timer.timeout.connect(self.receive)
        self.available = False
        self.reload()
        self.policy.activated.connect(self.configure)

    def reload(self):
        try:
            state = updates.update_status()
        except ValueError as exc:
            self.result.setText(str(exc))
            for item in (self.policy, self.manual, self.apply, self.undo):
                item.setEnabled(False)
            return
        self.policy.setCurrentIndex(updates.POLICIES.index(state["policy"]))
        self.version.setText(f"Prism {__version__}   ·   {state['target']}")
        busy = self.timer.isActive()
        self.undo.setEnabled(bool(state["active"]) and not busy)
        self.policy.setEnabled(not state["disabled"] and not busy)
        self.manual.setEnabled(not state["disabled"] and not busy)
        self.apply.setEnabled(
            not busy and state["portable"] and self.available and not state["disabled"]
        )
        if not state["portable"]:
            self.policy.model().item(2).setEnabled(False)
        if state["disabled"]:
            self.result.setText("Offline mode is active (PRISM_NO_UPDATE).")
        elif not self.result.text():
            if state["active"]:
                self.result.setText(f"Selected update   ·   {state['active']}")
            else:
                self.result.setText(
                    "Source install   ·   use your Python package manager."
                    if not state["portable"]
                    else "The bundled version is active."
                )

    def configure(self, index):
        try:
            updates.set_policy(updates.POLICIES[index])
            self.result.setText(
                "Preference saved. Checks run on future studio launches."
                if index
                else "Automatic checks are off."
            )
        except updates.FAILURES as exc:
            self.result.setText(str(exc))
        self.reload()

    def rollback(self):
        try:
            state = updates.rollback()
            self.result.setText(
                f"Next launch   ·   {state['next_launch']}   /   automatic checks off"
            )
            self.badge.setText("Restart to roll back")
        except updates.FAILURES as exc:
            self.result.setText(str(exc))
        self.reload()

    def background(self):
        if updates.due():
            state = updates.update_status()
            self.run(state["portable"] and state["policy"] == "automatic", True)

    def run(self, install, background):
        if self.timer.isActive():
            return
        self.timer.start()
        self.result.setText(
            "Verifying and staging…" if install else "Checking signed releases…"
        )
        self.reload()
        queue = self.queue

        def request():
            try:
                queue.put(updates.check(install=install, background=background))
            except updates.FAILURES as exc:
                queue.put({"error": str(exc)})

        threading.Thread(target=request, daemon=True, name="Prism updates").start()

    def receive(self):
        try:
            reply = self.queue.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.available = False
        if "error" in reply:
            message = reply["error"]
        elif "next_launch" in reply:
            message = f"Verified v{reply['next_launch']}. Restart when convenient."
            self.badge.setText("Update ready")
        elif reply.get("available"):
            self.available = True
            message = f"v{reply['version']} available   ·   {reply['bytes'] / 1024**2:.1f} MiB"
            self.badge.setText("Update available")
        elif reply.get("skipped"):
            message = "No check scheduled."
        else:
            message = "You have the latest stable version."
        self.result.setText(message)
        self.reload()
