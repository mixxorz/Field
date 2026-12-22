# SPDX-License-Identifier: GPL-3.0-or-later
"""Temporary release-build probes. No changes to the app package or registry."""
import json
from pathlib import Path
import shutil
import statistics
import subprocess

def trace_backend(folder):
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--format-version", "1",
         "--filter-platform", "x86_64-pc-windows-msvc"], cwd=folder))
    package, = [p for p in metadata["packages"] if p["name"] == "gpui-pre-windows"]
    dest = folder.parent / "win-trace"
    if not dest.exists():
        shutil.copytree(Path(package["manifest_path"]).parent, dest)
        file = dest / "src/directx_renderer.rs"
        text = file.read_text(encoding="utf8")
        needle = """        self.render(scene, background_appearance)?;
        self.present()"""
        assert text.count(needle) == 1
        file.write_text(text.replace(needle, """        let start = std::time::Instant::now();
        self.render(scene, background_appearance)?;
        let render = start.elapsed().as_micros();
        let begin = std::time::Instant::now();
        let result = self.present();
        let present = begin.elapsed().as_micros();
        let t=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs_f64();
        use std::io::Write as _;
        thread_local! {static DX:std::cell::RefCell<std::fs::File>=
            std::cell::RefCell::new(std::fs::File::create("dx").unwrap());}
        DX.with(|out| writeln!(out.borrow_mut(),"{t} {render} {present}").unwrap());
        result"""), encoding="utf8")
    (folder / ".cargo").mkdir()
    (folder / ".cargo/config.toml").write_text('paths = ["../win-trace"]\n')
    file = folder / "src/ui.rs"
    text = file.read_text(encoding="utf8")
    def edit(old, new):
        nonlocal text
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    edit("        l.error = error;", """        l.error = error;
        #[cfg(windows)] {
            unsafe extern "system" { fn GetCurrentThreadId() -> u32; }
            std::fs::write("ui_tid",unsafe {GetCurrentThreadId()}.to_string()).unwrap();
        }
        std::fs::write("adapter",format!("{:?}",w.gpu_specs())).unwrap();
        let mode = std::env::var("MODE").unwrap().parse::<usize>().unwrap_or(mode);""")
    edit("        let refresh = self.l.tick() | self.housekeeping();", """
        let begin = Instant::now();
        let refresh = self.l.tick() | self.housekeeping();
        let us = begin.elapsed().as_micros();
        use std::io::Write as _;
        thread_local! {static TICKS:std::cell::RefCell<std::fs::File>=
            std::cell::RefCell::new(std::fs::File::create("ticks").unwrap());}
        TICKS.with(|o| writeln!(o.borrow_mut(),"{} {} {} {}",now(),us,refresh as u8,self.l.e.history.seq).unwrap());""")
    trigger = "refresh || self.painted_status != self.l.status()" if "self.painted_status" in text else "refresh"
    edit("if " + trigger + " {", 'if (' + trigger + ') && std::env::var("OMIT").unwrap()!="notify" {')
    edit("        for op in self.ops {", """        let omit = std::env::var("OMIT").unwrap();
        for op in self.ops {
            if match omit.as_str(){
                "scene"=>true,
                "paths"=>matches!(&op, Paint::Line(..)),
                "image"=>matches!(&op, Paint::Image(..)),
                "boxes"=>matches!(&op, Paint::Box(..)),
                "text"=>matches!(&op, Paint::Text(..)),
                _=>false,
            } {continue;}""")
    if "f.trim_backdrops();" in text:
        edit("f.trim_backdrops();", 'if std::env::var("OMIT").unwrap()!="trim" {f.trim_backdrops();}')
    if "software_fills" in text:
        edit("software_fills: cfg!(windows)", 'software_fills: std::env::var("OMIT").unwrap()=="parity" || cfg!(windows)')
        edit("        let begin = Instant::now();", """
        if std::env::var("OMIT").unwrap()=="parity" && self.mark.elapsed().as_secs()>=4 {
            let window = cx.windows()[0];
            let pixels=window.update(cx, |_,w,_|w.render_to_image().unwrap().into_raw()).unwrap();
            if let Ok(original)=std::fs::read("first") {
                assert_eq!(pixels.len(),original.len());
                let changed=pixels.iter().zip(&original).filter(|(a,b)|a!=b).count();
                let delta=pixels.iter().zip(&original).map(|(a,b)|a.abs_diff(*b)).max().unwrap();
                std::fs::write("parity",format!("{} channels changed of {}, max delta {}",changed,pixels.len(),delta)).unwrap();
                std::process::exit(0);
            }
            assert!(self.software_fills);
            std::fs::write("first",pixels).unwrap();
            self.software_fills=false;
            cx.notify();
            return 800;
        }
        let begin = Instant::now();""")
    file.write_text(text, encoding="utf8")


def summary(tmp, start, end, name, mode, omit):
    dt = end-start
    def read(path):
        return [r for line in (tmp / path).read_text().splitlines()
                if start <= (r := list(map(float,line.split())))[0] < end]
    dx, ticks = read("dx"), read("ticks")
    print("TRACE",name,mode,omit or "all",
          "ticks/s",round(len(ticks)/dt,1),
          "tick_ms/s",round(sum(t[1] for t in ticks)/dt/1000,2),
          "notify/s",round(sum(t[2] for t in ticks)/dt,1),
          "rows/s",round((ticks[-1][3]-ticks[0][3])/dt,1) if ticks else 0,
          "presents/s", round(len(dx)/dt,1),
          "dx_render_present_us", *[round(statistics.mean(r[i] for r in dx)) if dx else 0 for i in [1,2]],flush=True)
