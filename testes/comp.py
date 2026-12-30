# SPDX-License-Identifier: GPL-3.0-or-later
"""Compares pairs of linear EXRs: brightness, tile bias beyond noise, and writes a side-by-side (simple filmic curve). args: <tile px> <out.png or -> <a.exr> <b.exr> [more pairs]"""
import sys
import numpy as np
import OpenImageIO as oiio
T, out, f = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
rd = lambda p: oiio.ImageBuf(p).get_pixels(oiio.FLOAT)[..., :3]
view = lambda x: np.clip((lambda v: v * (2.51 * v + .03) / (v * (2.43 * v + .59) + .14))(np.maximum(x, 0) * .8), 0, 1) ** (1 / 2.2)
rows = []
def raw(p, like):
    H, W = like.shape[:2]; return np.fromfile(p, np.float32).reshape(H, W, 4)[::-1, :, :3]
for pa, pb in zip(f[::2], f[1::2]):
    B = rd(pb); A = raw(pa, B) if pa.endswith('.raw') else rd(pa); H, W = A.shape[0] // T * T, A.shape[1] // T * T
    q = lambda I: np.minimum(I[:H, :W], 4).reshape(H // T, T, W // T, T, 3).mean((1, 3)); a, b = q(A), q(B); la, lb = a.mean(-1), b.mean(-1); rel = (la - lb) / (lb + .02)
    va, vb = view(a), view(b); d = np.abs(va - vb).mean(-1); w = np.argsort(-d.ravel())[:5]
    print("COMP %-26s media adreno %.4f cycles %.4f (%+.1f%%) | por bloco: razao mediana %+.1f%%, 5%% %+.1f%%, 95%% %+.1f%% | dif. visual media %.4f | piores (linha,col px): %s" % (pa.replace("\\", "/").split("/")[-1], np.minimum(A, 4).mean(), np.minimum(B, 4).mean(), 100 * (np.minimum(A, 4).mean() / np.minimum(B, 4).mean() - 1), 100 * np.median(rel), 100 * np.percentile(rel, 5), 100 * np.percentile(rel, 95), d.mean(), " ".join("(%d,%d) %.2f/%.2f" % (i // d.shape[1] * T, i % d.shape[1] * T, la.flat[i], lb.flat[i]) for i in w)))
    h = np.clip(.5 + (va - vb) * 3, 0, 1).repeat(T, 0).repeat(T, 1); rows.append(np.concatenate([view(A)[:H, :W], view(B)[:H, :W], h], 1))
if out != "-":
    w = max(r.shape[1] for r in rows); I = np.concatenate([np.pad(r, ((0, 6), (0, w - r.shape[1]), (0, 0))) for r in rows]); s = oiio.ImageBuf(oiio.ImageSpec(I.shape[1], I.shape[0], 3, "uint8")); s.set_pixels(oiio.ROI(), np.ascontiguousarray(I.astype(np.float32))); s.write(out)
