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
        // Frozen Qt peaks used the unaveraged source.
        e.rta.raw_peaks = true;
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
    assert_eq!(p.data["plot"]["Floor"], -83);
    assert_eq!(p.data["plot"]["Ceiling"], -22);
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
    assert_eq!(r.series[0].name, "A Slow (dB SPL)");
    assert!(r.notes.iter().all(|s| !s.contains('\u{b7}')));
    assert_eq!(r.series.len(), 3);
    assert!(r.series[0].summary.contains("Max 100.0"));
    assert!(r.notes.iter().any(|v| v.contains("GAP")));
    let mut e = Engine::new(48000, defaults(), Some(120.));
    let metadata = json!({"event":"","venue":"","operator":"","device":"test","limit":80});
    let mut a = Log::begin(dir.path(), metadata.clone(), &e, 6).unwrap();
    let b = Log::begin(dir.path(), metadata, &e, 6).unwrap();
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
    assert!((e.calibrate(94., true).unwrap() - off).abs() < 0.01);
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

#[test]
fn plot_choices_leave_measurements_intact() {
    let mut l = crate::live::Live::new(Settings::new(json!({})), true);
    assert_eq!(l.prefs.visible_meters(), 3);
    assert_eq!(l.e.history.ppo, 48);
    assert_eq!(l.e.rta.hold, 0);
    assert_eq!(l.prefs.data["rtaPeakDuration"], 1);
    let x: Vec<_> = (0..960)
        .map(|i| 0.08 * (TAU * i as f64 / 48.).sin())
        .collect();
    for _ in 0..50 {
        l.e.packet(&x).unwrap();
    }
    let measured = l.e.meters[1].value;
    let target = l.e.rta.centers.iter().position(|v| *v == 1000.).unwrap();
    let avg = l.e.rta.avg[target];
    assert_eq!(l.e.history.seq, 17);
    for (i, p) in PPO.into_iter().enumerate() {
        l.prefs.data["specPPO"] = json!(i);
        l.configure(false);
        assert_eq!(l.e.history.ppo, p);
        assert_eq!(l.e.history.seq, if i == 0 { 17 } else { 0 });
        assert_eq!(l.e.rta.avg[target], avg);
        assert_eq!(l.e.ticks, 10);
        assert_eq!(l.e.meters[1].value, measured)
    }
    l.prefs.data["rtaPeakHold"] = json!(1.0);
    l.configure(false);
    l.e.packet(&x).unwrap();
    let peak = l.e.rta.peaks[target];
    for _ in 0..50 {
        l.e.packet(&[0.; 960]).unwrap();
    }
    assert!((l.e.rta.peaks[target] / peak - 1.).abs() < 0.001);
    let before = l.e.rta.avg[target];
    l.e.packet(&[0.; 960]).unwrap();
    assert!((l.e.rta.avg[target] / before - (-0.02f64 / 0.125).exp()).abs() < 1e-8);
    for _ in 1..50 {
        l.e.packet(&[0.; 960]).unwrap();
    }
    assert!((db(l.e.rta.peaks[target] / peak) + 20.).abs() < 0.01);
    let n = l.e.history.seq;
    l.e.rta.band(12);
    assert!(l.e.rta.peaks.is_empty());
    assert_eq!(l.e.history.seq, n);
}

#[test]
fn input_identity_and_recording_interlock() {
    let mut l = crate::live::Live::new(Settings::new(json!({})), false);
    let mut d = Device {
        name: "ASIO / Fixture".into(),
        index: 0,
        rate: 48000,
        channels: 128,
        asio: true,
    };
    l.choose(d.clone(), Some(43)).unwrap();
    l.calibrate(3, 116.5).unwrap();
    l.choose(d.clone(), Some(127)).unwrap();
    assert_eq!(l.e.offset, None);
    l.choose(d.clone(), Some(43)).unwrap();
    assert_eq!(l.e.offset, Some(116.5));
    l.pending = Some(l.prefs.visible_meters());
    assert!(l.choose(Device::demo(), None).is_err());
    assert!(l.calibrate(4, 0.).is_err());
    l.stop();
    d.rate = 96000;
    l.choose(d.clone(), Some(43)).unwrap();
    assert_eq!(l.e.offset, None);
    d.rate = 48000;
    l.devices = vec![d.clone(), d.clone()];
    l.choose(d, Some(43)).unwrap();
    assert_eq!(l.e.offset, None);
}

#[test]
fn one_meter_edit_keeps_other_windows_and_history() {
    let mut l = crate::live::Live::new(Settings::new(json!({})), true);
    for _ in 0..50 {
        l.e.packet(&[0.05; 960]).unwrap();
    }
    let before = l.e.history.seq;
    let old = l.e.slots[1].clone();
    l.set_slot(1, old.clone()).unwrap();
    assert_eq!(l.e.meters[1].window.len(), 10);
    let slot = Slot("Z".into(), "Fast".into(), 15);
    l.set_slot(1, slot.clone()).unwrap();
    assert_eq!(l.prefs.slots()[1], slot);
    assert!(l.e.meters[1].value.is_none());
    assert_eq!(l.e.meters[2].window.len(), 10);
    assert_eq!(l.e.history.seq, before);
    assert_eq!(l.e.elapsed, 48000);
    l.pending = Some(l.prefs.visible_meters());
    assert!(l.set_slot(1, old).is_err());
}

#[test]
fn scrolling_cache_matches_fresh_draw_and_reuses_static_textures() {
    let mut h = History::new(48000, 48);
    let mut r = Raster::default();
    let mut rng = 21;
    for i in 0..180 {
        let v: Vec<f32> = if i == 94 {
            vec![]
        } else {
            h.centers
                .iter()
                .map(|_| {
                    rng = (rng * 1664525u64 + 1013904223) % 4294967296;
                    -120.0 + (rng % 1300) as f32 / 10.
                })
                .collect()
        };
        h.rows.push_back(v.into());
        h.seq += 1;
        let (w, height, low) = match i {
            0..=110 => (183, 241, -66),
            111..=140 => (183, 241, -78),
            141..=160 => (280, 89, -78),
            _ => (366, 482, -78),
        };
        r.update(&h, w, height, 4, low, -30);
        if i % 5 == 0 || (92..=97).contains(&i) {
            let mut fresh = Raster::default();
            fresh.update(&h, w, height, 4, low, -30);
            assert!(
                r.image.as_ref().unwrap().as_bytes(0) == fresh.image.as_ref().unwrap().as_bytes(0),
                "row {i}"
            );
            for (x, y) in [(0., 0.), (0.4, 0.75), (0.99, 1.)] {
                assert_eq!(r.sample(&h, x, y), fresh.sample(&h, x, y))
            }
        }
    }
    for _ in 0..101 {
        h.rows.push_back(vec![-130.; h.centers.len()].into());
        h.seq += 1;
    }
    r.update(&h, 366, 482, 4, -78, -30);
    let old = r.image.clone().unwrap();
    h.rows.push_back(vec![-110.; h.centers.len()].into());
    h.seq += 1;
    r.update(&h, 366, 482, 4, -78, -30);
    assert!(std::sync::Arc::ptr_eq(&old, r.image.as_ref().unwrap()));
    assert_eq!(r.sample(&h, 0.5, 1.).unwrap().2, -110.);
}

#[test]
fn compressed_scroll_and_seek_match_uncached_pixels() {
    let mut h = History::new(48000, 24);
    let mut r = Raster::default();
    for i in 0..7501 {
        let mut row = vec![-100.; h.centers.len()];
        let n = row.len();
        row[(i * 7) % n] = -65. + (i % 35) as f32;
        if i == 6000 {
            row.clear()
        }
        h.rows.push_back(row.into());
        h.seq += 1;
    }
    for (advance, back, seconds) in [
        (0, 0, 300),
        (1, 0, 300),
        (2, 0, 300),
        (1, 83, 300),
        (4, 87, 300),
        (0, 0, 300),
        (2, 0, 4),
        (2, 0, 300),
        (0, 7499, 300),
        (9, 0, 300),
    ] {
        for _ in 0..advance {
            h.rows.pop_front();
            h.rows.push_back(vec![-44.; h.centers.len()].into());
            h.seq += 1;
        }
        r.back = back;
        r.update(&h, 459, 92, seconds, -66, -30);
        let mut fresh = Raster::default();
        fresh.back = back;
        fresh.update(&h, 459, 92, seconds, -66, -30);
        assert!(r.image.as_ref().unwrap().as_bytes(0) == fresh.image.as_ref().unwrap().as_bytes(0));
        for y in [0., 0.5, 0.99, 1.] {
            assert_eq!(r.sample(&h, 0.44, y), fresh.sample(&h, 0.44, y))
        }
    }
}

#[test]
fn report_range_uses_utc_and_selectable_event_pages() {
    let dir = tempfile::tempdir().unwrap();
    let mut r = Report::read("fixtures/midnight.field".as_ref()).unwrap();
    r.select(1., 30.).unwrap();
    assert_eq!(r.title(), "Sound check");
    assert_eq!(r.series[0].name, "A Slow (dB SPL)");
    assert!(r.notes.iter().all(|s| !s.contains('\u{b7}')));
    assert_eq!(r.notes.len(), 30);
    assert_eq!(r.range, 10..301);
    let pdf = dir.path().join("Selected.pdf");
    r.export(&pdf, "pdf").unwrap();
    let bytes = fs::read(&pdf).unwrap();
    let has = |v: &[u8]| bytes.windows(v.len()).any(|w| w == v);
    assert!(has(b"/ToUnicode") && has(b"/FontFile2") && has(b"/Count 5"));
    assert!(!has(b"/Subtype /Image"));
    // Poppler and Xpdf have different default encodings and line grouping.
    let result = std::process::Command::new("pdftotext")
        .args(["-enc", "UTF-8", "-raw"])
        .arg(&pdf)
        .arg("-")
        .output();
    if let Err(e) = &result
        && e.kind() == std::io::ErrorKind::NotFound
    {
        return;
    }
    let out = result.unwrap();
    assert!(out.status.success());
    let text = String::from_utf8(out.stdout).unwrap();
    let pages: Vec<_> = text.split('\x0c').collect();
    assert!(pages[0].contains("Sound check"));
    for page in &pages[..3] {
        // Interior ticks cannot come from the start/end metadata.
        for tick in [
            "23:59:45", "23:59:50", "23:59:56", "00:00:02", "00:00:08", "00:00:14",
        ] {
            assert!(
                page.split_whitespace().any(|word| word == tick),
                "Missing UTC tick {tick}"
            );
        }
    }
    assert!(!text.contains("Outside selection"));
    assert_eq!(pages[3].matches("Café déjà vu").count(), 29);
    assert!(pages[4].contains("Café déjà vu 30"));
}

#[test]
fn peak_source_tracks_the_selected_trace_and_survives_restart() {
    use crate::live::Live;
    let dir = tempfile::tempdir().unwrap();
    let mut l = Live::new(Settings::from_dir(dir.path()).unwrap(), true);
    l.prefs.data["rtaPeakHold"] = json!(1);
    l.prefs.data["avg"] = json!(1);
    l.configure(false);
    assert!(!l.e.rta.raw_peaks);
    let bin = l.e.rta.centers.iter().position(|f| *f == 1000.).unwrap();
    let tone: Vec<_> = (0..960)
        .map(|i| 0.1 * (TAU * i as f64 / 48.).sin())
        .collect();
    let burst = |l: &mut Live| {
        for i in 0..35 {
            l.e.packet(if i == 20 { &tone } else { &[0.; 960] })
                .unwrap();
        }
    };
    burst(&mut l);
    let averaged = l.e.rta.peaks[bin];
    assert!(averaged > 0. && averaged >= l.e.rta.avg[bin]);
    let trace = l.e.rta.avg.clone();
    let elapsed = l.e.elapsed;
    l.prefs.data["rtaRawPeaks"] = json!(true);
    l.configure(false);
    assert!(l.e.rta.peaks.is_empty());
    assert_eq!(trace, l.e.rta.avg);
    assert_eq!(elapsed, l.e.elapsed);
    l.prefs.save().unwrap();
    let mut raw = Live::new(Settings::from_dir(dir.path()).unwrap(), true);
    assert!(raw.e.rta.raw_peaks);
    burst(&mut raw);
    assert_eq!(raw.e.rta.avg, trace);
    assert!(raw.e.rta.peaks[bin] > 3. * averaged);
    let peak = raw.e.rta.peaks[bin];
    raw.prefs.data["avg"] = json!(2);
    raw.configure(false);
    assert_eq!(raw.e.rta.peaks[bin], peak);
    raw.prefs.data["rtaRawPeaks"] = json!(false);
    raw.configure(false);
    raw.e.packet(&tone).unwrap();
    assert_eq!(raw.e.rta.peaks, raw.e.rta.avg);
}

#[test]
fn layout_keeps_stream_windows_and_recording_columns() {
    use crate::live::Live;
    let dir = tempfile::tempdir().unwrap();
    let mut l = Live::new(Settings::from_dir(dir.path()).unwrap(), true);
    let count = l.prefs.visible_meters();
    l.log = Some(Log::begin(dir.path(), json!({"limit":1}), &l.e, count).unwrap());
    let tone: Vec<_> = (0..960)
        .map(|i| 0.1 * (TAU * i as f64 / 48.).sin() as f32)
        .collect();
    for seq in 1..=100 {
        if matches!(seq, 28 | 59 | 73) {
            let next = match seq {
                28 => 1,
                59 => 6,
                _ => 2,
            };
            l.set_layout(next).unwrap();
            l.prefs.save().unwrap();
            assert_eq!(l.prefs.visible_meters(), next);
        }
        l.ingest(Packet {
            seq,
            bad: false,
            origin: 100.,
            samples: tone.clone(),
        })
        .unwrap();
        assert!(l.running && l.locked());
        assert_eq!(l.e.elapsed, seq as usize * 960);
        for i in [1, 2] {
            assert_eq!(l.e.meters[i].window.len(), seq as usize / 5);
        }
    }
    assert_eq!(Settings::from_dir(dir.path()).unwrap().visible_meters(), 2);
    assert_eq!(l.e.history.seq, 42);
    assert!(l.e.meters[5].maximum.is_some());
    assert!(l.set_slot(0, Slot("Z".into(), "Fast".into(), 1)).is_err());
    l.stop();
    let report = Report::read(l.finished.as_ref().unwrap()).unwrap();
    assert_eq!(report.series.len(), 3);
    assert_eq!(report.all.len(), 20);
    for row in report.all {
        assert_eq!(row.1.len(), 3);
        assert_eq!(row.2.len(), 3);
        assert_eq!(row.4, [1, 2, 3]);
    }
}

#[test]
fn end_recording_keeps_measurement_live_through_save_and_dismiss() {
    use crate::live::Live;
    let dir = tempfile::tempdir().unwrap();
    let mut live = Live::new(Settings::from_dir(dir.path()).unwrap(), true);
    live.e.rta.hold(1.);
    let mut seq = 0;
    let mut feed = |l: &mut Live| {
        for _ in 0..50 {
            seq += 1;
            l.ingest(Packet {
                seq,
                bad: false,
                origin: 100.,
                samples: (0..960)
                    .map(|i| 0.1 * (TAU * i as f64 / 48.).sin() as f32)
                    .collect(),
            })
            .unwrap();
        }
    };
    for save in [false, true] {
        // Redirect the log to the test directory, never the user's Documents.
        live.log = Some(Log::begin(dir.path(), json!({}), &live.e, 3).unwrap());
        feed(&mut live);
        let elapsed = live.e.elapsed;
        let history = live.e.history.seq;
        let peaks = live.e.rta.peaks.clone();
        let leq = live.e.meters[1].window.len();
        assert!(history > 0 && !peaks.is_empty());
        live.end_recording();
        assert!(live.running && !live.locked());
        assert_eq!(live.e.rta.peaks, peaks);
        assert_eq!(live.e.offset, Some(120.));
        assert!(live.record().is_err()); // Metadata prompt still open.
        feed(&mut live);
        let path = live.finished.take().unwrap();
        if save {
            finalize(&path, &path, &["Set one".into(), "".into(), "".into()]).unwrap();
        }
        let report = Report::read(&path).unwrap();
        assert_eq!(report.all.len(), 10);
        assert_eq!(
            report.meta["event"].as_str().unwrap_or(""),
            if save { "Set one" } else { "" }
        );
        assert_eq!(live.e.elapsed, elapsed + 48000);
        assert_eq!(live.e.history.seq, history + 25);
        assert_eq!(live.e.meters[1].window.len(), leq + 10);
        assert!(live.running);
    }
    live.stop();
    assert!(!live.running && live.e.rta.peaks.is_empty());
}
