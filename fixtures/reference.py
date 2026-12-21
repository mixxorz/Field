# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline only: run with PYTHONPATH pointing at the 78ceb11 reference checkout."""

from pathlib import Path
import json, numpy as np, hashlib
from PySide6.QtCore import QSettings
from engine import Engine
from field import key
from reports import Log

root = Path(__file__).parent
slots = [
    ["A", "Slow", 15],
    ["C", "Fast", 15],
    ["Z", "Peak", 15],
    ["A", "Leq", 60],
    ["A", "NIOSH", 15],
    ["A", "OSHA PEL", 15],
]
rows = []
for rate in (32000, 44100, 48000, 88200, 96000, 176400, 192000):
    e = Engine(rate, 120, slots)
    e.set_peak_hold(1)
    t = np.arange(rate) / rate
    rng = 3
    noise = []
    for _ in t:
        rng = (rng * 1664525 + 1013904223) & 0xFFFFFFFF
        noise.append((rng / 2**32 - 0.5) * 0.02)
    audio = (
        0.07 * np.sin(2 * np.pi * 125 * t) + 0.02 * np.sin(2 * np.pi * 4231 * t) + noise
    )
    for x in np.split(audio, 50):
        pair = e.packetize(x, "Fast", None)
        if pair:
            block, tail = pair
            e.feed(block, tail=tail)
    h = e.spectrogram
    rows.append(
        dict(
            rate=rate,
            values=[m.value for m in e.meters],
            centers=h.centers.tolist(),
            row=h.frames[-1].tolist(),
            avg=e.avg.tolist(),
            peaks=e.peaks.tolist(),
            count=h.sequence,
        )
    )
(root / "reference.json").write_text(
    json.dumps(dict(slots=slots, rows=rows), separators=(",", ":"))
)
name = "ASIO / SoundGrid Ω"
ident = key(name, 43, 48000)
s = QSettings(str(root / "legacy.ini"), QSettings.IniFormat)
for k, v in {
    "meterLayout": 5,
    "slots": slots,
    "plot": {
        "Floor": -83,
        "Ceiling": -22,
        "Grid dB": 8,
        "Top dBFS": 2,
        "History s": 300,
    },
    "channels/" + key(name, 0, 48000): 43,
    "device": name,
    "offset/" + ident: 121.25,
    "profile/" + ident: {"method": "Manual offset", "utc": "2026-12-21"},
    "levelColors": {"0/dB SPL": [85, 100]},
}.items():
    s.setValue(k, json.dumps(v))
s.sync()
p = root / "session.field"
p.unlink(missing_ok=True)
log = Log(
    p,
    dict(
        event="Sound check",
        venue="",
        operator=" ",
        labels=["A · Slow", "LAeq 15 min", "LAeq 60 min"],
        units=["dB SPL"] * 3,
        limit=100,
        device=name,
        cal="CALIBRATED",
        version="Field 0.7",
    ),
)
log.write([1797840000, [100.0, 97.0, 99.0], [False, True, True], False, [1], ""])
log.event(1797840000.05, "GAP · Input discontinuity")
log.write([1797840000.1, [105.0, 101.0, 103.0], [False, True, True], True, [], ""])
log.write([1797840000.2, [97.0, 97.0, 97.0], [False, True, True], False, [], ""])
log.close()
