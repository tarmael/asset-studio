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
z = rip.ref(NS(image=at("photo.png"), outline=both, out=at("ref.png"), shape=at("shape.png"), whole=False)); check(z["width"] % 16 == 0 and z["width"] > z["height"], f"reference for the image model {z}")
Image.new("RGB", (60, 100), (200, 30, 30)).save(at("tiny.png")); Image.new("RGB", (600, 1000), (200, 30, 30)).save(at("big.png"))
full = lambda w, h: outline("full.json", (False, box(0, 0, w, h), w, h))
k = [rip.ref(NS(image=at(f), outline=full(w, h), out=at("x.png"), shape=None, whole=False))["scale"] for f, w, h in (("tiny.png", 60, 100), ("big.png", 600, 1000))]
check(k[0] > 8 > k[1] and abs(k[0] / k[1] - 10) < .3, f"the reference says how much the piece was enlarged {k}")
z = rip.ref(NS(image=at("photo.png"), outline=both, out=at("ctx.png"), shape=None, whole=True)); q = Image.open(at("ctx.png")); check(q.size == (z["width"], z["height"]) and z["width"] % 16 == z["height"] % 16 == 0 and np.asarray(q.convert("L")).min() < 200, "reference with its surroundings")
for bad in ([], [(True, box(0, 0, 9, 9), W, H)]):
    try: rip.cut(NS(image=at("photo.png"), outline=outline("bad.json", *bad), out=at("x.png"), edge="line", left=None)); check(False, "empty outline refused")
    except SystemExit: check(True, "empty outline refused")

# gaps, haze and loose bits (the background remover is a rule here: grey-ish = in doubt)
def ring(name, eye):
    im = Image.new("RGB", (400, 400), (254, 254, 254)); g = ImageDraw.Draw(im)
    g.ellipse((60, 60, 340, 340), fill=(40, 60, 90)); g.ellipse((140, 140, 200, 200), fill=(254, 254, 254)); g.ellipse((220, 140, 280, 200), fill=eye); im.save(at(name))
real_subject, rip.subject = rip.subject, lambda img: (lambda y, x: (lambda d: (d <= 138) * 0.5 + (d <= 150) * 0.5)(np.hypot(x - img.width / 2, y - img.height / 2)).astype(np.float32))(*np.mgrid[:img.height, :img.width])
ring("ring.png", (250, 249, 246)); sh = Image.new("L", (400, 400), 255); ImageDraw.Draw(sh).ellipse((135, 135, 205, 205), fill=0); sh.save(at("open.png"))
rip.key(NS(image=at("ring.png"), out=at("k0.png"), shape=None)); k = px("k0.png"); m = k.shape[0] // 2; check(k[m - 30, m - 30, 3] == 255, "white paint is not mistaken for a gap")
im = Image.new("RGB", (400, 400), (254, 254, 254)); g = ImageDraw.Draw(im); g.ellipse((60, 60, 340, 340), fill=(40, 60, 90)); g.rectangle((20, 350, 380, 390), fill=(60, 90, 30)); im.save(at("moss.png"))
sh = Image.new("L", (400, 400), 0); g = ImageDraw.Draw(sh); g.ellipse((60, 60, 340, 340), fill=255); g.rectangle((20, 350, 380, 390), fill=255); sh.save(at("whole.png"))
z = rip.key(NS(image=at("moss.png"), out=at("k1.png"), shape=at("whole.png"))); k = px("k1.png")
check(k.shape[1] > 340 and k[-20, 20, 3] == 255 and not z, f"what the background remover drops stays when it was solid in the original {k.shape[:2]} {z}")
rip.key(NS(image=at("ring.png"), out=at("k.png"), shape=at("open.png"))); k = px("k.png"); m = k.shape[0] // 2
check(k[m - 30, m - 30, 3] == 0 and k[m - 30, m + 50, 3] == 255, "a gap the piece had before is cleared, off-white paint is kept")
check(abs(k.shape[0] - 285) <= 3 and k[m, k[m, :, 3] > 40][0, :3].max() < 140, f"the haze round the edge goes too, without a white rim {k.shape[:2]} {k[m, 1]}")
whole = [(False, box(20, 20, 380, 380), 400, 400)]
rip.cut(NS(image=at("ring.png"), outline=outline("w.json", *whole), out=at("sure.png"), edge="auto", left=None)); q = px("sure.png"); m = q.shape[0] // 2
check(q[m - 30, m - 30, 3] == 255, "Exact keeps flat white the remover was sure of (the eyes of flat artwork)")
rip.subject = real_subject
im = Image.new("RGBA", (300, 200), (0, 0, 0, 0)); g = ImageDraw.Draw(im); g.rectangle((20, 40, 200, 160), fill=(200, 30, 30, 255)); g.rectangle((20, 180, 290, 198), fill=(30, 30, 200, 255))
al = np.asarray(im.getchannel("A").filter(rip.ImageFilter.GaussianBlur(2))); im.putalpha(Image.fromarray(al)); im.save(at("soft.png"))
rip.cut(NS(image=at("soft.png"), outline=outline("s.json", (False, box(110, 20, 212, 180), 300, 200)), out=at("part.png"), edge="auto", left=at("rest2.png")))
t, r = px("part.png"), px("rest2.png")
check(not ((t[..., 2] > 150) & (t[..., 3] > 60)).any(), "a sliver of the neighbour the line crossed is left out")
check(r[20:172, 116:208, 3].max() == 0, "what's left: no faint outline where the part was")
check(r[190, 200, 3] > 200 and (r[177:180, 120:205, 3] > 40).any(), "and the neighbour keeps its sliver")
rip.cut(NS(image=at("soft.png"), outline=outline("two.json", (False, box(10, 30, 210, 170), 300, 200), (False, box(240, 176, 250, 200), 300, 200)), out=at("two.png"), edge="auto", left=None))
check((px("two.png")[..., 2] > 150).any(), "something small in a loop of its own is kept")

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
# Redraw: something the model left out is noticed, a small shift is not
was = np.zeros((400, 400), np.float32); was[150:380, 40:360] = 1; was[60:150, 280:340] = 1
less = was.copy(); less[60:150, 280:340] = 0
check(rip.lost(was, less) > 0.05 and rip.lost(was, np.roll(was, 6, 1)) == 0, "a lamp missing from the desk is noticed, a shifted line is not")
# Redraw: the colours of the original on the new drawing
g = np.linspace(0, 1, 120)[None, :, None] * np.ones((90, 1, 1)); full = np.full((90, 120, 1), 255.0)
def grad(name, a_, b_): Image.fromarray(np.dstack([np.array(a_) * (1 - g) + np.array(b_) * g, full]).astype(np.uint8), "RGBA").save(at(name))
grad("dark.png", (20, 10, 40), (110, 60, 130)); grad("pale.png", (120, 110, 130), (230, 215, 235))
hole_ = Image.open(at("pale.png")); hole_.paste((0, 0, 0, 0), (50, 30, 70, 60)); hole_.save(at("pale.png"))
# a lit lamp is as white as the page: it stays. A white gap where the original was dark is cleared.
pic = np.full((400, 400, 3), 255, np.uint8); pic[60:340, 60:340] = (60, 50, 90); was = pic.copy(); pic[100:160, 100:160] = 255; was[100:160, 100:160] = 250; pic[240:280, 240:280] = pic[320:340, 200:240] = 255
solid = np.zeros((400, 400), np.float32); solid[60:340, 60:340] = 1; keyed = solid.copy(); keyed[100:160, 100:160] = 0.2
for title, seen in (("dropped by the remover", keyed), ("kept by it", solid)):
    al = rip.see_through(pic, rip.solid_inside(pic, seen, solid, was.astype(np.float32)), solid, was)[1]
    check(al[130, 130] == 1 and al[105, 105] == 1 and al[260, 260] == al[330, 220] == 0, f"a white lamp stays and a white gap goes ({title}) {al[130, 130]:g} {al[260, 260]:g}")
grey = rip.to_lab(np.array([[255., 255, 255], [128, 128, 128], [20, 20, 20]])); check(abs(grey[:, 1:]).max() < 1e-3 and abs(grey[0, 0] - 1) < 1e-3, "white and grey have no colour")
# matching the colours: a white highlight on a dark post stays white, its edge doesn't turn gold
Image.fromarray(np.dstack([was, (solid * 255).astype(np.uint8)])).save(at("post.png")); pale = np.where(was < 200, was + 60, was).astype(np.uint8); pale[60:64, 60:340] = (150, 145, 140)
Image.fromarray(np.dstack([pale, (solid * 255).astype(np.uint8)])).save(at("post2.png")); rip.tint(NS(image=at("post.png"), out=at("post2.png"))); z = px("post2.png").astype(int)
check(z[130, 130, :3].min() > 235 and abs(z[300, 300, :3] - (60, 50, 90)).max() < 12 and np.ptp(z[61, 200, :3]) < 70, f"colour match keeps white white and edges plain {z[130, 130, :3]} {z[300, 300, :3]} {z[61, 200, :3]}")
# snow: an image model paints it cream, the original is a little blue. All of it goes back, not only the darker part
rock = np.zeros((200, 200, 4), np.uint8); rock[20:180, 20:180] = (70, 72, 100, 255); rock[20:80, 20:180, :3] = (180, 189, 238); cream = rock.copy(); cream[20:80, 20:180, :3] = (252, 250, 238)
Image.fromarray(rock).save(at("snow.png")); Image.fromarray(cream).save(at("cream.png")); rip.tint(NS(image=at("snow.png"), out=at("cream.png"))); z = px("cream.png")[50, 100, :3].astype(int)
check(z[2] - z[0] > 35, f"redrawn snow gets the original's blue back, {tuple(z)}")
rip.tint(NS(image=at("dark.png"), out=at("pale.png"))); z, w = px("pale.png"), px("dark.png")
check(np.abs(z[10, 10:110, :3] - w[10, 10:110, :3]).max() < 14, f"redraw: the original's darks and colours are back (off by {np.abs(z[10, 10:110, :3] - w[10, 10:110, :3]).max()})")
check((z[..., 3] == 0).sum() == 600 and z[45, 60, 3] == 0 and tuple(px("pale_white.png")[45, 60]) == (255, 255, 255, 255), "and its gaps stay open")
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
