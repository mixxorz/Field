# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the actual device popup while a driver is waiting to close."""

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest

import field
from test_field import app, tone


class HeldStream:
    def __init__(self, **args):
        self.args = args
        self.release = threading.Event()
        self.closing = threading.Event()
        self.aborted = False

    def start(self):
        self.send()

    def send(self):
        data = np.column_stack((np.zeros(960), tone()[:960]))
        self.args["callback"](
            data, 960, SimpleNamespace(currentTime=1, inputBufferAdcTime=0.98), False
        )

    def abort(self):
        self.aborted = True

    def close(self):
        self.closing.set()
        self.timed_out = not self.release.wait(3)


class InputSwitch(unittest.TestCase):
    def setUp(self):
        prefs = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        prefs.clear()
        self.addCleanup(prefs.clear)
        self.scans = 0

        def devices():
            self.scans += 1
            return [
                dict(
                    name="USB",
                    index=0,
                    hostapi=0,
                    max_input_channels=2,
                    default_samplerate=48000,
                )
            ]

        driver = SimpleNamespace(
            query_devices=devices,
            query_hostapis=lambda _: dict(name="Test"),
            InputStream=HeldStream,
        )
        self.enterContext(patch.object(field, "sd", driver))
        self.w = field.Field()
        self.w.show()
        self.addCleanup(self.cleanup)
        app.processEvents()
        self.w.ch.setCurrentIndex(1)

    def wait_for(self, condition):
        for _ in range(150):
            if condition():
                return
            QTest.qWait(10)
        self.fail("Qt did not complete transition")

    def cleanup(self):
        w = self.w
        if w.stream:
            w.stream.release.set()
        if w.shutdown:
            w.shutdown.stream.release.set()
        w.close()
        self.wait_for(lambda: not w.isVisible())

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

    def test_switch_with_pending_shutdown(self):
        w = self.w
        self.pick(1)  # Switching before Start should never open a microphone.
        self.assertIsNone(w.stream)
        self.pick(0)
        retired = None
        for _ in range(3):
            w.run.click()
            self.assertEqual(w.stream.args["channels"], 2)
            if retired:
                retired.send()
                self.assertEqual(w.pending.qsize(), 1)
            w.poll()
            retired = w.stream
            self.pick(1)
            self.assertTrue(retired.closing.wait(1))
            self.assertTrue(retired.aborted)
            self.assertIsNone(w.stream)
            self.assertFalse(w.timer.isActive())
            self.assertIn("SIMULATED", w.badge.text())
            self.assertTrue(w.run.isEnabled())
            w.run.click()
            retired.send()
            self.assertTrue(w.pending.empty())
            self.wait_for(lambda: w.engine.ticks >= 1)
            self.assertEqual(w.status.text(), "DEMO")
            self.pick(0)
            self.assertFalse(w.run.isEnabled())
            self.assertFalse(w.refresh.isEnabled())
            self.assertFalse(w.record.isEnabled())
            self.assertIn("UNCALIBRATED", w.badge.text())
            self.assertEqual(w.ch.currentIndex(), 1)
            retired.release.set()
            self.wait_for(lambda: w.run.isEnabled())
            self.assertFalse(retired.timed_out)
            self.assertIsNone(w.stream)
            self.assertTrue(w.refresh.isEnabled())

    def test_refresh_and_exit_wait_for_input(self):
        w = self.w
        w.run.click()
        first = w.stream
        w.refresh.click()
        self.assertEqual(self.scans, 1)
        first.release.set()
        self.wait_for(lambda: self.scans == 2)
        w.run.click()
        second = w.stream
        w.close()
        self.assertTrue(w.isVisible())
        second.release.set()
        self.wait_for(lambda: not w.isVisible())
        self.assertFalse(second.timed_out)
