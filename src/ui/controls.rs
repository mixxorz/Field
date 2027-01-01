// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use crate::update::{KEY, TAG};
use serde_json::Value;
const MENU: [&str; 5] = ["reports", "recent", "alarm", "updates", "close"];
const PAGE: usize = 12;
fn popup([x, y, _, height]: Rect, w: f32, h: f32, pw: f32, ph: f32) -> Rect {
    let top = if y + height + 3. + ph <= h - 4. {
        y + height + 3.
    } else {
        y - 3. - ph
    };
    [x.min(w - pw - 4.).max(4.), top.max(4.), pw, ph]
}
pub(super) fn selector(id: &str) -> bool {
    matches!(
        id,
        "method" | "response" | "weight" | "peak-source" | "Style" | "Scale" | "seconds" | "switch"
    )
}
fn toggle(s: &mut String) {
    *s = if s == "On" { "Off" } else { "On" }.into()
}
fn on(v: bool) -> String {
    if v { "On" } else { "Off" }.into()
}
impl Ui {
    pub(super) fn housekeeping(&mut self) -> bool {
        let mut change = self.updates.tick(self.l.prefs.data["autoUpdates"] == true);
        if self.panel == "report" && self.follow && self.l.log.is_none() {
            self.follow = false;
            change = true;
        }
        if self.panel == "report" && self.follow && self.reload.elapsed().as_secs() >= 2 {
            if let Err(e) = self.reload_report() {
                self.l.error = e.to_string();
                self.follow = false
            }
            change = true
        }
        if self.l.finished.is_some() && self.panel != "finish" {
            self.show("finish");
            change = true
        }
        change
    }
    fn reload_report(&mut self) -> Result<()> {
        let current = self.report.as_ref().context("Choose a session")?;
        let fresh = Report::read(&current.path)?;
        ensure!(fresh.meta == current.meta, "Session changed");
        // Reload full restores the complete range but never resumes a snapshot.
        self.fields = vec!["0".into(), format!("{:.3}", fresh.duration())];
        self.report = Some(fresh);
        self.scroll = 0;
        self.reload = Instant::now();
        Ok(())
    }
    pub(super) fn apply_range(&mut self) -> Result<()> {
        self.follow = false;
        self.report
            .as_mut()
            .context("Choose a session")?
            .select(self.fields[0].parse()?, self.fields[1].parse()?)?;
        self.scroll = 0;
        self.edit = None;
        Ok(())
    }
    pub(super) fn open_report(&mut self, path: PathBuf) -> Result<()> {
        let report = Report::read(&path)?;
        self.follow = self.l.log.as_ref().is_some_and(|l| l.path == path);
        self.reload = Instant::now();
        self.report = Some(report);
        self.show("report");
        Ok(())
    }
    fn color_key(&self) -> String {
        format!(
            "{}/{}",
            self.slot,
            if self.l.e.offset.is_some() {
                "dB SPL"
            } else {
                "dBFS"
            }
        )
    }
    pub(super) fn show(&mut self, name: &str) {
        self.submenu.clear();
        self.panel = name.into();
        self.edit = None;
        self.scroll = 0;
        self.choice = 0;
        self.drag.clear();
        let p = &self.l.prefs;
        let data = &p.data;
        let plot = &data["plot"];
        self.fields = match name {
            "finish" => vec![String::new(); 3],
            "note" => vec![String::new()],
            "alarm" => vec![p.idx("alarm").to_string()],
            "graph" => {
                let (t, b, _) = p.bounds(self.l.e.offset);
                vec![
                    t.to_string(),
                    b.to_string(),
                    plot["History s"].to_string(),
                    plot["Floor"].to_string(),
                    plot["Ceiling"].to_string(),
                ]
            }
            "meter" => {
                let s = &self.l.e.slots[self.slot];
                let pair = &data["levelColors"][self.color_key()];
                let (a, b) = if self.l.e.offset.is_some() {
                    (85., 100.)
                } else {
                    (-18., -6.)
                };
                vec![
                    s.1.clone(),
                    s.0.clone(),
                    s.2.to_string(),
                    on(pair.is_array()),
                    pair[0].as_f64().unwrap_or(a).to_string(),
                    pair[1].as_f64().unwrap_or(b).to_string(),
                ]
            }
            "cal" => vec![self.l.e.offset.unwrap_or(120.).to_string()],
            "report" => vec![
                "0".into(),
                format!("{:.3}", self.report.as_ref().unwrap().duration()),
            ],
            _ => vec![],
        };
        self.highlighted = match name {
            "channel" => self.l.ch,
            "device" => self
                .l
                .devices
                .iter()
                .position(|d| d.index == self.l.dev.index && d.asio == self.l.dev.asio)
                .unwrap_or(0),
            "layout" => self.l.prefs.idx("meterLayout"),
            "band" | "avg" => p.idx(name),
            "ppo" => p.idx("specPPO"),
            _ => 0,
        };
        self.scroll = self.highlighted.saturating_sub(3).min(self.max_scroll());
    }
    fn trigger(&self) -> &str {
        if self.submenu.is_empty() {
            &self.panel
        } else {
            &self.submenu
        }
    }
    fn choices(&self) -> Vec<String> {
        match self.trigger() {
            "response" => MODES.map(String::from).to_vec(),
            "weight" => CURVES.map(String::from).to_vec(),
            "method" => CAL.map(String::from).to_vec(),
            "peak-source" => ["Follow average", "Unaveraged"].map(String::from).to_vec(),
            "Style" => ["Bars", "Line"].map(String::from).to_vec(),
            "Scale" => ["Calibrated", "Digital"].map(String::from).to_vec(),
            "seconds" => HOLDS.map(|v| format!("{v} s")).to_vec(),
            "switch" => ["Stable", "Nightly"].map(String::from).to_vec(),
            "menu" => vec![
                "Reports…".into(),
                "Reopen last session".into(),
                "Recording alarm…".into(),
                if self.updates.available() {
                    "●  Update available"
                } else {
                    "Check for Updates…"
                }
                .into(),
                "Close Field".into(),
            ],
            "device" => {
                let mut ds = self
                    .l
                    .devices
                    .iter()
                    .map(|d| {
                        format!(
                            "{}{} {} ch {} Hz{}",
                            d.name,
                            if self.l.volatile(d) {
                                format!(" #{}", d.index)
                            } else {
                                String::new()
                            },
                            d.channels,
                            d.rate,
                            if d.channels == 0 {
                                "   No input channels"
                            } else if d.rate == 0 {
                                "   Clock unavailable"
                            } else if d.supported() {
                                ""
                            } else {
                                "   Unsupported rate"
                            }
                        )
                    })
                    .collect::<Vec<_>>();
                ds.extend(self.l.notices.clone());
                if self.l.scanning() {
                    ds.push("Scanning devices…".into())
                } else if ds.is_empty() {
                    ds.push("No inputs available".into())
                }
                ds
            }
            "channel" => (1..=self.l.dev.channels)
                .map(|i| format!("Ch {i}"))
                .collect(),
            "band" | "ppo" => PPO
                .iter()
                .map(|n| {
                    if self.panel == "ppo" {
                        format!("{n} pts/oct")
                    } else if *n == 1 {
                        "1 oct".into()
                    } else {
                        format!("1/{n} oct")
                    }
                })
                .collect(),
            "avg" => ["Fast", "Slow", "None"].map(String::from).to_vec(),
            "layout" => (1..=6).map(|i| format!("{i}-up")).collect(),
            _ => vec![],
        }
    }
    pub(super) fn keep_visible(&mut self) {
        let count = self.choices().len();
        if count > 0 {
            self.scroll = self.scroll.min(count.saturating_sub(PAGE));
            self.highlighted = self
                .highlighted
                .clamp(self.scroll, (self.scroll + PAGE - 1).min(count - 1))
        }
    }
    fn enabled(&self, i: usize) -> bool {
        if self.panel == "menu" && self.l.locked() && MENU[i] == "alarm" {
            return false;
        }
        self.panel != "device" || self.l.devices.get(i).is_some_and(Device::supported)
    }
    pub(super) fn max_scroll(&self) -> usize {
        match self.trigger() {
            "report" => self
                .report
                .as_ref()
                .map(|r| r.notes.len().saturating_sub(3))
                .unwrap_or(0),
            "updates" => self.notes().len().saturating_sub(10),
            _ => self.choices().len().saturating_sub(PAGE),
        }
    }
    pub(super) fn dragging(&mut self) {
        let [_, y, b, h] = self.plot;
        let l = &mut self.l;
        if self.drag == "seek" {
            let age = ((b + 91. - 123. - self.ptr.0) / 217.).clamp(0., 1.);
            l.raster.back =
                (age * l.e.history.rows.len().saturating_sub(1) as f32).round() as usize;
            return;
        }
        if matches!(self.drag.as_str(), "Floor" | "Ceiling") {
            let n = 10.
                - 160. * (self.ptr.1 - y - 29. - if self.drag == "Floor" { 5. } else { -5. })
                    / (h - 39.).max(12.);
            self.arrow_value(&self.drag.clone(), n.round() as i64)
        }
    }
    fn arrow_value(&mut self, k: &str, n: i64) {
        let p = &mut self.l.prefs.data["plot"];
        p[k] = json!(if k == "Floor" {
            n.clamp(-150, p["Ceiling"].as_i64().unwrap() - 1)
        } else {
            n.clamp(p["Floor"].as_i64().unwrap() + 1, 10)
        })
    }
    fn editable(&self, i: usize) -> bool {
        match self.panel.as_str() {
            "meter" => match i {
                2 => self.fields[0] == "Leq",
                4 | 5 => {
                    !matches!(self.fields[0].as_str(), "NIOSH" | "OSHA PEL")
                        && self.fields[3] == "On"
                }
                _ => false,
            },
            "cal" => matches!(self.choice, 2 | 3),
            _ => true,
        }
    }
    fn step(&mut self, i: usize, up: bool) -> Result<()> {
        let old = self.fields[i].clone();
        let value = old.parse::<f64>()?;
        let (lo, hi) = match (self.panel.as_str(), i) {
            ("alarm", _) => (0., 160.),
            ("meter", 2) => (1., 120.),
            ("meter", _) if self.l.e.offset.is_some() => (0., 220.),
            ("meter", _) => (-200., 30.),
            ("cal", _) => (30., 210.),
            ("report", _) => (0., self.report.as_ref().unwrap().duration()),
            _ => (-200., 300.),
        };
        if self.panel == "report" {
            self.follow = false;
        }
        self.fields[i] = (value + if up { 1. } else { -1. })
            .clamp(lo, hi)
            .to_string();
        self.edit = Some(i);
        self.replace = true;
        if let Err(e) = self.apply_edit() {
            self.fields[i] = old;
            return Err(e);
        }
        Ok(())
    }
    fn apply_plot(&mut self) -> Result<()> {
        let Some(i) = self.edit else { return Ok(()) };
        let (_, _, spl) = self.l.prefs.bounds(self.l.e.offset);
        let p = &mut self.l.prefs.data["plot"];
        let field = |i: usize| self.fields[i].parse::<f64>();
        if i < 2 {
            let a = field(0)?;
            let b = field(1)?;
            ensure!(
                a - b >= 1. && b >= -200. && a <= if spl { 240. } else { 30. },
                "Check Top and Bottom"
            );
            if spl {
                p["SPL range"] = json!([a, b])
            } else {
                ensure!(
                    a >= -80. && a.fract() == 0. && b.fract() == 0.,
                    "Use whole dBFS"
                );
                p["Top dBFS"] = json!(a as i32);
                p["Bottom dBFS"] = json!(b as i32)
            }
        } else if i == 2 {
            let n = self.fields[2].parse::<usize>()?;
            ensure!((1..=300).contains(&n), "History must be 1–300 seconds");
            p["History s"] = json!(n)
        } else {
            let a = self.fields[3].parse::<i32>()?;
            let b = self.fields[4].parse::<i32>()?;
            ensure!(a >= -150 && a < b && b <= 10, "Check Floor and Ceiling");
            p["Floor"] = json!(a);
            p["Ceiling"] = json!(b)
        }
        self.l.prefs.save()
    }
    pub(super) fn key(
        &mut self,
        event: &KeyDownEvent,
        w: &mut Window,
        cx: &mut Context<Self>,
    ) -> Result<()> {
        let k = &event.keystroke;
        if k.key == "escape" {
            self.l.error.clear();
            return self.action("dismiss", w, cx);
        }
        if self.panel.is_empty() {
            if k.key == "tab" {
                self.arrow = if self.arrow == "Ceiling" {
                    "Floor"
                } else {
                    "Ceiling"
                }
                .into()
            }
            if !self.arrow.is_empty() {
                let k2 = self.arrow.clone();
                let n = self.l.prefs.data["plot"][&k2].as_i64().unwrap();
                let d = match k.key.as_str() {
                    "up" | "right" => 1,
                    "down" | "left" => -1,
                    "pageup" => 5,
                    "pagedown" => -5,
                    "enter" => {
                        self.show("graph");
                        self.edit = Some(if k2 == "Floor" { 3 } else { 4 });
                        self.replace = true;
                        return Ok(());
                    }
                    _ => 0,
                };
                self.arrow_value(&k2, n + d);
                self.l.prefs.save()?
            }
            return Ok(());
        }
        let count = self.choices().len();
        if count > 0 {
            let last = count - 1;
            let target = match k.key.as_str() {
                "up" => self.highlighted.saturating_sub(1),
                "down" => self.highlighted + 1,
                "home" => 0,
                "end" => last,
                "pageup" => self.highlighted.saturating_sub(PAGE),
                "pagedown" => self.highlighted + PAGE,
                "enter" | "space" => {
                    return self.action(&format!("pick{}", self.highlighted.min(last)), w, cx);
                }
                _ => return Ok(()),
            }
            .min(last);
            self.highlighted = if target < self.highlighted {
                (0..=target).rev().find(|&i| self.enabled(i))
            } else {
                (target..=last).find(|&i| self.enabled(i))
            }
            .unwrap_or(self.highlighted.min(last));
            self.scroll = self
                .scroll
                .clamp(
                    (self.highlighted + 1).saturating_sub(PAGE),
                    self.highlighted,
                )
                .min(self.max_scroll());
            return Ok(());
        }
        if k.key == "enter" {
            if self.panel == "report" {
                return self.apply_range();
            }
            if matches!(self.panel.as_str(), "graph" | "meter") {
                self.apply_edit()?;
                self.edit = None;
                return Ok(());
            }
            if matches!(self.panel.as_str(), "finish" | "note" | "alarm" | "cal") {
                return self.action("save", w, cx);
            }
        }
        if k.key == "tab" {
            let mut fields: Vec<_> = (0..self.fields.len())
                .filter(|&i| self.editable(i))
                .collect();
            if self.panel == "graph" {
                fields.swap(3, 4);
            }
            if !fields.is_empty() {
                let at = fields.iter().position(|i| Some(*i) == self.edit);
                self.edit = Some(
                    fields[if k.modifiers.shift {
                        (at.unwrap_or(0) + fields.len() - 1) % fields.len()
                    } else {
                        at.map_or(0, |n| (n + 1) % fields.len())
                    }],
                );
                self.replace = true;
            }
            return Ok(());
        }
        let Some(i) = self.edit else { return Ok(()) };
        if !self.editable(i) {
            return Ok(());
        }
        if matches!(k.key.as_str(), "up" | "down")
            && !matches!(self.panel.as_str(), "finish" | "note")
        {
            return self.step(i, k.key == "up");
        }
        let f = &mut self.fields[i];
        if k.key == "backspace" || k.key == "delete" {
            if self.replace {
                f.clear()
            } else {
                f.pop();
            }
        } else {
            let text = if k.modifiers.control || k.modifiers.platform {
                match k.key.as_str() {
                    "v" => cx.read_from_clipboard().and_then(|c| c.text()),
                    "a" => {
                        self.replace = true;
                        return Ok(());
                    }
                    _ => None,
                }
            } else if k.key == "space" {
                Some(" ".to_owned())
            } else {
                k.key_char.clone()
            };
            let Some(text) = text else { return Ok(()) };
            if self.replace {
                f.clear()
            }
            let number = !matches!(self.panel.as_str(), "finish" | "note");
            let capacity = if number { 15usize } else { 100 };
            f.extend(
                text.chars()
                    .filter(|c| {
                        !c.is_control() && (!number || c.is_ascii_digit() || matches!(c, '-' | '.'))
                    })
                    .take(capacity.saturating_sub(f.chars().count())),
            )
        }
        self.replace = false;
        if self.panel == "report" {
            self.follow = false;
        }
        // Partial numeric input stays local until the complete setting is valid.
        if self.panel == "meter" {
            self.l.error = match self.apply_meter() {
                Ok(()) => String::new(),
                Err(e) => e.to_string(),
            };
        } else if self.panel == "graph" {
            let _ = self.apply_plot();
        }
        Ok(())
    }
    fn finish(&mut self, dst: PathBuf) -> Result<()> {
        let src = self.l.finished.as_ref().context("No session")?;
        finalize(src, &dst, &self.fields)?;
        self.l.prefs.data["lastSession"] = json!(dst);
        self.l.finished = None;
        self.show("");
        self.l.prefs.save()
    }
    fn apply_meter(&mut self) -> Result<()> {
        let f = &self.fields;
        let minutes = if f[0] == "Leq" {
            f[2].parse().context("Use 1–120 whole minutes")?
        } else {
            self.l.e.slots[self.slot].2
        };
        let s = Slot(f[1].clone(), f[0].clone(), minutes);
        ensure!((1..=120).contains(&s.2), "Use 1–120 whole minutes");
        let key = self.color_key();
        if !s.dose() {
            let pair = if f[3] == "On" {
                let a = f[4].parse::<f64>().context("Enter a warning level")?;
                let b = f[5].parse::<f64>().context("Enter a high level")?;
                let (lo, hi) = if self.l.e.offset.is_some() {
                    (0., 220.)
                } else {
                    (-200., 30.)
                };
                ensure!(
                    a >= lo && a < b && b <= hi,
                    "Warning must be below High, within {lo} to {hi}"
                );
                json!([a, b])
            } else {
                Value::Null
            };
            self.l.prefs.data["levelColors"][key] = pair
        }
        self.l.set_slot(self.slot, s)?;
        self.l.prefs.save()
    }
    fn apply_edit(&mut self) -> Result<()> {
        match self.panel.as_str() {
            "graph" => self.apply_plot(),
            "meter" => self.apply_meter(),
            _ => Ok(()),
        }
    }
    fn save(&mut self) -> Result<()> {
        let f = &self.fields;
        match self.panel.as_str() {
            "alarm" => {
                let n = f[0].parse::<u32>()?;
                ensure!(n <= 160, "Use 0–160 dB SPL");
                self.l.prefs.data["alarm"] = json!(n)
            }
            "cal" => self.l.calibrate(
                self.choice,
                if matches!(self.choice, 2 | 3) {
                    f[0].parse()?
                } else {
                    0.
                },
            )?,
            "note" => {
                if let Some(log) = &mut self.l.log {
                    log.event(if log.last > 0. { log.last } else { now() }, &f[0])?
                }
            }
            "finish" => return self.finish(self.l.finished.clone().unwrap()),
            _ => {}
        }
        self.l.prefs.save()?;
        self.show("");
        Ok(())
    }
    fn picker(&mut self, ext: String, cx: &mut Context<Self>) {
        self.follow = false;
        if ext == "open" {
            let rx = cx.prompt_for_paths(PathPromptOptions {
                files: true,
                directories: false,
                multiple: false,
                prompt: Some("Open session".into()),
            });
            cx.spawn(async move |s, cx| {
                let result = rx.await;
                let _ = s.update(cx, |s, cx| {
                    match result {
                        Ok(Ok(Some(paths))) => {
                            if let Some(path) = paths.first() {
                                if let Err(e) = s.open_report(path.clone()) {
                                    s.l.error = e.to_string()
                                }
                            }
                        }
                        Ok(Ok(None)) => {}
                        _ => s.l.error = "File picker unavailable".into(),
                    }
                    cx.notify()
                });
            })
            .detach();
            return;
        }
        let suggested = if ext == "field" {
            "Session.field".into()
        } else {
            format!("Field-report.{ext}")
        };
        let rx = cx.prompt_for_new_path(&sessions(), Some(&suggested));
        cx.spawn(async move |s, cx| {
            let result = rx.await;
            let _ = s.update(cx, |s, cx| {
                let r = (|| -> Result<()> {
                    if let Some(mut path) = result?? {
                        path.set_extension(&ext);
                        if ext == "field" {
                            s.finish(path)?;
                            if s.quit {
                                cx.quit()
                            }
                        } else {
                            ensure!(!path.exists(), "Choose a new output filename");
                            s.report
                                .as_ref()
                                .context("No report")?
                                .export(&path, &ext)?
                        }
                    }
                    Ok(())
                })();
                if let Err(e) = r {
                    s.l.error = e.to_string()
                }
                cx.notify()
            });
        })
        .detach();
    }
    pub(super) fn action(
        &mut self,
        id: &str,
        w: &mut Window,
        cx: &mut Context<Self>,
    ) -> Result<()> {
        self.l.error.clear();
        if self.l.locked()
            && (matches!(
                id,
                "reset" | "device" | "channel" | "cal" | "alarm" | "refresh"
            ) || id.starts_with("meter"))
        {
            anyhow::bail!("End recording first")
        }
        if selector(id) {
            self.submenu = id.into();
            self.edit = None;
            self.scroll = 0;
            let data = &self.l.prefs.data;
            self.highlighted = match id {
                "method" => self.choice,
                "response" => MODES.iter().position(|v| *v == self.fields[0]).unwrap_or(0),
                "weight" => CURVES
                    .iter()
                    .position(|v| *v == self.fields[1])
                    .unwrap_or(0),
                "peak-source" => usize::from(self.l.e.rta.raw_peaks),
                "seconds" => HOLDS
                    .iter()
                    .position(|v| Some(*v) == data["rtaPeakDuration"].as_f64())
                    .unwrap_or(1),
                "switch" => usize::from(self.updates.nightly),
                _ => self
                    .choices()
                    .iter()
                    .position(|v| data["plot"][id] == *v)
                    .unwrap_or(0),
            };
            return Ok(());
        }
        if id == "dismiss" && !self.submenu.is_empty() {
            self.submenu.clear();
            return Ok(());
        }
        if let Some(i) = id.strip_prefix("inc") {
            return self.step(i.parse()?, true);
        }
        if let Some(i) = id.strip_prefix("dec") {
            return self.step(i.parse()?, false);
        }
        if let Some(i) = id.strip_prefix("edit") {
            self.edit = Some(i.parse()?);
            self.replace = true;
            self.follow = false;
            return Ok(());
        }
        if let Some(i) = id.strip_prefix("pick") {
            let i = i.parse::<usize>()?;
            if !self.enabled(i) {
                return Ok(());
            }
            if !self.submenu.is_empty() {
                let value = self.choices()[i].clone();
                let name = std::mem::take(&mut self.submenu);
                match name.as_str() {
                    "response" | "weight" => {
                        self.fields[usize::from(name == "weight")] = value;
                        self.apply_meter()?;
                    }
                    "method" => {
                        self.choice = i;
                        if i == 3 {
                            self.fields[0] = self.l.e.offset.unwrap_or(120.).to_string()
                        }
                    }
                    "switch" => {
                        if (i == 1) != self.updates.nightly {
                            return self.action("change-channel", w, cx);
                        }
                    }
                    _ => {
                        let d = &mut self.l.prefs.data;
                        if name == "peak-source" {
                            d["rtaRawPeaks"] = json!(i == 1);
                        } else if name == "seconds" {
                            d["rtaPeakDuration"] = json!(HOLDS[i]);
                            if d["rtaPeakHold"].as_f64().unwrap_or(0.) > 0. {
                                d["rtaPeakHold"] = d["rtaPeakDuration"].clone()
                            }
                        } else {
                            d["plot"][name] = json!(value)
                        }
                        self.l.configure(false);
                        self.l.prefs.save()?;
                        self.show("graph")
                    }
                }
                return Ok(());
            }
            if self.panel == "menu" {
                self.show("");
                return self.action(MENU[i], w, cx);
            }
            let l = &mut self.l;
            match self.panel.as_str() {
                "device" => {
                    let device = l.devices.get(i).context("Input unavailable")?.clone();
                    l.choose(device, None)?
                }
                "channel" => l.choose(l.dev.clone(), Some(i))?,
                "band" => {
                    l.prefs.data["band"] = json!(i);
                    l.e.rta.band(PPO[i])
                }
                "avg" => {
                    l.prefs.data["avg"] = json!(i);
                    l.configure(false)
                }
                "ppo" => {
                    l.prefs.data["specPPO"] = json!(i);
                    l.configure(false)
                }
                "layout" => l.set_layout(i + 1)?,
                _ => {}
            }
            l.prefs.save()?;
            self.show("");
            return Ok(());
        }
        match id {
            "start" => {
                if self.l.running {
                    self.l.stop()
                } else {
                    self.l.start()?
                }
            }
            "record" => {
                if self.l.pending.is_none() {
                    self.l.record()?
                }
            }
            "end" => {
                self.l.end_recording();
                self.show("finish")
            }
            "reset" => self.l.reset(),
            "refresh" => {
                ensure!(!self.l.scanning(), "Already refreshing devices");
                self.l.stop();
                self.l.refresh()
            }
            "clip" => self.l.e.clipped = false,
            "pause" => self.l.raster.pause(&self.l.e.history),
            "latest" => {
                self.l.raster.frozen = None;
                self.l.raster.back = 0
            }
            "Floor" | "Ceiling" | "seek" => {
                self.drag = id.into();
                if id == "seek" {
                    self.dragging()
                }
            }
            x if x.starts_with("mode") => {
                self.mode = x[4..].parse()?;
                if self.mode == 3 {
                    self.show("")
                }
            }
            x if x.starts_with("max") => self.l.e.meters[x[3..].parse::<usize>()?].maximum = None,
            x if x.starts_with("meter") => {
                self.slot = x[5..].parse()?;
                self.show("meter")
            }
            "close" => {
                if self.close() {
                    cx.quit()
                }
            }
            "confirm" => {
                self.quit = true;
                self.l.stop();
                if self.l.finished.is_none() {
                    cx.quit()
                } else {
                    self.show("finish")
                }
            }
            "dismiss" | "settings-done" => {
                if self.panel == "finish" {
                    self.l.finished = None
                }
                self.report = None;
                self.show("")
            }
            "save" => self.save()?,
            "back" | "next" => {
                let n = match self.panel.as_str() {
                    "report" => 3,
                    "updates" => 10,
                    _ => PAGE,
                };
                self.scroll = if id == "back" {
                    self.scroll.saturating_sub(n)
                } else {
                    (self.scroll + n).min(self.max_scroll())
                };
                self.keep_visible();
            }
            "colors" => {
                self.edit = None;
                toggle(&mut self.fields[3]);
                self.apply_meter()?
            }
            "hold" => {
                let d = &mut self.l.prefs.data;
                d["rtaPeakHold"] = if d["rtaPeakHold"].as_f64().unwrap_or(0.) > 0. {
                    json!(0)
                } else {
                    d["rtaPeakDuration"].clone()
                };
                self.l.configure(false);
                self.l.prefs.save()?;
                self.show("graph")
            }
            "reports" => {
                if let Some(log) = &self.l.log {
                    self.open_report(log.path.clone())?
                } else {
                    self.picker("open".into(), cx)
                }
            }
            "recent" => self.open_report(
                self.l.prefs.data["lastSession"]
                    .as_str()
                    .context("No recent session")?
                    .into(),
            )?,
            "reload" => self.reload_report()?,
            "apply" => self.apply_range()?,
            "pdf" | "csv" | "png" => {
                self.apply_range()?;
                self.picker(id.into(), cx)
            }
            "field" => self.picker(id.into(), cx),
            "cal" => {
                ensure!(
                    self.l.dev.supported() && !self.l.demo(),
                    "Select a hardware input to calibrate"
                );
                self.show(id)
            }
            "updates" => {
                self.show(id);
                if !self.updates.available() {
                    self.updates.start(false)
                }
            }
            "check" => self.updates.start(false),
            "download" => self.updates.start(true),
            "release" => {
                let offer = self.updates.offer.as_ref().context("Check again")?;
                cx.open_url(&format!(
                    "https://github.com/mixxorz/Field/releases/tag/{}",
                    offer.tag
                ));
            }
            "auto" => {
                self.l.prefs.data["autoUpdates"] = json!(self.l.prefs.data["autoUpdates"] != true);
                if self.l.prefs.data["autoUpdates"] == true {
                    self.updates.start(false)
                }
                self.l.prefs.save()?
            }
            "change-channel" => {
                ensure!(!self.updates.busy(), "Check in progress");
                self.updates.nightly = !self.updates.nightly;
                self.l.prefs.data["updateChannel"] = json!(if self.updates.nightly {
                    "nightly"
                } else {
                    "stable"
                });
                self.l.prefs.save()?;
                self.updates.start(false)
            }
            "install" => {
                ensure!(
                    !self.l.running && !self.l.locked() && self.l.finished.is_none(),
                    "End recording and stop first"
                );
                self.l.prefs.save()?;
                self.updates
                    .stage
                    .take()
                    .context("Check again")?
                    .install(self.updates.nightly)?;
                cx.quit()
            }
            "ignore" => {}
            _ => self.show(id),
        }
        if self.quit && self.l.finished.is_none() {
            cx.quit()
        }
        let _ = w;
        Ok(())
    }
}
use anyhow::Context as _;
impl Ui {
    fn notes(&self) -> Vec<String> {
        self.updates
            .offer
            .iter()
            .flat_map(|o| o.notes.lines())
            .flat_map(|s| {
                s.chars()
                    .collect::<Vec<_>>()
                    .chunks(62)
                    .map(|c| c.iter().collect())
                    .collect::<Vec<_>>()
            })
            .collect()
    }
    fn input(&self, f: &mut Frame, x: f32, y: f32, w: f32, i: usize) {
        let enabled = self.editable(i);
        let active = enabled && self.edit == Some(i);
        let free = matches!(self.panel.as_str(), "finish" | "note");
        let ink = if enabled { WHITE } else { 0x81858d };
        let r = [x, y, w, 26.];
        f.rect(r, if active { 0xbd803f } else { 0x303238 });
        f.rect([x + 1., y + 1., w - 2., 24.], SUB);
        let placeholder = self.panel == "finish" && !active && self.fields[i].is_empty();
        let text = if placeholder {
            "Optional".to_string()
        } else {
            format!("{}{}", self.fields[i], if active { "│" } else { "" })
        };
        f.field(
            [x, y, if free { w } else { w - 17. }, 26.],
            if placeholder { MUTED } else { ink },
            &text,
            free,
        );
        if enabled {
            f.hit(r, &format!("edit{i}"))
        }
        if !free {
            for (dy, action, glyph) in [(1., "inc", "▴"), (13., "dec", "▾")] {
                let button = [x + w - 19., y + dy, 18., 12.];
                f.rect(
                    button,
                    if enabled && inside(button, self.ptr) {
                        0x393127
                    } else {
                        0x25272c
                    },
                );
                f.center(x + w - 10., y + dy - 1., 11., ink, glyph);
                if enabled {
                    f.hit(button, &format!("{action}{i}"))
                }
            }
        }
    }
    pub(super) fn overlay(&self, f: &mut Frame, w: f32, h: f32) {
        let choices = self.choices();
        if !self.panel.is_empty() && (choices.is_empty() || !self.submenu.is_empty()) {
            self.panel_ui(f, w, h)
        }
        if !choices.is_empty() {
            self.dropdown(f, w, h, &choices)
        }
        if !self.l.error.is_empty() {
            f.rect([8., h - 32., w - 16., 30.], 0x542b26);
            f.field([10., h - 30., w - 20., 26.], WHITE, &self.l.error, false);
            f.hit([8., h - 32., w - 16., 30.], "ignore")
        }
    }
    fn dropdown(&self, f: &mut Frame, w: f32, h: f32, choices: &[String]) {
        let name = self.trigger();
        let Some(&(trigger, _)) = f.hits.iter().find(|(_, id)| id == name) else {
            return;
        };
        let width = match name {
            "device" => 580.,
            "menu" => 238.,
            _ => trigger[2].max(88.),
        };
        let rows = choices.len().min(PAGE);
        let footer = if name == "menu" {
            26.
        } else if choices.len() > PAGE {
            30.
        } else {
            0.
        };
        let [x, y, _, height] = popup(trigger, w, h, width, rows as f32 * 26. + 8. + footer);
        f.hits.clear();
        f.hit([0., 0., w, h], "dismiss");
        f.rect([x - 1., y - 1., width + 2., height + 2.], 0x45484e);
        f.rect([x, y, width, height], SUB);
        f.hit([x, y, width, height], "ignore");
        let start = self.scroll.min(choices.len() - rows);
        for (i, label) in choices.iter().enumerate().skip(start).take(rows) {
            let r = [x + 4., y + 4. + 26. * (i - start) as f32, width - 8., 26.];
            if !self.enabled(i) {
                f.field(r, MUTED, label, false);
                continue;
            }
            let selected = i == self.highlighted || inside(r, f.pointer);
            if selected {
                f.rect(r, 0x393127)
            }
            f.field(r, if selected { 0xffae55 } else { WHITE }, label, false);
            f.hit(r, &format!("pick{i}"));
        }
        let bottom = y + height - footer;
        if name == "menu" {
            f.text(
                x + 12.,
                bottom + 4.,
                11.,
                MUTED,
                &format!("Field   {} GPL-3.0-or-later", crate::VERSION),
            );
        } else if choices.len() > PAGE {
            f.btn(x + 2., bottom, 24., "back", "↑");
            f.btn(x + width - 26., bottom, 24., "next", "↓");
            f.center(
                x + width / 2.,
                bottom + 6.,
                11.,
                MUTED,
                &format!(
                    "{}/{}",
                    (start + rows).div_ceil(PAGE),
                    choices.len().div_ceil(PAGE)
                ),
            );
        }
    }
    fn panel_ui(&self, f: &mut Frame, w: f32, h: f32) {
        let name = self.panel.as_str();
        if name == "report" {
            let Some(r) = self.report.as_ref() else {
                return;
            };
            // The report is modal over the running capture. Only its controls
            // receive input. Keep the same maximum footprint as the Qt dialog.
            f.hits.clear();
            f.ops.push(Paint::Grid([0., 0., w, h], 0x000000a8));
            let width = (w - 24.).min(1160.);
            let height = (h - 32.).min(850.);
            let (x, y) = (((w - width) / 2.).floor(), ((h - height) / 2.).floor());
            let (w, h) = (width, height);
            f.rect([x - 1., y - 1., w + 2., h + 2.], 0x494a4b);
            f.rect([x, y, w, h], PANEL);
            f.rect([x, y, w, 31.], SUB);
            let live = self.l.log.as_ref().is_some_and(|log| log.path == r.path);
            let title = if self.follow {
                "Live history Change range to pause"
            } else if live {
                "History snapshot"
            } else {
                "Session report"
            };
            f.strong(x + 14., y + 6., 15., WHITE, title);
            f.text(x + w - 55., y + 8., 12., MUTED, "UTC");
            let y = y + 32.;
            let h = h - 32.;
            f.text(x + 13., y + 14., 12., WHITE, "Range (s)");
            self.input(f, x + 80., y + 8., 105., 0);
            f.text(x + 191., y + 13., 12., MUTED, "to");
            self.input(f, x + 212., y + 8., 105., 1);
            f.btn(x + 323., y + 8., 58., "apply", "Apply");
            f.btn(x + 386., y + 8., 84., "reload", "Reload full");
            for (i, (key, label)) in [
                ("csv", "CSV"),
                ("png", "Chart PNG"),
                ("pdf", "Create PDF"),
                ("dismiss", "Done"),
            ]
            .iter()
            .enumerate()
            {
                f.btn(x + w - 382. + 93. * i as f32, y + 8., 86., key, label)
            }
            let (ox, oy) = (x, y + 40.);
            let mut g = Frame::default();
            let height = (h - 117.).max(125. + r.series.len() as f32 * 53.);
            crate::chart::chart(&mut g, r, w, height, None);
            let k = (h - 117.) / height;
            for op in g.ops {
                match op {
                    Paint::Text((x, y), size, c, s, _, _) => f.text(
                        ox + x,
                        oy + y * k,
                        size * k,
                        c,
                        &short(&s, (w / 8.) as usize),
                    ),
                    Paint::Line((x, y), (u, v), c) => {
                        f.line((ox + x, oy + y * k), (ox + u, oy + v * k), c)
                    }
                    _ => {}
                }
            }
            f.rect([x + 10., y + h - 75., w - 20., 68.], SUB);
            if r.notes.is_empty() {
                f.text(x + 18., y + h - 69., 12., MUTED, "No notes or alarm events")
            }
            for (i, s) in r.notes.iter().skip(self.scroll).take(3).enumerate() {
                f.field(
                    [x + 10., y + h - 76. + i as f32 * 19., w - 130., 26.],
                    MUTED,
                    s,
                    false,
                )
            }
            if r.notes.len() > 3 {
                f.btn(x + w - 112., y + h - 64., 40., "back", "↑");
                f.btn(x + w - 64., y + h - 64., 40., "next", "↓")
            }
            return;
        }
        let data = &self.l.prefs.data;
        let dose = name == "meter" && matches!(self.fields[0].as_str(), "NIOSH" | "OSHA PEL");
        let leq = name == "meter" && self.fields[0] == "Leq";
        let ph = match name {
            "graph" => 352.,
            "meter" if dose => 173.,
            "meter" if leq => 310.,
            "meter" => 276.,
            "finish" => 278.,
            "note" | "alarm" => 172.,
            "close" | "restart" => 155.,
            "cal" => 303.,
            "updates" if TAG.is_none() => 122.,
            "updates" => {
                202. + self.notes().len().min(10) as f32 * 18.
                    + if self.updates.busy() { 0. } else { 42. }
            }
            _ => 456.,
        };
        let pw = if name == "graph" { 470. } else { 496. };
        let x = (w - pw) / 2.;
        let y = match name {
            "graph" => 10.,
            // Keep the live reading visible while editing a card in a short window.
            "meter" if self.mode != 3 => ((h - ph) / 2.).max(226.).min(h - ph - 12.),
            _ => (h - ph) / 2.,
        };
        let a = x + 17.;
        let b = x + pw - 18.;
        let d = y + 51.;
        let bottom = y + ph - 42.;
        if name != "graph" {
            f.hits.clear();
            f.hit([0., 0., w, h], "ignore")
        }
        f.rect([x - 1., y - 1., pw + 2., ph + 2.], 0x42454c);
        f.rect([x, y, pw, ph], 0x131519);
        f.hit([x, y, pw, ph], "ignore");
        if name == "graph" {
            let plot = &data["plot"];
            let unit = if self.l.prefs.bounds(self.l.e.offset).2 {
                "dB SPL"
            } else {
                "dBFS"
            };
            let col = |i: usize| a + i as f32 * 149.;
            f.strong(a, y + 12., 16., WHITE, "Graph settings");
            f.strong(a, y + 46., 13., ORANGE, "RTA");
            for (i, k) in ["Style", "Scale"].iter().enumerate() {
                f.text(col(i), y + 69., 12., WHITE, k);
                f.btn(col(i), y + 87., 136., k, plot[k].as_str().unwrap());
            }
            f.text(col(2), y + 69., 12., WHITE, "Peak source");
            f.btn(
                col(2),
                y + 87.,
                136.,
                "peak-source",
                if self.l.e.rta.raw_peaks {
                    "Unaveraged"
                } else {
                    "Follow average"
                },
            );
            for (i, k) in [format!("Top {unit}"), format!("Bottom {unit}")]
                .iter()
                .enumerate()
            {
                f.text(col(i), y + 122., 12., WHITE, k);
                self.input(f, col(i), y + 140., 136., i)
            }
            let hold = data["rtaPeakHold"].as_f64().unwrap_or(0.) > 0.;
            f.text(col(2), y + 122., 12., WHITE, "Peak hold");
            f.btn(col(2), y + 140., 56., "hold", &on(hold));
            let duration = format!("{} s", data["rtaPeakDuration"]);
            let dx = col(2) + 62.;
            if hold {
                f.btn(dx, y + 140., 74., "seconds", &duration);
            } else {
                f.rect([dx, y + 140., 74., 26.], SUB);
                f.field([dx, y + 140., 74., 26.], 0x81858d, &duration, false);
            }
            f.rect([a, y + 187., b - a, 1.], 0x34373b);
            f.strong(a, y + 203., 13., ORANGE, "Spectrogram");
            for (col_id, (i, k)) in [(2, "History (s)"), (4, "Ceiling dBFS"), (3, "Floor dBFS")]
                .iter()
                .enumerate()
            {
                f.text(col(col_id), y + 228., 12., WHITE, k);
                self.input(f, col(col_id), y + 246., 136., *i)
            }
            f.btn(b - 85., bottom, 85., "settings-done", "Done");
            return;
        }
        let meter_title = format!("Meter {}", self.slot + 1);
        let title = match name {
            "cal" => "Set calibration",
            "alarm" => "Recording alarm",
            "meter" => &meter_title,
            "note" => "Session note",
            "finish" => "Recording stopped",
            "close" => "End recording and close?",
            "updates" => "Software Updates",
            "restart" => "Install and restart?",
            _ => "Field",
        };
        f.strong(a, y + 14., 17., 0xf0eee9, title);
        if matches!(name, "updates" | "restart") {
            f.btn(b - 65., y + 10., 65., "dismiss", "Close")
        }
        let label =
            |f: &mut Frame, i: usize, s: &str| f.strong(a, d + i as f32 * 34. + 5., 12., MUTED, s);
        let option = |f: &mut Frame, i: usize, s: &str, id: &str, t: &str| {
            label(f, i, s);
            let w = 230.;
            f.btn(b - w, d + i as f32 * 34., w, id, t)
        };
        let input = |f: &mut Frame, i: usize, s: &str, j: usize| {
            label(f, i, s);
            self.input(f, b - 143., d + i as f32 * 34., 143., j)
        };
        match name {
            "close" => {
                label(f, 0, "Your flushed capture will be kept.");
                f.btn(a, d + 50., 200., "confirm", "End and close");
                f.btn(a + 210., d + 50., 200., "dismiss", "Keep recording")
            }
            "restart" => {
                label(f, 0, "Restart clears live history.");
                f.btn(a, d + 44., 250., "install", "Install & Restart")
            }
            "meter" => {
                let v = &self.fields;
                option(f, 0, "Response", "response", &v[0]);
                if dose {
                    label(f, 1, "Exposure A Slow only estimate")
                } else {
                    option(f, 1, "Weighting", "weight", &v[1]);
                    if leq {
                        input(f, 2, "Leq window (minutes)", 2)
                    }
                    let n = if leq { 3 } else { 2 };
                    let unit = if self.l.e.offset.is_some() {
                        "dB SPL"
                    } else {
                        "dBFS"
                    };
                    option(f, n, "Level colors", "colors", &v[3]);
                    input(f, n + 1, &format!("Warning  {unit}"), 4);
                    input(f, n + 2, &format!("High  {unit}"), 5);
                }
            }
            "cal" => {
                option(f, 0, "Method", "method", CAL[self.choice]);
                match self.choice {
                    2 => input(f, 1, "Reference A Slow (dB SPL)", 0),
                    3 => input(f, 1, "Manual offset (dB)", 0),
                    _ => {}
                }
                let [z, a] = self.l.e.levels();
                if !self.l.running || self.l.e.ticks == 0 {
                    label(f, 2, "Start input first for live readings");
                } else {
                    label(f, 2, &format!("Z Slow {z:.1}    A Slow {a:.1} dBFS"));
                    let v = self.fields[0].parse::<f64>().ok();
                    let preview = match self.choice {
                        4 => "Return to uncalibrated dBFS".into(),
                        3 => v
                            .map(|offset| format!("A Slow {:.1} dB SPL with offset", a + offset))
                            .unwrap_or_default(),
                        _ if self.l.e.ticks < 50 => "Waiting for five seconds".into(),
                        i => {
                            let spread = self.l.e.spread(usize::from(i == 2));
                            let (unit, offset) = match i {
                                2 => ("A", v.map(|value| value - a)),
                                1 => ("Z", Some(114. - z)),
                                _ => ("Z", Some(94. - z)),
                            };
                            let offset = offset
                                .map(|value| format!("    /    Offset {value:+.2} dB"))
                                .unwrap_or_default();
                            format!("{unit} range {spread:.2} dB{offset}")
                        }
                    };
                    label(f, 3, &preview);
                }
                label(
                    f,
                    5,
                    "Stabilize for 5 s. Keep gain unchanged. Clear overload first.",
                )
            }
            "alarm" => {
                input(f, 0, "Shared limit dB SPL", 0);
                label(f, 1, "Calibrated recordings only. Set 0 to disable.")
            }
            "note" | "finish" => {
                for (i, key) in ["Name", "Venue", "Operator"]
                    .iter()
                    .take(self.fields.len())
                    .enumerate()
                {
                    label(f, i, if name == "note" { "Note" } else { key });
                    self.input(f, a + 85., d + i as f32 * 34., pw - 120., i);
                }
                if let Some(path) = &self.l.finished {
                    f.field(
                        [a - 8., d + 104., pw - 20., 26.],
                        MUTED,
                        &path.display().to_string(),
                        true,
                    );
                    f.text(
                        a,
                        d + 139.,
                        12.,
                        MUTED,
                        "Keep original or close to leave this file unchanged.",
                    );
                    f.btn(a, bottom, 135., "dismiss", "Keep original");
                    f.btn(a + 145., bottom, 108., "field", "Save as…")
                }
            }
            "updates" => {
                let u = &self.updates;
                label(
                    f,
                    0,
                    &format!(
                        "Installed   {}   {}",
                        TAG.unwrap_or("Development build"),
                        crate::VERSION
                    ),
                );
                f.field([a - 8., d + 34., pw - 18., 26.], WHITE, &u.status, false);
                if let Some(progress) = u
                    .status
                    .strip_prefix("Downloading")
                    .and_then(|v| v.trim().strip_suffix('%'))
                    .and_then(|v| v.parse::<f32>().ok())
                {
                    f.rect([a, d + 60., b - a, 3.], SUB);
                    f.rect(
                        [a, d + 60., (b - a) * progress.clamp(0., 100.) / 100., 3.],
                        ORANGE,
                    );
                }
                if TAG.is_some() {
                    option(
                        f,
                        2,
                        "Channel",
                        "switch",
                        if u.nightly { "Nightly" } else { "Stable" },
                    );
                    option(
                        f,
                        3,
                        "Check every 6 hours",
                        "auto",
                        &on(data["autoUpdates"] == true),
                    );
                    for (i, s) in self.notes().iter().skip(self.scroll).take(10).enumerate() {
                        f.field(
                            [a - 8., d + 144. + i as f32 * 18., pw - 18., 26.],
                            WHITE,
                            s,
                            false,
                        )
                    }
                    if !u.busy() {
                        f.btn(a, bottom, 126., "check", "Check again");
                        if u.stage.is_some() {
                            f.btn(a + 133., bottom, 180., "restart", "Install & Restart")
                        } else if u.offer.is_some() {
                            if KEY.is_some() {
                                f.btn(a + 133., bottom, 180., "download", "Download")
                            } else {
                                f.btn(a + 133., bottom, 180., "release", "View release")
                            }
                        }
                    }
                }
            }
            _ => {}
        }
        if name == "meter" {
            f.btn(b - 85., bottom, 85., "settings-done", "Done");
        } else if matches!(name, "cal" | "alarm" | "note" | "finish") {
            if name != "finish" {
                f.btn(b - 182., bottom, 86., "dismiss", "Cancel")
            }
            f.btn(
                b - 88.,
                bottom,
                88.,
                "save",
                if matches!(name, "note" | "finish") {
                    "Save"
                } else {
                    "OK"
                },
            )
        }
    }
}

#[cfg(test)]
mod tests {
    use super::popup;
    #[test]
    fn dropdowns_stay_attached_and_clear_the_window_edges() {
        for w in [960., 1120., 1440.] {
            let [x, y, width, _] = popup([w - 49., 5., 39., 26.], w, 540., 238., 164.);
            assert!(x <= w - 49. && x + width <= w - 4.);
            assert_eq!(y, 34.);
            let [x, y, _, height] = popup([115., 375., 110., 26.], w, 540., 110., 164.);
            assert_eq!(x, 115.);
            assert_eq!(y + height, 372.);
            let [x, y, _, height] = popup([345., 42., 78., 26.], w, 540., 88., 350.);
            assert_eq!((x, y), (345., 71.));
            assert!(y + height < 540.);
        }
    }
}
