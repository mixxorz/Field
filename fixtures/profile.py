# SPDX-License-Identifier: GPL-3.0-or-later
"""Release-mode GPUI comparison on a disposable runner. Never opens a mic."""

import os
import platform
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

import psutil

ROOT = Path.cwd()
WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
EXE = "field.exe" if WIN else "field"
TRIPLE = (
    subprocess.check_output(["rustc", "-vV"], text=True).split("host: ")[1].split()[0]
)


def instrument(tree):
    """Add identical paint timestamps to two throwaway source copies."""
    file = tree / "src/ui.rs"
    text = file.read_text(encoding="utf-8")

    def edit(old, new):
        nonlocal text
        assert text.count(old) == 1, old
        text = text.replace(old, new)

    edit(
        "        l.error = error;",
        """        l.error = error;
        let seconds = std::env::var("SPAN").unwrap().parse::<usize>().unwrap();
        l.prefs.data["plot"]["History s"]=json!(seconds);
        if demo {
            let mut seed = Engine::new(48000, defaults(), Some(120.));
            let mut rng=21;
            for i in 0..220 { seed.packet(&crate::live::synthetic(i*960,&mut rng)).unwrap(); }
            let h=&mut l.e.history;
            for i in 0..7501 {
                h.rows.push_back(seed.history.rows[i % seed.history.rows.len()].to_vec().into());
            }
            h.seq=7501;
            l.start_profile_clock();
        }""",
    )
    edit(
        "        let size = w.viewport_size();",
        """        let stamp=now();
        let samples=self.l.e.elapsed;
        let seq=self.l.e.history.seq;
        let paint=Instant::now();
        let size = w.viewport_size();""",
    )
    edit(
        "        let _ = s.update(",
        """        let timer=Instant::now();
        let _ = s.update(""",
    )
    edit(
        "        f.rect(rect, 0x030404);",
        """        f.raster_us=timer.elapsed().as_micros();
        f.rect(rect, 0x030404);""",
    )
    edit(
        "fn paint(self, w: &mut Window, cx: &mut App) {",
        "fn paint(self, w: &mut Window, cx: &mut App) ->u128 {let mut image_us=0;",
    )
    edit(
        "Paint::Image(r, image) => {",
        "Paint::Image(r, image) => {let image_time=Instant::now();",
    )
    edit(
        "Corners::default(), image, 0, false);",
        "Corners::default(), image, 0, false);image_us=image_time.elapsed().as_micros();",
    )
    edit("    }\n}\npub struct Ui {", "    image_us}\n}\npub struct Ui {")
    edit("struct Frame {", "struct Frame {\n    raster_us:u128,")
    edit(
        "move |_, _, w, cx| f.paint(w, cx)",
        """move |_, _, w, cx| {
        use std::io::Write;
        let raster=f.raster_us;
        let submit=Instant::now();
        let image_us=f.paint(w,cx);
        let draw=submit.elapsed().as_micros();
        let total=paint.elapsed().as_micros();
        thread_local! {static TRACE:std::cell::RefCell<std::fs::File>=
            std::cell::RefCell::new(std::fs::File::create("frames").unwrap());}
        TRACE.with(|out| writeln!(out.borrow_mut(),"{stamp} {samples} {seq} {raster} {draw} {total} {image_us} {}",w.scale_factor()).unwrap());
    }""",
    )
    file.write_text(text, encoding="utf-8")
    with (tree / "src/live.rs").open("a", encoding="utf-8") as out:
        out.write(
            "\nimpl Live { pub fn start_profile_clock(&mut self) { self.started=Instant::now(); self.origin=crate::report::now(); }}\n"
        )


def build(folder, source):
    folder.mkdir()
    for path in ("src", "fonts", "icons"):
        shutil.copytree(source / path, folder / path)
    for path in ("Cargo.toml", "Cargo.lock", "build.rs"):
        shutil.copy(source / path, folder)
    instrument(folder)
    if WIN:
        import win_trace
        win_trace.trace_backend(folder)
    env = dict(os.environ, CARGO_TARGET_DIR=str(ROOT / "target"))
    if WIN:
        env["CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS"] = (
            "-C target-feature=+crt-static"
        )
    subprocess.run(
        ["cargo", "build", "--locked", "--release", "--target", TRIPLE],
        cwd=folder,
        env=env,
        check=True,
    )
    shutil.copy(ROOT / "target" / TRIPLE / "release" / EXE, folder)
    if WIN:
        for dll in ("portaudio.dll", "FieldASIO.dll"):
            shutil.copy(ROOT / "dist/Field" / dll, folder)
    if MAC:
        shutil.copy(ROOT / "dist/Field.app/Contents/MacOS/libportaudio.2.dylib", folder)
    return folder / EXE


def sample(process):
    cpu, rss = 0, 0
    children = process.children(recursive=True)
    for p in [process, *children]:
        try:
            with p.oneshot():
                times = p.cpu_times()
                cpu += times.user + times.system
                rss += p.memory_info().rss
        except psutil.NoSuchProcess:
            pass
    return cpu, rss / 1048576, len(children)


def run(name, exe, span, live, tmp, mode=0, omit=""):
    env = dict(
        os.environ,
        SPAN=str(span), MODE=str(mode), OMIT=omit,
        XDG_CONFIG_HOME=str(tmp),
        FIELD_WIDTH="960",
        FIELD_HEIGHT="640",
    )
    log = tmp / "frames"
    process = subprocess.Popen([exe] + (["--demo"] if live else []), env=env, cwd=tmp)
    try:
        p = psutil.Process(process.pid)
        for _ in range(200):
            if log.exists():
                break
            assert process.poll() is None, process.returncode
            time.sleep(0.05)
        time.sleep(5 if live else 3)
        cpu, mem, count = sample(p)
        if WIN:
            tid = int((tmp / "ui_tid").read_text())
            def ui_cpu():
                t = next(t for t in p.threads() if t.id == tid)
                return t.user_time + t.system_time
            initial = ui_cpu()
        if WIN and (not live or mode == 1):
            print("GPUI adapter", (tmp / "adapter").read_text(), flush=True)
        start = time.time()
        for _ in range(32 if live else 16):
            time.sleep(0.25)
            end_cpu, rss, kids = sample(p)
            mem, count = max(mem, rss), max(count, kids)
        end = time.time()
        if WIN:
            print("UI thread CPU%", round((ui_cpu() - initial) * 100 / (end-start), 2))
        assert process.poll() is None
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
    if WIN:
        import win_trace
        win_trace.summary(tmp, start, end, name, mode, omit)
    rows = [
        list(map(float, r.split()))
        for r in log.read_text(encoding="ascii").splitlines()
        if len(r.split()) == 8
    ]
    data = [r for r in rows if start <= r[0] < end]
    dt = end - start
    print(
        "PROFILE",
        name,
        "live" if live else "idle",
        span,
        "DPR",
        rows[0][-1],
        "CPU%",
        round(100 * (end_cpu - cpu) / dt, 2),
        "MiB",
        round(mem, 1),
        "children",
        count,
        "paints/s",
        round(len(data) / dt, 1),
        end=" ",
    )
    if live and omit != "notify":
        assert len(data) > 3
        fresh = [data[0]] + [b for a, b in zip(data, data[1:]) if b[1] != a[1]]
        intervals = [1000 * (b[0] - a[0]) for a, b in zip(fresh, fresh[1:])]
        print(
            "fresh/s",
            round(len(fresh) / dt, 1),
            "rows/s",
            round(len(set(r[2] for r in data)) / dt, 1),
            "p50/p95_ms",
            round(statistics.median(intervals), 2),
            round(statistics.quantiles(intervals, n=20)[-1], 2),
            "mean_us_raster/draw/total/image",
            *[round(statistics.mean(r[i] for r in data)) for i in (3, 4, 5, 6)],
            "median_us_changed_raster",
            round(statistics.median([r[3] for r in data if r[3] > 5] or [0])),
            flush=True
        )
    else:
        print(flush=True)


if __name__ == "__main__":
    assert os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
    print(platform.platform())
    with tempfile.TemporaryDirectory() as place:
        dest = Path(place)
        apps = {
            "before": build(dest / "before", ROOT / "profile-ref"),
            "after": build(dest / "after", ROOT),
        }
        if WIN:
            with tempfile.TemporaryDirectory() as tmp:
                env = dict(os.environ, MODE="0", OMIT="parity", FIELD_WIDTH="960",
                           FIELD_HEIGHT="640", SPAN="4")
                subprocess.run([apps["after"], "--demo"], cwd=tmp, env=env, check=True, timeout=40)
                print("Same frozen scene:", (Path(tmp) / "parity").read_text(), flush=True)
            for mode, omit in [(1,""), (2,""), (3,""), (0,"notify"), (0,"scene"), (0,"image"), (0,"paths"), (0,"boxes"), (0,"trim"), (0,"text"), (0,"")]:
                with tempfile.TemporaryDirectory() as tmp:
                    run("view-"+str(mode)+"-omit-"+omit, apps["after"], 4, True, Path(tmp), mode, omit)
        for live, span in [(False, 4), (True, 4), (True, 300)]:
            for name in ("before", "after", "after", "before"):
                with tempfile.TemporaryDirectory() as tmp:
                    run(name, apps[name], span, live, Path(tmp))
