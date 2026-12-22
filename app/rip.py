"""Cutting assets out of pictures, for the Asset ripping tab (app/boards.py runs this).

  cut   IMAGE OUTLINE.json OUT.png [--edge auto|line] [--left LEFT.png]
        the outlined part of IMAGE with a transparent background, at the picture's own resolution.
        auto: find the object's edge inside the outline (rembg); line: cut along the outline itself.
        A picture that is already cut out is always cut along the outline: its background is gone.
        --left also writes IMAGE without that part.
  ref   IMAGE OUTLINE.json OUT.png        the outlined part on white, sized for an image model to redraw
  key   DRAWN.png OUT.png                 a redrawn picture (plain background) -> transparent
  hole  IMAGE LEFT.png INIT.png MASK.png META.json     a square crop round the gap in LEFT, to be painted in
  fill  LEFT.png META.json PAINTED.png OUT.png --original IMAGE    puts the painted crop back, changing only the gap

Every result X.png also gets X_white.png, the same on a white background. OUTLINE.json is
{"loops": [{"erase": false, "points": [[x, y], ...]}, ...]} with x and y from 0 to 1, applied in order.
The last line printed is @@{...} with what happened. Runs on the CPU.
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
    return max(0, xs.min() - p), max(0, ys.min() - p), min(w, xs.max() + 1 + p), min(h, ys.max() + 1 + p)

_session = None
def subject(img):
    """0..1 mask of the main subject of a picture (rembg, the same model the 3D step uses)."""
    global _session
    from rembg import new_session, remove
    _session = _session or new_session(os.environ.get("REMBG_MODEL", "u2net"))
    return np.asarray(remove(img.convert("RGB"), session=_session, only_mask=True).convert("L"), np.float32) / 255

def cut_alpha(img, loops, edge):
    """The alpha of the outlined part in the whole picture's frame, and a note when it isn't what was asked."""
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
    return mask * own, note


def cut(a):
    img = load(a.image)
    alpha, note = cut_alpha(img, loops_of(a.outline), a.edge)
    if (alpha > 0.5).sum() < 16: sys.exit("there is nothing inside the outline")
    box = tuple(int(v) for v in bounds(alpha))
    save(with_alpha(img, alpha).crop(box), a.out)
    if a.left:
        # grown a little, so no thin outline of the part stays behind
        gone = Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(0.7))
        rest = np.asarray(img.getchannel("A"), np.float32) / 255 * (1 - np.asarray(gone, np.float32) / 255)
        if (rest > 0.5).sum() < 16: sys.exit("nothing would be left: the outline covers the whole picture")
        save(with_alpha(img, rest), a.left)
    return {"note": note}

def model_size(w, h):
    """Width and height (multiples of 16, about a megapixel) of the same shape, no longer than 2:1."""
    r = min(2.0, max(0.5, w / h))
    return tuple(int(round(v / 16)) * 16 for v in ((AREA * r) ** 0.5, (AREA / r) ** 0.5))

def ref(a):
    img = load(a.image); mask = outline_mask(img.size, loops_of(a.outline))
    part = with_alpha(img, mask * np.asarray(img.getchannel("A"), np.float32) / 255).crop(tuple(int(v) for v in bounds(mask)))
    W, H = model_size(*part.size)
    k = min(W * 0.86 / part.width, H * 0.86 / part.height)
    part = part.resize((max(1, round(part.width * k)), max(1, round(part.height * k))), Image.LANCZOS)
    page = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    page.alpha_composite(part, ((W - part.width) // 2, (H - part.height) // 2))
    page.convert("RGB").save(a.out)
    return {"width": W, "height": H}

def key(a):
    img = load(a.image); alpha = subject(img)
    if (alpha > 0.5).sum() < 64: sys.exit("the redrawn picture has no clear subject")
    save(with_alpha(img, alpha).crop(tuple(int(v) for v in bounds(alpha))), a.out)
    return {}

def hole(a):
    """The gap = where LEFT lost something IMAGE had. INIT has it filled with the colours around it."""
    import cv2
    img, left = load(a.image), load(a.left)
    gap = np.asarray(img.getchannel("A"), np.int16) - np.asarray(left.getchannel("A"), np.int16) > 8
    if not gap.any(): sys.exit("there is no gap to fill")
    x0, y0, x1, y1 = bounds(gap.astype(np.float32)); W, H = img.size
    side = int(max(x1 - x0, y1 - y0) * 1.7) + 32
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    box = (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)     # may stick out of the picture
    K = 1024
    # beyond the picture's edge: white round a cut-out piece, the nearest pixels round a photo
    pad = (max(0, -box[1]), max(0, box[3] - H), max(0, -box[0]), max(0, box[2] - W))
    how = dict(borderType=cv2.BORDER_CONSTANT, value=(255, 255, 255)) if is_cut(img) else dict(borderType=cv2.BORDER_REPLICATE)
    y, x = slice(max(0, box[1]), min(H, box[3])), slice(max(0, box[0]), min(W, box[2]))
    view = cv2.copyMakeBorder(np.ascontiguousarray(np.asarray(on_white(img))[y, x]), *pad, **how)
    g = cv2.copyMakeBorder(gap[y, x].astype(np.uint8) * 255, *pad, cv2.BORDER_CONSTANT, value=0)
    view = cv2.resize(view, (K, K), interpolation=cv2.INTER_AREA if side > K else cv2.INTER_CUBIC)
    g = cv2.dilate(cv2.resize(g, (K, K), interpolation=cv2.INTER_NEAREST), np.ones((9, 9), np.uint8))
    Image.fromarray(cv2.inpaint(view, g, 9, cv2.INPAINT_TELEA)).save(a.init); Image.fromarray(g).save(a.mask)
    json.dump({"box": [int(v) for v in box], "cut": is_cut(img)}, open(a.meta, "w"))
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
        full = with_alpha(full, np.maximum(own, inside * was))
    save(full, a.out)
    return {}

def loops_of(path): return json.load(open(path))["loops"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="do", required=True)
    def cmd(name, fn, *names):
        p = sub.add_parser(name); p.set_defaults(fn=fn)
        for n in names: p.add_argument(n)
        return p
    p = cmd("cut", cut, "image", "outline", "out"); p.add_argument("--edge", choices=["auto", "line"], default="auto"); p.add_argument("--left")
    cmd("ref", ref, "image", "outline", "out")
    cmd("key", key, "image", "out")
    cmd("hole", hole, "image", "left", "init", "mask", "meta")
    cmd("fill", fill, "image", "meta", "painted", "out").add_argument("--original", required=True)
    a = ap.parse_args()
    print("@@" + json.dumps({"stage": "done", **a.fn(a)}), flush=True)
