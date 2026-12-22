# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline only: run with PYTHONPATH pointing at the 78ceb11 reference checkout."""

from pathlib import Path
import json, numpy as np
from PySide6.QtCore import QSettings
from engine import Engine
from field import key
from reports import Log

from scipy import fft, signal


def weighted_levels(audio, fs):
    """Offline oracle. Compute the FIR by FFT exponentiation, then filter whole vectors."""
    def detector(corners, tau):
        poles = np.exp(-2 * np.pi * np.array(corners) / fs)
        zeros = np.ones(len(poles) - 2)
        omega = np.pi * (np.arange(128) + 0.5) / 128
        f = omega * fs / (2 * np.pi)
        target = f ** len(zeros) / np.prod(np.hypot(f[:, None], corners), axis=1)
        base = signal.freqz_zpk(zeros, poles, 1, worN=omega)[1]
        log_h = fft.dct(np.log(target / abs(base))) / len(omega)
        log_h[0] = 0  # normalize after truncation
        fir = fft.ifft(np.exp(fft.fft(log_h[:17], 512))).real[:17]
        ref = [2*np.pi*1000/fs]
        gain = abs(signal.freqz_zpk(zeros, poles, 1, worN=ref)[1][0]
                   * signal.freqz(fir, worN=ref)[1][0])
        y = signal.lfilter(fir / gain, [1], audio)
        for i, pole in enumerate(poles):
            y = signal.lfilter([1, -1] if i < len(zeros) else [1], [1, -pole], y)
        decay = np.exp(-1 / (fs * tau))
        energy = signal.lfilter([1-decay], [1, -decay], y*y)
        return 120 + 10*np.log10(energy[fs//10-1::fs//10]), 120 + 10*np.log10(np.mean(y*y))

    c = [20.598997]*2 + [12194.217]*2
    slow, leq = detector([107.65265, 737.86223] + c, 1.)
    fast, _ = detector(c, .125)
    doses = [100/288000 * np.sum(2 ** ((slow[slow >= limit] - ref)/step))
             for limit, ref, step in [(80, 85, 3), (90, 90, 5)]]
    return [slow[-1], fast[-1], leq, *doses]


weighted = {}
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
    weighted[rate] = weighted_levels(audio, rate)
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
(root / "weighted.json").write_text(json.dumps(weighted, indent=2) + "\n")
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
