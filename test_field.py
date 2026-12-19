# SPDX-License-Identifier: GPL-3.0-or-later
import os, tempfile, unittest, time
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import numpy as np
from engine import *
import field
from reports import read, Report
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

tmp = tempfile.TemporaryDirectory()
QSettings.setDefaultFormat(QSettings.IniFormat)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tmp.name)
app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(field.STYLE)


def tone(rate=48000, hz=1000, a=0.1):
    return a * np.sin(2 * np.pi * hz * np.arange(rate // 10) / rate)


class Tests(unittest.TestCase):
    def setUp(self):
        QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        ).clear()

    def test_weighting_and_fft(self):
        for rate in (44100, 48000, 96000):
            for hz, a, c in [(100, -19.1, -0.3), (1000, 0, 0), (4000, 1, -0.8)]:
                e = Engine(rate, 120, [[w, "Slow", 1] for w in "ACZ"])
                for j in range(60):
                    e.feed(tone(rate, hz))
                for m, delta in zip(e.meters, [a, c, 0]):
                    self.assertAlmostEqual(m.value, 96.99 + delta, delta=0.5)
                self.assertAlmostEqual(e.centers[e.avg.argmax()] / hz, 1, delta=0.04)
                self.assertAlmostEqual(db(e.avg.sum()), -23.01, delta=0.06)
                self.assertEqual(
                    len(e.spectrogram.frames),
                    1 + (60 * e.n - 16384) // e.spectrogram.hop,
                )
                self.assertAlmostEqual(
                    e.spectrogram.centers[e.spectrogram.frames[-1].argmax()] / hz,
                    1,
                    delta=0.05,
                )

    def test_windows(self):
        for minutes in [15, 60]:
            w = Window(minutes * 60)
            self.assertAlmostEqual(w.push(0.01), -20)
            self.assertAlmostEqual(w.push(0.0001), -22.967, places=3)
            for _ in range(w.capacity - 2):
                w.push(0.0001)
            self.assertEqual(len(w.data), w.capacity)
            self.assertAlmostEqual(w.push(0.0001), -40, places=6)

    def test_response_invalid_clip(self):
        e = Engine(48000, None, [["Z", "Fast", 1], ["Z", "Slow", 1], ["A", "NIOSH", 1]])
        for bad in (
            np.full(4800, np.nan),
            np.full(4800, np.inf),
            np.zeros(4801),
            np.zeros((4800, 2)),
        ):
            with self.assertRaises(ValueError):
                e.feed(bad)
        self.assertEqual(e.ticks, 0)
        e.feed(np.full(4800, 0.1))
        self.assertIsNone(e.meters[-1].value)
        for m, t in zip(e.meters, [0.125, 1]):
            self.assertAlmostEqual(m.value, db(0.01 * (1 - np.exp(-0.1 / t))))
        e.feed(tone(a=1))
        self.assertTrue(e.clipped)
        for lev in [-200, np.nan, 0]:
            with self.assertRaises(ValueError):
                field.calibration(94, lev, False)
        with self.assertRaises(ValueError):
            field.calibration(94, -20, True)

    def test_dose(self):
        e = Engine(48000, 120, [["A", "NIOSH", 1], ["A", "OSHA PEL", 1]])
        e.over = False
        e.level["A", "Slow"] = -30
        for m in e.meters:
            m.update(e)
        self.assertAlmostEqual(e.meters[1].value, 100 / 288000)
        self.assertAlmostEqual(e.meters[0].value, 100 / 288000 * 2 ** (5 / 3))

    def test_device_scope(self):
        class Stream:
            def __init__(self, **args):
                self.args = args

            def start(self):
                pass

            def close(self):
                pass

        devices = [
            dict(
                name=name,
                index=i,
                hostapi=0,
                max_input_channels=2,
                default_samplerate=48000,
            )
            for i, name in enumerate(["Test USB", "Test B"])
        ]
        driver = SimpleNamespace(
            query_devices=lambda: devices,
            query_hostapis=lambda i: dict(name="Mock"),
            InputStream=Stream,
            PortAudioError=OSError,
        )
        with patch.object(field, "sd", driver):
            w = field.Field()
            w.ch.setCurrentIndex(1)
            w.run.click()
            self.assertEqual(w.stream.args["channels"], 2)
            self.assertEqual(w.stream.args["latency"], "low")
            self.assertEqual(w.stream.args["blocksize"], 960)
            w.run.click()

            for _ in range(100):
                if w.run.isEnabled():
                    break
                QTest.qWait(10)
            self.assertTrue(w.run.isEnabled())

            def reject_low(**args):
                if "latency" in args:
                    raise OSError("Host buffer constraint")
                return Stream(**args)

            with patch.object(driver, "InputStream", reject_low):
                w.run.click()
            self.assertNotIn("latency", w.stream.args)
            cb = w.stream.args["callback"]
            for i in range(300):
                cb(
                    np.column_stack([np.zeros(960), tone()[:960]]),
                    960,
                    SimpleNamespace(
                        currentTime=1 + i / 50, inputBufferAdcTime=0.98 + i / 50
                    ),
                    False,
                )
                if i % 5 == 4:
                    w.poll()
            self.assertEqual(w.engine.ticks, 60)
            self.assertIn("UNCALIBRATED", w.badge.text())
            self.assertAlmostEqual(w.engine.meters[0].value, -23.02, delta=0.1)
            with patch.object(
                field, "form", return_value={"Method": "94 dB calibrator"}
            ):
                w.cal.click()
            self.assertAlmostEqual(w.offset, 117.02, delta=0.1)
            w.ch.setCurrentIndex(0)
            self.assertIsNone(w.offset)
            w.device.setCurrentIndex(1)
            w.ch.setCurrentIndex(1)
            self.assertIsNone(w.offset)
            w.device.setCurrentIndex(0)
            w.ch.setCurrentIndex(1)
            w.close()
            w = field.Field()
            self.assertEqual(w.ch.currentIndex(), 1)
            self.assertAlmostEqual(w.offset, 117.02, delta=0.1)
            w.close()

    def test_uncalibrated_report(self):
        path = Path(tmp.name) / "Uncal.field"
        w = field.Field(True)
        w.index = 1
        w.offset = None
        w.newEngine()
        w.begin(str(path), "Uncalibrated", "Lab", "Test", 90)
        start = time.time() + 0.1
        w.consume(start, tone())
        w.consume(start + 0.1, tone(a=1))
        w.consume(start + 0.2, tone())
        w.close()
        meta, rows = read(path)
        self.assertIsNone(meta["limit"])
        self.assertEqual(meta["units"], ["dBFS"] * 3)
        self.assertIn("UNCALIBRATED", meta["cal"])
        self.assertTrue(rows[1][3])
        report = Report(None, path)
        self.assertEqual(len(report.chart.series[0]), 2)
        self.assertTrue(report.chart.series[0][-1][-1])
        report.close()

    def test_legacy_data_and_settings(self):
        w = field.Field(True)
        w.put("traces", [{"name": "A"}])
        w.put("target", [[20, 20000], [3, 3]])
        w.put("mic/" + w.ident, [[20, 20000], [3, 3]])
        with patch.object(
            field,
            "form",
            return_value={
                "Weighting": "C",
                "Response": "Leq",
                "Leq window (minutes)": 2,
                "Level colors": "Off",
            },
        ):
            w.cards[1][1].click()
        self.assertEqual(w.engine.meters[1].window.capacity, 1200)
        self.assertEqual(w.engine.meters[0].mode, "Slow")
        w.count.setCurrentIndex(1)
        w.close()
        w = field.Field(True)
        self.assertEqual(len(w.engine.meters), 2)
        self.assertEqual(w.engine.meters[1].curve, "C")
        self.assertEqual(w.get("traces", [])[-1]["name"], "A")
        self.assertFalse(hasattr(w, "traces"))
        self.assertFalse(hasattr(w, "target"))
        self.assertEqual(w.get("mic/" + w.ident, None), [[20, 20000], [3, 3]])
        self.assertEqual(w.get("target", None), [[20, 20000], [3, 3]])
        w.settings.clear()
        w.close()

    def test_window_divergence(self):
        # Last 15 min loud and previous 45 min quiet, same A-weighted block source.
        meters = [Meter(["A", "Leq", n]) for n in (15, 60)]
        e = SimpleNamespace(power={"A": 1e-4}, offset=120)
        for i in range(36000):
            if i == 27000:
                e.power["A"] = 0.01
            for m in meters:
                m.update(e)
        self.assertAlmostEqual(meters[0].value, 100)
        self.assertAlmostEqual(meters[1].value, 120 + 10 * np.log10(0.002575))
        self.assertEqual([m.window.capacity for m in meters], [9000, 36000])

    def test_report_refresh(self):
        w = field.Field(True)
        path = Path(tmp.name) / "Live.field"
        w.begin(str(path), "Live", "Lab", "Test", 80)
        start = time.time() + 0.1
        w.consume(start, tone())
        r = Report(w, path)
        self.assertTrue(r.follow.isActive())
        w.consume(start + 0.109, tone())
        r.refreshLive()
        self.assertEqual(len(r.chart.rows), 2)
        r.bounds[1].setValue(0.05)
        self.assertFalse(r.follow.isActive())
        r.close()
        w.close()

    def test_overload_restart(self):
        w = field.Field(True)
        start = time.time()
        for i in range(5):
            w.consume(start + 0.1 * i, tone())
        w.consume(start + 0.5, tone(a=1))
        w.consume(start + 0.6, tone())
        self.assertTrue(w.engine.clipped)
        self.assertEqual(len(w.engine.meters[1].window.data), 1)
        self.assertAlmostEqual(w.engine.meters[1].value, 96.99, delta=0.1)
        w.close()

    def test_unstable_calibrator(self):
        w = field.Field(True)
        w.index = 1
        for i in range(50):
            w.engine.feed(tone(a=0.1 if i < 45 else 0.2))
        with patch.object(
            field, "form", return_value={"Method": "94 dB calibrator"}
        ), patch.object(w, "warn") as warn:
            w.cal.click()
            self.assertIn("varies", warn.call_args[0][0])
        w.close()

    def test_session(self):
        path = Path(os.environ.get("FIELD_EVIDENCE", tmp.name))
        logfile = path / "Example.field"
        w = field.Field(True)
        w.show()
        app.processEvents()
        w.begin(str(logfile), "Sound check", "Demo room", "Synthetic source", 86)
        start = time.time() + 0.1
        for i in range(460):
            t = start + i * 0.1
            if i == 80:
                w.log.event(t, "Reference check")
            if i == 100:
                w.gap(t, "Synthetic interruption")
            if 100 <= i < 125:
                continue
            w.consume(t, w.synthetic())
        w.display()
        w.grab().save(str(path / "Field-live.png"))
        for i in range(4):
            w.mode.setCurrentIndex(i)
            app.processEvents()
        w.close()
        meta, rows = read(logfile)
        self.assertEqual(len(rows), 437)
        self.assertIn("SIMULATED", meta["cal"])
        self.assertTrue(rows[-1][2][1])
        self.assertTrue(any(r[4] for r in rows))
        report = Report(None, logfile)
        report.show()
        app.processEvents()
        report.grab().save(str(path / "Field-report.png"))
        for ext in ["csv", "pdf", "png"]:
            out = path / ("Example." + ext)
            report.export(str(out), ext)
            self.assertGreater(out.stat().st_size, 1000)
        csv = (path / "Example.csv").read_text()
        for term in ["LAeq 60 min", "GAP", "Reference check", "SIMULATED"]:
            self.assertIn(term, csv)
        report.bounds[0].setValue(20)
        report.apply()
        self.assertLess(len(report.chart.rows), len(rows))
        report.close()


if __name__ == "__main__":
    unittest.main()
