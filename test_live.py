# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from unittest.mock import patch
import numpy as np
from PySide6.QtWidgets import QPushButton, QComboBox
from test_field import app, tmp, tone
from pathlib import Path
import field
from engine import Engine, db
from reports import read


class LiveTests(unittest.TestCase):
    def test_packets_match_full_blocks(self):
        specs = [
            [c, mode, 15] for c in "ACZ" for mode in ("Slow", "Fast", "Peak", "Leq")
        ]
        specs += [["A", "NIOSH", 1], ["A", "OSHA PEL", 1], ["C", "Leq", 60]]
        rng = np.random.default_rng(31)
        for rate in (32000, 44100, 48000, 88200, 96000, 176400, 192000):
            full, live = (Engine(rate, 117.25, specs) for _ in range(2))
            correction = np.array([[20, 20000], [1, -2]])
            for i in range(10):
                x = rng.normal(0, 0.05, full.n)
                full.feed(x, "None", correction)
                for packet in np.split(x, 5):
                    result = live.packetize(packet, "None", correction)
                    if result is None:
                        self.assertEqual(live.ticks, i)
                        self.assertEqual(len(live.preview), 6)
                        continue
                    block, tail = result
                    live.feed(block, "None", correction, tail=tail)
                self.assertEqual(live.level, full.level)
                self.assertEqual(live.calhistory, full.calhistory)
                for m, n in zip(full.meters, live.meters):
                    self.assertEqual(
                        (m.value, m.maximum, m.window.total),
                        (n.value, n.maximum, n.window.total),
                    )
            np.testing.assert_array_equal(full.avg, live.avg)
            np.testing.assert_array_equal(
                full.spectrogram.frames, live.spectrogram.frames
            )

    def test_preview_response(self):
        e = Engine(48000, 120, [["Z", "Fast", 1], ["Z", "Slow", 1]])
        for i in range(1, 5):
            self.assertIsNone(e.packetize(np.full(e.packet, 0.1), "Fast", None))
            for mode, tau in [("Fast", 0.125), ("Slow", 1)]:
                self.assertAlmostEqual(
                    e.preview["Z", mode], 120 + db(0.01 * (1 - np.exp(-i * 0.02 / tau)))
                )
            self.assertFalse(e.detector)
            self.assertEqual(e.ticks, 0)
        with self.assertRaises(ValueError):
            e.packetize(np.full(e.packet, np.nan), "Fast", None)

    def test_recording_layout_gap_and_overload(self):
        w = field.Field(True)
        self.addCleanup(w.close)
        for i in range(3):
            w.count.setCurrentIndex(i)
            self.assertEqual(w.count.currentText(), f"{i+1}-up")
            self.assertEqual(len(w.engine.meters), i + 1)
        path = Path(tmp.name) / "packet-log.field"
        w.begin(str(path), "Test", "", "", 80)
        self.assertFalse(w.count.isEnabled())
        t = w.logStart

        def send(x):
            nonlocal t
            for part in np.split(x, len(x) // w.engine.packet):
                t += 0.02
                w.consume(t, part)

        send(tone())
        send(tone()[:960])
        w.gap(t, "Fixture gap")
        send(tone(a=1))
        send(tone())
        w.endlog()
        self.assertTrue(w.count.isEnabled())
        rows = read(path)[1]
        self.assertEqual([r[3] for r in rows if not r[-1]], [False, True, False])
        self.assertEqual(
            [r[-1] for r in rows if r[-1].startswith("GAP")],
            ["GAP · Fixture gap", "GAP · Overload recovery"],
        )
        self.assertEqual(len(w.engine.calhistory), 1)
        self.assertAlmostEqual(rows[-1][0] - w.logStart, 0.32, places=5)

    def test_burst_maximum_and_independent_reset(self):
        w = field.Field(True)
        self.addCleanup(w.close)
        w.specs[:2] = [["A", "Fast", 15], ["A", "Fast", 15]]
        w.count.setCurrentIndex(1)
        w.reset()
        w.show()
        path = Path(tmp.name) / "burst-max.field"
        w.begin(str(path), "Burst", "", "", 0)
        w.timer.blockSignals(True)
        t = w.logStart
        first, second = [card[2] for card in w.cards[:2]]
        number = w.cards[0][3]

        def send(block):
            nonlocal t
            t += len(block) / w.rate
            w.consume(t, block)
            w.display()
            app.processEvents()

        send(tone(a=0.001))
        burst = tone(a=0.5)[: w.engine.packet]
        silence = np.zeros_like(burst)
        send(burst)
        high = float(number.text())
        self.assertGreater(high, 100)
        self.assertEqual(first.text(), "Max  " + number.text())
        self.assertEqual(second.text(), first.text())
        first.click()
        w.display()
        self.assertEqual(first.text(), "Max  —")
        send(silence)
        self.assertLess(float(number.text()), high)
        self.assertEqual(first.text(), "Max  " + number.text())
        for _ in range(3):
            send(silence)
        self.assertEqual(second.text(), f"Max  {high:.1f}")
        self.assertLess(float(first.text().split()[-1]), high)
        w.endlog()
        rows = read(path)[1]
        self.assertEqual(len(rows), 2)
        self.assertFalse(w.engine.clipped)
        self.assertLess(rows[-1][1][0], high)
        self.assertEqual(rows[-1][1][0], rows[-1][1][1])
        self.assertAlmostEqual(rows[-1][1][0], w.engine.meters[1].maximum, places=5)

    def test_fixed_window(self):
        for rate in (32000, 44100, 48000, 88200, 96000, 176400, 192000):
            e = Engine(rate, None, [["A", "Fast", 1]])
            self.assertEqual(e.size, 16384)
            self.assertEqual(e.packet, rate // 50)
            self.assertEqual(e.spectrogram.hop, round(rate * 0.04))
            for i in range(6):
                e.feed(tone(rate))
            self.assertEqual(e.ticks, 6)
            self.assertEqual(
                e.spectrogram.sequence, 1 + (6 * e.n - 16384) // e.spectrogram.hop
            )
            np.testing.assert_allclose(e.buffer, np.tile(tone(rate), 6)[-16384:])
            self.assertAlmostEqual(db(e.avg.sum()), -23.01, delta=0.06)
        w = field.Field(True)
        w.put("plot", {**w.opts, "RTA window": "Quick"})
        w.close()
        w = field.Field(True)
        self.addCleanup(w.close)
        self.assertEqual(w.engine.size, 16384)
        self.assertNotIn("RTA window", w.opts)
        w.settingsBtn.click()
        self.assertFalse(
            any(
                c.accessibleName() == "RTA window"
                for c in w.graphPanel.findChildren(QComboBox)
            )
        )
        w.graphPanel.findChild(QPushButton).click()
        self.assertIsNone(w.graphPanel)
