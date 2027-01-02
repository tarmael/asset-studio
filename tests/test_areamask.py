"""Check the repaint-area selection (app/areamask.py, the maths texture3d.py uses) on simple models.

  python tests/test_areamask.py            # needs numpy, trimesh, pillow; no GPU
  (make the models first: blender -b -P scripts/make-test-models.py -- tests/models)

Independent of the rasteriser: random points are sampled on the mesh surface; each point's own texel
(from its triangle's UVs) must be selected when the point is well inside a brush sphere, and not selected
when it is well outside. Also: texels on the far side of a sharp edge, scaled bounds (a finished copy),
and the tinted preview changes only selected texels.
"""
import json, os, sys, tempfile
import numpy as np, trimesh
from PIL import Image
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "app"))
import areamask as am

fails = 0
def check(ok, msg):
    global fails
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: fails += 1

def load(name):
    return trimesh.load(os.path.join(here, "models", name), force="mesh", process=False)

def weights(m, area, res=512):
    pos = am.texel_positions(np.asarray(m.vertices, float), np.asarray(m.faces), np.asarray(m.visual.uv, float), res, res)
    return am.sphere_weights(pos, am.map_points(area, m.bounds)), pos

def sample_check(m, area, w, res=512, n=4000, label=""):
    """Surface samples well inside (d < 0.6 r) must be selected, well outside (d > 1.05 r) must not."""
    pts, fi = trimesh.sample.sample_surface(m, n, seed=1)
    bary = trimesh.triangles.points_to_barycentric(m.triangles[fi], pts)
    uv = np.einsum("ij,ijk->ik", bary, m.visual.uv[m.faces[fi]])
    tx = np.clip((uv[:, 0] * res).astype(int), 0, res - 1); ty = np.clip(((1 - uv[:, 1]) * res).astype(int), 0, res - 1)
    sp = am.map_points(area, m.bounds)
    d = np.min([np.linalg.norm(pts - s[:3], axis=1) / s[3] for s in sp], axis=0)
    sel = w[ty, tx] > 0.5
    inside, outside = d < 0.6, d > 1.05
    check(inside.sum() > 0, f"{label}: {inside.sum()} samples inside the brush")
    check(sel[inside].mean() > 0.98, f"{label}: inside samples selected {sel[inside].mean():.1%}")
    check(sel[outside].mean() < 0.005, f"{label}: outside samples selected {sel[outside].mean():.2%}")
    return pts[inside & sel]

# --- cube: centre of the top face (glTF is Y up; the cube spans -1..1)
cube = load("test_cube.glb")
a = {"points": [[0, 1, 0, 0.5]]}
w, pos = weights(cube, a)
got = sample_check(cube, a, w, label="cube top face")
sel = pos[w > 0.5]
check(np.allclose(sel[:, 1], 1, atol=1e-4), "cube top face: every selected texel lies on the top face")

# --- cube: a sphere on the +X/+Y edge reaches both faces (sharp edge), nothing else
a = {"points": [[1, 1, 0, 0.5]]}
w, pos = weights(cube, a)
sample_check(cube, a, w, label="cube edge")
sel = pos[w > 0.5]
on_top, on_side = np.isclose(sel[:, 1], 1, atol=1e-4), np.isclose(sel[:, 0], 1, atol=1e-4)
check(on_top.sum() > 50 and on_side.sum() > 50, f"cube edge: both faces selected ({on_top.sum()} top, {on_side.sum()} side texels)")
check(np.all(on_top | on_side), "cube edge: no texels on other faces")

# --- cube: brushed on a finished copy scaled x3 and moved: bounds mapping must land in the same place
b = cube.bounds; s, off = 3.0, np.array([5.0, 0, -2])
a2 = {"points": [[0 * s + 5, 1 * s, 0 * s - 2, 0.5 * s]], "bounds": (b * s + off).tolist()}
w2, _ = weights(cube, a2)
w1, _ = weights(cube, {"points": [[0, 1, 0, 0.5]]})
check(np.abs(w2 - w1).max() < 1e-6, "cube: brush on a scaled+moved copy selects the same texels")

# --- egg: a stroke of spheres across the rounded side
egg = load("test_egg.glb")
lo, hi = egg.bounds
r = 0.25
stroke = [[float(egg.vertices[:, 0].max()) * np.cos(t), 0.2, float(egg.vertices[:, 0].max()) * np.sin(t), r]
          for t in np.linspace(-0.6, 0.6, 7)]
a = {"points": stroke}
w, pos = weights(egg, a)
sample_check(egg, a, w, label="egg stroke")
far = pos[w > 0.5]
check((far[:, 0] > 0).all(), "egg stroke: nothing selected on the far side")

# --- picks (agents): a spot in a preview view hits the first surface along that view's ray
pts, missed = am.pick_points(cube, [["front", 0.5, 0.5, 0.2], ["top", 0.5, 0.5, 0.2], ["right", 0.5, 0.5, 0.2],
                                    ["front", 0.02, 0.02, 0.2]])
check(np.allclose(pts[0][:3], [0, 0, 1], atol=1e-6), f"pick front centre -> front face {np.round(pts[0][:3], 3)}")
check(np.allclose(pts[1][:3], [0, 1, 0], atol=1e-6), f"pick top centre -> top face {np.round(pts[1][:3], 3)}")
check(np.allclose(pts[2][:3], [1, 0, 0], atol=1e-6), f"pick right centre -> +X face {np.round(pts[2][:3], 3)}")
check(missed == [3], "pick outside the model is reported as missed")
# a pick across a panel lands where the views draw it: front panel x = 0.75 is x = ctr + 0.5 * 0.55 * 2.0
pts, _ = am.pick_points(cube, [["front", 0.75, 0.25, 0.1]])
check(np.allclose(pts[0][:3], [0.55, 0.55, 1], atol=1e-6), f"pick maps panel fractions to model space {np.round(pts[0][:3], 3)}")

# --- the preview: tinted texture differs only where the weight is > 0
with tempfile.TemporaryDirectory() as t:
    st = am.preview(os.path.join(here, "models", "test_cube.glb"), {"points": [[0, 1, 0, 0.5]]}, os.path.join(t, "p"))
    check(0.01 < st["fraction"] < 0.1 and not st["too_small"], f"preview stats: {json.dumps(st)}")
    before = np.asarray(cube.visual.material.baseColorTexture.convert("RGB"), int)
    after = np.asarray(trimesh.load(os.path.join(t, "p.glb"), force="mesh").visual.material.baseColorTexture.convert("RGB"), int)
    mask = np.asarray(Image.open(os.path.join(t, "p_mask.png")).resize(before.shape[1::-1]), int)
    changed = np.abs(after - before).sum(-1) > 3
    check(not (changed & (mask == 0)).any(), f"preview: {changed.sum()} texels tinted, none outside the mask")
    st = am.preview(os.path.join(here, "models", "test_cube.glb"), {"points": [[3, 3, 3, 0.2]]}, os.path.join(t, "q"))
    check(st["too_small"], "preview: a brush off the model is flagged (the job would refuse it)")

# texture3d.py's grey render and face fitting. The script itself needs Tencent's renderer, so its functions are taken out of it
import ast, types
tree = ast.parse(open(os.path.join(here, "..", "app", "texture3d.py"), encoding="utf-8").read())
def take(name, **around):
    exec(compile(ast.Module([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name], []), "texture3d.py", "exec"), around); return around[name]
g = (np.mgrid[:200, :200] - 99.5) / 80; r2 = (g ** 2).sum(0); ball = r2 < 1          # a ball, in that renderer's camera: x to the picture's left, z away from you
n = np.where(ball[..., None], np.dstack([-g[1], -g[0], -np.sqrt(np.clip(1 - r2, 0, 1))]), 1)
pipe = types.SimpleNamespace(render=types.SimpleNamespace(vtx_pos=types.SimpleNamespace(cpu=lambda: np.eye(3)), render_normal=lambda *_, **k: Image.fromarray(((n + 1) * 127.5).round().astype(np.uint8))))
c = np.asarray(take("clay_view", np=np, Image=Image, trimesh=trimesh, pipe=pipe, AZIM={"front": 0})("front"))[..., 0].astype(int)
check(c[100, 100] > 190 and c[60, 70] > c[140, 130] + 60 and c[0, 0] == 255, f"the grey render is lit from the front, upper left: {c[100, 100]}, {c[60, 70]} against {c[140, 130]}")
import cv2, paint6
M = np.zeros((256, 256), bool); M[20:236, 40:216] = True; im = Image.fromarray(np.full((256, 256, 3), 120, np.uint8)); said = []
def sit(dx, dy):
    conf = {id(im): M.astype(np.float32)}; real = paint6.settle; paint6.settle = lambda *a: (dx.astype(np.float32), dy.astype(np.float32))
    try: return take("sit", np=np, cv2=cv2, Image=Image, CONF=conf, _KEEP=[], mesh_mask=lambda v: M, clay_view=lambda v: im)(im, "front"), conf
    finally: paint6.settle = real
z = np.zeros((256, 256)); out, conf = sit(z + 5, z); check(out is not im and id(out) in conf and np.asarray(out).min() > 110, "a shifted view is filled up to its edge")
check(sit(40 * np.sin(np.arange(256) / 6)[None] + z, z)[0] is im, "a shift that would fold the face is not used")

# colours an image model got wrong are read off the user's picture, and corrected in every painted view
yy, xx = np.mgrid[:256, :256]; skin, hair, cloth = (110, 62, 34), (110, 16, 36), (225, 200, 150)
def figure(a_, b_, c_, ink=False):
    f = np.zeros((256, 256, 3), np.uint8); f[:] = a_; f[:70] = b_; f[150:200] = c_
    if ink: f[:, ::16] = 0
    return Image.fromarray(f)
full = np.ones((256, 256), np.float32); pale = ((200, 140, 100), (190, 100, 115), (240, 238, 230))
fix = take("tones", np=np, cv2=cv2, Image=Image)(figure(*pale), figure(skin, hair, cloth, ink=True), full, full)
got = np.asarray(fix(figure(*pale).transpose(Image.FLIP_TOP_BOTTOM))).astype(int)      # another view: the same colours in other places
check(all(np.abs(got[y, 8] - np.array(w)).max() < 12 for y, w in ((20, skin), (220, hair), (80, cloth))), f"pale painted views get the picture's colours: {got[20, 8]}, {got[220, 8]}, {got[80, 8]}")
check(take("tones", np=np, cv2=cv2, Image=Image)(figure(*pale), figure(skin, hair, cloth), full, full * 0) is None, "without a common part nothing is corrected")
try: import torch, torch.nn.functional as F
except ImportError: print("  (no torch here: the pinhole test is left out)")
else:
    t = torch.zeros(64, 64, 3); c = torch.zeros(64, 64, 1); t[8:40:2, 8:40:2] = 0.5; c[8:40:2, 8:40:2] = 0.8      # a view half as fine as the texture
    t2, c2 = take("solid", torch=torch, F=F)(t, c)
    check(bool((c2[10:37, 10:37] > 0.7).all()) and abs(float(t2[11, 11, 0]) - 0.5) < 1e-4 and float(c2[50:].max()) == 0, "pinholes between painted texels are filled, empty parts stay empty")

print("all passed" if not fails else f"{fails} failed"); sys.exit(1 if fails else 0)
