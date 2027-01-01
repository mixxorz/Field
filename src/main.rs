// SPDX-License-Identifier: GPL-3.0-or-later
#![cfg_attr(windows, windows_subsystem = "windows")]
mod audio;
mod chart;
mod dsp;
mod live;
mod raster;
mod report;
mod settings;
mod ui;
mod update;
pub const VERSION: &str = match option_env!("FIELD_VERSION") {
    Some(s) => s,
    None => env!("CARGO_PKG_VERSION"),
};
use gpui_kit::gpui::*;
fn main() {
    let args: Vec<_> = std::env::args().collect();
    if args.len() >= 3 && args[1] == "--audio-worker" {
        if let Err(e) = audio::worker(&args) {
            use std::io::Write;
            if e.downcast_ref::<std::io::Error>()
                .is_some_and(|err| err.kind() == std::io::ErrorKind::BrokenPipe)
            {
                return;
            }
            let _ = writeln!(std::io::stdout(), "ERROR {e:#}");
            std::process::exit(1)
        }
        return;
    }
    // Installer hooks must exit before GPUI or device discovery starts. A pending
    // package is never authority to restart, including after a crash.
    #[cfg(windows)]
    velopack::VelopackApp::build()
        .set_auto_apply_on_startup(false)
        .run();
    gpui_kit::application().run(move |cx| {
        gpui_kit::init(cx);
        cx.text_system()
            .add_fonts(vec![std::borrow::Cow::Borrowed(include_bytes!(
                "../fonts/KodeMono-SemiBold.ttf"
            ))])
            .unwrap();
        let dim = |key: &str, n: f32| {
            px(std::env::var(key)
                .ok()
                .and_then(|s| s.parse().ok())
                .unwrap_or(n))
        };
        let bounds = Bounds::centered(
            None,
            size(dim("FIELD_WIDTH", 1120.), dim("FIELD_HEIGHT", 760.)),
            cx,
        );
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                window_min_size: Some(size(px(960.), px(540.))),
                titlebar: Some(TitlebarOptions {
                    title: Some("Field".into()),
                    ..Default::default()
                }),
                ..Default::default()
            },
            |window, cx| {
                let entity = cx.new(|cx| ui::Ui::new(window, cx, args));
                let weak = entity.downgrade();
                window.on_window_should_close(cx, move |_, cx| {
                    weak.update(cx, |ui, cx| {
                        let ok = ui.close();
                        cx.notify();
                        ok
                    })
                    .unwrap_or(true)
                });
                entity
            },
        )
        .unwrap();
        cx.on_window_closed(|cx, _| {
            if cx.windows().is_empty() {
                cx.quit()
            }
        })
        .detach();
        cx.activate(true);
    });
}
#[cfg(test)]
mod tests;
