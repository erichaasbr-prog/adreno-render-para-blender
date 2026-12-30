# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic charts rendered by both engines. args: <nos|luz> <out dir>. 'nos': one tile per node, lit by a uniform white sky, so a tile's pixels equal its colour."""
import bpy, sys, math, time
kind, out = sys.argv[sys.argv.index("--") + 1:]
[bpy.data.objects.remove(o) for o in list(bpy.data.objects)]
s = bpy.context.scene; r = s.render; s.world = bpy.data.worlds.new("w"); s.world.use_nodes = True; bgn = next(n for n in s.world.node_tree.nodes if n.type == "BACKGROUND")
r.use_compositing = False; r.image_settings.file_format = "OPEN_EXR"; r.image_settings.color_depth = "32"; r.image_settings.color_mode = "RGBA"


def mat(name, build, surf="ShaderNodeBsdfDiffuse"):
    m = bpy.data.materials.new(name); m.use_nodes = True; t = m.node_tree; t.nodes.clear(); o = t.nodes.new("ShaderNodeOutputMaterial"); b = t.nodes.new(surf); t.links.new(b.outputs[0], o.inputs[0]); build(t, b); return m


def N(t, kind, sets={}, **props):
    n = t.nodes.new("ShaderNode" + kind)
    for k, v in props.items(): setattr(n, k, v)
    for k, v in sets.items():
        i = n.inputs[k]
        if isinstance(v, bpy.types.NodeSocket): t.links.new(v, i)
        else: i.default_value = v
    return n


import importlib, shutil
eng = importlib.import_module("bl_ext.user_default.adreno_render.engine"); keep = shutil.rmtree


def shoot(name, spp, both=("a", "c")):
    eng.shutil = type("S", (), {"rmtree": staticmethod(lambda f, **k: (shutil.copy(f + "\\cena.bin", out + "\\s_" + name + ".scene"), keep(f, **k)))})
    for e in both:
        r.engine = "ADRENO_RT" if e == "a" else "CYCLES"; r.filepath = "%s\\%s_%s.exr" % (out, name, e)
        if e == "a": s.adreno_rt.samples, s.adreno_rt.denoise = spp, False
        else: s.cycles.samples, s.cycles.use_adaptive_sampling, s.cycles.use_denoising = spp, False, False
        t = time.time(); bpy.ops.render.render(write_still=True); print("TC", name, e, "%.1f s" % (time.time() - t), flush=True)


def obj(name, me, loc=(0, 0, 0), m=None):
    o = bpy.data.objects.new(name, me); o.location = loc; s.collection.objects.link(o)
    if m: me.materials.append(m)
    return o


def camera(**k):
    c = bpy.data.cameras.new("c"); o = bpy.data.objects.new("c", c); s.collection.objects.link(o); s.camera = o
    for a, v in k.items(): setattr(c, a, v)
    return o


if kind == "nos":
    img = bpy.data.images.new("grid", 256, 128, alpha=True); img.generated_type = "COLOR_GRID"; img2 = bpy.data.images.new("grid2", 256, 128, alpha=True); img2.generated_type = "COLOR_GRID"
    g = bpy.data.node_groups.new("grupo", "ShaderNodeTree"); g.interface.new_socket("Cor", in_out="INPUT", socket_type="NodeSocketColor"); g.interface.new_socket("F", in_out="INPUT", socket_type="NodeSocketFloat"); g.interface.new_socket("Saida", in_out="OUTPUT", socket_type="NodeSocketColor")
    gi, go = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput"); q = N(g, "Gamma", {"Color": gi.outputs[0], "Gamma": 2.0}); x = N(g, "Mix", data_type="RGBA"); g.links.new(gi.outputs[1], x.inputs[0]); g.links.new(q.outputs[0], x.inputs[6]); g.links.new(gi.outputs[0], x.inputs[7]); g.links.new(x.outputs[2], go.inputs[0])
    noise = lambda t, **k: N(t, "TexNoise", {"Scale": 4.0, **k}); wave = lambda t, **k: N(t, "TexWave", {"Scale": 1.0}, **k); T = []

    def tile(name, f): T.append((name, f))

    def ramp(t, src, inter, stops):
        n = N(t, "ValToRGB", {0: src}); e = n.color_ramp; e.interpolation = inter
        while len(e.elements) < len(stops): e.elements.new(.5)
        for el, (p, c) in zip(e.elements, stops): el.position = p; el.color = (*c, 1)
        return n.outputs[0]

    ST = [(.2, (.8, .1, .1)), (.45, (.1, .7, .2)), (.6, (.1, .2, .9)), (.85, (.9, .9, .3))]
    tile("ruido", lambda t: noise(t).outputs[0]); tile("ruido cor distorcido", lambda t: noise(t, Distortion=2.0, Detail=3.5, Roughness=.6, Lacunarity=2.3).outputs[1])
    tile("ruido sem normalizar", lambda t: N(t, "TexNoise", {"Scale": 3.0}, normalize=False).outputs[1]); tile("ruido objeto", lambda t: noise(t, Vector=N(t, "TexCoord").outputs["Object"]).outputs[0])
    tile("onda X", lambda t: N(t, "TexWave", {"Scale": 1.0, "Distortion": 6.0, "Detail": 3.0}).outputs[1]); tile("onda aneis", lambda t: wave(t, wave_type="RINGS", rings_direction="SPHERICAL", wave_profile="SAW").outputs[0]); tile("onda diagonal", lambda t: wave(t, bands_direction="DIAGONAL", wave_profile="TRI").outputs[0])
    tile("tijolo", lambda t: N(t, "TexBrick", {"Scale": 5.0, "Bias": .2, "Color1": (.8, .2, .1, 1), "Color2": (.2, .1, .5, 1), "Mortar": (.9, .9, .8, 1)}).outputs[0]); tile("tijolo fator", lambda t: N(t, "TexBrick", {"Scale": 3.0, "Mortar Size": .06, "Mortar Smooth": .7}, offset=.3, offset_frequency=3).outputs[1])
    tile("xadrez", lambda t: N(t, "TexChecker", {"Scale": 5.0, "Color1": (.8, .1, .1, 1), "Color2": (.1, .1, .8, 1)}).outputs[0]); tile("gradiente", lambda t: N(t, "TexGradient", {"Vector": N(t, "TexCoord").outputs["Object"]}, gradient_type="SPHERICAL").outputs[0]); tile("gradiente linear", lambda t: N(t, "TexGradient", gradient_type="EASING").outputs[0])
    for i in ("LINEAR", "CONSTANT", "EASE"): tile("rampa " + i, lambda t, i=i: ramp(t, N(t, "TexGradient").outputs[1], i, ST))
    for b in ("MIX", "MULTIPLY", "ADD", "SUBTRACT", "SCREEN", "OVERLAY", "DARKEN", "LIGHTEN", "DIFFERENCE", "DIVIDE", "SOFT_LIGHT", "LINEAR_LIGHT"):
        def f(t, b=b):
            n = N(t, "Mix", data_type="RGBA", blend_type=b, clamp_result=True); n.inputs[0].default_value = .7; t.links.new(noise(t).outputs[1], n.inputs[6]); t.links.new(ramp(t, N(t, "TexGradient").outputs[1], "LINEAR", ST), n.inputs[7]); return n.outputs[2]
        tile("mistura " + b, f)
    for op, v in (("POWER", 2.5), ("MODULO", .3), ("SINE", 0), ("LESS_THAN", .5), ("MULTIPLY_ADD", .5), ("SQRT", 0), ("DIVIDE", 2.0)):
        tile("conta " + op, lambda t, op=op, v=v: N(t, "Math", {0: noise(t).outputs[0], 1: v, 2: .1}, operation=op, use_clamp=True).outputs[0])
    vec = lambda t: N(t, "TexCoord").outputs["Generated"]
    for op in ("NORMALIZE", "CROSS_PRODUCT", "SCALE", "FRACTION"): tile("vetor " + op, lambda t, op=op: N(t, "VectorMath", {0: vec(t), **({1: (.3, .5, .9)} if op == "CROSS_PRODUCT" else {"Scale": .5} if op == "SCALE" else {})}, operation=op).outputs[0])
    tile("matiz", lambda t: N(t, "HueSaturation", {"Hue": .7, "Saturation": 1.3, "Value": .8, "Fac" if "Fac" in N(t, "HueSaturation").inputs else "Factor": .9, "Color": ramp(t, N(t, "TexGradient").outputs[1], "LINEAR", ST)}).outputs[0]); tile("brilho", lambda t: N(t, "BrightContrast", {0: noise(t).outputs[1], 1: .1, 2: .5}).outputs[0]); tile("gama", lambda t: N(t, "Gamma", {0: noise(t).outputs[1], 1: 2.2}).outputs[0]); tile("inverter", lambda t: N(t, "Invert", {0: .8, 1: noise(t).outputs[1]}).outputs[0])
    tile("faixa", lambda t: N(t, "MapRange", {0: noise(t).outputs[0], 1: .3, 2: .7, 3: .1, 4: .9}).outputs[0]); tile("limitar", lambda t: N(t, "Clamp", {0: noise(t).outputs[0], 1: .4, 2: .55}).outputs[0]); tile("cinza", lambda t: N(t, "RGBToBW", {0: noise(t).outputs[1]}).outputs[0])
    tile("mapeamento girado", lambda t: N(t, "TexBrick", {"Scale": 4.0, "Vector": N(t, "Mapping", {"Vector": N(t, "TexCoord").outputs["Object"], "Location": (.2, .1, 0), "Rotation": (.2, .3, .5), "Scale": (1.0, 2.0, 1.0)}).outputs[0]}).outputs[0])

    def sep(t):
        a = N(t, "SeparateXYZ", {0: vec(t)}); return N(t, "CombineXYZ", {0: a.outputs[1], 1: N(t, "Math", {0: a.outputs[0], 1: a.outputs[1]}, operation="ADD", use_clamp=True).outputs[0], 2: .3}).outputs[0]
    tile("separar e combinar", sep)
    for e in ("REPEAT", "MIRROR", "CLIP", "EXTEND"): tile("imagem " + e, lambda t, e=e: N(t, "TexImage", {"Vector": N(t, "Mapping", {"Vector": N(t, "TexCoord").outputs["UV"], "Location": (-.3, -.2, 0), "Scale": (2.0, 1.7, 1.0)}).outputs[0]}, image=img if e == "REPEAT" else img2, extension=e).outputs[0])
    tile("imagem uv simples", lambda t: N(t, "TexImage", image=img).outputs[0]); tile("imagem caixa", lambda t: N(t, "TexImage", {"Vector": N(t, "TexCoord").outputs["Object"]}, image=img, projection="BOX").outputs[0])
    tile("obj + gerada", lambda t: (lambda n: (t.links.new(N(t, "TexBrick", {"Scale": 3.0, "Vector": N(t, "TexCoord").outputs["Object"]}).outputs[0], n.inputs[6]), t.links.new(noise(t).outputs[1], n.inputs[7]), setattr(n.inputs[0], "default_value", .4), n.outputs[2])[-1])(N(t, "Mix", data_type="RGBA")))

    def grp(t):
        n = t.nodes.new("ShaderNodeGroup"); n.node_tree = g; t.links.new(noise(t).outputs[1], n.inputs[0]); n.inputs[1].default_value = .3; k = t.nodes.new("NodeReroute"); t.links.new(n.outputs[0], k.inputs[0]); return k.outputs[0]
    tile("grupo", grp); tile("cor de vertice", lambda t: N(t, "VertexColor", layer_name="cv").outputs[0]); tile("posicao", lambda t: N(t, "VectorMath", {0: N(t, "NewGeometry").outputs["Position"]}, operation="FRACTION").outputs[0])
    C = 10; R = math.ceil(len(T) / C)
    for i, (name, f) in enumerate(T):
        me = bpy.data.meshes.new(name); me.from_pydata([(-.5, -.5, .01), (.5, -.5, .02), (.5, .5, .01), (-.5, .5, 0)], [], [(0, 1, 2, 3)]); uv = me.uv_layers.new(name="u"); [setattr(uv.uv[j], "vector", p) for j, p in enumerate(((0, 0), (1, 0), (1, 1), (0, 1)))]
        cv = me.color_attributes.new("cv", "FLOAT_COLOR", "POINT"); [setattr(cv.data[j], "color", c) for j, c in enumerate(((1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1), (.5, .5, .5, 1)))]
        obj(name, me, (i % C, -(i // C), 0), mat(name, lambda t, b: t.links.new(f(t), b.inputs[0]) and None)); print("TILE", i, name)
    bgn.inputs[0].default_value = (1, 1, 1, 1); c = camera(type="ORTHO", ortho_scale=C); c.location = ((C - 1) / 2, -(R - 1) / 2, 3); r.resolution_x, r.resolution_y = C * 80, R * 80; s.cycles.max_bounces = 0
    shoot("nos", 32)
else:
    bgn.inputs[0].default_value = (.5, .7, 1, 1); bgn.inputs[1].default_value = .15; import bmesh
    P = lambda m, **k: [n.inputs[a.replace("_", " ")].__setattr__("default_value", v) for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED" for a, v in k.items()]

    def pm(name, build=lambda t, b: None, **k): m = mat(name, build, "ShaderNodeBsdfPrincipled"); P(m, **k); return m

    def box(name, lo, hi, m):
        x, y, z = zip(lo, hi); v = [(a, b, c) for a in x for b in y for c in z]; me = bpy.data.meshes.new(name); me.from_pydata(v, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]); return obj(name, me, m=m)

    def ball(x, y, R, m, z=None):
        b = bmesh.new(); bmesh.ops.create_uvsphere(b, u_segments=48, v_segments=24, radius=R); me = bpy.data.meshes.new("ball"); b.to_mesh(me); [setattr(p, "use_smooth", True) for p in me.polygons]; return obj("ball", me, (x, y, R if z is None else z), m)
    white = pm("branco", Base_Color=(.8, .8, .8, 1), Roughness=.6); green = pm("verde", Base_Color=(.1, .4, .1, 1), Roughness=.9)
    box("piso", (-4, -4, -.1), (4, 4, 0), pm("piso", Base_Color=(.5, .45, .4, 1), Roughness=.25)); box("fundo", (-4, 3, 0), (4, 3.1, 3), white); box("lado", (-4.1, -4, 0), (-4, 3, 3), green)
    ball(-2.6, 1, .5, pm("espelho", Metallic=1.0, Roughness=.02, Base_Color=(.9, .9, .9, 1))); ball(-1.3, 1, .5, pm("ouro", Metallic=1.0, Roughness=.35, Base_Color=(.9, .6, .2, 1))); ball(0, 1, .5, pm("agua", Transmission_Weight=1.0, Roughness=.0, IOR=1.33)); ball(1.3, 1, .5, pm("fosco", Transmission_Weight=1.0, Roughness=.3, IOR=1.5, Base_Color=(.9, .5, .5, 1))); ball(2.6, 1, .5, pm("ior alto", IOR=2.2, Roughness=.1, Base_Color=(.1, .1, .5, 1)))
    ball(-2, -.6, .3, pm("sem brilho", Specular_IOR_Level=0.0, Base_Color=(.7, .2, .2, 1))); ball(-1, -.6, .3, pm("aceso", Emission_Strength=1.5, Emission_Color=(1, .4, .1, 1), Base_Color=(.2, .2, .2, 1))); ball(0, -.6, .3, pm("meio transparente", Alpha=.4, Base_Color=(.2, .6, .8, 1)))
    bump = lambda t, b: t.links.new(N(t, "Bump", {"Strength": .5, "Distance": .02, "Height": N(t, "TexNoise", {"Scale": 6.0, "Vector": N(t, "TexCoord").outputs["Object"]}).outputs[0]}).outputs[0], b.inputs["Normal"]); ball(1, -.6, .3, pm("relevo", bump, Base_Color=(.6, .6, .6, 1), Roughness=.4))

    def leaf(name, col, trans, f):
        m = bpy.data.materials.new(name); m.use_nodes = True; t = m.node_tree; t.nodes.clear(); a = N(t, "BsdfPrincipled", {"Base Color": (*col, 1), "Roughness": .5}); b = N(t, "BsdfTranslucent", {0: (*trans, 1)}); x = N(t, "MixShader", {0: f}); o = t.nodes.new("ShaderNodeOutputMaterial"); t.links.new(a.outputs[0], x.inputs[1]); t.links.new(b.outputs[0], x.inputs[2]); t.links.new(x.outputs[0], o.inputs[0]); return m
    me = bpy.data.meshes.new("folha"); me.from_pydata([(1.6, -1, .1), (2.4, -.8, .1), (2.4, -.4, 1), (1.6, -.6, 1)], [], [(0, 1, 2, 3)]); obj("folha", me, m=leaf("folha", (.1, .5, .1), (.5, .7, .1), .4))
    # instances through a collection, and lamps of every kind
    c2 = bpy.data.collections.new("inst"); ob = ball(0, 0, .12, green, .12); s.collection.objects.unlink(ob); c2.objects.link(ob)
    for i in range(6): e = bpy.data.objects.new("i%d" % i, None); e.instance_type = "COLLECTION"; e.instance_collection = c2; e.location = (-1.5 + i * .6, -1.6, 0); e.scale = (1, 1, 1 + i * .3); s.collection.objects.link(e)

    def light(kind, loc, energy, rot=(0, 0, 0), col=(1, 1, 1), **k):
        d = bpy.data.lights.new(kind, kind); d.energy = energy; d.color = col; [setattr(d, a, v) for a, v in k.items()]; o = bpy.data.objects.new(kind, d); o.location = loc; o.rotation_euler = rot; s.collection.objects.link(o); return o
    light("POINT", (-3, -1, 2.4), 40, col=(1, .8, .6), shadow_soft_size=.1); light("SPOT", (3, -1, 2.6), 120, (0, .4, 0), col=(.6, .8, 1), shadow_soft_size=.05, spot_size=.9, spot_blend=.4); light("SUN", (0, 0, 5), .6, (.6, .3, 0), angle=.05)
    light("AREA", (0, 0, 2.8), 40, shape="DISK", size=.8); light("AREA", (-1.5, 2, 2.8), 25, (.3, 0, 0), (1, .7, .7), shape="ELLIPSE", size=1.2, size_y=.4); q = light("AREA", (2, 2.5, 2), 25, (-1.2, 0, 0), (.7, 1, .7), shape="RECTANGLE", size=1.0, size_y=.3); q.visible_camera = True
    c = camera(lens=30); c.location = (0, -5.5, 2.2); c.rotation_euler = (1.32, 0, 0); r.resolution_x, r.resolution_y = 900, 560; shoot("luz", 200)
    r.resolution_x, r.resolution_y = 360, 480; c.data.shift_x, c.data.shift_y = .1, -.08; c.data.clip_start = 4.6; r.film_transparent = True; shoot("retrato", 100)
    c.data.clip_start = .1; r.film_transparent = False; c.data.dof.use_dof = True; c.data.dof.focus_distance = 6.4; c.data.dof.aperture_fstop = .15; r.resolution_x, r.resolution_y = 480, 320; shoot("foco", 150); c.data.dof.use_dof = False
    r.use_border = True; r.border_min_x, r.border_max_x, r.border_min_y, r.border_max_y = .25, .7, .2, .8; shoot("borda", 60); r.use_crop_to_border = True; shoot("recorte", 60)
