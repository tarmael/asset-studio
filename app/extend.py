"""Extend a picture past its edges (outpainting), keeping its own pixels.

  python extend.py prep IMAGE GREEN.png META.json --left 0.25 --right 0.25 --top 0 --bottom 0
  python extend.py join META.json PAINTED.png IMAGE OUT.png

prep puts the picture on a bigger green page, at the size image models draw best; the sides are shares of its own width and
height. An image model with an outpainting LoRA fills the green (server.py: run_extend). join lays the original back over
the result at its own size. Old and new meet along the line near each edge where they differ least, so a ragged or faded
edge goes too, and the new part takes on the original's colours there. Everything inside that line stays as it was.
The see-through part of a cut-out piece is not picture: the model sees it as white, and what it draws there is kept.
"""
import argparse, json, os, struct
import numpy as np
from PIL import Image, ImageOps

SIDES = ("left", "right", "top", "bottom")
AREA, STEP, GREEN = 1536 * 640, 32, (0, 255, 0)
MOST, TIMES, LONGEST = 1.2, 3.2, 4096     # a side, the whole page (times the picture), and the longest side of the result in pixels
PROMPT = "Fill the green spaces according to the image"


def load(path, clear=False):
    """The picture, upright, on white. clear: a cut-out keeps its see-through part (RGBA)."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    if clear and im.getchannel("A").getextrema()[0] < 128: return im
    page = Image.new("RGBA", im.size, (255, 255, 255, 255)); page.alpha_composite(im); return page.convert("RGB")


def plan(w, h, by):
    """Where everything goes. work: the page an image model draws; full: the result, with the picture at its own size
    (smaller only if the result would be too long)."""
    def axis(n, a, b, k):
        page = max(256, round(n * (1 + a + b) * k / STEP) * STEP); lead = round(page * a / (1 + a + b)); own = round(page / (1 + a + b))
        if not b: own = page - lead
        s = n / own; return {"page": page, "lead": lead, "own": own, "full": (n + round(lead * s) + round((page - lead - own) * s)), "at": round(lead * s)}
    k = (AREA / (w * h * (1 + by["left"] + by["right"]) * (1 + by["top"] + by["bottom"]))) ** 0.5
    shrink = min(1.0, LONGEST / max(w * (1 + by["left"] + by["right"]), h * (1 + by["top"] + by["bottom"])))
    w, h = round(w * shrink), round(h * shrink); x, y = axis(w, by["left"], by["right"], k / shrink), axis(h, by["top"], by["bottom"], k / shrink)
    return {"by": by, "work": [x["page"], y["page"]], "box": [x["lead"], y["lead"], x["own"], y["own"]], "full": [x["full"], y["full"]], "at": [x["at"], y["at"]], "own": [w, h]}


def prep(image, green, meta, by):
    im = load(image); p = plan(*im.size, by); x, y, w, h = p["box"]
    page = Image.new("RGB", p["work"], GREEN); page.paste(im.resize((w, h), Image.LANCZOS), (x, y)); page.save(green)
    json.dump(p, open(meta, "w")); return p


def join(old, new, at, by, solid=None):
    """old: the picture, new: the painted page (both 0..255 arrays), at: where the picture goes on it, solid: 0..1, how much of
    each pixel is picture (a cut-out)."""
    from scipy.ndimage import gaussian_filter
    from tile import cut
    H, W = new.shape[:2]; h, w = old.shape[:2]; x, y = at; there = new[y:y + h, x:x + w]
    diff = old - there; cost = gaussian_filter(np.minimum((diff ** 2).sum(-1), 6000), 1.0) + 1
    keep = np.ones((h, w), np.float32); soft = max(3.0, min(h, w) / 170)
    for side in SIDES:
        if not by[side]: continue
        c = {"left": cost, "right": cost[:, ::-1], "top": cost.T, "bottom": cost[::-1].T}[side]
        n = c.shape[1]; band = max(8, round(n * 0.06)); c = c[:, :band].copy()
        c[:, :2] += 1e6; c += np.linspace(0, 40, band)             # not on the very edge; otherwise the nearest good place
        line = cut(c, False)[:, None]; m = np.clip((np.arange(n)[None] - line) / soft, 0, 1)
        keep = np.minimum(keep, {"left": m, "right": m[:, ::-1], "top": m.T, "bottom": m.T[::-1]}[side])
    if solid is not None: keep = keep * solid
    # the new part's colours, moved to match the original's where they meet (small differences only: big ones are another drawing)
    f = max(1, round(max(W, H) / 384)); d, wt = np.zeros((H, W, 3), np.float32), np.zeros((H, W), np.float32)
    ok = (np.abs(diff).max(-1) < 30) & (keep > 0); d[y:y + h, x:x + w] = diff * ok[..., None]; wt[y:y + h, x:x + w] = ok
    small = lambda a: np.asarray(Image.fromarray(a).resize((W // f, H // f), Image.BOX), np.float32)
    s = max(W, H) / f * 0.05; g = lambda a: gaussian_filter(small(a), s, mode="constant"); gw = g(wt)
    out = new.copy()
    for i in range(3):
        move = np.clip(g(d[..., i]) / (gw + 1e-3), -20, 20); out[..., i] += np.asarray(Image.fromarray(move.astype(np.float32)).resize((W, H), Image.BICUBIC))
    k = keep[..., None]; out[y:y + h, x:x + w] = old * k + out[y:y + h, x:x + w] * (1 - k)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8), keep


def names(src, out):
    """The outpainting LoRA with its parts named the way stable-diffusion.cpp looks for them. The weights are not touched."""
    if os.path.isfile(out) and os.path.getsize(out) > os.path.getsize(src) * 0.99 and os.path.getmtime(out) >= os.path.getmtime(src): return out
    with open(src, "rb") as f:
        head = json.loads(f.read(struct.unpack("<Q", f.read(8))[0])); body = f.read()
    b = json.dumps({k.replace("base_model.model.", "diffusion_model.", 1): v for k, v in head.items()}).encode(); b += b" " * (-len(b) % 8)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".part", "wb") as f: f.write(struct.pack("<Q", len(b)) + b + body)
    os.replace(out + ".part", out); return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="do", required=True)
    a = sub.add_parser("prep"); [a.add_argument(x) for x in ("image", "green", "meta")]; [a.add_argument("--" + s, type=float, default=0) for s in SIDES]
    a = sub.add_parser("join"); [a.add_argument(x) for x in ("meta", "painted", "image", "out")]
    a = ap.parse_args()
    if a.do == "prep": print(prep(a.image, a.green, a.meta, {s: getattr(a, s) for s in SIDES}), flush=True)
    else:
        p = json.load(open(a.meta)); im = load(a.image, clear=True); im = im if list(im.size) == p["own"] else im.resize(p["own"], Image.LANCZOS)
        new = Image.open(a.painted).convert("RGB").resize(p["full"], Image.LANCZOS)
        px = np.asarray(im, np.float32); solid = px[..., 3] / 255 if px.shape[2] == 4 else None
        out, keep = join(px[..., :3], np.asarray(new, np.float32), p["at"], p["by"], solid); Image.fromarray(out).save(a.out)
        print(f"{a.out}: {p['full'][0]} x {p['full'][1]}, {(keep == 1).sum() / max(1, keep.size if solid is None else (solid == 1).sum()):.0%} of the picture untouched", flush=True)
