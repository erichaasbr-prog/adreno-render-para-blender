// SPDX-License-Identifier: GPL-3.0-or-later
//! The few Vulkan structures and calls this program needs, written by hand (no dependencies).
#![allow(non_snake_case, dead_code)]
use std::ffi::{c_char, c_void};

pub type H = *mut c_void; // dispatchable handle
pub type N = u64; // non-dispatchable handle
pub type P = *const c_void;

#[link(name = "kernel32")]
extern "system" {
    pub fn LoadLibraryA(n: *const u8) -> H;
    pub fn LoadLibraryW(n: *const u16) -> H;
    pub fn GetProcAddress(m: H, n: *const u8) -> H;
}

macro_rules! st { ($($name:ident { $($f:ident : $t:ty),* $(,)? })*) => { $(#[repr(C)] #[derive(Clone, Copy)] pub struct $name { $(pub $f: $t),* })* } }
st! {
    AppInfo { s: u32, next: P, name: P, ver: u32, engine: P, ever: u32, api: u32 }
    InstCI { s: u32, next: P, flags: u32, app: *const AppInfo, nl: u32, l: P, ne: u32, e: P }
    QueueCI { s: u32, next: P, flags: u32, family: u32, count: u32, prio: *const f32 }
    DevCI { s: u32, next: P, flags: u32, nq: u32, q: *const QueueCI, nl: u32, l: P, ne: u32, e: *const *const c_char, feat: P }
    BdaFeat { s: u32, next: P, on: u32, replay: u32, multi: u32 }
    AsFeat { s: u32, next: P, on: u32, replay: u32, indirect: u32, host: u32, uab: u32 }
    RqFeat { s: u32, next: P, on: u32 }
    QFam { flags: u32, count: u32, ts: u32, g: [u32; 3] }
    MemType { flags: u32, heap: u32 }
    MemHeap { size: u64, flags: u32 }
    MemProps { nt: u32, t: [MemType; 32], nh: u32, h: [MemHeap; 16] }
    MemReq { size: u64, align: u64, bits: u32 }
    BufCI { s: u32, next: P, flags: u32, size: u64, usage: u32, share: u32, nq: u32, q: P }
    AllocFlags { s: u32, next: P, flags: u32, mask: u32 }
    AllocInfo { s: u32, next: P, size: u64, ty: u32 }
    BdaInfo { s: u32, next: P, buf: N }
    AsAddr { s: u32, next: P, a: N }
    TriData { s: u32, next: P, fmt: u32, v: u64, stride: u64, max: u32, ity: u32, i: u64, xf: u64 }
    InstData { s: u32, next: P, ptrs: u32, d: u64 }
    AsGeom { s: u32, next: P, ty: u32, g: GeomU, flags: u32 }
    AsBuild { s: u32, next: P, ty: u32, flags: u32, mode: u32, src: N, dst: N, n: u32, g: *const AsGeom, pp: P, scratch: u64 }
    AsRange { prims: u32, off: u32, first: u32, xf: u32 }
    AsSizes { s: u32, next: P, size: u64, upd: u64, build: u64 }
    AsCI { s: u32, next: P, flags: u32, buf: N, off: u64, size: u64, ty: u32, addr: u64 }
    Inst { m: [f32; 12], idx_mask: u32, sbt_flags: u32, r: u64 }
    ShaderCI { s: u32, next: P, flags: u32, size: usize, code: *const u32 }
    StageCI { s: u32, next: P, flags: u32, stage: u32, module: N, name: P, spec: P }
    CompCI { s: u32, next: P, flags: u32, stage: StageCI, layout: N, base: N, bi: i32 }
    PushRange { stage: u32, off: u32, size: u32 }
    PLayCI { s: u32, next: P, flags: u32, n: u32, sets: *const N, np: u32, push: *const PushRange }
    Bind { b: u32, ty: u32, n: u32, stage: u32, samp: P }
    DslCI { s: u32, next: P, flags: u32, n: u32, b: *const Bind }
    PoolSize { ty: u32, n: u32 }
    DpCI { s: u32, next: P, flags: u32, max: u32, n: u32, sz: *const PoolSize }
    DsAI { s: u32, next: P, pool: N, n: u32, l: *const N }
    BufInfo { buf: N, off: u64, range: u64 }
    WriteAs { s: u32, next: P, n: u32, a: *const N }
    Write { s: u32, next: P, set: N, b: u32, el: u32, n: u32, ty: u32, img: P, buf: *const BufInfo, tex: P }
    CpCI { s: u32, next: P, flags: u32, fam: u32 }
    CbAI { s: u32, next: P, pool: N, level: u32, n: u32 }
    CbBegin { s: u32, next: P, flags: u32, inh: P }
    MemBar { s: u32, next: P, src: u32, dst: u32 }
    Submit { s: u32, next: P, nw: u32, w: P, wm: P, nc: u32, c: *const H, ns: u32, sg: P }
    FenceCI { s: u32, next: P, flags: u32 }
}
st! {
    ImgCI { s: u32, next: P, flags: u32, ty: u32, fmt: u32, ext: [u32; 3], mips: u32, layers: u32, samples: u32, tiling: u32, usage: u32, share: u32, nq: u32, q: P, layout: u32 }
    Sub { aspect: u32, mip: u32, mips: u32, layer: u32, layers: u32 }
    ImgBar { s: u32, next: P, src: u32, dst: u32, old: u32, new: u32, sq: u32, dq: u32, img: N, sub: Sub }
    ImgCopy { off: u64, row: u32, h: u32, aspect: u32, mip: u32, layer: u32, layers: u32, o: [i32; 3], ext: [u32; 3] }
    ViewCI { s: u32, next: P, flags: u32, img: N, ty: u32, fmt: u32, comp: [u32; 4], sub: Sub }
    SampCI { s: u32, next: P, flags: u32, mag: u32, min: u32, mip: u32, addr: [u32; 3], bias: f32, aniso: u32, max_aniso: f32, cmp: u32, op: u32, min_lod: f32, max_lod: f32, border: u32, unnorm: u32 }
    ImgInfo { samp: N, view: N, layout: u32 }
}
#[repr(C)]
#[derive(Clone, Copy)]
pub union GeomU {
    pub t: TriData,
    pub i: InstData,
}
pub type Gipa = unsafe extern "system" fn(H, *const u8) -> H;
#[macro_export]
macro_rules! f { ($get:expr, $h:expr, $n:literal, $($t:ty),* => $r:ty) => {{ let q = $get($h, concat!($n, "\0").as_ptr()); assert!(!q.is_null(), "missing {}", $n); std::mem::transmute::<H, unsafe extern "system" fn($($t),*) -> $r>(q) }} }
