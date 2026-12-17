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

    app = field.QApplication([])
    w = field.Field()

    def fail(msg):
        raise RuntimeError(msg)

    w.warn = fail
    print("ALSA devices", field.sd.query_devices(), flush=True)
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
    w.close()
    print(
        "PASS: PortAudio ALSA file-backed stereo stream, Field Start/Stop and channel 2 callback"
    )
