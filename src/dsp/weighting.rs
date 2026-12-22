// SPDX-License-Identifier: GPL-3.0-or-later
//! IEC 61672-1 Annex E targets. See PROVENANCE.md for the digital approximation.
use super::{C, TAU};
const LOW: f64 = 20.598997;
const HIGH: f64 = 12194.217;
const MID: [f64; 2] = [107.65265, 737.86223];
const ORDER: usize = 16;

#[derive(Clone, Copy, Debug)]
pub(super) enum Curve {
    A,
    C,
}

impl Curve {
    // Unnormalized magnitude. Each high-pass contributes f/hypot(f, corner).
    fn target(self, f: f64) -> f64 {
        let c = (f / LOW.hypot(f) * HIGH / HIGH.hypot(f)).powi(2);
        match self {
            Self::A => c * f / MID[0].hypot(f) * f / MID[1].hypot(f),
            Self::C => c,
        }
    }
}

// Real first-order sections keep the closely spaced low poles separate.
#[derive(Clone)]
struct Pole {
    r: f64,
    b0: f64,
    b1: f64,
    state: f64,
}

#[derive(Clone)]
pub(super) struct Weighting {
    poles: Vec<Pole>,
    taps: [f64; ORDER + 1],
    delay: [f64; ORDER],
}

impl Weighting {
    pub(super) fn new(rate: usize, curve: Curve) -> Self {
        let fs = rate as f64;
        let mut poles = Vec::with_capacity(6);
        let mut add = |corner: f64, high_pass: bool| {
            let r = (-TAU * corner / fs).exp();
            let (b0, b1) = if high_pass { (1., -1.) } else { (1. - r, 0.) };
            poles.push(Pole {
                r,
                b0,
                b1,
                state: 0.,
            });
        };
        for _ in 0..2 {
            add(LOW, true);
            add(HIGH, false);
        }
        if matches!(curve, Curve::A) {
            for f in MID {
                add(f, true);
            }
        }
        let mut filter = Self {
            poles,
            taps: [0.; ORDER + 1],
            delay: [0.; ORDER],
        };
        // Fit only the residual log magnitude. Midpoints avoid the 0/0 at DC.
        // For the causal log response, k*c[k] comes from the cosine series.
        const GRID: usize = 128;
        let mut kc = [0.; ORDER + 1];
        for i in 0..GRID {
            let w = (i as f64 + 0.5) * std::f64::consts::PI / GRID as f64;
            let ratio = curve.target(w * fs / TAU) / filter.pole_gain(C::from_polar(1., -w));
            let log = 2. * ratio.ln() / GRID as f64;
            for (k, term) in kc.iter_mut().enumerate().skip(1) {
                *term += log * k as f64 * (w * k as f64).cos();
            }
        }
        // Exponentiate the truncated series via H' = H (log H)'.
        filter.taps[0] = 1.;
        for n in 1..=ORDER {
            filter.taps[n] = (1..=n).map(|k| kc[k] * filter.taps[n - k]).sum::<f64>() / n as f64;
        }
        let gain = filter.gain(TAU * 1000. / fs);
        for tap in &mut filter.taps {
            *tap /= gain;
        }
        filter
    }

    fn pole_gain(&self, z: C) -> f64 {
        self.poles
            .iter()
            .map(|p| ((p.b0 + p.b1 * z) / (1. - p.r * z)).norm())
            .product()
    }
    fn gain(&self, w: f64) -> f64 {
        let z = C::from_polar(1., -w);
        self.pole_gain(z)
            * self
                .taps
                .iter()
                .rev()
                .fold(C::default(), |acc, b| acc * z + b)
                .norm()
    }
    pub(super) fn reset(&mut self) {
        self.delay.fill(0.);
        for p in &mut self.poles {
            p.state = 0.;
        }
    }
    pub(super) fn step(&mut self, mut x: f64) -> f64 {
        for p in &mut self.poles {
            let y = p.b0 * x + p.state;
            p.state = p.b1 * x + p.r * y;
            x = y;
        }
        let out = self.taps[0] * x + self.delay[0];
        for i in 1..ORDER {
            self.delay[i - 1] = self.delay[i] + self.taps[i] * x;
        }
        self.delay[ORDER - 1] = self.taps[ORDER] * x;
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dsp::RATES;

    // Separate power-domain oracle, normalized at 1 kHz.
    fn reference(f: f64, curve: Curve) -> f64 {
        let power = |hz: f64| {
            let x = hz * hz;
            let c = (x * 12194.217_f64.powi(2)
                / ((x + 20.598997_f64.powi(2)) * (x + 12194.217_f64.powi(2))))
            .powi(2);
            match curve {
                Curve::C => c,
                Curve::A => c * x * x / ((x + 107.65265_f64.powi(2)) * (x + 737.86223_f64.powi(2))),
            }
        };
        10. * (power(f) / power(1000.)).log10()
    }

    #[test]
    fn response_to_nyquist() {
        for rate in RATES {
            let fs = rate as f64;
            for curve in [Curve::A, Curve::C] {
                let filter = Weighting::new(rate, curve);
                assert!(filter.poles.iter().all(|p| p.r.abs() < 1.));
                let gain = |f| filter.gain(TAU * f / fs);
                assert_eq!(gain(0.), 0.);
                assert!((gain(1000.) - 1.).abs() < 1e-12);
                for n in -20..=13 {
                    let f = 1000. * 10_f64.powf(n as f64 / 10.);
                    if f < fs / 2. {
                        let target = (reference(f, curve) * 10.).round() / 10.;
                        assert!((20. * gain(f).log10() - target).abs() < 0.1);
                    }
                }
                let mut worst: f64 = 0.;
                let mut audio: f64 = 0.;
                for f in (0..=4096)
                    .map(|i| 10. * (fs / 20.).powf(i as f64 / 4096.))
                    .chain([fs / 2., fs * 0.495, 20000.])
                    .filter(|&f| f <= fs / 2.)
                {
                    let err = 20. * gain(f).log10() - reference(f, curve);
                    assert!(err.is_finite());
                    worst = worst.max(err.abs());
                    if f <= 20000. {
                        audio = audio.max(err.abs());
                    }
                }
                eprintln!("{rate} {curve:?} max error dB audio {audio:.6}, full {worst:.6}");
                assert!(worst < 0.20);
                assert!(audio < if rate == 32000 { 0.13 } else { 0.025 });
            }
        }
    }

    #[test]
    fn streamed_levels_and_reset() {
        for rate in RATES {
            for curve in [Curve::A, Curve::C] {
                let mut filter = Weighting::new(rate, curve);
                for f in [20., 1000., 10000., (rate / 2 - 100) as f64] {
                    filter.reset();
                    assert_eq!(filter.step(0.), 0.);
                    let mut energy = 0.;
                    // 0.5 s to settle, then exactly 0.5 s of whole cycles.
                    for i in 0..rate {
                        let v = filter.step(0.1 * (TAU * f * i as f64 / rate as f64).sin());
                        if i >= rate / 2 {
                            energy += v * v;
                        }
                    }
                    let db = 10. * (energy / (rate as f64 * 0.0025)).log10();
                    assert!((db - reference(f, curve)).abs() < 0.20);
                    assert!((db - 20. * filter.gain(TAU * f / rate as f64).log10()).abs() < 1e-7);
                }
            }
        }
    }
}
