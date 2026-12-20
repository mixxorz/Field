# SPDX-License-Identifier: GPL-3.0-or-later
"""Time isolated spectrogram draws. Run with QT_QPA_PLATFORM=offscreen."""

import time
import numpy as np
from test_field import field, app, wait_input
from PySide6.QtGui import QImage, QPainter

print("mode width DPR seconds redraw median_ms p95_ms")
w = field.Field(True)
w.show()
wait_input(w)
w.count.setCurrentIndex(5)
w.timer.stop()
p = w.water
s = w.engine.spectrogram
for mode, width, height, dpr in [(0, 960, 540, 1), (0, 960, 540, 2), (2, 1440, 900, 2)]:
    w.resize(width, height)
    w.mode.setCurrentIndex(mode)
    app.processEvents()
    img = QImage(round(p.width() * dpr), round(p.height() * dpr), QImage.Format_RGB32)
    img.setDevicePixelRatio(dpr)
    for history in (4, 60, 300):
        w.opts["History s"] = history
        rng = np.random.default_rng(42)
        s.frames.clear()
        for row in rng.uniform(-95, -20, (s.frames.maxlen, len(s.centers))).astype("f"):
            s.frames.append(row)
        s.sequence = len(s.frames)
        p.cacheKey = None

        def draw():
            painter = QPainter(img)
            try:
                p.draw(painter)
            finally:
                painter.end()

        draw()
        for typ in ["advance", "cached"]:
            times = []
            for i in range(24):
                if typ == "advance":
                    s.frames.append(s.frames[0])
                    s.sequence += 1
                start = time.perf_counter_ns()
                draw()
                times.append((time.perf_counter_ns() - start) / 1e6)
            print(
                mode,
                width,
                dpr,
                history,
                typ,
                *np.percentile(times[3:], [50, 95]).round(3),
                flush=True
            )
w.close()
