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


DEFAULT_LEVELS = (-66, -30)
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
        self.pending = np.empty(0)
        self.configure(ppo)

    def configure(self, ppo):
        self.ppo = ppo
        self.starts, self.centers = group_bins(self.freq, ppo)
        self.frames = deque(maxlen=frame_count(MAX_HISTORY))
        # Rebanding invalidates previous rows, not the audio waiting for the next hop.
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


def raster(rows, centers, width, top, levels):
    """Interpolate OSM vertex colors in log Hz before vertical Qt filtering."""
    rgb = color_map(rows, levels)
    axis = np.linspace(np.log(20.0), np.log(top), width)
    positions = np.interp(axis, np.log(centers.astype(float)), np.arange(len(centers)))
    left = positions.astype(int)
    right = np.minimum(left + 1, len(centers) - 1)
    frac = (positions - left).astype(np.float32)[None, :, None]
    return np.ascontiguousarray(
        np.rint(rgb.take(left, axis=1) * (1 - frac) + rgb.take(right, axis=1) * frac),
        dtype=np.uint8,
    )
