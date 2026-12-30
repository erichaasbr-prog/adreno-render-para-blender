# SPDX-License-Identifier: GPL-3.0-or-later
"""Area lamp spread, both engines: 7 angles (columns) x 4 shapes (rows), each lamp alone in an open box. args: <a|c> <spp> <out.exr>"""
import bpy, sys, math, time, bmesh
eng, spp, out = sys.argv[sys.argv.index("--") + 1:]; spp = int(spp)
ANG = (1, 10, 30, 60, 100, 150, 180); SH = (("RECTANGLE", 1.0, .03), ("SQUARE", .5, .5), ("DISK", .5, .5), ("ELLIPSE", .8, .2)); W, H = 1.2, 1.6
bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.preferences.addon_enable(module="bl_ext.user_default.adreno_render"); s = bpy.context.scene
def mat(n, c, r, m=0.0):
    x = bpy.data.materials.new(n); x.use_nodes = True; b = next(k for k in x.node_tree.nodes if k.type == "BSDF_PRINCIPLED"); b.inputs["Base Color"].default_value = (*c, 1); b.inputs["Roughness"].default_value = r; b.inputs["Metallic"].default_value = m; return x
wall, gloss, mirror = mat("parede", (.6, .6, .6), .8), mat("piso", (.3, .3, .35), .2), mat("espelho", (.9, .9, .9), .05, 1.0)
def quad(p, m): me = bpy.data.meshes.new("q"); me.from_pydata(p, [], [(0, 1, 2, 3)]); me.materials.append(m); s.collection.objects.link(bpy.data.objects.new("q", me))
for j, (sh, sx, sy) in enumerate(SH):
    for i, a in enumerate(ANG):
        x, z, w, h = i * W, -j * H, W / 2 - .02, H - .04
        quad([(x - w, 0, z), (x + w, 0, z), (x + w, 1, z), (x - w, 1, z)], gloss); quad([(x - w, 1, z), (x + w, 1, z), (x + w, 1, z + h), (x - w, 1, z + h)], wall); quad([(x - w, 0, z), (x - w, 1, z), (x - w, 1, z + h), (x - w, 0, z + h)], wall); quad([(x + w, 0, z), (x + w, 0, z + h), (x + w, 1, z + h), (x + w, 1, z)], wall); quad([(x - w, 0, z + h), (x - w, 1, z + h), (x + w, 1, z + h), (x + w, 0, z + h)], wall)
        b = bmesh.new(); bmesh.ops.create_uvsphere(b, u_segments=48, v_segments=24, radius=.17); me = bpy.data.meshes.new("b"); b.to_mesh(me); [setattr(p, "use_smooth", True) for p in me.polygons]; me.materials.append(mirror); o = bpy.data.objects.new("b", me); o.location = (x - .25, .45, z + .17); s.collection.objects.link(o)
        d = bpy.data.lights.new("l", "AREA"); d.shape = sh; d.size = sx; d.size_y = sy; d.energy = 5; d.spread = math.radians(a); o = bpy.data.objects.new("l", d); o.location = (x, .55, z + h - .08); o.rotation_euler = (math.radians(20 if j % 2 else -15), 0, 0); o.visible_camera = True; s.collection.objects.link(o)
w = bpy.data.worlds.new("w"); s.world = w; w.use_nodes = True; next(n for n in w.node_tree.nodes if n.type == "BACKGROUND").inputs[1].default_value = 0
c = bpy.data.cameras.new("c"); c.type = "ORTHO"; c.ortho_scale = len(ANG) * W; o = bpy.data.objects.new("c", c); o.location = ((len(ANG) - 1) * W / 2, -4, H - len(SH) * H / 2); o.rotation_euler = (math.pi / 2, 0, 0); s.collection.objects.link(o); s.camera = o
r = s.render; r.resolution_x, r.resolution_y = len(ANG) * 120, len(SH) * 160; r.image_settings.file_format = "OPEN_EXR"; r.image_settings.color_depth = "32"; r.image_settings.color_mode = "RGB"; r.filepath = out
if eng == "a": r.engine = "ADRENO_RT"; s.adreno_rt.samples = spp; s.adreno_rt.denoise = False
else: r.engine = "CYCLES"; s.cycles.device = "CPU"; s.cycles.samples = spp; s.cycles.use_adaptive_sampling = s.cycles.use_denoising = False
t = time.time(); bpy.ops.render.render(write_still=True); print("FACHO", eng, spp, "%.1f s" % (time.time() - t), flush=True)
