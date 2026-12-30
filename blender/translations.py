# SPDX-License-Identifier: GPL-3.0-or-later
"""The add-on's texts. English is what the code says; PT is the same in Brazilian Portuguese. The engine has its own few messages in both (t() in main.rs)."""
import ctypes
import bpy

CONTEXT = "Adreno"      # keeps these names apart from Blender's own translations of the same words
NAMES = {               # Blender looks these up by itself
    "Samples": "Amostras",
    "Denoise": "Remover ruído",
    "Seed": "Semente",
    "Vary per Frame": "Variar por quadro",
    "Light Paths (same as Cycles)": "Caminhos da luz (os mesmos do Cycles)",
    "Language": "Idioma",
    "Same as Blender": "O mesmo do Blender",
}
TIPS = {
    "Samples per pixel. More samples: less noise, more time": "Amostras por pixel. Mais amostras: menos ruído, mais tempo",
    "Open Image Denoise, the same one Cycles uses": "Open Image Denoise, o mesmo que o Cycles usa",
    "Changes the noise pattern": "Muda o padrão do ruído",
    "Uses another noise pattern in each frame of the animation": "Usa outro padrão de ruído em cada quadro da animação",
    "Language of the settings and messages of this extension": "Idioma dos ajustes e das mensagens desta extensão",
}
PT = {
    # engine.py
    " and %d more": " e mais %d",
    "the program %s is missing; reinstall the extension": "falta o programa %s; reinstale a extensão",
    "preparing the scene": "preparando a cena",
    "warning": "aviso",
    "%s; trying again with less load": "%s; tentando de novo com menos carga",
    "the GPU stopped midway; started again with less load": "a GPU parou no meio; recomecei com menos carga",
    "canceling": "cancelando",
    "%d/%d samples": "%d/%d amostras",
    "%d:%02d left": "faltam %d:%02d",
    "denoising": "removendo o ruído",
    "finishing": "finalizando",
    "%d triangles, %d materials, %d lights, %d images | export %.1f s | %s | total %.1f s": "%d triângulos, %d materiais, %d luzes, %d imagens | exportar %.1f s | %s | total %.1f s",
    "the GPU stopped responding": "a GPU parou de responder",
    "the engine stopped without an explanation: %s": "o motor parou sem explicação: %s",
    # export.py
    "image not found: %s": "imagem não encontrada: %s",
    "color attribute \"%s\" not found": "cor de vértice \"%s\" não encontrada",
    "object hidden from the camera still shows: %s": "objeto invisível para a câmera ainda aparece: %s",
    "the scene has no visible surface": "a cena não tem nenhuma superfície visível",
    "nodes on the light \"%s\" ignored": "nós na luz \"%s\" ignorados",
    "more than %d lights: the weakest ones have more noise": "mais de %d luzes: as mais fracas têm mais ruído",
    "too many lamps in the scene (%d; the limit is %d)": "cena com lâmpadas demais (%d; o limite é %d)",
    "world with the node \"%s\" not supported: black background": "mundo com nó \"%s\" não suportado: fundo preto",
    "image or sky in the world: using its average color": "imagem ou céu no mundo: uso a cor média",
    "panoramic camera not supported: using perspective": "câmera panorâmica não suportada: uso perspectiva",
    "too many materials in the scene (%d; the limit is 4096)": "cena com materiais demais (%d; o limite é 4096)",
    "the scene has no camera": "a cena não tem câmera",
    "volumes ignored": "volumes ignorados",
    "hair and point clouds ignored": "cabelo e nuvens de pontos ignorados",
    "motion blur ignored": "desfoque de movimento ignorado",
    # nodes.py
    "texture linked to \"%s\" ignored (using the fixed value)": "textura ligada em \"%s\" ignorada (uso o valor fixo)",
    "Bright/Contrast": "Brilho/Contraste",
    "bump strength": "força do relevo",
    "bump distance": "distância do relevo",
    "shader mix": "mistura de shaders",
    "brick squash ignored": "achatamento dos tijolos ignorado",
    "texture linked to the brick color ignored": "textura ligada na cor do tijolo ignorada",
    "too many material nodes in the scene for the GPU": "cena com nós de material demais para a GPU",
    "emission with nodes other than image or brick: using the average color": "emissão com nós além de imagem ou tijolo: uso cor média",
    "node \"%s\" on the normal ignored": "nó \"%s\" na normal ignorado",
    "chained bumps: using only the last one": "relevos encadeados: uso só o último",
    "partial transmission rounded to 0 or 1": "transmissão parcial arredondada para 0 ou 1",
    "%s ignored": "%s ignorado(a)",
    "coat": "verniz",
    "sheen": "brilho de tecido",
    "subsurface scattering": "dispersão sob a superfície",
    "anisotropy": "anisotropia",
    "thin film": "película fina",
    "specular tint ignored": "cor do reflexo ignorada",
    "texture on the emission color ignored": "textura na cor de emissão ignorada",
    "transparency with nodes not supported: treated as opaque": "transparência com nós não suportada: tratado como opaco",
    "translucency uses the same color as the surface": "translucência usa a mesma cor da superfície",
    "displacement ignored": "deslocamento ignorado",
    "%s not supported: using a flat color": "%s não suportado: uso cor lisa",
    "node tree that is too large": "árvore de nós grande demais",
    "coordinates of another object": "coordenada de outro objeto",
    "coordinate \"%s\"": "coordenada \"%s\"",
    "Mapping of the Texture type": "Mapping do tipo Textura",
    "image projection %s": "projeção de imagem %s",
    "noise %s %s": "ruído %s %s",
    "gradient %s": "gradiente %s",
    "alpha of the color ramp": "alfa da rampa de cores",
    "mix %s": "mistura %s",
    "operation %s": "operação %s",
    "combine color in %s": "combinar cor em %s",
    "separate color in %s": "separar cor em %s",
    "node \"%s\"": "nó \"%s\"",
    "more than one kind of coordinates in the same material": "mais de um tipo de coordenada no mesmo material",
    "translucent surface with bricks": "superfície translúcida com tijolos",
    "shader \"%s\"": "shader \"%s\"",
    "empty": "vazio",
}


def choice():
    a = bpy.context.preferences.addons.get(__package__); return getattr(a.preferences, "language", "AUTO") if a else "AUTO"


def portuguese():
    """Blender's own functions always answer in English on the thread that renders, so this reads the preferences"""
    c, v = choice(), bpy.context.preferences.view
    if c != "AUTO": return c == "PT"
    if v.language == "DEFAULT": return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff == 0x16       # the language of Windows
    return v.use_translate_reports and v.language.startswith("pt")


def _(text):
    return PT.get(text, text) if portuguese() else text


def register():
    """gives Blender the names of the settings: under Portuguese only, or under every language when Portuguese was chosen for this extension"""
    t = {(CONTEXT, k): v for k, v in NAMES.items()} | {("*", k): v for k, v in TIPS.items()}; c = choice()
    where = {"AUTO": {"pt"}, "EN": set(), "PT": {"en"} | {l.split("_")[0].split("@")[0] for l in bpy.app.translations.locales}}[c]
    bpy.app.translations.register(__package__, {l: t for l in where})


def unregister():
    bpy.app.translations.unregister(__package__)
