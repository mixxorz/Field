// SPDX-License-Identifier: GPL-3.0-or-later
use crate::{audio::Device, dsp::*};
use anyhow::{Result, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
};
pub fn identity(d: &Device, ch: usize) -> String {
    // The original QSettings key used Python's ensure_ascii and default separators.
    let mut name = String::new();
    for c in json!(d.name).to_string().encode_utf16() {
        if c > 126 {
            name.push_str(&format!("\\u{c:04x}"))
        } else {
            name.push(c as u8 as char)
        }
    }
    format!(
        "{:x}",
        Sha256::digest(format!("[{name}, {ch}, {}]", d.rate))
    )
}
fn legacy(text: &str) -> Value {
    let mut data = json!({});
    let mut prefix = String::new();
    for line in text.lines() {
        if let Some(k) = line.strip_prefix('[').and_then(|x| x.strip_suffix(']')) {
            prefix = if k == "General" {
                String::new()
            } else {
                format!("{k}/")
            };
            continue;
        }
        if let Some((k, v)) = line.split_once('=') {
            let unquoted = v
                .trim()
                .strip_prefix('"')
                .and_then(|x| x.strip_suffix('"'))
                .unwrap_or(v);
            let mut s = String::new();
            let mut chars = unquoted.chars();
            while let Some(c) = chars.next() {
                if c == '\\' {
                    if let Some(next) = chars.next() {
                        s.push(next)
                    }
                } else {
                    s.push(c)
                }
            }
            if let Ok(value) = serde_json::from_str(&s) {
                data[format!("{prefix}{k}")] = value
            }
        }
    }
    data
}
pub struct Settings {
    pub data: Value,
    path: Option<PathBuf>,
}
impl Settings {
    pub fn load(smoke: bool) -> Result<Self> {
        if smoke {
            return Ok(Self::new(json!({})));
        }
        let dir = if cfg!(windows) {
            dirs::config_dir()
        } else {
            std::env::var_os("XDG_CONFIG_HOME")
                .map(PathBuf::from)
                .or_else(|| dirs::home_dir().map(|p| p.join(".config")))
        }
        .ok_or(anyhow::anyhow!("No settings directory"))?
        .join("Field Audio");
        Self::from_dir(&dir)
    }
    pub(crate) fn from_dir(dir: &Path) -> Result<Self> {
        let path = dir.join("Field.json");
        let old = dir.join("Field.ini");
        let data = if path.exists() {
            serde_json::from_slice(&fs::read(&path)?)?
        } else if old.exists() {
            legacy(&fs::read_to_string(old)?)
        } else {
            json!({})
        };
        ensure!(data.is_object(), "Invalid Field settings");
        let mut s = Self::new(data);
        s.path = Some(path);
        Ok(s)
    }
    pub fn new(mut data: Value) -> Self {
        let old = data["plot"].is_object();
        if !old {
            data["plot"] = json!({})
        }
        let p = &mut data["plot"];
        for (k, v) in [("Axis", "Log"), ("Style", "Bars"), ("Scale", "Calibrated")] {
            if !p[k].is_string() {
                p[k] = json!(v)
            }
        }
        let top = p["Top dBFS"]
            .as_i64()
            .filter(|v| (-80..=30).contains(v))
            .unwrap_or(0);
        let bottom = top
            - 8 * p["Grid dB"]
                .as_i64()
                .filter(|v| (3..=15).contains(v))
                .unwrap_or(10);
        p["Top dBFS"] = json!(top);
        p["Bottom dBFS"] = json!(
            p["Bottom dBFS"]
                .as_i64()
                .filter(|v| (-200..top).contains(v))
                .unwrap_or(bottom)
        );
        if !p["SPL baseline"].is_array() {
            p["SPL baseline"] = json!([top, bottom])
        }
        if !matches!((p["Floor"].as_i64(),p["Ceiling"].as_i64()),(Some(l),Some(h)) if l>=-150&&h<=10&&l<h)
        {
            p["Floor"] = json!(if old { -90 } else { -66 });
            p["Ceiling"] = json!(if old { -20 } else { -30 })
        }
        if !matches!(p["History s"].as_i64(), Some(1..=300)) {
            p["History s"] = json!(4)
        }
        data["meterLayout"] = json!(
            data["meterLayout"]
                .as_u64()
                .or(data["count"].as_u64())
                .unwrap_or(2)
                .min(5)
        );
        for (k, d) in [
            ("avg", 0),
            ("band", 1),
            ("specPPO", 0),
            ("alarm", 0),
            ("rtaPeakHold", 0),
            ("rtaPeakDuration", 1),
        ] {
            if !data[k].is_number() {
                data[k] = json!(d)
            }
        }
        let mut slots = defaults();
        if let Some(saved) = data["slots"].as_array() {
            for (s, v) in slots.iter_mut().zip(saved) {
                if let Ok(slot) = serde_json::from_value::<Slot>(v.clone()) {
                    if CURVES.contains(&slot.0.as_str())
                        && MODES.contains(&slot.1.as_str())
                        && (1..=120).contains(&slot.2)
                    {
                        *s = slot
                    }
                }
            }
        }
        data["slots"] = json!(slots);
        Self { data, path: None }
    }
    pub fn idx(&self, key: &str) -> usize {
        self.data[key].as_u64().unwrap_or_default() as usize
    }
    pub fn slots(&self) -> Vec<Slot> {
        // Hidden slots keep integrating while the layout changes.
        serde_json::from_value(self.data["slots"].clone()).unwrap()
    }
    pub fn visible_meters(&self) -> usize {
        1 + self.idx("meterLayout").min(5)
    }
    pub fn bounds(&self, offset: Option<f64>) -> (f64, f64, bool) {
        let p = &self.data["plot"];
        if let Some(o) = offset.filter(|_| p["Scale"] == "Calibrated") {
            for (k, add) in [("SPL range", 0.), ("SPL baseline", o)] {
                if let (Some(t), Some(b)) = (p[k][0].as_f64(), p[k][1].as_f64()) {
                    if t - b >= 0.999 {
                        return (t + add, b + add, true);
                    }
                }
            }
        }
        (
            p["Top dBFS"].as_f64().unwrap(),
            p["Bottom dBFS"].as_f64().unwrap(),
            false,
        )
    }
    pub fn save(&self) -> Result<()> {
        if let Some(p) = &self.path {
            let dir = p.parent().unwrap();
            fs::create_dir_all(dir)?;
            let file = tempfile::NamedTempFile::new_in(dir)?;
            serde_json::to_writer_pretty(&file, &self.data)?;
            file.as_file().sync_all()?;
            file.persist(p)?;
        }
        Ok(())
    }
}
