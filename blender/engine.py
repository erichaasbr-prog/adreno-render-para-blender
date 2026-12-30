# SPDX-License-Identifier: GPL-3.0-or-later
"""The render engine: exports the scene, runs the program that drives the GPU, shows its progress. The GPU work is in a separate process, so a driver failure cannot take Blender down."""
import glob
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import bpy
import numpy as np
from . import export
from .translations import _, portuguese

EXE = os.path.join(os.path.dirname(__file__), "bin", "adreno-motor.exe")
ID = "ADRENO_RT"


def sweep():
    """removes what a Blender that was killed while rendering left in the temporary folder, once two days old"""
    for scene in glob.glob(os.path.join(tempfile.gettempdir(), "adreno_*", "cena.bin")):
        try:
            if time.time() - os.path.getmtime(scene) > 2 * 86400: shutil.rmtree(os.path.dirname(scene), ignore_errors=True)
        except OSError: pass


def summary(warnings):
    """one line per kind of approximation, naming the materials"""
    out = []
    for text, names in warnings.items():
        names = sorted(set(names)); out.append(text + (" (%s%s)" % (", ".join(names[:4]), _(" and %d more") % (len(names) - 4) if len(names) > 4 else "") if names else ""))
    return out


class AdrenoRender(bpy.types.RenderEngine):
    bl_idname = ID
    bl_label = "Adreno (ray tracing)"
    bl_use_preview = False
    bl_use_postprocess = True
    bl_use_eevee_viewport = True
    bl_use_shading_nodes_custom = False

    def render(self, depsgraph):
        sweep(); folder = tempfile.mkdtemp(prefix="adreno_")
        try:
            self.run(depsgraph, folder)
        except Exception as e:          # a clear message instead of a traceback in the user's face; the console gets the details
            import traceback
            traceback.print_exc(); self.error_set("Adreno: %s" % e); self.report({"ERROR"}, "Adreno: %s" % e)      # the report also keeps Blender from writing a black file over an earlier render
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def run(self, dg, folder):
        s = dg.scene; r = s.render; opt = s.adreno_rt; k = r.resolution_percentage / 100; w, h = max(int(r.resolution_x * k), 1), max(int(r.resolution_y * k), 1); t0 = time.time()
        if not os.path.exists(EXE):
            raise RuntimeError(_("the program %s is missing; reinstall the extension") % EXE)
        self.update_stats("", "Adreno: " + _("preparing the scene")); scene, out = os.path.join(folder, "cena.bin"), os.path.join(folder, "imagem.raw")
        warnings, info = export.write(dg, scene, w, h, self.camera_override); lines = summary(warnings); t1 = time.time()
        for l in lines:
            print("Adreno | %s: %s" % (_("warning"), l))
        if lines:
            self.report({"WARNING"}, "Adreno: " + "; ".join(lines))
        x0 = y0 = 0; cw, ch = w, h
        if r.use_border:                # rendered whole, delivered cropped
            x0, y0 = int(r.border_min_x * w), int(r.border_min_y * h); cw, ch = max(int(r.border_max_x * w) - x0, 1), max(int(r.border_max_y * h) - y0, 1)
        res = self.begin_result(0, 0, cw, ch, layer=dg.view_layer.name); rect = res.layers[0].passes["Combined"].rect

        def show():
            a = np.fromfile(out, np.float32)
            if a.size == w * h * 4:
                rect.foreach_set(a.reshape(h, w, 4)[y0:y0 + ch, x0:x0 + cw].ravel()); self.update_result(res)

        args = [EXE, scene, out, str(w), str(h), str(opt.samples), "--seed", str(opt.seed + (s.frame_current if opt.animate_seed else 0)), "--stdin"] + (["--pt"] if portuguese() else [])
        if opt.denoise:
            args += ["--oidn", os.path.join(os.path.dirname(bpy.app.binary_path), "blender.shared")]
        lost = stopped = None
        try:
            lost, stopped = self.drive(args, show, opt, info, t0, t1)
            if lost:            # Windows reset the graphics driver (another program, sleep, too much at once): once more, with less work at a time
                print("Adreno | %s: %s" % (_("warning"), _("%s; trying again with less load") % lost)); self.report({"WARNING"}, "Adreno: " + _("the GPU stopped midway; started again with less load"))
                time.sleep(2); lost, stopped = self.drive(args + ["--calm"], show, opt, info, t0, t1)
            if lost:
                raise RuntimeError(lost)
        finally:
            self.end_result(res, cancel=stopped is not False)

    def drive(self, args, show, opt, info, t0, t1):
        """runs the program once; returns (why the GPU was lost or None, whether the user cancelled)"""
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW, encoding="utf-8", errors="replace"); q = queue.Queue()
        threading.Thread(target=lambda: [q.put(l.rstrip()) for l in p.stdout] + [q.put(None)], daemon=True).start()
        error, stopped, finished, tail = None, False, False, []
        try:
            while True:
                if not stopped and self.test_break():
                    stopped = True; p.stdin.close(); self.update_stats("", "Adreno: " + _("canceling")); t_stop = time.time()
                if stopped and time.time() - t_stop > 25:
                    break
                try: l = q.get(timeout=0.1)
                except queue.Empty: continue
                if l is None:
                    break
                tail.append(l); f = l.split(" ")
                if f[0] == "PROG":
                    n, total, sec = int(f[1]), int(f[2]), float(f[3]); left = sec / n * (total - n); self.update_progress(n / total)
                    self.update_stats(_("%d/%d samples") % (n, total), "Adreno: " + (_("%d:%02d left") % divmod(int(left + .5), 60) if n < total else _("denoising") if opt.denoise else _("finishing")))
                elif f[0] == "IMG" and not stopped: show()
                elif f[0] == "ERR": error = l[4:]
                elif f[0] == "WARN": self.report({"WARNING"}, "Adreno: " + l[5:])
                elif f[0] == "DONE": finished = True; print("Adreno | " + _("%d triangles, %d materials, %d lights, %d images | export %.1f s | %s | total %.1f s") % (info["triangles"], info["materials"], info["lights"], info["images"], t1 - t0, l[5:], time.time() - t0))
        finally:
            if p.poll() is None:
                try: p.wait(3)
                except subprocess.TimeoutExpired: p.kill()
        if stopped or finished:
            return None, not finished
        if p.returncode == 3:
            return error or _("the GPU stopped responding"), None
        raise RuntimeError(error or _("the engine stopped without an explanation: %s") % " / ".join(tail[-3:]))
