# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns Blender materials into the engine's records: simple cases go to fixed fast paths, any other node tree becomes a small program."""
import math
import struct
import numpy as np
from .translations import _

KIND = {"none": 0, "box": 1, "flat": 2, "brick": 3, "vertex": 4, "program": 5}
BLEND = {k: i for i, k in enumerate(("MIX", "MULTIPLY", "ADD", "SUBTRACT", "SCREEN", "OVERLAY", "DARKEN", "LIGHTEN", "DIFFERENCE", "DIVIDE", "SOFT_LIGHT", "LINEAR_LIGHT"))}
MATH = {"ADD": 0, "SUBTRACT": 1, "MULTIPLY": 2, "DIVIDE": 3, "MULTIPLY_ADD": 4, "POWER": 5, "MINIMUM": 6, "MAXIMUM": 7, "ABSOLUTE": 8, "SQRT": 9, "LESS_THAN": 10, "GREATER_THAN": 11, "FLOOR": 12, "FRACT": 13, "MODULO": 14, "SINE": 15, "COSINE": 16, "ROUND": 17}
VMATH = {"ADD": 0, "SUBTRACT": 1, "MULTIPLY": 2, "DIVIDE": 3, "SCALE": 4, "DOT_PRODUCT": 5, "LENGTH": 6, "NORMALIZE": 7, "CROSS_PRODUCT": 8, "MINIMUM": 9, "MAXIMUM": 10, "ABSOLUTE": 11, "FRACTION": 12, "FLOOR": 13}
GRADIENT = {"LINEAR": 0, "QUADRATIC": 1, "EASING": 2, "DIAGONAL": 3, "SPHERICAL": 4, "QUADRATIC_SPHERE": 5}
AXIS = {"X": 0, "Y": 1, "Z": 2, "DIAGONAL": 3, "SPHERICAL": 3}
END, SCALE, ROTATE, CONST, IMAGE, NOISE, WAVE, BRICK, RAMP, MIX, MATHS, VMATHS, COMBINE, CHANNEL, GREY, INVERT, GAMMA, BRIGHT, HSV, MAP, CLAMP, GRAD, CHECKER = range(23)
PROGRAM_MAX, MATERIAL = 65536, 10      # vec4 in the program table, vec4 per material (as in common.glsl)


class Unsupported(Exception):
    pass


def _rot(x, k):
    return ((x << k) | (x >> (32 - k))) & 0xffffffff


def noise_offset(seed):
    """Blender's random_float3_offset: three hashed numbers in 100..200"""
    out = []
    for k in range(3):
        m = 0xffffffff; a = b = c = (0xdeadbeef + 21) & m
        a = (a + struct.unpack("I", struct.pack("f", seed))[0]) & m; b = (b + struct.unpack("I", struct.pack("f", k))[0]) & m
        c = ((c ^ b) - _rot(b, 14)) & m; a = ((a ^ c) - _rot(c, 11)) & m; b = ((b ^ a) - _rot(a, 25)) & m; c = ((c ^ b) - _rot(b, 16)) & m
        a = ((a ^ c) - _rot(c, 4)) & m; b = ((b ^ a) - _rot(a, 14)) & m; c = ((c ^ b) - _rot(b, 24)) & m
        out.append(100 + c / 0xffffffff * 100)
    return out


def active_output(tree):
    outs = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.target in {"ALL", "CYCLES"}]
    return next((n for n in outs if n.is_active_output), outs[0] if outs else None)


class Compiler:
    """One per render. Collects images, node programs and warnings."""

    def __init__(self, image_id):
        self.image_id, self.table, self.warnings = image_id, [(*noise_offset(float(s)), 0.0) for s in range(5)], {}
        self.name = ""

    def warn(self, text):
        self.warnings.setdefault(text, []).append(self.name)

    # ---- links
    def source(self, sock):
        """(node, output socket) feeding an input, through reroutes and groups; None when it is a plain value"""
        while True:
            self.last = sock
            if not sock.is_linked:
                return None
            l = sock.links[0]; n, o = l.from_node, l.from_socket
            if n.mute:
                k = next((i.from_socket for i in n.internal_links if i.to_socket == o), None)
                if k is None:
                    return None
                sock = k; continue
            if n.type == "REROUTE":
                sock = n.inputs[0]; continue
            if n.type == "GROUP" and n.node_tree:
                g = next((x for x in n.node_tree.nodes if x.type == "GROUP_OUTPUT" and x.is_active_output), None)
                if g is None:
                    return None
                self.groups.append(n); sock = next(i for i in g.inputs if i.identifier == o.identifier); continue
            if n.type == "GROUP_INPUT" and self.groups:
                g = next((x for x in reversed(self.groups) if x.node_tree == n.id_data), None)
                if g is None:
                    return None
                sock = next(i for i in g.inputs if i.identifier == o.identifier); continue
            return n, o

    def value(self, sock):
        """value of an input that has no node behind it (group inputs are looked through)"""
        v = (self.last if self.source(sock) is None else sock).default_value
        return tuple(v)[:3] if hasattr(v, "__len__") else (v, v, v)

    def number(self, sock, what):
        if self.source(sock) is not None:
            self.warn(_("texture linked to \"%s\" ignored (using the fixed value)") % what)
        return self.value(sock)[0]

    # ---- program emission
    def emit(self, op, dst=0, a=0, b=0, c=0, mode=0, num=(), extra=()):
        v = [float(op | dst << 5 | a << 8 | b << 11 | c << 14 | mode << 17), *map(float, num)]
        v += [0.0] * (8 - len(v)); self.code += [tuple(v[:4]), tuple(v[4:])] + [tuple(map(float, e)) for e in extra]

    def reg(self):
        if not self.free:
            raise Unsupported(_("node tree that is too large"))
        return self.free.pop()

    def release(self, *rs):
        self.free += [r for r in rs if r and r not in self.free]; self.free.sort(reverse=True)

    def constant(self, v):
        r = self.reg(); self.emit(CONST, r, num=(*v, v[0])); return r

    def space(self, s):
        """register holding texture coordinates of the given space (register 0 when it is the only one used)"""
        self.spaces.add(s)
        if s == "gen" and self.mixed:         # generated coordinates rebuilt from object coordinates, per object
            lo, size = self.box; r = self.reg(); self.emit(SCALE, r, 0, num=(*(1 / size), *(-lo / size))); return r
        return 0

    def vector(self, sock, default):
        s = self.source(sock)
        return self.space(default) if s is None else self.evaluate(sock)

    def evaluate(self, sock, want=None):
        """emits the code behind an input socket; returns its register"""
        s = self.source(sock); want = want or sock.type
        if s is None:
            return self.constant(self.value(sock))
        n, o = s; r = self.node(n, o)
        if want in {"VALUE", "INT"} and o.type in {"RGBA", "VECTOR"}:
            d = r or self.reg(); self.emit(GREY, d, r, mode=0 if o.type == "RGBA" else 1); r = d
        return r

    def unary(self, op, r, **k):
        d = r or self.reg(); self.emit(op, d, r, **k); return d

    def node(self, n, o):
        t, I = n.type, n.inputs; on = [i for i in I if i.enabled]
        if t == "TEX_COORD":
            if o.name == "Object" and n.object:
                raise Unsupported(_("coordinates of another object"))
            k = {"Object": "obj", "Generated": "gen", "UV": ("uv", "")}.get(o.name)
            if k is None:
                raise Unsupported(_("coordinate \"%s\"") % o.name)
            return self.space(k)
        if t == "UVMAP": return self.space(("uv", n.uv_map))
        if t == "NEW_GEOMETRY" and o.name == "Position": return self.space("world")
        if t == "VERTEX_COLOR" and o.name == "Color": return self.space(("col", n.layer_name))
        if t == "ATTRIBUTE" and n.attribute_type == "GEOMETRY" and o.name in {"Color", "Vector"}: return self.space(("col", n.attribute_name))
        if t in {"RGB", "VALUE"}:
            v = o.default_value; return self.constant(tuple(v)[:3] if hasattr(v, "__len__") else (v, v, v))
        if t == "MAPPING":
            r = self.vector(I["Vector"], "obj"); loc, rot, sc = (np.array(self.value(I[k]) if k in I and I[k].enabled else (0, 0, 0), float) for k in ("Location", "Rotation", "Scale"))
            vt = n.vector_type
            if vt == "TEXTURE":
                raise Unsupported(_("Mapping of the Texture type"))
            r = self.unary(SCALE, r, num=(*sc, 0, 0, 0))
            if np.abs(rot).max() > 1e-9:
                cx, sx, cy, sy, cz, sz = (f(a) for a in rot for f in (math.cos, math.sin))
                m = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]) @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
                self.emit(ROTATE, r, r, num=(*m[0], *m[1]), extra=[(*m[2], 0)])
            if vt == "POINT" and np.abs(loc).max() > 1e-9:
                self.emit(SCALE, r, r, num=(1, 1, 1, *loc))
            if vt == "NORMAL":
                self.emit(VMATHS, r, r, r, mode=VMATH["NORMALIZE"])
            return r
        if t == "TEX_IMAGE":
            if not n.image:
                return self.constant((1, 0, 1))
            if n.projection not in {"FLAT", "BOX"} or n.image.source == "TILED":
                raise Unsupported(_("image projection %s") % n.projection.lower())
            r = self.vector(I["Vector"], ("uv", "")); e = {"REPEAT": 0, "EXTEND": 1, "CLIP": 2, "MIRROR": 3}[n.extension]; self.has_image = True
            r = self.unary(IMAGE, r, mode=(n.projection == "BOX") | e << 1, num=(self.image_id(n.image, e == 0),))
            return self.unary(CHANNEL, r, mode=3) if o.name == "Alpha" else r
        if t == "TEX_NOISE":
            if n.noise_dimensions != "3D" or n.noise_type != "FBM":
                raise Unsupported(_("noise %s %s") % (n.noise_dimensions, n.noise_type))
            v = [self.number(I[k], k) for k in ("Scale", "Detail", "Roughness", "Lacunarity", "Distortion")]; r = self.vector(I["Vector"], "gen")
            return self.unary(NOISE, r, mode=n.normalize | (2 if o.type == "RGBA" else 0), num=v)
        if t == "TEX_WAVE":
            v = [self.number(I[k], k) for k in ("Scale", "Distortion", "Detail", "Detail Scale", "Detail Roughness", "Phase Offset")]; r = self.vector(I["Vector"], "gen"); rings = n.wave_type == "RINGS"
            return self.unary(WAVE, r, mode=AXIS[n.rings_direction if rings else n.bands_direction] | rings << 2 | {"SIN": 0, "SAW": 1, "TRI": 2}[n.wave_profile] << 3, num=v)
        if t == "TEX_BRICK":
            if n.squash != 1.0 and n.squash_frequency:
                self.warn(_("brick squash ignored"))
            v = {k: self.number(I[k], k) for k in ("Scale", "Mortar Size", "Mortar Smooth", "Bias", "Brick Width", "Row Height")}; c = []
            for k in ("Color1", "Color2", "Mortar"):
                if self.source(I[k]) is not None:
                    self.warn(_("texture linked to the brick color ignored"))
                c.append((*self.value(I[k]), 0))
            r = self.vector(I["Vector"], "gen"); r = self.unary(BRICK, r, mode=min(n.offset_frequency, 99), num=(v["Brick Width"], v["Row Height"], v["Scale"], v["Mortar Size"], v["Mortar Smooth"], v["Bias"], n.offset), extra=c)
            return self.unary(CHANNEL, r, mode=3) if o.type == "VALUE" else r
        if t == "TEX_CHECKER":
            r = self.unary(CHECKER, self.vector(I["Vector"], "gen"), num=(self.number(I["Scale"], "Scale"),))
            if o.type == "VALUE":
                return r
            a, b = self.evaluate(I["Color2"], "RGBA"), self.evaluate(I["Color1"], "RGBA"); self.emit(MIX, r, a, b, r, mode=16); self.release(a, b); return r
        if t == "TEX_GRADIENT":
            if n.gradient_type not in GRADIENT:
                raise Unsupported(_("gradient %s") % n.gradient_type.lower())
            return self.unary(GRAD, self.vector(I["Vector"], "gen"), mode=GRADIENT[n.gradient_type])
        if t == "VALTORGB":
            if o.name == "Alpha":
                raise Unsupported(_("alpha of the color ramp"))
            cr = n.color_ramp; e = sorted(((x.position, *x.color[:3]) for x in cr.elements), key=lambda x: x[0]); r = self.evaluate(I[0], "VALUE")
            return self.unary(RAMP, r, mode=len(e), num=({"LINEAR": 0, "CONSTANT": 1}.get(cr.interpolation, 2),), extra=e)
        if t in {"MIX_RGB", "MIX"}:
            fac, a, b = (I[0], I[1], I[2]) if t == "MIX_RGB" else [i for i in on if i.name in {"Factor", "A", "B"}]
            colour = t == "MIX_RGB" or n.data_type == "RGBA"; bt = n.blend_type if colour else "MIX"
            if bt not in BLEND or (t == "MIX" and n.data_type == "ROTATION"):
                raise Unsupported(_("mix %s") % bt.lower())
            w = "RGBA" if colour else a.type; ra, rb = self.evaluate(a, w), self.evaluate(b, w); m = BLEND[bt] | (32 if (n.use_clamp if t == "MIX_RGB" else n.clamp_result) else 0)
            if self.source(fac) is None:
                rc, num = 0, (self.value(fac)[0],)
            else:
                rc, num, m = self.evaluate(fac, "VALUE"), (), m | 16
            d = next((x for x in (ra, rb, rc) if x), 0) or self.reg(); self.emit(MIX, d, ra, rb, rc, m, num); self.release(*{ra, rb, rc} - {d}); return d
        if t in {"MATH", "VECT_MATH"}:
            tab = MATH if t == "MATH" else VMATH
            if n.operation not in tab:
                raise Unsupported(_("operation %s") % n.operation.lower())
            rs = [self.evaluate(i) for i in on][:3]; k = tab[n.operation]
            if t == "VECT_MATH" and n.operation == "SCALE":
                rs = [rs[0], 0, rs[1]]
            rs += [0] * (3 - len(rs)); d = next((x for x in rs if x), 0) or self.reg()
            self.emit(MATHS if t == "MATH" else VMATHS, d, *rs, k | (32 if t == "MATH" and n.use_clamp else 0)); self.release(*set(rs) - {d}); return d
        if t in {"COMBXYZ", "COMBINE_COLOR"}:
            if t == "COMBINE_COLOR" and n.mode != "RGB":
                raise Unsupported(_("combine color in %s") % n.mode)
            rs = [self.evaluate(i, "VALUE") for i in I[:3]]; d = next((x for x in rs if x), 0) or self.reg(); self.emit(COMBINE, d, *rs); self.release(*set(rs) - {d}); return d
        if t in {"SEPXYZ", "SEPARATE_COLOR"}:
            if t == "SEPARATE_COLOR" and n.mode != "RGB":
                raise Unsupported(_("separate color in %s") % n.mode)
            return self.unary(CHANNEL, self.evaluate(I[0]), mode=list(n.outputs).index(o))
        if t == "RGBTOBW": return self.unary(GREY, self.evaluate(I[0], "RGBA"))
        if t == "INVERT": return self.unary(INVERT, self.evaluate(I["Color"], "RGBA"), num=(self.number(I[0], "Fac"),))
        if t == "GAMMA": return self.unary(GAMMA, self.evaluate(I["Color"], "RGBA"), num=(self.number(I["Gamma"], "Gamma"),))
        if t == "BRIGHTCONTRAST":
            v = [self.number(i, _("Bright/Contrast")) for i in I[1:3]]; return self.unary(BRIGHT, self.evaluate(I[0], "RGBA"), num=v)
        if t == "HUE_SAT":
            v = [self.number(I[k], k) for k in ("Hue", "Saturation", "Value")] + [self.number(next(i for i in I if i.name in {"Fac", "Factor"}), "Fac")]; return self.unary(HSV, self.evaluate(I["Color"], "RGBA"), num=v)
        if t == "MAP_RANGE" and n.data_type == "FLOAT" and n.interpolation_type == "LINEAR":
            v = [self.number(i, i.name) for i in on[1:5]]; return self.unary(MAP, self.evaluate(on[0], "VALUE"), mode=int(n.clamp), num=v)
        if t == "CLAMP" and n.clamp_type == "MINMAX":
            v = [self.number(i, i.name) for i in I[1:3]]; return self.unary(CLAMP, self.evaluate(I[0], "VALUE"), num=v)
        raise Unsupported(_("node \"%s\"") % n.bl_label)

    def program(self, sock, want):
        """compiles an input into the program table; returns its position (0 = none)"""
        self.code, self.free = [], [7, 6, 5, 4, 3, 2, 1]; r = self.evaluate(sock, want); self.emit(END, 0, r)
        at = len(self.table); self.table += self.code
        if len(self.table) > PROGRAM_MAX:
            raise RuntimeError(_("too many material nodes in the scene for the GPU"))
        return at

    # ---- fast paths
    def simple_image(self, sock, tinted):
        """(image node, scale, space, tint) when the socket is an image, repeated, only scaled, optionally multiplied by a colour"""
        s = self.source(sock); tint = (1.0, 1.0, 1.0)
        if s and tinted and s[0].type in {"MIX_RGB", "MIX"} and s[0].blend_type == "MULTIPLY":
            n = s[0]; i = n.inputs[:3] if n.type == "MIX_RGB" else [x for x in n.inputs if x.enabled and x.name in {"Factor", "A", "B"}]
            if len(i) != 3 or self.source(i[0]) or self.value(i[0])[0] != 1.0 or self.source(i[2]) or (n.use_clamp if n.type == "MIX_RGB" else n.clamp_result or n.data_type != "RGBA"):
                return None
            tint = self.value(i[2]); s = self.source(i[1])
        if not s or s[0].type != "TEX_IMAGE" or s[1].name != "Color" or not s[0].image or s[0].extension != "REPEAT" or s[0].projection not in {"FLAT", "BOX"} or s[0].image.source == "TILED":
            return None
        c = self.simple_coords(s[0].inputs["Vector"], ("uv", ""))
        return c and (s[0], *c, tint)

    def simple_coords(self, sock, default):
        q, sc = self.source(sock), (1.0, 1.0, 1.0)
        if q is None:
            return sc, default
        if q[0].type == "MAPPING":
            i = q[0].inputs
            if q[0].vector_type != "POINT" or any(self.source(i[k]) or max(map(abs, self.value(i[k]))) > 1e-9 for k in ("Location", "Rotation")) or self.source(i["Scale"]):
                return None
            sc = self.value(i["Scale"]); q = self.source(i["Vector"])
            if q is None:
                return None
        if q[0].type == "TEX_COORD" and not q[0].object and q[1].name in {"Object", "Generated", "UV"}:
            return sc, {"Object": "obj", "Generated": "gen", "UV": ("uv", "")}[q[1].name]
        return (sc, ("uv", q[0].uv_map)) if q[0].type == "UVMAP" else None

    def simple_brick(self, sock):
        s = self.source(sock)
        if not s or s[0].type != "TEX_BRICK" or s[1].name != "Color" or s[0].squash != 1.0:
            return None
        n = s[0]; v = n.inputs; q = self.source(v["Vector"])
        if any(self.source(i) for i in v if i.name != "Vector") or self.value(v["Bias"])[0] != 0:
            return None
        yz = False
        if q and q[0].type == "COMBXYZ":
            p = [self.source(i) for i in q[0].inputs[:2]]
            if not all(x and x[0].type == "SEPXYZ" for x in p) or [x[1].name for x in p] != ["Y", "Z"]:
                return None
            yz = True; q = self.source(p[0][0].inputs[0])
        if q and (q[0].type != "TEX_COORD" or q[0].object or q[1].name not in {"Object", "Generated"}):
            return None
        return n, yz, "obj" if q and q[1].name == "Object" else "gen"

    # ---- material record
    def colour(self, r, sock, bump, emitting=False):
        """fills colour and bump; returns the texture space needed"""
        h = self.source(bump.inputs["Height"]) if bump else None
        if bump:
            r[3, 3], r[4, 3] = self.number(bump.inputs["Strength"], _("bump strength")), self.number(bump.inputs["Distance"], _("bump distance")) * (-1 if bump.invert else 1)
            if h is None:
                r[3, 3] = 0
        s = self.source(sock); r[0, :3] = self.value(sock) if s is None else (0.5, 0.5, 0.5)
        if s is None and not h:
            return None
        im = self.simple_image(sock, True)
        if im and (not h or (h[0] == im[0] and h[1].name == "Color")):
            r[1, 3] = KIND["box" if im[0].projection == "BOX" else "flat"]; r[2] = *im[3], self.image_id(im[0].image); r[3, :3] = im[1]; return im[2]
        br = self.simple_brick(sock) if not h else None
        if br:
            n, yz, sp = br; v = {i.name: self.value(i) for i in n.inputs if i.name != "Vector"}
            r[1, 3] = KIND["brick"]; r[0, :3] = v["Color1"]; r[5] = *v["Color2"], v["Mortar Size"][0]; r[6] = *v["Mortar"], v["Mortar Smooth"][0]
            r[7] = v["Brick Width"][0], v["Row Height"][0], v["Scale"][0], yz; r[3, :3] = n.offset, n.offset_frequency, 0; return sp
        if s and not h and s[0].type == "VERTEX_COLOR" and s[1].name == "Color":
            r[1, 3] = KIND["vertex"]; return "col", s[0].layer_name
        if emitting:
            self.warn(_("emission with nodes other than image or brick: using the average color")); return None
        start = len(self.table)
        for self.mixed in (False, True):
            self.spaces = set(); del self.table[start:]
            pc = self.program(sock, "RGBA") if s else 0; self.has_image = False; ph = self.program(bump.inputs["Height"], "VALUE") if h else 0
            if len(self.spaces) < 2:
                break
            if self.spaces != {"obj", "gen"}:
                raise Unsupported(_("more than one kind of coordinates in the same material"))
            self.per_object = True
        r[1, 3] = KIND["program"]; r[7] = pc, ph, 1.0 if self.has_image else 0.0, 0
        if self.has_image:                      # largest mapping scale in the height program: the bump step follows the texel size
            c = self.table[ph:]; r[7, 2] = max([max(map(abs, a[1:4])) for a, b in zip(c, c[1:]) if int(a[0]) & 31 == SCALE] or [1.0])
        return "obj" if self.mixed else next(iter(self.spaces), None)

    def principled(self, r, n):
        i = n.inputs; num = lambda k: self.number(i[k], k)
        b = self.source(i["Normal"]); b = b[0] if b else None
        if b and b.type != "BUMP":
            self.warn(_("node \"%s\" on the normal ignored") % b.bl_label); b = None
        elif b and b.inputs["Normal"].is_linked:
            self.warn(_("chained bumps: using only the last one"))
        r[0, 3] = min(max(num("Roughness"), 0.0), 1.0); r[1, 0] = num("Metallic"); r[1, 1] = tr = num("Transmission Weight"); ior = num("IOR"); r[9, 3] = ior
        if 0 < tr < 1:
            self.warn(_("partial transmission rounded to 0 or 1"))
        if tr <= 0.5:                           # share of the default (ior 1.5) reflection
            f = ((ior - 1) / (ior + 1)) ** 2 / 0.04 * 2 * num("Specular IOR Level"); r[9, 3] = min(f, 25.0)
        for k, what in (("Coat Weight", "coat"), ("Sheen Weight", "sheen"), ("Subsurface Weight", "subsurface scattering"), ("Anisotropic", "anisotropy"), ("Thin Film Thickness", "thin film")):
            if k in i and (i[k].is_linked or i[k].default_value > 1e-4):
                self.warn(_("%s ignored") % _(what))
        if "Specular Tint" in i and (i["Specular Tint"].is_linked or min(i["Specular Tint"].default_value[:3]) < 0.999):
            self.warn(_("specular tint ignored"))
        sp = self.colour(r, i["Base Color"], b); e = num("Emission Strength")
        if e > 0:
            if self.source(i["Emission Color"]):
                self.warn(_("texture on the emission color ignored"))
            r[4, :3] = np.array(self.value(i["Emission Color"])) * e
        a = self.source(i["Alpha"])
        if a is None:
            v = self.value(i["Alpha"])[0]
            if v < 1:
                r[8] = 1, max(v, 0.0), 0, 0
        else:
            c = a[0].type == "TEX_IMAGE" and a[1].name == "Alpha" and a[0].image and a[0].projection == "FLAT" and a[0].extension == "REPEAT" and self.simple_coords(a[0].inputs["Vector"], ("uv", ""))
            if c and (sp is None or sp == c[1]):
                r[8] = 2, 1, self.image_id(a[0].image), 0; r[9, :3] = c[0]; sp = c[1]
            else:
                self.warn(_("transparency with nodes not supported: treated as opaque"))
        return sp

    def shader(self, r, s):
        """surface shader -> record; returns the texture space"""
        n = s[0] if s else None; t = n.type if n else None; r[1, 2] = 0
        if t == "BSDF_PRINCIPLED": return self.principled(r, n)
        if t == "EMISSION":
            r[1, 2] = 1; r[4, :3] = self.number(n.inputs["Strength"], "Strength"); return self.colour(r, n.inputs["Color"], None, True)
        if t in {"BSDF_DIFFUSE", "BSDF_GLOSSY", "BSDF_METALLIC", "BSDF_GLASS", "BSDF_REFRACTION"}:
            k = n.inputs; b = self.source(k["Normal"]) if "Normal" in k else None; b = b[0] if b and b[0].type == "BUMP" else None; r[0, 3] = self.number(k["Roughness"], "Roughness") if t != "BSDF_DIFFUSE" else 1.0
            r[1, 0], r[1, 1] = t in {"BSDF_GLOSSY", "BSDF_METALLIC"}, t in {"BSDF_GLASS", "BSDF_REFRACTION"}; r[9, 3] = self.number(k["IOR"], "IOR") if r[1, 1] else 0.0
            return self.colour(r, k["Color"] if "Color" in k else k["Base Color"], b)
        if t == "BSDF_TRANSPARENT":
            r[8] = 1, 0, 0, 0; return None
        if t == "MIX_SHADER":
            f = self.number(n.inputs[0], _("shader mix")); a, b = self.source(n.inputs[1]), self.source(n.inputs[2]); ta, tb = (x[0].type if x else None for x in (a, b))
            if tb == "BSDF_TRANSPARENT":
                a, b, ta, tb, f = b, a, tb, ta, 1 - f
            if ta == "BSDF_TRANSPARENT" and b:       # part of the surface lets everything through
                sp = self.shader(r, b)
                if r[8, 0] > 1.5: r[8, 1] *= f
                else: r[8] = 1, f * r[8, 1], 0, 0
                return sp
            if ta == "BSDF_TRANSLUCENT":
                a, b, ta, tb, f = b, a, tb, ta, 1 - f
            if tb == "BSDF_TRANSLUCENT" and ta in {"BSDF_DIFFUSE", "BSDF_PRINCIPLED"}:
                sp = self.shader(r, a); q = self.source(b[0].inputs["Color"])
                if r[1, 3] == KIND["brick"]:
                    raise Unsupported(_("translucent surface with bricks"))
                r[1, 2] = 2 if ta == "BSDF_DIFFUSE" and r[1, 3] == 0 else 3; r[6] = f, 0, 0, 0; r[5] = 1, 1, 1, 1
                if q is None:
                    r[5] = *self.value(b[0].inputs["Color"]), 0
                elif q[0].type != "VERTEX_COLOR" or r[1, 3] != KIND["vertex"]:
                    self.warn(_("translucency uses the same color as the surface"))
                if r[1, 2] == 2: r[9, 3] = 1
                return sp
            if f in (0.0, 1.0):
                return self.shader(r, b if f else a)
        raise Unsupported(_("shader \"%s\"") % (n.bl_label if n else _("empty")))

    def material(self, m, box):
        """record (10 vec4), texture space, whether it depends on the object. box = (low corner, size) of the object's generated coordinates"""
        r = np.zeros((MATERIAL, 4), np.float32); r[2, :3] = r[3, :3] = r[9] = 1; r[8] = 1, 1, 0, 0; self.groups, self.per_object, self.box, self.mixed, self.spaces, self.has_image = [], False, box, False, set(), False
        if m is None:
            r[0] = .8, .8, .8, 1; r[9, 3] = 0; return r, None, False
        self.name = m.name; out = active_output(m.node_tree) if m.node_tree else None; start = len(self.table)
        if out is None:
            r[0] = 0, 0, 0, 1; r[9, 3] = 0; return r, None, False
        if out.inputs["Displacement"].is_linked:
            self.warn(_("displacement ignored"))
        try:
            sp = self.shader(r, self.source(out.inputs["Surface"]))
        except Unsupported as e:
            self.warn(_("%s not supported: using a flat color") % e); del self.table[start:]; r[1, 3] = 0; r[3, 3] = 0; r[7] = 0; sp = None
            c = getattr(m, "diffuse_color", (.5, .5, .5))[:3]; r[0, :3] = c if tuple(c) != (.8, .8, .8) or r[0, :3].max() == 0 else r[0, :3]
        return r, sp, self.per_object
