// SPDX-License-Identifier: GPL-3.0-or-later
use crate::{audio::*, dsp::*, raster::Raster, report::*, settings::*};
use serde_json::{Value, json};
use std::{f64::consts::TAU, fs};

#[test]
fn compare_reference() {
    let reference: Value =
        serde_json::from_str(include_str!("../fixtures/reference.json")).unwrap();
    for row in reference["rows"].as_array().unwrap() {
        let rate = row["rate"].as_u64().unwrap() as usize;
        let mut e = Engine::new(
            rate,
            serde_json::from_value(reference["slots"].clone()).unwrap(),
            Some(120.),
        );
        e.rta.hold(1.);
        let mut rng = 3u32;
        let audio: Vec<_> = (0..rate)
            .map(|i| {
                rng = rng.wrapping_mul(1664525).wrapping_add(1013904223);
                let t = i as f64 / rate as f64;
                0.07 * (TAU * 125. * t).sin()
                    + 0.02 * (TAU * 4231. * t).sin()
                    + (rng as f64 / 4294967296. - 0.5) * 0.02
            })
            .collect();
        for x in audio.chunks(rate / 50) {
            e.packet(x).unwrap();
        }
        let h = &e.history;
        assert_eq!(row["count"], h.seq);
        assert_eq!(e.ticks, 10);
        let compare = |k: &str, actual: Vec<f64>, tol: f64| {
            let expected: Vec<f64> = serde_json::from_value(row[k].clone()).unwrap();
            assert_eq!(actual.len(), expected.len(), "{rate}: {k}");
            let worst = expected
                .iter()
                .zip(&actual)
                .map(|(a, b)| (a - b).abs())
                .fold(0., f64::max);
            eprintln!("{rate} {k} {worst:e}");
            assert!(worst <= tol, "{rate} {k}: {worst:e}")
        };
        compare(
            "values",
            e.meters.iter().map(|m| m.value.unwrap()).collect(),
            1e-6,
        );
        compare("avg", e.rta.avg.clone(), 1e-12);
        compare("peaks", e.rta.peaks.clone(), 1e-12);
        compare("centers", h.centers.clone(), 1e-10);
        compare(
            "row",
            h.rows
                .back()
                .unwrap()
                .iter()
                .copied()
                .map(f64::from)
                .collect(),
            2e-5,
        );
    }
}
#[test]
fn migrate_legacy() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("Field.ini");
    fs::write(&path, include_bytes!("../fixtures/legacy.ini")).unwrap();
    let p = Settings::from_dir(dir.path()).unwrap();
    assert_eq!(p.slots().len(), 6);
    assert_eq!(p.data["device"], "ASIO / SoundGrid Ω");
    let d = Device {
        name: "ASIO / SoundGrid Ω".into(),
        rate: 48000,
        channels: 128,
        index: 5,
        asio: true,
    };
    assert_eq!(p.idx(&format!("channels/{}", identity(&d, 0))), 43);
    assert_eq!(p.data[format!("offset/{}", identity(&d, 43))], 121.25);
    assert_eq!(p.data["levelColors"]["0/dB SPL"][0], 85);
    assert_eq!(p.bounds(Some(120.)), (122., 58., true));
    assert_eq!(p.bounds(None), (2., -62., false));
    p.save().unwrap();
    let q = Settings::from_dir(dir.path()).unwrap();
    assert_eq!(p.data, q.data);
    assert_eq!(
        fs::read(path).unwrap(),
        include_bytes!("../fixtures/legacy.ini")
    );
}
#[test]
fn recording_compatibility() {
    let dir = tempfile::tempdir().unwrap();
    let old = dir.path().join("session.field");
    fs::write(&old, include_bytes!("../fixtures/session.field")).unwrap();
    let r = Report::read(&old).unwrap();
    assert_eq!(r.title(), "Sound check");
    assert_eq!(r.series.len(), 3);
    assert!(r.series[0].summary.contains("Max 100.0"));
    assert!(r.notes.iter().any(|v| v.contains("GAP")));
    let mut e = Engine::new(48000, defaults(), Some(120.));
    let metadata = json!({"event":"","venue":"","operator":"","device":"test","limit":80});
    let mut a = Log::begin(dir.path(), metadata.clone(), &e).unwrap();
    let b = Log::begin(dir.path(), metadata, &e).unwrap();
    assert_ne!(a.path, b.path);
    for i in 0..10 {
        if e.packet(&[0.1; 960]).unwrap() {
            a.add(i as f64 / 50., &e).unwrap();
        }
    }
    a.event(0.21, "=formula").unwrap();
    let src = a.finish().unwrap();
    assert!(finalize(&src, &old, &[]).is_err());
    assert!(src.exists());
    let dst = dir.path().join("new.field");
    finalize(&src, &dst, &[" test ".into()]).unwrap();
    let mut report = Report::read(&dst).unwrap();
    assert_eq!(report.title(), "test");
    assert_eq!(report.series.len(), 6);
    assert!(report.all[0].2[2]);
    assert!(report.all[0].4.contains(&6));
    for ext in ["csv", "png", "pdf"] {
        let path = dir.path().join(ext);
        report.export(&path, ext).unwrap();
        let bytes = fs::read(path).unwrap();
        match ext {
            "csv" => assert!(String::from_utf8(bytes).unwrap().contains("'=formula")),
            "png" => assert_eq!(image::load_from_memory(&bytes).unwrap().width(), 2400),
            _ => assert!(bytes.starts_with(b"%PDF-1.4")),
        }
    }
    report.select(0., 0.01).unwrap();
    assert_eq!(report.range.len(), 1);
}
#[test]
fn clip_gap_and_calibration() {
    let mut e = Engine::new(48000, defaults(), None);
    let x: Vec<_> = (0..960)
        .map(|n| 0.1 * (TAU * n as f64 / 48.).sin())
        .collect();
    for _ in 0..300 {
        e.packet(&x).unwrap();
    }
    let off = e.calibrate(94., false).unwrap();
    assert!((off - 117.01).abs() < 0.05);
    for _ in 0..5 {
        e.packet(&[1.; 960]).unwrap();
    }
    assert!(e.clipped && e.over);
    let before = e.history.seq;
    for _ in 0..5 {
        e.packet(&x).unwrap();
    }
    assert!(e.clipped && e.recovered && !e.over);
    assert_eq!(e.ticks, 1);
    assert_eq!(e.elapsed, 297600);
    assert!(e.history.seq > before);
    e.gap(4800);
    assert_eq!(e.elapsed, 302400);
    assert!(e.clipped);
    assert_eq!(e.ticks, 0);
    assert!(e.history.rows.back().unwrap().is_empty());
    assert!(e.history.rows[0].len() > 100);
    assert!(e.packet(&[f64::NAN; 960]).is_err());
}
#[test]
fn raster_scroll_pause_and_gap() {
    let mut h = History::new(48000, 48);
    let mid = h.centers.len() / 2;
    for i in 0..7501 {
        let mut values = vec![-90.; h.centers.len()];
        values[mid] = if i % 2 == 0 { -20. } else { -70. };
        h.rows.push_back(values.into())
    }
    h.seq = 7501;
    for (w, height) in [(173, 113), (960, 401), (1920, 803)] {
        let mut r = Raster::default();
        r.update(&h, w, height, 4, -66, -30);
        let pixels = |r: &Raster| r.image.as_ref().unwrap().as_bytes(0).unwrap().to_vec();
        let first = pixels(&r);
        assert!(first.chunks_exact(4).any(|p| p == [0, 0, 255, 255]));
        let f = (h.centers[mid] / 20.).ln() / 1000f64.ln();
        assert_eq!(r.sample(&h, f, 1.).unwrap().2, -20.);
        r.pause(&h);
        h.rows.pop_front();
        h.rows.push_back(vec![-50.; h.centers.len()].into());
        h.seq += 1;
        r.update(&h, w, height, 4, -66, -30);
        assert_eq!(pixels(&r), first);
        r.pause(&h);
        r.update(&h, w, height, 4, -66, -30);
        let mut fresh = Raster::default();
        fresh.update(&h, w, height, 4, -66, -30);
        assert_eq!(pixels(&r), pixels(&fresh));
        r.back = 1;
        r.update(&h, w, height, 4, -66, -30);
        assert!(pixels(&r) == first);
        r.back = 0;
        h.rows.pop_front();
        h.rows.push_back(std::sync::Arc::from([]));
        h.seq += 1;
        r.update(&h, w, height, 300, -90, -20);
        assert!(r.sample(&h, f, 1.).is_none());
        assert_eq!(&pixels(&r)[(height - 1) * w * 4..][..4], &[56, 52, 52, 255]);
        h.rows.pop_front();
        h.rows.push_back(h.rows[0].clone());
        h.seq += 1;
        let mut values = vec![-90.; h.centers.len()];
        values[mid] = -20.;
        *h.rows.back_mut().unwrap() = values.into();
    }
}
#[test]
fn leq_energy_minutes_and_expiry() {
    for minutes in [15, 60, 120] {
        let mut m = Meter::default();
        let s = Slot("A".into(), "Leq".into(), minutes);
        for _ in 0..minutes * 300 {
            m.commit(&s, 1., 0., None, false);
            m.commit(&s, 0.01, 0., None, false)
        }
        assert!((m.value.unwrap() - db(0.505)).abs() < 1e-9);
        m.commit(&s, 0., 0., None, false);
        assert_eq!(m.window.len(), minutes * 600);
        assert!(m.value.unwrap() < db(0.505))
    }
}
