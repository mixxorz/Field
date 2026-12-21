# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive the real Qt popup while one native operation is held."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest

import field
from test_field import tone, wait_input


class Driver:
    PortAudioError = OSError
    _initialized = True

    def __init__(self):
        self.calls = []
        self.threads = set()
        self.streams = []
        self.hold(None)

    def hold(self, stage):
        self.stage = stage
        self.entered = threading.Event()
        self.release = threading.Event()
        self.timeout = False

    def call(self, stage):
        self.threads.add(threading.get_ident())
        self.calls.append(stage)
        if stage == self.stage:
            self.entered.set()
            self.timeout = not self.release.wait(5)

    def _terminate(self):
        self.call("terminate")

    def _initialize(self):
        self.call("initialize")

    def query_devices(self):
        self.call("scan")
        return [
            dict(
                name="USB",
                index=0,
                hostapi=0,
                max_input_channels=2,
                default_samplerate=48000,
            )
        ]

    def query_hostapis(self, _):
        self.call("host")
        return dict(name="Test")

    def check_input_settings(self, **args):
        self.call("validate")

    def InputStream(self, **args):
        self.call("open")
        stream = SimpleNamespace(
            args=args,
            start=lambda: self.call("start"),
            abort=lambda: self.call("abort"),
            close=lambda: self.call("close"),
        )
        self.streams.append(stream)
        return stream


def send(stream):
    data = np.column_stack((np.zeros(960), tone()[:960]))
    stream.args["callback"](
        data, 960, SimpleNamespace(currentTime=1, inputBufferAdcTime=0.98), False
    )


class InputSwitch(unittest.TestCase):
    def setUp(self):
        prefs = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        prefs.clear()
        self.addCleanup(prefs.clear)
        self.driver = Driver()
        self.w = field.Field(driver=self.driver)
        self.w.resize(960, 540)
        self.w.show()
        self.addCleanup(self.cleanup)
        wait_input(self.w)
        self.w.ch.setCurrentIndex(1)

    def cleanup(self):
        self.driver.release.set()
        if self.w.log:
            self.w.log.automatic = False
        self.w.close()
        wait_input(self.w)
        self.assertFalse(self.w.isVisible())
        self.assertEqual(len(self.driver.threads), 1)
        self.assertNotIn(threading.get_ident(), self.driver.threads)
        self.assertFalse(self.driver.timeout)

    def pick(self, i):
        box = self.w.device
        box.showPopup()
        view = box.view()
        index = box.model().index(i, 0)
        view.scrollTo(index)
        QTest.mouseClick(
            view.viewport(), Qt.LeftButton, pos=view.visualRect(index).center()
        )
        self.assertEqual(box.currentIndex(), i)

    def demo(self):
        self.pick(1)
        w = self.w
        self.assertIsNone(w.audio.packets)
        self.assertFalse(w.timer.isActive())
        self.assertIn("SIMULATED", w.badge.text())
        w.run.click()
        for _ in range(100):
            if w.engine.ticks:
                break
            QTest.qWait(10)
        self.assertTrue(w.engine.ticks)
        self.assertEqual(w.status.text(), "DEMO")
        self.assertFalse(self.driver.timeout)

    def test_open_range_panel_tracks_input_and_calibration(self):
        from PySide6.QtWidgets import QDoubleSpinBox

        w = self.w
        w.settingsBtn.click()
        top, bottom = w.graphPanel.findChildren(QDoubleSpinBox)

        def check(unit, high, low):
            self.assertTrue(w.graphPanel.isVisible())
            self.assertEqual(
                (top.accessibleName(), bottom.accessibleName()),
                ("Top " + unit, "Bottom " + unit),
            )
            self.assertEqual((top.value(), bottom.value()), (high, low))
            self.assertEqual(
                field.rta_range(w.opts, w.engine.offset), (unit, high, low)
            )

        check("dBFS", 0, -80)
        bottom.setValue(-105)
        with patch.object(field, "form", return_value={"Method": "Manual offset"}):
            w.cal.click()
        check("dB SPL", 120, 40)
        top.setValue(114)
        bottom.setValue(25)
        w.ch.setCurrentIndex(0)
        check("dBFS", 0, -105)
        w.ch.setCurrentIndex(1)
        check("dB SPL", 114, 25)
        self.assertEqual(w.offset, 120)
        with patch.object(field, "form", return_value={"Method": "Clear calibration"}):
            w.cal.click()
        check("dBFS", 0, -105)
        self.pick(1)
        check("dB SPL", 114, 25)
        self.pick(0)
        check("dBFS", 0, -105)

    def test_peak_hold_clears_on_input_and_gap(self):
        from PySide6.QtWidgets import QCheckBox, QComboBox

        w = self.w
        w.settingsBtn.click()
        hold = next(
            x
            for x in w.graphPanel.findChildren(QComboBox)
            if x.accessibleName() == "RTA peak hold duration"
        )
        w.graphPanel.findChild(QCheckBox).click()
        hold.setCurrentText("3 s")
        for switch in (
            lambda: w.ch.setCurrentIndex(0),
            lambda: self.pick(1),
            lambda: w.gap(1, "Test discontinuity"),
        ):
            for _ in range(5):
                w.engine.feed(tone())
            self.assertIsNotNone(w.engine.peaks)
            switch()
            self.assertIsNone(w.engine.peaks)
            self.assertEqual(w.engine.hold_samples, 3 * w.rate)

    def test_repeated_close_and_late_callbacks(self):
        w, d = self.w, self.driver
        self.pick(1)
        self.pick(0)
        self.assertFalse(d.streams)
        retired = None
        for _ in range(3):
            d.hold("close")
            w.run.click()
            wait_input(w)
            self.assertEqual(w.status.text(), "Opening input…")
            if retired:
                send(retired)
                self.assertTrue(w.pending.empty())
            retired = d.streams[-1]
            self.assertEqual(retired.args["channels"], 2)
            send(retired)
            w.poll()
            self.assertEqual(w.status.text(), "LIVE")
            self.demo()
            self.assertTrue(d.entered.is_set())
            self.assertEqual(d.calls[-2:], ["abort", "close"])
            send(retired)
            self.assertTrue(w.pending.empty())
            self.pick(0)
            self.assertFalse(w.run.isEnabled())
            self.assertFalse(w.refresh.isEnabled())
            self.assertFalse(w.record.isEnabled())
            self.assertIn("UNCALIBRATED", w.badge.text())
            self.assertEqual(w.ch.currentIndex(), 1)
            d.release.set()
            wait_input(w)
            self.assertTrue(w.run.isEnabled())
            self.assertFalse(w.timer.isActive())

    def test_cancel_at_each_stage(self):
        w, d = self.w, self.driver
        for stage in ("validate", "open", "start"):
            d.hold(stage)
            d.calls.clear()
            w.record.click()
            self.assertTrue(d.entered.wait(1))
            self.assertEqual(w.status.text(), "Opening input…")
            self.assertFalse(w.record.isEnabled())
            self.pick(1)
            self.pick(0)
            self.demo()
            engine = w.engine
            d.release.set()
            wait_input(w)
            self.assertIs(w.engine, engine)
            self.assertIsNone(w.log)
            self.assertEqual(w.status.text(), "DEMO")
            if stage == "validate":
                self.assertNotIn("open", d.calls)
            else:
                self.assertEqual(d.calls[-2:], ["abort", "close"])
                send(d.streams[-1])
                self.assertTrue(w.pending.empty())
            self.assertEqual("start" in d.calls, stage == "start")
            self.pick(0)
            self.assertFalse(w.timer.isActive())

    def test_refresh_and_exit(self):
        w, d = self.w, self.driver
        w.run.click()
        wait_input(w)
        d.hold("scan")
        w.refresh.click()
        self.assertTrue(d.entered.wait(1))
        self.assertEqual(
            d.calls[-5:], ["abort", "close", "terminate", "initialize", "scan"]
        )
        self.assertEqual(w.status.text(), "Refreshing devices…")
        w.audio.since -= 3
        # Cocoa may defer timer delivery while the window is first shown.
        for _ in range(100):
            if w.status.text() == "Waiting for driver…":
                break
            QTest.qWait(10)
        self.assertEqual(w.status.text(), "Waiting for driver…")
        self.assertLessEqual(w.width(), 960)
        self.demo()
        engine = w.engine
        d.release.set()
        wait_input(w)
        self.assertIs(w.engine, engine)
        self.assertIsNone(w.index)
        self.pick(0)
        d.hold("abort")
        w.run.click()
        wait_input(w)
        w.close()
        self.assertTrue(w.isVisible())
        self.assertTrue(d.entered.wait(1))
        d.release.set()
        wait_input(w)
        self.assertFalse(w.isVisible())

    def test_clip_and_input_gap_preserve_session_timeline(self):
        from spectrogram import Spectrogram

        w = self.w
        w.run.click()
        wait_input(w)
        stream = self.driver.streams[-1]
        cb = stream.args["callback"]
        spec = w.engine.spectrogram
        reference = Spectrogram(w.rate, spec.ppo)

        def send_blocks(count, clip=False):
            for _ in range(count):
                block = tone()
                if clip:
                    block[100] = 1
                reference.feed(block)
                for x in np.split(block, 5):
                    now = 10 + w.pending.sequence / 50
                    cb(
                        np.column_stack((np.zeros_like(x), x)),
                        len(x),
                        SimpleNamespace(currentTime=now, inputBufferAdcTime=now - 0.02),
                        False,
                    )
                w.poll()

        send_blocks(30)
        send_blocks(1, clip=True)
        self.assertEqual(w.clock.text(), "00:00:03")
        self.assertTrue(w.overload.isVisible())
        send_blocks(1)
        self.assertEqual(w.clock.text(), "00:00:03")
        self.assertIs(w.engine.spectrogram, spec)
        self.assertTrue(w.engine.clipped)
        self.assertEqual(w.engine.ticks, 1)
        self.assertEqual(len(w.engine.calhistory), 1)
        self.assertEqual(len(w.engine.meters[1].window.data), 1)
        w.seek.setValue(5)
        w.hold.click()
        paused = w.water.frozen
        self.assertIsNotNone(paused)
        send_blocks(2, clip=True)
        send_blocks(6)
        self.assertIs(w.water.frozen, paused)
        self.assertEqual(w.clock.text(), "00:00:04")
        np.testing.assert_array_equal(spec.frames, reference.frames)
        np.testing.assert_array_equal(spec.pending, reference.pending)
        w.overload.click()
        self.assertFalse(w.engine.clipped)
        self.assertEqual(w.clock.text(), "00:00:04")

        # The first good packet is already queued when the overflow is read.
        cb(
            np.zeros((960, 2)),
            960,
            SimpleNamespace(currentTime=14, inputBufferAdcTime=13.98),
            True,
        )
        send_blocks(1)
        self.assertEqual(w.status.text(), "LIVE")
        self.assertIn("Input gap", w.footer.text())
        self.assertEqual(w.clock.text(), "00:00:04")
        self.assertIs(w.water.frozen, paused)
        self.assertEqual(w.engine.ticks, 1)
        self.assertTrue(np.isnan(spec.frames[-1]).all())
        self.assertIs(w.engine.spectrogram, spec)
        w.latest()
        send_blocks(5)
        self.assertTrue(np.isfinite(spec.frames[-1]).all())
        self.assertTrue(np.isfinite(spec.frames[0]).all())
        self.assertEqual(self.driver.streams, [stream])
        self.assertTrue(w.isVisible())
        w.resetBtn.click()
        self.assertNotIn("Input gap", w.footer.text())
        self.assertEqual(w.clock.text(), "00:00:00")
        self.assertFalse(w.engine.spectrogram.frames)

    def test_backlog_then_dropped_packets_and_restart(self):
        from PySide6.QtCore import QPointF
        from reports import read

        w = self.w
        w.run.click()
        wait_input(w)
        cb = self.driver.streams[-1].args["callback"]
        data = np.column_stack((np.zeros(960), tone()[:960]))

        def queue(count):
            for _ in range(count):
                now = 10 + w.pending.sequence / 50
                cb(
                    data,
                    960,
                    SimpleNamespace(currentTime=now, inputBufferAdcTime=now - 0.02),
                    False,
                )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stall.field"
            w.begin(path, "", "", "", 0)
            spec = w.engine.spectrogram
            queue(100)  # Two seconds buffered, nothing lost.
            w.poll()
            self.assertEqual(w.engine.ticks, 20)
            self.assertEqual(w.elapsedSamples, 2 * w.rate)
            queue(210)  # UI blocked beyond 160-packet capacity. Lose 1 s.
            w.poll()
            self.assertEqual(w.engine.ticks, 52)
            self.assertEqual(w.pending.dropped, 310)
            queue(40)
            w.poll()
            self.assertEqual(w.elapsedSamples, 7 * w.rate)
            self.assertTrue(w.clock.text().endswith("00:00:07"))
            self.assertEqual(w.engine.ticks, 8)
            self.assertEqual(len(w.engine.calhistory), 8)
            self.assertIs(w.engine.spectrogram, spec)
            w.endlog()
            rows = read(path)[1]
            self.assertEqual(
                [r[5] for r in rows if r[5]], ["GAP · Input discontinuity"]
            )
            self.assertEqual(sum(bool(r[1]) for r in rows), 60)

        # The FFT window must lie entirely on one side of the missing second.
        frames = np.asarray(spec.frames)
        starts = np.arange(len(frames)) * spec.hop
        missing = (starts < 62 * w.engine.n) & (starts + 16384 > 52 * w.engine.n)
        np.testing.assert_array_equal(np.isnan(frames).all(axis=1), missing)
        self.assertEqual(len(frames), 1 + (7 * w.rate - 16384) // spec.hop)
        w.resize(1320, 900)
        w.water.grab()
        a = w.water.region()
        for age, blank in [(0.1, False), (1.2, True), (2.5, False)]:
            pos = QPointF(a.center().x(), a.bottom() - age * a.height() / 4)
            self.assertEqual(w.water.sample(pos) is None, blank)
            y = int((1 - age / 4) * len(w.water.rgb))
            self.assertEqual(bool(np.all(w.water.rgb[y] == 0xFF343438)), blank)
        # A stalled callback can also report extra time without a sequence skip.
        w.pending.arrived -= 0.6
        queue(6)
        w.poll()
        self.assertGreaterEqual(w.elapsedSamples, round(7.7 * w.rate))
        self.assertEqual(w.engine.ticks, 1)
        self.assertTrue(np.isnan(spec.frames[-1]).all())
        w.run.click()
        wait_input(w)
        w.run.click()
        wait_input(w)
        self.assertEqual(w.clock.text(), "00:00:00")
        self.assertFalse(w.engine.spectrogram.frames)
        self.assertIsNot(w.engine.spectrogram, spec)

    def test_calibration_uses_samples_and_rejects_gaps(self):
        w = self.w
        w.run.click()
        wait_input(w)
        cb = self.driver.streams[-1].args["callback"]
        data = np.column_stack((np.zeros(960), tone()[:960]))

        def feed(first, count):
            for i in range(first, first + count):
                now = 10 + i / 50
                # Coarsely quantized/zero/foreign/backstepping ADC timestamps.
                adc = (0, 0.001, now - 0.02, now - 0.04, now - 0.061)[i % 5]
                cb(
                    data,
                    960,
                    SimpleNamespace(currentTime=now, inputBufferAdcTime=adc),
                    False,
                )
                if i % 5 == 4:
                    w.poll()

        with patch.object(
            field, "form", return_value={"Method": "94 dB calibrator"}
        ), patch.object(w, "warn") as warning:
            feed(0, 260)
            self.assertEqual(w.engine.ticks, 52)
            cb(
                data,
                960,
                SimpleNamespace(currentTime=15.2, inputBufferAdcTime=15.18),
                True,
            )
            w.cal.click()
            self.assertIsNone(w.offset)
            self.assertEqual(w.engine.ticks, 0)
            feed(261, 255)
            self.assertTrue(w.timer.isActive())
            send(self.driver.streams[-1])
            send(self.driver.streams[-1])
            w.cal.click()
            self.assertIsNone(w.offset)
            self.assertTrue(w.timer.isActive())
            self.assertEqual(w.engine.ticks, 0)
            feed(0, 300)
            w.cal.click()
            self.assertAlmostEqual(w.offset, 117.02, delta=0.1)

    def test_history_edit_with_and_without_calibration(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QSpinBox, QApplication

        w = self.w
        w.run.click()
        wait_input(w)
        cb = self.driver.streams[-1].args["callback"]
        samples = np.column_stack((np.zeros(960), tone()[:960]))
        w.settingsBtn.click()
        spin = next(
            x
            for x in w.graphPanel.findChildren(QSpinBox)
            if x.accessibleName() == "History duration"
        )
        original = w.engine, w.pending, w.engine.spectrogram
        warnings = []
        w.warn = lambda msg: warnings.append(str(msg))

        def change(seconds):
            for i in range(10):
                current = 10 + w.expected * 0.02 + i * 0.02
                # Fresh packets on either side of an equal or slightly regressing stamp.
                adc = current - 0.02 - (0.021 if i == 3 else 0.02 if i == 7 else 0)
                cb(
                    samples,
                    960,
                    SimpleNamespace(currentTime=current, inputBufferAdcTime=adc),
                    False,
                )
            spin.setValue(seconds)
            w.poll()

        change(20)

        def inDialog():
            dialog = QApplication.activeModalWidget()
            change(35)
            dialog.reject()

        QTimer.singleShot(20, inDialog)
        w.cal.click()
        self.assertEqual(warnings, [])
        self.assertEqual(w.opts["History s"], 35)
        self.assertEqual(original, (w.engine, w.pending, w.engine.spectrogram))
        self.assertEqual(w.engine.ticks, 4)
        self.assertEqual(len(w.engine.calhistory), 4)
        self.assertEqual(w.status.text(), "LIVE")
        self.assertEqual(len(self.driver.streams), 1)
        self.assertNotIn("abort", self.driver.calls)
        with tempfile.TemporaryDirectory() as tmp:
            w.begin(Path(tmp) / "history.field", "", "", "", 0)
            log = w.log
            change(60)
            self.assertIs(w.log, log)
            self.assertEqual(w.engine.ticks, 6)
            w.endlog()

    def test_record_after_open(self):
        w, d = self.w, self.driver
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            w, "sessionsFolder", return_value=Path(tmp)
        ), patch.object(w, "finishSession"):
            w.put(w.calkey, 110.0)
            d.hold("start")
            w.record.click()
            self.assertTrue(d.entered.wait(1))
            self.assertIsNone(w.log)
            d.release.set()
            wait_input(w)
            self.assertIsNotNone(w.log)
            self.assertFalse(w.device.isEnabled())
            self.assertEqual(w.offset, 110.0)
            send(d.streams[-1])
            w.poll()
            self.assertEqual(w.status.text(), "LIVE")
            w.record.click()
            self.assertTrue(w.device.isEnabled())

    def test_failed_start_releases_stream_before_retry(self):
        w, d = self.w, self.driver
        original = d.call

        def fail(stage):
            original(stage)
            if stage == "start":
                raise OSError("Input unavailable")

        with patch.object(d, "call", fail), patch.object(w, "warn") as warning:
            w.record.click()
            wait_input(w)
            self.assertIn("Input unavailable", str(warning.call_args))
        self.assertIsNone(w.log)
        self.assertFalse(w.timer.isActive())
        self.assertEqual(d.calls[-2:], ["abort", "close"])
        w.run.click()
        wait_input(w)
        self.assertTrue(w.timer.isActive())
        self.assertIsNone(w.log)
        self.assertEqual(w.status.text(), "Opening input…")
        send(d.streams[-1])
        w.poll()
        self.assertEqual(w.status.text(), "LIVE")


class AsioInput(unittest.TestCase):
    def test_asio_discovery_clock_and_refresh(self):
        driver = Driver()
        driver.query_hostapis = lambda i=None: (
            [{"name": "ASIO"}] if i is None else {"name": "ASIO"}
        )
        devices = []
        driver.query_devices = lambda: devices
        with patch(
            "audio_input.asio_registration_hint",
            return_value="Only 32-bit ASIO registered",
        ):
            w = field.Field(driver=driver, asio=True)
            self.addCleanup(w.close)
            w.resize(960, 540)
            w.show()
            wait_input(w)
            self.assertEqual(w.status.text(), "No ASIO inputs")
            self.assertEqual(w.device.itemText(1), "Only 32-bit ASIO registered")
            self.assertFalse(w.device.model().item(1).isEnabled())
            w.run.click()
            self.assertEqual(w.status.text(), "DEMO")
            w.run.click()
            self.assertEqual(w.status.text(), "No ASIO inputs")
            for i, rate in enumerate((0, -1, float("nan"), float("inf"), 22050)):
                devices.append(
                    dict(
                        name=f"Bad {i}",
                        index=i,
                        hostapi=0,
                        max_input_channels=44,
                        default_samplerate=rate,
                    )
                )
            w.refresh.click()
            wait_input(w)
            self.assertEqual(w.status.text(), "No ASIO inputs")
            self.assertIn("Clock unavailable", w.device.itemText(1))
            self.assertIn("22050 Hz", w.device.itemText(5))
            devices.append(
                dict(
                    name="Fixture",
                    index=9,
                    hostapi=0,
                    max_input_channels=44,
                    default_samplerate=96000,
                )
            )
            w.refresh.click()
            wait_input(w)
            self.assertEqual(w.status.text(), "STOPPED")
            w.device.setCurrentIndex(0)
            self.assertEqual(w.index, 9)
            self.assertEqual(w.ch.count(), 44)
            self.assertEqual(w.rate, 96000)
            self.assertFalse(driver.streams)
            devices[-1]["index"] = 10
            w.refresh.click()
            wait_input(w)
            self.assertEqual(w.index, 10)
            self.assertFalse(driver.streams)

    def test_no_asio_host_and_worker_cleanup(self):
        driver = Driver()
        driver.query_hostapis = lambda: [{"name": "MME"}]
        driver.hold("terminate")
        audio = field.AudioInput(driver, asio=True)
        audio.scan(False)
        with self.assertRaisesRegex(RuntimeError, "ASIO host unavailable"):
            audio._future.result(timeout=3)
        audio.dispose()
        try:
            self.assertTrue(driver.entered.wait(3))
            self.assertNotIn(threading.get_ident(), driver.threads)
        finally:
            driver.release.set()

    def test_physical_channel_44_through_mono_callback(self):
        import reports
        import sounddevice

        driver = Driver()
        driver.query_hostapis = lambda index=None: (
            [{"name": "MME"}, {"name": "ASIO"}]
            if index is None
            else {"name": ("MME", "ASIO")[index]}
        )
        driver.query_devices = lambda: [
            dict(
                name="Fixture",
                index=i,
                hostapi=i,
                max_input_channels=n,
                default_samplerate=48000,
            )
            for i, n in enumerate((8, 128))
        ]
        driver.AsioSettings = sounddevice.AsioSettings
        prefs = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        prefs.clear()
        self.addCleanup(prefs.clear)
        prefs.setValue("device", '"MME / Fixture"')
        w = field.Field(driver=driver, asio=True)
        w.show()
        self.addCleanup(w.close)
        wait_input(w)
        self.assertEqual(w.device.count(), 2)  # ASIO and demo
        self.assertEqual(w.device.currentText(), "ASIO / Fixture")
        self.assertEqual(w.ch.count(), 128)
        w.ch.setCurrentIndex(43)
        self.assertEqual(w.ch.currentText(), "Ch 44")
        self.assertEqual(w.get("device", ""), "MME / Fixture")
        self.assertFalse(driver.streams)
        with tempfile.TemporaryDirectory() as folder:
            w.sessionsFolder = lambda: Path(folder)
            w.finishSession = lambda path: None
            w.record.click()
            wait_input(w)
            path = w.log.path
            args = driver.streams[0].args
            self.assertEqual((args["device"], args["channels"]), (1, 1))
            self.assertEqual(args["extra_settings"]._streaminfo.channelSelectors[0], 43)
            data = tone()[:960, None].astype("float32")
            for i in range(300):
                args["callback"](
                    data,
                    960,
                    SimpleNamespace(
                        currentTime=1.02 + i / 50, inputBufferAdcTime=1 + i / 50
                    ),
                    False,
                )
                if i % 5 == 4:
                    w.poll()
            self.assertEqual(w.status.text(), "LIVE")
            w.record.click()
            meta, rows = reports.read(path)
            self.assertEqual(
                (meta["device"], meta["channel"]),
                ("ASIO / Fixture / Ch 44 / 48000 Hz", 44),
            )
            self.assertAlmostEqual(rows[-1][1][0], -23.01, delta=0.12)
            w.stop()
            wait_input(w)


def stalled_asio(pipe):
    import time

    time.sleep(20)


def fixture_asio(pipe):
    # No ASIO registration. Exercise the real subprocess boundary and stream.
    import time

    pipe.send(([("ASIO / SoundGrid fixture", (8, 128, 48000))], []))
    while True:
        request = pipe.recv()
        if request is None:
            return
        assert request == (8, 128, 43, 48000, 960), request
        pipe.send("started")
        wave = tone()[:960].astype("float32")
        start = time.time()
        n = 0
        while not pipe.poll(0.02):
            n += 1
            pipe.send((time.monotonic(), (start + n / 50, wave, False, n)))
        assert pipe.recv() == "stop"
        pipe.send("stopped")


class CombinedInputs(unittest.TestCase):
    def open(self, target, timeout=10):
        from asio_host import AsioHost

        prefs = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        prefs.clear()
        self.addCleanup(prefs.clear)
        prefs.setValue("asioDevice", '"ASIO / SoundGrid fixture"')
        self.driver = Driver()
        self.remote = AsioHost(target, timeout)
        w = field.Field(driver=self.driver, remote=self.remote)
        # The hosted Windows desktop is only 1024 physical pixels wide.
        # Prevent Windows shrinking the test window at fractional scaling.
        w.setMinimumSize(960, 540)
        w.resize(960, 540)
        w.show()
        self.addCleanup(self.close, w)
        wait_input(w)
        return w

    def close(self, w):
        w.close()
        wait_input(w)
        self.remote.worker.shutdown(wait=True)

    def wait(self, predicate):
        for _ in range(600):
            if predicate():
                return
            QTest.qWait(20)
        self.assertTrue(predicate())

    def test_stalled_asio_does_not_block_regular_input(self):
        w = self.open(stalled_asio, 1.5)
        self.assertIsNotNone(w.asioProbe)
        w.device.setCurrentIndex(0)
        w.run.click()
        wait_input(w)
        self.assertEqual(len(self.driver.streams), 1)
        send(self.driver.streams[-1])
        w.poll()
        self.assertEqual(w.status.text(), "LIVE")
        w.device.setCurrentIndex(1)
        w.run.click()
        self.wait(lambda: w.asioProbe is None)
        self.assertTrue(w.engine.ticks)
        self.assertEqual(w.status.text(), "DEMO")
        self.assertIn("ASIO unavailable", w.device.itemText(w.device.count() - 1))
        self.assertIsNone(self.remote.process)

    def test_single_picker_asio_channel_and_return(self):
        w = self.open(fixture_asio)
        self.wait(lambda: w.asioProbe is None)
        self.assertEqual(w.device.currentText(), "ASIO / SoundGrid fixture")
        self.assertEqual(w.device.itemText(0), "Test / USB")
        self.assertEqual(w.ch.count(), 128)
        width = w.ch.width()
        for ch in [44, 128, 44]:
            w.ch.setCurrentIndex(ch - 1)
            QTest.qWait(25)
            self.assertEqual(w.ch.width(), width)
            self.assertGreaterEqual(
                width, w.ch.fontMetrics().horizontalAdvance(w.ch.currentText()) + 38
            )
            self.assertEqual(w.width(), 960)
            import os

            if os.environ.get("FIELD_PICKER_EVIDENCE"):
                w.ch.grab().save(f"Field-Ch{ch}.png")
        self.assertFalse(self.driver.streams)
        w.run.click()
        self.wait(lambda: w.engine.ticks > 0)
        self.assertEqual(w.status.text(), "LIVE")
        self.assertAlmostEqual(w.engine.level["Z", "Peak"], -20, delta=0.1)
        w.refresh.click()
        self.wait(lambda: not w.audio.operation and w.asioProbe is None)
        self.assertEqual(w.ch.currentText(), "Ch 44")
        w.device.setCurrentIndex(0)
        w.run.click()
        wait_input(w)
        self.assertEqual(len(self.driver.streams), 1)
