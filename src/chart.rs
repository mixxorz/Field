// SPDX-License-Identifier: GPL-3.0-or-later
use crate::report::{Report, stamp};
use anyhow::{Result, ensure};
use flate2::{Compression, write::ZlibEncoder};
use fontdue::Font;
use image::{Rgb, RgbImage};
use std::{
    fs::File,
    io::{Seek, Write},
    sync::LazyLock,
};
pub const COLORS: [u32; 6] = [0xff8a00, 0x41bdff, 0x71ddaa, 0xcba4ff, 0xff9cb2, 0xf1d35b];
const WHITE: u32 = 0xebe8e4;
pub trait Draw {
    fn text(&mut self, x: f32, y: f32, size: f32, c: u32, s: &str);
    fn line(&mut self, a: (f32, f32), b: (f32, f32), c: u32);
}
pub fn chart(g: &mut impl Draw, r: &Report, w: f32, h: f32, idx: Option<usize>) {
    let rows = &r.all[r.range.clone()];
    let start = rows[0].0;
    let end = rows.last().unwrap().0;
    let span = (end - start).max(0.1);
    let m = &r.meta;
    let field = |key: &str| crate::report::caption(m[key].as_str().unwrap_or_default());
    g.text(18., 10., 17., COLORS[0], &r.title());
    g.text(
        18.,
        36.,
        13.,
        WHITE,
        &format!("{} {} {}", field("device"), field("cal"), field("version")),
    );
    g.text(
        18.,
        58.,
        12.,
        WHITE,
        &format!("{}   —   {}     UTC", stamp(start), stamp(end)),
    );
    g.text(
        18.,
        78.,
        12.,
        WHITE,
        &format!(
            "Gaps {}    Overloads excluded {}    Alarm {} Gray = filling   Red = alarm/overload",
            rows.iter().filter(|v| v.5.starts_with("GAP")).count(),
            rows.iter().filter(|v| v.3).count(),
            m["limit"]
                .as_f64()
                .map(|x| format!("{x} dB SPL"))
                .unwrap_or("off".into())
        ),
    );
    let dh = (h - 127.)
        / if idx.is_some() {
            1.
        } else {
            r.series.len() as f32
        };
    let x = |f: f64| 65. + (w - 98.) * f as f32;
    for (i, s) in r.series.iter().enumerate() {
        if idx.is_some() && idx != Some(i) {
            continue;
        }
        let top = 105. + if idx.is_some() { 0. } else { i as f32 * dh };
        let y = |v: f64| top + 23. + (dh - 34.) * ((s.high - v) / (s.high - s.low)) as f32;
        g.text(18., top, 13., COLORS[i], &s.name);
        g.text(280., top, 12., WHITE, &s.summary);
        for v in [s.low, s.high] {
            g.text(10., y(v) - 6., 11., WHITE, &format!("{v:.1}"));
            g.line((x(0.), y(v)), (x(1.), y(v)), 0x36383b)
        }
        for n in 0..=5 {
            let f = n as f64 / 5.;
            g.line((x(f), y(s.low)), (x(f), y(s.high)), 0x28292c)
        }
        let mut prev = None;
        for &(f, v, new, warm, alarm) in &s.points {
            let pt = (x(f), y(v));
            let c = if alarm {
                0xff5151
            } else if warm {
                0x979aa2
            } else {
                COLORS[i]
            };
            if let Some(old) = prev.filter(|_| !new) {
                g.line(old, pt, c)
            } else {
                g.line(pt, (pt.0 + 1., pt.1), c)
            }
            prev = Some(pt)
        }
        for row in rows {
            if row.3 || !row.5.is_empty() {
                let px = x((row.0 - start) / span);
                g.line(
                    (px, y(s.low)),
                    (px, y(s.high)),
                    if row.3 || row.5.starts_with("GAP") {
                        0xf25757
                    } else {
                        0xaaaaba
                    },
                )
            }
        }
    }
    for n in 0..=5 {
        let f = n as f64 / 5.;
        g.text(
            x(f) - 26.,
            h - 21.,
            11.,
            WHITE,
            &stamp(start + f * span)[11..19],
        )
    }
}
const FONT_DATA: &[u8] = include_bytes!("../fonts/KodeMono.ttf");
static FONT: LazyLock<Font> =
    LazyLock::new(|| Font::from_bytes(FONT_DATA, Default::default()).unwrap());
struct Page(RgbImage);
fn rgb(c: u32) -> Rgb<u8> {
    Rgb([(c >> 16) as u8, (c >> 8) as u8, c as u8])
}
impl Draw for Page {
    fn text(&mut self, x: f32, y: f32, size: f32, c: u32, s: &str) {
        let mut x = x * 2.;
        for ch in s.chars() {
            if x >= 2390. {
                break;
            }
            let (m, bitmap) = FONT.rasterize(ch, size * 2.);
            for (i, &a) in bitmap.iter().enumerate() {
                if a == 0 {
                    continue;
                }
                let xx = x as i32 + m.xmin + (i % m.width) as i32;
                let yy = ((y + size) * 2.) as i32 - m.ymin - m.height as i32 + (i / m.width) as i32;
                if let Some(p) = self.0.get_pixel_mut_checked(xx as u32, yy as u32) {
                    for (b, f) in p.0.iter_mut().zip(rgb(c).0) {
                        *b = ((*b as u32 * (255 - a as u32) + f as u32 * a as u32) / 255) as u8
                    }
                }
            }
            x += m.advance_width
        }
    }
    fn line(&mut self, a: (f32, f32), b: (f32, f32), c: u32) {
        let n = ((a.0 - b.0).abs().max((a.1 - b.1).abs()) * 2.)
            .ceil()
            .max(1.) as usize;
        for j in 0..=n {
            let t = j as f32 / n as f32;
            let x = ((a.0 + (b.0 - a.0) * t) * 2.) as u32;
            let y = ((a.1 + (b.1 - a.1) * t) * 2.) as u32;
            for dx in 0..2 {
                for dy in 0..2 {
                    if let Some(p) = self.0.get_pixel_mut_checked(x + dx, y + dy) {
                        *p = rgb(c)
                    }
                }
            }
        }
    }
}
const EVENTS: usize = 29;
fn draw_page(g: &mut impl Draw, r: &Report, i: usize) {
    if i <= r.series.len() {
        chart(g, r, 1200., 800., i.checked_sub(1))
    } else {
        g.text(20., 10., 16., WHITE, "FIELD EVENTS UTC");
        for (j, s) in r
            .notes
            .iter()
            .skip((i - r.series.len() - 1) * EVENTS)
            .take(EVENTS)
            .enumerate()
        {
            g.text(20., 52. + j as f32 * 25., 13., WHITE, s)
        }
    }
}

// CIDs identify characters, not glyphs. Even if the bundled face lacks a
// glyph, copy/paste and text extraction retain the original Unicode scalar.
#[derive(Default)]
struct PdfPage {
    commands: String,
    chars: std::collections::BTreeMap<char, u16>,
}
fn color(c: u32) -> String {
    let [r, g, b] = rgb(c).0.map(|v| v as f32 / 255.);
    format!("{r:.4} {g:.4} {b:.4}")
}
impl Draw for PdfPage {
    fn text(&mut self, x: f32, y: f32, size: f32, c: u32, s: &str) {
        use std::fmt::Write;
        // Kode Mono advances 600 units per 1000. Fit long session notes.
        let scale = ((1195. - x) / (s.chars().count() as f32 * size * 0.6)).min(1.);
        write!(
            self.commands,
            "{} rg BT /F {size} Tf {scale} 0 0 1 {x} {} Tm <",
            color(c),
            800. - y - size
        )
        .unwrap();
        for ch in s.chars() {
            let next = self.chars.len() + 1;
            let id = *self.chars.entry(ch).or_insert(next as u16);
            write!(self.commands, "{id:04X}").unwrap();
        }
        self.commands.push_str("> Tj ET\n");
    }
    fn line(&mut self, (x, y): (f32, f32), (u, v): (f32, f32), c: u32) {
        use std::fmt::Write;
        writeln!(
            self.commands,
            "{} RG {x:.3} {:.3} m {u:.3} {:.3} l S",
            color(c),
            800. - y,
            800. - v
        )
        .unwrap();
    }
}
impl PdfPage {
    fn maps(&self) -> (Vec<u8>, String) {
        use std::fmt::Write;
        let mut glyphs = vec![0; 2 * (self.chars.len() + 1)];
        let mut cmap = String::from(
            "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n/CMapName /FieldUnicode def /CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n",
        );
        let mut chars = self.chars.iter();
        while chars.len() > 0 {
            writeln!(cmap, "{} beginbfchar", chars.len().min(100)).unwrap();
            for (&ch, &id) in chars.by_ref().take(100) {
                let slot = id as usize * 2;
                glyphs[slot..slot + 2].copy_from_slice(&FONT.lookup_glyph_index(ch).to_be_bytes());
                write!(cmap, "<{id:04X}> <").unwrap();
                for u in ch.encode_utf16(&mut [0; 2]) {
                    write!(cmap, "{u:04X}").unwrap()
                }
                cmap.push_str(">\n");
            }
            cmap.push_str("endbfchar\n");
        }
        cmap.push_str("endcmap CMapName currentdict /CMap defineresource pop end end");
        (glyphs, cmap)
    }
}
pub fn export(r: &Report, f: &mut File, ext: &str) -> Result<()> {
    if ext == "png" {
        let mut g = Page(RgbImage::from_pixel(2400, 1600, rgb(0x101113)));
        draw_page(&mut g, r, 0);
        g.0.write_to(f, image::ImageFormat::Png)?;
        return Ok(());
    }
    ensure!(ext == "pdf", "Unknown format");
    let count = 1 + r.series.len() + r.notes.len().div_ceil(EVENTS);
    writeln!(f, "%PDF-1.4")?;
    let mut offsets = vec![];
    let mut object = |dict: String, stream: Option<&[u8]>| -> Result<()> {
        offsets.push(f.stream_position()?);
        write!(f, "{} 0 obj\n<< {dict}", offsets.len())?;
        if let Some(s) = stream {
            write!(f, " /Length {} >>\nstream\n", s.len())?;
            f.write_all(s)?;
            writeln!(f, "\nendstream")?
        } else {
            writeln!(f, " >>")?
        }
        writeln!(f, "endobj")?;
        Ok(())
    };
    object("/Type /Catalog /Pages 2 0 R".into(), None)?;
    // Objects 1–2 are the catalog and page tree. Each page owns two
    // objects. A single embedded TrueType font follows the page streams.
    let font = 3 + count * 2;
    let kids = (0..count)
        .map(|i| format!("{} 0 R ", 3 + i * 2))
        .collect::<String>();
    object(format!("/Type /Pages /Kids [{kids}] /Count {count}"), None)?;
    let mut page = PdfPage::default();
    for i in 0..count {
        object(
            format!(
                "/Type /Page /Parent 2 0 R /MediaBox [0 0 900 600] /Resources << /Font << /F {font} 0 R >> >> /Contents {} 0 R",
                4 + i * 2
            ),
            None,
        )?;
        page.commands.clear();
        page.commands
            .push_str("0.75 0 0 0.75 0 0 cm 0.06275 0.06667 0.07451 rg 0 0 1200 800 re f\n");
        draw_page(&mut page, r, i);
        ensure!(
            page.chars.len() <= 65535,
            "Too many distinct characters for the PDF font"
        );
        let mut z = ZlibEncoder::new(Vec::new(), Compression::fast());
        z.write_all(page.commands.as_bytes())?;
        object("/Filter /FlateDecode".into(), Some(&z.finish()?))?;
    }
    let (glyphs, cmap) = page.maps();
    object(
        format!(
            "/Type /Font /Subtype /Type0 /BaseFont /KodeMono-Regular /Encoding /Identity-H /DescendantFonts [{} 0 R] /ToUnicode {} 0 R",
            font + 1,
            font + 5
        ),
        None,
    )?;
    object(
        format!(
            "/Type /Font /Subtype /CIDFontType2 /BaseFont /KodeMono-Regular /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 600 /FontDescriptor {} 0 R /CIDToGIDMap {} 0 R",
            font + 2,
            font + 4
        ),
        None,
    )?;
    object(
        format!(
            "/Type /FontDescriptor /FontName /KodeMono-Regular /Flags 33 /FontBBox [-1180 -500 731 1000] /ItalicAngle 0 /Ascent 980 /Descent -300 /CapHeight 700 /StemV 80 /FontFile2 {} 0 R",
            font + 3
        ),
        None,
    )?;
    object(format!("/Length1 {}", FONT_DATA.len()), Some(FONT_DATA))?;
    object(String::new(), Some(&glyphs))?;
    object(String::new(), Some(cmap.as_bytes()))?;
    let pos = f.stream_position()?;
    let len = offsets.len() + 1;
    writeln!(f, "xref\n0 {len}\n0000000000 65535 f ")?;
    for n in offsets {
        writeln!(f, "{n:010} 00000 n ")?
    }
    writeln!(
        f,
        "trailer\n<< /Size {len} /Root 1 0 R >>\nstartxref\n{pos}\n%%EOF"
    )?;
    Ok(())
}
