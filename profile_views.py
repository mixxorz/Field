# SPDX-License-Identifier: GPL-3.0-or-later
"""Short in-process CPU and fresh paint comparison, with no microphone."""

import platform, tempfile, time
from types import SimpleNamespace
import numpy as np
import field
from profile_live import Stream, wait_input
from spectrogram import frame_count


def wait(ms):
    loop = field.QEventLoop()
    field.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def bench(mode, history, source="fixture", logging=False):
    driver = SimpleNamespace(
        query_devices=lambda: [
            dict(
                name="Test",
                hostapi=0,
                index=0,
                max_input_channels=1,
                default_samplerate=48000,
            )
        ],
        query_hostapis=lambda i: dict(name="Test"),
        InputStream=Stream,
    )
    with tempfile.TemporaryDirectory() as tmp:
        field.QSettings.setPath(
            field.QSettings.IniFormat, field.QSettings.UserScope, tmp
        )
        w = field.Field(driver=driver)
        wait_input(w)
        w.resize(1320, 900)
        w.mode.setCurrentIndex(mode)
        w.opts["History s"] = history
        w.band.setCurrentIndex(1)
        if source == "demo":
            w.device.setCurrentIndex(w.device.count() - 1)
        w.show()
        w.activateWindow()
        if source != "idle":
            w.run.click()
        wait_input(w)
        if logging:
            w.begin(tmp + "/test.field", "", "", "", 0)
        spec = w.engine.spectrogram
        rng = np.random.default_rng(1)
        for _ in range(min(spec.frames.maxlen, frame_count(history))):
            spec.frames.append(rng.uniform(-95, -20, len(spec.centers)).astype("f"))
        spec.sequence = len(spec.frames)
        w.display()
        driverTimer = field.QTimer()
        driverTimer.setTimerType(field.Qt.PreciseTimer)
        if source == "fixture":
            cb = w.audio._stream.args["callback"]
            data = rng.uniform(-0.05, 0.05, (960, 1)).astype("f")
            sequence = 0

            def push():
                nonlocal sequence
                sequence += 1
                cb(
                    data,
                    960,
                    SimpleNamespace(
                        currentTime=1 + sequence * 0.02,
                        inputBufferAdcTime=1 + (sequence - 1) * 0.02,
                    ),
                    False,
                )

            driverTimer.timeout.connect(push)
            driverTimer.start(20)

        class Probe(field.QObject):
            def __init__(self):
                super().__init__()
                self.count = 0
                self.prior = None

            def eventFilter(self, obj, ev):
                if ev.type() == field.QEvent.Paint:
                    frame = (
                        w.engine.avg
                        if obj is w.rta
                        else spec.sequence if obj is w.water else obj.text()
                    )
                    if frame is not self.prior:
                        self.count += 1
                        self.prior = frame
                return False

        wait(850)
        probes = []
        for obj in [w.rta, w.water, w.cards[0][3]]:
            probe = Probe()
            probes.append(probe)
            obj.installEventFilter(probe)
        ticks = w.engine.ticks
        start = time.monotonic()
        cpu = time.process_time()
        wait(2400)
        cpu = time.process_time() - cpu
        elapsed = time.monotonic() - start
        print(
            "VIEW",
            source,
            w.mode.tabText(mode),
            history,
            "log" if logging else "-",
            "CPU%",
            round(100 * cpu / elapsed, 1),
            "fresh/s",
            *[round(p.count / elapsed, 1) for p in probes],
            "ticks",
            w.engine.ticks - ticks,
            flush=True
        )
        driverTimer.stop()
        w.close()
        w.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    app = field.QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(field.STYLE)
    print("VIEW", platform.machine(), app.platformName(), "RTA History Meter")
    bench(0, 4, "idle")
    for mode in range(4):
        bench(mode, 4)
    bench(0, 300)
    bench(2, 300)
    bench(0, 4, "demo")
    bench(0, 4, logging=True)
