// SPDX-License-Identifier: GPL-3.0-or-later
//! Open Image Denoise, the copy that ships with Blender, loaded at run time.
use crate::tr;
use crate::vk::{GetProcAddress, LoadLibraryW, H};
use std::ffi::{c_char, CStr};
use std::mem::transmute;

unsafe fn library(dir: &str, name: &str) -> H {
    let path: Vec<u16> = format!("{}\\{}", dir.trim_end_matches(['\\', '/']), name).replace('/', "\\").encode_utf16().chain([0]).collect();
    LoadLibraryW(path.as_ptr())
}

/// image: RGBA, denoised in place (alpha kept). guides: 8 floats per pixel, albedo xyz _ normal xyz _.
pub unsafe fn run(dir: &str, image: &mut [f32], guides: &[f32], w: usize, h: usize) -> Result<(), String> {
    for n in ["tbb12.dll", "OpenImageDenoise_core.dll", "OpenImageDenoise_device_cpu.dll"] { library(dir, n); } // so that the CPU module is found outside Blender's own process
    let lib = library(dir, "OpenImageDenoise.dll");
    if lib.is_null() { return Err(tr("Blender's denoiser was not found; the image was left without it", "removedor de ruído do Blender não encontrado; a imagem ficou sem ele").into()); }
    macro_rules! g { ($n:literal, $($t:ty),* => $r:ty) => {{ let p = GetProcAddress(lib, concat!($n, "\0").as_ptr()); if p.is_null() { return Err(format!("{}: {}", tr("function missing in the denoiser", "função ausente no removedor de ruído"), $n)); } transmute::<H, unsafe extern "C" fn($($t),*) -> $r>(p) }} }
    let dev = g!("oidnNewDevice", i32 => H)(1);
    g!("oidnCommitDevice", H => ())(dev);
    let err = g!("oidnGetDeviceError", H, *mut *const c_char => i32);
    let filter = g!("oidnNewFilter", H, *const u8 => H)(dev, b"RT\0".as_ptr());
    let set = g!("oidnSetSharedFilterImage", H, *const u8, *mut f32, i32, usize, usize, usize, usize, usize => ());
    let flag = g!("oidnSetFilterBool", H, *const u8, bool => ());
    let (src, gd) = (image.as_ptr() as *mut f32, guides.as_ptr() as *mut f32);
    let mut out = image.to_vec();
    set(filter, b"color\0".as_ptr(), src, 3, w, h, 0, 16, 0);
    set(filter, b"albedo\0".as_ptr(), gd, 3, w, h, 0, 32, 0);
    set(filter, b"normal\0".as_ptr(), gd.add(4), 3, w, h, 0, 32, 0);
    set(filter, b"output\0".as_ptr(), out.as_mut_ptr(), 3, w, h, 0, 16, 0);
    flag(filter, b"hdr\0".as_ptr(), true);
    flag(filter, b"cleanAux\0".as_ptr(), true); // the guides have as many samples as the image: filtering them would only blur fine weaves
    g!("oidnCommitFilter", H => ())(filter);
    g!("oidnExecuteFilter", H => ())(filter);
    let mut m: *const c_char = std::ptr::null();
    if err(dev, &mut m) != 0 { return Err(format!("{}: {}", tr("denoiser", "removedor de ruído"), if m.is_null() { tr("error", "erro").into() } else { CStr::from_ptr(m).to_string_lossy() })); }
    image.copy_from_slice(&out);
    Ok(())
}
