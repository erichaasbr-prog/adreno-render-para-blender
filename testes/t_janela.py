# SPDX-License-Identifier: GPL-3.0-or-later
"""F12 in a real window: the texts shown while it renders, on the thread that renders, and pictures of the settings and of the preferences. Use a Blender with its own BLENDER_USER_RESOURCES. Quits by itself.
usage: blender --window-geometry 60 60 1100 700 --python t_janela.py -- <out dir> <AUTO, EN or PT>"""
import bpy, os, re, sys, time
OUT, LANG = sys.argv[sys.argv.index("--") + 1:][:2]; K = "bl_ext.user_default.adreno_render"; st = {"k": 0, "t": 0.0}; ev, texts = [], []
say = lambda *a: print("JAN", LANG, *a, flush=True); bpy.context.preferences.view.show_splash = False
H = bpy.app.handlers; H.render_complete.append(lambda *a: ev.append("complete")); H.render_cancel.append(lambda *a: ev.append("cancelled"))
H.render_stats.append(lambda *a: texts.append(re.sub(r"\d+", "#", " ".join(str(x) for x in a if isinstance(x, str)))))


def picture(w, name):
    with bpy.context.temp_override(window=w): bpy.ops.screen.screenshot(filepath=os.path.join(OUT, "%s_%s.png" % (name, LANG)))


def step():
    s = bpy.context.scene; ws = bpy.context.window_manager.windows; k = st["k"]
    if k == 0:
        p = bpy.context.preferences; p.view.render_display_type = "NONE"; p.addons[K].preferences.language = LANG; s.render.engine = "ADRENO_RT"
        x = next(x for x in ws[0].screen.areas if x.type == "VIEW_3D"); x.type = "PROPERTIES"; x.spaces[0].context = "RENDER"; st["k"] = 1; return 1.0
    if k == 1:
        picture(ws[0], "panel"); s.render.resolution_x, s.render.resolution_y = 960, 600; s.adreno_rt.samples = 64; st["k"], st["t"] = 2, time.time()
        with bpy.context.temp_override(window=ws[0]): bpy.ops.render.render("INVOKE_DEFAULT")
        return 0.1
    if k == 2:
        if bpy.app.is_job_running("RENDER") and time.time() - st["t"] < 25: return 0.1
        say("F12", ev, "%.1f s" % (time.time() - st["t"]), "texts:", sorted({t for t in texts if t.strip()}))
        with bpy.context.temp_override(window=ws[0]): bpy.ops.screen.userpref_show(section="ADDONS")
        bpy.context.window_manager.addon_search = "Adreno"; bpy.ops.preferences.addon_expand(module=K); st["k"] = 3; return 1.5
    picture(ws[-1], "preferences"); bpy.ops.wm.quit_blender(); return None


bpy.app.timers.register(step, first_interval=2.0)
