# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the shipped families, independently of native packaging tools."""

from pathlib import Path
from struct import unpack_from
from unittest import TestCase

from PySide6.QtGui import QImage

ROOT = Path(__file__).parent / "icons"


class FieldIcons(TestCase):
    def check_image(self, data, size):
        image = QImage.fromData(data, "PNG")
        self.assertEqual((image.width(), image.height()), (size, size))
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(image.pixelColor(size // 2, size // 2).alpha(), 255)
        if size <= 32:
            orange = [image.pixelColor(x, size // 2).red() > 180 for x in range(size)]
            self.assertEqual(sum(a and not b for a, b in zip(orange, orange[1:])), 6)

    def test_windows(self):
        ico = (ROOT / "Field.ico").read_bytes()
        sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
        self.assertEqual(unpack_from("<HHH", ico), (0, 1, len(sizes)))
        for i, size in enumerate(sizes):
            w, h, length, offset = unpack_from("<BB6xII", ico, 6 + 16 * i)
            self.assertEqual((w or 256, h or 256), (size, size))
            self.check_image(ico[offset : offset + length], size)

    def test_mac(self):
        icns = (ROOT / "Field.icns").read_bytes()
        self.assertEqual(unpack_from(">4sI", icns), (b"icns", len(icns)))
        sizes = dict(
            icp4=16,
            icp5=32,
            icp6=64,
            ic07=128,
            ic08=256,
            ic09=512,
            ic10=1024,
            ic11=32,
            ic12=64,
            ic13=256,
            ic14=512,
        )
        pos = 8
        while pos < len(icns):
            name, length = unpack_from(">4sI", icns, pos)
            self.check_image(icns[pos + 8 : pos + length], sizes.pop(name.decode()))
            pos += length
        self.assertFalse(sizes)
        self.assertEqual(pos, len(icns))
