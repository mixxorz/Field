// SPDX-License-Identifier: GPL-3.0-or-later
// Adapted December 2026 from Open Sound Meter's weighting.h and weighting.cpp,
// Copyright (C) 2022 Pavel Smokotnin. See THIRD_PARTY_NOTICES.md for the pinned sources.
use std::f64::consts::{E, TAU};

/// Unnormalized [b0,b1,b2,a0,a1,a2] sections in Field's existing cascade
/// order. C uses the first two. A uses all four. Keep the f64 evaluation
/// order of the former coefficient generator, including pow(e, x).
pub(super) fn sections(rate: usize) -> [[f64; 6]; 4] {
    let fs = rate as f64;
    let period = 1. / fs;
    let warp = |f: f64| 2. * fs * (TAU * f / (2. * fs)).atan();
    let pole = |f| E.powf(-warp(f) * period);
    let numerator = warp(12194.217);
    let repeated = |f| {
        let k = pole(f);
        let gain = k * period * numerator;
        [0., gain, -gain, 1., -2. * k, k * k]
    };
    let single = |f| [1., -1., 0., 1., -pole(f), 0.];
    [
        repeated(20.598997),
        repeated(12194.217),
        single(107.65265),
        single(737.86223),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dsp::{C, Detector, RATES};

    #[test]
    fn previous_field_response() {
        // dB gains from 13fdbbe, in rate order. No coefficient fixture required.
        // Each row is A then C at 20 Hz, 10 kHz and 99% of Nyquist.
        let expected = [
            [
                [-50.353929187, -2.635295489, -4.094437673],
                [-6.192457801, -4.541969019, -6.01141427],
            ],
            [
                [-50.370875496, -2.654062696, -6.470292174],
                [-6.204606486, -4.564513456, -8.397080104],
            ],
            [
                [-50.373875257, -2.642950886, -7.240738239],
                [-6.206774426, -4.553965564, -9.169231897],
            ],
            [
                [-50.385479878, -2.553545737, -14.432372171],
                [-6.215208952, -4.466495003, -16.367378969],
            ],
            [
                [-50.386249761, -2.544881394, -15.628337138],
                [-6.215770859, -4.457946448, -17.56377193],
            ],
            [
                [-50.389190132, -2.508591144, -25.055580921],
                [-6.217918661, -4.422085664, -26.992647537],
            ],
            [
                [-50.389383296, -2.506030371, -26.447225617],
                [-6.21805983, -4.419552423, -28.38439933],
            ],
        ];
        assert_eq!(expected.len(), RATES.len());
        for (rate, pair) in RATES.into_iter().zip(expected) {
            let coeff = sections(rate);
            for (count, [low, high, edge]) in [4, 2].into_iter().zip(pair) {
                let mut detector = Detector::new(rate, &coeff[..count]);
                for (hz, target) in [
                    (20., low),
                    (1000., 0.),
                    (10000., high),
                    (0.495 * rate as f64, edge),
                ] {
                    let z = C::from_polar(1., -TAU * hz / rate as f64);
                    let gain = detector
                        .filter
                        .iter()
                        .map(|s| {
                            let [b0, b1, b2, _, a1, a2] = s.c;
                            ((b0 + z * (b1 + z * b2)) / (1. + z * (a1 + z * a2))).norm()
                        })
                        .product::<f64>();
                    assert!(
                        (20. * gain.log10() - target).abs() < 1e-6,
                        "{rate} Hz, {count} sections at {hz} Hz"
                    );
                }
                // Settle for half a second, then measure 50 packets of a 1 kHz sine.
                let packet: Vec<_> = (0..rate / 50)
                    .map(|i| 0.1 * (TAU * 1000. * i as f64 / rate as f64).sin())
                    .collect();
                for i in 0..75 {
                    if i == 25 {
                        detector.sum = 0.;
                    }
                    detector.process(&packet, [0., 0.]);
                }
                assert!((detector.sum / rate as f64 - 0.005).abs() < 1e-10);
            }
        }
    }
}
