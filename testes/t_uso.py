# SPDX-License-Identifier: GPL-3.0-or-later
"""Everyday use of the extension: cancel, clear errors, view layers, animation, alpha, settings kept in the file, disable/enable. Run with blender --background."""
import bpy, sys, os, time, importlib, tempfile
import numpy as np
OUT = tempfile.mkdtemp(prefix="uso_"); eng = importlib.import_module("bl_ext.user_default.adreno_render.engine"); AR = eng.AdrenoRender
s = bpy.context.scene; r = s.render; r.engine = "ADRENO_RT"; r.resolution_x, r.resolution_y, r.resolution_percentage = 480, 300, 100; s.adreno_rt.samples = 16; r.image_settings.file_format = "PNG"
left = lambda: [f for f in os.listdir(tempfile.gettempdir()) if f.startswith("adreno_")]
base = left(); print("USO cena de fabrica:", [o.name for o in s.objects])


def go(name, **k):
    r.filepath = os.path.join(OUT, name + ".png"); t = time.time()
    try: res = bpy.ops.render.render(write_still=True, **k)
    except RuntimeError as e: res = "RuntimeError: " + str(e).strip().replace("\n", " | ")[:300]
    print("USO", name, res, "%.1f s" % (time.time() - t), "arquivo" if os.path.exists(r.filepath) else "sem arquivo", flush=True)


go("normal")
# cancel after 3 s of a long render: in the background, Ctrl+C sets the same flag in Blender that Esc sets in a window (test_break itself cannot be replaced from Python)
import signal, subprocess, threading
s.adreno_rt.samples = 4000; r.resolution_x, r.resolution_y = 1920, 1200; threading.Timer(3, signal.raise_signal, (signal.SIGINT,)).start(); go("cancelar"); s.adreno_rt.samples = 16; r.resolution_x, r.resolution_y = 480, 300
print("USO processo ainda vivo:", b"adreno-motor" in subprocess.run(["tasklist"], capture_output=True).stdout)
# errors
cam = s.camera; s.camera = None; go("sem camera"); s.camera = cam
hid = [o for o in s.objects if o.type == "MESH"]; [setattr(o, "hide_render", True) for o in hid]; go("sem objeto"); [setattr(o, "hide_render", False) for o in hid]
exe = eng.EXE; eng.EXE = exe + "x"; go("sem programa"); eng.EXE = exe
me = hid[0].data; old = list(me.materials); many = []
for i in range(420):
    m = bpy.data.materials.new("m%d" % i); q = bpy.data.meshes.new_from_object(hid[0]); q.materials.clear(); q.materials.append(m); o = bpy.data.objects.new("o%d" % i, q); s.collection.objects.link(o); many.append(o)
go("420 materiais"); [bpy.data.objects.remove(o) for o in many]
# the GPU stops in the first run only, then in every run; nothing casts a shadow; a tiny image
drive = AR.drive; n = [0]
def once(self, *a):
    n[0] += 1; r_ = drive(self, *a)
    if once.first: os.environ.pop("ADRENO_FAIL", None)
    return r_
for once.first, k in ((True, "GPU para uma vez"), (False, "GPU para sempre")):
    os.environ["ADRENO_FAIL"] = "9"; n[0] = 0; AR.drive = once; go(k); print("USO tentativas:", n[0])
os.environ.pop("ADRENO_FAIL", None); AR.drive = drive
for o in hid: o.visible_shadow = False
go("ninguem faz sombra")
for o in hid: o.visible_shadow = True
r.resolution_x = r.resolution_y = 4; go("4 x 4 pixels"); r.resolution_x, r.resolution_y = 480, 300
# something unsupported: a warning, not a failure
m = bpy.data.materials.new("estranho"); m.use_nodes = True; t = m.node_tree; b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED"); v = t.nodes.new("ShaderNodeTexVoronoi"); t.links.new(v.outputs["Color"], b.inputs["Base Color"]); b.inputs["Coat Weight"].default_value = 1; me.materials.clear(); me.materials.append(m); go("voronoi"); me.materials.clear(); [me.materials.append(x) for x in old]
# view layers, animation, alpha
vl = s.view_layers.new("outra"); go("duas camadas"); s.view_layers.remove(vl)
s.frame_start, s.frame_end = 1, 3; r.filepath = os.path.join(OUT, "anim_"); bpy.ops.render.render(animation=True); print("USO animacao:", sorted(f for f in os.listdir(OUT) if f.startswith("anim")))
r.film_transparent = True; r.image_settings.color_mode = "RGBA"; go("alfa"); im = bpy.data.images.load(os.path.join(OUT, "alfa.png")); a = np.array(im.pixels[:]).reshape(300, 480, 4)[..., 3]; print("USO alfa: canto %.2f, centro %.2f, media %.3f" % (a[2, 2], a[150, 240], a.mean()))
r.film_transparent = False; s.adreno_rt.denoise = False; f = os.path.join(OUT, "x.blend"); bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); s = bpy.context.scene; print("USO salvo no arquivo:", s.render.engine, s.adreno_rt.samples, s.adreno_rt.denoise)
from bl_ui import properties_material as pm; n0 = "ADRENO_RT" in getattr(pm.EEVEE_MATERIAL_PT_surface, "COMPAT_ENGINES", set()) if hasattr(pm, "EEVEE_MATERIAL_PT_surface") else None
import addon_utils; k = "bl_ext.user_default.adreno_render"; addon_utils.disable(k); print("USO desligado:", hasattr(bpy.types.Scene, "adreno_rt"), [c.__name__ for c in bpy.types.Panel.__subclasses__() if "ADRENO_RT" in getattr(c, "COMPAT_ENGINES", ())][:3]); addon_utils.enable(k); print("USO religado:", hasattr(bpy.types.Scene, "adreno_rt"))
print("USO pastas temporarias deixadas:", [x for x in left() if x not in base])
import shutil; shutil.rmtree(OUT, ignore_errors=True)
