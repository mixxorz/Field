# SPDX-License-Identifier: GPL-3.0-or-later
"""File-backed, unclocked PortAudio integration test. Never uses real devices."""

import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    file = Path(tmp) / "stereo.raw"
    conf = Path(tmp) / "alsa.conf"
    file.write_bytes(
        b"".join(
            struct.pack("<ff", 0, 0.1 * math.sin(2 * math.pi * 1000 * i / 44100))
            for i in range(44100)
        )
        * 10
    )
    conf.write_text(
        f'pcm.null {{type null}}\npcm.!default {{type file slave.pcm null file "/dev/null" infile "{file}" format raw}}\n'
    )
    cmd = [sys.argv[1], "--audio-worker", "regular"]
    env = dict(os.environ, ALSA_CONFIG_PATH=str(conf))
    devices = json.loads(subprocess.check_output(cmd, env=env, timeout=20))
    dev = next(d for d in devices if d["name"].endswith(" / default"))
    assert dev["channels"] >= 2
    with subprocess.Popen(
        cmd + [json.dumps(dev), "1"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as p:
        try:
            assert p.stdout.readline() == b"READY\n"
            count = dev["rate"] // 50
            blocks = []
            for i in range(10):
                seq, t0, bad = struct.unpack("<QdB", p.stdout.read(17))
                samples = struct.unpack(f"<{count}f", p.stdout.read(4 * count))
                assert seq == i + 1 and t0 > 0
                if not bad:
                    blocks.extend(samples)
            rms = 10 * math.log10(sum(x * x for x in blocks) / len(blocks))
            assert abs(rms + 23.01) < 0.2, rms
            print("Channel 2 callback dBFS", rms)
        finally:
            p.stdin.close()
            p.stdout.close()
            p.wait(timeout=5)
