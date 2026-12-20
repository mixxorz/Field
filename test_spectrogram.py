# SPDX-License-Identifier: GPL-3.0-or-later
"""Test FFT frames and the actual Qt image, including direction and historical cursor."""

import unittest
import numpy as np
from PySide6.QtCore import QPointF, QPoint, Qt, QSettings
from PySide6.QtTest import QTest
from test_field import app
from field import Field
from spectrogram import Spectrogram, color_map, DEFAULT_LEVELS, group_bins


class SpectrogramTests(unittest.TestCase):
    def test_band_edges_and_color_stops(self):
        f = np.arange(12) * 12.0
        starts, centers = group_bins(f, 1)
        self.assertEqual(starts.tolist(), [1, 2, 4, 8])
        self.assertTrue(np.allclose(centers, [17.578125, 35.15625, 70.3125, 140.625]))
        self.assertEqual(
            color_map([-110, -66, -48, -30, 0], DEFAULT_LEVELS).tolist(),
            [
                [0, 0, 0],
                [0, 0, 0],
                [0, 179, 30],
                [255, 0, 0],
                [255, 0, 0],
            ],
        )
        for invalid in [(-20, -90), (-50, -50)]:
            with self.assertRaises(ValueError):
                color_map([-55], invalid)

    def setUp(self):
        self.settings = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        self.settings.clear()

    def openPlot(self):
        w = Field(True)
        self.addCleanup(w.close)
        w.show()
        w.mode.setCurrentIndex(2)
        app.processEvents()
        w.timer.stop()
        return w

    def test_rendered_bounds_and_drag(self):
        w = self.openPlot()
        plot = w.water
        arrows = plot.bounds
        spec = w.engine.spectrogram
        data = np.repeat(np.array([-115.0, -66.0, -48.0, -30.0, -3.0]), 22)
        for value in data:
            spec.frames.append(np.full(len(spec.centers), value, dtype=np.float32))
        spec.sequence = len(data)
        w.display()
        w.hold.click()
        area = plot.region()

        def sample(age):
            image = plot.grab().toImage()
            return image.pixelColor(
                round(area.left() + area.width() * 0.28),
                round(area.bottom() - area.height() * age / 4),
            ).getRgb()[:3]

        ages = [3.82, 3.04, 2.16, 1.28, 0.34]
        expected = [
            (0, 0, 0),
            (0, 0, 0),
            (0, 179, 30),
            (255, 0, 0),
            (255, 0, 0),
        ]
        for age, color in zip(ages, expected):
            self.assertEqual(sample(age), color)

        def move(name, db):
            arrow = arrows[name]
            at = QPoint(14, 14)
            target = at + QPoint(0, round((w.opts[name] - db) * plot.travel() / 160))
            globalTarget = arrow.mapToGlobal(target)
            QTest.mousePress(arrow, Qt.LeftButton, pos=at)
            QTest.mouseMove(arrow, target)
            self.assertTrue(arrow.dragging)
            self.assertTrue(arrow.tip.isVisible())
            return arrow, arrow.mapFromGlobal(globalTarget)

        target = move("Floor", -70)
        self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), (-70, -30))
        self.assertEqual(sample(2.16), tuple(color_map([-48], (-70, -30))[0]))
        QTest.mouseRelease(target[0], Qt.LeftButton, pos=target[1])
        target = move("Ceiling", -40)
        self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), (-70, -40))
        self.assertEqual(sample(2.16), tuple(color_map([-48], (-70, -40))[0]))
        QTest.mouseRelease(target[0], Qt.LeftButton, pos=target[1])
        target = move("Floor", -28)
        self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), (-41, -40))
        QTest.mouseRelease(target[0], Qt.LeftButton, pos=target[1])
        target = move("Ceiling", -55)
        self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), (-41, -40))
        QTest.mouseRelease(target[0], Qt.LeftButton, pos=target[1])
        self.assertEqual(spec.sequence, len(data))
        self.assertEqual(len(spec.frames), len(data))
        self.assertTrue(w.hold.isChecked())

    def test_fresh_and_existing_color_ranges(self):
        for saved, expected in [
            (None, (-66, -30)),
            ('{"Floor":-90,"Ceiling":-20}', (-90, -20)),
            ('{"Floor":-77,"Ceiling":-28}', (-77, -28)),
            ('{"History s":12}', (-90, -20)),
        ]:
            self.settings.clear()
            if saved is not None:
                self.settings.setValue("plot", saved)
            for _ in range(2):
                w = self.openPlot()
                self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), expected)
                self.assertEqual(
                    (w.engine.resolution, w.engine.spectrogram.ppo), (24, 48)
                )
                w.close()

    def test_saved_range_and_keyboard(self):
        self.settings.setValue(
            "plot", '{"Floor":-82,"Mid":-51,"Ceiling":-17,"History s":7}'
        )
        w = self.openPlot()
        boxes = w.water.bounds
        self.assertEqual(set(boxes), {"Floor", "Ceiling"})
        self.assertNotIn("Mid", w.get("plot", {}))
        self.assertEqual((w.opts["Floor"], w.opts["Ceiling"]), (-82, -17))
        boxes["Floor"].setFocus()
        QTest.keyClick(boxes["Floor"], Qt.Key_Up)
        boxes["Ceiling"].setFocus()
        self.assertEqual(boxes["Ceiling"].accessibleName(), "Ceiling (dBFS)")
        QTest.keyClick(boxes["Ceiling"], Qt.Key_PageUp)
        self.assertTrue(boxes["Ceiling"].tip.isVisible())
        w.close()
        v = self.openPlot()
        self.assertEqual(
            (v.opts["Floor"], v.opts["Ceiling"], v.opts["History s"]), (-81, -12, 7)
        )

    def test_split_cursor_captions_stay_in_opposite_corners(self):
        w = self.openPlot()
        w.mode.setCurrentIndex(0)
        w.count.setCurrentIndex(5)
        w.timer.stop()
        for _ in range(45):
            w.engine.feed(w.synthetic())
        w.display()
        for height in (540, 1080):
            w.resize(960, height)
            app.processEvents()
            for plot in (w.rta, w.water):
                for x in (124, 884):
                    pos = QPoint(x, 29)
                    QTest.mouseMove(w.windowHandle(), plot.mapTo(w, pos))
                    app.processEvents()
                    img = plot.grab().toImage()
                    scale = img.devicePixelRatio()
                    ink_top = int(w.water.region().top()) + 17
                    # Both corner captions have bright ink at a common height.
                    # Skip the crosshairs when sampling the rendered pixels.
                    for start in (82, plot.width() - 82):
                        ink = [
                            img.pixelColor(round(i * scale), round(j * scale)).green()
                            for i in range(start, start + 36)
                            for j in range(ink_top, ink_top + 8)
                            if abs(i - x) > 2
                        ]
                        self.assertGreater(max(ink), 110)

    def test_split_arrows_at_rest_and_limits(self):
        w = self.openPlot()
        w.mode.setCurrentIndex(0)
        app.processEvents()
        plot = w.water
        a = plot.region()
        upper, lower = plot.bounds["Ceiling"], plot.bounds["Floor"]
        for arrow in [upper, lower]:
            self.assertFalse(arrow.tip.isVisible())
            # The rendered outline has a tall right edge and a left-facing tip.
            img = arrow.grab().toImage()

            def bright(x, y):
                scale = img.devicePixelRatio()
                return img.pixelColor(int(x * scale), int(y * scale)).red() > 75

            self.assertTrue(bright(8, 14))
            self.assertGreater(sum(bright(15, y) for y in range(8, 21)), 8)
            self.assertLess(sum(bright(8, y) for y in range(8, 21)), 6)
            self.assertEqual(arrow.width(), 28)
            self.assertEqual(arrow.height(), 28)
            self.assertEqual(arrow.x() + 8, a.left() + 4)
            self.assertIs(plot.childAt(arrow.x() + 3, arrow.y() + 4), arrow)
        self.assertLess(upper.y(), lower.y())

        # Dispatch events through the actual top-level window, starting outside
        # the small painted outline but inside its transparent hit area.
        def drag(arrow, dy):
            window = w.windowHandle()
            start = arrow.mapTo(w, QPoint(4, 7))
            end = start + QPoint(0, dy)
            QTest.mousePress(window, Qt.LeftButton, pos=start)
            QTest.mouseMove(window, end)
            self.assertTrue(arrow.dragging)
            QTest.mouseRelease(window, Qt.LeftButton, pos=end)
            self.assertFalse(arrow.dragging)

        drag(upper, -round(plot.travel() * 0.3))
        self.assertEqual((upper.value(), lower.value()), (10, -66))
        drag(lower, round(plot.travel() * 0.6))
        self.assertEqual((upper.value(), lower.value()), (10, -150))
        for arrow in (upper, lower):
            self.assertTrue(a.contains(arrow.x() + 8, arrow.y() + 14))
            self.assertTrue(a.contains(arrow.x() + 16, arrow.y() + 8))
            self.assertTrue(a.contains(arrow.x() + 16, arrow.y() + 20))
        drag(upper, round(a.height()))
        self.assertEqual((upper.value(), lower.value()), (-149, -150))
        self.assertFalse(upper.geometry().intersects(lower.geometry()))
        QTest.mouseMove(w.windowHandle(), QPoint(30, 20))
        app.processEvents()
        self.assertFalse(upper.tip.isVisible() or lower.tip.isVisible())

    def duration(self, w, seconds, partial=False):
        from PySide6.QtWidgets import QSpinBox, QPushButton

        (w.specSettings if w.mode.currentIndex() == 2 else w.settingsBtn).click()
        dialog = w.graphPanel
        spin = next(
            x
            for x in dialog.findChildren(QSpinBox)
            if x.accessibleName() == "History duration"
        )
        self.assertEqual(
            (spin.minimum(), spin.maximum(), spin.suffix()), (1, 300, " s")
        )
        if partial:
            spin.clear()
        else:
            spin.setValue(seconds)
            self.assertEqual(w.get("plot", {})["History s"], seconds)
        app.processEvents()
        self.assertTrue(dialog.isVisible())
        dialog.findChild(QPushButton).click()
        app.processEvents()

    def test_history_dialog_pause_rewind_and_reopen(self):
        w = self.openPlot()
        plot = w.water
        spec = w.engine.spectrogram
        for _ in range(100):
            w.engine.feed(w.synthetic())
        w.display()
        meters = [m.value for m in w.engine.meters]
        self.assertEqual(len(plot.visible()[3]), 101)
        w.seek.setValue(10)
        w.hold.click()
        endpoint = plot.visible()[4]
        self.duration(w, 1)
        self.assertEqual(len(plot.visible()[3]), 26)
        self.assertEqual(plot.visible()[4], endpoint)
        w.mode.setCurrentIndex(0)
        self.duration(w, 12)
        self.assertEqual(len(plot.visible()[3]), endpoint)
        self.assertEqual(plot.visible()[1], 10)
        self.assertEqual([m.value for m in w.engine.meters], meters)
        self.assertEqual(w.engine.ticks, 100)
        before = plot.grab().toImage()
        spec.frames.extend([np.full(len(spec.centers), -140)] * 8000)
        spec.sequence += 8000
        w.display()
        self.duration(w, 300, partial=True)
        self.assertEqual(w.opts["History s"], 12)
        self.assertEqual(plot.grab().toImage(), before)
        self.duration(w, 300)
        self.assertEqual(len(plot.visible()[3]), endpoint)
        self.assertEqual(len(spec.frames), 7501)
        w.latest()
        self.assertEqual(len(plot.visible()[3]), 7501)
        self.assertEqual(plot.visible()[4], spec.sequence)
        w.close()
        reopened = self.openPlot()
        self.assertEqual(reopened.opts["History s"], 300)
        self.assertEqual(len(reopened.water.visible()[3]), 0)

    def test_incremental_history_matches_full_render(self):
        w = self.openPlot()
        w.resize(960, 540)
        plot = w.water
        for frames in (16, 1, 2, 50, 1, 4):
            for _ in range(frames):
                w.engine.feed(w.synthetic())
            w.display()
            incremental = plot.grab().toImage()
            plot.cacheKey = None
            self.assertEqual(incremental, plot.grab().toImage())
        for offset in (10, 8, 0):
            w.seek.setValue(offset)
            incremental = plot.grab().toImage()
            plot.cacheKey = None
            self.assertEqual(incremental, plot.grab().toImage())

    def test_history_pixels_and_age(self):
        w = self.openPlot()
        plot = w.water
        spec = w.engine.spectrogram
        # 8 s of frames with a single bright event exactly 6.4 s before now.
        for j in range(201):
            spec.frames.append(
                np.full(len(spec.centers), -10 if j == 40 else -130, dtype=np.float32)
            )
        spec.sequence = 201
        w.display()
        for mode in (0, 2):
            w.mode.setCurrentIndex(mode)
            for duration in (12, 15, 300):
                self.duration(w, duration)
                area = plot.region()
                img = plot.grab().toImage()

                def point(age):
                    return QPointF(
                        area.left() + area.width() * 0.416,
                        area.bottom() - age * area.height() / duration,
                    )

                event = point(6.4)
                self.assertAlmostEqual(plot.sample(event)[1], 6.4)
                self.assertEqual(plot.sample(event)[2], -10)
                self.assertGreater(
                    img.pixelColor(int(event.x()), int(event.y())).red(), 110
                )
                self.assertIsNone(plot.sample(point(10)))
                self.assertLess(img.pixelColor(point(10).toPoint()).red(), 70)
            self.duration(w, 3)
            self.assertEqual(len(plot.visible()[3]), 76)
            self.assertAlmostEqual(plot.sample(point(0))[1], 0)
            self.assertEqual(spec.sequence, 201)

    def test_sample_clock(self):
        for rate in (44100, 48000, 96000):
            s = Spectrogram(rate)
            x = 0.1 * np.sin(2 * np.pi * 1000 * np.arange(rate * 2) / rate)
            for block in np.array_split(x, 20):
                s.feed(block)
            self.assertEqual(s.sequence, 1 + (len(x) - 16384) // round(0.04 * rate))
            self.assertAlmostEqual(s.centers[s.frames[-1].argmax()], 1000, delta=12)
            # Reference computed directly from the last complete Hann window.
            start = (s.sequence - 1) * s.hop
            fft = np.fft.rfft(x[start : start + 16384] * s.window)[:-1]
            power = abs(fft / s.window.sum()) ** 2
            for k in (0, s.frames[-1].argmax(), len(s.centers) - 1):
                distance = np.log2(s.freq[1:] / float(s.centers[k])) * 192 / 2.25
                exponent = -0.5 * distance**2
                expected = np.average(
                    power[1:], weights=np.exp(exponent - exponent.max())
                )
                self.assertAlmostEqual(
                    s.frames[-1][k], 10 * np.log10(max(1e-16, expected)), places=3
                )
            other = Spectrogram(rate)
            for chunk in np.split(x, [1, 512, 8191, 16384, 20001, 37000]):
                other.feed(chunk)
            np.testing.assert_array_equal(other.view(4), s.view(4))
            a = s.frames[-1].max()
            s.feed(x, np.array([[10, 20000], [6, 6]]))
            self.assertAlmostEqual(s.frames[-1].max() - a, 6, places=3)

    def test_render_orientation_scroll_and_inspection(self):
        w = Field(True)
        # Use a fixed viewport regardless of the headless runner's screen size.
        w.resize(960, 540)
        w.show()
        w.mode.setCurrentIndex(2)
        app.processEvents()
        w.timer.stop()
        self.addCleanup(w.close)
        plot = w.water
        area = plot.region()

        def pixel(hz, age):
            return QPointF(
                area.left() + area.width() * np.log(hz / 20) / np.log(1000),
                area.bottom() - area.height() * age / 4,
            )

        def blocks(freq, n):
            x = 0.44 * np.sin(2 * np.pi * freq * np.arange(4800) / 48000)
            for i in range(n):
                w.engine.feed(x)
            w.display()

        def red(img, f, age):
            # A narrow band may land either side of the rounded x coordinate.
            # Keep the exact row so the time/scroll assertion stays pixel precise.
            point = (pixel(f, age) * img.devicePixelRatio()).toPoint()
            return max(
                img.pixelColor(point.x() + dx, point.y()).red() for dx in (-1, 0, 1)
            )

        blocks(400, 25)
        blocks(3200, 20)
        first = plot.grab().toImage()
        self.assertGreater(red(first, 400, 3.2), red(first, 3200, 3.2) + 100)
        self.assertGreater(red(first, 3200, 0.72), red(first, 400, 0.72) + 100)
        self.assertAlmostEqual(plot.sample(pixel(400, 3.2))[1], 3.2)
        self.assertGreater(plot.sample(pixel(400, 3.2))[2], -25)
        self.assertLess(plot.sample(pixel(400, 0.72))[2], -70)
        # A location near the bottom containing 3.2 kHz must move upward by 0.8 s.
        blocks(6400, 8)
        second = plot.grab().toImage()
        self.assertGreater(red(second, 6400, 0.16), red(second, 3200, 0.16) + 100)
        self.assertGreater(red(second, 3200, 0.96), red(second, 6400, 0.96) + 100)
        w.seek.setValue(20)
        self.assertGreater(plot.sample(pixel(3200, 0.16))[2], -35)
        self.assertAlmostEqual(plot.sample(pixel(3200, 0.16))[1], 0.96)
        w.hold.click()
        held = plot.grab().toImage()
        blocks(1600, 10)
        self.assertEqual(plot.grab().toImage(), held)
        w.latest()
        self.assertGreater(plot.sample(pixel(1600, 0.16))[2], -35)
        before = w.engine.spectrogram.sequence
        w.band.setCurrentIndex(4)
        self.assertEqual(w.engine.spectrogram.sequence, before)
        w.ppo.setCurrentIndex(1)
        self.assertEqual(w.engine.spectrogram.sequence, 0)
        self.assertIsNone(plot.sample(pixel(1600, 0.16)))
        w.ppo.setCurrentIndex(0)
        w.band.setCurrentIndex(2)

    def test_all_resolutions_and_reopen(self):
        w = self.openPlot()
        engine = w.engine
        for i, ppo in enumerate((48, 24, 12, 6, 3, 1)):
            w.ppo.setCurrentIndex(i)
            s = engine.spectrogram
            self.assertEqual((s.ppo, s.sequence, engine.resolution), (ppo, 0, 24))
            self.assertIs(w.engine, engine)
            np.testing.assert_allclose(s.weights.sum(axis=1), 1)
            self.assertTrue(np.all(s.weights.data >= 0))
            for _ in range(5):
                engine.feed(w.synthetic())
            self.assertTrue(np.isfinite(s.view(4)).all())
            self.assertEqual(engine.ticks, (i + 1) * 5)
        w.hold.click()
        w.ppo.setCurrentIndex(2)
        self.assertFalse(w.hold.isChecked())
        w.close()
        v = self.openPlot()
        self.assertEqual((v.engine.spectrogram.ppo, v.engine.resolution), (12, 24))

    def test_reference_sweep(self):
        w = Field(True)
        w.timer.stop()
        self.addCleanup(w.close)
        for _ in range(44):
            w.engine.feed(w.synthetic())
        s = w.engine.spectrogram
        rows = s.view(4)
        self.assertEqual(len(rows), 101)
        for idx in (6, 24, 52, 78, 92):
            t = (8192 + (s.sequence - len(rows) + idx) * s.hop) / s.rate
            expected = 250 * 32 ** (t / 4)
            mask = (s.centers > 200) & (abs(s.centers - 1000) > 30)
            peak = s.centers[mask][rows[idx, mask].argmax()]
            self.assertLess(abs(np.log2(peak / expected)), 0.05)


if __name__ == "__main__":
    unittest.main()
