# SPDX-License-Identifier: GPL-3.0-or-later
"""Measured peaks survive both native and compressed spectrogram rasters."""

import unittest

import numpy as np
from PySide6.QtCore import QPointF, QSettings
from PySide6.QtGui import QImage, QPainter

from spectrogram import BandPixels, Spectrogram, color_map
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
            pixels = mapping.raster(row[None, :], LEVELS)[0]
            x = int(width * np.log(float(spec.centers[peak]) / 20) / np.log(1000))
            rgb = (pixels[x] >> np.array([16, 8, 0])) & 255
            np.testing.assert_allclose(rgb, color_map(row[peak], LEVELS), atol=1)
            # Every palette stop increases the sum of the three components.
            intensity = sum((pixels >> n) & 255 for n in (16, 8, 0))
            self.assertEqual(intensity.max(), intensity[x])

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
        s.frames.extend(np.full((51, len(s.centers)), -100, dtype="f"))
        s.sequence = 51
        return w, s, w.water

    def test_native_peak_and_cache(self):
        w, s, p = self.window()
        band = np.argmin(abs(s.centers - 2075.91))
        s.frames[-12][band] = -30
        p.grab()
        area = p.region()
        width, height = p.pixel_size(area, p.devicePixelRatioF())
        x = int(width * np.log(float(s.centers[band]) / 20) / np.log(1000))
        y = height - 1 - p.row_bins(51, height, 4)[11]
        pos = QPointF(
            area.left() + (x + 0.5) * area.width() / width,
            area.top() + (y + 0.5) * area.height() / height,
        )
        self.assertEqual(p.sample(pos), (s.centers[band], 0.88, -30))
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
            y = height - 1 - p.row_bins(51, height, 4)[11]
            self.assertEqual(cache.pixelColor(x, y).getRgb()[:3], (255, 251, 221))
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
        self.assertEqual(p.sample(pos), (s.centers[226], 0.16, -31))
        self.assertIsNone(p.sample(a.center()))
        self.assertEqual(p.row_bins(51, 50, 4).tolist(), [0] + list(range(50)))
