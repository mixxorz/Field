// SPDX-License-Identifier: GPL-3.0-or-later
mod controls;
use crate::{
    audio::Device,
    chart::{COLORS, Draw},
    dsp::*,
    live::{CAL, Live},
    report::*,
    settings::Settings,
};
use anyhow::{Result, ensure};
use gpui_kit::gpui::*;
use serde_json::json;
use std::{
    path::PathBuf,
    sync::Arc,
    time::{Duration, Instant},
};
type Rect = [f32; 4];
type Pt = (f32, f32);
fn inside([x, y, w, h]: Rect, p: Pt) -> bool {
    (x..x + w).contains(&p.0) && (y..y + h).contains(&p.1)
}
fn bounds([x, y, w, h]: Rect) -> Bounds<Pixels> {
    Bounds::new(point(px(x), px(y)), size(px(w), px(h)))
}
const BG: u32 = 0x090a0c;
const PANEL: u32 = 0x101113;
const SUB: u32 = 0x1c1e22;
const WHITE: u32 = 0xdedbd6;
const MUTED: u32 = 0xaaaeb6;
const ORANGE: u32 = 0xff8a00;
const RED: u32 = 0xff5c5c;
#[derive(Clone, Copy)]
enum Face {
    Normal,
    Strong,
    Meter,
    Field { width: f32, tail: bool },
}
fn shape(w: &Window, text: String, size: f32, face: Face, c: u32) -> ShapedLine {
    let mut font = font(if matches!(face, Face::Meter) {
        "Kode Mono"
    } else {
        ".SystemUIFont"
    });
    if matches!(face, Face::Strong | Face::Meter) {
        font.weight = FontWeight::SEMIBOLD;
    }
    let run = TextRun {
        len: text.len(),
        font,
        color: rgb(c).into(),
        background_color: None,
        underline: None,
        strikethrough: None,
    };
    w.text_system()
        .shape_line(text.into(), px(size), &[run], None)
}
enum Paint {
    Box(Rect, u32),
    Grid(Rect, u32),
    Text(Pt, f32, u32, String, Face, f32),
    Line(Pt, Pt, u32),
    Image(Rect, Arc<RenderImage>),
}
#[derive(Default)]
struct Frame {
    software_fills: bool,
    ops: Vec<Paint>,
    hits: Vec<(Rect, String)>,
    pointer: Pt,
    locked: bool,
}
impl Draw for Frame {
    fn text(&mut self, x: f32, y: f32, size: f32, c: u32, s: &str) {
        self.ops
            .push(Paint::Text((x, y), size, c, s.into(), Face::Normal, 0.))
    }
    fn line(&mut self, a: Pt, b: Pt, c: u32) {
        self.ops.push(Paint::Line(a, b, c))
    }
}
// The D3D software renderer spends most of a live frame shading large solid
// quads. Reuse three opaque swatches through GPUI's simpler sprite pipeline.
// Crop to the middle 2x2 texels so linear filtering never reads adjacent tiles.
fn paint_swatch(w: &mut Window, [x, y, width, height]: Rect, color: u32) -> bool {
    use std::sync::OnceLock;
    static BACKGROUND: OnceLock<Arc<RenderImage>> = OnceLock::new();
    static SECTION: OnceLock<Arc<RenderImage>> = OnceLock::new();
    static PLOT: OnceLock<Arc<RenderImage>> = OnceLock::new();
    let slot = match color {
        BG => &BACKGROUND,
        PANEL => &SECTION,
        0x030404 => &PLOT,
        _ => return false,
    };
    let swatch = slot.get_or_init(|| {
        let [b, g, r, _] = color.to_le_bytes();
        let pixels = image::RgbaImage::from_pixel(4, 4, image::Rgba([b, g, r, 255]));
        Arc::new(RenderImage::new(vec![image::Frame::new(pixels)]))
    });
    w.paint_image(
        bounds([x, y, width, height]),
        bounds([x - width / 2., y - height / 2., width * 2., height * 2.]),
        Corners::default(),
        swatch.clone(),
        0,
        false,
    )
    .is_ok()
}

// Keep a one-point overlap under each opaque cover. This avoids exposing
// seams if the remaining strips round differently at fractional DPI.
fn subtract_panel([x, y, w, h]: Rect, [a, b, u, v]: Rect, out: &mut Vec<Rect>) {
    let left = x.max(a + 1.);
    let top = y.max(b + 1.);
    let right = (x + w).min(a + u - 1.);
    let bottom = (y + h).min(b + v - 1.);
    if left >= right || top >= bottom {
        out.push([x, y, w, h]);
        return;
    }
    for r in [
        [x, y, w, top - y],
        [x, bottom, w, y + h - bottom],
        [x, top, left - x, bottom - top],
        [right, top, x + w - right, bottom - top],
    ] {
        if r[2] > 0. && r[3] > 0. {
            out.push(r);
        }
    }
}

impl Frame {
    // Only the fixed live layout participates, before any overlays. The
    // spectrogram texture can have transparent rows and is never a cover.
    fn trim_backdrops(&mut self) {
        let mut covers = Vec::new();
        let mut parts = Vec::new();
        let mut spare = Vec::new();
        for i in (0..self.ops.len()).rev() {
            let Paint::Box(r, c @ (BG | PANEL | 0x030404)) = self.ops[i] else {
                continue;
            };
            if r[2] * r[3] < 4096. {
                continue;
            }
            parts.push(r);
            for &cover in &covers {
                for area in parts.drain(..) {
                    subtract_panel(area, cover, &mut spare);
                }
                std::mem::swap(&mut parts, &mut spare);
            }
            covers.push(r);
            if parts.as_slice() != [r] {
                self.ops
                    .splice(i..=i, parts.drain(..).map(|p| Paint::Box(p, c)));
            }
            parts.clear();
        }
    }
    fn rect(&mut self, r: Rect, c: u32) {
        if r[2] > 0. && r[3] > 0. {
            self.ops.push(Paint::Box(r, c))
        }
    }
    fn hit(&mut self, r: Rect, id: &str) {
        self.hits.push((r, id.into()))
    }
    fn center(&mut self, x: f32, y: f32, sz: f32, c: u32, s: &str) {
        self.ops
            .push(Paint::Text((x, y), sz, c, s.into(), Face::Normal, 0.5))
    }
    fn strong(&mut self, x: f32, y: f32, size: f32, c: u32, s: &str) {
        self.ops
            .push(Paint::Text((x, y), size, c, s.into(), Face::Strong, 0.))
    }
    fn field(&mut self, r: Rect, c: u32, s: &str, tail: bool) {
        let [x, y, w, _] = r;
        self.ops.push(Paint::Text(
            (x + 8., y + 5.),
            12.,
            c,
            s.into(),
            Face::Field {
                width: w - 16.,
                tail,
            },
            0.,
        ))
    }
    fn btn(&mut self, x: f32, y: f32, w: f32, id: &str, s: &str) {
        let r = [x, y, w, 26.];
        let active = matches!(id, "start" | "save" | "pdf" | "settings-done");
        let disabled =
            self.locked && matches!(id, "device" | "channel" | "reset" | "cal" | "refresh");
        let hover = !disabled && inside(r, self.pointer);
        let checked = matches!(id, "hold" | "auto" | "colors") && s == "On";
        let checked = checked || id == "end" || (id == "pause" && s == "Resume");
        if active {
            self.rect(r, if hover { 0xffad50 } else { 0xff921c });
        } else {
            self.rect(r, if checked { 0x694623 } else { 0x393c41 });
            self.rect(
                [x + 1., y + 1., w - 2., 24.],
                if checked {
                    0x302317
                } else if hover {
                    0x292b30
                } else {
                    SUB
                },
            );
        }
        let ink = if disabled {
            0x81858d
        } else if id == "end" {
            RED
        } else if checked {
            0xff9f2a
        } else {
            WHITE
        };
        if matches!(id, "device" | "channel" | "layout" | "band" | "avg" | "ppo")
            || controls::selector(id)
        {
            self.field([x, y, w - 13., 26.], ink, s, false);
            self.center(x + w - 11., y + 5., 12., MUTED, "▾");
        } else {
            let c = if active { PANEL } else { ink };
            let face = if active { Face::Strong } else { Face::Normal };
            self.ops.push(Paint::Text(
                (x + w / 2., y + 5.),
                12.,
                c,
                s.into(),
                face,
                0.5,
            ));
        }
        if !disabled {
            self.hit(r, id)
        }
    }
    fn paint(self, w: &mut Window, cx: &mut App) {
        for op in self.ops {
            match op {
                Paint::Grid(r, c) => w.paint_quad(fill(bounds(r), rgba(c))),
                Paint::Box(r, c) => {
                    if !(self.software_fills && r[2] * r[3] >= 4096. && paint_swatch(w, r, c)) {
                        w.paint_quad(fill(bounds(r), rgb(c)));
                    }
                }
                Paint::Image(r, image) => {
                    let _ =
                        w.paint_image(bounds(r), bounds(r), Corners::default(), image, 0, false);
                }
                Paint::Line(a, b, c) => {
                    let mut path = PathBuilder::stroke(px(1.3));
                    path.move_to(point(px(a.0), px(a.1)));
                    path.line_to(point(px(b.0), px(b.1)));
                    if let Ok(p) = path.build() {
                        w.paint_path(p, rgb(c))
                    }
                }
                Paint::Text((x, y), size, c, s, face, align) => {
                    let mut line = shape(w, s, size, face, c);
                    if let Face::Field { width, tail } = face
                        && line.width() > px(width)
                    {
                        // Fit shaped glyphs, including wide Unicode device names. Keep
                        // the insertion end visible when entering session metadata.
                        let room = px(width) - shape(w, "…".into(), size, face, c).width();
                        let cut = line
                            .index_for_x(if tail { line.width() - room } else { room })
                            .unwrap_or(0);
                        let text = if tail {
                            format!("…{}", &line.text[cut..].chars().skip(1).collect::<String>())
                        } else {
                            format!("{}…", &line.text[..cut])
                        };
                        line = shape(w, text, size, face, c);
                    }
                    let _ = line.paint(
                        point(px(x) - line.width() * align, px(y)),
                        px(size * 1.25),
                        TextAlign::Left,
                        None,
                        w,
                        cx,
                    );
                }
            }
        }
    }
}
pub struct Ui {
    software_fills: bool,
    updates: crate::update::Updates,
    replace: bool,
    arrow: String,
    l: Live,
    focus: FocusHandle,
    polling: bool,
    painted_status: &'static str,
    mode: usize,
    ptr: Pt,
    hits: Vec<(Rect, String)>,
    panel: String,
    edit: Option<usize>,
    fields: Vec<String>,
    scroll: usize,
    slot: usize,
    choice: usize,
    submenu: String,
    highlighted: usize,
    drag: String,
    plot: Rect,
    report: Option<Report>,
    follow: bool,
    reload: Instant,
    quit: bool,
    mark: Instant,
    args: Vec<String>,
    last_image: Option<Arc<RenderImage>>,
}
impl Ui {
    pub fn new(w: &mut Window, cx: &mut Context<Self>, args: Vec<String>) -> Self {
        let smoke = args.iter().any(|v| v == "--smoke");
        let demo = smoke || args.iter().any(|v| v == "--demo");
        let mode = if args.iter().any(|v| v == "--spectrogram") {
            2
        } else {
            0
        };
        let mut error = String::new();
        let p = Settings::load(smoke).unwrap_or_else(|e| {
            error = format!("Settings read-only: {e}");
            Settings::new(json!({}))
        });
        let mut l = Live::new(p, demo);
        l.error = error;
        let focus = cx.focus_handle();
        focus.focus(w, cx);
        Self {
            software_fills: cfg!(windows)
                && w.gpu_specs().is_some_and(|gpu| {
                    gpu.is_software_emulated || gpu.device_name == "Microsoft Basic Render Driver"
                }),
            updates: crate::update::Updates::new(&l.prefs.data),
            replace: false,
            arrow: String::new(),
            l,
            focus,
            polling: false,
            painted_status: "",
            mode,
            ptr: (-1., -1.),
            hits: vec![],
            panel: String::new(),
            edit: None,
            fields: vec![],
            scroll: 0,
            slot: 0,
            choice: 0,
            submenu: String::new(),
            highlighted: 0,
            drag: String::new(),
            plot: [0.; 4],
            report: None,
            follow: false,
            reload: Instant::now(),
            quit: false,
            mark: Instant::now(),
            args,
            last_image: None,
        }
    }
    fn needs_poll(&self) -> bool {
        self.l.running
            || self.l.scanning()
            || self.updates.busy()
            || (crate::update::TAG.is_some() && self.l.prefs.data["autoUpdates"] == true)
    }
    // Input actions, rescans and update checks invalidate the window. Resume
    // the timer on that render and let it exit once there is no work left.
    fn wake(&mut self, cx: &mut Context<Self>) {
        if self.polling || !self.needs_poll() {
            return;
        }
        self.polling = true;
        cx.spawn(async move |me, cx| {
            let mut wait = 10;
            loop {
                cx.background_executor()
                    .timer(Duration::from_millis(wait))
                    .await;
                let Ok(ms) = me.update(cx, |s, cx| s.tick(cx)) else {
                    break;
                };
                if ms == 0 {
                    break;
                }
                wait = ms;
            }
        })
        .detach();
    }
    fn tick(&mut self, cx: &mut Context<Self>) -> u64 {
        let unit = self.l.prefs.bounds(self.l.e.offset);
        let refresh = self.l.tick() | self.housekeeping();
        if self.panel == "graph" && unit != self.l.prefs.bounds(self.l.e.offset) {
            self.show("graph")
        }
        if refresh || self.painted_status != self.l.status() {
            cx.notify()
        }
        if self.args.iter().any(|s| s == "--smoke") && self.mark.elapsed().as_secs() >= 5 {
            let ok = self.l.e.ticks >= 10
                && !self.l.e.rta.avg.is_empty()
                && self.l.e.history.seq >= 101
                && self.l.raster.image.is_some()
                && (!self.args.iter().any(|s| s == "--require-driver") || self.l.ready[0])
                && (!self.args.iter().any(|s| s == "--require-asio") || self.l.ready[1]);
            if !ok {
                // A busy hosted desktop can still be discovering drivers or
                // submitting its first frame. Require all the same evidence.
                if self.mark.elapsed().as_secs() < 20 {
                    return 50;
                }
                eprintln!(
                    "Smoke failure ticks={} rta={} rows={} image={} drivers={:?} notices={:?}",
                    self.l.e.ticks,
                    !self.l.e.rta.avg.is_empty(),
                    self.l.e.history.seq,
                    self.l.raster.image.is_some(),
                    self.l.ready,
                    self.l.notices
                );
                std::process::exit(1)
            }
            if self.args.iter().any(|s| s == "--require-updater") && crate::update::TAG.is_none() {
                std::process::exit(1)
            }
            #[cfg(any(windows, target_os = "macos"))]
            {
                let six = self.l.prefs.visible_meters() == 6;
                let view = match (self.mode, self.panel.as_str()) {
                    (0, "") if six => "compact",
                    (3, _) if six => "meters-six",
                    (2, _) => "spectrogram",
                    (1, _) => "rta",
                    (3, _) => "meters",
                    (_, "") => "live",
                    (_, name) => name,
                };
                let window = cx.windows()[0];
                window
                    .update(cx, |_, w, _| {
                        w.render_to_image()
                            .unwrap()
                            .save(format!("Field-{view}.png"))
                            .unwrap()
                    })
                    .unwrap();
                // Only exercise panels on a disposable demo profile. No physical
                // input, update check, session creation or installation.
                let tour = self.args.iter().any(|s| s == "--ui-smoke");
                let next = match view {
                    "spectrogram" => Some((0, "")),
                    "live" if tour => Some((0, "device")),
                    "device" => Some((0, "menu")),
                    "menu" => Some((0, "graph")),
                    "graph" => Some((0, "meter")),
                    "meter" => Some((0, "alarm")),
                    "alarm" => Some((0, "updates")),
                    "updates" => Some((0, "report")),
                    "report" => Some((1, "")),
                    "rta" => Some((3, "")),
                    "meters" if tour => {
                        self.l.set_layout(6).unwrap();
                        Some((0, ""))
                    }
                    "compact" => Some((3, "")),
                    _ => None,
                };
                if let Some((mode, panel)) = next {
                    self.mode = mode;
                    if panel == "report" {
                        self.open_report("fixtures/midnight.field".into()).unwrap();
                        self.fields = vec!["1".into(), "30".into()];
                        self.apply_range().unwrap();
                    } else {
                        self.report = None;
                        self.show(panel);
                    }
                    cx.notify();
                    return 400;
                }
            }
            println!("PASS Field GPUI, FFT, history, meters");
            cx.quit()
        }
        if !self.needs_poll() {
            self.polling = false;
            0
        } else if self.l.running {
            8
        } else if self.l.scanning() {
            50
        } else {
            120
        }
    }
    pub fn close(&mut self) -> bool {
        if self.l.locked() {
            self.show("close");
            false
        } else {
            true
        }
    }
    fn screen(&mut self, f: &mut Frame, w: f32, h: f32, dpr: f32, window: &Window) {
        let l = &self.l;
        let e = &l.e;
        f.locked = l.locked();
        f.rect([0., 0., w, h], BG);
        for (i, n) in [9., 18., 24., 16., 8.].iter().enumerate() {
            f.rect([11. + i as f32 * 5., 18. - n / 2., 2., *n], ORANGE)
        }
        f.strong(41., 7., 18., 0xf1efec, "FIELD");
        for (i, (s, x, b)) in [
            ("Split", 96., 52.),
            ("RTA", 148., 50.),
            ("Spectrogram", 198., 102.),
            ("Meters", 300., 64.),
        ]
        .iter()
        .enumerate()
        {
            let on = i == self.mode;
            f.ops.push(Paint::Text(
                (x + b / 2., 10.),
                12.,
                if on { 0xff9b33 } else { MUTED },
                s.to_string(),
                Face::Strong,
                0.5,
            ));
            f.hit([*x, 1., *b, 32.], &format!("mode{i}"));
            if on {
                f.rect([*x, 31., *b, 2.], ORANGE)
            }
        }
        f.ops.push(Paint::Text(
            (w - 232., 10.),
            12.,
            MUTED,
            l.status().into(),
            Face::Strong,
            1.,
        ));
        if l.log.is_some() {
            f.btn(w - 225., 5., 78., "note", "Add note");
            f.btn(w - 141., 5., 86., "end", "■   End")
        } else {
            f.btn(
                w - 225.,
                5.,
                78.,
                "start",
                if l.running { "Stop" } else { "Start" },
            );
            f.btn(
                w - 141.,
                5.,
                86.,
                "record",
                if l.pending.is_some() {
                    "Opening…"
                } else {
                    "●   Record"
                },
            )
        }
        f.btn(w - 49., 5., 39., "menu", "•••");
        if self.updates.offer.is_some() {
            f.rect([w - 15., 5., 5., 5.], ORANGE)
        }
        f.rect([8., 37., w - 16., 37.], PANEL);
        f.strong(16., 47., 12., WHITE, "Input");
        let measure =
            |s: String, sz, face| f32::from(shape(window, s, sz, face, WHITE).width()).ceil();
        let device_width = measure(l.dev.name.clone(), 12., Face::Normal) + 32.;
        let cw = if l.dev.channels > 0 {
            measure(format!("Ch {}", l.dev.channels), 12., Face::Normal) + 34.
        } else {
            0.
        };
        let rate = if l.dev.supported() {
            format!("{} kHz", e.rate as f32 / 1000.)
        } else {
            String::new()
        };
        let rate_width = measure(rate.clone(), 11., Face::Normal);
        let cal = l.caltext();
        let cal_x = w - 232. - measure(cal.clone(), 11., Face::Strong);
        // Reserve the actual label widths and six-pixel control gaps.
        let dw = (device_width + 22.)
            .clamp(202., 390.)
            .min(cal_x - 61. - cw - rate_width - 89.);
        f.btn(55., 42., dw, "device", &l.dev.name);
        let mut refresh_x = 61. + dw;
        if l.dev.supported() {
            if !l.demo() {
                f.btn(refresh_x, 42., cw, "channel", &format!("Ch {}", l.ch + 1));
                refresh_x += cw + 6.;
            }
            f.text(refresh_x, 47., 11., MUTED, &rate);
            refresh_x += rate_width + 6.;
        }
        f.btn(refresh_x, 42., 65., "refresh", "Refresh");
        f.strong(cal_x, 48., 11., ORANGE, &cal);
        f.btn(w - 226., 42., 84., "cal", "Calibrate");
        f.btn(
            w - 136.,
            42.,
            67.,
            "layout",
            &format!("{}-up", l.prefs.visible_meters()),
        );
        f.btn(w - 63., 42., 55., "reset", "Reset");
        let count = l.prefs.visible_meters();
        let cols = if count == 4 { 2 } else { count.min(3) };
        let rows = count.div_ceil(cols) as f32;
        let compact = rows > 1. && self.mode != 3;
        let mh = if self.mode == 3 {
            (h - 104.) / rows
        } else if compact {
            66.
        } else if h < 640. {
            118.
        } else {
            148.
        };
        let mw = (w - 12.) / cols as f32;
        for (i, (s, m)) in e.slots.iter().zip(&e.meters).take(count).enumerate() {
            let x = 8. + mw * (i % cols) as f32;
            let y = 78. + mh * (i / cols) as f32;
            let r = [x, y, mw - 4., mh - 5.];
            f.rect(r, PANEL);
            if !l.locked() {
                f.hit(r, &format!("meter{i}"));
            }
            let right = x + r[2] - 10.;
            let label = format!("{}  ▾", s.label());
            let label_size = if compact { 12. } else { 13. };
            let label_w = measure(label.clone(), label_size, Face::Strong) + 16.;
            let trigger = [x + 9., y + 4., label_w, 22.];
            if self.panel.is_empty() && !l.locked() && inside(trigger, self.ptr) {
                f.rect(trigger, 0x292b30);
            }
            f.strong(
                x + 17.,
                y + 7.,
                label_size,
                if l.locked() { 0x81858d } else { WHITE },
                &label,
            );
            let max = m
                .maximum
                .map(|n| format!("Max {n:.1}"))
                .unwrap_or("Max —".into());
            let max_x = if compact { x + 10. } else { right };
            let max_y = if compact { y + mh - 29. } else { y + 7. };
            f.hit(
                [
                    if compact { max_x } else { right - 88. },
                    max_y - 3.,
                    88.,
                    20.,
                ],
                &format!("max{i}"),
            );
            f.ops.push(Paint::Text(
                (max_x, max_y),
                11.,
                MUTED,
                max,
                Face::Normal,
                if compact { 0. } else { 1. },
            ));
            let unit = s.units(e.offset.is_some());
            let mut c = WHITE;
            let mut detail = unit.to_owned();
            let warm = s.1 == "Leq" && m.window.len() < s.2 * 600;
            if warm {
                detail += &format!(" Filling {} / {} min", clock(m.window.len() / 10), s.2)
            }
            if s.dose() {
                detail += if e.offset.is_none() {
                    "   Calibrate"
                } else {
                    "   Estimate"
                }
            }
            let thresholds = &l.prefs.data["levelColors"][format!("{i}/{unit}")];
            if !s.dose() {
                if let (Some(v), Some(a), Some(b)) =
                    (m.display, thresholds[0].as_f64(), thresholds[1].as_f64())
                {
                    if v >= b {
                        c = RED
                    } else if v >= a {
                        c = 0xffc04d
                    }
                }
            }
            if unit == "dB SPL"
                && l.log
                    .as_ref()
                    .and_then(|log| log.meta["limit"].as_f64())
                    .is_some_and(|limit| m.display.is_some_and(|v| v >= limit))
            {
                c = RED
            }
            let value = m
                .display
                .map(|v| {
                    if !s.dose() && v - e.offset.unwrap_or(0.) <= -199. {
                        "−∞".into()
                    } else if s.dose() {
                        format!("{v:.3}")
                    } else {
                        format!("{v:.1}")
                    }
                })
                .unwrap_or("—".into());
            // Center a typical reading. The sign and hundreds extend left,
            // so allow the full left extent on both sides of the center.
            let (full, typical) = if s.dose() {
                ("-999.999", "99.999")
            } else {
                ("-999.9", "99.9")
            };
            let full_width = measure(full.into(), 100., Face::Meter);
            let required = if compact {
                full_width
            } else {
                2. * full_width - measure(typical.into(), 100., Face::Meter)
            };
            let available = if compact {
                (right - x - label_w - 25.).min(mw - 140.)
            } else {
                mw - 28.
            };
            let preferred = if compact {
                30.
            } else if self.mode == 3 {
                134.
            } else if h < 640. {
                36.
            } else {
                62.
            };
            let fs = f32::min(preferred, (available * 100. / required).floor());
            let center = x + r[2] / 2.;
            let number_right = if compact {
                right
            } else {
                center + measure(typical.into(), fs, Face::Meter) / 2.
            };
            let number_y = if compact {
                y + 1.
            } else if self.mode == 3 {
                y + (r[3] - fs * 1.25 - 22.) / 2.
            } else {
                y + mh / 2. - fs * 0.67 - 3.
            };
            let label_y = if self.mode == 3 {
                number_y + fs * 1.25 + 5.
            } else {
                y + mh - 29.
            };
            f.ops.push(Paint::Text(
                (number_right, number_y),
                fs,
                c,
                value,
                Face::Meter,
                1.,
            ));
            f.ops.push(Paint::Text(
                (if compact { right } else { center }, label_y),
                if compact { 10. } else { 12. },
                0xaaafb7,
                detail,
                Face::Strong,
                if compact { 1. } else { 0.5 },
            ));
            let frac = m
                .display
                .map(|v| {
                    if s.dose() {
                        v / 100.
                    } else {
                        (v - e.offset.unwrap_or(0.) + 100.) / 100.
                    }
                })
                .unwrap_or(0.)
                .clamp(0., 1.) as f32;
            f.rect([x + 9., y + mh - 11., mw - 22., 3.], 0x282b30);
            f.rect([x + 9., y + mh - 11., (mw - 22.) * frac, 3.], COLORS[i])
        }
        let top = 78. + mh * rows;
        let height = (h - top - 24.) / if self.mode == 0 { 2. } else { 1. };
        let status = if l.demo() {
            "Synthetic input 125 Hz + 1 kHz 250 Hz – 8 kHz sweep"
        } else if e.elapsed < e.gap_until {
            "Input gap Measurements restarted"
        } else {
            ""
        };
        if !status.is_empty() {
            f.strong(9., h - 20., 11., 0xb8b3ab, status);
        }
        f.strong(
            w - 77.,
            h - 20.,
            12.,
            ORANGE,
            &format!(
                "{:02}:{:02}:{:02}",
                e.elapsed / e.rate / 3600,
                e.elapsed / e.rate / 60 % 60,
                e.elapsed / e.rate % 60
            ),
        );
        if e.clipped {
            f.text(w - 199., h - 20., 12., RED, "Clip Clear");
            f.hit([w - 203., h - 23., 100., 22.], "clip")
        }
        if let Some(log) = &l.log {
            f.text(
                if log.alarm.is_empty() {
                    w - 304.
                } else {
                    w * 0.44
                },
                h - 20.,
                11.,
                RED,
                &if log.alarm.is_empty() {
                    if count == log.columns {
                        "●   RECORDING".into()
                    } else {
                        format!("●   REC {}-up", log.columns)
                    }
                } else {
                    format!("Alarm {:?}", log.alarm)
                },
            )
        }
        if self.mode < 2 {
            self.rta(f, w, top, height, dpr)
        }
        if self.mode == 0 || self.mode == 2 {
            self.spec(
                f,
                w,
                if self.mode == 0 { top + height } else { top },
                height,
                dpr,
            )
        }
        if f.software_fills {
            f.trim_backdrops();
        }
        if self.panel.is_empty() && device_width > dw && inside([55., 42., dw, 26.], self.ptr) {
            let tip = [55., 71., (device_width - 12.).min(w - 66.), 26.];
            f.rect(tip, 0x35383c);
            f.field(tip, WHITE, &self.l.dev.name, false);
        }
        self.overlay(f, w, h);
    }
}
fn short(s: &str, n: usize) -> String {
    if s.chars().count() > n {
        format!(
            "{}…",
            s.chars().take(n.saturating_sub(1)).collect::<String>()
        )
    } else {
        s.into()
    }
}
fn clock(t: usize) -> String {
    format!("{:02}:{:02}", t / 60, t % 60)
}
fn pt(p: Point<Pixels>) -> Pt {
    (p.x.into(), p.y.into())
}
impl Render for Ui {
    fn render(&mut self, w: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        self.wake(cx);
        self.painted_status = self.l.status();
        let size = w.viewport_size();
        let mut f = Frame {
            pointer: self.ptr,
            software_fills: self.software_fills,
            ..Default::default()
        };
        self.screen(
            &mut f,
            size.width.into(),
            size.height.into(),
            w.scale_factor(),
            w,
        );
        self.hits = std::mem::take(&mut f.hits);
        if let Some(prev) = self.last_image.take() {
            if !self
                .l
                .raster
                .image
                .as_ref()
                .is_some_and(|a| Arc::ptr_eq(a, &prev))
            {
                let _ = w.drop_image(prev);
            }
        }
        self.last_image = self.l.raster.image.clone();
        div()
            .size_full()
            .track_focus(&self.focus)
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|s, e: &MouseDownEvent, w, cx| {
                    s.ptr = pt(e.position);
                    s.arrow.clear();
                    if let Some((_, id)) = s.hits.iter().rev().find(|v| inside(v.0, s.ptr)).cloned()
                    {
                        if e.click_count == 2 && matches!(id.as_str(), "Floor" | "Ceiling") {
                            s.show("graph");
                            s.edit = Some(if id == "Floor" { 3 } else { 4 });
                            s.replace = true;
                        } else if let Err(err) = s.action(&id, w, cx) {
                            s.l.error = err.to_string()
                        }
                    }
                    cx.notify()
                }),
            )
            .on_mouse_move(cx.listener(|s, e: &MouseMoveEvent, _, cx| {
                if s.ptr == pt(e.position) {
                    return;
                }
                s.ptr = pt(e.position);
                s.dragging();
                cx.notify()
            }))
            .on_mouse_up(
                MouseButton::Left,
                cx.listener(|s, _, _, cx| {
                    if !s.drag.is_empty() {
                        s.drag.clear();
                        if let Err(e) = s.l.prefs.save() {
                            s.l.error = e.to_string()
                        }
                        cx.notify()
                    }
                }),
            )
            .on_scroll_wheel(cx.listener(|s, e: &ScrollWheelEvent, _, cx| {
                s.scroll = s
                    .scroll
                    .saturating_add_signed(if e.delta.pixel_delta(px(20.)).y > px(0.) {
                        -3
                    } else {
                        3
                    })
                    .min(s.max_scroll());
                s.keep_visible();
                cx.notify()
            }))
            .on_key_down(cx.listener(|s, e: &KeyDownEvent, w, cx| {
                if let Err(err) = s.key(e, w, cx) {
                    s.l.error = err.to_string()
                }
                cx.notify()
            }))
            .child(canvas(|_, _, _| (), move |_, _, w, cx| f.paint(w, cx)).size_full())
    }
}
fn freq(v: f64) -> String {
    if v >= 1000. {
        format!("{}k", (v / 10.).round() / 100.)
    } else {
        format!("{}", (v * 10.).round() / 10.)
    }
}
fn axes(f: &mut Frame, [x, y, w, h]: Rect, axis: &str, top: f64, spectrogram: bool) {
    let ticks = match axis {
        "Linear" => (0..=10).map(|i| (i as f64 * 2000.).max(20.)).collect(),
        "Third octave" => (-16..14)
            .map(|i| 1000. * 2f64.powf(i as f64 / 3.))
            .collect(),
        _ => vec![
            20., 31.5, 50., 80., 125., 200., 315., 500., 800., 1000., 1250., 2000., 3150., 5000.,
            8000., 12500., 20000.,
        ],
    };
    let mut last = -50.;
    for t in ticks {
        if t > top || (spectrogram && w < 975. && (t == 800. || t == 1250.)) {
            continue;
        }
        let p = x + w * scale(t, top, axis);
        if spectrogram {
            // The grid sits on top of measured pixels. Keep narrow peaks visible
            // even when their centers coincide with a frequency tick.
            f.ops.push(Paint::Grid([p, y, 1., h], 0xc2c2c240));
        } else {
            f.rect([p, y, 1., h], 0x242528);
        }
        if p - last >= 38. {
            f.center(p, y + h + 4., 10., MUTED, &freq(t));
            last = p
        }
    }
    f.center(x - 31., y + h + 4., 10., MUTED, "Hz");
}
fn scale(v: f64, top: f64, axis: &str) -> f32 {
    (if axis == "Linear" {
        (v - 20.) / (top - 20.)
    } else {
        (v / 20.).ln() / (top / 20.).ln()
    }) as f32
}
fn badge(f: &mut Frame, r: Rect, unit: &str, read: String) {
    let [x, y, w, _] = r;
    let b = if unit == "dBFS" { 39. } else { 51. };
    f.rect([x + 6., y + 6., b, 18.], PANEL);
    f.center(x + 6. + b / 2., y + 8., 10., WHITE, unit);
    if !read.is_empty() {
        let b = read.len() as f32 * 6.6 + 18.;
        f.rect([x + w - b - 6., y + 6., b, 20.], PANEL);
        f.center(x + w - b / 2. - 6., y + 8., 12., WHITE, &read)
    }
}
// GPUI rounds the two edges of a quad independently. Snap the origin and
// thickness separately so a moving peak always covers the same pixel rows.
fn peak_cap([x, y, w, h]: Rect, a: f32, z: f32, level: f32, dpr: f32) -> Rect {
    let thickness = (1.6 * dpr).round().max(1.);
    let top = (y * dpr).ceil();
    let bottom = ((y + h) * dpr).floor();
    let row = (level * dpr)
        .round()
        .clamp(top, (bottom - thickness).max(top));
    let left = (a.max(x) * dpr).round();
    let right = (z * dpr)
        .round()
        .max(left + 1.)
        .min(((x + w) * dpr).round());
    [left / dpr, row / dpr, (right - left) / dpr, thickness / dpr]
}

impl Ui {
    fn rta(&self, f: &mut Frame, w: f32, t: f32, height: f32, dpr: f32) {
        let e = &self.l.e;
        let r = &e.rta;
        let p = &self.l.prefs;
        let opts = &p.data["plot"];
        let axis = opts["Axis"].as_str().unwrap();
        f.rect([8., t, w - 16., height - 5.], PANEL);
        f.strong(18., t + 11., 14., 0xf1efec, "RTA");
        let n = PPO[p.idx("band").min(5)];
        f.btn(
            61.,
            t + 8.,
            88.,
            "band",
            &format!("{} oct", if n == 1 { "1".into() } else { format!("1/{n}") }),
        );
        f.strong(159., t + 14., 11., 0xb8b3ab, "Average");
        f.btn(
            215.,
            t + 8.,
            74.,
            "avg",
            ["Fast", "Slow", "None"][p.idx("avg").min(2)],
        );
        f.btn(w - 143., t + 8., 126., "graph", "Graph settings");
        let rect = [62., t + 44., w - 91., height - 72.];
        let [x, y, b, h] = rect;
        let top = 20000f64.min(e.rate as f64 / 2.);
        axes(f, rect, axis, top, false);
        let (hi, lo, cal) = p.bounds(e.offset);
        let offset = if cal { e.offset.unwrap() } else { 0. };
        let unit = if cal { "dB SPL" } else { "dBFS" };
        let py = |v: f64| y + h * ((hi - v) / (hi - lo)).clamp(0., 1.) as f32;
        let target = (hi - lo) / (h as f64 / 25.).floor().clamp(1., 12.);
        let decade = 10_f64.powf(target.log10().floor());
        let step = [1., 2., 5., 10.]
            .into_iter()
            .map(|v| v * decade)
            .find(|v| *v >= target)
            .unwrap_or(10. * decade);
        let mut levels = vec![hi, lo];
        let mut tick = (hi / step).floor() * step;
        while tick > lo {
            if (hi - tick).min(tick - lo) * h as f64 >= 20. * (hi - lo) {
                levels.push(tick)
            }
            tick -= step;
        }
        if levels.len() == 2 && h >= 50. {
            levels.push((hi + lo) / 2.)
        }
        for level in levels {
            let j = py(level);
            f.rect([x, j, b, 1.], 0x292a2c);
            f.center(
                33.,
                j - 6.,
                10.,
                MUTED,
                &format!("{}", (level * 100.).round() / 100.),
            );
        }
        let px = |i: usize| x + b * scale(r.centers[i], top, axis);
        let band_edges = |i: usize| {
            let a = if i == 0 { x } else { (px(i - 1) + px(i)) / 2. };
            let z = if i + 1 == r.avg.len() {
                x + b
            } else {
                (px(i + 1) + px(i)) / 2.
            };
            (a, z)
        };
        let mut read = String::new();
        let mut nearest = f32::MAX;
        for (i, &v) in r.avg.iter().enumerate() {
            let j = py(db(v) + offset);
            let (a, z) = band_edges(i);
            if opts["Style"] == "Bars" {
                f.rect([a, j, (z - a - 1.).max(1.), y + h - j], ORANGE)
            } else if i > 0 {
                f.line(
                    (px(i - 1), py(db(r.avg[i - 1]) + offset)),
                    (px(i), j),
                    ORANGE,
                )
            }
            let d = (px(i) - self.ptr.0).abs();
            if inside(rect, self.ptr) && d < nearest {
                nearest = d;
                read = format!("{:.1} Hz   {:.1} {unit}", r.centers[i], db(v) + offset)
            }
        }
        // Paint after the entire trace so the next line segment cannot cover a cap.
        for (i, &peak) in r.peaks.iter().enumerate() {
            let v = db(peak) + offset;
            if v >= lo && v <= hi {
                let (a, z) = band_edges(i);
                f.rect(peak_cap(rect, a, z, py(v), dpr), 0x95dbef)
            }
        }
        if inside(rect, self.ptr) {
            f.rect([self.ptr.0, y, 1., h], MUTED)
        }
        badge(f, rect, unit, read)
    }
    fn spec(&mut self, f: &mut Frame, w: f32, t: f32, height: f32, dpr: f32) {
        let s = &mut self.l.raster;
        let hist = &self.l.e.history;
        let p = &self.l.prefs.data["plot"];
        let seconds = p["History s"].as_u64().unwrap() as usize;
        let lo = p["Floor"].as_i64().unwrap() as i32;
        let hi = p["Ceiling"].as_i64().unwrap() as i32;
        let paused = s.frozen.is_some();
        let back = s.back;
        f.rect([8., t, w - 16., height - 5.], PANEL);
        f.strong(18., t + 11., 14., 0xf1efec, "Spectrogram");
        f.btn(115., t + 8., 110., "ppo", &format!("{} pts/oct", hist.ppo));
        f.btn(
            232.,
            t + 8.,
            76.,
            "pause",
            if paused { "Resume" } else { "Pause" },
        );
        if self.mode == 2 {
            f.btn(317., t + 8., 120., "graph", "Graph settings")
        }
        let track = [w - 340., t + 8., 217., 26.];
        f.strong(w - 391., t + 14., 11., 0xb8b3ab, "History");
        f.rect([track[0], t + 20., 217., 2.], 0x48494e);
        let max = hist.rows.len().saturating_sub(1).max(1);
        f.rect(
            [
                track[0] + 217. * (1. - back as f32 / max as f32) - 3.,
                t + 16.,
                7.,
                10.,
            ],
            WHITE,
        );
        if !paused {
            f.hit(track, "seek")
        }
        f.btn(
            w - 112.,
            t + 8.,
            94.,
            "latest",
            &if back > 0 {
                format!("−{:.2} s", back as f64 * 0.04)
            } else {
                "Latest".into()
            },
        );
        let rect = [62., t + 44., w - 91., height - 72.];
        self.plot = rect;
        let [x, y, b, h] = rect;
        let top = 20000f64.min(hist.rate as f64 / 2.);
        let n = if h > 360. {
            8
        } else if h >= 80. {
            4
        } else {
            2
        };
        let _ = s.update(
            hist,
            (b * dpr).round() as usize,
            (h * dpr).round() as usize,
            seconds,
            lo,
            hi,
        );
        f.rect(rect, 0x030404);
        if let Some(img) = &s.image {
            f.ops.push(Paint::Image(rect, img.clone()))
        }
        axes(f, rect, "Log", top, true);
        for i in 0..=n {
            let j = y + h * (1. - i as f32 / n as f32);
            f.ops.push(Paint::Grid([x, j, b, 1.], 0xd6d6d64a));
            let dt = seconds as f32 * i as f32 / n as f32;
            f.center(
                31.,
                j - 6.,
                10.,
                if i == 0 { ORANGE } else { MUTED },
                &if i == 0 && !paused && back == 0 && self.l.running {
                    "Now".into()
                } else {
                    format!(
                        "{} s",
                        (-(dt + back as f32 * 0.04) * 100.).round() / 100. + 0.
                    )
                },
            )
        }
        let mut read = String::new();
        if inside(rect, self.ptr) && self.ptr.0 > x + 17. {
            let (u, v) = self.ptr;
            f.rect([u, y, 1., h], MUTED);
            f.rect([x, v, b, 1.], MUTED);
            if let Some((hz, age, db)) = s.sample(hist, ((u - x) / b) as f64, ((v - y) / h) as f64)
            {
                read = format!("{hz:.1} Hz   −{age:.2} s   {db:.1} dBFS")
            }
        }
        badge(f, rect, "dBFS", read);
        if paused || back > 0 {
            f.rect([x + 47., y + 6., 59., 18.], PANEL);
            f.text(
                x + 51.,
                y + 8.,
                10.,
                ORANGE,
                if paused { "PAUSED" } else { "REWIND" },
            )
        }
        if hist.rows.is_empty() {
            f.center(x + b / 2., y + h / 2., 12., MUTED, "Waiting for audio")
        }
        for (name, v) in [("Floor", lo), ("Ceiling", hi)] {
            let cy = y
                + 29.
                + (10 - v) as f32 / 160. * (h - 39.).max(12.)
                + if name == "Floor" { 5. } else { -5. };
            let a = (x + 3., cy);
            let u = (x + 12., cy - 5.);
            let z = (x + 12., cy + 5.);
            f.line(a, u, WHITE);
            f.line(u, z, WHITE);
            f.line(z, a, WHITE);
            let r = [x - 5., cy - 8., 23., 16.];
            f.hit(r, name);
            if self.drag == name || self.arrow == name || inside(r, self.ptr) {
                f.rect([x + 20., cy - 9., 139., 19.], PANEL);
                f.text(x + 25., cy - 7., 11., WHITE, &format!("{name}  {v} dBFS"))
            }
        }
    }
}

#[cfg(test)]
mod fill_tests {
    use super::{BG, Frame, PANEL, Paint};
    #[test]
    fn moving_peak_caps_keep_their_device_pixel_height() {
        let plot = [62., 240.5, 869., 96.5];
        for (scale, expected) in [(1., 2.), (1.25, 2.), (1.5, 2.), (2., 3.)] {
            for step in 0..=1930 {
                let level = plot[1] + step as f32 / 20.;
                let [x, y, w, h] = super::peak_cap(plot, 80.3, 84.8, level, scale);
                for edge in [x, x + w, y, y + h] {
                    assert!((edge * scale - (edge * scale).round()).abs() < 0.001);
                }
                assert_eq!(((y + h) * scale).round() - (y * scale).round(), expected);
                assert!(y >= plot[1] && y + h <= plot[1] + plot[3]);
            }
        }
    }
    #[test]
    fn covered_background_preserves_gutters_and_plot_backing() {
        let mut frame = Frame::default();
        let test = [
            [0., 0., 960., 640.],
            [8., 37., 944., 37.],
            [8., 78., 312., 135.],
            [324., 78., 312., 135.],
            [640., 78., 312., 135.],
            [8., 218., 944., 194.],
            [8., 417., 944., 194.],
            [62., 461., 869., 127.],
        ];
        for (i, r) in test.into_iter().enumerate() {
            frame.rect(
                r,
                match i {
                    0 => BG,
                    7 => 0x030404,
                    _ => PANEL,
                },
            );
        }
        let render = |ops: &[Paint]| {
            let mut pixels = vec![0; 960 * 640];
            let mut shaded = 0;
            for op in ops {
                let Paint::Box([x, y, w, h], c) = *op else {
                    unreachable!()
                };
                for j in y as usize..(y + h) as usize {
                    pixels[j * 960 + x as usize..j * 960 + (x + w) as usize].fill(c);
                }
                shaded += (w * h) as usize;
            }
            (pixels, shaded)
        };
        let (before, full) = render(&frame.ops);
        frame.trim_backdrops();
        let (after, trimmed) = render(&frame.ops);
        assert!(before == after);
        assert!(trimmed < full * 55 / 100);
    }
}
