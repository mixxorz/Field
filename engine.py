# /**
# *  OSM
# *  Copyright (C) 2022  Pavel Smokotnin
#
# *  This program is free software: you can redistribute it and/or modify
# *  it under the terms of the GNU General Public License as published by
# *  the Free Software Foundation, either version 3 of the License, or
# *  (at your option) any later version.
#
# *  This program is distributed in the hope that it will be useful,
# *  but WITHOUT ANY WARRANTY; without even the implied warranty of
# *  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# *  GNU General Public License for more details.
#
# *  You should have received a copy of the GNU General Public License
# *  along with this program.  If not, see <http://www.gnu.org/licenses/>.
# */
# Field, modified 2026-12-15. Port of OSM weighting.cpp, leq.cpp and meter.cpp.
from collections import deque
from osm_sections import sections
from spectrogram import Spectrogram
import numpy as np
from scipy.signal import sosfilt, freqz_sos


def db(p):
    return 10 * np.log10(np.maximum(p, 1e-20))


def weighting(rate, curve):
    if curve not in ("A", "C") or rate not in sections:
        raise ValueError("Unsupported weighting or rate")
    sos = np.array(sections[rate][: 4 if curve == "A" else 2], dtype=float)
    sos[0, :3] /= abs(freqz_sos(sos, worN=[1000], fs=rate)[1][0])
    return sos


class Window:
    def __init__(self, seconds):
        if not 1 <= seconds <= 7200:
            raise ValueError("Invalid duration")
        self.capacity = int(seconds * 10)
        self.data = deque(maxlen=self.capacity)
        self.total = 0.0

    def push(self, p):
        if not np.isfinite(p) or p < 0:
            raise ValueError("Invalid energy")
        if len(self.data) == self.capacity:
            self.total -= self.data[0]
        self.data.append(p)
        self.total += p
        if len(self.data) == 1 or self.total < 1e-12:
            self.total = sum(self.data)
        return db(self.total / len(self.data))


class Meter:
    def __init__(self, spec):
        self.curve, self.mode, minutes = spec
        self.window = Window(minutes * 60)
        self.maximum = -np.inf
        self.preview_maximum = -np.inf
        self.value = None
        self.dose = 0.0

    def update(self, engine):
        m = self.mode
        offset = engine.offset
        if m in ("NIOSH", "OSHA PEL"):
            if offset is None or engine.over:
                return
            a = engine.level["A", "Slow"] + offset
            threshold, criterion, exchange = (
                (80, 85, 3) if m == "NIOSH" else (90, 90, 5)
            )
            if a >= threshold:
                self.dose += 100 / 288000 * 2 ** ((a - criterion) / exchange)
            self.value = self.dose
        else:
            v = (
                self.window.push(engine.power[self.curve])
                if m == "Leq"
                else engine.level[self.curve, m]
            )
            self.value = v + (offset or 0)
        self.maximum = max(self.maximum, self.value)


class Engine:
    def __init__(self, rate, offset, specs, *, spectrogram=None):
        if rate < 32000 or rate > 192000 or rate % 10:
            raise ValueError("Unsupported sample rate")
        self.rate = rate
        self.n = rate // 10
        self.offset = offset
        self.meters = list(map(Meter, specs))
        self.sos = {c: weighting(rate, c) for c in "AC"}
        self.state = {c: np.zeros((len(s), 2)) for c, s in self.sos.items()}
        self.level = {}
        self.power = {}
        self.detector = {}
        self.weights = {}
        for mode, tau in [("Slow", 1.0), ("Fast", 0.125)]:
            k = np.exp(-1 / (rate * tau))
            self.weights[mode] = (
                k**self.n,
                (1 - k) * k ** np.arange(self.n - 1, -1, -1),
            )
        self.ticks = 0
        self.clipped = False
        self.calhistory = deque(maxlen=50)
        self.packet = self.n // 5
        self.pending = np.empty(0)
        self.preview = {}
        self.over = False
        self.spectrogram = spectrogram if spectrogram is not None else Spectrogram(rate)
        self.size = 1 << 14  # Fixed FFT 14 at every input rate.
        self.filled = 0
        self.buffer = np.zeros(self.size)
        self.hann = np.hanning(self.size)
        self.freq = np.fft.rfftfreq(self.size, 1 / self.rate)
        self.normalization = 2 / (self.size * np.sum(self.hann**2))
        self.hold_samples = 0
        self.bands(24)

    def bands(self, b):
        self.resolution = b
        self.centers = 1000 * 2 ** (
            np.arange(
                np.ceil(b * np.log2(0.02)),
                np.floor(b * np.log2(min(20, self.rate / 2000))) + 1,
            )
            / b
        )
        edges = np.r_[self.centers, self.centers[-1] * 2 ** (1 / b)] * 2 ** (-0.5 / b)
        self.bounds = edges * self.size / self.rate + 0.5
        self.avg = None
        self.clear_peaks()

    def clear_peaks(self):
        self.peaks = self.hold_remaining = None

    def set_peak_hold(self, seconds):
        self.hold_samples = round(seconds * self.rate)
        self.clear_peaks()

    def packetize(self, x, average, correction):
        """Return one complete measurement block and its unprocessed FFT tail."""
        x = np.asarray(x, dtype=float)
        if x.shape != (self.packet,) or not np.isfinite(x).all() or np.max(abs(x)) > 16:
            raise ValueError("Invalid audio packet")
        self.pending = np.concatenate((self.pending, x))
        if len(self.pending) == self.n:
            block, self.pending = self.pending, np.empty(0)
            return block, block if self.over else x
        # Wait for the full recovery block before deciding whether to reset.
        if not self.over:
            self.spectrum(x, average, correction)
            self.preview.clear()
            for meter in self.meters:
                key = meter.curve, meter.mode
                if meter.mode not in self.weights or key in self.preview:
                    continue
                # Project from the last committed state. Never mutate the SOS
                # delays, detector, maxima, dose, calibration or log mid-block.
                y = self.pending
                if meter.curve != "Z":
                    y, _ = sosfilt(self.sos[meter.curve], y, zi=self.state[meter.curve])
                decay, weights = self.weights[meter.mode]
                v = self.detector.get(key, 0) * decay ** (len(y) / self.n)
                self.preview[key] = db(v + np.sum(y * y * weights[-len(y) :])) + (
                    self.offset or 0
                )
            # Latch every packet, even when multiple packets share a repaint.
            # Duplicate slots share a detector but reset their maxima separately.
            for meter in self.meters:
                value = self.preview.get((meter.curve, meter.mode))
                if value is not None:
                    meter.preview_maximum = max(meter.preview_maximum, value)
        return None

    def feed(self, x, average="Fast", correction=None, *, tail=None):
        x = np.asarray(x, dtype=float)
        if x.shape != (self.n,) or not np.all(np.isfinite(x)) or np.max(abs(x)) > 16:
            raise ValueError("Invalid audio block")
        self.preview.clear()
        self.over = bool(np.max(abs(x)) >= 0.999)
        self.clipped |= self.over
        for c in "ZAC":
            if c == "Z":
                y = x
            else:
                y, self.state[c] = sosfilt(self.sos[c], x, zi=self.state[c])
            p = y * y
            self.power[c] = np.mean(p)
            self.level[c, "Peak"] = db(np.max(p))
            for mode, (decay, weights) in self.weights.items():
                key = c, mode
                v = self.detector.get(key, 0) * decay + np.sum(p * weights)
                self.detector[key] = v
                self.level[key] = db(v)
        self.calhistory.append((db(self.power["Z"]), db(self.power["A"]), self.over))
        self.ticks += 1
        for m in self.meters:
            m.update(self)
        self.spectrum(x if tail is None else tail, average, correction)

    def spectrum(self, x, average, correction):
        self.spectrogram.feed(x, correction)
        n = len(x)
        # A 100 ms recovery block can exceed the FFT at 176.4 or 192 kHz.
        # Keep n intact for elapsed-time averaging and use only the newest FFT.
        if n >= self.size:
            self.buffer[:] = x[-self.size:]
        else:
            self.buffer[:-n] = self.buffer[n:]
            self.buffer[-n:] = x
        self.filled += n
        if self.filled < self.size:
            return
        power = abs(np.fft.rfft(self.hann * self.buffer)) ** 2 * self.normalization
        if correction is not None:
            power *= 10 ** (np.interp(self.freq, *correction) / 10)
        bands = np.maximum(
            0,
            np.diff(
                np.interp(
                    self.bounds, np.arange(len(power) + 1), np.r_[0, power.cumsum()]
                )
            ),
        )
        self.update_rta(bands, n, average)

    def update_rta(self, bands, n, average):
        """Track raw band power and smooth the live trace on the sample clock."""
        if self.hold_samples:
            if self.peaks is None:
                self.peaks = bands.copy()
                self.hold_remaining = np.full(len(bands), self.hold_samples)
            else:
                # Only the portion of this hop after expiry decays, at 20 dB/s.
                decay = np.maximum(0, n - self.hold_remaining)
                self.peaks *= 10.0 ** (-2 * decay / self.rate)
                refresh = bands >= self.peaks
                self.hold_remaining = np.where(
                    refresh, self.hold_samples, np.maximum(0, self.hold_remaining - n)
                )
                np.maximum(self.peaks, bands, out=self.peaks)
        k = (
            0
            if average == "None"
            else np.exp(-n / (self.rate * {"Fast": 0.125, "Slow": 1.0}[average]))
        )
        self.avg = bands if self.avg is None else k * self.avg + (1 - k) * bands
