// SPDX-License-Identifier: GPL-3.0-or-later
use crate::dsp::History;
use gpui_kit::gpui::RenderImage;
use std::{
    collections::HashMap,
    sync::{Arc, LazyLock},
};
const COLORS: [[u8; 3]; 21] = [
    [0, 0, 0],
    [0, 0, 82],
    [0, 0, 163],
    [0, 39, 158],
    [0, 76, 153],
    [0, 114, 153],
    [0, 153, 153],
    [0, 171, 142],
    [0, 189, 125],
    [0, 184, 76],
    [0, 179, 30],
    [15, 184, 0],
    [62, 189, 0],
    [110, 194, 0],
    [161, 199, 0],
    [209, 217, 0],
    [235, 210, 0],
    [240, 162, 0],
    [245, 110, 0],
    [250, 56, 0],
    [255, 0, 0],
];
static LUT: LazyLock<Vec<[u8; 4]>> = LazyLock::new(|| {
    (0..=10000)
        .map(|i| {
            let j = (i / 500).min(19);
            let k = (i - j * 500) as f64 / 500.;
            let c = |n: usize| {
                (COLORS[j][n] as f64 * (1. - k) + COLORS[j + 1][n] as f64 * k).round_ties_even()
                    as u8
            };
            [c(2), c(1), c(0), 255]
        })
        .collect()
});
#[derive(Default)]
pub struct Raster {
    pub back: usize,
    pub frozen: Option<Vec<Arc<[f32]>>>,
    end: usize,
    pub image: Option<Arc<RenderImage>>,
    key: Option<(usize, usize, usize, i32, i32, usize, usize)>,
    columns: Vec<(usize, usize)>,
    bins: Vec<usize>,
    rows: Vec<Arc<[f32]>>,
    projected: HashMap<(usize, usize), Vec<f32>>,
    colors: HashMap<(usize, usize, usize, usize), Vec<u8>>,
}
fn project(columns: &[(usize, usize)], w: usize, values: &[f32]) -> Vec<f32> {
    if values.is_empty() {
        return vec![];
    }
    let mut out = vec![f32::NEG_INFINITY; w];
    for &(x, i) in columns {
        out[x] = out[x].max(values[i])
    }
    let mut prev = columns[0].0;
    let a = out[prev];
    out[..prev].fill(a);
    for &(x, _) in columns {
        if x > prev {
            let a = out[prev];
            let delta = out[x] - a;
            for i in prev + 1..x {
                out[i] = a + delta * ((i - prev) as f32 / (x - prev) as f32)
            }
            prev = x
        }
    }
    let b = out[prev];
    out[prev..].fill(b);
    out
}
impl Raster {
    pub fn pause(&mut self, h: &History) {
        if self.frozen.take().is_none() {
            self.end = h.seq.saturating_sub(self.back);
            self.frozen = Some(h.rows.iter().rev().skip(self.back).cloned().collect())
        } else {
            self.back = 0
        }
    }
    pub fn sample(&self, h: &History, x: f64, y: f64) -> Option<(f64, f64, f32)> {
        let (w, height, seconds, ..) = self.key?;
        let col = ((x * w as f64) as usize).min(w - 1);
        let pixel = height - 1 - ((y * height as f64) as usize).min(height - 1);
        let mut a = self.columns.partition_point(|c| c.0 < col);
        let mut b = self.columns.partition_point(|c| c.0 <= col);
        if a == b {
            let hz = 20. * (1000f64.min(h.rate as f64 / 40.)).powf(x);
            a = self
                .columns
                .iter()
                .enumerate()
                .min_by(|(_, l), (_, r)| {
                    (h.centers[l.1] / hz)
                        .ln()
                        .abs()
                        .total_cmp(&(h.centers[r.1] / hz).ln().abs())
                })?
                .0;
            b = a + 1
        }
        let mut first = self.bins.partition_point(|&n| n < pixel);
        let mut last = self.bins.partition_point(|&n| n <= pixel);
        if first == last {
            if first > 0
                && first < self.rows.len()
                && (self.rows[first].is_empty() || self.rows[first - 1].is_empty())
            {
                return None;
            }
            first = ((1. - y) * (seconds * 25) as f64).round_ties_even() as usize;
            last = first + 1
        }
        let mut best = None;
        for age in first..last {
            let row = self.rows.get(age)?;
            for &(_, i) in &self.columns[a..b] {
                let v = *row.get(i)?;
                if best.is_none_or(|(_, _, p)| p < v) {
                    best = Some((h.centers[i], (age + self.back) as f64 * 0.04, v))
                }
            }
        }
        best
    }
    pub fn update(
        &mut self,
        h: &History,
        w: usize,
        height: usize,
        seconds: usize,
        lo: i32,
        hi: i32,
    ) -> Option<Arc<RenderImage>> {
        let seq = if self.frozen.is_some() {
            self.end
        } else {
            h.seq.saturating_sub(self.back)
        };
        let key = (w, height, seconds, lo, hi, h.ppo, h.rate);
        if self.key != Some(key) {
            self.key = Some(key);
            self.projected.clear();
            self.colors.clear();
            let top = 20000f64.min(h.rate as f64 / 2.);
            self.columns = h
                .centers
                .iter()
                .enumerate()
                .filter(|(_, f)| (20.0..=top).contains(*f))
                .map(|(i, f)| {
                    (
                        ((w as f64 * (f / 20.).ln() / (top / 20.).ln()) as usize).min(w - 1),
                        i,
                    )
                })
                .collect()
        } else if self.end == seq && self.image.is_some() {
            return None;
        }
        self.end = seq;
        let span = seconds * 25;
        self.rows = if let Some(f) = &self.frozen {
            f.iter().take(span + 1).cloned().collect()
        } else {
            h.rows
                .iter()
                .rev()
                .skip(self.back)
                .take(span + 1)
                .cloned()
                .collect()
        };
        self.bins = (0..self.rows.len())
            .map(|i| (i * height).saturating_sub(1) / span)
            .collect();
        let mut anchors = vec![];
        let mut i = 0;
        while i < self.rows.len() {
            let mut j = i + 1;
            while j < self.rows.len() && self.bins[j] == self.bins[i] {
                j += 1
            }
            let id = (seq - i, j - i);
            anchors.push((self.bins[i], id));
            self.projected.entry(id).or_insert_with(|| {
                let part = &self.rows[i..j];
                if part.iter().any(|x| x.is_empty()) {
                    return vec![];
                }
                if part.len() == 1 {
                    return project(&self.columns, w, &part[0]);
                }
                let mut vals = part[0].to_vec();
                for row in &part[1..] {
                    for (v, n) in vals.iter_mut().zip(row.iter()) {
                        *v = v.max(*n)
                    }
                }
                project(&self.columns, w, &vals)
            });
            i = j
        }
        self.projected
            .retain(|&(id, _), _| id <= seq && id > seq.saturating_sub(span + 1));
        let mut pixels = vec![0; w * height * 4];
        let used = if height > span {
            ((self.rows.len() as f64 - 0.5) * height as f64 / span as f64).round_ties_even()
                as usize
        } else {
            anchors.len()
        }
        .min(height);
        let mut next = HashMap::new();
        let mut j = 0;
        for y in 0..used {
            while j + 1 < anchors.len() && anchors[j + 1].0 <= y {
                j += 1
            }
            let (ay, a) = anchors[j];
            let (by, b) = anchors.get(j + 1).copied().unwrap_or((ay, a));
            let off = y - ay;
            let step = (by - ay).max(1);
            let id = (a.0, b.0, off, step);
            let line = if height > span {
                self.colors.remove(&id)
            } else {
                None
            }
            .unwrap_or_else(|| {
                let l = &self.projected[&a];
                let r = &self.projected[&b];
                if l.is_empty() || off > 0 && r.is_empty() {
                    return [56, 52, 52, 255].repeat(w);
                }
                let mut buf = Vec::with_capacity(4 * w);
                let scale = 10000. / (hi - lo) as f32;
                let t = off as f32 / step as f32;
                for x in 0..w {
                    let db = if off == 0 || a == b {
                        l[x]
                    } else {
                        l[x] + (r[x] - l[x]) * t
                    };
                    let n = ((db - lo as f32) * scale).round_ties_even() as usize;
                    buf.extend_from_slice(&LUT[n.min(10000)])
                }
                buf
            });
            let start = (height - 1 - y) * w * 4;
            pixels[start..start + w * 4].copy_from_slice(&line);
            if height > span {
                next.insert(id, line);
            }
        }
        self.colors = next;
        let frame =
            image::Frame::new(image::RgbaImage::from_raw(w as u32, height as u32, pixels).unwrap());
        self.image.replace(Arc::new(RenderImage::new(vec![frame])))
    }
}
