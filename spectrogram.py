# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from Open Sound Meter, Copyright (C) 2019–2021 Pavel Smokotnin.
# Field modifications through 2026-12-20. See upstream/chart and PROVENANCE.md.
"""Sample-timed spectrum history, independent of the live RTA and SPL detectors."""

from collections import deque
from functools import lru_cache
from scipy.sparse import csr_matrix
import numpy as np

FFT_SIZE = 16384
HOP_MS = 40
HOP_SECONDS = HOP_MS / 1000
MAX_HISTORY = 300


def frame_count(seconds):
    """Count frame centers inside the closed time interval, including now."""
    return seconds * 1000 // HOP_MS + 1


DEFAULT_LEVELS = (-66, -30)
# Black through blue, cyan, green and amber to red, at 5% intervals.
COLORS = np.array(
    [
        (0, 0, 0),
        (0, 0, 82),
        (0, 0, 163),
        (0, 39, 158),
        (0, 76, 153),
        (0, 114, 153),
        (0, 153, 153),
        (0, 171, 142),
        (0, 189, 125),
        (0, 184, 76),
        (0, 179, 30),
        (15, 184, 0),
        (62, 189, 0),
        (110, 194, 0),
        (161, 199, 0),
        (209, 217, 0),
        (235, 210, 0),
        (240, 162, 0),
        (245, 110, 0),
        (250, 56, 0),
        (255, 0, 0),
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


@lru_cache(maxsize=8)
def spectral_weights(rate, ppo):
    """Normalized, overlapping Gaussian power means on the OSM centers."""
    freq = np.fft.rfftfreq(FFT_SIZE, 1 / rate)[:-1]
    starts, centers = group_bins(freq, ppo)
    # Empirical width of 2.25/192 octave at 48 pts/oct. Keep the same
    # overlap at coarser settings so tones between centers remain visible.
    sigma = 0.5625 / ppo
    # Limit the sparse matrix to eight standard deviations. Include the
    # adjacent bins at low frequencies, where a band can be narrower than a bin.
    spread = 2 ** (8 * sigma)
    start = np.maximum(1, np.searchsorted(freq, centers / spread) - 1)
    end = np.minimum(len(freq), np.searchsorted(freq, centers * spread) + 1)
    offsets = np.r_[0, np.cumsum(end - start)]
    bins = np.arange(offsets[-1]) + np.repeat(start - offsets[:-1], end - start)
    distance = (
        np.log2(freq[bins] / np.repeat(centers.astype(float), end - start)) / sigma
    )
    log_weights = -0.5 * distance**2

    # Subtract each row's maximum before exponentiating to avoid underflow.
    def per_row(op, values):
        return np.repeat(op.reduceat(values, offsets[:-1]), end - start)

    weights = np.exp(log_weights - per_row(np.maximum, log_weights))
    weights /= per_row(np.add, weights)
    return (
        starts,
        centers,
        csr_matrix((weights, bins, offsets), shape=(len(centers), len(freq))),
    )


class Spectrogram:
    def __init__(self, rate, ppo=48):
        self.rate = rate
        self.hop = round(rate * HOP_SECONDS)
        self.freq = np.fft.rfftfreq(FFT_SIZE, 1 / rate)[:-1]
        self.window = np.hanning(FFT_SIZE)
        # Normalize tonal power by the coherent gain of the Hann window.
        self.normalization = 1 / np.sum(self.window) ** 2
        self.configure(ppo)

    def configure(self, ppo):
        self.ppo = ppo
        self.starts, self.centers, self.weights = spectral_weights(self.rate, ppo)
        self.frames = deque(maxlen=frame_count(MAX_HISTORY))
        self.pending = np.empty(0)
        self.sequence = 0
        self.correction = None
        self.gain = 1.0

    def gap(self, missing):
        """Keep the hop grid, invalidating every FFT that crosses lost audio."""
        total = len(self.pending) + missing
        count = max(0, (total - FFT_SIZE) // self.hop + 1)
        if count:
            blank = np.full(len(self.centers), np.nan, dtype="f")
            self.frames.extend([blank] * min(count, self.frames.maxlen))
            self.sequence += count
        # A bounded invalid prefix marks partial windows. Never FFT it.
        self.pending = np.full(total - count * self.hop, np.nan)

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
            if np.isnan(samples[0]):
                self.frames.append(np.full(len(self.centers), np.nan, dtype="f"))
                self.sequence += 1
                samples = samples[self.hop :]
                continue
            fft = np.fft.rfft(samples[:FFT_SIZE] * self.window)[:-1]
            power = np.abs(fft) ** 2 * self.normalization * self.gain
            bands = self.weights @ power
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


# Display-only lookup table.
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

    def project(self, rows):
        """Preserve shared-column maxima, interpolate remaining columns in dB."""
        values = rows[:, self.start : self.end]
        if len(self.groups) < len(self.columns):
            values = np.maximum.reduceat(values, self.groups, axis=1)
        left = values.take(self.left, axis=1, mode="clip")
        right = values.take(self.right, axis=1, mode="clip")
        right -= left
        right *= self.frac
        right += left
        return right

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


def color_rows(rows, levels, positions=None):
    """Blend time in dB before clipping or assigning any color."""
    lo, hi = levels
    height = len(rows) if positions is None else len(positions)
    result = np.empty((height, rows.shape[1]), dtype=np.uint32)
    # Bound temporary arrays on large HiDPI displays.
    for i in range(0, height, 64):
        part = slice(i, i + 64)
        if positions is None:
            values = rows[part].copy()
        else:
            pos = positions[part]
            first = pos.astype(np.intp)
            lower = rows[first]
            values = rows[np.minimum(first + 1, len(rows) - 1)]
            values -= lower
            values *= (pos - first).astype(np.float32)[:, None]
            values += lower
        values -= lo
        values *= 10000 / (hi - lo)
        np.rint(values, out=values)
        np.take(_RGB32, values.astype(np.intp), mode="clip", out=result[part])
    return result
