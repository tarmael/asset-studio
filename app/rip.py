"""Cutting assets out of pictures, for the Asset ripping tab (app/boards.py runs this).

  cut   IMAGE OUTLINE.json OUT.png [--edge auto|line] [--left LEFT.png]
        the outlined part of IMAGE with a transparent background, at the picture's own resolution.
        auto: find the object's edge inside the outline (rembg); line: cut along the outline itself.
        A picture that is already cut out is always cut along the outline: its background is gone.
        --left also writes IMAGE without that part.
  ref   IMAGE OUTLINE.json OUT.png        the outlined part on white, sized for an image model to redraw
  key   DRAWN.png OUT.png                 a redrawn picture (plain background) -> transparent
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
        full = with_alpha(full, np.maximum(own, inside * was))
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
    cmd("ref", ref, "image", "outline", "out")
    cmd("key", key, "image", "out")
    cmd("hole", hole, "image", "left", "init", "mask", "meta")
    cmd("spot", spot, "image", "outline", "init", "mask", "whole", "meta")
    cmd("patch", patch, "image", "outline", "meta", "painted", "out").add_argument("--shape", action="store_true")
    cmd("upscale", upscale, "image", "out").add_argument("--factor", type=int, choices=[2, 4], default=4)
    cmd("fill", fill, "image", "meta", "painted", "out").add_argument("--original", required=True)
    a = ap.parse_args()
    print("@@" + json.dumps({"stage": "done", **a.fn(a)}), flush=True)
