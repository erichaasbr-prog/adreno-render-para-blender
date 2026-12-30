# SPDX-License-Identifier: GPL-3.0-or-later
"""GLSL to SPIR-V with the shaderc library that ships with Blender. args: <shaderc_shared.dll> <in.comp> <out.spv>"""
import sys, ctypes as C
lib, comp, spv = sys.argv[1:]
L = C.CDLL(lib)
for f, r in (("compiler_initialize", C.c_void_p), ("compile_options_initialize", C.c_void_p), ("compile_into_spv", C.c_void_p), ("result_get_length", C.c_size_t),
             ("result_get_bytes", C.c_void_p), ("result_get_compilation_status", C.c_int), ("result_get_error_message", C.c_char_p)):
    getattr(L, "shaderc_" + f).restype = r
V = C.c_void_p
c, o = V(L.shaderc_compiler_initialize()), V(L.shaderc_compile_options_initialize())
L.shaderc_compile_options_set_target_env(o, 0, (1 << 22) | (2 << 12))
L.shaderc_compile_options_set_target_spirv(o, 0x010500)
L.shaderc_compile_options_set_optimization_level(o, 2)
s = open(comp, "rb").read()
r = V(L.shaderc_compile_into_spv(c, s, C.c_size_t(len(s)), 2, b"trace.comp", b"main", o))
if L.shaderc_result_get_compilation_status(r):
    sys.exit("GLSL: " + L.shaderc_result_get_error_message(r).decode())
b = C.string_at(L.shaderc_result_get_bytes(r), L.shaderc_result_get_length(r))
open(spv, "wb").write(b)
print("SPV", len(b), "bytes")
