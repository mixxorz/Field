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
    blocks: HashMap<usize, Vec<f32>>,
    projected: HashMap<(usize, usize), Vec<f32>>,
    colors: HashMap<(usize, usize, usize), Vec<u8>>,
}
// Max is associative for the finite dB readings in History. Reuse only
// whole, sequence-aligned blocks inside a pixel. Partial edges stay exact.
// Gaps are checked before pooling. The cursor always uses the raw rows.
fn peaks(values: &mut [f32], row: &[f32]) {
    for (v, &n) in values.iter_mut().zip(row) {
        *v = if n > *v { n } else { *v };
    }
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
        let span = seconds * 25;
        // The endpoint can remain fixed while the oldest rewound row
        // falls out of the ring. Only a paused snapshot owns those samples.
        let count = self
            .frozen
            .as_ref()
            .map_or_else(|| h.rows.len().saturating_sub(self.back), Vec::len)
            .min(span + 1);
        let key = (w, height, seconds, lo, hi, h.ppo, h.rate);
        if self.key != Some(key) {
            self.key = Some(key);
            self.projected.clear();
            self.colors.clear();
            self.blocks.clear();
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
        } else if self.end == seq && self.rows.len() == count && self.image.is_some() {
            return None;
        }
        let advance = seq.saturating_sub(self.end);
        self.end = seq;
        if let Some(f) = &self.frozen {
            self.rows = f.iter().take(span + 1).cloned().collect();
        } else if advance > 0
            && advance < count
            && self.rows.len() >= count - advance
            && Arc::ptr_eq(
                &self.rows[0],
                &h.rows[h.rows.len() - self.back - advance - 1],
            )
        {
            // Normal scrolling leaves the prior samples in order. Move their
            // handles instead of cloning and dropping up to 7,501 Arcs.
            self.rows.truncate(count - advance);
            self.rows
                .extend(h.rows.iter().rev().skip(self.back).take(advance).cloned());
            self.rows.rotate_right(advance);
        } else {
            self.rows = h
                .rows
                .iter()
                .rev()
                .skip(self.back)
                .take(count)
                .cloned()
                .collect();
        }
        self.bins.clear();
        self.bins
            .extend((0..self.rows.len()).map(|i| (i * height).saturating_sub(1) / span));
        // When a screen row combines multiple samples, advancing one sample
        // shifts every group boundary. Do not retain thousands of obsolete
        // full-width projections until the history ring wraps.
        if span >= 2 * height {
            self.projected.clear();
        }
        self.blocks
            .retain(|&id, _| id <= seq && id > seq.saturating_sub(count));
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
                const BLOCK: usize = 8;
                let mut k = 1;
                while k < part.len() {
                    let newest = id.0 - k;
                    if newest % BLOCK == 0 && k + BLOCK <= part.len() {
                        let block = self.blocks.entry(newest).or_insert_with(|| {
                            let mut v = part[k].to_vec();
                            for row in &part[k + 1..k + BLOCK] {
                                peaks(&mut v, row);
                            }
                            v
                        });
                        peaks(&mut vals, block);
                        k += BLOCK;
                    } else {
                        peaks(&mut vals, &part[k]);
                        k += 1;
                    }
                }
                project(&self.columns, w, &vals)
            });
            i = j
        }
        self.projected
            .retain(|&(id, _), _| id <= seq && id > seq.saturating_sub(span + 1));
        let used = if height > span {
            ((self.rows.len() as f64 - 0.5) * height as f64 / span as f64).round_ties_even()
                as usize
        } else {
            anchors.len()
        }
        .min(height);
        // Adjacent samples can be either floor(height/span) or ceil(height/span)
        // pixels apart as they scroll. Keep both phases until the pair leaves
        // the view. Exact sample rows are independent of this rounding.
        let oldest = seq.saturating_sub(self.rows.len());
        self.colors
            .retain(|&(id, _, _), _| id > oldest && id <= seq);
        let mut pixels = Vec::with_capacity(w * height * 4);
        pixels.resize((height - used) * w * 4, 0);
        let scale = 10000. / (hi - lo) as f32;
        for (j, &(ay, a)) in anchors.iter().enumerate().rev() {
            let (by, b) = anchors.get(j + 1).copied().unwrap_or((used, a));
            let l = &self.projected[&a];
            let r = &self.projected[&b];
            for off in (0..by - ay).rev() {
                let append = |buf: &mut Vec<u8>| {
                    if l.is_empty() || off > 0 && r.is_empty() {
                        for _ in 0..w {
                            buf.extend_from_slice(&[56, 52, 52, 255]);
                        }
                        return;
                    }
                    let t = off as f32 / (by - ay) as f32;
                    let mut write = |db: f32| {
                        let n = ((db - lo as f32) * scale).round_ties_even() as u16;
                        buf.extend_from_slice(&LUT[n.min(10000) as usize])
                    };
                    if off == 0 || a == b {
                        for &v in l {
                            write(v)
                        }
                    } else {
                        for (&v, &next) in l.iter().zip(r) {
                            write(v + (next - v) * t)
                        }
                    }
                };
                if height > span {
                    let id = if off == 0 || a == b {
                        (a.0, 0, 0)
                    } else {
                        (a.0, off, by - ay)
                    };
                    let line = self.colors.entry(id).or_insert_with(|| {
                        let mut line = Vec::with_capacity(w * 4);
                        append(&mut line);
                        line
                    });
                    pixels.extend_from_slice(line);
                } else {
                    append(&mut pixels);
                }
            }
        }
        // Even as the history advances, identical pixels can keep the same
        // GPU atlas entry, for example in sustained silence.
        if self.image.as_ref().is_some_and(|img| {
            img.size(0).width.0 as usize == w && img.as_bytes(0) == Some(&pixels[..])
        }) {
            return None;
        }
        let frame =
            image::Frame::new(image::RgbaImage::from_raw(w as u32, height as u32, pixels).unwrap());
        self.image.replace(Arc::new(RenderImage::new(vec![frame])))
    }
}
