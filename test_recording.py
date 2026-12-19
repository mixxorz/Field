# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QLineEdit, QPushButton, QFileDialog, QMessageBox
import field
from reports import read, Report, finalize, session_title
from test_field import app, tone, wait_input


class RecordingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        settings = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        settings.clear()
        self.addCleanup(settings.clear)
        self.w = w = field.Field(True)
        w.sessionsFolder = lambda: self.root
        w.resize(960, 540)
        w.show()
        self.addCleanup(self.cleanupWindow)
        app.processEvents()

    def cleanupWindow(self):
        if self.w.log:
            self.w.log.automatic = False
        self.w.close()

    def record(self):
        w = self.w
        w.record.click()
        self.assertIsNotNone(w.log)
        self.assertFalse(w.alarmAction.isEnabled())
        w.consume(w.logStart + 0.1, tone())
        return w.log.path

    def test_record_end_reopen(self):
        w = self.w
        w.run.click()
        with patch.object(field.QInputDialog, "getInt", return_value=(80, True)):
            w.alarmAction.trigger()
        source = self.record()
        w.timer.stop()
        meta, rows = read(source)
        self.assertEqual(meta["event"], "")
        self.assertEqual(meta["limit"], 80)
        self.assertTrue(rows[-1][4])
        saved = self.root / "new.field"
        states = []

        def finish():
            d = app.activeModalWidget()
            edits = d.findChildren(QLineEdit)
            states.append((w.log is None, [e.text() for e in edits]))
            edits[0].setText("  Festival  ")
            edits[1].setText("  ")
            next(
                b for b in d.findChildren(QPushButton) if b.text() == "Save as…"
            ).click()

        QTimer.singleShot(0, finish)
        with patch.object(
            QFileDialog, "getSaveFileName", return_value=(str(saved), "")
        ):
            w.record.click()
        self.assertEqual(states, [(True, ["", "", ""])])
        self.assertTrue(w.alarmAction.isEnabled())
        self.assertFalse(source.exists())
        meta, finalrows = read(saved)
        self.assertEqual(rows, finalrows)
        self.assertEqual(meta["limit"], 80)
        self.assertEqual(session_title(meta), "Festival")
        self.assertEqual(meta["event"], "Festival")
        with patch.object(
            QFileDialog, "getOpenFileName", return_value=(str(saved), "")
        ), patch.object(Report, "exec", autospec=True) as opened:
            w.reportAction.trigger()
            opened.assert_called_once()
        report = Report(None, saved)
        report.export(str(saved.with_suffix(".csv")), "csv")
        self.assertIn("Festival", saved.with_suffix(".csv").read_text())
        report.close()

    def test_collision_and_blank(self):
        w = self.w
        with patch.object(field.time, "strftime", return_value="Field-stamp"):
            first = self.record()

            def save():
                d = app.activeModalWidget()
                next(
                    b for b in d.findChildren(QPushButton) if b.text() == "Save"
                ).click()

            QTimer.singleShot(0, save)
            w.record.click()
            second = self.record()
        self.assertNotEqual(first, second)
        self.assertEqual(session_title(read(first)[0]), "Session report")
        QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
        w.record.click()
        original = second.read_bytes()
        with self.assertRaises(FileExistsError):
            finalize(second, first, "Name", "", "")
        with patch("reports.os.fsync", side_effect=OSError), self.assertRaises(OSError):
            finalize(second, second, "Name", "", "")
        self.assertEqual(second.read_bytes(), original)
        self.assertEqual(
            session_title({"event": " Sound check  ", "venue": " ", "operator": ""}),
            "Sound check",
        )

    def test_close_during_recording(self):
        w = self.w
        source = self.record()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            w.closeAction.trigger()
        self.assertTrue(w.isVisible())
        self.assertTrue(w.log)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            QTimer.singleShot(0, lambda: app.activeModalWidget().close())
            w.closeAction.trigger()
        wait_input(w)
        self.assertFalse(w.isVisible())
        self.assertIsNone(w.log)
        self.assertTrue(read(source)[1])
