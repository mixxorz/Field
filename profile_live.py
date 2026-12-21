# SPDX-License-Identifier: GPL-3.0-or-later
"""Run from the source tree with QT_QPA_PLATFORM=offscreen. No input hardware."""

import sys, time, threading, tempfile
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
import field, plots
from spectrogram import frame_count

clock = time.perf_counter


class Stream:
    def __init__(self, **kwargs):
        self.args = kwargs

    def start(self):
        pass

    def abort(self):
        pass

    def close(self):
        pass


def wait_input(w):
    from PySide6.QtTest import QTest

    for _ in range(200):
        if not w.audio.operation:
            return
        QTest.qWait(10)
    raise TimeoutError("Input fixture did not start")


def measure(history):
    driver = SimpleNamespace(
        query_devices=lambda: [
            dict(
                name="Fixture",
                index=0,
                hostapi=0,
                max_input_channels=1,
                default_samplerate=48000,
            )
        ],
        query_hostapis=lambda i: dict(name="Test"),
        InputStream=Stream,
    )
    paints = []
    water = []
    lag = []
    analysis = []
    meter = []

    class PaintProbe(field.QObject):
        def eventFilter(self, obj, event):
            if event.type() == field.QEvent.Paint and obj.text() not in ("—", "−∞"):
                meter.append(clock() - start)
            return False

    def rta(plot, p):
        render(plot, p)
        avg = w.engine.avg
        if avg is not None and (not paints or paints[-1][1] is not avg):
            paints.append((clock() - start, avg))

    def image(plot, p):
        before = clock()
        draw(plot, p)
        water.append((clock() - before) * 1000)

    render = plots.Plot.renderPlot
    draw = plots.HistoryPlot.draw
    with patch.object(plots.Plot, "renderPlot", rta), patch.object(
        plots.HistoryPlot, "draw", image
    ):
        w = field.Field(driver=driver)
        wait_input(w)
        w.opts["History s"] = history
        w.resize(1320, 900)
        w.avg.setCurrentText("None" if "--none" in sys.argv else "Fast")
        w.show()
        w.run.click()
        wait_input(w)
        spec = w.engine.spectrogram
        rng = np.random.default_rng(4)
        for _ in range(min(spec.frames.maxlen, frame_count(history))):
            spec.frames.append(rng.uniform(-95, -20, len(spec.centers)).astype("f"))
        spec.sequence = len(spec.frames)
        app.processEvents()
        water.clear()
        args = w.audio._stream.args
        n = args["blocksize"]
        x = np.zeros((48000 * 5, 1), "f")
        x[52848] = 0.8
        x[96048:, 0] = 0.1 * np.sin(
            2 * np.pi * 1000 * np.arange(len(x) - 96048) / 48000
        )
        consume = w.consume

        def timed(t, block):
            before = clock()
            consume(t, block)
            analysis.append((clock() - before) * 1000)
            lag.append((time.time() - t) * 1000)

        w.consume = timed

        def send():
            for i in range(0, len(x), n):
                end = (i + n) / 48000
                time.sleep(max(0, start + end - clock()))
                args["callback"](
                    x[i : i + n],
                    n,
                    SimpleNamespace(
                        currentTime=10 + clock() - start,
                        inputBufferAdcTime=10 + i / 48000,
                    ),
                    False,
                )

        probe = PaintProbe(w)
        w.cards[0][3].installEventFilter(probe)
        cpu = time.process_time()
        start = clock()
        thread = threading.Thread(target=send)
        thread.start()
        loop = field.QEventLoop()
        stop = field.QTimer()
        stop.setTimerType(field.Qt.PreciseTimer)
        stop.setSingleShot(True)
        stop.timeout.connect(loop.quit)
        stop.start(5250)
        loop.exec()
        thread.join()
        cpu = time.process_time() - cpu
        assert w.engine.ticks == 50 and w.pending.empty()
        w.close()
    times = np.array([t for t, _ in paints if 1 < t < 5])

    def stats(vals):
        return np.round(np.percentile(vals, [50, 95]), 2).tolist()

    print(
        "history",
        history,
        "FFT",
        w.engine.size,
        "packet",
        n,
        "distinct RTA paints/s",
        len(times) / 4,
        "interval ms",
        stats(np.diff(times) * 1000),
        "DSP ms",
        stats(analysis),
        "packet end to processed ms",
        stats(lag),
        "water paint ms",
        stats(water),
        "ticks",
        w.engine.ticks,
        "CPU seconds",
        round(cpu, 3),
    )
    print(
        "impulse to first meter paint ms",
        round((next(t for t in meter if t > 1.101) - 1.101) * 1000, 1),
        "tone onset to RTA half-power ms",
        round((next(t for t, v in paints if v.max() >= 0.0025) - 2.001) * 1000, 1),
        flush=True,
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        app = field.QApplication([])
        field.QSettings.setPath(
            field.QSettings.IniFormat, field.QSettings.UserScope, tmp
        )
        app.setStyle("Fusion")
        app.setStyleSheet(field.STYLE)
        for seconds in (4, 300):
            measure(seconds)
