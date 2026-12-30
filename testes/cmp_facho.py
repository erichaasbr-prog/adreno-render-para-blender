# SPDX-License-Identifier: GPL-3.0-or-later
"""Compares the spread chart tile by tile. args: adreno.exr cycles.exr out.png"""
import sys, numpy as np, OpenImageIO as oiio
A, C = (oiio.ImageBuf(p).get_pixels(oiio.FLOAT)[..., :3] for p in sys.argv[1:3]); ANG = (1, 10, 30, 60, 100, 150, 180); print("diferenca do brilho medio por nicho, Adreno / Cycles; entre parenteses a diferenca visual media")
g = lambda x: np.clip(x, 0, 1) ** (1 / 2.2)
for j, n in enumerate(("faixa", "quadrada", "disco", "elipse")):
    l = "%-9s" % n
    for i, a in enumerate(ANG):
        q = np.s_[j * 160 + 4:(j + 1) * 160 - 4, i * 120 + 4:(i + 1) * 120 - 4]; f = lambda I: I[q].reshape(19, 8, 14, 8, 3).mean((1, 3)); x, y = f(A), f(C); m = np.minimum(x, 20), np.minimum(y, 20); l += " %4d: %+5.1f%% (%.3f)" % (a, 100 * (m[0].mean() / m[1].mean() - 1), abs(g(x) - g(y)).mean())
    print(l)
o = np.concatenate([g(C * 1.5), np.ones((8, *C.shape[1:]), np.float32), g(A * 1.5)]); b = oiio.ImageBuf(oiio.ImageSpec(o.shape[1], o.shape[0], 3, oiio.UINT8)); b.set_pixels(oiio.ROI(), o.astype(np.float32)); b.write(sys.argv[3])
