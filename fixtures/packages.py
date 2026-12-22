# SPDX-License-Identifier: GPL-3.0-or-later
"""Unmodified application packages on the same ephemeral GitHub runner."""
import ctypes as ct
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import psutil

assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
win = sys.platform == "win32"


def tree(root):
    total = rss = children = 0
    for p in [root, *root.children(recursive=True)]:
        try:
            t = p.cpu_times()
            total += t.user + t.system
            rss += p.memory_info().rss
            children += int(p != root)
        except psutil.NoSuchProcess:
            if p == root:
                raise
    return total, rss / 1048576, children


def dimensions():
    if win:
        from ctypes.wintypes import RECT
        user = ct.windll.user32
        user.SetProcessDPIAware()
        rect = RECT()
        assert user.SystemParametersInfoW(48, 0, ct.byref(rect), 0)
        scale = user.GetDpiForSystem() / 96
        print("Display scale", scale)
        return int((rect.right - rect.left) / scale), int((rect.bottom - rect.top) / scale)
    # Match Qt's availableSize() clamp to the primary Mac screen.
    out = subprocess.check_output(["swift", "-e",
        "import AppKit; let s = NSScreen.main!; print(Int(s.visibleFrame.width), Int(s.visibleFrame.height), s.backingScaleFactor)"
    ], text=True)
    w, h, scale = out.strip().split()
    print("Display scale", scale)
    return int(w), int(h)


def compare(name, exe):
    width, height = dimensions()
    env = dict(os.environ, FIELD_WIDTH=str(min(1320, width - 8)),
               FIELD_HEIGHT=str(min(900, height - 40)))
    print("Target size", env["FIELD_WIDTH"], env["FIELD_HEIGHT"])
    for view in ["idle", "live"]:
        with tempfile.TemporaryDirectory() as path:
            env["XDG_CONFIG_HOME"] = path
            proc = subprocess.Popen([exe] + (["--demo"] if view == "live" else []), env=env)
            try:
                root = psutil.Process(proc.pid)
                time.sleep(9)
                start = time.monotonic()
                cpu, peak, children = tree(root)
                for _ in range(48):
                    time.sleep(0.25)
                    t, rss, n = tree(root)
                    peak, children = max(peak, rss), max(children, n)
                assert proc.poll() is None
                print("PACKAGE", name, view, "tree CPU %", round(100 * (t - cpu) / (time.monotonic() - start), 2),
                      "peak MiB", round(peak, 1), "children", children, flush=True)
            finally:
                proc.terminate()
                proc.wait(timeout=10)


if win:
    compare(sys.argv[1], Path(sys.argv[2]))
else:
    for folder in ["original", "out"]:
        app = Path(folder) / "Field.app"
        print(folder, "installed bytes", sum(f.stat().st_size for f in app.rglob("*")
                                              if f.is_file() and not f.is_symlink()))
        compare(folder, app / "Contents/MacOS/Field")
