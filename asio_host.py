# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows ASIO lives in its own process. The default PortAudio DLL and its
worker remain usable even when a vendor's driver never returns from discovery.
"""

from concurrent.futures import ThreadPoolExecutor
import multiprocessing
import os
import queue
import threading
import time

from audio_input import AudioInput, InputPackets


def serve(connection):
    os.environ["SD_ENABLE_ASIO"] = "1"
    audio = AudioInput(asio=True)
    try:
        devices = audio._devices(False)
        connection.send((devices, audio.unavailable))
        while True:
            request = connection.recv()
            if request is None:
                break
            device, maximum, ch, rate, block = request
            packets = InputPackets(ch, rate)
            try:
                audio._open(packets, device, maximum, block)
                connection.send("started")
                while not connection.poll():
                    try:
                        packet = packets.get(timeout=0.04)
                    except queue.Empty:
                        continue
                    connection.send((packets.arrived, packet))
                if connection.recv() != "stop":
                    break
            finally:
                packets.retired = True
                audio._close()
            connection.send("stopped")
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        connection.send(str(exc))
    finally:
        connection.close()
        # Probe, streams and COM all live on this process's main thread.
        if getattr(audio._driver, "_initialized", 0):
            audio._driver._terminate()


class AsioHost:
    def __init__(self, target=serve, timeout=12):
        self.target = target
        self.timeout = timeout
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="Field ASIO discovery")
        self.process = None
        self.exiting = threading.Event()

    def scan(self):
        return self.worker.submit(self._discover)

    def _discover(self):
        self._shutdown()
        if self.exiting.is_set():
            return [], []
        context = multiprocessing.get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(target=self.target, args=(child,), daemon=True)
        self.process.start()
        child.close()
        try:
            result = self._wait()
            if isinstance(result, str):
                raise RuntimeError(result)
            return result
        except Exception:
            self._shutdown()
            raise

    def _wait(self):
        deadline = time.monotonic() + self.timeout
        while not self.pipe.poll(0.1):
            if self.exiting.is_set() or time.monotonic() >= deadline:
                raise TimeoutError("ASIO driver did not respond. Refresh to retry.")
        return self.pipe.recv()

    def open(self, packets, device, maximum, block):
        # Called on the audio worker, after discovery has completed.
        if not self.process or not self.process.is_alive():
            raise RuntimeError("ASIO unavailable. Refresh to retry.")
        try:
            self.pipe.send((device, maximum, packets.ch, packets.rate, block))
            result = self._wait()
            if result != "started":
                raise RuntimeError(str(result))
            self.reader = threading.Thread(
                target=self._receive, args=(packets,), daemon=True
            )
            self.reader.start()
        except Exception:
            self._shutdown()
            raise

    def _receive(self, packets):
        try:
            while True:
                result = self.pipe.recv()
                if isinstance(result, str):
                    return
                arrived, packet = result
                if not packets.retired:
                    packets.arrived = arrived
                    try:
                        packets.put_nowait(packet)
                    except queue.Full:
                        pass  # sequence breaks are handled by the same gap detector
        except (EOFError, OSError):
            return

    def close(self):
        try:
            self.pipe.send("stop")
            self.reader.join(timeout=2)
            if self.reader.is_alive():
                self._shutdown()
        except (EOFError, OSError):
            self._shutdown()

    def _shutdown(self):
        if self.process is None:
            return
        try:
            self.pipe.send(None)
        except (EOFError, OSError):
            pass
        self.process.join(timeout=0.5)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=1)
        self.pipe.close()
        self.process = None

    def dispose(self):
        self.exiting.set()
        self.worker.submit(self._shutdown)
        self.worker.shutdown(wait=False)
