// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use crate::update::{KEY, TAG};
use serde_json::Value;
fn cycle(v: &mut Value, choices: &[&str]) {
    let n = choices.iter().position(|x| v == x).unwrap_or_default();
    *v = json!(choices[(n + 1) % choices.len()])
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
        let path = self
            .report
            .as_ref()
            .context("Choose a session")?
            .path
            .clone();
        self.open_report(path)
    }
    fn open_report(&mut self, path: PathBuf) -> Result<()> {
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
        if name == "channel" {
            self.scroll = self.l.ch.saturating_sub(3).min(self.max_scroll())
        }
    }
    fn choices(&self) -> Vec<String> {
        match self.panel.as_str() {
            "device" => {
                let mut ds = self
                    .l
                    .devices
                    .iter()
                    .map(|d| {
                        format!(
                            "{}{}    ·   {} ch   ·   {} Hz{}",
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
                ds.push(Device::demo().name);
                ds.extend(self.l.notices.clone());
                if self.l.scanning() {
                    ds.push("Scanning devices…".into())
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
    pub(super) fn max_scroll(&self) -> usize {
        match self.panel.as_str() {
            "report" => self
                .report
                .as_ref()
                .map(|r| r.notes.len().saturating_sub(3))
                .unwrap_or(0),
            "updates" => self.notes().len().saturating_sub(10),
            _ => self.choices().len().saturating_sub(12),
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
        if k.key == "enter" {
            if self.panel == "graph" {
                self.apply_plot()?;
                self.edit = None;
                return Ok(());
            }
            if matches!(
                self.panel.as_str(),
                "finish" | "meter" | "note" | "alarm" | "cal"
            ) {
                return self.action("save", w, cx);
            }
        }
        if k.key == "tab"
            && !self.fields.is_empty()
            && (self.panel != "cal" || matches!(self.choice, 2 | 3))
        {
            self.edit = Some(self.edit.map(|v| (v + 1) % self.fields.len()).unwrap_or(0));
            if self.panel == "meter" && self.edit.unwrap() < 2 {
                self.edit = Some(2)
            }
            if self.panel == "meter" && self.edit == Some(3) {
                self.edit = Some(4)
            }
            self.replace = true;
            return Ok(());
        }
        let Some(i) = self.edit else { return Ok(()) };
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
        if self.panel == "graph" {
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
            "meter" => {
                let s = Slot(f[1].clone(), f[0].clone(), f[2].parse()?);
                ensure!((1..=120).contains(&s.2), "Use 1–120 whole minutes");
                let key = self.color_key();
                if !s.dose() {
                    let pair = if f[3] == "On" {
                        let a = f[4].parse::<f64>()?;
                        let b = f[5].parse::<f64>()?;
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
            }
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
                "reset" | "device" | "channel" | "layout" | "cal" | "alarm" | "refresh"
            ) || id.starts_with("meter"))
        {
            anyhow::bail!("End recording first")
        }
        if let Some(i) = id.strip_prefix("edit") {
            self.edit = Some(i.parse()?);
            self.replace = true;
            self.follow = false;
            return Ok(());
        }
        if let Some(i) = id.strip_prefix("pick") {
            let i = i.parse::<usize>()?;
            let l = &mut self.l;
            match self.panel.as_str() {
                "device" => {
                    ensure!(i <= l.devices.len(), "Input unavailable");
                    l.choose(l.devices.get(i).cloned().unwrap_or_else(Device::demo), None)?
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
                "layout" => {
                    l.prefs.data["meterLayout"] = json!(i);
                    l.reset()
                }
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
                    self.l.start()
                }
            }
            "record" => {
                if !self.l.pending {
                    self.l.record()?
                }
            }
            "end" => {
                self.l.stop();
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
            "dismiss" => {
                if self.panel == "finish" {
                    self.l.finished = None
                }
                self.report = None;
                self.show("")
            }
            "save" => self.save()?,
            "back" => {
                self.scroll =
                    self.scroll
                        .saturating_sub(if self.panel == "report" { 3 } else { 10 })
            }
            "next" => {
                self.scroll = (self.scroll + if self.panel == "report" { 3 } else { 10 })
                    .min(self.max_scroll())
            }
            "method" => {
                self.choice = (self.choice + 1) % CAL.len();
                self.edit = None;
                if self.choice == 3 {
                    self.fields[0] = self.l.e.offset.unwrap_or(120.).to_string()
                }
            }
            "response" | "weight" => {
                let (i, opts) = if id == "response" {
                    (0, &MODES[..])
                } else {
                    (1, &CURVES[..])
                };
                let n = opts.iter().position(|&v| v == self.fields[i]).unwrap_or(0);
                self.fields[i] = opts[(n + 1) % opts.len()].into()
            }
            "colors" => toggle(&mut self.fields[3]),
            "Axis" | "Style" | "Scale" | "hold" | "seconds" => {
                let d = &mut self.l.prefs.data;
                match id {
                    "Axis" => cycle(&mut d["plot"][id], &["Log", "Third octave", "Linear"]),
                    "Style" => cycle(&mut d["plot"][id], &["Bars", "Line"]),
                    "Scale" => cycle(&mut d["plot"][id], &["Calibrated", "Digital"]),
                    "hold" => {
                        d["rtaPeakHold"] = if d["rtaPeakHold"].as_f64().unwrap_or(0.) > 0. {
                            json!(0)
                        } else {
                            d["rtaPeakDuration"].clone()
                        }
                    }
                    _ => {
                        let n = HOLDS
                            .iter()
                            .position(|x| Some(*x) == d["rtaPeakDuration"].as_f64())
                            .unwrap_or(1);
                        d["rtaPeakDuration"] = json!(HOLDS[(n + 1) % HOLDS.len()]);
                        if d["rtaPeakHold"].as_f64().unwrap_or(0.) > 0. {
                            d["rtaPeakHold"] = d["rtaPeakDuration"].clone()
                        }
                    }
                }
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
            "apply" => {
                self.follow = false;
                self.report
                    .as_mut()
                    .unwrap()
                    .select(self.fields[0].parse()?, self.fields[1].parse()?)?;
                self.scroll = 0
            }
            "pdf" | "csv" | "png" | "field" => self.picker(id.into(), cx),
            "cal" => {
                ensure!(!self.l.demo(), "Select a hardware input to calibrate");
                self.show(id)
            }
            "updates" => {
                self.show(id);
                self.updates.start(false)
            }
            "check" => self.updates.start(false),
            "download" => self.updates.start(true),
            "auto" => {
                self.l.prefs.data["autoUpdates"] = json!(self.l.prefs.data["autoUpdates"] != true);
                if self.l.prefs.data["autoUpdates"] == true {
                    self.updates.start(false)
                }
                self.l.prefs.save()?
            }
            "switch" => {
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
        let active = self.edit == Some(i);
        let text = &self.fields[i];
        let n = (w / 8.) as usize;
        // Keep the sign and integer digits visible for migrated full-precision
        // offsets. Only scroll to the end while typing free-form metadata.
        let room = n.saturating_sub(2);
        let s = if matches!(self.panel.as_str(), "finish" | "note") {
            text.chars()
                .skip(text.chars().count().saturating_sub(room))
                .collect::<String>()
        } else if text.len() > room {
            short(text, room)
        } else {
            text.clone()
        };
        f.btn(
            x,
            y,
            w,
            &format!("edit{i}"),
            &format!("{}{}", s, if active { "│" } else { "" }),
        );
        if active {
            f.rect([x, y + 25., w, 1.], ORANGE)
        }
    }
    pub(super) fn overlay(&self, f: &mut Frame, w: f32, h: f32) {
        if !self.panel.is_empty() {
            self.panel_ui(f, w, h)
        }
        if !self.l.error.is_empty() {
            f.rect([8., h - 32., w - 16., 30.], 0x542b26);
            f.text(18., h - 26., 13., WHITE, &short(&self.l.error, 118));
            f.hit([8., h - 32., w - 16., 30.], "ignore")
        }
    }
    fn panel_ui(&self, f: &mut Frame, w: f32, h: f32) {
        let name = self.panel.as_str();
        if name == "report" {
            let Some(r) = self.report.as_ref() else {
                return;
            };
            f.hits.clear();
            f.rect([0., 0., w, h], BG);
            f.text(13., 14., 12., WHITE, "Range (s)");
            self.input(f, 80., 8., 93., 0);
            self.input(f, 180., 8., 93., 1);
            f.btn(280., 8., 63., "apply", "Apply");
            f.btn(350., 8., 90., "reload", "Reload full");
            if self.follow {
                f.text(450., 13., 12., ORANGE, "Following live")
            }
            for (i, (key, label)) in [
                ("csv", "CSV"),
                ("png", "Chart PNG"),
                ("pdf", "Create PDF"),
                ("dismiss", "Done"),
            ]
            .iter()
            .enumerate()
            {
                f.btn(w - 382. + 93. * i as f32, 8., 86., key, label)
            }
            let mut g = Frame::default();
            let height = (h - 117.).max(125. + r.series.len() as f32 * 53.);
            crate::chart::chart(&mut g, r, w, height, None);
            let k = (h - 117.) / height;
            for op in g.ops {
                match op {
                    Paint::Text((x, y), size, c, s, _, _) => {
                        f.text(x, 40. + y * k, size * k, c, &short(&s, (w / 8.) as usize))
                    }
                    Paint::Line((x, y), (u, v), c) => f.line((x, 40. + y * k), (u, 40. + v * k), c),
                    _ => {}
                }
            }
            for (i, s) in r.notes.iter().skip(self.scroll).take(3).enumerate() {
                f.text(18., h - 69. + i as f32 * 19., 12., MUTED, &short(s, 106))
            }
            if r.notes.len() > 3 {
                f.btn(w - 112., h - 64., 40., "back", "↑");
                f.btn(w - 64., h - 64., 40., "next", "↓")
            }
            return;
        }
        let pw = if name == "device" {
            690.
        } else if name == "graph" {
            330.
        } else {
            496.
        };
        let x = if name == "graph" {
            w - pw - 16.
        } else {
            (w - pw) / 2.
        };
        let y = (h - 456.) / 2.;
        let a = x + 17.;
        let b = x + pw - 18.;
        let d = y + 55.;
        if name != "graph" {
            f.hits.clear();
            f.hit([0., 0., w, h], "ignore")
        }
        f.rect([x - 1., y - 1., pw + 2., 458.], 0x42454c);
        f.rect([x, y, pw, 456.], 0x131519);
        f.hit([x, y, pw, 456.], "ignore");
        let title = match name {
            "graph" => "Graph settings",
            "cal" => "Set calibration",
            "alarm" => "Recording alarm",
            "meter" => "Meter settings",
            "device" => "Input",
            "channel" => "Channel",
            "layout" => "SPL meter layout",
            "note" => "Session note",
            "finish" => "Recording stopped",
            "close" => "End recording and close?",
            "menu" => "Field",
            "band" => "Banding",
            "avg" => "Average",
            "ppo" => "Spectrogram",
            "updates" => "Check for Updates",
            "restart" => "Install and restart? ",
            _ => "Field",
        };
        f.text(a, y + 14., 16., WHITE, title);
        f.btn(
            b - 65.,
            y + 10.,
            65.,
            "dismiss",
            if name == "graph" { "Done" } else { "Close" },
        );
        let label =
            |f: &mut Frame, i: usize, s: &str| f.text(a, d + i as f32 * 34. + 5., 12., MUTED, s);
        let option = |f: &mut Frame, i: usize, s: &str, id: &str, t: &str| {
            label(f, i, s);
            let w = if name == "graph" { 143. } else { 230. };
            f.btn(b - w, d + i as f32 * 34., w, id, t)
        };
        let input = |f: &mut Frame, i: usize, s: &str, j: usize| {
            label(f, i, s);
            self.input(f, b - 143., d + i as f32 * 34., 143., j)
        };
        let data = &self.l.prefs.data;
        match name {
            "menu" => {
                for (i, (id, s)) in [
                    ("reports", "Reports…"),
                    ("recent", "Reopen last session"),
                    ("alarm", "Recording alarm…"),
                    (
                        "updates",
                        if self.updates.offer.is_some() {
                            "●  Update available"
                        } else {
                            "Check for Updates…"
                        },
                    ),
                    ("close", "Close Field"),
                ]
                .iter()
                .enumerate()
                {
                    f.btn(a, d + 36. * i as f32, pw - 34., id, s)
                }
                label(
                    f,
                    10,
                    &format!("Field   {}    ·    GPL-3.0-or-later", crate::VERSION),
                )
            }
            "close" => {
                label(f, 0, "Your flushed capture will be kept.");
                f.btn(a, d + 50., 200., "confirm", "End and close");
                f.btn(a + 210., d + 50., 200., "dismiss", "Keep recording")
            }
            "restart" => {
                label(f, 0, "Restart clears live history.");
                f.btn(a, d + 44., 250., "install", "Install & Restart")
            }
            "graph" => {
                for (i, k) in ["Axis", "Style", "Scale"].iter().enumerate() {
                    option(f, i, k, k, data["plot"][k].as_str().unwrap())
                }
                let unit = if self.l.prefs.bounds(self.l.e.offset).2 {
                    "dB SPL"
                } else {
                    "dBFS"
                };
                input(f, 3, &format!("Top  {unit}"), 0);
                input(f, 4, &format!("Bottom  {unit}"), 1);
                option(
                    f,
                    5,
                    "Peak Hold",
                    "hold",
                    &on(data["rtaPeakHold"].as_f64().unwrap_or(0.) > 0.),
                );
                option(
                    f,
                    6,
                    "Hold time",
                    "seconds",
                    &format!("{} s", data["rtaPeakDuration"]),
                );
                label(f, 7, "SPECTROGRAM");
                input(f, 8, "History (s)", 2);
                input(f, 9, "Floor  dBFS", 3);
                input(f, 10, "Ceiling  dBFS", 4)
            }
            "meter" => {
                let v = &self.fields;
                option(f, 0, "Response", "response", &v[0]);
                option(f, 1, "Weighting", "weight", &v[1]);
                input(f, 2, "Leq window (minutes)", 2);
                label(f, 3, "Exposure   ·   A Slow only   ·   estimate");
                let unit = if self.l.e.offset.is_some() {
                    "dB SPL"
                } else {
                    "dBFS"
                };
                option(f, 4, "Level colors", "colors", &v[3]);
                input(f, 5, &format!("Warning  {unit}"), 4);
                input(f, 6, &format!("High  {unit}"), 5)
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
                    label(f, 3, "Start input first for live readings");
                } else {
                    label(f, 3, &format!("Z Slow {z:.1}    A Slow {a:.1} dBFS"));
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
                    label(f, 4, &preview);
                }
                label(
                    f,
                    6,
                    "Keep gain unchanged. Clear overload before measuring.",
                )
            }
            "alarm" => {
                input(f, 0, "Shared limit   ·   dB SPL", 0);
                label(f, 1, "Calibrated recordings only. Set 0 to disable.")
            }
            "note" | "finish" => {
                for (i, s) in ["Name", "Venue", "Operator"]
                    .iter()
                    .take(self.fields.len())
                    .enumerate()
                {
                    label(f, 2 * i, if name == "note" { "Note" } else { s });
                    self.input(f, a, d + (2 * i + 1) as f32 * 34., pw - 35., i)
                }
                if let Some(p) = &self.l.finished {
                    label(f, 7, &short(&p.display().to_string(), 64));
                    f.btn(a, d + 345., 148., "dismiss", "Keep original");
                    f.btn(a + 154., d + 345., 144., "field", "Save as…")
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
                label(f, 1, &short(&u.status, 64));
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
                        f.text(a, d + 144. + i as f32 * 18., 11., WHITE, s)
                    }
                    if !u.busy() {
                        f.btn(a, d + 345., 126., "check", "Check again");
                        if u.stage.is_some() {
                            f.btn(a + 133., d + 345., 180., "restart", "Install & Restart")
                        } else if u.offer.is_some() && KEY.is_some() {
                            f.btn(a + 133., d + 345., 180., "download", "Download")
                        }
                    }
                }
            }
            _ => {
                let choices = self.choices();
                for (i, s) in choices.iter().enumerate().skip(self.scroll).take(12) {
                    f.btn(
                        a,
                        d + 29. * (i - self.scroll) as f32,
                        pw - 35.,
                        &format!("pick{i}"),
                        &short(s, ((pw - 40.) / 7.8) as usize),
                    )
                }
                if choices.len() > 12 {
                    f.btn(a, d + 352., 86., "back", "↑");
                    f.center(
                        x + pw / 2.,
                        d + 358.,
                        12.,
                        MUTED,
                        &format!(
                            "{} – {} / {}",
                            self.scroll + 1,
                            (self.scroll + 12).min(choices.len()),
                            choices.len()
                        ),
                    );
                    f.btn(b - 86., d + 352., 86., "next", "↓")
                }
            }
        }
        if matches!(name, "meter" | "cal" | "alarm" | "note" | "finish") {
            f.btn(b - 133., d + 345., 133., "save", "Save")
        }
    }
}
