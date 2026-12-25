// SPDX-License-Identifier: GPL-3.0-or-later
//! PortAudio is confined to disposable native child processes. A hung ASIO
//! probe never owns the regular host, the window, or the next stream's queue.
use crate::dsp::RATES;
use anyhow::{Context, Result, bail, ensure};
use crossbeam_channel::{Receiver, Sender, bounded};
use libloading::Library;
use serde::{Deserialize, Serialize};
use std::{
    ffi::{CStr, c_char, c_int, c_ulong, c_void},
    io::{BufRead, BufReader, Read, Write},
    process::{Command, Stdio},
    ptr, thread,
    time::{Duration, Instant},
};
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Device {
    pub name: String,
    pub index: i32,
    pub rate: usize,
    pub channels: usize,
    pub asio: bool,
}
impl Device {
    // A display placeholder while scanning or when the saved device is absent.
    // The engine needs a valid rate, but zero channels makes this non-selectable.
    pub fn unselected() -> Self {
        Self {
            name: "Select input…".into(),
            index: -2,
            rate: 48000,
            channels: 0,
            asio: false,
        }
    }
    pub fn demo() -> Self {
        Self {
            name: "Demo signal synthetic".into(),
            index: -1,
            rate: 48000,
            channels: 1,
            asio: false,
        }
    }
    pub fn supported(&self) -> bool {
        RATES.contains(&self.rate) && self.channels > 0
    }
}
#[repr(C)]
struct Info {
    version: c_int,
    name: *const c_char,
    host: c_int,
    inputs: c_int,
    outputs: c_int,
    low: f64,
    out: f64,
    high: f64,
    ho: f64,
    rate: f64,
}
#[repr(C)]
struct Host {
    version: c_int,
    kind: c_int,
    name: *const c_char,
    count: c_int,
    input: c_int,
    output: c_int,
}
#[repr(C)]
struct Params {
    index: c_int,
    count: c_int,
    format: c_ulong,
    latency: f64,
    host: *mut c_void,
}
#[repr(C)]
struct Asio {
    size: c_ulong,
    kind: c_int,
    version: c_ulong,
    flags: c_ulong,
    selector: *mut c_int,
}
#[repr(C)]
struct Timing {
    adc: f64,
    current: f64,
    dac: f64,
}
type Stream = *mut c_void;
type Callback = unsafe extern "C" fn(
    *const f32,
    *mut c_void,
    c_ulong,
    *const Timing,
    c_ulong,
    *mut c_void,
) -> c_int;
struct Capture {
    tx: Sender<Packet>,
    channels: usize,
    ch: usize,
    seq: u64,
    len: usize,
    last: Option<Instant>,
    origin: f64,
    prev: Option<(f64, f64, Vec<f32>)>,
}
pub struct Packet {
    pub seq: u64,
    pub origin: f64,
    pub bad: bool,
    pub samples: Vec<f32>,
}
unsafe extern "C" fn callback(
    input: *const f32,
    _: *mut c_void,
    n: c_ulong,
    clock: *const Timing,
    status: c_ulong,
    user: *mut c_void,
) -> c_int {
    // SAFETY: the worker keeps Capture alive until Pa_CloseStream. PortAudio
    // serializes this stream's callbacks and provides n interleaved frames.
    let c = unsafe { &mut *user.cast::<Capture>() };
    let now = Instant::now();
    c.seq += 1;
    let wait = c
        .last
        .replace(now)
        .map(|v| now.duration_since(v).as_secs_f64())
        .unwrap_or(0.);
    let mut latency = 0.;
    let mut bad = status != 0 || wait > 0.27 || n as usize != c.len || input.is_null();
    let samples = if input.is_null() || n as usize != c.len {
        vec![0.; c.len]
    } else {
        let buf = unsafe { std::slice::from_raw_parts(input, c.len * c.channels) };
        buf.chunks_exact(c.channels)
            .map(|x| x[c.ch])
            .collect::<Vec<_>>()
    };
    if !clock.is_null() {
        let t = unsafe { &*clock };
        if t.adc > 0. && (-0.02..=2.).contains(&(t.current - t.adc)) {
            latency = (t.current - t.adc - 0.02).max(0.);
            if let Some((a, b, x)) = &c.prev {
                bad |= (t.adc - a - 0.02).abs() > 0.059
                    || (t.adc == *a && t.current == *b && x == &samples)
            }
            c.prev = Some((t.adc, t.current, samples.clone()))
        } else {
            c.prev = None
        }
    }
    // Sample time advances by frame count. Only the first callback anchors
    // to UTC. Device clocks are not wall clocks.
    if c.seq == 1 {
        c.origin = crate::report::now() - 0.02 - latency
    } else if bad {
        c.origin += (wait - 0.02).max(0.)
    }
    let _ = c.tx.try_send(Packet {
        seq: c.seq,
        origin: c.origin,
        bad,
        samples,
    });
    0
}
pub fn worker(args: &[String]) -> Result<()> {
    let asio = args[2] == "asio";
    let path = if cfg!(target_os = "windows") {
        std::env::current_exe()?.with_file_name(if asio {
            "FieldASIO.dll"
        } else {
            "portaudio.dll"
        })
    } else if cfg!(target_os = "macos") {
        std::env::current_exe()?.with_file_name("libportaudio.2.dylib")
    } else {
        "libportaudio.so.2".into()
    };
    // SAFETY: fixed library names from the signed bundle/system, declarations
    // match portaudio.h and pa_asio.h. No library handle leaves the worker.
    unsafe {
        let lib = Library::new(path)?;
        macro_rules! pa{($name:ident,($($ty:ty),*)->$ret:ty)=>{*lib.get::<unsafe extern "C" fn($($ty),*)->$ret>(stringify!($name).as_bytes())?}}
        let init = pa!(Pa_Initialize,()->c_int);
        let term = pa!(Pa_Terminate,()->c_int);
        let count = pa!(Pa_GetDeviceCount,()->c_int);
        let info = pa!(Pa_GetDeviceInfo,(c_int)->*const Info);
        let host = pa!(Pa_GetHostApiInfo,(c_int)->*const Host);
        let msg = pa!(Pa_GetErrorText,(c_int)->*const c_char);
        let check = |n: i32| -> Result<()> {
            ensure!(n >= 0, "{}", CStr::from_ptr(msg(n)).to_string_lossy());
            Ok(())
        };
        check(init())?;
        let mut devices = vec![];
        let total = count();
        check(total)?;
        for index in 0..total {
            let Some(d) = info(index).as_ref() else {
                continue;
            };
            let Some(h) = host(d.host).as_ref() else {
                continue;
            };
            if (h.kind == 3) != asio || (!asio && d.inputs <= 0) {
                continue;
            }
            let name = format!(
                "{} / {}",
                CStr::from_ptr(h.name).to_string_lossy(),
                CStr::from_ptr(d.name).to_string_lossy()
            );
            devices.push(Device {
                name,
                index,
                rate: if d.rate.fract() == 0. {
                    d.rate as usize
                } else {
                    0
                },
                channels: d.inputs.max(0) as usize,
                asio,
            });
        }
        if args.len() == 3 {
            if asio {
                let hosts = pa!(Pa_GetHostApiCount,()->c_int);
                ensure!(
                    (0..hosts()).any(|i| host(i).as_ref().is_some_and(|h| h.kind == 3)),
                    "ASIO host unavailable"
                )
            }
            println!("{}", serde_json::to_string(&devices)?);
            term();
            return Ok(());
        }
        let selected: Device = serde_json::from_str(&args[3])?;
        let ch: usize = args[4].parse()?;
        ensure!(
            devices.contains(&selected) && selected.supported() && ch < selected.channels,
            "Device or clock changed. Refresh devices."
        );
        let d = &*info(selected.index);
        let mut channel = ch as i32;
        let mut settings = Asio {
            size: size_of::<Asio>() as _,
            kind: 3,
            version: 1,
            flags: 1,
            selector: &mut channel,
        };
        let mut params = Params {
            index: selected.index,
            count: 1,
            format: 1,
            latency: d.low,
            host: if asio {
                ptr::from_mut(&mut settings).cast()
            } else {
                ptr::null_mut()
            },
        };
        let rate = selected.rate as f64;
        let supported = pa!(Pa_IsFormatSupported,(*const Params,*const Params,f64)->c_int);
        if !asio {
            let mut found = false;
            for n in [ch + 1, (ch + 1).max(2), selected.channels] {
                if n > selected.channels {
                    continue;
                }
                params.count = n as i32;
                if supported(&params, ptr::null(), rate) == 0 {
                    found = true;
                    break;
                }
            }
            ensure!(
                found,
                "Unsupported channel layout. Check interface settings."
            );
        }
        let open = pa!(Pa_OpenStream,(*mut Stream,*const Params,*const Params,f64,c_ulong,c_ulong,Callback,*mut c_void)->c_int);
        let start = pa!(Pa_StartStream,(Stream)->c_int);
        let abort = pa!(Pa_AbortStream,(Stream)->c_int);
        let close = pa!(Pa_CloseStream,(Stream)->c_int);
        let (tx, rx) = bounded(160);
        let mut capture = Box::new(Capture {
            tx,
            channels: params.count as usize,
            ch: if asio { 0 } else { ch },
            len: selected.rate / 50,
            seq: 0,
            last: None,
            origin: 0.,
            prev: None,
        });
        let mut stream = ptr::null_mut();
        for latency in [d.low, d.high] {
            params.latency = latency;
            let result = open(
                &mut stream,
                &params,
                ptr::null(),
                rate,
                capture.len as _,
                0,
                callback,
                ptr::from_mut(&mut *capture).cast(),
            );
            if result == 0 {
                break;
            }
            if latency == d.high {
                check(result)?
            }
        }
        let result = (|| -> Result<()> {
            check(start(stream))?;
            let mut out = std::io::stdout().lock();
            writeln!(out, "READY")?;
            out.flush()?;
            let (stop, halt) = bounded(1);
            thread::spawn(move || {
                let _ = std::io::stdin().read_exact(&mut [0]);
                let _ = stop.send(());
            });
            loop {
                crossbeam_channel::select! {
                recv(halt)->_=>break,
                recv(rx)->item=>{
                let p=item?;
                out.write_all(&p.seq.to_le_bytes())?;out.write_all(&p.origin.to_le_bytes())?;out.write_all(&[p.bad as u8])?;
                out.write_all(std::slice::from_raw_parts(p.samples.as_ptr().cast(),p.samples.len()*4))?;out.flush()?;
                }}
            }
            Ok(())
        })();
        abort(stream);
        close(stream);
        term();
        result
    }
}
fn command(asio: bool) -> Result<Command> {
    let mut c = Command::new(std::env::current_exe()?);
    c.args(["--audio-worker", if asio { "asio" } else { "regular" }])
        .stdout(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x08000000);
    }
    Ok(c)
}
pub fn scan(asio: bool) -> Receiver<Result<Vec<Device>>> {
    let (tx, rx) = bounded(1);
    thread::spawn(move || {
        let _ = tx.send((|| -> Result<Vec<Device>> {
            let mut child = command(asio)?.spawn()?;
            let mut stream = child.stdout.take().unwrap();
            let (out, input) = bounded(1);
            thread::spawn(move || {
                let mut line = String::new();
                let _ = stream.read_to_string(&mut line);
                let _ = out.send(line);
            });
            let res = input.recv_timeout(Duration::from_secs(20));
            if res.is_err() {
                let _ = child.kill();
            }
            let _ = child.wait();
            let line = res.context("Driver scan timed out")?;
            if line.starts_with("ERROR") {
                bail!("{}", line.trim())
            }
            let devices: Vec<Device> =
                serde_json::from_str(&line).context("Driver discovery failed")?;
            #[cfg(windows)]
            if asio && devices.is_empty() {
                let mut devices = devices;
                devices.push(Device {
                    name: registration_hint().into(),
                    index: i32::MAX,
                    rate: 0,
                    channels: 0,
                    asio: true,
                });
                return Ok(devices);
            }
            Ok(devices)
        })());
    });
    rx
}
pub struct Input {
    pub rx: Receiver<Packet>,
    pub state: Receiver<Result<()>>,
    _stop: Sender<()>,
}
impl Input {
    pub fn open(d: Device, ch: usize) -> Self {
        let (tx, rx) = bounded(160);
        let (signal, state) = bounded(2);
        let (stop, done) = bounded(1);
        thread::spawn(move || {
            let result = (|| -> Result<()> {
                let mut child = command(d.asio)?
                    .args([serde_json::to_string(&d)?, ch.to_string()])
                    .stdin(Stdio::piped())
                    .spawn()?;
                let mut pipe = BufReader::new(child.stdout.take().unwrap());
                thread::spawn(move || {
                    let _ = done.recv();
                    drop(child.stdin.take());
                    for _ in 0..50 {
                        if let Ok(Some(_)) = child.try_wait() {
                            return;
                        }
                        thread::sleep(Duration::from_millis(20))
                    }
                    let _ = child.kill();
                    let _ = child.wait();
                });
                let mut line = String::new();
                pipe.read_line(&mut line)?;
                ensure!(
                    line.trim() == "READY",
                    "Could not open input. {}",
                    line.trim()
                );
                let _ = signal.send(Ok(()));
                loop {
                    let mut head = [0; 17];
                    pipe.read_exact(&mut head).context("Input driver stopped")?;
                    let mut bytes = vec![0; d.rate / 50 * 4];
                    pipe.read_exact(&mut bytes)?;
                    let samples = bytes
                        .chunks_exact(4)
                        .map(|a| f32::from_le_bytes(a.try_into().unwrap()))
                        .collect();
                    let p = Packet {
                        seq: u64::from_le_bytes(head[..8].try_into().unwrap()),
                        origin: f64::from_le_bytes(head[8..16].try_into().unwrap()),
                        bad: head[16] != 0,
                        samples,
                    };
                    if let Err(crossbeam_channel::TrySendError::Disconnected(_)) = tx.try_send(p) {
                        break;
                    }
                }
                Ok(())
            })();
            if let Err(err) = result {
                let _ = signal.send(Err(err));
            }
        });
        Self {
            rx,
            state,
            _stop: stop,
        }
    }
}

#[cfg(windows)]
pub fn registration_hint() -> &'static str {
    // Query only the machine-wide ASIO registration views, without activating a COM class.
    use std::os::windows::process::CommandExt;
    for (view, hint) in [
        ("/reg:64", "64-bit ASIO registered but unavailable"),
        ("/reg:32", "Only 32-bit ASIO registered"),
    ] {
        let Some(root) = std::env::var_os("SystemRoot") else {
            break;
        };
        let query = Command::new(std::path::PathBuf::from(root).join("System32/reg.exe"))
            .args(["query", r"HKLM\SOFTWARE\ASIO", view])
            .creation_flags(0x08000000)
            .output();
        if let Ok(result) = query {
            if result.status.success()
                && String::from_utf8_lossy(&result.stdout)
                    .lines()
                    .any(|s| s.starts_with(r"HKEY_LOCAL_MACHINE\SOFTWARE\ASIO\"))
            {
                return hint;
            }
        }
    }
    "No ASIO drivers found"
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn soundgrid_and_callback_clock() {
        for (channels, ch) in [(44, 43), (128, 127), (1, 0)] {
            let (tx, rx) = bounded(10);
            let mut c = Capture {
                tx,
                channels,
                ch,
                seq: 0,
                len: 960,
                last: None,
                origin: 0.,
                prev: None,
            };
            let mut samples = vec![0.; channels * 960];
            for x in samples.chunks_mut(channels) {
                x[ch] = 0.25
            }
            let mut send = |adc: f64, current: f64, status| {
                let t = Timing {
                    adc,
                    current,
                    dac: 0.,
                };
                unsafe {
                    callback(
                        samples.as_ptr(),
                        ptr::null_mut(),
                        960,
                        &t,
                        status,
                        ptr::from_mut(&mut c).cast(),
                    )
                };
                rx.recv().unwrap()
            };
            let p = send(0., 0., 0);
            assert!(!p.bad && p.samples.iter().all(|&x| x == 0.25));
            let q = send(100., 100.02, 0);
            assert!(!q.bad && q.origin == p.origin);
            assert!(send(100., 100.02, 0).bad);
            assert!(send(101., 101.02, 0).bad);
            assert!(send(101.02, 101.04, 2).bad);
            assert!(!send(0., 0., 0).bad)
        }
    }
}
