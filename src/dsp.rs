// SPDX-License-Identifier: GPL-3.0-or-later
// DSP derived in part from Open Sound Meter, Copyright (C) 2018, 2021–2023
// Pavel Smokotnin. Field adaptations 2026. See THIRD_PARTY_NOTICES.md for source paths.
use anyhow::{Result, ensure};
use realfft::{RealFftPlanner, RealToComplex, num_complex::Complex64 as C};
use serde::{Deserialize, Serialize};
use std::{collections::VecDeque, f64::consts::TAU, sync::Arc};
mod weighting;
pub const N: usize = 16384;
pub const RATES: [usize; 7] = [32000, 44100, 48000, 88200, 96000, 176400, 192000];
pub const PPO: [usize; 6] = [48, 24, 12, 6, 3, 1];
pub const MODES: [&str; 6] = ["Slow", "Fast", "Peak", "Leq", "NIOSH", "OSHA PEL"];
pub const CURVES: [&str; 3] = ["A", "C", "Z"];
pub const HOLDS: [f64; 6] = [0.5, 1., 2., 3., 5., 10.];
pub fn db(p: f64) -> f64 {
    10. * p.max(1e-20).log10()
}
#[derive(Clone, Deserialize, Serialize, PartialEq, Debug)]
pub struct Slot(pub String, pub String, pub usize);
impl Slot {
    pub fn label(&self) -> String {
        match self.1.as_str() {
            "Leq" => format!("L{}eq {} min", self.0, self.2),
            "NIOSH" | "OSHA PEL" => format!("{} A Slow", self.1),
            _ => format!("{} {}", self.0, self.1),
        }
    }
    pub fn dose(&self) -> bool {
        matches!(self.1.as_str(), "NIOSH" | "OSHA PEL")
    }
    pub fn units(&self, cal: bool) -> &'static str {
        if self.dose() {
            "%"
        } else if cal {
            "dB SPL"
        } else {
            "dBFS"
        }
    }
}
pub fn defaults() -> Vec<Slot> {
    [
        ("A", "Slow", 15),
        ("A", "Leq", 15),
        ("A", "Leq", 60),
        ("C", "Fast", 15),
        ("C", "Peak", 15),
        ("Z", "Slow", 15),
    ]
    .into_iter()
    .map(|(c, m, n)| Slot(c.into(), m.into(), n))
    .collect()
}
#[derive(Default)]
pub struct Meter {
    pub value: Option<f64>,
    pub display: Option<f64>,
    pub maximum: Option<f64>,
    pub window: VecDeque<f64>,
    sum: f64,
}
impl Meter {
    pub fn observe(&mut self, v: f64) {
        self.display = Some(v);
        self.maximum = Some(self.maximum.unwrap_or(v).max(v))
    }
    pub fn commit(&mut self, s: &Slot, p: f64, level: f64, offset: Option<f64>, over: bool) {
        let v = if s.dose() {
            if over || offset.is_none() {
                return;
            }
            let (limit, ref_db, step) = if s.1 == "NIOSH" {
                (80., 85., 3.)
            } else {
                (90., 90., 5.)
            };
            self.value.unwrap_or(0.)
                + if level >= limit {
                    100. / 288000. * 2f64.powf((level - ref_db) / step)
                } else {
                    0.
                }
        } else if s.1 == "Leq" {
            if self.window.len() == s.2 * 600 {
                self.sum -= self.window.pop_front().unwrap()
            }
            self.window.push_back(p);
            self.sum += p;
            if self.sum < 1e-12 {
                self.sum = self.window.iter().sum()
            }
            db(self.sum / self.window.len() as f64) + offset.unwrap_or(0.)
        } else {
            level
        };
        self.value = Some(v);
        self.observe(v)
    }
}
#[derive(Clone, Default)]
struct Section {
    c: [f64; 6],
    x: f64,
    y: f64,
}
impl Section {
    fn step(&mut self, v: f64) -> f64 {
        let [b0, b1, b2, _, a1, a2] = self.c;
        let out = b0 * v + self.x;
        self.x = b1 * v - a1 * out + self.y;
        self.y = b2 * v - a2 * out;
        out
    }
}
#[derive(Clone, Default)]
struct Detector {
    filter: Vec<Section>,
    slow: f64,
    fast: f64,
    peak: f64,
    sum: f64,
}
impl Detector {
    fn new(rate: usize, sections: &[[f64; 6]]) -> Self {
        let mut coeff = sections.to_vec();
        let z = C::from_polar(1., -TAU * 1000. / rate as f64);
        let gain = coeff
            .iter()
            .map(|[a, b, c, _, d, e]| ((*a + z * b + z * z * c) / (1. + z * d + z * z * e)).norm())
            .product::<f64>();
        for v in &mut coeff[0][..3] {
            *v /= gain
        }
        Self {
            filter: coeff
                .into_iter()
                .map(|c| Section {
                    c,
                    ..Default::default()
                })
                .collect(),
            ..Default::default()
        }
    }
    fn process(&mut self, block: &[f64], d: [f64; 2]) {
        for &x in block {
            let mut y = x;
            for f in &mut self.filter {
                y = f.step(y)
            }
            let p = y * y;
            self.sum += p;
            self.peak = self.peak.max(p);
            self.slow += d[0] * (p - self.slow);
            self.fast += d[1] * (p - self.fast)
        }
    }
    fn level(&self, m: &str) -> f64 {
        db(match m {
            "Fast" => self.fast,
            "Peak" => self.peak,
            _ => self.slow,
        })
    }
}
struct Fourier {
    plan: Arc<dyn RealToComplex<f64>>,
    hann: Vec<f64>,
    input: Vec<f64>,
    data: Vec<C>,
    scratch: Vec<C>,
    power: Vec<f64>,
    spec_norm: f64,
    rta_norm: f64,
}
impl Fourier {
    fn new() -> Self {
        let plan = RealFftPlanner::new().plan_fft_forward(N);
        let hann: Vec<_> = (0..N)
            .map(|i| 0.5 - 0.5 * (TAU * i as f64 / (N - 1) as f64).cos())
            .collect();
        Self {
            scratch: plan.make_scratch_vec(),
            input: plan.make_input_vec(),
            data: plan.make_output_vec(),
            plan,
            spec_norm: 1. / hann.iter().sum::<f64>().powi(2),
            rta_norm: 2. / (N as f64 * hann.iter().map(|x| x * x).sum::<f64>()),
            hann,
            power: vec![0.; N / 2 + 1],
        }
    }
    fn transform(&mut self, block: &[f64], spec: bool) -> &[f64] {
        for ((o, x), h) in self.input.iter_mut().zip(block).zip(&self.hann) {
            *o = x * h
        }
        self.plan
            .process_with_scratch(&mut self.input, &mut self.data, &mut self.scratch)
            .expect("fixed FFT14 buffers");
        let norm = if spec { self.spec_norm } else { self.rta_norm };
        for (p, c) in self.power.iter_mut().zip(&self.data) {
            *p = c.norm_sqr() * norm
        }
        &self.power
    }
}
pub struct Rta {
    pub centers: Vec<f64>,
    pub avg: Vec<f64>,
    pub peaks: Vec<f64>,
    remain: Vec<usize>,
    bounds: Vec<f64>,
    pub tau: f64,
    pub hold: usize,
    pub raw_peaks: bool,
    buf: Vec<f64>,
    rate: usize,
}
impl Rta {
    fn new(rate: usize) -> Self {
        let mut r = Self {
            centers: vec![],
            avg: vec![],
            peaks: vec![],
            remain: vec![],
            bounds: vec![],
            tau: 0.125,
            hold: 0,
            raw_peaks: false,
            buf: vec![],
            rate,
        };
        r.band(24);
        r
    }
    pub fn band(&mut self, b: usize) {
        let b = b as f64;
        let top = (self.rate as f64 / 2.).min(20000.);
        self.centers = ((0.02f64.log2() * b).ceil() as i32
            ..=((top / 1000.).log2() * b).floor() as i32)
            .map(|i| 1000. * 2f64.powf(i as f64 / b))
            .collect();
        self.bounds = self
            .centers
            .iter()
            .copied()
            .chain([self.centers.last().unwrap() * 2f64.powf(1. / b)])
            .map(|f| f * 2f64.powf(-0.5 / b) * N as f64 / self.rate as f64 + 0.5)
            .collect();
        self.avg.clear();
        self.peaks.clear()
    }
    pub fn hold(&mut self, secs: f64) {
        self.hold = (secs * self.rate as f64).round() as usize;
        self.peaks.clear()
    }
    fn feed(&mut self, x: &[f64], fft: &mut Fourier) {
        self.buf.extend_from_slice(x);
        if self.buf.len() < N {
            return;
        }
        self.buf.drain(..self.buf.len() - N);
        fft.transform(&self.buf, false);
        let mut acc = 0.;
        for v in &mut fft.power {
            acc += *v;
            *v = acc
        }
        let at = |x: f64| {
            let i = x as usize;
            let a = if i == 0 {
                0.
            } else {
                fft.power[(i - 1).min(N / 2)]
            };
            a + (fft.power[i.min(N / 2)] - a) * x.fract()
        };
        let first = self.avg.is_empty();
        let k = if first || self.tau == 0. {
            0.
        } else {
            (-(x.len() as f64) / (self.rate as f64 * self.tau)).exp()
        };
        self.avg.resize(self.centers.len(), 0.);
        if self.hold > 0 && self.peaks.is_empty() {
            self.peaks = vec![0.; self.centers.len()];
            self.remain = vec![0; self.peaks.len()]
        }
        for (i, e) in self.bounds.windows(2).enumerate() {
            let p = (at(e[1]) - at(e[0])).max(0.);
            self.avg[i] = k * self.avg[i] + (1. - k) * p;
            if self.hold > 0 {
                let p = if self.raw_peaks { p } else { self.avg[i] };
                let decay = x.len().saturating_sub(self.remain[i]);
                self.peaks[i] *= 10f64.powf(-2. * decay as f64 / self.rate as f64);
                if p >= self.peaks[i] {
                    self.peaks[i] = p;
                    self.remain[i] = self.hold
                } else {
                    self.remain[i] = self.remain[i].saturating_sub(x.len())
                }
            }
        }
    }
    fn reset(&mut self) {
        self.avg.clear();
        self.peaks.clear();
        self.buf.clear()
    }
}
// Four independent f64 sums let the compiler vectorize the contiguous segment of each sparse band.
fn weighted_power(weights: &[f64], values: &[f64]) -> f64 {
    let (a, ar) = weights.as_chunks::<4>();
    let (b, br) = values.as_chunks::<4>();
    let mut sums = [0.0; 4];
    for (w, v) in a.iter().zip(b) {
        for j in 0..4 {
            sums[j] += w[j] * v[j];
        }
    }
    sums.iter().sum::<f64>() + ar.iter().zip(br).map(|(w, v)| w * v).sum::<f64>()
}
// OSM FrequencyBasedSeriesHelper::iterate uses f32 edges, skipping empty bands.
pub struct History {
    pub rate: usize,
    pub ppo: usize,
    pub centers: Vec<f64>,
    weights: Vec<(usize, Vec<f64>)>,
    pub rows: VecDeque<Arc<[f32]>>,
    pub seq: usize,
    pending: Vec<f64>,
}
impl History {
    pub fn new(rate: usize, ppo: usize) -> Self {
        let mut centers = vec![];
        let mut weights = vec![];
        let hz = rate as f64 / N as f64;
        let factor = 2f32.powf(1. / ppo as f32);
        let mut last = 24000f32 / 2048.;
        let mut edge = last * factor;
        let mut first = (last as f64 / hz).ceil() as usize;
        let sigma = 0.5625 / ppo as f64;
        let spread = 2f64.powf(8. * sigma);
        while first < N / 2 {
            while (edge as f64) < first as f64 * hz {
                edge *= factor
            }
            let center = ((last + edge) / 2.) as f64;
            centers.push(center);
            let start = ((center / spread / hz).ceil() as usize)
                .saturating_sub(1)
                .clamp(1, N / 2 - 1);
            let end = ((center * spread / hz).ceil() as usize + 1).min(N / 2);
            let mut logs: Vec<_> = (start..end)
                .map(|i| -0.5 * ((i as f64 * hz / center).log2() / sigma).powi(2))
                .collect();
            let max = logs.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            for l in &mut logs {
                *l = (*l - max).exp()
            }
            let total = logs.iter().sum::<f64>();
            for l in &mut logs {
                *l /= total
            }
            weights.push((start, logs));
            first = (edge as f64 / hz).floor() as usize + 1;
            last = edge;
            edge *= factor;
        }
        Self {
            rate,
            ppo,
            centers,
            weights,
            seq: 0,
            rows: VecDeque::new(),
            pending: vec![],
        }
    }
    fn push(&mut self, row: Arc<[f32]>) {
        if self.rows.len() == 7501 {
            self.rows.pop_front();
        }
        self.rows.push_back(row);
        self.seq += 1
    }
    fn gap(&mut self, n: usize) {
        let total = n + self.pending.len();
        let hop = self.rate / 25;
        let blanks = if total >= N { 1 + (total - N) / hop } else { 0 };
        self.seq += blanks.saturating_sub(7501);
        for _ in 0..blanks.min(7501) {
            self.push(Arc::from([]))
        }
        self.pending = vec![f64::NAN; total - blanks * hop];
    }
    fn feed(&mut self, x: &[f64], fft: &mut Fourier) {
        self.pending.extend_from_slice(x);
        while self.pending.len() >= N {
            if self.pending[0].is_nan() {
                self.push(Arc::from([]))
            } else {
                let p = fft.transform(&self.pending[..N], true);
                self.push(
                    self.weights
                        .iter()
                        .map(|(i, w)| {
                            let mean = weighted_power(w, &p[*i..*i + w.len()]);
                            db(mean.max(1e-16)) as f32
                        })
                        .collect(),
                )
            }
            self.pending.drain(..self.rate / 25);
        }
    }
}
pub struct Engine {
    pub rate: usize,
    pub slots: Vec<Slot>,
    pub meters: Vec<Meter>,
    pub offset: Option<f64>,
    pub rta: Rta,
    pub history: History,
    pub ticks: usize,
    pub elapsed: usize,
    pub clipped: bool,
    pub over: bool,
    pub gap_until: usize,
    pub recovered: bool,
    det: [Detector; 3],
    fft: Fourier,
    alpha: [f64; 2],
    pending: Vec<f64>,
    cal: VecDeque<[f64; 2]>,
    dirty: bool,
}
impl Engine {
    pub fn new(rate: usize, slots: Vec<Slot>, offset: Option<f64>) -> Self {
        assert!(RATES.contains(&rate));
        let sections = weighting::sections(rate);
        let det = [
            Detector::new(rate, &sections),
            Detector::new(rate, &sections[..2]),
            Detector::default(),
        ];
        Self {
            rate,
            meters: slots.iter().map(|_| Meter::default()).collect(),
            slots,
            offset,
            rta: Rta::new(rate),
            history: History::new(rate, 48),
            ticks: 0,
            elapsed: 0,
            clipped: false,
            over: false,
            gap_until: 0,
            recovered: false,
            det,
            fft: Fourier::new(),
            alpha: [1., 0.125].map(|t| 1. - (-1. / (t * rate as f64)).exp()),
            pending: vec![],
            cal: VecDeque::new(),
            dirty: false,
        }
    }
    fn reprime(&mut self) {
        for d in &mut self.det {
            d.peak = 0.;
            d.sum = 0.;
            d.slow = 0.;
            d.fast = 0.;
            for s in &mut d.filter {
                s.x = 0.;
                s.y = 0.
            }
        }
        self.meters.fill_with(Meter::default);
        self.ticks = 0;
        self.cal.clear();
        self.over = false;
        self.rta.reset()
    }
    pub fn gap(&mut self, n: usize) {
        self.history
            .gap(n + if self.over { self.pending.len() } else { 0 });
        self.pending.clear();
        self.dirty = false;
        self.elapsed += n;
        self.gap_until = self.elapsed + 10 * self.rate;
        self.reprime()
    }
    pub fn levels(&self) -> [f64; 2] {
        [db(self.det[2].slow), db(self.det[0].slow)]
    }
    pub fn spread(&self, i: usize) -> f64 {
        let mut range = (f64::INFINITY, f64::NEG_INFINITY);
        for v in &self.cal {
            range = (range.0.min(v[i]), range.1.max(v[i]))
        }
        range.1 - range.0
    }
    pub fn calibrate(&self, reference: f64, a: bool) -> Result<f64> {
        ensure!(
            self.cal.len() == 50 && !self.dirty && !self.clipped && !self.over,
            "Wait for five clean seconds and clear clipping"
        );
        let i = a as usize;
        ensure!(
            self.spread(i) <= 0.5,
            "Reference varies by more than 0.5 dB"
        );
        let level = self.levels()[i];
        ensure!(
            level > -95. && level < 0. && (40.0..=150.).contains(&reference),
            "Invalid reference level"
        );
        Ok(reference - level)
    }
    pub fn packet(&mut self, x: &[f64]) -> Result<bool> {
        ensure!(
            x.len() == self.rate / 50 && x.iter().all(|s| s.is_finite() && s.abs() <= 16.),
            "Invalid audio packet"
        );
        self.elapsed += x.len();
        self.pending.extend_from_slice(x);
        self.dirty |= x.iter().any(|s| s.abs() >= 0.999);
        let complete = self.pending.len() == self.rate / 10;
        self.recovered = false;
        if self.over && !complete {
            return Ok(false);
        }
        let held = self.over;
        if held && !self.dirty {
            self.reprime();
            self.recovered = true
        }
        let samples = if held { self.pending.as_slice() } else { x };
        self.history.feed(samples, &mut self.fft);
        self.rta.feed(samples, &mut self.fft);
        for d in &mut self.det {
            d.process(samples, self.alpha)
        }
        if complete {
            self.over = self.dirty;
            self.clipped |= self.over;
            self.ticks += 1;
            if self.cal.len() == 50 {
                self.cal.pop_front();
            }
            self.cal.push_back([
                db(self.det[2].sum / self.pending.len() as f64),
                db(self.det[0].sum / self.pending.len() as f64),
            ]);
        }
        for (s, m) in self.slots.iter().zip(&mut self.meters) {
            let c = if s.dose() {
                0
            } else {
                CURVES.iter().position(|&v| v == s.0).unwrap_or(2)
            };
            let d = &self.det[c];
            let level = d.level(&s.1) + self.offset.unwrap_or_default();
            if complete {
                m.commit(
                    s,
                    d.sum / self.pending.len() as f64,
                    level,
                    self.offset,
                    self.over,
                )
            } else if matches!(s.1.as_str(), "Fast" | "Slow") {
                m.observe(level)
            }
        }
        if complete {
            self.pending.clear();
            self.dirty = false;
            for d in &mut self.det {
                d.peak = 0.;
                d.sum = 0.
            }
        }
        Ok(complete)
    }
}

#[cfg(test)]
mod spectral_tests {
    use super::*;

    #[test]
    fn real_fft_preserves_endpoints_and_off_bin_power() {
        let mut fft = Fourier::new();
        let input: Vec<_> = (0..N)
            .map(|i| {
                0.1 + 0.07 * (-1.0f64).powi(i as i32)
                    + 0.3 * (TAU * 87.25 * i as f64 / N as f64).sin()
            })
            .collect();
        for spec in [true, false] {
            let norm = if spec { fft.spec_norm } else { fft.rta_norm };
            fft.transform(&input, spec);
            for k in [0, 1, 86, 87, 88, N / 2 - 1, N / 2] {
                let direct: C = input
                    .iter()
                    .zip(&fft.hann)
                    .enumerate()
                    .map(|(i, (x, h))| C::from_polar(x * h, -TAU * (i * k % N) as f64 / N as f64))
                    .sum();
                assert!((fft.power[k] - direct.norm_sqr() * norm).abs() < 1e-13);
            }
        }
        assert!(fft.transform(&vec![0.; N], true).iter().all(|&v| v == 0.));
    }

    #[test]
    fn weighted_reduction_includes_partial_groups() {
        let weights = [
            0.1, 0.3, 0.01, 0.2, 0.16, 0.1, 0.001, 0.05, 0.01, 0.01, 0.059,
        ];
        let power = [0.01, 0.4, 0.33, 0.7, 0., 0.02, 0.003, 0.4, 0.1, 0.02, 0.8];
        for end in 1..=weights.len() {
            let expected = weights[..end]
                .iter()
                .zip(power)
                .map(|(w, p)| w * p)
                .sum::<f64>();
            assert!((weighted_power(&weights[..end], &power[..end]) - expected).abs() < 1e-15);
        }
    }
}
