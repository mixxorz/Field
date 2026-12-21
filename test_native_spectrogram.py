# SPDX-License-Identifier: GPL-3.0-or-later
"""Measured peaks survive both native and compressed spectrogram rasters."""

import unittest

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSettings
from PySide6.QtGui import QImage, QPainter

from spectrogram import BandPixels, Spectrogram, color_map, color_rows
from test_field import app, field, wait_input

LEVELS = (-66, -30)


class NativeSpectrogram(unittest.TestCase):
    def test_tone_preserved_and_never_exceeded(self):
        spec = Spectrogram(48000)
        t = np.arange(48000) / 48000
        spec.feed(0.035 * np.sin(2 * np.pi * 2075.9087 * t))
        row = spec.frames[-1]
        peak = row.argmax()
        self.assertAlmostEqual(spec.centers[peak], 2075.91, places=1)
        for width in (80, 835, 1044, 1252, 1670):
            mapping = BandPixels(spec.centers, width, 20000)
            power = mapping.project(row[None, :])
            pixels = color_rows(power, LEVELS)[0]
            x = int(width * np.log(float(spec.centers[peak]) / 20) / np.log(1000))
            rgb = (pixels[x] >> np.array([16, 8, 0])) & 255
            np.testing.assert_allclose(rgb, color_map(row[peak], LEVELS), atol=1)
            self.assertEqual(power.max(), row[peak])

    def test_db_interpolation_precedes_clipping_and_color(self):
        mapper = BandPixels(np.array([20, 20000]), 3, 20000)
        grid = mapper.project(np.array([[-76, -48], [-48, -20]], dtype="f"))
        self.assertEqual(grid.tolist(), [[-76, -62, -48], [-48, -34, -20]])
        pixels = color_rows(grid, LEVELS, np.array([0, 0.5, 1]))
        expected = color_map([-62, -48, -34], LEVELS)
        for row in (pixels[:, 1], pixels[1]):
            rgb = (row[:, None] >> np.array([16, 8, 0])) & 255
            np.testing.assert_allclose(rgb, expected, atol=1)

    def window(self):
        QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        ).clear()
        w = field.Field(True)
        self.addCleanup(w.close)
        w.setMinimumSize(960, 540)
        w.show()
        wait_input(w)
        w.timer.stop()
        w.count.setCurrentIndex(5)
        w.mode.setCurrentIndex(0)
        w.resize(960, 540)
        app.processEvents()
        w.water.bounds["Floor"].setValue(LEVELS[0])
        w.water.bounds["Ceiling"].setValue(LEVELS[1])
        s = w.engine.spectrogram
        s.frames.clear()
        s.frames.extend(np.full((101, len(s.centers)), -100, dtype="f"))
        s.sequence = 101
        return w, s, w.water

    def test_native_peak_and_cache(self):
        w, s, p = self.window()
        band = np.argmin(abs(s.centers - 2075.91))
        s.frames[-12][band] = -30
        p.grab()
        area = p.region()
        width, height = p.pixel_size(area, p.devicePixelRatioF())
        x = int(width * np.log(float(s.centers[band]) / 20) / np.log(1000))
        y = height - 1 - p.row_bins(101, height, 4)[11]
        pos = QPointF(
            area.left() + (x + 0.5) * area.width() / width,
            area.top() + (y + 0.5) * area.height() / height,
        )
        self.assertEqual(p.sample(pos), (s.centers[band], 0.44, -30))
        for scale in (1, 1.25, 1.5, 2):
            image = QImage(
                round(p.width() * scale), round(p.height() * scale), QImage.Format_RGB32
            )
            image.setDevicePixelRatio(scale)
            painter = QPainter(image)
            try:
                p.draw(painter)
                cache = p.image
                p.draw(painter)
                self.assertIs(p.image, cache)
            finally:
                painter.end()
            width, height = p.pixel_size(area, scale)
            self.assertEqual((cache.width(), cache.height()), (width, height))
            x = int(width * np.log(float(s.centers[band]) / 20) / np.log(1000))
            y = height - 1 - p.row_bins(101, height, 4)[11]
            self.assertEqual(cache.pixelColor(x, y).getRgb()[:3], (255, 0, 0))
            xx = round(area.left() * scale) + x
            yy = round(area.bottom() * scale) - height + y
            self.assertTrue(
                any(image.pixelColor(xx, j).red() == 255 for j in range(yy - 1, yy + 2))
            )
        w.resize(1100, 660)
        app.processEvents()
        p.grab()
        self.assertIsNot(p.image, cache)
        s.frames.append(s.frames[0])
        s.sequence += 1
        p.grab()
        incremental = p.image.copy()
        p.cacheKey = None
        p.grab()
        self.assertEqual(incremental, p.image)

    def test_scrolling_colors_match_uncached_raster(self):
        _, spec, plot = self.window()
        frames = np.random.default_rng(12).uniform(
            -95, -15, (320, len(spec.centers))
        ).astype("f")
        area = QRectF(0, 0, 317, 231)
        levels = LEVELS

        def check(seq, scale):
            rows = frames[seq - 101 : seq]
            plot.render_history(spec, rows, seq, 4, levels, scale, area)
            width, height = plot.pixel_size(area, scale)
            bins = plot.row_bins(101, height, 4)
            pos = np.interp(np.arange(height)[::-1], bins, np.arange(101)[::-1])
            projected = BandPixels(spec.centers, width, 20000).project(rows)
            expected = color_rows(projected, levels, pos)
            np.testing.assert_array_equal(plot.rgb, expected)

        for scale in (1, 1.25, 1.5, 2):
            check(101, scale)
            check(102, scale)
            self.assertIsNotNone(plot.color_cache)
            cache = plot.color_cache
            for seq in (103, 107, 190, 205):
                check(seq, scale)
                self.assertIs(plot.color_cache, cache)
            levels = (-79, -24) if levels == LEVELS else LEVELS
            check(205, scale)
            self.assertIsNone(plot.color_cache)
            check(206, scale)
            check(115, scale)  # rewind
            check(116, scale)
            check(317, scale)  # no overlap

    def test_compressed_cursor_finds_measured_transient(self):
        w, s, p = self.window()
        w.graphChanged("History s", 300)
        s.frames[-2][226] = -36
        s.frames[-3][226] = -31
        p.grab()
        a = p.region()
        pos = QPointF(
            a.left() + a.width() * np.log(float(s.centers[226]) / 20) / np.log(1000),
            a.bottom() - 0.1,
        )
        self.assertEqual(p.sample(pos), (s.centers[226], 0.08, -31))
        self.assertIsNone(p.sample(a.center()))
        self.assertEqual(p.row_bins(101, 100, 4).tolist(), [0] + list(range(100)))
