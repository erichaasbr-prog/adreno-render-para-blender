# SPDX-License-Identifier: GPL-3.0-or-later
"""Compares the node chart (nos_a.exr, nos_c.exr of cartela.py) tile by tile. args: <dir>, which also needs tiles.txt: the TILE lines that cartela.py prints"""
import sys, re
import numpy as np, OpenImageIO as oiio
rt=sys.argv[1]; names=[l.split(" ",2)[2].strip() for l in open(rt+r"\tiles.txt",encoding="utf8") if l.startswith("TILE")]
rd=lambda p: oiio.ImageBuf(p).get_pixels(oiio.FLOAT)[...,:3]; A,B=rd(rt+r"\nos_a.exr"),rd(rt+r"\nos_c.exr")
for i,n in enumerate(names):
    y,x=i//10*80,i%10*80; a,b=(I[y+6:y+74,x+6:x+74] for I in (A,B)); d=np.abs(a-b).mean(); m=(a-b).mean((0,1)); print("%s %-26s dif media %.4f  vies %s  medias %s / %s"%("RUIM" if d>.02 or abs(m).max()>.01 else "ok  ",n,d,m.round(3),a.mean((0,1)).round(3),b.mean((0,1)).round(3)))
