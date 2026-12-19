"""Integration with ALSA's file plugin. The null device runs without a real-time clock."""

import os, sys, tempfile, time, subprocess
from pathlib import Path
import numpy as np

if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / "tone.raw"
        sr = 44100
        np.column_stack(
            (np.zeros(5 * sr), 0.1 * np.sin(2 * np.pi * 1000 * np.arange(5 * sr) / sr))
        ).astype("float32").tofile(audio)
        conf = Path(tmp) / "alsa.conf"
        conf.write_text(
            'pcm.null {type null}\npcm.!default {type file slave.pcm null file "/dev/null" infile "'
            + str(audio)
            + '" format raw}\n'
        )
        subprocess.run(
            [sys.executable, __file__, "child"],
            env=dict(
                os.environ,
                ALSA_CONFIG_PATH=str(conf),
                XDG_CONFIG_HOME=tmp,
                QT_QPA_PLATFORM="offscreen",
            ),
            timeout=18,
            check=True,
        )
else:
    import field
    from PySide6.QtTest import QTest

    app = field.QApplication([])
    w = field.Field()

    def fail(msg):
        raise RuntimeError(msg)

    w.warn = fail
    for _ in range(200):
        if w.driverReady:
            break
        QTest.qWait(10)
    assert w.driverReady
    assert w.index == 0
    w.ch.setCurrentIndex(1)
    w.run.click()
    # The virtual sound card runs at memory speed. Check its first second.
    packets = [w.pending.get(timeout=2) for i in range(w.rate // w.engine.packet)]
    w.run.click()
    for t, x, bad, seq in packets:
        print(
            "block",
            seq,
            "peak",
            np.max(abs(x)),
            "rms",
            field.db(np.mean(x * x)),
            flush=True,
        )
        w.consume(t, x)
    print(
        "rate",
        w.rate,
        "A Slow",
        w.engine.meters[0].value,
        "Z RMS",
        field.db(w.engine.power["Z"]),
        flush=True,
    )
    assert abs(field.db(w.engine.power["Z"]) + 23.01) < 0.2
    assert abs(w.engine.centers[w.engine.avg.argmax()] - 1000) < 1
    # Exercise the device selector with a real PortAudio callback in flight.
    w.show()
    for _ in range(3):
        for _ in range(150):
            if w.run.isEnabled():
                break
            QTest.qWait(10)
        assert w.run.isEnabled() and w.ch.currentIndex() == 1
        w.run.click()
        assert w.pending.get(timeout=2)[3] == 1
        w.device.setCurrentIndex(w.device.count() - 1)
        assert w.index is None and w.audio.packets is None and not w.timer.isActive()
        w.run.click()
        QTest.qWait(250)
        assert w.engine.ticks and w.status.text() == "DEMO"
        w.device.setCurrentIndex(0)
        assert w.index == 0 and not w.timer.isActive()
    w.close()
    print(
        "PASS: PortAudio ALSA file-backed stereo stream, Field Start/Stop and channel 2 callback"
    )
