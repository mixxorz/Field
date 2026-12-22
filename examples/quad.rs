// SPDX-License-Identifier: GPL-3.0-or-later
// No Field modules. One stock GPUI window, one timer, one process for every case.
use gpui_kit::gpui::*;
use gpui_kit::prelude::FluentBuilder;
use std::{
    cell::Cell,
    rc::Rc,
    sync::Arc,
    time::{Duration, Instant},
};

#[cfg(windows)]
fn cpu_us() -> u64 {
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentProcess() -> *mut std::ffi::c_void;
        fn GetProcessTimes(
            p: *mut std::ffi::c_void,
            c: *mut u64,
            e: *mut u64,
            k: *mut u64,
            u: *mut u64,
        ) -> i32;
    }
    let (mut c, mut e, mut k, mut u) = (0, 0, 0, 0);
    assert_ne!(
        unsafe { GetProcessTimes(GetCurrentProcess(), &mut c, &mut e, &mut k, &mut u) },
        0
    );
    (k + u) / 10
}
#[cfg(not(windows))]
fn cpu_us() -> u64 {
    0
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Case {
    Idle,
    Blank,
    DivFill,
    Full,
    Quarter,
    Sixteenth,
    Tiles4,
    Tiles256,
    Small256,
    Stack2,
    Sprite,
}
use Case::*;
const CASES: [Case; 11] = [
    Idle, Blank, DivFill, Full, Quarter, Sixteenth, Tiles4, Tiles256, Small256, Stack2, Sprite,
];
const PERIOD: Duration = Duration::from_millis(40);
const RGB: u32 = 0x101113;
struct Probe {
    case: Case,
    paints: Rc<Cell<u64>>,
    tile: Arc<RenderImage>,
}
impl Render for Probe {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        let case = self.case;
        let paints = self.paints.clone();
        let tile = self.tile.clone();
        div()
            .size_full()
            .when(case == DivFill, |d| d.bg(rgb(RGB)))
            .child(
                canvas(
                    |_, _, _| (),
                    move |bounds, _, w, _| {
                        paints.set(paints.get() + 1);
                        let width = f32::from(bounds.size.width);
                        let height = f32::from(bounds.size.height);
                        let rect = |x: f32, y: f32, b: f32, h: f32| {
                            Bounds::new(point(px(x), px(y)), size(px(b), px(h)))
                        };
                        match case {
                            Idle | Blank | DivFill => {}
                            Sprite => w
                                .paint_image(
                                    bounds,
                                    rect(-width / 2., -height / 2., width * 2., height * 2.),
                                    Corners::default(),
                                    tile,
                                    0,
                                    false,
                                )
                                .unwrap(),
                            Stack2 => {
                                w.paint_quad(fill(bounds, rgb(0x090a0b)));
                                w.paint_quad(fill(bounds, rgb(RGB)));
                            }
                            _ => {
                                let n = match case {
                                    Tiles4 => 2,
                                    Tiles256 | Small256 => 16,
                                    _ => 1,
                                };
                                let frac = match case {
                                    Sixteenth => 0.25,
                                    Quarter | Small256 => 0.5,
                                    _ => 1.,
                                };
                                let (b, h) = (width * frac / n as f32, height * frac / n as f32);
                                for i in 0..n {
                                    for j in 0..n {
                                        w.paint_quad(fill(
                                            rect(i as f32 * b, j as f32 * h, b, h),
                                            rgb(RGB),
                                        ));
                                    }
                                }
                            }
                        }
                    },
                )
                .size_full(),
            )
    }
}

fn main() {
    gpui_kit::application().run(|cx|{
    gpui_kit::init(cx);
    cx.open_window(WindowOptions{window_bounds:Some(WindowBounds::Windowed(Bounds::centered(None,size(px(960.),px(640.)),cx))),..Default::default()},|w,cx|{
        println!("ADAPTER {:?} viewport {:?} scale {}",w.gpu_specs(),w.viewport_size(),w.scale_factor());
        cx.new(|cx:&mut Context<Probe>|{
            cx.spawn(async move|me,cx|{
                cx.background_executor().timer(Duration::from_secs(2)).await;
                let mut size_seen=None;
                for pass in 0..2 {
                    for i in 0..CASES.len(){
                        let case=CASES[if pass==0{i}else{CASES.len()-1-i}];
                        me.update(cx,|s,cx|{s.case=case;cx.notify()}).unwrap();
                        cx.background_executor().timer(Duration::from_millis(350)).await;
                        // Read back before warm-up, outside the CPU sampling window.
                        let window=cx.update(|app|app.windows()[0]);
                        let frame=window.update(cx,|_,w,_|w.render_to_image().unwrap()).unwrap();
                        let dims=frame.dimensions();
                        assert_eq!(*size_seen.get_or_insert(dims),dims);
                        let count=frame.pixels().filter(|p|p.0[..3]==[16,17,19]).count();
                        println!("PIXELS {case:?} {dims:?} {count}");
                        let base=Instant::now();
                        let mut first=None;
                        let mut requested=0;
                        for step in 1..=125{
                            let deadline=base+PERIOD*step;
                            let delay=deadline.saturating_duration_since(Instant::now());
                            if !delay.is_zero(){cx.background_executor().timer(delay).await;}
                            if step==25{
                                first=Some((Instant::now(),cpu_us(),me.update(cx,|s,_|s.paints.get()).unwrap()));
                            }
                            if step<125 && case!=Idle{
                                me.update(cx,|_,cx|cx.notify()).unwrap();
                                if step>=25{requested+=1;}
                            }
                        }
                        let (at,cpu,initial)=first.unwrap();
                        let seconds=at.elapsed().as_secs_f64();
                        let us=cpu_us()-cpu;
                        let n=me.update(cx,|s,_|s.paints.get()).unwrap()-initial;
                        println!("RESULT {pass} {case:?} {seconds:.4} {requested} {n} {:.2} {:.3}",us as f64/seconds/10000.,us as f64/1000./n.max(1) as f64);
                    }
                }
                cx.update(|app|app.quit());
            }).detach();
            Probe{case:Idle,paints:Rc::new(Cell::new(0)),tile:Arc::new(RenderImage::new(vec![image::Frame::new(image::RgbaImage::from_pixel(4,4,image::Rgba([19,17,16,255])))]))}
        })
    }).unwrap();
    cx.activate(true);
 });
}
