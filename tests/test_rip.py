"""Check the cutting maths of asset ripping (app/rip.py) on a drawn picture.

  python tests/test_rip.py            # needs numpy, pillow, opencv; no GPU and no models

The background remover is replaced by a rule that knows the drawing (anything not grey is the subject).
"""
import json, os, sys, tempfile
from types import SimpleNamespace as NS
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import rip

fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg)

def subject(img):
    a = np.asarray(img.convert("RGB"), np.int16)
    return ((a.max(-1) - a.min(-1)) > 40).astype(np.float32)
rip.subject = subject

d = tempfile.mkdtemp(); at = lambda n: os.path.join(d, n)
W, H = 400, 300
photo = Image.new("RGB", (W, H), (120, 120, 120)); p = ImageDraw.Draw(photo)
p.rectangle((100, 100, 199, 199), fill=(200, 30, 30)); p.rectangle((200, 100, 299, 199), fill=(30, 30, 200))
photo.save(at("photo.png"))
def outline(name, *loops):
    json.dump({"loops": [{"erase": e, "points": [[x / W_, y / H_] for x, y in pts]} for e, pts, W_, H_ in loops]}, open(at(name), "w")); return at(name)
box = lambda x0, y0, x1, y1: [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
px = lambda f: np.asarray(Image.open(at(f)).convert("RGBA")).astype(int)

both = outline("both.json", (False, box(80, 80, 320, 220), W, H))
rip.cut(NS(image=at("photo.png"), outline=both, out=at("a.png"), edge="auto", left=at("rest.png")))
a = px("a.png"); cy, cx = a.shape[0] // 2, a.shape[1] // 2
check(abs(a.shape[1] - 204) <= 2 and abs(a.shape[0] - 104) <= 2, f"auto: loose outline shrinks to the object, not resized {a.shape[1::-1]}")
check(tuple(a[cy, cx - 50]) == (200, 30, 30, 255) and tuple(a[cy, cx + 50]) == (30, 30, 200, 255), "exact pixels are untouched")
check(tuple(px("a_white.png")[0, 0]) == (255, 255, 255, 255) and a[0, 0, 3] == 0, "one copy transparent, one on white")
r = px("rest.png")
check(r.shape[:2] == (H, W) and r[150, 200, 3] == 0 and tuple(r[20, 20]) == (120, 120, 120, 255), "what's left: whole picture with a gap")

rip.cut(NS(image=at("photo.png"), outline=both, out=at("line.png"), edge="line", left=None))
check(abs(px("line.png").shape[1] - 244) <= 3, "line: cut along the outline itself")
rip.cut(NS(image=at("photo.png"), outline=outline("er.json", (False, box(80, 80, 320, 220), W, H), (True, box(200, 60, 340, 240), W, H)), out=at("red.png"), edge="auto", left=None))
r = px("red.png"); check((r[..., 3] > 128).any() and not ((r[..., 2] > 150) & (r[..., 3] > 128)).any(), "an erase loop takes the blue half away")
plain = rip.cut(NS(image=at("photo.png"), outline=outline("pl.json", (False, box(10, 10, 60, 60), W, H)), out=at("plain.png"), edge="auto", left=None))
check(bool(plain["note"]), "no object inside: cut along the line, and says so")

# a piece out of a piece: the right half, with what's left
h, w = a.shape[:2]
half = outline("half.json", (False, box(w / 2, -5, w + 5, h + 5), w, h))
rip.cut(NS(image=at("a.png"), outline=half, out=at("blue.png"), edge="auto", left=at("a_left.png")))
b = px("blue.png"); check(tuple(b[b.shape[0] // 2, b.shape[1] // 2]) == (30, 30, 200, 255), "second level keeps the photo's pixels")
rip.hole(NS(image=at("a.png"), left=at("a_left.png"), init=at("init.png"), mask=at("mask.png"), meta=at("m.json")))
m = np.asarray(Image.open(at("mask.png"))); check(Image.open(at("init.png")).size == (1024, 1024) and 0.1 < (m > 0).mean() < 0.6, "gap: square crop and mask for the image model")
Image.new("RGB", (1024, 1024), (30, 180, 30)).save(at("painted.png"))
rip.fill(NS(image=at("a_left.png"), meta=at("m.json"), painted=at("painted.png"), out=at("whole.png"), original=at("a.png")))
f = px("whole.png")
check(tuple(f[h // 2, w // 4]) == (200, 30, 30, 255) and f[h // 2, 3 * w // 4, 1] > 150 and f[0, 0, 3] == 0, "fill: only the gap is painted, inside the old shape")

rip.cut(NS(image=at("photo.png"), outline=outline("edge.json", (False, box(-5, -5, 130, 150), W, H)), out=at("e.png"), edge="line", left=at("e_left.png")))
rip.hole(NS(image=at("photo.png"), left=at("e_left.png"), init=at("i2.png"), mask=at("k2.png"), meta=at("m2.json")))
rip.fill(NS(image=at("e_left.png"), meta=at("m2.json"), painted=at("painted.png"), out=at("w2.png"), original=at("photo.png")))
f = px("w2.png"); check(f.shape[:2] == (H, W) and f[..., 3].min() == 255 and tuple(f[250, 350]) == (120, 120, 120, 255) and f[50, 50, 1] > 150, "a gap at the picture's edge fills too")
# Focus: repaint only the outlined spot of a cut-out piece
def focus(src, name, loop, **k):
    o = outline(name + ".json", loop)
    rip.spot(NS(image=at(src), outline=o, init=at("s.png"), mask=at("sm.png"), whole=at("sw.png"), meta=at("s.json")))
    rip.patch(NS(image=at(src), outline=o, meta=at("s.json"), painted=at("painted.png"), out=at(name + ".png"), **{"shape": False, **k}))
    return px(name + ".png")
f = focus("a.png", "foc", (False, box(20, 20, 60, 60), w, h)); hard = np.zeros((h, w), bool); hard[19:62, 19:62] = True
check(f[40, 40, 1] > 150 and (f[~hard] == a[~hard]).all(), "focus: the spot is repainted and nothing outside the outline changes")
o = outline("same.json", (False, box(70, 70, 330, 230), W, H))
rip.spot(NS(image=at("photo.png"), outline=o, init=at("s.png"), mask=at("sm.png"), whole=at("sw.png"), meta=at("s.json")))
rip.patch(NS(image=at("photo.png"), outline=o, meta=at("s.json"), painted=at("s.png"), out=at("same.png"), shape=False))
moved = np.abs(px("same.png") - np.asarray(photo.convert("RGBA")).astype(int)); inner = np.ones((H, W), bool)
for x in (100, 200, 300): inner[:, x - 3:x + 3] = False
for y in (100, 200): inner[y - 3:y + 3] = False
check(moved[inner].max() <= 4, "focus: a crop that comes back unchanged lands exactly where it was")
f = focus("a.png", "foe", (False, box(-5, -5, 40, h + 5), w, h))
check((f[..., 3] == a[..., 3]).all() and f[h // 2, 12, 1] > 150, "focus over the edge keeps the object's shape")
f = focus("photo.png", "fop", (False, box(0, 0, 60, 60), W, H)); check(f[..., 3].min() == 255 and f[20, 20, 1] > 150, "focus in a picture's corner")
z = rip.ref(NS(image=at("photo.png"), outline=both, out=at("ref.png"))); check(z["width"] % 16 == 0 and z["width"] > z["height"], f"reference for the image model {z}")
for bad in ([], [(True, box(0, 0, 9, 9), W, H)]):
    try: rip.cut(NS(image=at("photo.png"), outline=outline("bad.json", *bad), out=at("x.png"), edge="line", left=None)); check(False, "empty outline refused")
    except SystemExit: check(True, "empty outline refused")

# upscale: a stand-in that repeats pixels takes RealESRGAN's place
real, rip.enlarge = rip.enlarge, lambda rgb: rgb.repeat(4, 0).repeat(4, 1)
up = lambda src, out, k=4: rip.upscale(NS(image=at(src), out=at(out), factor=k))
up("a.png", "a4.png"); b = px("a4.png"); h, w = a.shape[:2]
check(b.shape[:2] == (h * 4, w * 4) and tuple(b[h * 2, w]) == (200, 30, 30, 255) and b[0, 0, 3] == 0, "upscale: four times the size, colours and transparency kept")
up("a.png", "a3.png", 2); half = px("a3.png"); seen = b[b[..., 3] > 0]; rim = half[(half[..., 3] > 0) & (half[..., 3] < 255)]
print("     half-transparent pixels:", len(rim), "darkest visible:", seen[:, :3].max(1).min())
check(seen[:, :3].max(1).min() > 100 and (not len(rim) or rim[:, :3].max(1).min() > 100), "no dark rim round the cut-out edge")
check(os.path.isfile(at("a4_white.png")), "and a copy on white")
up("a.png", "a2.png", 2); check(px("a2.png").shape[:2] == (h * 2, w * 2), "or twice")
Image.new("RGB", (2048, 100), (9, 9, 9)).save(at("wide.png")); z = up("wide.png", "wide4.png")
check(px("wide4.png").shape[1] == 4096 and "4096" in z["note"], "it stops at 4096 pixels, and says so")
Image.new("RGB", (4000, 50)).save(at("huge.png"))
try: up("huge.png", "x.png"); check(False, "a picture that is large already is refused")
except SystemExit: check(True, "a picture that is large already is refused")
try: import torch
except ImportError: print("     (tiles not checked: no torch here)")
else:
    import types
    class Model:
        scale = 4; supports_half = False
        def eval(self): return self
        def to(self, dev): return self
        def __call__(self, t): return t.repeat_interleave(4, 2).repeat_interleave(4, 3)
    sys.modules["spandrel"] = types.SimpleNamespace(ModelLoader=lambda: types.SimpleNamespace(load_from_file=lambda path: Model()))
    os.environ.update(UPSCALE_MODEL=at("a.png"), UPSCALE_TILE="64")
    noise = np.random.default_rng(1).integers(0, 256, (150, 201, 3), np.uint8)
    check((real(noise) == noise.repeat(4, 0).repeat(4, 1)).all(), "tiles join up exactly")
sys.exit(bool(fails))
