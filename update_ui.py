# SPDX-License-Identifier: GPL-3.0-or-later
"""One modeless dialog. No worker touches Qt controls or measurement state."""

import json, sys
from pathlib import Path
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)
import updates


class Events(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int)


class Task(QRunnable):
    def __init__(self, fn, events):
        super().__init__()
        self.fn = fn
        self.events = events

    def run(self):
        try:
            self.events.done.emit(self.fn(self.events.progress.emit))
        except Exception as e:
            self.events.failed.emit(str(e) or "Check your connection and retry.")


class SoftwareUpdates(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setWindowTitle("Software Updates")
        self.setMinimumWidth(440)
        self.offer = self.stage = None
        self.busy = False
        self.meta = {}
        path = (
            Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
            / "compliance/revision.json"
        )
        if getattr(sys, "frozen", False) and path.is_file():
            self.meta = json.loads(path.read_text())
        self.tag = self.meta.get("tag", "Development build")
        self.channel = (
            host.get("updateChannel", self.meta.get("channel", "local"))
            if self.meta
            else "local"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        self.title = QLabel()
        self.title.setStyleSheet("font-size:18px;font-weight:600")
        layout.addWidget(self.title)
        layout.addWidget(
            QLabel(f"Installed  {self.tag}   {self.meta.get('version','')}")
        )
        from PySide6.QtWidgets import QComboBox

        self.channels = QComboBox()
        self.channels.setAccessibleName("Update channel")
        self.channels.addItems(["Stable", "Nightly"])
        self.channels.setCurrentIndex(int(self.channel == "nightly"))
        self.channels.currentTextChanged.connect(self.switch_channel)
        self.channels.setVisible(bool(self.meta))
        layout.addWidget(self.channels)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.notes = QPlainTextEdit()
        self.notes.setStyleSheet("QPlainTextEdit { min-height: 132px; }")
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName("What’s New")
        self.notes.hide()
        layout.addWidget(self.notes)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.auto = QCheckBox("Check automatically at startup and every 6 hours")
        self.auto.setChecked(host.get("autoUpdates", False))
        self.auto.toggled.connect(self.preference)
        layout.addWidget(self.auto)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.later = QPushButton("Close")
        self.later.clicked.connect(self.hide)
        actions.addStretch()
        actions.addWidget(self.later)
        self.primary = QPushButton()
        self.primary.setObjectName("primary")
        self.primary.clicked.connect(self.act)
        actions.addWidget(self.primary)
        self.state(
            "Check for a newer build",
            "Only newer builds on this channel will be offered.",
            "Check for Updates…",
            self.check,
        )
        if not self.meta:
            self.auto.setEnabled(False)
            self.state(
                "Updates unavailable",
                "Install a packaged build to enable checks.",
                "",
                None,
            )
        self.timer = QTimer(self)
        self.timer.setInterval(6 * 3600 * 1000)
        self.timer.timeout.connect(self.auto_check)
        self.timer.start()
        QTimer.singleShot(1500, self.auto_check)

    def switch_channel(self, name):
        self.channel = name.lower()
        self.host.put("updateChannel", self.channel)
        self.offer = None
        if self.stage:
            self.stage.path.unlink(missing_ok=True)
            self.stage = None
        self.notes.hide()
        self.host.updateAction.setText("Check for Updates")
        self.check()

    def preference(self, enabled):
        self.host.put("autoUpdates", enabled)
        if enabled:
            self.auto_check()

    def auto_check(self):
        if (
            self.auto.isChecked()
            and self.meta
            and not self.busy
            and not self.stage
            and "--smoke" not in sys.argv
        ):
            self.check()

    def open_panel(self):
        self.show()
        self.raise_()
        self.activateWindow()
        if not self.offer and not self.busy and self.meta:
            self.check()

    def state(self, heading, detail, label, action):
        self.title.setText(heading)
        self.detail.setText(detail)
        self.primary.setText(label)
        self.primary.setVisible(bool(label))
        self.action = action
        self.later.setText("Later" if self.offer else "Close")
        self.progress.setVisible(self.busy)
        self.channels.setEnabled(not self.busy)

    def act(self):
        if self.action and not self.busy:
            self.action()

    def work(self, heading, fn, done, retry):
        if self.busy:
            return
        self.busy = True
        self.state(heading, "You can close this dialog and keep measuring.", "", None)
        self.progress.setRange(0, 0)
        self.finish = done
        self.retry = retry
        events = Events()
        events.progress.connect(self.advance)
        events.done.connect(self.complete)
        events.failed.connect(self.failed)
        self.task = Task(fn, events)
        QThreadPool.globalInstance().start(self.task)

    def advance(self, n):
        self.progress.setRange(0, 100)
        self.progress.setValue(n)
        self.detail.setText(f"{n}% downloaded. You choose when to install.")

    def complete(self, value):
        self.busy = False
        try:
            self.finish(value)
        except Exception as exc:
            self.failed(str(exc))

    def failed(self, reason):
        self.busy = False
        self.state("Update failed", reason, "Retry", self.retry)

    def check(self):
        self.work(
            "Checking for updates…",
            lambda _: updates.check(
                self.channel, self.tag, current=self.meta.get("version", "0.0.0")
            ),
            self.checked,
            self.check,
        )

    def checked(self, offer):
        self.offer = offer
        self.host.updateAction.setText(
            "Check for Updates  ●" if offer else "Check for Updates"
        )
        self.notes.setVisible(bool(offer))
        if not offer:
            self.state(
                "You’re up to date",
                "No newer release on this channel.",
                "Check Again",
                self.check,
            )
            return
        self.notes.setPlainText("What’s New\n\n" + offer.notes)
        if updates.TRUSTED_KEY:
            self.state("Update available", offer.tag, "Download Update", self.download)
        else:
            self.state(
                "Update available",
                offer.tag
                + " · Check only. Field has no trusted signing key. Download and install are disabled.",
                "Check Again",
                self.check,
            )

    def download(self):
        self.work(
            "Downloading update…",
            lambda emit: updates.download(self.offer, emit, updates.TRUSTED_KEY),
            self.ready,
            self.download,
        )

    def ready(self, stage):
        self.stage = stage
        self.state(
            "Ready to install",
            "Finish recording before restarting. Restart clears live history.",
            "Install & Restart",
            self.confirm,
        )

    def safe(self):
        if not self.stage or self.stage.offer.channel != self.channel:
            self.detail.setText("Check the current channel before installing.")
            return False
        if (
            self.host.log is not None
            or self.host.timer.isActive()
            or self.host.audio.operation
        ):
            self.detail.setText(
                "End the session log and stop measurement before installing."
            )
            return False
        self.host.settings.sync()
        if self.host.settings.status() != self.host.settings.Status.NoError:
            self.detail.setText(
                "Could not save settings. Fix storage access before restarting."
            )
            return False
        return True

    def confirm(self):
        if not self.safe():
            return
        if (
            QMessageBox.question(
                self,
                "Install and restart?",
                f"Install {self.offer.tag} and restart Field? Unexported live history will be lost.",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return
        self.work(
            "Verifying installer…",
            lambda _: self.stage.verify(updates.TRUSTED_KEY),
            self.install,
            self.download,
        )

    def install(self, digest):
        self.ready(self.stage)
        if not self.safe():
            return
        updates.handoff(self.stage, digest)
        self.hide()
        self.host.close()
