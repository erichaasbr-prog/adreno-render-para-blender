# SPDX-License-Identifier: GPL-3.0-or-later
"""Adreno Render: final renders by path tracing on the ray tracing hardware of Snapdragon X laptops."""
import bpy
from bpy.props import BoolProperty, IntProperty, PointerProperty
from .engine import ID, AdrenoRender


class AdrenoSettings(bpy.types.PropertyGroup):
    samples: IntProperty(name="Amostras", description="Amostras por pixel. Mais amostras: menos ruído, mais tempo", default=384, min=1, max=65536, soft_max=4096)
    denoise: BoolProperty(name="Remover ruído", description="Open Image Denoise, o mesmo que o Cycles usa", default=True)
    seed: IntProperty(name="Semente", description="Muda o padrão do ruído", default=0, min=0, max=2047)
    animate_seed: BoolProperty(name="Variar por quadro", description="Usa outro padrão de ruído em cada quadro da animação", default=True)


class ADRENO_PT_render(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_context, bl_label = "PROPERTIES", "WINDOW", "render", "Adreno"
    COMPAT_ENGINES = {ID}

    @classmethod
    def poll(cls, context):
        return context.engine in cls.COMPAT_ENGINES

    def draw(self, context):
        l = self.layout; l.use_property_split = True; l.use_property_decorate = False; o = context.scene.adreno_rt
        l.prop(o, "samples"); l.prop(o, "denoise"); r = l.row(align=True); r.prop(o, "seed"); r.prop(o, "animate_seed", text="", icon="TIME")
        c = getattr(context.scene, "cycles", None)
        if c:
            h, b = l.panel("adreno_paths", default_closed=True); h.label(text="Caminhos da luz (os mesmos do Cycles)")
            if b:
                for k in ("max_bounces", "diffuse_bounces", "glossy_bounces", "transmission_bounces", "sample_clamp_direct", "sample_clamp_indirect", "blur_glossy"): b.prop(c, k)


CLASSES = (AdrenoSettings, ADRENO_PT_render, AdrenoRender)
# property panels of Blender and Cycles that also make sense for this engine
CYCLES_PANELS = {"CYCLES_MATERIAL_PT_preview", "CYCLES_MATERIAL_PT_surface", "CYCLES_LIGHT_PT_light", "CYCLES_LIGHT_PT_beam_shape", "CYCLES_WORLD_PT_surface", "CYCLES_OBJECT_PT_visibility", "CYCLES_OBJECT_PT_visibility_ray_visibility"}
SKIP = {"VIEWLAYER_PT_filter", "VIEWLAYER_PT_layer_passes", "RENDER_PT_freestyle", "RENDER_PT_simplify", "RENDER_PT_simplify_viewport", "RENDER_PT_simplify_render"}
changed = []


def panels():
    for p in bpy.types.Panel.__subclasses__():
        e = getattr(p, "COMPAT_ENGINES", None)
        if e and p.__name__ not in SKIP and ("BLENDER_RENDER" in e or p.__name__ in CYCLES_PANELS):
            yield p
        for q in p.__subclasses__():
            if q.__name__ in CYCLES_PANELS:
                yield q


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.adreno_rt = PointerProperty(type=AdrenoSettings)
    for p in panels():
        if ID not in p.COMPAT_ENGINES:
            changed.append((p, "COMPAT_ENGINES" in vars(p), p.COMPAT_ENGINES)); p.COMPAT_ENGINES = p.COMPAT_ENGINES | {ID}


def unregister():
    for p, own, old in changed:
        if own: p.COMPAT_ENGINES = old
        else: del p.COMPAT_ENGINES
    changed.clear(); del bpy.types.Scene.adreno_rt
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
