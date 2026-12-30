// SPDX-License-Identifier: GPL-3.0-or-later
//! Path tracer on the Adreno's ray tracing hardware, driven by the Blender add-on.
//! usage: adreno-motor <scene> <out.raw> <width> <height> <samples> [--oidn <folder with OpenImageDenoise.dll>] [--seed n] [--rows n] [--calm] [--pt] [--stdin]
//! out.raw: float RGBA, bottom row first, refreshed while rendering. stdout: DEV, PROG <done> <total> <s>, IMG, DONE, ERR. With --stdin, a line on stdin, or its end, cancels. With --pt, messages are in Portuguese.
//! exit code: 0 done or cancelled, 1 error, 3 the GPU stopped answering (--calm gives it less work at a time)
#![allow(non_snake_case)]
mod denoise;
mod textures;
mod vk;

use std::ffi::{c_char, CStr};
use std::io::Write as _;
use std::mem::{size_of, transmute, zeroed};
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;
use textures::TS;
use vk::*;

static CANCEL: AtomicBool = AtomicBool::new(false);
static LOST: AtomicBool = AtomicBool::new(false); // the GPU stopped: worth another try with less work at a time
static PT: AtomicBool = AtomicBool::new(false); // messages in Portuguese
static SPV: [&[u8]; 7] = [
    include_bytes!("../shaders/spv/1.spv"), include_bytes!("../shaders/spv/2.spv"), include_bytes!("../shaders/spv/3.spv"),
    include_bytes!("../shaders/spv/4.spv"), include_bytes!("../shaders/spv/5.spv"), include_bytes!("../shaders/spv/6.spv"),
    include_bytes!("../shaders/spv/7.spv"),
];
static GGX: &[u8] = include_bytes!("../shaders/ggx.bin");
const LX: u32 = 16;
const LY: u32 = 8; // shader local size
const SLOT: usize = 112; // bytes per path in flight: 7 vec4
/// Room of the uniform buffers (0: not one); index = binding.
const UNIFORM: [usize; 16] = [0, 192, 0, 0, 0, 65536, 0, 0, 0, 0, 0, 0, 0, 0, 0, 65536];

fn tr(en: &'static str, pt: &'static str) -> &'static str { if PT.load(Ordering::Relaxed) { pt } else { en } }
fn say(s: String) {
    let mut o = std::io::stdout();
    if writeln!(o, "{}", s).and_then(|_| o.flush()).is_err() { CANCEL.store(true, Ordering::Relaxed); } // nobody is listening any more
}
fn ck(r: i32, w: &str) {
    if r == -4 || r == 2 { LOST.store(true, Ordering::Relaxed); }
    assert!(r == 0, "{}: {}", w, match r { -1 => tr("the computer is out of memory", "sem memória no computador"), -2 => tr("out of memory for the GPU", "sem memória para a GPU"), -4 => tr("the GPU stopped responding", "a GPU parou de responder"), 2 => tr("the GPU took too long", "a GPU demorou demais"), _ => tr("Vulkan error", "erro do Vulkan") });
}

struct Buf {
    b: N,
    addr: u64,
    p: *mut u8,
}

/// Per triangle, from 9 floats of normals and 9 of texture coordinates: 3 vec4 with the coordinates, 3 packed normals (as pack() in common.glsl).
fn attributes(s: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let (mut coords, mut normals) = (Vec::with_capacity(s.len() / 80 * 48), Vec::with_capacity(s.len() / 80 * 12));
    for t in s.chunks_exact(80) {
        for k in 0..3 {
            let v = [0, 4, 8].map(|i| f32::from_le_bytes(t[k * 12 + i..k * 12 + i + 4].try_into().unwrap()));
            let m = (v[0].abs() + v[1].abs() + v[2].abs()).max(1e-20);
            let (x, y) = (v[0] / m, v[1] / m);
            let e = if v[2] >= 0.0 { [x, y] } else { [(1.0 - y.abs()).copysign(x), (1.0 - x.abs()).copysign(y)] };
            for c in e { normals.extend_from_slice(&((c.clamp(-1.0, 1.0) * 32767.0).round() as i16).to_le_bytes()); }
        }
        coords.extend_from_slice(&t[36..80]);
        coords.extend_from_slice(&[0; 4]);
    }
    (coords, normals)
}

fn main() {
    PT.store(std::env::args().any(|x| x == "--pt"), Ordering::Relaxed);
    std::panic::set_hook(Box::new(|i| {
        let m = i.payload().downcast_ref::<String>().cloned().or(i.payload().downcast_ref::<&str>().map(|x| x.to_string())).unwrap_or_default();
        say(format!("ERR {} ({}:{})", m.replace('\n', " "), i.location().map_or("", |l| l.file()), i.location().map_or(0, |l| l.line())));
    }));
    if std::env::args().any(|x| x == "--stdin") { std::thread::spawn(|| {
        let mut s = String::new();
        let _ = std::io::stdin().read_line(&mut s);
        CANCEL.store(true, Ordering::Relaxed);
    }); }
    if std::panic::catch_unwind(|| unsafe { run() }).is_err() {
        std::process::exit(if LOST.load(Ordering::Relaxed) { 3 } else { 1 });
    }
}

unsafe fn run() {
    let a: Vec<String> = std::env::args().collect();
    assert!(a.len() >= 6, "usage: adreno-motor <scene> <out.raw> <width> <height> <samples>");
    let num = |i: usize| a[i].parse::<u32>().expect(tr("invalid number", "número inválido"));
    let opt = |k: &str| a.iter().position(|x| x == k).and_then(|i| a.get(i + 1)).cloned();
    let (w, h, spp) = (num(3), num(4), num(5).max(1));
    assert!(w <= 65535 && h <= 65535, "{}", tr("the image is too large", "imagem grande demais"));
    let offset: u32 = opt("--seed").map_or(0, |x| x.parse::<u32>().unwrap().wrapping_mul(1 << 20));
    let scene = std::fs::read(&a[1]).expect(tr("could not read the scene", "não consegui ler a cena"));
    assert!(&scene[0..4] == b"ADR1", "{}", tr("unknown scene file", "arquivo de cena desconhecido"));
    let ns = u32::from_le_bytes(scene[4..8].try_into().unwrap()) as usize;
    let mut at = 8 + ns * 8;
    // sections: 0 parameters, 1 triangles, 2 attributes, 3 materials, 4 lights, 5 emitters, 6 node programs, 7 texture table, 8 texels
    let secs: Vec<&[u8]> = (0..ns).map(|i| { let z = u64::from_le_bytes(scene[8 + i * 8..16 + i * 8].try_into().unwrap()) as usize; at += z; &scene[at - z..at] }).collect();
    let par = |i: usize| f32::from_le_bytes(secs[0][i * 4..i * 4 + 4].try_into().unwrap());
    let film_alpha = par(35) as u32;
    let calm = a.iter().any(|x| x == "--calm");

    // ---- device
    let lib = LoadLibraryA(b"vulkan-1.dll\0".as_ptr());
    assert!(!lib.is_null(), "{}", tr("vulkan-1.dll not found", "vulkan-1.dll não encontrada"));
    let gipa: Gipa = transmute(GetProcAddress(lib, b"vkGetInstanceProcAddr\0".as_ptr()));
    let app = AppInfo { s: 0, next: null(), name: null(), ver: 0, engine: null(), ever: 0, api: (1 << 22) | (2 << 12) };
    let mut inst: H = null_mut();
    let ci = InstCI { s: 1, next: null(), flags: 0, app: &app, nl: 0, l: null(), ne: 0, e: null() };
    ck(f!(gipa, null_mut(), "vkCreateInstance", *const InstCI, P, *mut H => i32)(&ci, null(), &mut inst), "vkCreateInstance");
    let mut c = 0u32;
    let en = f!(gipa, inst, "vkEnumeratePhysicalDevices", H, *mut u32, *mut H => i32);
    en(inst, &mut c, null_mut());
    let mut pds = vec![null_mut(); c as usize];
    en(inst, &mut c, pds.as_mut_ptr());
    let props = f!(gipa, inst, "vkGetPhysicalDeviceProperties", H, *mut u8 => ());
    let mut pd: H = null_mut();
    let mut limit = 0usize; // largest storage buffer range the shaders may address
    for &d in &pds {
        let mut b = [0u64; 256]; // VkPhysicalDeviceProperties: the name starts at byte 20
        props(d, b.as_mut_ptr() as *mut u8);
        let name = CStr::from_ptr((b.as_ptr() as *const c_char).add(20)).to_string_lossy().into_owned();
        if name.starts_with("Qualcomm") && pd.is_null() {
            limit = *((b.as_ptr() as *const u8).add(324) as *const u32) as usize; // limits.maxStorageBufferRange
            say(format!("DEV {} | storage range {} MB", name, limit >> 20));
            pd = d;
        }
    }
    assert!(!pd.is_null(), "{}", tr("the Vulkan driver from Qualcomm (Adreno) was not found", "driver Vulkan da Qualcomm (Adreno) não encontrado"));
    let qf = f!(gipa, inst, "vkGetPhysicalDeviceQueueFamilyProperties", H, *mut u32, *mut QFam => ());
    qf(pd, &mut c, null_mut());
    let mut fams: Vec<QFam> = vec![zeroed(); c as usize];
    qf(pd, &mut c, fams.as_mut_ptr());
    let fam = fams.iter().position(|q| q.flags & 2 != 0).unwrap() as u32;

    let stats = std::env::var("STATS").is_ok();
    let rq = RqFeat { s: 1000348013, next: null(), on: 1 };
    let pef = RqFeat { s: 1000269000, next: &rq as *const _ as P, on: 1 };
    let asf = AsFeat { s: 1000150013, next: if stats { &pef as *const _ as P } else { &rq as *const _ as P }, on: 1, replay: 0, indirect: 0, host: 0, uab: 0 };
    let bda = BdaFeat { s: 1000257000, next: &asf as *const _ as P, on: 1, replay: 0, multi: 0 };
    let prio = 1.0f32;
    let q = QueueCI { s: 2, next: null(), flags: 0, family: fam, count: 1, prio: &prio };
    let ext = [c"VK_KHR_acceleration_structure".as_ptr(), c"VK_KHR_ray_query".as_ptr(), c"VK_KHR_deferred_host_operations".as_ptr(), c"VK_KHR_pipeline_executable_properties".as_ptr()];
    let dc = DevCI { s: 3, next: &bda as *const _ as P, flags: 0, nq: 1, q: &q, nl: 0, l: null(), ne: if stats { 4 } else { 3 }, e: ext.as_ptr(), feat: null() };
    let mut dev: H = null_mut();
    let r = f!(gipa, inst, "vkCreateDevice", H, *const DevCI, P, *mut H => i32)(pd, &dc, null(), &mut dev);
    assert!(r != -7, "{}", tr("this GPU or its driver has no hardware ray tracing", "esta GPU ou o driver não tem ray tracing por hardware"));
    ck(r, "vkCreateDevice");
    let gdpa: Gipa = f!(gipa, inst, "vkGetDeviceProcAddr", H, *const u8 => H);
    let mut queue: H = null_mut();
    f!(gdpa, dev, "vkGetDeviceQueue", H, u32, u32, *mut H => ())(dev, fam, 0, &mut queue);
    let mut mp: MemProps = zeroed();
    f!(gipa, inst, "vkGetPhysicalDeviceMemoryProperties", H, *mut MemProps => ())(pd, &mut mp);

    // ---- memory. No buffer may show the shaders more than `limit` bytes (128 MB on the X1-45): the image is rendered in bands that respect it
    let mk = f!(gdpa, dev, "vkCreateBuffer", H, *const BufCI, P, *mut N => i32);
    let req = f!(gdpa, dev, "vkGetBufferMemoryRequirements", H, N, *mut MemReq => ());
    let alloc = f!(gdpa, dev, "vkAllocateMemory", H, *const AllocInfo, P, *mut N => i32);
    let bindm = f!(gdpa, dev, "vkBindBufferMemory", H, N, N, u64 => i32);
    let map = f!(gdpa, dev, "vkMapMemory", H, N, u64, u64, u32, *mut *mut u8 => i32);
    let addr = f!(gdpa, dev, "vkGetBufferDeviceAddress", H, *const BdaInfo => u64);
    let buffer = |size: usize, usage: u32, host: bool| -> Buf {
        let ci = BufCI { s: 12, next: null(), flags: 0, size: size as u64, usage: usage | 0x20000, share: 0, nq: 0, q: null() };
        let (mut b, mut m, mut r): (N, N, MemReq) = (0, 0, zeroed());
        ck(mk(dev, &ci, null(), &mut b), "vkCreateBuffer");
        req(dev, b, &mut r);
        let ok = |want: u32| (0..mp.nt).find(|&i| r.bits >> i & 1 == 1 && mp.t[i as usize].flags & want == want);
        // host: device-local + visible + coherent (+ cached when offered); otherwise device-local
        let ty = if host { ok(1 | 2 | 4 | 8).or(ok(1 | 2 | 4)).or(ok(2 | 4)) } else { ok(1) }.expect("memory type");
        let fl = AllocFlags { s: 1000060000, next: null(), flags: 2, mask: 0 };
        ck(alloc(dev, &AllocInfo { s: 5, next: &fl as *const _ as P, size: r.size, ty }, null(), &mut m), tr("memory", "memória"));
        ck(bindm(dev, b, m, 0), "vkBindBufferMemory");
        let mut p = null_mut();
        if host {
            ck(map(dev, m, 0, u64::MAX, 0, &mut p), "vkMapMemory");
        }
        Buf { b, addr: addr(dev, &BdaInfo { s: 1000244001, next: null(), buf: b }), p }
    };
    let filled = |d: &[u8], usage: u32, least: usize| -> Buf {
        let n = d.len().max(least).max(16);
        let b = buffer(n, usage, true);
        std::ptr::write_bytes(b.p, 0, n);
        std::ptr::copy_nonoverlapping(d.as_ptr(), b.p, d.len());
        b
    };

    // ---- commands
    let (mut cp, mut cb, mut fence): (N, H, N) = (0, null_mut(), 0);
    ck(f!(gdpa, dev, "vkCreateCommandPool", H, *const CpCI, P, *mut N => i32)(dev, &CpCI { s: 39, next: null(), flags: 2, fam }, null(), &mut cp), "pool");
    ck(f!(gdpa, dev, "vkAllocateCommandBuffers", H, *const CbAI, *mut H => i32)(dev, &CbAI { s: 40, next: null(), pool: cp, level: 0, n: 1 }, &mut cb), "cmd");
    ck(f!(gdpa, dev, "vkCreateFence", H, *const FenceCI, P, *mut N => i32)(dev, &FenceCI { s: 8, next: null(), flags: 0 }, null(), &mut fence), "fence");
    let begin = f!(gdpa, dev, "vkBeginCommandBuffer", H, *const CbBegin => i32);
    let end = f!(gdpa, dev, "vkEndCommandBuffer", H => i32);
    let submit = f!(gdpa, dev, "vkQueueSubmit", H, u32, *const Submit, N => i32);
    let wait = f!(gdpa, dev, "vkWaitForFences", H, u32, *const N, u32, u64 => i32);
    let reset = f!(gdpa, dev, "vkResetFences", H, u32, *const N => i32);
    let barrier = f!(gdpa, dev, "vkCmdPipelineBarrier", H, u32, u32, u32, u32, *const MemBar, u32, P, u32, P => ());
    let fail = std::cell::Cell::new(std::env::var("ADRENO_FAIL").map_or(0u32, |v| v.parse().unwrap_or(0))); // for tests: pretends that the n-th submission was lost
    let go = |rec: &dyn Fn()| -> f64 {
        ck(begin(cb, &CbBegin { s: 42, next: null(), flags: 1, inh: null() }), "begin");
        rec();
        ck(end(cb), "end");
        let t = Instant::now();
        ck(submit(queue, 1, &Submit { s: 4, next: null(), nw: 0, w: null(), wm: null(), nc: 1, c: &cb, ns: 0, sg: null() }, fence), "envio à GPU");
        // a sleeping computer or a busy GPU may take long; a hung one is reset by Windows, which ends the wait with an error
        let r = (0..6).map(|_| wait(dev, 1, &fence, 1, 10_000_000_000)).find(|&r| r != 2).unwrap_or(2);
        ck(if fail.get() == 1 { -4 } else { r }, tr("waiting for the GPU", "espera da GPU"));
        fail.set(fail.get().saturating_sub(1));
        ck(reset(dev, 1, &fence), "fence");
        t.elapsed().as_secs_f64()
    };

    // ---- geometry: one structure with three groups (opaque / see-through / no shadow) and, for the shadow rays, another without the last group.
    // Triangles stay in the order of the objects, which the driver's tree depends on (shuffled: 4.7x slower; a structure per group: path rays 40% slower)
    let sizes = f!(gdpa, dev, "vkGetAccelerationStructureBuildSizesKHR", H, u32, *const AsBuild, *const u32, *mut AsSizes => ());
    let mkas = f!(gdpa, dev, "vkCreateAccelerationStructureKHR", H, *const AsCI, P, *mut N => i32);
    let asaddr = f!(gdpa, dev, "vkGetAccelerationStructureDeviceAddressKHR", H, *const AsAddr => u64);
    let build = f!(gdpa, dev, "vkCmdBuildAccelerationStructuresKHR", H, u32, *const AsBuild, *const *const AsRange => ());
    let make = |geoms: &[AsGeom], ty: u32, prims: &[u32]| -> (N, u64) {
        let mut bi = AsBuild { s: 1000150000, next: null(), ty, flags: 4, mode: 0, src: 0, dst: 0, n: geoms.len() as u32, g: geoms.as_ptr(), pp: null(), scratch: 0 };
        let mut z = AsSizes { s: 1000150020, next: null(), size: 0, upd: 0, build: 0 };
        sizes(dev, 1, &bi, prims.as_ptr(), &mut z);
        let store = buffer(z.size as usize, 0x100000, false);
        let scratch = buffer(z.build as usize + 256, 0x20, false);
        ck(mkas(dev, &AsCI { s: 1000150017, next: null(), flags: 0, buf: store.b, off: 0, size: z.size, ty, addr: 0 }, null(), &mut bi.dst), "vkCreateAccelerationStructureKHR");
        bi.scratch = (scratch.addr + 255) & !255;
        let r: Vec<AsRange> = prims.iter().map(|&prims| AsRange { prims, off: 0, first: 0, xf: 0 }).collect();
        let pr: *const AsRange = r.as_ptr();
        go(&|| {
            build(cb, 1, &bi, &pr);
            barrier(cb, 0x0200_0000, 0x0200_0000 | 0x800, 0, 1, &MemBar { s: 46, next: null(), src: 0x40_0000, dst: 0x20_0000 }, 0, null(), 0, null());
        });
        (bi.dst, asaddr(dev, &AsAddr { s: 1000150002, next: null(), a: bi.dst }))
    };
    let t0 = Instant::now();
    let nt = (secs[1].len() / 48) as u32;
    assert!(nt > 0, "{}", tr("the scene has no visible surface", "a cena não tem nenhuma superfície visível"));
    let geo = filled(secs[1], 0x80000 | 0x20, 0);
    let (nopq, nsh) = (par(16) as u32, par(26) as u32);
    let groups: Vec<AsGeom> = [(0, nopq, 1u32), (nopq, nsh - nopq, 2), (nsh, nt - nsh, 2)].iter().map(|&(first, n, flags)| AsGeom { s: 1000150006, next: null(), ty: 0, flags, // 1 opaque, 2 no duplicate candidates
        g: GeomU { t: TriData { s: 1000150005, next: null(), fmt: 106, v: geo.addr + first as u64 * 48, stride: 16, max: (n * 3).max(1) - 1, ity: 1000165000, i: 0, xf: 0 } } }).collect();
    let part = |n: usize, seen: u32| Inst { m: [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0], idx_mask: seen << 24, sbt_flags: 1 << 24, r: make(&groups[..n], 1, &[nopq, nsh - nopq, nt - nsh][..n]).1 }; // seen by: 1 shadow rays, 2 the others
    let inst = if nsh < nt { vec![part(3, 2), part(2, 1)] } else { vec![part(2, 3)] };
    let ibuf = filled(std::slice::from_raw_parts(inst.as_ptr() as *const u8, size_of::<Inst>() * inst.len()), 0x80000, 0);
    let (tlas, _) = make(&[AsGeom { s: 1000150006, next: null(), ty: 2, g: GeomU { i: InstData { s: 1000150004, next: null(), ptrs: 0, d: ibuf.addr } }, flags: 0 }], 0, &[inst.len() as u32]);

    // ---- textures: one 2D array with mip levels, uploaded through a staging buffer
    let (stage_data, regions, layers) = textures::load(secs[7], secs[8]);
    let levels = TS.ilog2() + 1;
    let staging = filled(&stage_data, 1, 0);
    drop(stage_data);
    let (mut img, mut imem, mut view, mut samp): (N, N, N, N) = (0, 0, 0, 0);
    ck(f!(gdpa, dev, "vkCreateImage", H, *const ImgCI, P, *mut N => i32)(dev, &ImgCI { s: 14, next: null(), flags: 0, ty: 1, fmt: 43, ext: [TS as u32, TS as u32, 1], mips: levels, layers, samples: 1, tiling: 0, usage: 6, share: 0, nq: 0, q: null(), layout: 0 }, null(), &mut img), "imagens");
    let mut ir: MemReq = zeroed();
    f!(gdpa, dev, "vkGetImageMemoryRequirements", H, N, *mut MemReq => ())(dev, img, &mut ir);
    let ity = (0..mp.nt).find(|&i| ir.bits >> i & 1 == 1 && mp.t[i as usize].flags & 1 == 1).expect("image memory");
    ck(alloc(dev, &AllocInfo { s: 5, next: null(), size: ir.size, ty: ity }, null(), &mut imem), tr("image memory", "memória das imagens"));
    ck(f!(gdpa, dev, "vkBindImageMemory", H, N, N, u64 => i32)(dev, img, imem, 0), "bind image");
    let sub = Sub { aspect: 1, mip: 0, mips: levels, layer: 0, layers };
    let ibar = f!(gdpa, dev, "vkCmdPipelineBarrier", H, u32, u32, u32, u32, P, u32, P, u32, *const ImgBar => ());
    let copy = f!(gdpa, dev, "vkCmdCopyBufferToImage", H, N, N, u32, u32, *const ImgCopy => ());
    go(&|| {
        let b = |src, dst, old, new| ImgBar { s: 45, next: null(), src, dst, old, new, sq: !0, dq: !0, img, sub };
        ibar(cb, 1, 0x1000, 0, 0, null(), 0, null(), 1, &b(0, 0x1000, 0, 7));
        copy(cb, staging.b, img, 7, regions.len() as u32, regions.as_ptr());
        ibar(cb, 0x1000, 0x800, 0, 0, null(), 0, null(), 1, &b(0x1000, 0x20, 7, 5));
    });
    ck(f!(gdpa, dev, "vkCreateImageView", H, *const ViewCI, P, *mut N => i32)(dev, &ViewCI { s: 15, next: null(), flags: 0, img, ty: 5, fmt: 43, comp: [0; 4], sub }, null(), &mut view), "view");
    ck(f!(gdpa, dev, "vkCreateSampler", H, *const SampCI, P, *mut N => i32)(dev, &SampCI { s: 31, next: null(), flags: 0, mag: 1, min: 1, mip: 1, addr: [0; 3], bias: 0.0, aniso: 0, max_aniso: 1.0, cmp: 0, op: 0, min_lod: 0.0, max_lod: 16.0, border: 0, unnorm: 0 }, null(), &mut samp), "sampler");
    let iinfo = ImgInfo { samp, view, layout: 5 };

    // ---- pipelines, one per stage. bindings: 0 TLAS, 1..=9 scene, 10 colour, 11 path state, 12 counters and lists, 13 denoiser guides, 14 normals, 15 short material table
    const NB: usize = 16;
    let kind = |i: usize| match i { 0 => 1000150000u32, 8 => 1, i if UNIFORM[i] > 0 => 6, _ => 7 }; // descriptor type per binding
    let binds: Vec<Bind> = (0..NB).map(|i| Bind { b: i as u32, ty: kind(i), n: 1, stage: 0x20, samp: null() }).collect();
    let (mut dsl, mut pl, mut dp): (N, N, N) = (0, 0, 0);
    ck(f!(gdpa, dev, "vkCreateDescriptorSetLayout", H, *const DslCI, P, *mut N => i32)(dev, &DslCI { s: 32, next: null(), flags: 0, n: NB as u32, b: binds.as_ptr() }, null(), &mut dsl), "dsl");
    let push = PushRange { stage: 0x20, off: 0, size: 24 };
    ck(f!(gdpa, dev, "vkCreatePipelineLayout", H, *const PLayCI, P, *mut N => i32)(dev, &PLayCI { s: 30, next: null(), flags: 0, n: 1, sets: &dsl, np: 1, push: &push }, null(), &mut pl), "layout");
    #[repr(C)] struct SpecMap { id: u32, off: u32, size: usize }
    #[repr(C)] struct Spec { n: u32, map: *const SpecMap, size: usize, data: *const u32 }
    let known = [(secs[3].len() / 160).max(1) as u32, (secs[4].len() / 16).max(1) as u32, (nopq == nt) as u32]; // materials, vec4 of lights, nothing but opaque triangles
    let maps = [0, 1, 2].map(|i| SpecMap { id: i, off: i * 4, size: 4 });
    let spec = Spec { n: 3, map: maps.as_ptr(), size: 12, data: known.as_ptr() };
    let pipes: Vec<N> = SPV.iter().enumerate().map(|(k, code)| {
        let words: Vec<u32> = code.chunks(4).map(|x| u32::from_le_bytes(x.try_into().unwrap())).collect();
        let (mut sm, mut pipe): (N, N) = (0, 0);
        ck(f!(gdpa, dev, "vkCreateShaderModule", H, *const ShaderCI, P, *mut N => i32)(dev, &ShaderCI { s: 16, next: null(), flags: 0, size: code.len(), code: words.as_ptr() }, null(), &mut sm), "shader");
        let stage = StageCI { s: 18, next: null(), flags: 0, stage: 0x20, module: sm, name: c"main".as_ptr() as P, spec: &spec as *const _ as P };
        ck(f!(gdpa, dev, "vkCreateComputePipelines", H, N, u32, *const CompCI, P, *mut N => i32)(dev, 0, 1, &CompCI { s: 29, next: null(), flags: if stats { 8 } else { 0 }, stage, layout: pl, base: 0, bi: -1 }, null(), &mut pipe), "pipeline");
        if stats {
            #[repr(C)] #[derive(Clone, Copy)] struct Ex { s: u32, next: P, pipe: N, idx: u32 }
            #[repr(C)] #[derive(Clone, Copy)] struct Stat { s: u32, next: P, name: [u8; 256], desc: [u8; 256], fmt: u32, v: u64 }
            let get = f!(gdpa, dev, "vkGetPipelineExecutableStatisticsKHR", H, *const Ex, *mut u32, *mut Stat => i32);
            let ex = Ex { s: 1000269003, next: null(), pipe, idx: 0 };
            let mut c = 0u32;
            get(dev, &ex, &mut c, null_mut());
            let mut st: Vec<Stat> = vec![Stat { s: 1000269004, next: null(), name: [0; 256], desc: [0; 256], fmt: 0, v: 0 }; c as usize];
            get(dev, &ex, &mut c, st.as_mut_ptr());
            let g = |n: &str| st.iter().find(|x| CStr::from_ptr(x.name.as_ptr() as *const c_char).to_string_lossy() == n).map_or(0, |x| x.v);
            say(format!("STAT stage {}: instructions {}, registers {}, scratch {} B, occupancy {} %", k + 1, g("Instruction count all"), g("Overall register footprint per shader instance"), g("Scratch memory usage per shader instance"), g("ALU fiber occupancy percentage")));
        }
        pipe
    }).collect();
    let room = ((limit - 64) / SLOT) as u32 / w;
    let rows = opt("--rows").map_or(if calm { (room / 2).max(LY) } else { room }, |x| x.parse::<u32>().unwrap()).min(room).min(h.div_ceil(LY) * LY) / LY * LY;
    assert!(rows > 0, "{}", tr("the image is too wide", "imagem larga demais"));
    let (slots, bands) = (w * rows, h.div_ceil(rows));
    let sz = [PoolSize { ty: 1000150000, n: bands }, PoolSize { ty: 7, n: 12 * bands }, PoolSize { ty: 6, n: 3 * bands }, PoolSize { ty: 1, n: bands }];
    ck(f!(gdpa, dev, "vkCreateDescriptorPool", H, *const DpCI, P, *mut N => i32)(dev, &DpCI { s: 33, next: null(), flags: 0, max: bands, n: 4, sz: sz.as_ptr() }, null(), &mut dp), "dpool");
    let px = (w * h) as usize;
    let (out, aux) = (buffer(px * 16, 0x20, true), buffer(px * 32, 0x20, true));
    std::ptr::write_bytes(out.p, 0, px * 16);
    std::ptr::write_bytes(aux.p, 0, px * 32);
    let (state, flag, count) = (buffer(slots as usize * SLOT + 16, 0x20 | 2, false), buffer(256, 2, true), buffer(256 + slots as usize * 12, 0x20 | 1 | 2 | 0x100, false)); // paths; "still working", as the program sees it; the same as the GPU sees it, and the lists of slots
    std::ptr::write_bytes(flag.p, 0, 256);
    let (coords, normals) = attributes(secs[2]);
    let hot: Vec<u8> = secs[3].chunks_exact(160).flat_map(|m| {
        let g = |i: usize| f32::from_le_bytes(m[i * 4..i * 4 + 4].try_into().unwrap());
        let (ty, glows) = (g(6), g(6) == 1.0 || g(16).max(g(17)).max(g(18)) > 0.0);
        let bits = (if ty == 2.0 { 2 } else if g(5) > 0.5 { 3 } else { 0 }) + if ty == 3.0 { 4 } else { 0 } + if glows { 8 } else { 0 } + if ty == 1.0 && g(7) > 0.5 { 16 } else { 0 };
        [g(3), g(4), bits as f32, g(39)].map(f32::to_le_bytes).concat()
    }).collect();
    let data: [&[u8]; 16] = [&[], secs[0], secs[1], &coords, secs[3], secs[4], secs[5], secs[6], &[], GGX, &[], &[], &[], &[], &normals, &hot];
    let infos: Vec<BufInfo> = (0..NB).map(|i| {
        assert!(UNIFORM[i] == 0 || data[i].len() <= UNIFORM[i], "{}", if i == 5 { tr("too many lights in the scene", "cena com luzes demais") } else { tr("too many materials in the scene", "cena com materiais demais") });
        let b = match i { 0 | 8 => 0, 2 => geo.b, 10 => out.b, 11 => state.b, 12 => count.b, 13 => aux.b, _ => filled(data[i], if UNIFORM[i] > 0 { 0x10 } else { 0x20 }, UNIFORM[i]).b };
        assert!(data[i].len() <= limit, "{} ({} MB {} {} MB)", tr("the scene is too large for the GPU", "cena grande demais para a GPU"), data[i].len() >> 20, tr("in one table; the limit is", "numa tabela só; o limite é"), limit >> 20);
        BufInfo { buf: b, off: 0, range: if UNIFORM[i] > 0 { UNIFORM[i] as u64 } else { u64::MAX } }
    }).collect();
    let was = WriteAs { s: 1000150007, next: null(), n: 1, a: &tlas };
    let sets: Vec<N> = (0..bands).map(|j| {
    let mut infos = infos.clone();
    for (i, z) in [(10, 16u64), (13, 32)] { // colour and guides: the band's own window
        infos[i].off = (j * slots) as u64 * z;
        infos[i].range = (w * rows.min(h - j * rows)) as u64 * z;
    }
    let mut ds: N = 0;
    ck(f!(gdpa, dev, "vkAllocateDescriptorSets", H, *const DsAI, *mut N => i32)(dev, &DsAI { s: 34, next: null(), pool: dp, n: 1, l: &dsl }, &mut ds), "dset");
    let ws: Vec<Write> = (0..NB).map(|i| Write { s: 35, next: if i == 0 { &was as *const _ as P } else { null() }, set: ds, b: i as u32, el: 0, n: 1, ty: kind(i), img: if i == 8 { &iinfo as *const _ as P } else { null() }, buf: if i == 0 || i == 8 { null() } else { &infos[i] }, tex: null() }).collect();
    f!(gdpa, dev, "vkUpdateDescriptorSets", H, u32, *const Write, u32, P => ())(dev, NB as u32, ws.as_ptr(), 0, null());
    ds
    }).collect();
    say(format!("SCENE {} triangles, {} images, ready in {:.2} s", nt, secs[7].len() / 16, t0.elapsed().as_secs_f64()));

    // ---- rendering
    let bindp = f!(gdpa, dev, "vkCmdBindPipeline", H, u32, N => ());
    let bindd = f!(gdpa, dev, "vkCmdBindDescriptorSets", H, u32, N, u32, u32, *const N, u32, P => ());
    let pushc = f!(gdpa, dev, "vkCmdPushConstants", H, N, u32, u32, u32, P => ());
    let disp = f!(gdpa, dev, "vkCmdDispatch", H, u32, u32, u32 => ());
    let dispi = f!(gdpa, dev, "vkCmdDispatchIndirect", H, N, u64 => ());
    let fill = f!(gdpa, dev, "vkCmdFillBuffer", H, N, u64, u64, u32 => ());
    let copyb = f!(gdpa, dev, "vkCmdCopyBuffer", H, N, N, u32, *const [u64; 3] => ());
    let times = std::env::var("TIMES").is_ok();
    let spent = std::cell::RefCell::new(vec![0.0f64; pipes.len()]);
    // per stage: the lists it goes through (none: every slot) and the lists nobody needs after it, emptied for the next segment
    const PLAN: [(&[u32], &[u32]); 7] = [(&[], &[2]), (&[0], &[]), (&[3, 1], &[]), (&[0], &[1, 3]), (&[0], &[]), (&[2], &[]), (&[], &[0])];
    let empty = |k: u32| fill(cb, count.b, k as u64 * 16 + 4, 8, 0); // slots listed and first number of the dispatch size
    let sync = || barrier(cb, 0x1800, 0x1800 | 2 | 0x4000, 0, 1, &MemBar { s: 46, next: null(), src: 0x40 | 0x1000, dst: 1 | 0x20 | 0x40 | 0x800 | 0x1000 | 0x2000 }, 0, null(), 0, null());
    // path segments per submission: kept short so that Windows, which draws the desktop with the same GPU, stays responsive
    let (steps, longest) = (std::cell::Cell::new(if calm { 1u32 } else { 2 }), std::cell::Cell::new(0.0f64));
    // `s` samples per pixel, band by band; false when cancelled
    let render = |first: u32, s: u32| -> bool {
        let mut y0 = 0;
        while y0 < h {
            let (r, ds) = (rows.min(h - y0), sets[(y0 / rows) as usize]);
            let (mut fresh, mut segments) = (true, 0u32);
            loop {
                if CANCEL.load(Ordering::Relaxed) { return false; }
                let n = steps.get();
                let step = |k: usize, i: u32| {
                    bindp(cb, 1, pipes[k]);
                    let args = |last: u32| { let pc = [first + offset, w | h << 16, film_alpha | s << 8, y0, slots, last]; pushc(cb, pl, 0x20, 0, 24, pc.as_ptr() as P) };
                    for &l in PLAN[k].0 { args(l); dispi(cb, count.b, l as u64 * 16 + 8); }
                    if PLAN[k].0.is_empty() { args((i + 1 == n) as u32); disp(cb, w.div_ceil(LX), r.div_ceil(LY), 1); }
                    for &l in PLAN[k].1 { empty(l); }
                    sync();
                };
                let start = || {
                    bindd(cb, 1, pl, 0, 1, &ds, 0, null());
                    fill(cb, count.b, 0, 4, 0);
                    if fresh { // flags and samples started; empty lists, whose dispatches are always ? x 1 x 1
                        fill(cb, state.b, slots as u64 * 16, slots as u64 * 32, 0);
                        for l in 0..4 { empty(l); fill(cb, count.b, l as u64 * 16 + 12, 8, 1); }
                    }
                    sync();
                };
                let finish = || { copyb(cb, count.b, flag.b, 1, &[0, 0, 4]); sync(); };
                if times {
                    go(&|| start());
                    for i in 0..n { for k in 0..pipes.len() { spent.borrow_mut()[k] += go(&|| { bindd(cb, 1, pl, 0, 1, &ds, 0, null()); step(k, i) }); } }
                    go(&|| finish());
                } else {
                    let t = go(&|| { start(); for i in 0..n { for k in 0..pipes.len() { step(k, i); } } finish(); });
                    longest.set(longest.get().max(t));
                    steps.set(if calm || (t > 0.24 && n > 1) { (n - 1).max(1) } else if t < 0.13 && n < 12 { n + 1 } else { n });
                }
                fresh = false;
                segments += n;
                assert!(segments < s * 17 + 100, "{}", tr("the GPU does not finish the work", "a GPU não termina o trabalho")); // a sample has at most 15 segments
                if *(flag.p as *const u32) == 0 { break; }
            }
            y0 += rows;
        }
        true
    };    let (acc, guides) = (std::slice::from_raw_parts(out.p as *const f32, px * 4), std::slice::from_raw_parts(aux.p as *const f32, px * 8));
    let mut image = vec![0.0f32; px * 4];
    let average = |image: &mut Vec<f32>, n: u32| {
        let k = 1.0 / n as f32;
        for (i, p) in image.chunks_exact_mut(4).enumerate() {
            for c in 0..3 { p[c] = acc[i * 4 + c] * k; }
            p[3] = if film_alpha == 1 { (guides[i * 8 + 7] * k).min(1.0) } else { 1.0 };
        }
    };
    let save = |image: &Vec<f32>| {
        std::fs::write(&a[2], std::slice::from_raw_parts(image.as_ptr() as *const u8, px * 16)).expect(tr("could not write the image", "não consegui gravar a imagem"));
        say("IMG".into());
    };
    let t = Instant::now();
    let (mut done, mut shown) = (0u32, 0.0f64);
    while done < spp {
        // a quick first look, then batches of about 32 samples (a batch ends with half-empty bands, so short ones waste time)
        let n = if done == 0 && spp > 16 { 4 } else if spp - done < 48 { spp - done } else { 32 };
        if !render(done, n) { say("CANCELLED".into()); return; }
        done += n;
        let s = t.elapsed().as_secs_f64();
        say(format!("PROG {} {} {:.2}", done, spp, s));
        if done < spp && (s - shown > 6.0 || shown == 0.0) { average(&mut image, done); save(&image); shown = s; }
    }
    let dt = t.elapsed().as_secs_f64();
    average(&mut image, spp);
    if std::env::var("RAW").is_ok() {
        std::fs::write(format!("{}.noisy", a[2]), std::slice::from_raw_parts(image.as_ptr() as *const u8, px * 16)).unwrap();
        std::fs::write(format!("{}.aux", a[2]), std::slice::from_raw_parts(aux.p, px * 32)).unwrap();
    }
    let td = Instant::now();
    if let Some(dir) = opt("--oidn") {
        let g: Vec<f32> = guides.iter().map(|x| x / spp as f32).collect();
        if let Err(e) = denoise::run(&dir, &mut image, &g, w as usize, h as usize) { say(format!("WARN {}", e)); }
    }
    save(&image);
    let all = px as f64 * spp as f64;
    if times { say(format!("TIMES {:?}", spent.borrow().iter().map(|x| (x * 100.0).round() / 100.0).collect::<Vec<_>>())); }
    say(format!("DONE {:.2} s render, {:.2} s denoise | {:.2} Msamples/s | longest submit {:.0} ms", dt, td.elapsed().as_secs_f64(), all / dt / 1e6, longest.get() * 1e3));
}
