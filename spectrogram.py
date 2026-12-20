# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from Open Sound Meter, Copyright (C) 2019–2021 Pavel Smokotnin.
# Field modifications 2026-12-15. See upstream/chart and PROVENANCE.md.
"""Sample-timed spectrum history, independent of the live RTA and SPL detectors."""

from collections import deque
import numpy as np

FFT_SIZE = 16384
HOP_MS = 80
HOP_SECONDS = HOP_MS / 1000
MAX_HISTORY = 300


def frame_count(seconds):
    """Count frame centers inside the closed time interval, including now."""
    return seconds * 1000 // HOP_MS + 1


DEFAULT_LEVELS = (-90, -20)
# Equal increments of dB along one fixed dark-to-light ramp.
COLORS = np.array(
    [
        [10, 11, 17],
        [28, 51, 128],
        [20, 128, 180],
        [53, 189, 162],
        [251, 187, 66],
        [255, 251, 221],
    ],
    dtype=np.uint8,
)
STOPS = np.linspace(0.0, 1.0, len(COLORS))


def color_map(values, levels):
    """Clip dBFS to the visible range and interpolate uniformly over the palette."""
    lo, hi = levels
    if not np.isfinite([lo, hi]).all() or lo >= hi:
        raise ValueError("Floor must be lower than ceiling")
    position = np.clip((np.asarray(values, dtype=float) - lo) / (hi - lo), 0.0, 1.0)
    return np.rint(
        np.stack([np.interp(position, STOPS, ch) for ch in COLORS.T], axis=-1)
    ).astype(np.uint8)


def group_bins(freq, ppo):
    """Port of FrequencyBasedSeriesHelper::iterate including skipped empty bands."""
    factor = np.float32(2 ** (1 / ppo))
    last = np.float32(24000 / 2048)
    edge = last * factor
    first = np.searchsorted(freq, last)
    starts = []
    centers = []
    while first < len(freq):
        while edge < freq[first]:
            edge *= factor
        stop = np.searchsorted(freq, edge, side="right")
        starts.append(first)
        centers.append((last + edge) / 2)
        first = stop
        last = edge
        edge *= factor
    return np.asarray(starts), np.array(centers)


class Spectrogram:
    def __init__(self, rate, ppo=48):
        self.rate = rate
        self.hop = round(rate * HOP_SECONDS)
        self.freq = np.fft.rfftfreq(FFT_SIZE, 1 / rate)[:-1]
        self.window = np.hanning(FFT_SIZE)
        self.normalization = 2 / (FFT_SIZE * np.sum(self.window**2))
        self.configure(ppo)

    def configure(self, ppo):
        self.ppo = ppo
        self.starts, self.centers = group_bins(self.freq, ppo)
        self.frames = deque(maxlen=frame_count(MAX_HISTORY))
        self.pending = np.empty(0)
        self.sequence = 0
        self.correction = None
        self.gain = 1.0

    def feed(self, block, correction=None):
        # Audio sample time is authoritative. Avoid stretching time on UI stalls.
        if self.correction is not correction:
            self.correction = correction
            self.gain = (
                1.0
                if correction is None
                else 10 ** (np.interp(self.freq, *correction) / 10)
            )
        samples = np.concatenate((self.pending, block))
        while samples.size >= FFT_SIZE:
            fft = np.fft.rfft(samples[:FFT_SIZE] * self.window)[:-1]
            power = np.abs(fft) ** 2 * self.normalization * self.gain
            bands = np.add.reduceat(power, self.starts)
            self.frames.append(
                (10 * np.log10(np.maximum(1e-16, bands))).astype("float32")
            )
            self.sequence += 1
            samples = samples[self.hop :]
        self.pending = samples.copy()

    def view(self, seconds, back=0):
        end = max(0, len(self.frames) - back)
        start = max(0, end - frame_count(seconds))
        return np.asarray(list(self.frames)[start:end])


# One packed RGB32 lookup per pixel. Include all five palette intervals and
# their midpoints exactly. This table is for display only, never cursor data.
_palette = color_map(np.arange(10001), (0, 10000)).astype(np.uint32)
_RGB32 = 0xFF000000 | (_palette[:, 0] << 16) | (_palette[:, 1] << 8) | _palette[:, 2]


class BandPixels:
    """Project log-frequency measurements onto physical pixel columns."""

    def __init__(self, centers, width, top):
        self.start = np.searchsorted(centers, 20)
        end = np.searchsorted(centers, top, side="right")
        self.end = end
        hz = centers[self.start : end].astype(float)
        self.columns = np.minimum(
            width - 1, (width * np.log(hz / 20) / np.log(top / 20)).astype(int)
        )
        self.groups = np.r_[0, np.flatnonzero(np.diff(self.columns)) + 1]
        anchors = self.columns[self.groups]
        pos = np.interp(np.arange(width), anchors, np.arange(len(anchors)))
        self.left = pos.astype(np.intp)
        self.right = np.minimum(self.left + 1, len(anchors) - 1)
        self.frac = (pos - self.left).astype(np.float32)

    def raster(self, rows, levels):
        # Preserve measured maxima before interpolation and palette clipping.
        values = rows[:, self.start : self.end]
        if len(self.groups) < len(self.columns):
            values = np.maximum.reduceat(values, self.groups, axis=1)
        lo, hi = levels
        values = (values.astype(np.float32) - lo) * (10000 / (hi - lo))
        result = np.empty((len(rows), len(self.left)), dtype=np.uint32)
        # Bound scratch space for large HiDPI histories.
        for i in range(0, len(rows), 32):
            part = values[i : i + 32]
            left = part.take(self.left, axis=1)
            line = part.take(self.right, axis=1)
            line -= left
            line *= self.frac
            line += left
            np.rint(line, out=line)
            np.take(_RGB32, line.astype(np.intp), mode="clip", out=result[i : i + 32])
        return result

    def bands_at(self, pixel, hz, centers):
        # A shared pixel represents its loudest band. In the spaces between
        # anchors the cursor reports the nearest actual frequency, never a blend.
        first, last = np.searchsorted(self.columns, [pixel, pixel + 1]) + self.start
        if first == last:
            first = self.start + np.argmin(
                abs(np.log(centers[self.start : self.end] / hz))
            )
            last = first + 1
        return first, last
