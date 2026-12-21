# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline instrumentation only. Run in a scratch folder with base/ and new/ source copies."""

from pathlib import Path
import os, subprocess, sys, time, tempfile, json, statistics, shutil
import numpy as np

root = Path.cwd()


def patch(path, a, b):
    p = Path(path)
    text = p.read_text()
    assert text.count(a) == 1, a
    p.write_text(text.replace(a, b))


def prepare():
    sys.path.insert(0, str(root / "base"))
    from spectrogram import Spectrogram

    t = np.arange(48000 * 4) / 48000
    k = np.log(32) / 4
    data = (
        0.04 * np.sin(2 * np.pi * 125 * t)
        + 0.012 * np.sin(2 * np.pi * 1000 * t)
        + 0.08
        * np.minimum(1, np.minimum(t, 4 - t) / 0.04)
        * np.sin(2 * np.pi * 250 * np.expm1(k * t) / k)
        + np.random.default_rng(21).normal(0, 1.8e-5, len(t))
    )
    data.tofile("loop")
    spec = Spectrogram(48000)
    for block in np.split(data, 200):
        spec.feed(block)
    np.stack(spec.frames).tofile("rows")
    patch(
        "base/field.py",
        "    w.show()",
        """    import os
    w.resize(960,540)
    w.opts["History s"]=int(os.environ["HISTORY"])
    spec=w.engine.spectrogram
    rows=np.fromfile("rows",np.float32).reshape(-1,len(spec.centers))
    spec.frames.extend(rows[i%len(rows)].copy() for i in range(7501))
    spec.sequence=7501
    w.replay=np.fromfile("loop",np.float64)
    w.t=0
    w.origin=time.time()
    if os.environ["MODE"]=="logging":
        w.begin("capture.field","","","",0)
    w.trace=open('frames','w',buffering=1)
    w.show()
    Path('ready').touch()""",
    )
    patch(
        "base/field.py",
        "                    x = self.synthetic(n)",
        """                    i=self.t%len(self.replay)
                    x=self.replay[i:i+n]
                    self.t+=n""",
    )
    patch(
        "base/plots.py",
        "        a = self.host\n        e = a.engine\n        o = a.opts",
        """        a = self.host
        import time
        a.trace.write(f"{time.time()} {a.t} {a.engine.spectrogram.sequence} {time.time()-a.origin-a.t/48000} {self.devicePixelRatioF()}\\n")
        e = a.engine
        o = a.opts""",
    )
    patch("new/src/live.rs", "    rng: u64,", "    pub replay:Vec<f64>,")
    patch("new/src/live.rs", "            rng: 21,", "            replay:vec![],")
    patch(
        "new/src/live.rs",
        "let x = synthetic(self.expected as usize * 960, &mut self.rng);",
        "let i=self.expected as usize*960%self.replay.len();let x=self.replay[i..i+960].to_vec();",
    )
    patch("new/src/live.rs", "    origin: f64,", "    pub origin: f64,")
    patch(
        "new/src/live.rs",
        "        s.reset();\n        if demo {",
        """        s.reset();
        s.replay=std::fs::read("loop").unwrap().chunks_exact(8).map(|x|f64::from_le_bytes(x.try_into().unwrap())).collect();
        if demo {""",
    )
    patch(
        "new/src/ui.rs",
        "        l.error = error;",
        """        l.error=error;
        l.prefs.data["plot"]["History s"]=json!(std::env::var("HISTORY").unwrap().parse::<usize>().unwrap());
        let h=&mut l.e.history;
        let data=std::fs::read("rows").unwrap();
        let rows=data.chunks_exact(h.centers.len()*4).collect::<Vec<_>>();
        for i in 0..7501{h.rows.push_back(rows[i%rows.len()].chunks_exact(4).map(|x|f32::from_le_bytes(x.try_into().unwrap())).collect())}
        h.seq=7501;
        if std::env::var("MODE").unwrap()=="logging"{l.log=Some(Log::begin(std::path::Path::new("."),json!({}),&l.e).unwrap())}
        std::fs::write("ready","").unwrap();""",
    )
    patch(
        "new/src/ui.rs",
        "        let size = w.viewport_size();",
        """        use std::io::Write;
        let t=now();
        let n=self.l.e.elapsed;
        writeln!(std::fs::OpenOptions::new().create(true).append(true).open("frames").unwrap(),"{} {} {} {} {}",t,n,self.l.e.history.seq,t-self.l.origin-n as f64/48000.,w.scale_factor()).unwrap();
        let size = w.viewport_size();""",
    )


def sample(pid):
    text = Path(f"/proc/{pid}/stat").read_text().split()
    cpu = sum(map(float, text[13:15])) / os.sysconf("SC_CLK_TCK")
    rss = int(text[23]) / 256
    children = []
    for path in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            children.extend(path.read_text().split())
        except OSError:
            pass
    for child in children:
        try:
            a, b = sample(child)
            cpu += a
            rss += b
        except OSError:
            pass
    return cpu, rss


def run(build, mode, dpr, history):
    exe = root / ("base/dist/Field/Field" if build == "Qt" else "new/field")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        for f in ("loop", "rows"):
            os.symlink(root / f, path / f)
        env = dict(
            os.environ,
            MODE=mode,
            HISTORY=str(history),
            FIELD_WIDTH="960",
            FIELD_HEIGHT="540",
            HOME=tmp,
            XDG_CONFIG_HOME=tmp,
            QT_QPA_PLATFORM="xcb",
            QT_SCALE_FACTOR=str(dpr),
            GPUI_X11_SCALE_FACTOR=str(dpr),
        )
        with open(root / "output", "a") as out:
            p = subprocess.Popen(
                [exe] + ([] if mode == "idle" else ["--demo"]),
                env=env,
                cwd=tmp,
                stderr=out,
                stdout=out,
            )
            try:
                for _ in range(200):
                    if (path / "ready").exists():
                        break
                    assert p.poll() is None, (build, p.returncode)
                    time.sleep(0.05)
                time.sleep(2)
                tree = subprocess.check_output(
                    ["xwininfo", "-root", "-tree"], text=True
                )
                assert f"{960*dpr}x{540*dpr}+" in tree, tree
                start = time.time()
                cpu0, mem = sample(p.pid)
                for _ in range(60):
                    time.sleep(0.1)
                    cpu, m = sample(p.pid)
                    mem = max(mem, m)
                stop = time.time()
                n = stop - start
                frames = np.loadtxt(path / "frames", ndmin=2)
                assert frames[-1, 4] == dpr, frames[-1]
                frames = frames[(frames[:, 0] >= start) & (frames[:, 0] <= stop)]
                print(
                    build,
                    mode,
                    dpr,
                    history,
                    round((cpu - cpu0) * 100 / n, 1),
                    round(mem, 1),
                    end=" ",
                )
                if mode != "idle":
                    fresh = frames[np.r_[True, np.diff(frames[:, 1]) > 0]]
                    ms = np.diff(fresh[:, 0]) * 1000
                    spec = frames[np.r_[True, np.diff(frames[:, 2]) > 0]]
                    logs = list(path.glob("*.field"))
                    gaps = sum(
                        "GAP" in line
                        for file in logs
                        for line in file.read_text().splitlines()
                    )
                    print(
                        round(len(fresh) / n, 1),
                        round(len(spec) / n, 1),
                        *np.round(np.percentile(ms, [50, 95]), 1),
                        *np.round(np.percentile(fresh[:, 3] * 1000, [50, 95]), 1),
                        gaps,
                        flush=True,
                    )
                else:
                    print(flush=True)
            finally:
                p.terminate()
                p.wait()


if __name__ == "__main__":
    if "prepare" in sys.argv:
        prepare()
    else:
        for dpr in (1, 2):
            for mode in ("idle", "live", "logging"):
                for seconds in (4, 300):
                    for name in ("Qt", "GPUI"):
                        run(name, mode, dpr, seconds)
