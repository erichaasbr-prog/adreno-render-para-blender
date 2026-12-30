// SPDX-License-Identifier: GPL-3.0-or-later
//! Every image becomes one 2048 x 2048 sRGB layer with mip levels; the hardware then filters and repeats it.
use crate::vk::ImgCopy;

pub const TS: usize = 2048;

/// Halves an image with a box filter (used while it is at least twice the layer size).
fn halve(src: &[u8], w: usize, h: usize, x2: bool, y2: bool) -> (Vec<u8>, usize, usize) {
    let (nw, nh) = (if x2 { w / 2 } else { w }, if y2 { h / 2 } else { h });
    let (sx, sy) = (1 + x2 as usize, 1 + y2 as usize);
    let mut out = vec![0u8; nw * nh * 4];
    for y in 0..nh { for x in 0..nw { for c in 0..4 {
        let mut s = 0usize;
        for j in 0..sy { for i in 0..sx { s += src[((y * sy + j) * w + x * sx + i) * 4 + c] as usize; } }
        out[(y * nw + x) * 4 + c] = ((s + sx * sy / 2) / (sx * sy)) as u8;
    } } }
    (out, nw, nh)
}

/// RGBA8 mip chain of one image: bilinear resize that wraps around the edges when the image repeats, then averages taken in linear light.
fn mips(src: &[u8], w: usize, h: usize, wrap: bool) -> Vec<Vec<u8>> {
    let (mut own, mut w, mut h) = (std::borrow::Cow::Borrowed(src), w, h);
    while w >= 2 * TS || h >= 2 * TS {
        let (o, a, b) = halve(&own, w, h, w >= 2 * TS, h >= 2 * TS);
        (own, w, h) = (std::borrow::Cow::Owned(o), a, b);
    }
    let src = &own[..];
    let lin: Vec<f32> = (0..256).map(|i| { let c = i as f32 / 255.0; if c <= 0.04045 { c / 12.92 } else { ((c + 0.055) / 1.055).powf(2.4) } }).collect();
    let enc: Vec<u8> = (0..4096).map(|i| { let c = i as f32 / 4095.0; ((if c <= 0.0031308 { c * 12.92 } else { 1.055 * c.powf(1.0 / 2.4) - 0.055 }) * 255.0 + 0.5) as u8 }).collect();
    let mut cur = vec![0u8; TS * TS * 4];
    if w == TS && h == TS { cur.copy_from_slice(src); } else {
        let at = |i: usize, n: usize| if wrap { i % n } else { i.clamp(n, 2 * n - 1) - n }; // indices come n too high, never negative
        for y in 0..TS { for x in 0..TS {
            let (u, v) = ((x as f32 + 0.5) * w as f32 / TS as f32 - 0.5 + w as f32, (y as f32 + 0.5) * h as f32 / TS as f32 - 0.5 + h as f32);
            let (x0, y0, fx, fy) = (u as usize, v as usize, u.fract(), v.fract());
            for c in 0..4 {
                let g = |a: usize, b: usize| src[(at(b, h) * w + at(a, w)) * 4 + c] as f32;
                cur[(y * TS + x) * 4 + c] = ((g(x0, y0) * (1.0 - fx) + g(x0 + 1, y0) * fx) * (1.0 - fy) + (g(x0, y0 + 1) * (1.0 - fx) + g(x0 + 1, y0 + 1) * fx) * fy + 0.5) as u8;
            }
        } }
    }
    let mut out = vec![cur];
    let mut n = TS;
    while n > 1 {
        let (p, m) = (out.last().unwrap(), n / 2);
        let mut q = vec![0u8; m * m * 4];
        for y in 0..m { for x in 0..m {
            // colour weighted by opacity: the holes of a woven texture must not darken its threads
            let t = [(2 * y * n + 2 * x) * 4, (2 * y * n + 2 * x + 1) * 4, ((2 * y + 1) * n + 2 * x) * 4, ((2 * y + 1) * n + 2 * x + 1) * 4];
            let w = t.map(|i| p[i + 3] as f32 + 0.01);
            let (o, s) = ((y * m + x) * 4, w[0] + w[1] + w[2] + w[3]);
            for c in 0..3 { q[o + c] = enc[((0..4).map(|k| lin[p[t[k] + c] as usize] * w[k]).sum::<f32>() / s * 4095.0 + 0.5) as usize]; }
            q[o + 3] = ((t.iter().map(|&i| p[i + 3] as usize).sum::<usize>() + 2) / 4) as u8;
        } }
        out.push(q);
        n = m;
    }
    out
}

/// table: 4 x u32 per image (first texel, width, height, 1 when it never repeats). Returns the upload buffer, its copy regions and the layer count (at least 1).
pub fn load(table: &[u8], texels: &[u8]) -> (Vec<u8>, Vec<ImgCopy>, u32) {
    let td = |i: usize| u32::from_le_bytes(table[i * 4..i * 4 + 4].try_into().unwrap()) as usize;
    let mut jobs: Vec<(Vec<u8>, usize, usize, bool)> = (0..table.len() / 16).map(|l| { let (o, w, h) = (td(l * 4), td(l * 4 + 1), td(l * 4 + 2)); (texels[o * 4..(o + w * h) * 4].to_vec(), w, h, td(l * 4 + 3) == 0) }).collect();
    if jobs.is_empty() { jobs.push((vec![255; 4], 1, 1, true)); }
    let n = jobs.len();
    let (next, done) = (std::sync::atomic::AtomicUsize::new(0), std::sync::Mutex::new(vec![vec![]; n]));
    std::thread::scope(|s| for _ in 0..n.min(6) {
        s.spawn(|| loop {
            let i = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            if i >= n { break; }
            let m = mips(&jobs[i].0, jobs[i].1, jobs[i].2, jobs[i].3);
            done.lock().unwrap()[i] = m;
        });
    });
    let (mut data, mut regions): (Vec<u8>, Vec<ImgCopy>) = (vec![], vec![]);
    for (l, chain) in done.into_inner().unwrap().into_iter().enumerate() {
        for (k, q) in chain.into_iter().enumerate() {
            let e = (TS >> k) as u32;
            regions.push(ImgCopy { off: data.len() as u64, row: 0, h: 0, aspect: 1, mip: k as u32, layer: l as u32, layers: 1, o: [0; 3], ext: [e, e, 1] });
            data.extend_from_slice(&q);
        }
    }
    (data, regions, n as u32)
}
