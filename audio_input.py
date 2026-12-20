# SPDX-License-Identifier: GPL-3.0-or-later
"""Serialized PortAudio access. Only the callback copies samples."""

from concurrent.futures import ThreadPoolExecutor
import math
import queue
import time


def channel(data, ch):
    if data.ndim != 2 or not 0 <= ch < data.shape[1]:
        raise ValueError("Invalid channel")
    return data[:, ch].copy()


def asio_registration_hint():
    """Explain an empty host without loading drivers or modifying registration."""
    try:
        import winreg
    except ImportError:
        return ""
    for view, message in (
        (winreg.KEY_WOW64_64KEY, "64-bit ASIO registered but unavailable"),
        (winreg.KEY_WOW64_32KEY, "Only 32-bit ASIO registered"),
    ):
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\ASIO", 0, winreg.KEY_READ | view
            ) as key:
                if winreg.QueryInfoKey(key)[0]:
                    return message
        except FileNotFoundError:
            continue
        except OSError:
            return "Could not check ASIO registration"
    return "No ASIO drivers registered"


class InputPackets(queue.Queue):
    """One callback target per stream. Never call Qt from the audio thread."""

    def __init__(self, ch, rate):
        super().__init__(160)  # retain 3.2 seconds across UI stalls
        self.ch = ch
        self.rate = rate
        self.arrived = time.monotonic()
        self.origin = None
        self.frames = 0
        self.prev_adc = self.prev_current = self.prev_data = None
        self.sequence = 0
        self.dropped = 0
        self.retired = False

    def callback(self, data, frames, timing, status):
        if self.retired:
            return
        now = time.monotonic()
        duration = frames / self.rate
        current, adc = timing.currentTime, timing.inputBufferAdcTime
        # MME can supply zero, or PortAudio's small buffer offset from zero.
        # Never mix a foreign or absent ADC epoch with wall-clock timestamps.
        if not (adc > 0 and -duration <= current - adc <= 2):
            adc = None
        samples = channel(data, self.ch)
        delta = duration
        suspect = False
        if adc is not None and self.prev_adc is not None:
            delta = adc - self.prev_adc
            # Coarse clocks alone are not evidence of repeated samples.
            suspect = (
                delta == 0
                and current == self.prev_current
                and (samples == self.prev_data).all()
            )
        elapsed = now - self.arrived
        gap = (
            bool(status)
            or suspect
            or frames != len(samples)
            or abs(delta - duration) > 0.059
            or (self.sequence and elapsed > duration + 0.25)
        )
        if self.origin is None:
            latency = max(0, current - adc - duration) if adc is not None else 0
            self.origin = time.time() - latency - duration
        elif gap:
            self.origin += max(0, elapsed - duration)
        self.frames += frames
        self.arrived = now
        self.prev_adc, self.prev_current, self.prev_data = adc, current, samples
        self.sequence += 1
        timestamp = self.origin + self.frames / self.rate
        try:
            self.put_nowait((timestamp, samples, bool(gap), self.sequence))
        except queue.Full:
            self.dropped = self.sequence


class AudioInput:
    """One worker per window. Only the newest request can deliver a result."""

    def __init__(self, driver=None, *, asio=False):
        self.asio = asio
        self.remote = None
        self.unavailable = []
        self._driver = driver
        self._stream = None  # accessed on the worker only
        self._worker = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="Field audio"
        )
        self.operation = None
        self.packets = None

    def _request(self, operation, fn, *args):
        self.operation = operation
        self.since = time.monotonic()
        self._future = self._worker.submit(fn, *args)

    def complete(self):
        if not self.operation or not self._future.done():
            return None
        operation = self.operation
        self.operation = None
        return operation, self._future.result()

    def scan(self, refresh):
        self._request("scan", self._devices, refresh)

    def start(self, device, maximum, channel_index, rate, block):
        self.packets = InputPackets(channel_index, rate)
        self._request("open", self._open, self.packets, device, maximum, block)
        return self.packets

    def stop(self):
        if self.packets is not None:
            self.packets.retired = True
            self.packets = None
            # Supersede even a completed open if Qt has not consumed it yet.
            self._request("close", self._close)

    def dispose(self):
        # PortAudio initializes ASIO COM on this worker. Balance it here
        # before sounddevice's main-thread atexit handler runs.
        if self.asio and getattr(self._driver, "_initialized", 0):
            self._worker.submit(self._driver._terminate)
        self._worker.shutdown(wait=False)

    def _devices(self, refresh):
        if self._driver is None:
            # Import initializes PortAudio and can itself stall on device probing.
            import sounddevice

            import sys

            if sys.platform == "win32" and getattr(sys, "frozen", False):
                from pathlib import Path

                suffix = "-asio" if self.asio else ""
                expected = (
                    Path(sys._MEIPASS)
                    / "_sounddevice_data"
                    / "portaudio-binaries"
                    / f"libportaudio64bit{suffix}.dll"
                )
                if Path(sounddevice._libname).resolve() != expected.resolve():
                    raise RuntimeError(
                        "Unexpected PortAudio library. Check your installation."
                    )
            self._driver = sounddevice
        sd = self._driver
        if refresh and hasattr(sd, "_terminate"):
            if sd._initialized:
                sd._terminate()
            sd._initialize()
        if self.asio and not any(h["name"] == "ASIO" for h in sd.query_hostapis()):
            raise RuntimeError("ASIO host unavailable. Check your Field installation.")
        devices = []
        unavailable = []
        for d in sd.query_devices():
            host = sd.query_hostapis(d["hostapi"])["name"]
            if (host == "ASIO") != self.asio:
                continue
            name = host + " / " + d["name"]
            channels = d["max_input_channels"]
            rate = d["default_samplerate"]
            if channels <= 0:
                reason = "No input channels"
            elif not math.isfinite(rate) or rate <= 0:
                reason = "Clock unavailable"
            elif rate not in (32000, 44100, 48000, 88200, 96000, 176400, 192000):
                reason = f"Unsupported rate ({rate:g} Hz)"
            else:
                devices.append((name, (d["index"], channels, int(rate))))
                continue
            if self.asio:
                unavailable.append(f"{name} · {reason}")
        if self.asio and not devices and not unavailable:
            hint = asio_registration_hint()
            if hint:
                unavailable.append(hint)
        self.unavailable = unavailable
        return devices

    def _open(self, packets, device, maximum, block):
        if device < 0:
            self.remote.open(packets, -device - 1, maximum, block)
            self._stream = self.remote
            return
        sd = self._driver
        count = packets.ch + 1
        settings = dict(device=device, samplerate=packets.rate, dtype="float32")
        if self.asio:
            # Exactly one selector per stream channel. The callback receives
            # column zero, while the UI/log/calibration retain the physical index.
            if not 0 <= packets.ch < maximum:
                raise ValueError("Invalid ASIO input")
            packets.selector = sd.AsioSettings(channel_selectors=[packets.ch])
            settings["extra_settings"] = packets.selector
            packets.ch = 0
            count = 1
        elif hasattr(sd, "check_input_settings"):
            for count in dict.fromkeys([count, max(2, count), maximum]):
                if packets.retired:
                    return
                if count > maximum:
                    continue
                try:
                    sd.check_input_settings(channels=count, **settings)
                    break
                except Exception:
                    continue
            else:
                raise RuntimeError(
                    "Unsupported channel layout. Check interface settings."
                )
        if packets.retired:
            return
        settings.update(channels=count, blocksize=block, callback=packets.callback)
        try:
            self._stream = sd.InputStream(latency="low", **settings)
        except sd.PortAudioError:
            if packets.retired:
                return
            self._stream = sd.InputStream(**settings)
        if not packets.retired:
            self._stream.start()
            packets.arrived = time.monotonic()

    def _close(self):
        stream, self._stream = self._stream, None
        if stream is not None and stream is self.remote:
            stream.close()
        elif stream is not None:
            try:
                stream.abort()
            finally:
                stream.close()
