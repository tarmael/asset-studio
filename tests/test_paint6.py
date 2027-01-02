"""Texturing with Kandinsky3D-tex (app/paint6.py): the studio's own renderer and baker on a simple shape, and what the queue starts.
The model itself is a stand-in. No GPU needed. Run: python tests/test_paint6.py"""
import ast, json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(HERE, "..", "app"); T = tempfile.mkdtemp(); CFG = T + "/config.json"; shutil.copy(os.path.join(HERE, "..", "config", "config.json"), CFG)
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=CFG, GPU_SYSFS="/nonexistent", MODELS_ROOT=T + "/models"); os.makedirs(T + "/system"); os.makedirs(T + "/models"); sys.path.insert(0, APP)
import numpy as np, trimesh
from PIL import Image
import paint6 as P, catalog, server as S, tuning
fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what, flush=True); fails.extend([] if ok else [what])

# nothing of Hunyuan3D, in it or in what it imports
seen, todo = set(), ["paint6"]
while todo:
    n = todo.pop(); p = os.path.join(APP, n + ".py")
    if n in seen or not os.path.exists(p): continue
    seen.add(n); tree = ast.walk(ast.parse(open(p, encoding="utf-8").read()))
    for x in tree: todo += [a.name.split(".")[0] for a in x.names] if isinstance(x, ast.Import) else [x.module.split(".")[0]] if isinstance(x, ast.ImportFrom) and x.module else []
    bad = [t for t in todo if t.startswith(("hy3d", "hunyuan", "texture3d", "custom_rasterizer", "mesh_processor"))]; check(not bad, f"{n}.py runs nothing of Hunyuan3D's {bad or ''}")

# a block, each of its sides painted another colour
box = trimesh.creation.box((.6, 1., .4)); box.export(T + "/box.glb"); m = P.prepare(T + "/box.glb", 40000, 256, False)
check(len(m.faces) == 12 and m.visual.uv.min() >= 0 and m.visual.uv.max() <= 1, "the shape is laid out"); names = {"front": (0, 0, 1), "left": (1, 0, 0), "back": (0, 0, -1), "right": (-1, 0, 0), "top": (0, 1, 0), "bottom": (0, -1, 0)}
pic = lambda w, h, c: (lambda i: (i.paste(c + (255,), (100, 100, 100 + w, 100 + h)), i)[1])(Image.new("RGBA", (w + 200, h + 200), (0, 0, 0, 0))); red = pic(600, 1000, (230, 20, 20)); g = P.guides(m, red)
check(g["position"].shape == (6, 512, 512, 3) and g["mask"][0].sum() > g["mask"][1].sum() > 0 and np.ptp(np.nonzero(g["mask"][0])[0]) == 511, "the model sees six views, the front one widest and as tall as the picture")
paint = np.array([(.2, .2, .2), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, 0, 1), (0, 1, 1)]); maps = np.zeros((6, 512, 512, 6)); maps[..., :3] = paint[:, None, None]; maps[..., 3], maps[..., 4] = .25, .75
def colours(pics):
    P.bake(m, g, maps, pics, 256, T + "/out.glb"); o = trimesh.load(T + "/out.glb", force="mesh"); mat = o.visual.material; a, b = (np.asarray(t.convert("RGB")) for t in (mat.baseColorTexture, mat.metallicRoughnessTexture)); out = {}
    for n, d in names.items():
        f = np.flatnonzero(o.face_normals @ d > .9); uv = o.visual.uv[o.faces[f[0]]].mean(0); x, y = int(uv[0] * 256), int((1 - uv[1]) * 256); out[n] = (a[y, x], b[y, x])
    return out
c = colours({}); near = lambda x, want: np.abs(np.asarray(x, int) - np.asarray(want)).max() < 12
check(near(c["front"][0], (51,) * 3) and near(c["top"][0], (255, 0, 255)) and len({tuple(v[0]) for v in c.values()}) == 6, "every side gets its own view's colour"); check(near(c["front"][1], (255, 191, 64)), "metal and roughness go where a game engine looks for them")
k = {n: int(np.argmin([np.abs(v[0] / 255 - q).max() for q in paint])) for n, v in c.items()}; check(all(k[n] == i for n, i in P.SIDE.items()), f"left is the model's own left, and your pictures go to the same side {k}")
check(near(colours({"front": red})["front"][0], (230, 20, 20)) and near(colours({"back": red})["back"][0], (230, 20, 20)), "your picture goes straight on"); check(near(colours({"front": pic(1000, 400, (230, 20, 20))})["front"][0], (51,) * 3), "one of another shape is left out")

o = trimesh.load(T + "/out.glb", force="mesh", process=False); check(np.abs((o.vertex_normals[o.faces] * o.face_normals[:, None]).sum(2)).min() > .99, "a block's edges stay hard")
ball = trimesh.creation.icosphere(3); ball.export(T + "/ball.glb"); P.prepare(T + "/ball.glb", 40000, 256, False).export(T + "/b2.glb", include_normals=True); b = P.load_mesh(T + "/b2.glb")
check(len(b.vertices) > len(ball.vertices) and (b.vertex_normals * P.unit(b.vertices)).sum(1).min() > .995, "a ball stays smooth across its texture's cuts, also after saving")
maps[..., 3] = .95; maps[..., 4] = .5; P.bake(m, g, maps, {}, 256, T + "/out.glb", "none"); mr = np.asarray(trimesh.load(T + "/out.glb", force="mesh").visual.material.metallicRoughnessTexture.convert("RGB"))
check(mr[..., 2].max() == 0 and mr[..., 1].min() >= 203, "'none' leaves nothing metal"); rng = np.random.default_rng(1); flat = .3 + rng.normal(0, .01, (20000, 3)); shiny = .35 + rng.normal(0, .15, (20000, 3))
check(P.follow(flat, shiny)(flat).std() < .03 and abs(P.follow(flat, shiny)(flat).mean() - .35) < .01, "a shiny picture changes the colour of matt paint, and doesn't make it blotchy")
skin, hair = np.array([.93, .72, .58]), np.array([.85, .63, .34]); two = np.repeat([skin, hair], 10000, 0) + rng.normal(0, .02, (20000, 3)); fit = P.follow(two, two + np.repeat([(.04, .05, .06), (-.03, -.02, -.06)], 10000, 0))(np.array([skin, hair]))
check(np.abs(fit - [skin + (.04, .05, .06), hair + (-.03, -.02, -.06)]).max() < .015, "blond hair and skin each keep to their own colour")

# a face drawn a little too high and too narrow is moved onto the painted one, which follows the shape
def face(h, cy, wide):
    y, x = np.mgrid[:h, :h] / h; im = np.full((h, h, 3), .8, np.float32)
    for dx, dy, r in ((-.07 * wide, -.05, .022), (.07 * wide, -.05, .022), (0, .02, .018), (0, .08, .03)): im[((x - .5 - dx) ** 2 + (y - cy - dy) ** 2) < r * r] = .15
    return im
M = np.zeros((1024, 1024), bool); M[100:920, 200:820] = True; W = np.dstack([face(1024, .48, .9), M]).astype(np.float32); dx, dy = P.settle(W, face(512, .5, 1), M); spot = lambda x, y: (x * 1024 + dx[int(y * 1024), int(x * 1024)], y * 1024 + dy[int(y * 1024), int(x * 1024)])
off = [np.hypot(*(np.array(spot(x, y)) / 1024 - w)) for x, y, w in ((.43, .45, (.437, .43)), (.57, .45, (.563, .43)), (.5, .52, (.5, .5)), (.5, .58, (.5, .56)))]
check(max(off) < .006, f"a drawn face is moved onto the modelled one (at most {max(off) * 100:.1f}% off, was 2.1%)"); check(np.hypot(dx, dy).max() <= .0301 * 1024, "and nothing is moved far")

# the painted views' own lines: off the surface behind an edge and off the side of a face, not off a crate
M = np.ones((120, 120), bool); z = np.zeros((120, 120)); z[:, 60:] = .1; im = np.full((120, 120, 6), .8, np.float32); im[:, 57:60] = .1; im[30:90, 20:22] = .1; im[:, 90:] = .1
a, hit, _ = P.unline(im, z, M, 4); check(a[:, 50:60, :3].min() > .75 and hit[:, 57:60].all() and a[60, 20, 0] < .2 and a[60, 100, 0] < .2, "the line round a near thing is taken off what is behind it, and nothing else")
# an eyebrow lies along the edge of the brow (the lower part is further back); the line at the jaw is thin, the brow thick
H = 300; M2 = np.ones((H, H), bool); z2 = np.zeros((H, H), np.float32); z2[:150] = .01; z2[230:] = -.05; face = np.full((H, H, 3), .8, np.float32); face[138:154, 100:180] = .1; face[226:231] = .05
a = P.unline(face, z2, M2, 12, drawing=True)[0]; check(a[140:152, 104:176].max() < .2 and a[226:231, 20:280].min() > .6, "a thick eyebrow on the edge of the brow stays, the thin outline of the jaw goes")
a = P.unline(face, z2, M2, 12)[0]; check(a[142:150, 110:170].max() > .6, "in a painted view everything dark on such an edge goes, as before")
# the nose: a cartoon's black line on it goes, mouth and eyes stay, and a softly shaded nose is left alone. The head is a quarter of the figure
yy, xx = np.mgrid[:512, :512]; M3 = ((xx - 256) ** 2 / 55 ** 2 + (yy - 62) ** 2 / 62 ** 2 < 1) | ((np.abs(xx - 256) < 24) & (yy > 100) & (yy < 500)); z3 = np.where(yy < 120, .1 - ((xx - 256) / 400.) ** 2, .0) + np.where((np.abs(xx - 256) < 9) & (yy > 62) & (yy < 90), .03, 0)
chin, tip, x = P.profile(z3, M3); check(0 <= 120 - chin <= 8 and 0 <= 90 - tip <= 8 and abs(x - 256) <= 3, f"chin and nose are found from the shape, on a big head too ({chin}, {tip}, {x})")
lum = np.full((512, 512), .7); lum[62:90, 254:258] = .08; lum[62:90, 258:263] = .5; lum[97:99, 235:277] = .08; lum[60:66, 225:240] = .1; q = np.stack([xx.ravel(), yy.ravel(), yy.ravel()], 1).astype(float)
cut = P.drawn_nose(q, lum.ravel(), (chin, tip, x, 0), lum.ravel() > 0).reshape(512, 512); check(cut[64:88, 254:263].mean() > .95 and not cut[95:].any() and not cut[:, :240].any(), "the drawn line of the nose goes with its shadow; mouth and eyes stay")
lum[62:90, 254:263] = .55; lum[87:89, 250:253] = lum[87:89, 259:262] = .15; check(not P.drawn_nose(q, lum.ravel(), (chin, tip, x, 0), lum.ravel() > 0).any(), "a shaded nose with two nostrils stays as it is")
rng = np.random.default_rng(0); lum = np.full((512, 512), .7) * rng.uniform(.7, 1.3, (512, 512)); lum[62:90, 254:258] = .2; check(not P.drawn_nose(q, lum.ravel(), (chin, tip, x, 0), lum.ravel() > 0).any(), "nor is a dark stroke on painted skin taken for a cartoon's")
a = P.unink(im, z, M); check(a[60, 18:24, :3].min() > .75 and a[60, 105, 0] < .2, "a thin dark line on a cheek is taken off, a dark patch stays")
man = np.zeros((512, 512), bool); man[10:90, 220:290] = man[90:300, 180:330] = man[120:150, 60:450] = man[300:500, 190:240] = man[300:500, 270:320] = True; block = np.zeros((512, 512), bool); block[50:450, 100:400] = True; table = block.copy(); table[120:, 140:360] = False
check(75 < P.figure(man) < 110 and not P.figure(block) and not P.figure(table), "a standing figure is told from a block and a table")

# what no view shows follows the surface: an arm beside a shirt stays skin
arm, shirt = trimesh.creation.capsule(1, .1, count=[24, 24]), trimesh.creation.box((1, 1, 1)); shirt.apply_translation((.62, 0, 0)); two = trimesh.util.concatenate([arm.subdivide(), shirt.subdivide().subdivide()]); n = len(two.faces); na = len(arm.subdivide().faces)
mid = two.triangles_center; skin = np.arange(n) < na; c0 = np.where(skin[:, None], (.9, .7, .6), (.2, .3, .9)).astype(float); hid = skin & (mid[:, 0] > .03); got = P.along(two, np.asarray(two.faces), np.arange(n), np.full((n, 3, 1), 1 / 3), np.ones(n, bool), np.where(hid[:, None], 0, c0), np.where(hid, 0, 1.))
check(hid.sum() > 20 and np.abs(got[hid] - (.9, .7, .6)).max() < .02, "what no view shows takes its colour from its own surface, not from what is close by")

# what the queue starts
cfg = S.config(); check(not S.check_config(cfg) and S.DEFAULT_M2T["profiles"]["kandinsky"] == cfg["m2t"]["profiles"]["kandinsky"] == catalog.MODELS["kandinsky3d-tex"]["profiles"]["m2t"]["kandinsky"], "the profile is the same everywhere")
check(catalog.licence("m2t", "kandinsky", cfg)["sell"] == "yes" and S.absent("m2t", "kandinsky", cfg), "it may be sold anywhere, and is left out until it is downloaded"); ran = []
def fake(job, cmd, logfile, env=None): ran.append((cmd, env)); open(cmd[2] if cmd[1].endswith("gen3d.py") else cmd[3], "w").close(); return 0
S.run_logged = fake; S.job_tune = lambda job, sec, name: {"steps": 12, "use_refs": "front", "metal": "none", "uv_padding": 5, "size": 1024}; shutil.copy(T + "/box.glb", T + "/thing.glb")
job = {"id": "x", "name": "t", "kind": "texture", "dir": T, "params": {}, "outputs": [], "status": "running"}; S.run_texturing(job, T + "/thing.glb", {"front": "f.png", "back": "b.png"}, ["kandinsky"], "words"); cmd, env = ran[0]; arg = lambda k: cmd[cmd.index(k) + 1]
check(cmd[1].endswith("paint6.py") and "--method" not in cmd and "--prompt" not in cmd and [arg(x) for x in ("--steps", "--use-refs", "--metal", "--size", "--front", "--back")] == ["12", "front", "none", "1024", "f.png", "b.png"] and env.get("UV_PADDING") == "5", f"the settings reach the program {cmd[4:]} {env}")
check(job["outputs"] and job["outputs"][0]["method"] == "kandinsky", "and the result is kept")
check("seed" in [f["key"] for f in tuning.i2m_fields({"code": "triposg"})] and not tuning.check_profile("i2m", "triposg", {"seed": 7}), "a shape can have a seed of its own"); ran.clear()
S.finish_models = lambda job: None; S.job_tune = lambda job, sec, name: {"seed": 7} if sec == "i2m" else {}
job = {"id": "y", "name": "s", "kind": "3d", "dir": T, "params": {"shape": ["triposg"], "texture": [], "faces": 0}, "inputs": {"image": "f.png"}, "outputs": [], "status": "running"}
S.absent = lambda *a, **k: None; S.run_3d(job); check(ran and ran[0][0][ran[0][0].index("--seed") + 1] == "7", "and it reaches the program")
shutil.rmtree(T, ignore_errors=True); print("\n" + ("all good" if not fails else f"{len(fails)} failed")); sys.exit(bool(fails))
