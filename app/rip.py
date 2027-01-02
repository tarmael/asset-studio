"""Cutting assets out of pictures, for the Asset ripping tab (app/boards.py runs this).

  cut   IMAGE OUTLINE.json OUT.png [--edge auto|line] [--left LEFT.png]
        the outlined part of IMAGE with a transparent background, at the picture's own resolution.
        auto: find the object's edge inside the outline (rembg); line: cut along the outline itself.
        A picture that is already cut out is always cut along the outline: its background is gone.
        --left also writes IMAGE without that part.
  cutmany IMAGE PICKS.json OUTDIR         many parts at once, along outlines the computer found: [{"loops": [...]}, ...] -> 0.png, 1.png, ...
  ref   IMAGE OUTLINE.json OUT.png        the outlined part on white, sized for an image model to redraw
        --shape SHAPE.png also writes where the part itself is solid
  key   DRAWN.png OUT.png                 a redrawn picture (plain background) -> transparent
        --shape SHAPE.png (from ref): gaps the part had stay open, white paint stays solid
  tint  IMAGE PIECE.png                   gives a redrawn cut-out the range of colours and darks of the picture it was drawn from
  hole  IMAGE LEFT.png INIT.png MASK.png META.json     a square crop round the gap in LEFT, to be painted in
  spot  IMAGE OUTLINE.json INIT.png MASK.png WHOLE.png META.json    a square crop round the outlined part, to be
        repainted, and the whole picture on white as a reference
  patch IMAGE OUTLINE.json META.json PAINTED.png OUT.png [--shape]    puts the repainted part back, changing nothing
        outside the outline. --shape: the object's outer edge may change there too
  upscale IMAGE OUT.png [--factor 2|4]    the same picture with more pixels (RealESRGAN; the only one here that uses the graphics card)
  fill  LEFT.png META.json PAINTED.png OUT.png --original IMAGE    puts the painted crop back, changing only the gap

Every result X.png also gets X_white.png, the same on a white background. OUTLINE.json is
{"loops": [{"erase": false, "points": [[x, y], ...]}, ...]} with x and y from 0 to 1, applied in order.
The last line printed is @@{...} with what happened. Runs on the CPU, except upscale.
"""
import argparse, json, os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

AREA = 1024 * 1024          # pixels an image model draws


def load(path):
    return Image.open(path).convert("RGBA")

def is_cut(img):
    return img.getextrema()[3][0] < 250

def white_path(path): return os.path.splitext(path)[0] + "_white.png"

def on_white(img):
    bg = Image.new("RGBA", img.size, (255, 255, 255, 255)); bg.alpha_composite(img)
    return bg.convert("RGB")

def save(img, path):
    img.save(path); on_white(img).save(white_path(path))

def with_alpha(img, alpha):
    """`img` with this alpha (0..1); nothing of the picture is left in the fully transparent part."""
    a = np.asarray(img).copy()
    a[..., 3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)
    a[a[..., 3] == 0] = 0
    return Image.fromarray(a, "RGBA")

def outline_mask(size, loops):
    """0..1 mask of the outline: loops add to it, erase loops take away, in the order they were drawn."""
    m = Image.new("L", size, 0); d = ImageDraw.Draw(m)
    for l in loops:
        pts = [(x * size[0], y * size[1]) for x, y in l["points"]]
        if len(pts) >= 3: d.polygon(pts, fill=0 if l.get("erase") else 255)
    return np.asarray(m.filter(ImageFilter.GaussianBlur(0.7)), np.float32) / 255

def bounds(mask, margin=0.0, least=2):
    """Pixel box (x0, y0, x1, y1) round everything in the mask, plus a margin, inside the picture."""
    ys, xs = np.nonzero(mask > 0.03)
    if not len(ys): sys.exit("the outline is empty: draw a loop round something")
    h, w = mask.shape; p = max(least, int(max(np.ptp(xs), np.ptp(ys)) * margin))
    return tuple(int(v) for v in (max(0, xs.min() - p), max(0, ys.min() - p), min(w, xs.max() + 1 + p), min(h, ys.max() + 1 + p)))      # plain numbers: newer Pillow takes no numpy ones

_session = None
def subject(img):
    """0..1 mask of the main subject of a picture (rembg, the same model the 3D step uses)."""
    global _session
    from rembg import new_session, remove
    _session = _session or new_session(os.environ.get("REMBG_MODEL", "u2net"))
    return np.asarray(remove(img.convert("RGB"), session=_session, only_mask=True).convert("L"), np.float32) / 255

def see_through(rgb, alpha, shape=None, was=None):
    """Clear a plain background that still shows between parts of a cut-out object (cables, railings), and the haze round it.
    A gap shows exactly the background's colour, but so can white paint or a lit lamp: it is only cleared where the piece this
    was drawn from is open too (shape: that piece's alpha, in the same frame), or had
    another colour there (was: its picture on the page), or without one, where the background remover was in doubt. Returns the colours (without the background mixed into the new edges) and the alpha."""
    import cv2
    rgb = np.asarray(rgb, np.float32); out = alpha < 0.02
    if out.sum() < 400: return rgb, alpha
    bg = np.median(rgb[out], 0); off = np.abs(rgb - bg).max(2)
    if (off[out] <= 6).mean() < 0.9: return rgb, alpha              # not a plain background
    n, lab = cv2.connectedComponents((off <= 6).astype(np.uint8), connectivity=4)
    size = np.bincount(lab.ravel(), minlength=n); mean = lambda v: np.bincount(lab.ravel(), v.ravel(), n) / np.maximum(size, 1)
    exact, doubt, outer = mean((off <= 2.5).astype(np.float32)), mean(alpha), np.zeros(n, bool)
    outer[np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])] = True         # the page itself, as opposed to a gap
    gap = ~outer & (size >= (max(150, alpha.size * 1e-4) if was is None else 30)) & (exact >= 0.55) & (doubt < 0.95 if shape is None else mean((shape < 0.7).astype(np.float32)) > 0.4)
    if was is not None: gap |= ~outer & (size >= 30) & (exact >= 0.55) & (mean(np.abs(np.asarray(was, np.float32) - bg).max(2)) > 70)
    gap[0] = outer[0] = False
    # the page itself goes, also where the remover took it for solid, unless the original has something solid and as white there
    clear = gap[lab] | (outer[lab] & (alpha < 0.9 if was is None else ~((shape > 0.7) & (np.abs(np.asarray(was, np.float32) - bg).max(2) < 70) & (alpha > 0.5))))
    if not clear.any(): return rgb, alpha
    # the pixels next to a cleared one are part object, part background: work out how much, and take the background out
    k = np.ones((3, 3), np.uint8); rim = (cv2.dilate(clear.astype(np.uint8), k, iterations=2) > 0) & ~clear
    full = cv2.dilate(off, np.ones((7, 7), np.uint8)); part = np.clip(off / np.maximum(full, 1), 0, 1)
    new = np.where(clear, 0, np.where(rim, np.minimum(alpha, part), alpha)).astype(np.float32)
    a = np.maximum(part, 0.1)[..., None]
    return np.where(rim[..., None], np.clip((rgb - bg * (1 - a)) / a, 0, 255), rgb), new

def scraps(alpha, loops):
    """1 where `alpha` holds a loose bit of something else that the outline happened to cross, 0 elsewhere. The largest
    part inside each loop always stays, so small things outlined on purpose do too."""
    import cv2
    n, lab, stats, _ = cv2.connectedComponentsWithStats((alpha > 0.1).astype(np.uint8), connectivity=8)
    if n <= 2: return np.zeros_like(alpha)
    size = (stats[:, cv2.CC_STAT_AREA]).astype(float); size[0] = 0; h, w = alpha.shape; keep = {int(size.argmax())}
    for l in loops:
        if not l.get("erase"):
            got = np.bincount(lab[outline_mask((w, h), [l]) > 0.5], minlength=n); got[0] = 0
            if got.any(): keep.add(int(got.argmax()))
    # crossed by the line: it touches the edge of what was outlined
    inside = (outline_mask((w, h), loops) > 0.95).astype(np.uint8)
    line = cv2.copyMakeBorder(inside, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0); line = (cv2.erode(line, np.ones((5, 5), np.uint8))[1:-1, 1:-1] == 0)
    crossed = set(np.unique(lab[line]).tolist())
    drop = [i for i in range(1, n) if i not in keep and size[i] < size.max() * (0.05 if i in crossed else 0.001)]
    return np.isin(lab, drop).astype(np.float32) if drop else np.zeros_like(alpha)

def cut_alpha(img, loops, edge):
    """The outlined part in the whole picture's frame: how much of each pixel is taken (0..1), and a note when it isn't what was asked."""
    mask = outline_mask(img.size, loops); note = ""
    own = np.asarray(img.getchannel("A"), np.float32) / 255
    if edge == "auto" and not is_cut(img):
        box = bounds(mask, 0.08, 8); x0, y0, x1, y1 = box
        inside = mask[y0:y1, x0:x1]; want = inside.sum()
        found = subject(img.crop(box)) * inside
        if found.sum() < 0.12 * want:           # the neighbours are more eye-catching: look at the outlined part alone
            alone = np.asarray(img.crop(box).convert("RGB"), np.float32)
            alone = alone * inside[..., None] + 255 * (1 - inside[..., None])
            found = subject(Image.fromarray(alone.astype(np.uint8))) * inside
        if found.sum() < 0.05 * want: note = "No clear object edge found inside the outline, so it was cut along your line."
        else: mask = np.zeros_like(mask); mask[y0:y1, x0:x1] = found
    if edge == "auto": mask = mask * (1 - scraps(mask * own, loops))
    return mask, note


def lift(img, loops, edge):
    """The outlined part: the picture with clean edge colours, the part's alpha, how much of each pixel was taken, a note."""
    own = np.asarray(img.getchannel("A"), np.float32) / 255
    taken, note = cut_alpha(img, loops, edge); alpha, look = taken * own, img
    if edge == "auto" and not is_cut(img) and not note:
        x0, y0, x1, y1 = (int(v) for v in bounds(alpha, 0.05, 12)); px = np.asarray(img).copy(); alpha = alpha.copy()
        rgb, alpha[y0:y1, x0:x1] = see_through(px[y0:y1, x0:x1, :3], alpha[y0:y1, x0:x1])
        px[y0:y1, x0:x1, :3] = rgb.round().astype(np.uint8); look = Image.fromarray(px, "RGBA")
    return look, alpha, taken, note

def cut(a):
    img = load(a.image); own = np.asarray(img.getchannel("A"), np.float32) / 255
    look, alpha, taken, note = lift(img, loops_of(a.outline), a.edge)
    if (alpha > 0.5).sum() < 16: sys.exit("there is nothing inside the outline")
    box = tuple(int(v) for v in bounds(alpha))
    save(with_alpha(look, alpha).crop(box), a.out)
    if a.left:
        # all of every pixel that was taken from, grown a little, so no faint outline of the part stays behind
        gone = Image.fromarray((np.clip(taken * 4, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(0.7))
        rest = own * (1 - np.asarray(gone, np.float32) / 255); rest[rest < 0.03] = 0
        if is_cut(img): rest = drop_specks(rest)
        if (rest > 0.5).sum() < 16: sys.exit("nothing would be left: the outline covers the whole picture")
        save(with_alpha(img, rest), a.left)
    return {"note": note}

def sharpen_edge(rgb, mask):
    """An outline the computer found is a few pixels loose. Within that rim, let the colours just inside and just outside decide."""
    import cv2
    m = (mask > 0.5).astype(np.uint8); r = max(2, min(6, round(min(m.shape) * 0.006))); k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    core, wide = cv2.erode(m, k), cv2.dilate(m, k)
    if core.sum() < 30 or (1 - wide).sum() < 30: return mask
    a = mask.astype(np.float32)
    guide = cv2.GaussianBlur(rgb.astype(np.float32) / 255, (0, 0), 0.6)
    try: a = cv2.ximgproc.guidedFilter(guide, a, r, 1e-4)
    except AttributeError:                              # (opencv without its extra modules)
        box = lambda x: cv2.blur(x, (2 * r + 1, 2 * r + 1)); g = guide.mean(2); mg, ma = box(g), box(a); k1 = (box(g * a) - mg * ma) / (box(g * g) - mg * mg + 1e-4); a = box(k1) * g + box(ma - k1 * mg)
    a = np.clip((a - 0.25) / 0.5, 0, 1); a[core > 0] = 1; a[wide == 0] = 0
    return a

def cutmany(a):
    """Every pick of PICKS.json cut along its outline: 0.png, 1.png, ... in OUTDIR."""
    img = load(a.image); W, H = img.size; picks = json.load(open(a.picks)); notes = []
    for i, p in enumerate(picks):
        pts = [q for l in p["loops"] if not l.get("erase") for q in l["points"]]; m = 14
        x0, y0 = max(0, int(min(q[0] for q in pts) * W) - m), max(0, int(min(q[1] for q in pts) * H) - m)
        x1, y1 = min(W, int(max(q[0] for q in pts) * W) + m), min(H, int(max(q[1] for q in pts) * H) + m)
        part = img.crop((x0, y0, x1, y1)); w, h = part.size
        mask = outline_mask((w, h), [{**l, "points": [((x * W - x0) / w, (y * H - y0) / h) for x, y in l["points"]]} for l in p["loops"]])
        alpha = sharpen_edge(np.asarray(part)[..., :3], mask) * np.asarray(part.getchannel("A"), np.float32) / 255
        if (alpha > 0.5).sum() < 16: notes.append("there is nothing inside the outline"); continue
        save(with_alpha(part, alpha).crop(tuple(int(v) for v in bounds(alpha))), os.path.join(a.outdir, f"{i}.png")); notes.append("")
        print("@@" + json.dumps({"stage": "cutting", "n": i + 1, "of": len(picks)}), flush=True)
    return {"notes": notes}

def drop_specks(alpha):
    """Without the loose crumbs (under 0.1% of the largest part) that a cut leaves behind."""
    import cv2
    n, lab, stats, _ = cv2.connectedComponentsWithStats((alpha > 0).astype(np.uint8), connectivity=8)
    if n <= 2: return alpha
    size = stats[:, cv2.CC_STAT_AREA].astype(float); size[0] = 0; solid = np.bincount(lab.ravel(), alpha.ravel(), n) / np.maximum(stats[:, cv2.CC_STAT_AREA], 1)
    return np.where(((size < size.max() * 0.001) | (solid < 0.25))[lab], 0, alpha)

def model_size(w, h):
    """Width and height (multiples of 16, about a megapixel) of the same shape, no longer than 2:1."""
    r = min(2.0, max(0.5, w / h))
    return tuple(int(round(v / 16)) * 16 for v in ((AREA * r) ** 0.5, (AREA / r) ** 0.5))

def ref(a):
    img = load(a.image); loops = loops_of(a.outline); mask = outline_mask(img.size, loops)
    if a.whole:                 # the part where it stands, its surroundings faded: an image model then sees what is hidden behind what
        px = np.asarray(on_white(img).convert("RGB"), np.float32); m = (mask * np.asarray(img.getchannel("A"), np.float32) / 255)[..., None]
        view = Image.fromarray((px * m + (255 - (255 - px) * 0.35) * (1 - m) + 0.5).astype(np.uint8)).crop(tuple(int(v) for v in bounds(mask, 0.25)))
        W, H = model_size(*view.size); k = min(W / view.width, H / view.height)
        view = view.resize((min(W, max(1, round(view.width * k))), min(H, max(1, round(view.height * k)))), Image.LANCZOS)
        page = Image.new("RGB", (W, H), (255, 255, 255)); page.paste(view, ((W - view.width) // 2, (H - view.height) // 2)); page.save(a.out)
        return {"width": W, "height": H}
    box = tuple(int(v) for v in bounds(mask))
    part = with_alpha(img, mask * np.asarray(img.getchannel("A"), np.float32) / 255).crop(box)
    W, H = model_size(*part.size)
    k = min(W * 0.86 / part.width, H * 0.86 / part.height)
    part = part.resize((max(1, round(part.width * k)), max(1, round(part.height * k))), Image.LANCZOS)
    page = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    at = ((W - part.width) // 2, (H - part.height) // 2); page.alpha_composite(part, at)
    if a.shape:                 # where the piece itself is solid, for `key`
        solid = Image.fromarray((lift(img, loops, "auto")[1] * 255).astype(np.uint8)).crop(box).resize(part.size, Image.LANCZOS)
        shape = Image.new("L", (W, H), 0); shape.paste(solid, at); shape.save(a.shape)
    page.convert("RGB").save(a.out)
    return {"width": W, "height": H, "scale": round(k, 2)}

def solid_inside(rgb, alpha, shape=None, was=None):
    """On a plain page, what clearly isn't the page and isn't at an edge is solid: no half see-through skin. Nor does the
    background remover get to drop something that was solid in the original (shape: its alpha, in the same frame), like the moss under a mushroom."""
    import cv2
    out = alpha < 0.02
    if out.sum() < 400: return alpha
    other = (np.abs(rgb.astype(np.float32) - np.median(rgb[out], 0)).max(2) > 14).astype(np.uint8)
    if shape is not None:           # a hole the original doesn't have: a lit bulb is as white as the page
        n, lab = cv2.connectedComponents((alpha < 0.95).astype(np.uint8), connectivity=4); size = np.maximum(np.bincount(lab.ravel(), minlength=n), 1)
        hole = np.bincount(lab.ravel(), ((shape > 0.7) & (True if was is None else np.abs(rgb.astype(np.float32) - was).max(2) < 90)).ravel(), n) / size > 0.6; hole[0] = False
        hole[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = False; alpha = np.where(hole[lab], 1, alpha)
    return np.where((cv2.erode(other, np.ones((7, 7), np.uint8)) > 0) & ((alpha > 0.3) | (False if shape is None else shape > 0.5)), 1, alpha).astype(np.float32)

def lost(shape, alpha):
    """How much of the original (shape: its alpha, in the same frame) a redrawn picture has nothing for, 0..1: the largest
    missing part. Image models now and then leave out something that stands on or hangs from the main object."""
    import cv2
    n = max(3, round(max(shape.shape) * 0.02)); s = shape > 0.7                  # a line may land a little to the side
    gone = s & (cv2.dilate((alpha > 0.3).astype(np.uint8), np.ones((2 * n + 1,) * 2, np.uint8)) == 0)
    c, _, stats, _ = cv2.connectedComponentsWithStats(gone.astype(np.uint8), connectivity=8)
    return float(stats[1:, cv2.CC_STAT_AREA].max() / s.sum()) if c > 1 else 0.0

def key(a):
    img = load(a.image); alpha = subject(img)
    if (alpha > 0.5).sum() < 64: sys.exit("the redrawn picture has no clear subject")
    shape = np.asarray(Image.open(a.shape).convert("L").resize(img.size), np.float32) / 255 if a.shape else None
    was = np.asarray(on_white(load(a.was)).resize(img.size), np.float32) if getattr(a, "was", None) and shape is not None else None
    if was is not None:             # its own colour, without the white page that shines through soft edges
        f = np.maximum(shape, 0.05)[..., None]; was = np.clip((was - 255 * (1 - f)) / f, 0, 255)
    alpha = solid_inside(np.asarray(img)[..., :3], alpha, shape, was); rgb, alpha = see_through(np.asarray(img)[..., :3], alpha, shape, was)
    img = Image.fromarray(np.dstack([rgb.round().astype(np.uint8), np.asarray(img)[..., 3]]), "RGBA")
    save(with_alpha(img, alpha).crop(tuple(int(v) for v in bounds(alpha))), a.out)
    return {"note": "Part of the original looks to be missing. Compare the takes, or try again."} if shape is not None and lost(shape, alpha) > 0.025 else {}

# OKLab: lightness and two colour axes that can be moved apart from each other
LMS = np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]])
LAB = np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099], [.0259040371, .7827717662, -.8086757660]])
def to_lab(rgb):
    c = rgb / 255.0; c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    return np.cbrt(c @ LMS.T) @ LAB.T
def from_lab(lab):
    c = np.clip((lab @ np.linalg.inv(LAB).T) ** 3 @ np.linalg.inv(LMS).T, 0, 1)
    return np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055) * 255

def recolour(want, have, new):
    """Colours `new` (OKLab), out of a picture whose solid parts are `have`, moved to the range that `want` has. Lightness and colour each
    get the spread they have there, moved gently: a few odd pixels (a lamp's glow, a light edge) must not turn into gold or blue rims."""
    q = np.linspace(4, 96, 24); new = new.copy()
    light = new[:, 0].copy()
    # lightness: not stretched much, built outwards from the middle; black stays black, white gets as bright as the original's brightest
    u, v = np.percentile(have[:, 0], q), np.percentile(want[:, 0], q); x = u + np.arange(24) * 1e-7
    y = np.concatenate([[0], np.cumsum(np.clip(np.diff(v), 0, 2.5 * np.diff(x)))]); y = np.clip(y + np.median(v - y), 0, 1)
    new[:, 0] = np.interp(light, np.concatenate([[min(0, x[0] - .01)], x, [max(1, x[-1] + .01)]]), np.concatenate([[0], y, [max(y[-1], np.percentile(want[:, 0], 99.8))]]))
    # colour: snow and the rock under it each move by their own amount, so per step of lightness, darkest to lightest
    cut = np.linspace(0, 100, 9); mid = lambda t: [z for z in np.array_split(t[np.argsort(t[:, 0])], len(cut) - 1)]
    mine, orig = mid(have), mid(want); at = np.array([z[:, 0].mean() for z in mine]) + np.arange(len(mine)) * 1e-7
    for c in (1, 2):
        ha, wa = np.array([z[:, c].mean() for z in mine]), np.array([z[:, c].mean() for z in orig])
        more = np.clip([(w[:, c].std() + .004) / (h[:, c].std() + .004) for h, w in zip(mine, orig)], .7, 1.5)
        here = np.interp(light, at, ha); to = np.interp(light, at, wa) + (new[:, c] - here) * np.interp(light, at, more)
        new[:, c] += (to - new[:, c]) * np.clip((1 - new[:, 0]) / .06, 0, 1)      # what ends up pure white (a lamp's core) stays white
    return new

def tint(a):
    """Image models redraw dark, moody things paler: give the drawing the original's range of colours and darks."""
    import cv2
    def solid(img):                                   # without the edge, where the old background still shines through
        m = (np.asarray(img)[..., 3] > 230).astype(np.uint8); n = max(1, min(img.size) // 60)
        inner = cv2.erode(m, np.ones((2 * n + 1,) * 2, np.uint8), borderValue=0) > 0
        return inner if inner.sum() >= 200 else m > 0
    old, img = load(a.image), load(a.out); m, k = solid(old), solid(img)
    if m.sum() < 64 or k.sum() < 64: return {}
    px = np.asarray(img).copy(); on = px[..., 3] > 0
    want, have, new = to_lab(np.asarray(old)[..., :3][m]), to_lab(px[..., :3][k]), to_lab(px[..., :3][on])
    px[on, :3] = from_lab(recolour(want, have, new)).round().astype(np.uint8); save(Image.fromarray(px, "RGBA"), a.out)
    return {}

K = 1024                    # side of a crop an image model repaints

def window(img, area, least=0):
    """A square round `area` (0..1 mask) with some of its surroundings: its box in the picture (it may stick out), then
    the picture on white and the area in it, both K x K."""
    import cv2
    x0, y0, x1, y1 = bounds(area); W, H = img.size
    side = max(least, int(max(x1 - x0, y1 - y0) * 1.7) + 32)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    box = [int(v) for v in (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)]
    # beyond the picture's edge: white round a cut-out piece, the nearest pixels round a photo
    pad = (max(0, -box[1]), max(0, box[3] - H), max(0, -box[0]), max(0, box[2] - W))
    how = dict(borderType=cv2.BORDER_CONSTANT, value=(255, 255, 255)) if is_cut(img) else dict(borderType=cv2.BORDER_REPLICATE)
    y, x = slice(max(0, box[1]), min(H, box[3])), slice(max(0, box[0]), min(W, box[2]))
    view = cv2.copyMakeBorder(np.ascontiguousarray(np.asarray(on_white(img))[y, x]), *pad, **how)
    g = cv2.copyMakeBorder((np.ascontiguousarray(area[y, x]) > 0.5).astype(np.uint8) * 255, *pad, cv2.BORDER_CONSTANT, value=0)
    return box, cv2.resize(view, (K, K), interpolation=cv2.INTER_AREA if side > K else cv2.INTER_CUBIC), \
        cv2.dilate(cv2.resize(g, (K, K), interpolation=cv2.INTER_NEAREST), np.ones((9, 9), np.uint8))

def spot(a):
    img = load(a.image); area = outline_mask(img.size, loops_of(a.outline))
    if (area > 0.5).sum() < 16: sys.exit("there is nothing inside the outline")
    box, view, g = window(img, area, min(256, max(img.size)))
    Image.fromarray(view).save(a.init); Image.fromarray(g).save(a.mask)
    whole = on_white(img); whole.thumbnail((K, K), Image.LANCZOS); whole.save(a.whole)
    json.dump({"box": box}, open(a.meta, "w"))
    return {"width": K, "height": K}

def patch(a):
    img = load(a.image); W, H = img.size; box = json.load(open(a.meta))["box"]; side = box[2] - box[0]; note = ""
    area = Image.fromarray((outline_mask(img.size, loops_of(a.outline)) * 255).astype(np.uint8))
    # soft towards the inside, so the join doesn't show and nothing outside the outline changes
    r = min(12.0, max(1.0, side / 80)); hard = np.asarray(area, np.float32) / 255
    soft = np.clip(np.asarray(area.filter(ImageFilter.GaussianBlur(r)), np.float32) / 255 * 2 - 1, 0, 1) * (hard > 0.5)
    page = Image.new("RGB", img.size, (255, 255, 255))
    page.paste(Image.open(a.painted).convert("RGB").resize((side, side), Image.LANCZOS), (box[0], box[1]))
    own = np.asarray(img, np.float32); alpha = own[..., 3] / 255; new = np.asarray(page, np.float32); m = soft[..., None]
    white = np.asarray(on_white(img), np.float32) * (1 - m) + new * m
    if a.shape and is_cut(img):
        x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3]); found = np.zeros_like(alpha)
        found[y0:y1, x0:x1] = subject(Image.fromarray(white[y0:y1, x0:x1].astype(np.uint8)))
        if (found * soft).sum() < 0.05 * (alpha * soft).sum(): note = "No clear edge found in the repainted part, so the old edge was kept."
        else: alpha = alpha * (1 - soft) + found * soft
    # where the new colours sit on a half transparent edge, take the white they were painted on out again
    a_ = np.clip(alpha, 0.1, 1)[..., None]; clear = np.clip((new - 255 * (1 - a_)) / a_, 0, 255)
    rgb = np.where(own[..., 3:] > 0, own[..., :3], clear) * (1 - m) + clear * m
    save(with_alpha(Image.fromarray(np.dstack([rgb, own[..., 3:]]).astype(np.uint8), "RGBA"), alpha), a.out)
    return {"note": note}

def hole(a):
    """The gap = where LEFT lost something IMAGE had. INIT has it filled with the colours around it."""
    import cv2
    img, left = load(a.image), load(a.left)
    gap = np.asarray(img.getchannel("A"), np.int16) - np.asarray(left.getchannel("A"), np.int16) > 8
    if not gap.any(): sys.exit("there is no gap to fill")
    box, view, g = window(img, gap.astype(np.float32))
    Image.fromarray(cv2.inpaint(view, g, 9, cv2.INPAINT_TELEA)).save(a.init); Image.fromarray(g).save(a.mask)
    json.dump({"box": box, "cut": is_cut(img)}, open(a.meta, "w"))
    return {"width": K, "height": K}

def fill(a):
    meta = json.load(open(a.meta)); left = load(a.image); box = meta["box"]
    painted = Image.open(a.painted).convert("RGB").resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
    under = Image.new("RGBA", left.size, (255, 255, 255, 255)); under.paste(painted, box[:2])
    full = under.copy(); full.alpha_composite(left)
    if meta["cut"]:             # keep the piece's own edge; in the gap, only what was painted as part of it
        own = np.asarray(left.getchannel("A"), np.float32) / 255
        inside = np.zeros_like(own)
        x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(left.width, box[2]), min(left.height, box[3])
        inside[y0:y1, x0:x1] = subject(full.crop((x0, y0, x1, y1)))
        was = np.asarray(load(a.original).getchannel("A"), np.float32) / 255      # never outside the piece's old shape
        # only what is clearly part of the piece: the remover's doubts would stay as a grey smudge
        inside = np.clip((inside - 0.4) / 0.4, 0, 1) * was; rgb, seen = see_through(np.asarray(full)[..., :3], np.maximum(own, inside))
        full = Image.fromarray(np.dstack([np.where(own[..., None] > 0.99, np.asarray(full)[..., :3], rgb).round().astype(np.uint8), np.asarray(full)[..., 3]]), "RGBA")
        full = with_alpha(full, drop_specks(np.maximum(own, seen)))
    save(full, a.out)
    return {}

LARGEST = 4096              # longest side upscaling makes

def upscale(a):
    img = load(a.image); most = LARGEST / max(img.size)
    if most < 1.25: sys.exit(f"already {img.width} x {img.height}: upscaling stops at {LARGEST} pixels")
    k = min(a.factor, most); size = tuple(max(1, round(v * k)) for v in img.size)
    rgb = bleed(img); big = Image.fromarray(enlarge(rgb)).resize(size, Image.LANCZOS).convert("RGBA")
    alpha = img.getchannel("A")
    if alpha.getextrema()[0] < 255:         # the edge goes through the model too: only stretched, it comes out in steps
        alpha = Image.fromarray(enlarge(np.repeat(np.asarray(alpha)[..., None], 3, 2))).convert("L")
    alpha = np.asarray(alpha.resize(size, Image.LANCZOS), np.float32) / 255
    alpha = np.where(alpha < .03, 0, np.where(alpha > .97, 1, alpha))       # no faint specks where there was nothing
    save(with_alpha(big, alpha), a.out)
    return {"note": f"Upscaled {k:.1f}x: it stops at {LARGEST} pixels." if k < a.factor else ""}

def bleed(img):
    """The colours, with the nearest solid colour in the fully transparent part, so no dark rim is drawn round the edge."""
    import cv2
    a = np.asarray(img); solid = a[..., 3] >= 128
    if solid.all() or not solid.any(): return a[..., :3].copy()
    _, near = cv2.distanceTransformWithLabels((~solid).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    colour = np.zeros((near.max() + 1, 3), np.uint8); colour[near[solid]] = a[solid][:, :3]
    return np.where(a[..., 3:] > 0, a[..., :3], colour[near])

def enlarge(rgb):
    """RealESRGAN x4 in overlapping tiles; smaller tiles when the card runs out of memory."""
    import torch
    from spandrel import ModelLoader
    path = os.environ.get("UPSCALE_MODEL", "/models/upscale/RealESRGAN_x4plus.pth")
    if not os.path.isfile(path): sys.exit(f"the upscaling model is missing ({path}): run scripts/download-models.sh")
    m = ModelLoader().load_from_file(path).eval(); s, over = m.scale, 16
    dev = "cuda" if torch.cuda.is_available() else "cpu"; m.to(dev)
    half = dev == "cuda" and getattr(m, "supports_half", False)
    if half: m.model.half()
    print(f"{os.path.basename(path)} x{s} on {dev}", flush=True)
    H, W = rgb.shape[:2]; T = max(64, int(os.environ.get("UPSCALE_TILE", "256")))
    while True:
        try:
            out = np.zeros((H * s, W * s, 3), np.uint8); spots = [(y, x) for y in range(0, H, T) for x in range(0, W, T)]
            for i, (y, x) in enumerate(spots, 1):
                print("@@" + json.dumps({"stage": "upscaling", "n": i, "of": len(spots)}), flush=True)
                y0, x0, y1, x1 = max(y - over, 0), max(x - over, 0), min(y + T, H), min(x + T, W)
                t = torch.from_numpy(rgb[y0:min(y1 + over, H), x0:min(x1 + over, W)].copy()).permute(2, 0, 1)[None].float().div(255).to(dev)
                with torch.no_grad(): r = m(t.half() if half else t)[0].float().clamp(0, 1).mul(255).round().byte().permute(1, 2, 0).cpu().numpy()
                out[y * s:y1 * s, x * s:x1 * s] = r[(y - y0) * s:(y1 - y0) * s, (x - x0) * s:(x1 - x0) * s]
            return out
        except torch.cuda.OutOfMemoryError:
            t = r = None; torch.cuda.empty_cache()
            if T <= 64: sys.exit("the graphics card ran out of memory, even in small tiles")
            T = max(64, T // 2); print(f"out of memory: trying again in {T} px tiles", flush=True)

def loops_of(path): return json.load(open(path))["loops"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="do", required=True)
    def cmd(name, fn, *names):
        p = sub.add_parser(name); p.set_defaults(fn=fn)
        for n in names: p.add_argument(n)
        return p
    p = cmd("cut", cut, "image", "outline", "out"); p.add_argument("--edge", choices=["auto", "line"], default="auto"); p.add_argument("--left")
    cmd("cutmany", cutmany, "image", "picks", "outdir")
    p = cmd("ref", ref, "image", "outline", "out"); p.add_argument("--shape"); p.add_argument("--whole", action="store_true")
    k = cmd("key", key, "image", "out"); k.add_argument("--shape"); k.add_argument("--was")
    cmd("tint", tint, "image", "out")
    cmd("hole", hole, "image", "left", "init", "mask", "meta")
    cmd("spot", spot, "image", "outline", "init", "mask", "whole", "meta")
    cmd("patch", patch, "image", "outline", "meta", "painted", "out").add_argument("--shape", action="store_true")
    cmd("upscale", upscale, "image", "out").add_argument("--factor", type=int, choices=[2, 4], default=4)
    cmd("fill", fill, "image", "meta", "painted", "out").add_argument("--original", required=True)
    a = ap.parse_args()
    print("@@" + json.dumps({"stage": "done", **a.fn(a)}), flush=True)
