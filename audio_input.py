# SPDX-License-Identifier: GPL-3.0-or-later
"""Serialized PortAudio access. Only the callback copies samples."""

from concurrent.futures import ThreadPoolExecutor
import queue
import time


def channel(data, ch):
    if data.ndim != 2 or not 0 <= ch < data.shape[1]:
        raise ValueError("Invalid channel")
    return data[:, ch].copy()


class InputPackets(queue.Queue):
    """One callback target per stream. Never call Qt from the audio thread."""

    def __init__(self, ch, rate):
        super().__init__(160)  # retain 3.2 seconds across UI stalls
        self.ch = ch
        self.rate = rate
        self.arrived = time.monotonic()
        self.origin = None
        self.sequence = 0
        self.retired = False

    def callback(self, data, frames, timing, status):
        if self.retired:
            return
        if self.origin is None:
            self.origin = time.time() - timing.currentTime
        self.arrived = time.monotonic()
        self.sequence += 1
        timestamp = (
            self.origin + timing.inputBufferAdcTime + frames / self.rate
            if timing.inputBufferAdcTime > 0
            else time.time()
        )
        try:
            self.put_nowait(
                (timestamp, channel(data, self.ch), bool(status), self.sequence)
            )
        except queue.Full:
            pass


class AudioInput:
    """One worker per window. Only the newest request can deliver a result."""

    def __init__(self, driver=None):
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
        self._worker.shutdown(wait=False)

    def _devices(self, refresh):
        if self._driver is None:
            # Import initializes PortAudio and can itself stall on device probing.
            import sounddevice

            self._driver = sounddevice
        sd = self._driver
        if refresh and hasattr(sd, "_terminate"):
            if sd._initialized:
                sd._terminate()
            sd._initialize()
        devices = []
        for d in sd.query_devices():
            channels = d["max_input_channels"]
            if not channels:
                continue
            rate = int(d["default_samplerate"])
            if rate in (32000, 44100, 48000, 88200, 96000, 176400, 192000):
                name = sd.query_hostapis(d["hostapi"])["name"] + " / " + d["name"]
                devices.append((name, (d["index"], channels, rate)))
        return devices

    def _open(self, packets, device, maximum, block):
        sd = self._driver
        count = packets.ch + 1
        settings = dict(device=device, samplerate=packets.rate, dtype="float32")
        if hasattr(sd, "check_input_settings"):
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
        if stream is not None:
            try:
                stream.abort()
            finally:
                stream.close()
