# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks that every text of the extension has its Portuguese translation, with the same blanks, and that none is left over. No Blender needed. args: <blender folder of this repository>"""
import ast, os, re, sys, types
folder = sys.argv[1]; sys.modules["bpy"] = types.ModuleType("bpy"); space = {"__package__": "x", "__name__": "translations"}
exec(open(os.path.join(folder, "translations.py"), encoding="utf-8").read(), space); PT, NAMES, TIPS = space["PT"], space["NAMES"], space["TIPS"]; used, names, tips, bad = set(), set(), set(), []
for f in sorted(os.listdir(folder)):
    if not f.endswith(".py") or f == "translations.py": continue
    tree = ast.parse(open(os.path.join(folder, f), encoding="utf-8").read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id == "_" and n.args:
                if isinstance(n.args[0], ast.Constant): used.add(n.args[0].value)
                elif f == "nodes.py" and isinstance(n.args[0], ast.Name): used |= {"coat", "sheen", "subsurface scattering", "anisotropy", "thin film"}     # _(what)
                else: bad.append("%s:%d variable text" % (f, n.lineno))
            for k in n.keywords:
                if f == "__init__.py" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                    if k.arg == "description": tips.add(k.value.value)
                    if k.arg == "name" or (k.arg == "text" and k.value.value): names.add(k.value.value)
names.add("Same as Blender"); blanks = lambda t: re.findall(r"%[.\d]*[a-z%]", t)
for what, a, b in (("message", used, set(PT)), ("name", names, set(NAMES)), ("description", tips, set(TIPS))):
    bad += ["%s without translation: %r" % (what, x) for x in sorted(a - b)] + ["%s translated but not used: %r" % (what, x) for x in sorted(b - a)]
bad += ["different blanks: %r" % k for k, v in PT.items() if blanks(k) != blanks(v)]
print("%d messages, %d names, %d descriptions" % (len(used), len(names), len(tips))); print("\n".join(bad) or "all translated"); sys.exit(bool(bad))
