# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QCheckBox, QComboBox
from PySide6.QtGui import QColor

import field
from engine import Engine, db
from test_field import app, tone, wait_input


class RtaTests(unittest.TestCase):
    def test_power_step(self):
        for rate in (44100, 48000, 96000):
            for mode, tau in (("Fast", 0.125), ("Slow", 1), ("None", 0)):
                engine = Engine(rate, None, [])
                engine.update_rta(np.array([0.0, 1.0]), rate // 50, mode)
                elapsed = 0
                for hop in [rate // 50] * 5 + [rate // 10] * 9:
                    engine.update_rta(np.array([1.0, 0.0]), hop, mode)
                    elapsed += hop
                    decay = np.exp(-elapsed / (rate * tau)) if tau else 0
                    np.testing.assert_allclose(engine.avg, [1 - decay, decay])
                self.assertIsNone(engine.peaks)

    def test_independent_expiration_and_decay(self):
        e = Engine(48000, None, [])
        e.set_peak_hold(0.5)

        def push(seconds, a, b):
            e.update_rta(np.array([a, b], dtype=float), round(seconds * e.rate), "Slow")

        push(0.02, 1, 0.01)
        push(0.2, 0.01, 1)
        self.assertLess(e.avg[1], e.peaks[1])  # pre-average
        push(0.3, 0.01, 0.01)
        np.testing.assert_array_equal(e.peaks, [1, 1])
        push(0.15, 0.01, 0.01)
        np.testing.assert_allclose(db(e.peaks), [-3, 0])
        push(0.1, 0.01, 0.01)
        np.testing.assert_allclose(db(e.peaks), [-5, -1])
        push(0.1, 1, 0.01)
        push(0.5, 0.01, 0.01)
        np.testing.assert_allclose(db(e.peaks), [0, -13])
        push(1.1, 0.01, 0.01)
        np.testing.assert_array_equal(e.peaks, [0.01, 0.01])
        e.bands(3)
        self.assertIsNone(e.peaks)
        push(0.1, 1, 1)
        e.set_peak_hold(0)
        push(0.1, 1, 1)
        self.assertIsNone(e.peaks)

    def test_no_extra_fft_or_meter_changes(self):
        def run(seconds):
            e = Engine(
                48000, 117, [["A", "Slow", 15], ["C", "Fast", 15], ["Z", "Leq", 15]]
            )
            e.set_peak_hold(seconds)
            with patch.object(np.fft, "rfft", wraps=np.fft.rfft) as fft:
                for amplitude in [0.1] * 6 + [0.001] * 6:
                    e.feed(tone(a=amplitude))
                return e, fft.call_count

        a, off = run(0)
        b, on = run(2)
        self.assertEqual(off, on)
        self.assertGreater(off, 0)
        np.testing.assert_array_equal(a.avg, b.avg)
        self.assertEqual([m.value for m in a.meters], [m.value for m in b.meters])
        self.assertEqual(a.spectrogram.sequence, b.spectrogram.sequence)
        self.assertGreater(b.peaks.max(), b.avg.max())

    def test_live_settings_and_reset(self):
        prefs = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        prefs.clear()
        self.addCleanup(prefs.clear)

        def start():
            w = field.Field(True)
            self.addCleanup(w.close)
            w.resize(960, 540)
            w.show()
            wait_input(w)
            w.count.setCurrentIndex(5)
            w.settingsBtn.click()
            app.processEvents()
            w.timer.stop()
            controls = {
                x.accessibleName(): x for x in w.graphPanel.findChildren(QComboBox)
            }
            return w, controls

        w, c = start()
        hold = c["RTA peak hold duration"]
        enabled = w.graphPanel.findChild(QCheckBox)
        self.assertFalse(enabled.isChecked())
        self.assertFalse(hold.isEnabled())
        self.assertEqual(hold.currentText(), "1 s")
        self.assertEqual(w.engine.hold_samples, 0)
        enabled.click()
        self.assertTrue(hold.isEnabled())
        self.assertEqual(w.engine.hold_samples, 48000)
        self.assertEqual(w.avg.currentText(), "Fast")
        hold.setCurrentText("2 s")
        self.assertEqual(w.engine.hold_samples, 96000)
        for _ in range(20):
            w.engine.feed(w.synthetic())
        self.assertTrue(w.graphPanel.isVisible())
        self.assertEqual(w.width(), 960)
        for mode, style in [("Digital", "Line"), ("Calibrated", "Bars")]:
            c["Scale"].setCurrentText(mode)
            c["Style"].setCurrentText(style)
            image = w.rta.grab().toImage()
            color = QColor("#95dbef")
            self.assertTrue(
                any(
                    image.pixelColor(x, y) == color
                    for x in range(0, image.width(), 3)
                    for y in range(image.height())
                )
            )
        w.band.setCurrentIndex(3)
        self.assertIsNone(w.engine.peaks)
        w.engine.feed(tone())
        self.assertEqual(w.engine.peaks.shape, w.engine.centers.shape)
        hold.setCurrentText("5 s")
        self.assertIsNone(w.engine.peaks)
        w.engine.feed(tone())
        w.stop()
        self.assertIsNone(w.engine.peaks)
        w.close()
        w, c = start()
        self.assertEqual(c["RTA peak hold duration"].currentText(), "5 s")
        self.assertEqual(w.engine.hold_samples, 240000)
        self.assertIsNone(w.engine.peaks)
        w.graphPanel.findChild(QCheckBox).click()
        self.assertEqual(w.engine.hold_samples, 0)
        w.close()
        w, c = start()
        self.assertEqual(c["RTA peak hold duration"].currentText(), "5 s")
        self.assertEqual(w.engine.hold_samples, 0)
        w.graphPanel.findChild(QCheckBox).click()
        self.assertEqual(w.engine.hold_samples, 240000)
        w.close()
        prefs.remove("rtaPeakDuration")
        prefs.setValue("rtaPeakHold", "0.5")
        w, c = start()
        self.assertTrue(w.graphPanel.findChild(QCheckBox).isChecked())
        self.assertEqual(c["RTA peak hold duration"].currentText(), "0.5 s")
        self.assertEqual(w.engine.hold_samples, 24000)
