# SPDX-License-Identifier: GPL-3.0-or-later
"""Directional albedo of GGX, once: [roughness 32][cos 32] pairs (F = 1, F = dielectric 1.5), then 32 cosine-weighted averages. args: <out.bin>"""
import sys, math
import numpy as np
N2 = 4096; u1 = (np.arange(N2) + .5) / N2; u2 = (np.arange(N2) * 0.6180339887) % 1; G = np.zeros((33, 32, 2), np.float32); mus = np.maximum(np.arange(32) / 31, 2e-3)
for j in range(32):
    al = max((j / 31) ** 2, 1e-4); lam = lambda c: 0.5 * (np.sqrt(1 + al * al * (1 - c * c) / np.maximum(c * c, 1e-12)) - 1)
    for i, mu in enumerate(mus):
        wo = np.array([math.sqrt(1 - mu * mu), 0, mu]); vh = wo * [al, al, 1]; vh /= np.linalg.norm(vh); T1 = np.array([0, 1.0, 0]) if vh[2] < 0.99999 else np.array([1.0, 0, 0]); T2 = np.cross(vh, T1)
        r, ph = np.sqrt(u1), 2 * math.pi * u2; a, b = r * np.cos(ph), r * np.sin(ph); q = .5 * (1 + vh[2]); b = (1 - q) * np.sqrt(np.maximum(0, 1 - a * a)) + q * b
        h = a[:, None] * T1 + b[:, None] * T2 + np.sqrt(np.maximum(0, 1 - a * a - b * b))[:, None] * vh; h *= [al, al, 1]; h /= np.linalg.norm(h, axis=1, keepdims=True)
        c = h @ wo; lz = 2 * c * h[:, 2] - mu; gg = np.where(lz > 0, (1 + lam(mu)) / (1 + lam(mu) + lam(np.maximum(lz, 1e-6))), 0); g = np.sqrt(1.25 + c * c)
        F = .5 * ((g - c) / (g + c)) ** 2 * (1 + ((c * (g + c) - 1) / (c * (g - c) + 1)) ** 2); G[j, i] = gg.mean(), (F * gg).mean()
    G[32, j] = [np.trapezoid(G[j, :, k] * 2 * mus, mus) for k in (0, 1)]
G.tofile(sys.argv[1]); print("GGX", G.nbytes, "bytes", G[0, 31, 1], G[31, 1, 0], G[32, 9, 0])
