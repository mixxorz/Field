# SPDX-License-Identifier: GPL-3.0-or-later
"""Side-by-side packaged Demo sanity check on disposable macOS runners."""

import os, subprocess, time, tempfile
from pathlib import Path

assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"


def sample(pid):
    line = subprocess.check_output(
        ["ps", "-o", "time=,rss=", "-p", str(pid)], text=True
    )
    cpu, rss = line.split()
    return (
        sum(float(s) * 60**i for i, s in enumerate(cpu.split(":")[::-1])),
        int(rss) / 1024,
    )


for root in ["original", "out"]:
    app = Path(root) / "Field.app"
    print(
        root,
        "installed bytes",
        sum(
            f.stat().st_size
            for f in app.rglob("*")
            if f.is_file() and not f.is_symlink()
        ),
    )
    for view in ["idle", "live"]:
        with tempfile.TemporaryDirectory() as path:
            env = dict(
                os.environ, XDG_CONFIG_HOME=path, FIELD_WIDTH="1320", FIELD_HEIGHT="900"
            )
            config = Path(path) / "Field Audio"
            config.mkdir()
            (config / "Field.ini").write_text(
                '[General]\nplot="{\\"Floor\\": -66, \\"Ceiling\\": -30, \\"History s\\": 4}"\n'
            )
            p = subprocess.Popen(
                [app / "Contents/MacOS/Field"] + (["--demo"] if view == "live" else []),
                env=env,
            )
            try:
                time.sleep(9)
                start = time.monotonic()
                t0, rss = sample(p.pid)
                for _ in range(16):
                    time.sleep(0.5)
                    t, r = sample(p.pid)
                    rss = max(rss, r)
                print(
                    root,
                    view,
                    "CPU % of one core",
                    round((t - t0) * 100 / (time.monotonic() - start), 1),
                    "max sampled RSS MiB",
                    round(rss, 1),
                    flush=True,
                )
            finally:
                p.terminate()
                p.wait(timeout=10)
