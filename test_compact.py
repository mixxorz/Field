# SPDX-License-Identifier: GPL-3.0-or-later
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, QTimer, QSize
from PySide6.QtGui import QFontInfo, QFontMetricsF, QImage
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QDialogButtonBox, QScrollArea
import field
from reports import Report, read
from test_field import app, tone


class CompactTests(unittest.TestCase):
    def setUp(self):
        self.settings = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        self.settings.clear()
        self.addCleanup(self.settings.clear)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def open(self):
        w = field.Field(True)
        self.addCleanup(w.close)
        w.resize(960, 540)
        w.show()
        app.processEvents()
        return w

    def bandLink(self, w):
        from PySide6.QtWidgets import QCheckBox

        w.settingsBtn.click()
        app.processEvents()
        return next(
            x
            for x in w.graphPanel.findChildren(QCheckBox)
            if x.text() == "Link plot banding"
        )

    def test_linked_plot_defaults_and_reopen(self):
        w = self.open()
        link = self.bandLink(w)
        self.assertTrue(link.isChecked())
        self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), (-66, -30))
        self.assertEqual(
            (w.band.currentText(), w.ppo.currentText()), ("1/24 oct", "24 pts/oct")
        )
        for index, resolution in enumerate((48, 24, 12, 6, 3, 1)):
            (w.ppo if index % 2 else w.band).setCurrentIndex(index)
            self.assertEqual(
                (w.band.currentIndex(), w.ppo.currentIndex()), (index, index)
            )
            self.assertEqual(
                (w.engine.resolution, w.engine.spectrogram.ppo),
                (resolution, resolution),
            )
        link.click()
        w.close()
        w = self.open()
        link = self.bandLink(w)
        self.assertFalse(link.isChecked())  # equal values need not imply linking
        w.ppo.setCurrentIndex(2)
        self.assertEqual(w.engine.resolution, 1)
        w.close()
        w = self.open()
        link = self.bandLink(w)
        self.assertFalse(link.isChecked())
        self.assertEqual((w.engine.resolution, w.engine.spectrogram.ppo), (1, 12))
        link.click()
        self.assertEqual(w.engine.spectrogram.ppo, 1)
        w.close()
        w = self.open()
        self.assertTrue(self.bandLink(w).isChecked())
        self.assertEqual((w.engine.resolution, w.engine.spectrogram.ppo), (1, 1))

    def test_legacy_unlinked_banding_and_levels(self):
        for band, spec, floor, ceiling in [(1, 0, -90, -20), (3, 4, -85, -26)]:
            self.settings.clear()
            self.settings.setValue("band", str(band))
            self.settings.setValue("specPPO", str(spec))
            self.settings.setValue(
                "plot", '{"Floor":%d,"Ceiling":%d,"History s":30}' % (floor, ceiling)
            )
            w = self.open()
            self.assertFalse(self.bandLink(w).isChecked())
            self.assertIs(w.get("linkBanding", None), False)
            self.assertEqual(
                (w.band.currentIndex(), w.ppo.currentIndex()), (band, spec)
            )
            self.assertEqual(
                (w.opts["Floor"], w.opts["Ceiling"], w.opts["History s"]),
                (floor, ceiling, 30),
            )
            w.close()

    def test_reband_during_paused_recording(self):
        w = self.open()
        w.count.setCurrentIndex(5)
        link = self.bandLink(w)
        w.reset()
        path = Path(self.tmp.name) / "reband.field"
        w.begin(path, "Test", "", "", 0)
        self.addCleanup(lambda: w.log and w.endlog())
        e, log = w.engine, w.log
        for i in range(1, 21):
            w.consume(w.logStart + i / 10, w.synthetic())
        w.display()
        w.seek.setValue(3)
        w.hold.click()
        frozen = w.water.frozen
        self.assertIsNotNone(frozen)
        pending = e.spectrogram.pending
        link.click()
        w.band.setCurrentIndex(3)
        self.assertIs(w.water.frozen, frozen)
        self.assertEqual(w.seek.value(), 3)
        link.click()
        self.assertIsNone(w.water.frozen)
        self.assertEqual(w.seek.value(), 0)
        self.assertIs(e.spectrogram.pending, pending)
        self.assertEqual(e.spectrogram.sequence, 0)
        self.assertEqual(e.spectrogram.ppo, 6)
        self.assertIs(w.engine, e)
        self.assertIs(w.log, log)
        self.assertEqual(e.offset, 120)
        for i in range(21, 31):
            w.consume(w.logStart + i / 10, w.synthetic())
        self.assertIn(e.spectrogram.sequence, (12, 13))
        self.assertEqual(len(e.meters[1].window.data), 30)
        self.assertEqual(len(e.calhistory), 30)
        self.assertEqual(w.opts["History s"], 4)
        w.endlog()
        _, rows = read(path)
        self.assertEqual(len(rows), 30)
        self.assertFalse(any(row[-1] for row in rows))

    def test_fresh_and_saved_rta(self):
        w = self.open()
        self.assertEqual(
            (w.band.currentText(), w.avg.currentText(), w.engine.resolution),
            ("1/24 oct", "Fast", 24),
        )
        w.band.setCurrentText("1/6 oct")
        w.avg.setCurrentText("Slow")
        w.close()
        w = self.open()
        self.assertEqual(
            (w.band.currentText(), w.avg.currentText(), w.engine.resolution),
            ("1/6 oct", "Slow", 6),
        )

    def test_layout_round_trip_with_three_meter_nightly(self):
        for legacy in range(3):
            self.settings.clear()
            self.settings.setValue("count", str(legacy))
            w = self.open()
            self.assertEqual(len(w.engine.meters), legacy + 1)
            w.band.setCurrentText("1/6 oct")
            for n in (4, 5, 6):
                w.count.setCurrentText(f"{n}-up")
                self.assertEqual(w.get("count", 2), legacy)
            w.close()
            nightly = field.combo(["1-up", "2-up", "3-up"], w.get("count", 2))
            self.assertEqual(nightly.currentIndex(), legacy)
            self.settings.setValue("count", "1")  # Nightly selects 2-up.
            w = self.open()
            self.assertEqual(len(w.engine.meters), 6)
            self.assertEqual(w.band.currentText(), "1/6 oct")
            w.count.setCurrentText("3-up")
            self.assertEqual(w.get("count", 2), 2)
            w.close()

    def test_repair_early_six_meter_profile(self):
        self.settings.setValue("count", "5")
        for _ in range(2):
            w = self.open()
            self.assertEqual(w.count.currentText(), "6-up")
            self.assertEqual(w.get("count", 2), 2)
            w.close()

    def test_layouts_and_decimal(self):
        w = self.open()
        self.assertEqual(w.count.currentText(), "3-up")
        for n in range(1, 7):
            w.count.setCurrentIndex(n - 1)
            for mode in [0, 1, 2, 3, 0]:
                w.mode.setCurrentIndex(mode)
                app.processEvents()
                self.assertEqual(
                    w.size(), QSize(960, 540), (n, mode, w.minimumSizeHint())
                )
                frames = [f.geometry() for f, *_ in w.cards if f.isVisible()]
                self.assertEqual(len(frames), n)
                for j, frame in enumerate(frames):
                    self.assertFalse(
                        any(frame.intersects(other) for other in frames[:j])
                    )
                if n == 6:
                    self.assertEqual(len(set(f.y() for f in frames)), 2)
                    self.assertEqual(len(set(f.x() for f in frames)), 3)
        w.timer.stop()
        w.engine.preview.clear()
        number = w.cards[5][3]
        self.assertEqual(QFontInfo(number.digits).family(), "Kode Mono")
        metrics = QFontMetricsF(number.digits)
        self.assertLess(
            max(metrics.horizontalAdvance(c) for c in "0123456789")
            - min(metrics.horizontalAdvance(c) for c in "0123456789"),
            0.1,
        )
        states = []
        for value in (99.9, 100.0, -9.9, -100.0):
            m = w.engine.meters[5]
            w.offset = None if value < 0 else 120
            m.value = m.maximum = value
            w.display()
            app.processEvents()
            self.assertEqual(number.text(), str(value))
            states.append(
                (dict(number.cells())["."], *[c.geometry() for c in w.cards[5]])
            )
            self.assertGreater(number.cells()[0][1], 0)
            self.assertFalse(number.grab().isNull())
        self.assertEqual(states, [states[0]] * 4)
        with patch.object(field.Path, "read_bytes", side_effect=OSError):
            self.assertTrue(field.Reading.loadFont())

    def test_thresholds_and_six_slot_roundtrip(self):
        w = self.open()
        w.count.setCurrentIndex(5)
        w.timer.stop()
        for i, m in enumerate(w.engine.meters):

            def edit():
                dialog = app.activeModalWidget()
                colors = dialog.findChildren(QComboBox)[-1]
                low, high = dialog.findChildren(QDoubleSpinBox)
                ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                results.append((colors.currentText(), low.suffix(), high.suffix()))
                colors.setCurrentIndex(1)
                low.setValue(high.value())
                results.append(ok.isEnabled())
                low.setValue(80 + i)
                high.setValue(90 + i)
                dialog.accept()

            results = []
            QTimer.singleShot(0, edit)
            w.cards[i][1].click()
            self.assertEqual(results, [("Off", " dB SPL", " dB SPL"), False])
            self.assertIs(w.engine.meters[i], m)
            for level, ink in [
                (79, "#dedbd6"),
                (80 + i, "#ffc04d"),
                (90 + i, "#ff5c5c"),
            ]:
                m.value = level
                w.display()
                self.assertEqual(w.cards[i][3].ink, ink)
        w.close()
        w = self.open()
        self.assertEqual(len(w.engine.meters), 6)
        self.assertEqual(len(w.levelColors), 6)
        self.assertEqual(w.levelColors["5/dB SPL"], [85, 95])
        path = Path(self.tmp.name) / "six.field"
        w.begin(path, "Test", "", "", 70)
        self.assertFalse(w.count.isEnabled())
        self.assertFalse(any(card[1].isEnabled() for card in w.cards))
        for tick in range(1, 15):
            w.consume(w.logStart + tick / 10, tone())
        w.display()
        self.assertTrue(all(c[3].ink == "#ff5c5c" for c in w.cards))
        w.resetmax(5)
        self.assertEqual(w.cards[5][2].text(), "Max  —")
        self.assertNotEqual(w.cards[4][2].text(), "Max  —")
        w.endlog()
        w.close()
        meta, rows = read(path)
        self.assertEqual(meta["units"], ["dB SPL"] * 6)
        self.assertEqual(rows[-1][4], list(range(1, 7)))
        self.assertEqual(rows[-1][2], [False, True, True, False, False, False])
        report = Report(None, path)
        self.addCleanup(report.close)
        report.resize(960, 540)
        report.show()
        app.processEvents()
        self.assertEqual(len(report.chart.series), 6)
        self.assertGreater(
            report.findChild(QScrollArea).verticalScrollBar().maximum(), 0
        )
        for ext in ("pdf", "csv", "png"):
            report.export(str(path.with_suffix("." + ext)), ext)
        with path.with_suffix(".csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
            self.assertIn("6 Z · Slow", rows[0][6])
            self.assertTrue(all(rows[1][1:7]))
        self.assertFalse(QImage(str(path.with_suffix(".png"))).isNull())
        self.assertTrue(path.with_suffix(".pdf").read_bytes().startswith(b"%PDF"))

    def test_auto_grid(self):
        from plots import level_ticks

        for high, low in [(0, -1), (-5, -13), (117.02, 37.02), (30, -200)]:
            for height in (60, 135, 260, 720):
                ticks = list(level_ticks(high, low, height))
                self.assertEqual((ticks[0], ticks[-1]), (high, low))
                self.assertGreaterEqual(len(ticks), 3)
                for a, b in zip(ticks, ticks[1:]):
                    self.assertGreaterEqual((a - b) * height / (high - low), 19.99)
            self.assertGreater(len(ticks), 3)
        self.assertEqual(list(level_ticks(0, -80, 240)), list(range(0, -81, -10)))

    def test_legacy_grid_and_independent_rta_ranges(self):
        from plots import rta_range
        from PySide6.QtWidgets import QLabel

        self.settings.setValue("plot", '{"Top dBFS":-5,"Grid dB":6,"Width":5}')
        w = self.open()
        w.timer.stop()
        self.assertEqual(rta_range(w.opts, None), ("dBFS", -5, -53))
        self.assertEqual(rta_range(w.opts, 117.02), ("dB SPL", 112.02, 64.02))
        w.settingsBtn.click()
        panel = w.graphPanel
        self.assertFalse(
            {"Grid dB", "Width"} & {x.text() for x in panel.findChildren(QLabel)}
        )
        top, bottom = panel.findChildren(QDoubleSpinBox)
        self.assertEqual((top.value(), bottom.value()), (115, 67))
        before = w.rta.grab().toImage()
        top.setValue(109.5)
        bottom.setValue(108.5)
        self.assertNotEqual(w.rta.grab().toImage(), before)
        self.assertEqual(bottom.maximum(), 108.5)
        scale = next(
            x for x in panel.findChildren(QComboBox) if x.accessibleName() == "Scale"
        )
        scale.setCurrentText("Digital")
        self.assertEqual((top.value(), bottom.value()), (-5, -53))
        top.setValue(30)
        bottom.setValue(-200)
        bottom.clear()
        self.assertEqual(w.opts["Bottom dBFS"], -200)
        w.close()
        w = self.open()
        self.assertEqual(rta_range(w.opts, w.offset), ("dBFS", 30, -200))
        w.settingsBtn.click()
        next(
            x
            for x in w.graphPanel.findChildren(QComboBox)
            if x.accessibleName() == "Scale"
        ).setCurrentText("Calibrated")
        self.assertEqual(rta_range(w.opts, w.offset), ("dB SPL", 109.5, 108.5))
        self.assertFalse({"Grid dB", "Width"} & w.get("plot", {}).keys())

    def test_graph_live_during_recording(self):
        from PySide6.QtWidgets import QSpinBox, QPushButton

        w = self.open()
        w.begin(Path(self.tmp.name) / "graph.field", "Test", "", "", 90)
        for tick in range(1, 41):
            w.consume(w.logStart + tick / 10, w.synthetic())
        w.display()
        w.hold.click()
        frozen = w.water.frozen
        before = w.water.grab().toImage()
        meters = w.engine.meters
        w.settingsBtn.click()
        panel = w.graphPanel
        controls = {
            x.accessibleName(): x
            for kind in (QSpinBox, QComboBox)
            for x in panel.findChildren(kind)
        }
        history = controls["History duration"]
        history.clear()
        self.assertEqual(w.get("plot", {})["History s"], 4)
        history.setValue(12)
        self.assertNotEqual(before, w.water.grab().toImage())
        before = w.rta.grab().toImage()
        controls["Style"].setCurrentText("Line")
        self.assertNotEqual(before, w.rta.grab().toImage())
        self.assertTrue(panel.isVisible())
        self.assertIs(w.water.frozen, frozen)
        self.assertIs(w.engine.meters, meters)
        self.assertTrue(w.log)
        w.mode.setCurrentIndex(2)
        w.specSettings.click()
        self.assertIs(w.graphPanel, panel)
        self.assertEqual(history.value(), 12)
        panel.findChild(QPushButton).click()
        w.close()
        w = self.open()
        self.assertEqual((w.opts["History s"], w.opts["Style"]), (12, "Line"))

    def test_legacy_counts_and_digital(self):
        w = self.open()
        w.put("slots", [["C", "Slow", 15], ["A", "Fast", 1], ["Z", "Peak", 10]])
        w.put("count", 1)
        w.close()
        w = self.open()
        self.assertEqual(w.count.currentText(), "2-up")
        self.assertEqual(w.specs[0], ["C", "Slow", 15])
        w.index = 1
        w.offset = None
        w.levelColors = {"0/dBFS": [-40, -20], "1/dB SPL": [1, 2]}
        for n in range(1, 4):
            w.count.setCurrentIndex(n - 1)
            w.offset = None
            w.newEngine()
            path = Path(self.tmp.name) / f"legacy{n}.field"
            w.begin(path, "Test", "", "", 70)
            w.consume(w.logStart + 0.1, tone())
            w.display()
            self.assertEqual(w.cards[0][3].ink, "#ffc04d")
            w.endlog()
            report = Report(None, path)
            self.assertEqual(len(report.chart.series), n)
            self.assertIsNone(report.meta["limit"])
            report.close()
