# SPDX-License-Identifier: GPL-3.0-or-later
"""Install locked third-party runtime wheels locally, outside the application."""

from pathlib import Path
import hashlib, os, platform, subprocess, sys, venv

if sys.version_info[:2] != (3, 12):
    raise SystemExit("Field requires Python 3.12")
source = Path(__file__).resolve().parents[1]
meta = source.parent
target = (meta / "target.txt").read_text().strip()
if platform.machine().lower() != target:
    raise SystemExit("Use a matching Python architecture: " + target)
lock = meta / "runtime.txt"
cache = (
    Path(
        os.environ.get("FIELD_SMOKE_DIR")
        if "--smoke" in sys.argv and os.environ.get("FIELD_SMOKE_DIR")
        else os.environ.get(
            "LOCALAPPDATA", os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")
        )
    )
    / "Field"
    / hashlib.sha256(lock.read_bytes()).hexdigest()[:16]
)
python = cache / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
ready = cache / "installed"
if not ready.exists() or not python.exists():
    print("Setting up Field's runtime for this user...", flush=True)
    venv.create(cache, with_pip=True)
    subprocess.run(
        [
            python,
            "-m",
            "pip",
            "install",
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            lock,
        ],
        check=True,
    )
    subprocess.run([python, "-m", "pip", "check"], check=True)
    ready.touch()
os.environ.pop("PYTHONPATH", None)
os.environ["PYTHONNOUSERSITE"] = "1"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
if "--smoke" in sys.argv and "FIELD_SMOKE_DIR" in os.environ:
    os.chdir(os.environ["FIELD_SMOKE_DIR"])
raise SystemExit(subprocess.call([python, source / "field.py", *sys.argv[1:]]))
