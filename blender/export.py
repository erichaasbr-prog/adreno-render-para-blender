# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes the evaluated scene in the engine's format: triangles in world space, materials, lights, images, camera. Changes nothing in the .blend."""
import math
import bpy
import numpy as np
from . import nodes
from .translations import _

GEOMETRY = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
MAX_LIGHTS = 170
lum = lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def read(col, attr, k, t=np.float32):
    a = np.empty(len(col) * k, t); col.foreach_get(attr, a); return a


class Images:
    def __init__(self, warn):
        self.ids, self.data, self.wraps, self.warn = {}, [], [], warn

    def __call__(self, im, wrap=True):
        key = (im.name_full, im.library.filepath if im.library else "")
        if key not in self.ids:
            w, h = im.size
            if not w or not h or not im.channels:
                self.warn(_("image not found: %s") % im.name); a = np.array([[[1, 0, 1, 1]]], np.float32)
            else:
                p = np.empty(w * h * im.channels, np.float32); im.pixels.foreach_get(p); p = p.reshape(h, w, im.channels); a = np.ones((h, w, 4), np.float32)
                if im.channels == 1: a[..., :3] = p
                else: a[..., :min(4, im.channels)] = p[..., :4]
                if im.is_float or im.colorspace_settings.name in {"Non-Color", "Linear Rec.709", "Raw"}:       # the GPU decodes sRGB: encode linear data first
                    c = np.clip(a[..., :3], 0, 1); a[..., :3] = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.maximum(c, 1e-9) ** (1 / 2.4) - 0.055)
            self.ids[key] = len(self.data); self.wraps.append(False); self.data.append((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8))
        self.wraps[self.ids[key]] |= wrap; return self.ids[key]


def coordinates(space, me, co, tv, tl, M, box, warn):
    """texture coordinates of every triangle corner in the given space"""
    if space in (None, "obj"): return co[tv]
    if space == "gen": return ((co - box[0]) / box[1])[tv]
    if space == "world": return co[tv] @ M[:3, :3].T + M[:3, 3]
    kind, name = space; out = np.zeros((*tv.shape, 3), np.float32)
    if kind == "uv":
        l = me.uv_layers.get(name) if name else next((x for x in me.uv_layers if x.active_render), None)
        if l: out[..., :2] = read(l.uv, "vector", 2).reshape(-1, 2)[tl]
    else:
        a = me.color_attributes.get(name) if name else me.color_attributes[me.color_attributes.render_color_index] if len(me.color_attributes) else None
        if a: c = read(a.data, "color", 4).reshape(-1, 4)[:, :3]; out[:] = c[tv if a.domain == "POINT" else tl]
        else: warn(_("color attribute \"%s\" not found") % name)
    return out


def sampled(m, r):
    """whether rays are aimed at this emitter. Cycles' rule: automatic means emission above 0.5; weaker ones only count when a path happens to hit them"""
    k = getattr(getattr(m, "cycles", None), "emission_sampling", "AUTO"); e = (r[4, :3] * (r[0, :3] if r[1, 2] == 1 and r[1, 3] == 0 else 1)).max(); return e > 0 and k != "NONE" and (k != "AUTO" or e > 0.5)


def geometry(dg, comp, warn):
    recs, ids, parts, clusters, cache = [], {}, [], [], {}
    for inst in dg.object_instances:
        o = inst.object
        if o.type not in GEOMETRY or not inst.show_self:
            continue
        key = o.name_full if inst.is_instance else None; hit = cache.get(key) if key else None
        if hit is None:
            try: me = o.to_mesh()
            except RuntimeError: me = None
            if not me or not len(me.polygons):
                if me: o.to_mesh_clear()
                continue
            me.calc_loop_triangles(); tr = me.loop_triangles; n = len(tr); co = read(me.vertices, "co", 3).reshape(-1, 3); tv, tl = read(tr, "vertices", 3, np.int32).reshape(-1, 3), read(tr, "loops", 3, np.int32).reshape(-1, 3)
            slot = read(tr, "material_index", 1, np.int32); cn = read(me.corner_normals, "vector", 3).reshape(-1, 3)[tl]; slots = [s.material for s in o.material_slots] or [None]; slot = np.clip(slot, 0, len(slots) - 1)
            size = 2 * np.array(me.texspace_size, np.float32); size[np.abs(size) < 1e-6] = 1; box = (np.array(me.texspace_location, np.float32) - size / 2, size); M = np.array(inst.matrix_world, np.float64)
            tc, mi, op, em = np.zeros((n, 3, 3), np.float32), np.zeros(n, np.int32), np.zeros(n, bool), np.zeros(n, bool)
            for j in np.unique(slot):
                m = slots[j]; k = m.name_full if m else None
                if k not in ids and (k, o.name_full) not in ids:
                    r, sp, own = comp.material(m, box); ids[(k, o.name_full) if own else k] = (len(recs), sp); recs.append(r)
                i, sp = ids.get(k) or ids[(k, o.name_full)]; q = slot == j; r = recs[i]; mi[q] = i; op[q] = r[8, 0] > 1.5 or r[8, 1] < 1; em[q] = sampled(m, r)
                tc[q] = coordinates(sp, me, co, tv, tl, M, box, warn)[q]
            hit = (co[tv], cn, tc, mi, op, em); o.to_mesh_clear()
            if key: cache[key] = hit
        P, cn, tc, mi, op, em = hit; M = np.array(inst.matrix_world, np.float64)[:3]; n = len(P)
        try: IT = np.linalg.inv(M[:, :3]).T
        except np.linalg.LinAlgError: continue
        pw = (P @ M[:, :3].T + M[:, 3]).astype(np.float32); nw = cn @ IT.T; nw /= np.maximum(np.linalg.norm(nw, axis=-1, keepdims=True), 1e-12)
        ar = np.linalg.norm(np.cross(pw[:, 1] - pw[:, 0], pw[:, 2] - pw[:, 0]), axis=1) / 2; ok = ar > 1e-14; shadow = o.visible_shadow; cl = np.full(n, -1, np.int32)
        if not o.visible_camera:
            warn(_("object hidden from the camera still shows: %s") % o.name)
        for i in np.unique(mi[em]):
            cl[(mi == i) & em] = len(clusters); clusters.append(int(i))
        parts.append((pw[ok], nw[ok].astype(np.float32), tc[ok], mi[ok], np.where(op[ok], 1, 0) if shadow else np.full(int(ok.sum()), 2), cl[ok], ar[ok].astype(np.float32)))
    if not parts:
        raise RuntimeError(_("the scene has no visible surface"))
    return recs, [np.concatenate(x) for x in zip(*parts)], clusters


def lamp(o, M, warn):
    d = o.data; z = M.to_3x3().col[2].normalized(); c = np.array(d.color[:3], float) * d.energy * 2 ** getattr(d, "exposure", 0.0); r = np.zeros((6, 4), np.float32)
    if getattr(d, "use_temperature", False): c *= np.array(d.temperature_color[:3])
    if d.node_tree and any(n.type not in {"EMISSION", "OUTPUT_LIGHT"} for n in d.node_tree.nodes): warn(_("nodes on the light \"%s\" ignored") % o.name)
    r[0, :3] = M.translation; r[5, 3] = o.visible_glossy | o.visible_camera << 1
    if d.type in {"POINT", "SPOT"}:
        R = max(d.shadow_soft_size, 1e-3); r[1] = *(c / (4 * math.pi) / (math.pi * R * R)), R; r[3, 1] = lum(c) / (4 * math.pi)
        if d.type == "SPOT":
            ch = math.cos(d.spot_size / 2); r[0, 3] = 1; r[2] = *(-z), ch; r[3, 0] = 1 / max((1 - ch) * d.spot_blend, 1e-6)
    elif d.type == "SUN":
        h = max(d.angle / 2, 1e-4); r[0, 3] = 2; r[1] = *(c / (math.pi * math.sin(h) ** 2)), h; r[2, :3] = z; r[3, 1] = lum(c)
    else:
        disk = d.shape in {"DISK", "ELLIPSE"}; sy = d.size if d.shape in {"SQUARE", "DISK"} else d.size_y; e1, e2 = M.to_3x3().col[0] * d.size, M.to_3x3().col[1] * sy; ar = max(e1.cross(e2).length * (math.pi / 4 if disk else 1), 1e-9)
        r[0, 3] = 5 if disk else 3; r[1, :3] = c / (math.pi * ar); r[2, :3] = -z; r[3, 1] = lum(c) / math.pi; r[4] = *e1, ar; r[5, :3] = e2
        if d.spread < math.pi - 1e-3: h = max(d.spread, math.radians(1)) / 2; r[2, 3] = math.tan(h); r[3, 0] = 1 / (math.tan(h) - h)  # the total light stays the same
    return r


def lights(dg, recs, V, mi, cl, ar, clusters, warn):
    L = [lamp(i.object, i.matrix_world, warn) for i in dg.object_instances if i.object.type == "LIGHT" and i.show_self and max(i.object.data.color) * i.object.data.energy > 0]
    nl = len(L); li, E, order = np.full(len(V), -1, np.int32), [], np.argsort(cl, kind="stable"); s = np.searchsorted(cl[order], np.arange(len(clusters) + 1)); found, n = [], 0
    for i, m in enumerate(clusters):
        t = order[s[i]:s[i + 1]]
        if not len(t): continue
        r = recs[m]; e = r[4, :3] * (r[0, :3] if r[1, 2] == 1 else 1); found.append((lum(e) * float(ar[t].sum()) / 2, t, e))
    found.sort(key=lambda x: -x[0])
    if nl + len(found) > MAX_LIGHTS: warn(_("more than %d lights: the weakest ones have more noise") % MAX_LIGHTS)
    if nl > MAX_LIGHTS: raise RuntimeError(_("too many lamps in the scene (%d; the limit is %d)") % (nl, MAX_LIGHTS))
    for I, t, e in found[:MAX_LIGHTS - nl]:
        q = V[t]; lo, hi = q.min((0, 1)), q.max((0, 1)); a = ar[t].astype(np.float64); r = np.zeros((6, 4), np.float32); cdf = np.cumsum(a) / a.sum(); cdf[-1] = 1
        r[0] = *((lo + hi) / 2), 4; r[1] = *e, np.linalg.norm(hi - lo) / 2; r[3] = 0, I, n, len(t); r[4, 3] = a.sum(); r[5, 3] = 3
        x = np.zeros((len(t), 2), np.uint32); x[:, 0] = t; x[:, 1] = cdf.astype(np.float32).view(np.uint32); E.append(x); li[t] = len(L); L.append(r); n += len(t)
    return np.array(L, np.float32).reshape(-1, 6, 4), nl, li, np.concatenate(E) if E else np.zeros((1, 2), np.uint32)


def background(s, warn):
    w = s.world
    if not w: return np.zeros(3)
    if not w.node_tree: return np.array(w.color[:3])
    out = next((n for n in w.node_tree.nodes if n.type == "OUTPUT_WORLD" and n.is_active_output), None); l = out.inputs["Surface"].links if out else None
    if not l: return np.zeros(3)
    n = l[0].from_node
    if n.type != "BACKGROUND": warn(_("world with the node \"%s\" not supported: black background") % n.bl_label); return np.zeros(3)
    c = np.array(n.inputs["Color"].default_value[:3])
    if n.inputs["Color"].is_linked:
        t = n.inputs["Color"].links[0].from_node; warn(_("image or sky in the world: using its average color"))
        if t.type == "TEX_ENVIRONMENT" and t.image and t.image.size[0]:
            p = np.empty(len(t.image.pixels), np.float32); t.image.pixels.foreach_get(p); p = p.reshape(t.image.size[1], t.image.size[0], -1)[..., :3]; q = np.sin((np.arange(len(p)) + .5) / len(p) * math.pi); c = (p.mean(1) * q[:, None]).sum(0) / q.sum()
        else: c = np.array((.3, .35, .45))
    return c * n.inputs["Strength"].default_value


def camera(P, cam, s, width, height, warn):
    c = cam.data; M = cam.matrix_world.normalized(); x, y, z = (np.array(M.col[i][:3]) for i in range(3)); f = np.array(c.view_frame(scene=s)); ortho = c.type == "ORTHO"
    if c.type not in {"PERSP", "ORTHO"}: warn(_("panoramic camera not supported: using perspective"))
    k = 1 if ortho else -f[0, 2]; lo, hi = f.min(0)[:2] / k, f.max(0)[:2] / k; h, m = (hi - lo) / 2, (hi + lo) / 2; pos = np.array(M.translation)
    if ortho: pos = pos + x * m[0] + y * m[1]; m = m * 0
    P[0] = *pos, 1 / h[0]; P[1] = *(x * h[0]), c.clip_start; P[2, :3] = y * h[1]; P[3, :3] = -z + x * m[0] + y * m[1]; P[8, 1] = ortho
    if c.dof.use_dof and not ortho:
        o = c.dof.focus_object; d = c.dof.focus_distance if not o else abs((o.matrix_world.translation - M.translation).dot(M.col[2].xyz)); P[2, 3] = c.lens * 1e-3 / max(c.dof.aperture_fstop, 1e-3) / 2; P[3, 3] = max(d, 1e-3)


def write(dg, path, width, height, cam=None):
    """dg: evaluated depsgraph. Returns the warnings as {text: [materials]}"""
    s = dg.scene; comp = nodes.Compiler(None); warn = lambda t: comp.warnings.setdefault(t, []); images = comp.image_id = Images(warn); cy = getattr(s, "cycles", None); get = lambda k, d: getattr(cy, k, d) if cy else d
    recs, (V, N, T, mi, grp, cl, ar), clusters = geometry(dg, comp, warn)
    order = np.argsort(grp, kind="stable"); V, N, T, mi, grp, cl, ar = (x[order] for x in (V, N, T, mi, grp, cl, ar))
    L, nl, li, E = lights(dg, recs, V, mi, cl, ar, clusters, warn); n = len(V)
    if len(recs) > 4096: raise RuntimeError(_("too many materials in the scene (%d; the limit is 4096)") % len(recs))
    tri = np.zeros((n, 3, 4), np.float32); tri[..., :3] = V; tri[:, 0, 3], tri[:, 1, 3], tri[:, 2, 3] = mi, li, ar
    att = np.concatenate([N.reshape(n, 9), T.reshape(n, 9), np.zeros((n, 2), np.float32)], 1).astype(np.float32)
    P = np.zeros((12, 4), np.float32); cam = cam or s.camera; cam = cam and cam.evaluated_get(dg)
    if not cam: raise RuntimeError(_("the scene has no camera"))
    camera(P, cam, s, width, height, warn)
    sigma = {"BOX": 0.2887, "GAUSSIAN": 0.25}.get(get("pixel_filter_type", ""), 0.27695)      # Cycles' filters as a gaussian, per pixel of width; it applies Blackman-Harris over twice the width
    P[4] = (grp == 0).sum(), n, len(L), nl; lim = lambda v: 3 * v if v > 0 else 1e30; k = min(get("max_bounces", 12), 14)
    P[5] = *background(s, warn), lim(get("sample_clamp_indirect", 10.0)); P[6] = get("blur_glossy", 1.0), get("filter_width", 1.5) * sigma, (grp < 2).sum(), 1 / max(get("light_sampling_threshold", 0.01), 1e-9)
    P[7] = k, min(get("diffuse_bounces", 4), 14), min(get("glossy_bounces", 4), 14), min(get("transmission_bounces", 12), 14); P[8, 0] = lim(get("sample_clamp_direct", 0.0)); P[8, 3] = s.render.film_transparent
    for i in s.objects:
        if i.hide_render: continue
        if i.type == "VOLUME": warn(_("volumes ignored"))
        if i.type in {"CURVES", "POINTCLOUD"} or any(p.settings.type == "HAIR" and p.settings.render_type == "PATH" for p in i.particle_systems): warn(_("hair and point clouds ignored"))
    if s.render.use_motion_blur: warn(_("motion blur ignored"))
    tab, off = np.zeros((len(images.data), 4), np.uint32), 0
    for i, t in enumerate(images.data): tab[i] = off, t.shape[1], t.shape[0], not images.wraps[i]; off += t.shape[0] * t.shape[1]
    sec = [P, tri, att, np.array(recs, np.float32), L, E, np.array(comp.table, np.float32), tab]; size = [x.nbytes for x in sec] + [off * 4]
    with open(path, "wb") as f:
        f.write(b"ADR1" + np.uint32(len(size)).tobytes() + np.array(size, np.uint64).tobytes())
        for x in sec + images.data: f.write(np.ascontiguousarray(x).tobytes())
    return comp.warnings, {"triangles": n, "materials": len(recs), "lamps": nl, "lights": len(L), "images": len(images.data), "program": len(comp.table)}
