// SPDX-License-Identifier: GPL-3.0-or-later
use crate::{
    audio::{self, Device, Input, Packet},
    dsp::*,
    raster::Raster,
    report::*,
    settings::{Settings, identity},
};
use anyhow::{Result, ensure};
use crossbeam_channel::Receiver;
use serde_json::{Value, json};
use std::{f64::consts::TAU, path::PathBuf, time::Instant};
pub const CAL: [&str; 5] = [
    "94 dB calibrator",
    "114 dB calibrator",
    "Match A Slow reference",
    "Manual offset",
    "Clear calibration",
];
type Scan = Receiver<Result<Vec<Device>>>;
pub struct Live {
    pub prefs: Settings,
    pub devices: Vec<Device>,
    pub dev: Device,
    pub ch: usize,
    pub e: Engine,
    pub raster: Raster,
    pub log: Option<Log>,
    pub finished: Option<PathBuf>,
    pub running: bool,
    // Snapshot the columns at Record, even while waiting for the first packet.
    pub pending: Option<usize>,
    pub ready: [bool; 2],
    pub notices: Vec<String>,
    pub error: String,
    scans: [Option<Scan>; 2],
    selected: bool,
    driver: Option<Input>,
    origin: f64,
    started: Instant,
    arrived: Option<Instant>,
    opened: bool,
    expected: u64,

    profile: Value,
    record_start: f64,
    rng: u64,
}
impl Live {
    pub fn new(prefs: Settings, demo: bool) -> Self {
        let e = Engine::new(48000, prefs.slots(), demo.then_some(120.));
        let mut s = Self {
            prefs,
            devices: vec![],
            dev: if demo {
                Device::demo()
            } else {
                Device::unselected()
            },
            ch: 0,
            e,
            raster: Raster::default(),
            log: None,
            finished: None,
            running: false,
            pending: None,
            ready: [false, !cfg!(windows)],
            notices: vec![],
            error: String::new(),
            scans: [None, None],
            selected: demo,
            driver: None,
            origin: 0.,
            started: Instant::now(),
            arrived: None,
            opened: false,
            expected: 0,

            profile: Value::Null,
            record_start: 0.,
            rng: 21,
        };
        #[cfg(not(test))]
        s.scan_devices();
        s.reset();
        if demo {
            s.start().expect("developer input is available")
        }
        s
    }
    pub fn demo(&self) -> bool {
        self.dev.index == -1
    }
    pub fn locked(&self) -> bool {
        self.pending.is_some() || self.log.is_some()
    }
    pub fn volatile(&self, d: &Device) -> bool {
        self.devices.iter().filter(|x| x.name == d.name).count() > 1
    }
    pub fn caltext(&self) -> String {
        if self.demo() {
            "Simulated +120 dB".into()
        } else if let Some(v) = self.e.offset {
            format!(
                "Calibrated {v:+.2} dB{}",
                if self.volatile(&self.dev) {
                    " (temporary)"
                } else {
                    ""
                }
            )
        } else {
            "Uncalibrated".into()
        }
    }
    pub fn refresh(&mut self) {
        if self.running || self.locked() {
            return;
        }
        self.selected = false;
        self.dev = Device::unselected();
        self.ch = 0;
        self.e.offset = None;
        self.profile = Value::Null;
        self.reset();
        self.scan_devices();
    }
    fn scan_devices(&mut self) {
        self.devices.clear();
        self.notices.clear();
        self.ready = [false, !cfg!(windows)];
        self.scans = [
            Some(audio::scan(false)),
            cfg!(windows).then(|| audio::scan(true)),
        ];
    }
    pub fn scanning(&self) -> bool {
        self.scans.iter().any(Option::is_some)
    }
    pub fn status(&self) -> &'static str {
        if !self.running {
            return if self.scanning() {
                "Refreshing devices…"
            } else {
                "Stopped"
            };
        }
        if self.demo() {
            return "DEMO";
        }
        if self.arrived.is_some() {
            if self.e.elapsed < self.e.gap_until {
                return "Input gap";
            }
            return "LIVE";
        }
        if self.started.elapsed().as_secs() >= 3 {
            "Waiting for driver…"
        } else if self.opened {
            "Waiting for audio…"
        } else {
            "Opening input…"
        }
    }
    pub fn choose(&mut self, d: Device, ch: Option<usize>) -> Result<()> {
        ensure!(
            !self.locked() && d.index >= 0 && d.supported(),
            "Unavailable device or recording active"
        );
        self.stop();
        self.selected = true;
        let volatile = self.volatile(&d);
        let key = format!("channels/{}", identity(&d, 0));
        let fallback = if self.prefs.data["device"] == d.name {
            self.prefs.idx("channel")
        } else {
            0
        };
        self.ch = ch
            .unwrap_or_else(|| {
                if volatile {
                    0
                } else {
                    self.prefs.data[&key]
                        .as_u64()
                        .map(|v| v as usize)
                        .unwrap_or(fallback)
                }
            })
            .min(d.channels - 1);
        self.dev = d;
        let hash = identity(&self.dev, self.ch);
        let p = &mut self.prefs.data;
        let offset = if volatile {
            None
        } else {
            p[key] = json!(self.ch);
            p["device"] = json!(self.dev.name);
            p[format!("offset/{hash}")]
                .as_f64()
                .filter(|v| (30.0..=210.).contains(v))
        };
        self.profile = if volatile {
            Value::Null
        } else {
            p[format!("profile/{hash}")].clone()
        };
        self.e.offset = offset;
        self.reset();
        self.prefs.save()
    }
    pub fn set_layout(&mut self, count: usize) -> Result<()> {
        ensure!(
            (1..=self.e.slots.len()).contains(&count),
            "Invalid meter layout"
        );
        self.prefs.data["meterLayout"] = json!(count - 1);
        Ok(())
    }
    pub fn set_slot(&mut self, slot: usize, value: Slot) -> Result<()> {
        ensure!(!self.locked(), "End recording first");
        ensure!(slot < self.e.slots.len(), "Meter unavailable");
        if self.e.slots[slot] != value {
            self.prefs.data["slots"][slot] = json!(value);
            self.e.slots[slot] = value;
            self.e.meters[slot] = Meter::default();
        }
        Ok(())
    }
    pub fn reset(&mut self) {
        if self.locked() {
            return;
        }
        self.e = Engine::new(self.dev.rate, self.prefs.slots(), self.e.offset);
        self.configure(true);
    }
    pub fn configure(&mut self, all: bool) {
        let s = &self.prefs;
        let r = &mut self.e.rta;
        if all {
            r.band(PPO[s.idx("band").min(5)])
        }
        let tau = [0.125, 1., 0.][s.idx("avg").min(2)];
        let raw = s.data["rtaRawPeaks"] == true;
        if raw != r.raw_peaks || (!raw && tau != r.tau) {
            r.peaks.clear();
        }
        r.raw_peaks = raw;
        r.tau = tau;
        let hold = s.data["rtaPeakHold"].as_f64().unwrap_or(0.);
        if all || r.hold != (hold * self.dev.rate as f64).round() as usize {
            r.hold(hold)
        }
        let ppo = PPO[s.idx("specPPO").min(5)];
        if all || self.e.history.ppo != ppo {
            self.e.history = History::new(self.dev.rate, ppo);
            self.raster = Raster::default()
        }
    }
    pub fn calibrate(&mut self, i: usize, v: f64) -> Result<()> {
        ensure!(
            !self.locked() && self.dev.supported() && !self.demo(),
            "Choose a hardware input first"
        );
        self.poll()?;
        let reference = [Some(94.), Some(114.), Some(v), None, None][i];
        let value = if let Some(n) = reference {
            ensure!(
                self.running
                    && self.arrived.is_some_and(|t| t.elapsed().as_millis() < 250)
                    && self.driver.as_ref().is_some_and(|d| d.rx.is_empty()),
                "Wait for continuous input"
            );
            self.e.calibrate(n, i == 2)?
        } else {
            v
        };
        ensure!(
            i == 4 || (30.0..=210.).contains(&value),
            "Check microphone gain"
        );
        self.e.offset = (i != 4).then_some(value);
        self.profile = if i == 4 {
            Value::Null
        } else {
            json!({"method":CAL[i],"utc":stamp(now()),"reference":reference,"offset":value})
        };
        if !self.volatile(&self.dev) {
            let hash = identity(&self.dev, self.ch);
            self.prefs.data[format!("offset/{hash}")] = json!(self.e.offset);
            self.prefs.data[format!("profile/{hash}")] = self.profile.clone()
        }
        self.reset();
        self.prefs.save()
    }
    pub fn start(&mut self) -> Result<()> {
        ensure!(self.dev.supported(), "Select an input first");
        if self.running {
            return Ok(());
        }
        self.selected = true;
        self.reset();
        self.running = true;
        self.expected = 0;
        self.arrived = None;

        self.started = Instant::now();
        self.origin = now();
        self.opened = false;
        if !self.demo() {
            self.driver = Some(Input::open(self.dev.clone(), self.ch))
        }
        Ok(())
    }
    pub fn stop(&mut self) {
        self.running = false;
        self.e.rta.peaks.clear();
        self.driver = None;
        self.end_recording();
    }
    pub fn end_recording(&mut self) {
        self.pending = None;
        if let Some(log) = self.log.take() {
            self.finished = Some(log.path.clone());
            if let Err(e) = log.finish() {
                self.error = e.to_string()
            }
        }
    }
    pub fn record(&mut self) -> Result<()> {
        ensure!(
            !self.locked() && self.finished.is_none(),
            "Finish the previous capture first"
        );
        if !self.running {
            self.start()?
        }
        if !self.demo() && self.arrived.is_none() {
            self.pending = Some(self.prefs.visible_meters());
            return Ok(());
        }
        self.begin_log(self.prefs.visible_meters())
    }
    fn begin_log(&mut self, columns: usize) -> Result<()> {
        let limit = self.prefs.idx("alarm");
        let d = &self.dev;
        let meta = json!({"event":"","venue":"","operator":"","device":format!("{} / Ch {} / {} Hz",d.name,self.ch+1,d.rate),"channel":self.ch+1,"source":identity(d,self.ch),"cal":self.caltext(),"calibration":self.profile,"limit":(limit>0&&self.e.offset.is_some()).then_some(limit)});
        self.record_start = now();
        let log = Log::begin(&sessions(), meta, &self.e, columns)?;
        self.prefs.data["lastSession"] = json!(log.path);
        self.log = Some(log);
        self.prefs.save()
    }
    pub fn ingest(&mut self, p: Packet) -> Result<()> {
        let rate = self.dev.rate;
        let n = rate / 50;
        let t = p.origin + p.seq as f64 * 0.02;
        if p.bad || p.seq != self.expected + 1 {
            let missed = (p.seq.saturating_sub(self.expected) as usize)
                .saturating_sub(usize::from(!p.bad))
                * n
                + if self.expected == 0 {
                    0
                } else {
                    ((p.origin - self.origin).max(0.) * rate as f64).round() as usize
                };
            self.e.gap(missed);
            if let Some(log) = &mut self.log {
                log.event(t - 0.001, "GAP Input discontinuity")?
            }
        }
        if p.seq <= self.expected {
            return Ok(());
        }
        self.expected = p.seq;
        self.origin = p.origin;
        if p.bad {
            return Ok(());
        }
        self.arrived = Some(Instant::now());
        if let Some(columns) = self.pending.take() {
            self.begin_log(columns)?
        }
        let x: Vec<_> = p.samples.into_iter().map(f64::from).collect();
        self.consume(t, &x)
    }
    fn consume(&mut self, t: f64, x: &[f64]) -> Result<()> {
        if self.e.packet(x)? && t >= self.record_start {
            if let Some(log) = &mut self.log {
                if self.e.recovered {
                    log.event(t - 0.001, "GAP Overload recovery")?
                }
                log.add(t, &self.e)?
            }
        }
        Ok(())
    }
    pub fn tick(&mut self) -> bool {
        let mut draw = false;
        for i in 0..2 {
            if let Some(Ok(result)) = self.scans[i].as_ref().map(|r| r.try_recv()) {
                self.scans[i] = None;
                draw = true;
                match result {
                    Ok(v) => {
                        self.ready[i] = true;
                        for device in v {
                            if device.index == i32::MAX {
                                self.notices.push(device.name)
                            } else {
                                self.devices.push(device)
                            }
                        }
                        self.devices.sort_by_key(|d| d.asio)
                    }
                    Err(e) => self.notices.push(format!("{e:#}")),
                }
                if !self.selected && !self.running {
                    let saved = self.prefs.data["device"]
                        .as_str()
                        .or(self.prefs.data["asioDevice"].as_str())
                        .unwrap_or("");
                    let pick = self
                        .devices
                        .iter()
                        .find(|d| d.supported() && d.name == saved)
                        .or_else(|| {
                            self.devices
                                .iter()
                                .find(|d| d.supported() && saved.is_empty() && !self.scanning())
                        });
                    if let Some(d) = pick.cloned() {
                        if let Err(e) = self.choose(d, None) {
                            self.error = e.to_string()
                        }
                    }
                }
            }
        }
        let before = self.e.elapsed;
        let seq = self.e.history.seq;
        if let Err(err) = self.poll() {
            if let Some(log) = &mut self.log {
                let _ = log.event(now(), &format!("GAP {err}"));
            }
            self.stop();
            self.error = format!("{err:#}");
            draw = true
        }
        if self.raster.frozen.is_none() && self.raster.back > 0 {
            self.raster.back = (self.raster.back + self.e.history.seq.saturating_sub(seq))
                .min(self.e.history.rows.len().saturating_sub(1))
        }
        draw || before != self.e.elapsed
    }
    fn poll(&mut self) -> Result<()> {
        if !self.running {
            return Ok(());
        }
        if self.demo() {
            let n = (self.started.elapsed().as_secs_f64() * 50.) as u64;
            if n > self.expected + 160 {
                let missed = n - self.expected - 1;
                self.expected += missed;
                self.e.gap(missed as usize * 960);
                if let Some(log) = &mut self.log {
                    log.event(
                        self.origin + self.expected as f64 * 0.02,
                        "GAP Demo interrupted",
                    )?
                }
            }
            while self.expected < n {
                let x = synthetic(self.expected as usize * 960, &mut self.rng);
                self.expected += 1;
                self.consume(self.origin + self.expected as f64 * 0.02, &x)?
            }
        } else {
            while let Ok(r) = self.driver.as_ref().unwrap().state.try_recv() {
                r?;
                self.opened = true;
                self.started = Instant::now();
                self.origin = now()
            }
            // Bound work to the queue present when we woke, even for a
            // misbehaving or non-realtime driver.
            for _ in 0..self.driver.as_ref().unwrap().rx.len() {
                let Ok(p) = self.driver.as_ref().unwrap().rx.try_recv() else {
                    break;
                };
                self.ingest(p)?
            }
            ensure!(
                !self.opened || self.arrived.unwrap_or(self.started).elapsed().as_secs() < 2,
                "No audio. Check input and restart."
            )
        }
        Ok(())
    }
}
pub fn synthetic(start: usize, rng: &mut u64) -> Vec<f64> {
    let k = 32f64.ln() / 4.;
    (start..start + 960)
        .map(|i| {
            let t = i as f64 / 48000.;
            let u = t % 4.;
            let taper = (u.min(4. - u) / 0.04).min(1.);
            *rng = rng.wrapping_mul(6364136223846793005).wrapping_add(1);
            let noise = ((*rng >> 32) as f64 / u32::MAX as f64 - 0.5) * 6.235e-5;
            0.04 * (TAU * 125. * t).sin()
                + 0.012 * (TAU * 1000. * t).sin()
                + 0.08 * taper * (TAU * 250. * (k * u).exp_m1() / k).sin()
                + noise
        })
        .collect()
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn normal_launch_never_restores_or_falls_back_to_synthetic_input() {
        let mic = Device {
            name: "Core Audio / Mic".into(),
            index: 0,
            rate: 48000,
            channels: 2,
            asio: false,
        };
        for (saved, present, expected) in [
            ("Demo signal \u{b7} synthetic", true, false),
            ("Demo signal synthetic", false, false),
            ("Missing", true, false),
            ("", false, false),
            ("", true, true),
            ("Core Audio / Mic", true, true),
        ] {
            let mut l = Live::new(Settings::new(json!({"device":saved})), false);
            let (tx, rx) = crossbeam_channel::bounded(1);
            tx.send(Ok(if present { vec![mic.clone()] } else { vec![] }))
                .unwrap();
            l.scans[0] = Some(rx);
            l.tick();
            assert_eq!(l.dev.supported(), expected);
            assert!(!l.demo() && !l.running && l.driver.is_none());
            assert_eq!(l.caltext(), "Uncalibrated");
            assert!(l.choose(Device::demo(), None).is_err());
            if !expected {
                assert!(l.start().is_err() && l.record().is_err() && l.calibrate(3, 120.).is_err());
                assert!(!l.running && !l.locked());
            }
        }
        let mut dev = Live::new(Settings::new(json!({})), true);
        assert!(dev.demo() && dev.running);
        assert_eq!(dev.caltext(), "Simulated +120 dB");
        dev.choose(mic, Some(1)).unwrap();
        assert!(!dev.demo() && !dev.running);
        assert_eq!(dev.e.offset, None);
        dev.calibrate(3, 117.25).unwrap();
        assert_eq!(dev.caltext(), "Calibrated +117.25 dB");
    }
    #[test]
    fn real_session_gap_and_clip_keep_time() {
        let dir = tempfile::tempdir().unwrap();
        let mut l = Live::new(Settings::new(json!({"meterLayout":5})), false);
        let d = Device {
            name: "ASIO / Test".into(),
            index: 1,
            channels: 128,
            rate: 48000,
            asio: true,
        };
        l.choose(d.clone(), Some(43)).unwrap();
        assert!(!l.running);
        l.e.offset = Some(120.);
        let log = Log::begin(
            dir.path(),
            json!({"device":d.name,"channel":44,"cal":"simulated"}),
            &l.e,
            l.prefs.visible_meters(),
        )
        .unwrap();
        let path = log.path.clone();
        l.log = Some(log);
        assert!(l.choose(Device::demo(), None).is_err());
        for i in 1..=100 {
            if i == 61 {
                continue;
            }
            let packet = Packet {
                seq: i,
                bad: false,
                origin: 100.,
                samples: vec![if (51..=55).contains(&i) { 1. } else { 0.04 }; 960],
            };
            l.ingest(packet).unwrap();
            if i == 50 {
                l.prefs.data["plot"]["History s"] = json!(300);
                l.configure(false);
                assert_eq!(l.e.ticks, 10);
                assert!(l.e.history.seq > 0)
            }
            if i == 60 {
                assert!(l.e.clipped && l.e.recovered);
                assert_eq!(l.e.ticks, 1)
            }
        }
        assert_eq!(l.e.elapsed, 96000);
        assert_eq!(l.e.history.seq, 42);
        assert!(l.e.history.rows.iter().any(|v| v.is_empty()));
        assert!(!l.e.history.rows[0].is_empty());
        assert_eq!(l.e.offset, Some(120.));
        l.stop();
        let r = Report::read(&path).unwrap();
        assert_eq!(r.series.len(), 6);
        assert_eq!(r.meta["channel"], 44);
        assert_eq!(r.all.iter().filter(|r| r.5.starts_with("GAP")).count(), 2);
        assert!(r.all.iter().any(|r| r.3));
        assert!(r.all.windows(2).all(|v| v[1].0 >= v[0].0));
        l.choose(d, None).unwrap();
        assert_eq!(l.e.elapsed, 0);
        assert!(l.e.history.rows.is_empty());
    }
}
