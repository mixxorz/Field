// SPDX-License-Identifier: GPL-3.0-or-later
use crate::dsp::*;
use anyhow::{Context, Result, ensure};
use chrono::{DateTime, Local, Utc};
use serde_json::{Value, json};
use std::{
    fs::{self, File},
    io::{BufRead, BufReader, Write},
    path::{Path, PathBuf},
};
pub fn now() -> f64 {
    Utc::now().timestamp_micros() as f64 / 1e6
}
pub fn stamp(t: f64) -> String {
    DateTime::from_timestamp_millis((t * 1000.).floor() as i64)
        .unwrap_or_default()
        .to_rfc3339_opts(chrono::SecondsFormat::Millis, false)
}
pub fn sessions() -> PathBuf {
    dirs::document_dir()
        .or_else(dirs::home_dir)
        .unwrap_or_default()
        .join("Field Sessions")
}
pub type Row = (f64, Vec<Option<f64>>, Vec<bool>, bool, Vec<usize>, String);
pub struct Log {
    pub path: PathBuf,
    file: File,
    pub columns: usize,
    pub meta: Value,
    pub alarm: Vec<usize>,
    pub last: f64,
}
fn line(file: &mut File, v: &impl serde::Serialize) -> Result<()> {
    let mut buf = serde_json::to_vec(v)?;
    buf.push(10);
    file.write_all(&buf)?;
    file.flush()?;
    Ok(())
}
impl Log {
    pub fn begin(folder: &Path, mut meta: Value, e: &Engine, columns: usize) -> Result<Self> {
        // Freeze the recording schema even when the live cards are rearranged.
        ensure!(
            (1..=e.slots.len()).contains(&columns),
            "Invalid recording layout"
        );
        let slots = &e.slots[..columns];
        fs::create_dir_all(folder)?;
        meta["units"] = json!(
            slots
                .iter()
                .map(|s| s.units(e.offset.is_some()))
                .collect::<Vec<_>>()
        );
        meta["labels"] = json!(slots.iter().map(Slot::label).collect::<Vec<_>>());
        meta["version"] = json!(crate::VERSION);
        meta["rate"] = json!(e.rate);
        meta["offset"] = json!(e.offset);
        meta["started"] = json!(stamp(now()));
        meta["preRollSeconds"] = json!(e.ticks as f64 / 10.);
        let base = Local::now().format("Field-%Y%m%d-%H%M%S").to_string();
        for i in 0usize.. {
            let suffix = if i == 0 {
                String::new()
            } else {
                format!("-{i}")
            };
            let path = folder.join(format!("{base}{suffix}.field"));
            let mut file = match File::create_new(&path) {
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                r => r?,
            };
            line(&mut file, &meta)?;
            return Ok(Self {
                path,
                file,
                columns,
                meta,
                alarm: vec![],
                last: 0.,
            });
        }
        unreachable!()
    }
    pub fn add(&mut self, t: f64, e: &Engine) -> Result<()> {
        let mut values = vec![];
        let mut warm = vec![];
        self.alarm.clear();
        for (i, (m, s)) in e.meters.iter().zip(&e.slots).take(self.columns).enumerate() {
            let v = m.value.map(|v| (v * 1e5).round_ties_even() / 1e5);
            values.push(v);
            warm.push(s.1 == "Leq" && m.window.len() < s.2 * 600);
            if !e.over
                && !s.dose()
                && e.offset.is_some()
                && self.meta["limit"]
                    .as_f64()
                    .is_some_and(|l| v.is_some_and(|v| v >= l))
            {
                self.alarm.push(i + 1)
            }
        }
        self.last = t;
        line(&mut self.file, &(t, values, warm, e.over, &self.alarm, ""))
    }
    pub fn event(&mut self, t: f64, text: &str) -> Result<()> {
        self.last = t.max(self.last);
        line(&mut self.file, &json!([self.last, [], [], false, [], text]))
    }
    pub fn finish(mut self) -> Result<PathBuf> {
        if self.last == 0. {
            self.event(now(), "Ended before first complete reading")?
        }
        self.file.sync_all()?;
        Ok(self.path)
    }
}
pub fn finalize(src: &Path, dst: &Path, fields: &[String]) -> Result<()> {
    let mut reader = BufReader::new(File::open(src)?);
    let mut s = String::new();
    reader.read_line(&mut s)?;
    let mut m: Value = serde_json::from_str(&s)?;
    for (k, v) in ["event", "venue", "operator"].iter().zip(fields) {
        m[*k] = json!(v.trim())
    }
    let mut f = tempfile::NamedTempFile::new_in(dst.parent().context("Invalid path")?)?;
    line(f.as_file_mut(), &m)?;
    std::io::copy(&mut reader, &mut f)?;
    drop(reader);
    f.as_file().sync_all()?;
    if src == dst {
        f.persist(dst)?;
    } else {
        f.persist_noclobber(dst)?;
        fs::remove_file(src)?;
    }
    Ok(())
}
pub struct Series {
    pub name: String,
    pub summary: String,
    pub low: f64,
    pub high: f64,
    pub points: Vec<(f64, f64, bool, bool, bool)>,
}
pub struct Report {
    pub path: PathBuf,
    pub meta: Value,
    pub all: Vec<Row>,
    pub range: std::ops::Range<usize>,
    pub series: Vec<Series>,
    pub notes: Vec<String>,
}
fn val(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        _ => v.to_string(),
    }
}
fn safe(s: &str) -> String {
    if s.starts_with(['=', '+', '-', '@', '\t', '\r']) {
        format!("'{s}")
    } else {
        s.into()
    }
}
// Normalize separators in older Field-generated captions at display time.
// Keep the stored metadata and user-entered notes intact.
pub fn caption(text: &str) -> String {
    text.split('\u{b7}')
        .map(str::trim)
        .collect::<Vec<_>>()
        .join(" ")
}
impl Report {
    pub fn read(path: &Path) -> Result<Self> {
        let mut f = BufReader::new(File::open(path)?);
        let mut s = String::new();
        f.read_line(&mut s)?;
        let meta: Value = serde_json::from_str(&s)?;
        let n = meta["labels"].as_array().context("No meter labels")?.len();
        ensure!((1..=6).contains(&n), "Invalid meter count");
        let mut all = vec![];
        loop {
            s.clear();
            if f.read_line(&mut s)? == 0 || !s.ends_with('\n') {
                break;
            }
            let row: Row = serde_json::from_str(&s)?;
            ensure!(row.1.is_empty() || row.1.len() == n, "Invalid row");
            all.push(row)
        }
        ensure!(!all.is_empty(), "Waiting for samples");
        let mut r = Self {
            path: path.into(),
            meta,
            all,
            range: 0..0,
            series: vec![],
            notes: vec![],
        };
        r.select(0., r.duration())?;
        Ok(r)
    }
    pub fn duration(&self) -> f64 {
        (self.all.last().unwrap().0 - self.all[0].0).max(0.1)
    }
    pub fn title(&self) -> String {
        let s = ["event", "venue", "operator"]
            .map(|k| self.meta[k].as_str().unwrap_or("").trim())
            .into_iter()
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join(" ");
        if s.is_empty() {
            "Session report".into()
        } else {
            s
        }
    }
    pub fn select(&mut self, a: f64, b: f64) -> Result<()> {
        let base = self.all[0].0;
        let i = self.all.partition_point(|r| r.0 - base < a - 0.00051);
        let j = self.all.partition_point(|r| r.0 - base <= b + 0.00051);
        ensure!(a >= 0. && i < j, "Select a range with samples");
        self.range = i..j;
        let rows = &self.all[i..j];
        self.notes.clear();
        let mut prev = vec![];
        for (t, v, _, over, alarm, note) in rows {
            if !note.is_empty() {
                let display = if note.starts_with("GAP ") {
                    caption(note)
                } else {
                    note.clone()
                };
                self.notes.push(format!("{}   {}", stamp(*t), display));
                if note.starts_with("GAP") {
                    prev.clear()
                }
            }
            if v.is_empty() {
                continue;
            }
            let flags = if *over {
                vec!["Overload".to_owned()]
            } else {
                alarm.iter().map(|n| format!("Alarm {n}")).collect()
            };
            for flag in prev.iter().chain(&flags) {
                if prev.contains(flag) != flags.contains(flag) {
                    self.notes.push(format!(
                        "{}   {flag} {}",
                        stamp(*t),
                        if flags.contains(flag) {
                            "started"
                        } else {
                            "ended"
                        }
                    ))
                }
            }
            prev = flags;
        }
        let start = rows[0].0;
        let span = (rows.last().unwrap().0 - start).max(0.1);
        self.series.clear();
        for (k, label) in self.meta["labels"].as_array().unwrap().iter().enumerate() {
            let mut s = Series {
                name: format!("{} ({})", caption(&val(label)), val(&self.meta["units"][k])),
                summary: "No valid samples".into(),
                low: 0.,
                high: 1.,
                points: vec![],
            };
            let mut vs = vec![];
            let mut alarms = 0;
            let mut last = None;
            for (t, v, w, o, alarm, note) in rows {
                if note.starts_with("GAP") || *o {
                    last = None;
                    continue;
                }
                if let Some(Some(y)) = v.get(k) {
                    let new = last.is_none_or(|x| !(0.0..0.16).contains(&(t - x)));
                    last = Some(*t);
                    let hit = alarm.contains(&(k + 1));
                    alarms += hit as usize;
                    vs.push(*y);
                    s.points
                        .push(((t - start) / span, *y, new, w.get(k) == Some(&true), hit));
                }
            }
            if !vs.is_empty() {
                vs.sort_by(f64::total_cmp);
                let p = |q: f64| {
                    let z = q * (vs.len() - 1) as f64;
                    let a = vs[z as usize];
                    a + (vs[z.ceil() as usize] - a) * z.fract()
                };
                s.low = p(0.) - 1.;
                s.high = p(1.) + 1.;
                s.summary = format!(
                    "Min {:.1}   L10 {:.1}   L50 {:.1}   L90 {:.1}   Max {:.1}   Alarms {alarms}",
                    p(0.),
                    p(0.9),
                    p(0.5),
                    p(0.1),
                    p(1.)
                )
            }
            // Keep bucket endpoints and extrema, never bridge a gap.
            if s.points.len() > 6000 {
                let mut reduced = Vec::new();
                let mut first = 0;
                while first < s.points.len() {
                    let bin = (s.points[first].0 * 1500.) as usize;
                    let mut lo = first;
                    let mut hi = first;
                    let mut next = first + 1;
                    while next < s.points.len()
                        && !s.points[next].2
                        && (s.points[next].0 * 1500.) as usize == bin
                    {
                        if s.points[next].1 < s.points[lo].1 {
                            lo = next
                        }
                        if s.points[next].1 > s.points[hi].1 {
                            hi = next
                        }
                        next += 1;
                    }
                    let mut indices = [first, lo, hi, next - 1];
                    indices.sort_unstable();
                    for (i, &k) in indices.iter().enumerate() {
                        if i == 0 || indices[i - 1] != k {
                            reduced.push(s.points[k])
                        }
                    }
                    first = next;
                }
                s.points = reduced;
            }
            self.series.push(s)
        }
        Ok(())
    }
    pub fn export(&self, path: &Path, ext: &str) -> Result<()> {
        ensure!(path != self.path, "Cannot overwrite recording");
        let mut file = tempfile::NamedTempFile::new_in(path.parent().context("No folder")?)?;
        if ext == "csv" {
            file.write_all(b"\xef\xbb\xbf")?;
            let mut w = csv::Writer::from_writer(&mut file);
            let keys = [
                "event",
                "venue",
                "operator",
                "device",
                "cal",
                "limit",
                "version",
                "channel",
                "rate",
                "offset",
                "calibration",
                "preRollSeconds",
            ];
            let mut h = vec!["UTC".into()];
            for (i, s) in self.series.iter().enumerate() {
                h.push(format!("{} {}", i + 1, s.name))
            }
            h.extend(
                ["warming slots", "overload", "alarm slots", "note"]
                    .into_iter()
                    .chain(keys)
                    .map(String::from),
            );
            w.write_record(h)?;
            for (t, v, b, o, a, n) in &self.all[self.range.clone()] {
                let mut row = vec![stamp(*t)];
                for i in 0..self.series.len() {
                    row.push(
                        v.get(i)
                            .copied()
                            .flatten()
                            .map(|x| x.to_string())
                            .unwrap_or_default(),
                    )
                }
                row.extend([
                    b.iter()
                        .enumerate()
                        .filter_map(|(i, k)| k.then(|| (i + 1).to_string()))
                        .collect::<Vec<_>>()
                        .join(" "),
                    if *o { "True" } else { "False" }.into(),
                    format!("{a:?}"),
                    safe(n),
                ]);
                row.extend(keys.map(|k| safe(&val(&self.meta[k]))));
                w.write_record(row)?
            }
            w.flush()?;
        } else {
            crate::chart::export(self, file.as_file_mut(), ext)?
        }
        file.as_file().sync_all()?;
        file.persist(path)?;
        Ok(())
    }
}
