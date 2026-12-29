"""Find the assets in a picture and outline them, for the Asset ripping tab (app/boards.py runs this).

  find.py IMAGE OUT.json [--names "barrel, sword"] [--most 120]

Without names Segment Anything looks everywhere and keeps the whole objects; what lies inside another object is listed as
its part. On an asset sheet (separate things on a plain page) the page says where each thing ends, and Segment Anything only finds
the parts. With names Grounding DINO finds those things first and Segment Anything outlines them.
OUT.json: {"found": [{"id", "name", "score", "area", "box": [x0, y0, x1, y1], "part_of": id or null, "backdrop": sky or ground, "loops": [...]}]}, largest first;
box and loops from 0 to 1, loops like an outline drawn by hand (rip.py). Uses the graphics card when it can, else the processor.
"""
import argparse, json, os, re, sys, time
import cv2, numpy as np
from PIL import Image
try: import torch
except ImportError: torch = None      # (the tests of choosing and outlining do without)

ROOT = os.environ.get("FIND_MODELS", os.path.join(os.environ.get("MODELS_ROOT", "/models"), "find"))
GRID, BATCH = 32, 64

def say(stage, n=None, of=None): print("@@" + json.dumps({"stage": stage} | ({"n": n, "of": of} if n else {})), flush=True)

def flat(path):
    """The picture on white, and its own alpha when it is a piece that was cut out already."""
    im = Image.open(path).convert("RGBA"); a = np.asarray(im.getchannel("A")); bg = Image.new("RGBA", im.size, (255,) * 4); bg.alpha_composite(im)
    return bg.convert("RGB"), a if a.min() < 250 else None

def onto(m, dev):
    """Move a model to the device. The files are mapped into memory, and AMD's driver can't copy from there on every card."""
    if dev != "cpu":
        for t in [*m.parameters(), *m.buffers()]: t.data = t.data.clone()
    return m.to(dev).eval()

class Outliner:
    def __init__(self, img, dev):
        from transformers import SamModel, SamProcessor
        d = os.path.join(ROOT, "sam-vit-large"); self.dev = dev; self.p = SamProcessor.from_pretrained(d); self.m = onto(SamModel.from_pretrained(d), dev)
        x = self.p(img, return_tensors="pt"); self.sizes = x["original_sizes"], x["reshaped_input_sizes"]
        with torch.no_grad(): self.emb = self.m.get_image_embeddings(x["pixel_values"].to(dev))
        self.k = float(self.sizes[1][0][1]) / img.width
        r = self.sizes[1][0].tolist(); self.low = [round(v / 4) for v in r]       # the part of SAM's 256 x 256 answer that is picture
    def ask(self, points=None, boxes=None):
        """Low-resolution mask logits (n, 3, h, w) and how good SAM thinks each is."""
        kw = {}
        if points is not None: kw = {"input_points": (torch.tensor(points, dtype=torch.float32) * self.k)[None, :, None].to(self.dev), "input_labels": torch.ones(1, len(points), 1, dtype=torch.long, device=self.dev)}
        else: kw = {"input_boxes": (torch.tensor(boxes, dtype=torch.float32) * self.k)[None].to(self.dev)}
        with torch.no_grad(): o = self.m(image_embeddings=self.emb, multimask_output=True, **kw)
        return o.pred_masks[0][..., :self.low[0], :self.low[1]].float().cpu().numpy(), o.iou_scores[0].float().cpu().numpy()

def steady(l): return (l > 1).sum((-1, -2)) / np.maximum((l > -1).sum((-1, -2)), 1)      # does the outline stay put when SAM is stricter

def everything(sam, W, H, alpha):
    pts = [((x + .5) / GRID * W, (y + .5) / GRID * H) for y in range(GRID) for x in range(GRID)]
    if alpha is not None: pts = [p for p in pts if alpha[int(p[1]), int(p[0])] > 128]
    got = []
    for i in range(0, len(pts), BATCH):
        say("looking", i // BATCH + 1, -(-len(pts) // BATCH)); l, s = sam.ask(points=pts[i:i + BATCH]); st = steady(l)
        for a, b in zip(*np.nonzero((s > .86) & (st > .9))): got.append((l[a, b], float(s[a, b] * st[a, b])))
    return got

def named(img, names, sam, dev):
    from transformers import AutoProcessor, GroundingDinoForObjectDetection
    d = os.path.join(ROOT, "grounding-dino-base"); p = AutoProcessor.from_pretrained(d); m = onto(GroundingDinoForObjectDetection.from_pretrained(d), dev)
    boxes, words, score, out = [], [], [], []
    for i, name in enumerate(names):                  # one at a time: in a list, all but the clearest are missed
        say("finding by name", i + 1, len(names)); x = p(images=img, text=name + ".", return_tensors="pt").to(dev)
        with torch.no_grad(): o = m(**x)
        r = p.post_process_grounded_object_detection(o, x.input_ids, box_threshold=.28, text_threshold=.2, target_sizes=[img.size[::-1]])[0]
        boxes += r["boxes"].cpu().tolist(); score += r["scores"].cpu().tolist(); words += [name] * len(r["boxes"])
    say("outlining")
    for i in range(0, len(boxes), 32):
        l, s = sam.ask(boxes=boxes[i:i + 32])
        for k in range(len(l)): b = int(s[k].argmax()); out.append((l[k, b], score[i + k], words[i + k]))
    return out

def loops_of(m, W, H):
    """The mask's edge as loops like drawn ones: outsides add, holes erase."""
    cs, tree = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE); out = []
    if tree is None: return out
    big = max(cv2.contourArea(c) for c in cs)
    for hole in (False, True):
        for c, t in zip(cs, tree[0]):
            if (t[3] >= 0) == hole and cv2.contourArea(c) >= max(12, big * .004):
                c = cv2.approxPolyDP(c, max(.6, .0006 * max(W, H)), True)[:, 0]
                if len(c) > 2: out.append({"erase": hole, "points": [[round((x + .5) / W, 5), round((y + .5) / H, 5)] for x, y in c.tolist()]})
    return out

def choose(got, words, area_min, area_max):
    """One mask per thing. Returns [(mask, score, word, part_of index)], largest first."""
    items = []
    for i, g in enumerate(got):
        m = g[0] > 0; n, l, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
        if n < 2: continue
        big = st[1:, 4].max(); m = np.isin(l, [k for k in range(1, n) if st[k, 4] >= .05 * big]); a = m.mean()
        if not area_min <= a <= area_max: continue
        e = [m[:3].any(0).mean(), m[-3:].any(0).mean(), m[:, :3].any(1).mean(), m[:, -3:].any(1).mean()]     # how much of each side it touches
        if not words and (sum(v > .5 for v in e) >= 3 or sum(v > .9 for v in e) >= 2): continue        # a plain background
        cols = m.any(0); back = bool(not words and a > .15 and ((e[2] > .02 and e[3] > .02) or (max(e) > .35 and cols.mean() > .4)))       # sky, ground: things stand on it
        items.append((m, g[1], g[2] if words else "", a, g[0], back))
    items.sort(key=lambda t: -t[1]); keep = []; F = np.zeros((0, items[0][0].size), np.float32) if items else None
    for t in items:
        f = t[0].ravel().astype(np.float32)
        if len(F):
            inter = F @ f; iou = inter / (F.sum(1) + f.sum() - inter)
            if iou.max() > (.7 if not words else .6): continue
        F = np.vstack([F, f]); keep.append(t)
    order = sorted(range(len(keep)), key=lambda i: -keep[i][3]); keep = [keep[i] for i in order]; F = F[order] if keep else F
    out = []
    for i, t in enumerate(keep):
        up = None
        for j in range(i - 1, -1, -1):                 # the smallest thing that holds this one
            if not keep[j][5] and (F[j] @ F[i]) / F[i].sum() > .85: up = j; break
        out.append((*t, up))
    return out

def sheet(path):
    """An asset sheet: separate things on a plain or see-through page. There the page itself says where each one ends.
    Returns a mask per thing (largest first), or [] when the picture is not a sheet."""
    im = Image.open(path).convert("RGBA"); px = np.asarray(im, np.float32); H, W = px.shape[:2]; rgb, alpha = px[..., :3], px[..., 3]; u = max(W, H) / 1536
    rim = np.zeros((H, W), bool); b = max(3, round(5 * u)); rim[:b] = rim[-b:] = True; rim[:, :b] = rim[:, -b:] = True
    if (alpha < 16).mean() > .15 and (alpha[rim] < 16).mean() > .8: page = alpha <= 40; sure = page; dark = False
    else:                                                  # a page may get lighter to one side: fit its colour, from the rim inwards
        yy, xx = np.mgrid[-1:1:H * 1j, -1:1:W * 1j].astype(np.float32); T = np.stack([np.ones_like(xx), xx, yy, xx * yy, xx * xx, yy * yy], -1)
        near = rim & (np.abs(rgb - np.median(rgb[rim], 0)).max(-1) < 40)
        if near.sum() < .8 * rim.sum(): return []
        for _ in range(4):
            i = np.flatnonzero(near); i = i[::max(1, len(i) // 20000)]; c = np.linalg.lstsq(T.reshape(-1, 6)[i], rgb.reshape(-1, 3)[i], rcond=None)[0]; d = np.abs(rgb - T @ c).max(-1); near = d < 14
        wide = max(14, min(26, 2.2 * float(np.percentile(d[rim], 90)))); page = d < wide; sure = d < wide * .6; dark = float(np.median(rgb[rim])) < 70
    if page.mean() < .25 or page[rim].mean() < .85: return []
    n, l = cv2.connectedComponents(page.astype(np.uint8), connectivity=4); out = np.unique(l[rim & page]); outside = np.isin(l, out[out > 0])
    solid = cv2.morphologyEx((~outside).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, l, st, _ = cv2.connectedComponentsWithStats(solid, connectivity=8); least = max(30, 1.2e-5 * W * H); ids = [i for i in range(1, n) if st[i, 4] >= least]
    ids.sort(key=lambda i: -st[i, 4]); group = {i: i for i in ids}; gap = max(2, round(7 * u))
    for i in reversed(ids):                                # a pebble next to a bush, a spark over a lamp: goes with the bigger thing it nearly touches
        x, y, w, h, a = st[i]
        if a > 6e-4 * W * H: break
        x0, y0 = max(0, x - gap), max(0, y - gap); cut = l[y0:y + h + gap, x0:x + w + gap]
        reach = cv2.dilate((cut == i).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * gap + 1,) * 2)) > 0
        by = [(int((cut[reach] == j).sum()), j) for j in np.unique(cut[reach]) if j in group and j != i and st[j, 4] > 6 * a]
        if by: group[i] = max(by)[1]
    def root(i):
        while group[i] != i: i = group[i]
        return i
    things = {}
    for i in ids: things.setdefault(root(i), []).append(i)
    nh, lh, sh, _ = cv2.connectedComponentsWithStats((sure & ~outside).astype(np.uint8), connectivity=4)       # holes: the page seen through a fence
    clear = [] if dark else [i for i in range(1, nh) if sh[i, 4] >= max(12, 1e-5 * W * H)]        # (on a dark page a hole looks like any shadow)
    masks = [np.isin(l, v) & ~np.isin(lh, clear) for v in things.values()]; masks = sorted((m for m in masks if m.sum() > 2.5e-4 * W * H), key=lambda m: -m.sum())
    return masks if len(masks) >= 4 and masks[0].mean() < .45 else []

def sort_in(page, items):
    """Put what Segment Anything found (as from choose) into the things of a sheet: {item: thing it is a part of}. What is
    a whole thing again, or lies across several, is left out."""
    out = {}
    if not page or not items: return out
    h, w = items[0][0].shape; low = [cv2.resize(m.astype(np.uint8), (w, h), interpolation=cv2.INTER_AREA) > 0 for m in page]
    for i, t in enumerate(items):
        m = t[0]; n = m.sum(); inside = [(m & l).sum() for l in low]; j = int(np.argmax(inside))
        if inside[j] > .85 * n and n < .8 * low[j].sum(): out[i] = j
    return out

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("image"); ap.add_argument("out"); ap.add_argument("--names", default=""); ap.add_argument("--most", type=int, default=120); a = ap.parse_args(); t0 = time.time()
    dev = os.environ.get("FIND_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
    img, alpha = flat(a.image); W, H = img.size; names = [n for n in (re.sub(r"[^\w\s'-]", " ", x).strip().lower() for x in a.names.split(",")) if n]
    say("reading the picture"); sam = Outliner(img, dev); print(f"picture read on {dev}, {time.time() - t0:.0f}s", flush=True)
    got = named(img, names, sam, dev) if names else everything(sam, W, H, alpha); print(f"{len(got)} candidates, {time.time() - t0:.0f}s", flush=True)
    found, whole = [], set(); picked = choose(got, bool(names), .0004, .9 if names else .75)
    page = [] if names else sheet(a.image)[:a.most]; parts = sort_in(page, picked); first = len(picked)
    if page: print(f"an asset sheet: {len(page)} things", flush=True)
    for i, m in enumerate(page):
        ys, xs = np.nonzero(m); L = loops_of(m, W, H)
        if L: found.append({"id": first + i, "name": "", "score": 1.0, "area": round(float(m.mean()), 5), "box": [round(v, 5) for v in (xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H)], "part_of": None, "backdrop": False, "loops": L})
    solid = (alpha > 128).mean() if alpha is not None else 0
    for i, (m, score, word, area, logits, back, up) in enumerate(picked):
        if page and i not in parts: continue
        if solid and area > .85 * solid: whole.add(i); continue             # a piece: all of it is no news, its parts are
        if len(found) >= a.most: break
        full = cv2.resize(logits, (W, H), interpolation=cv2.INTER_CUBIC) > 0; near = cv2.dilate(cv2.resize(m.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST), np.ones((5, 5), np.uint8)) > 0
        full &= near
        if alpha is not None: full &= alpha > 40
        if not full.any(): continue
        ys, xs = np.nonzero(full); L = loops_of(full, W, H)
        if L: found.append({"id": i, "name": word, "score": round(score, 3), "area": round(float(area), 5), "box": [round(v, 5) for v in (xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H)], "part_of": up if up in parts or not page else first + parts[i], "backdrop": back and not page, "loops": L})
    have = {f["id"] for f in found}
    for f in found: f["part_of"] = f["part_of"] if f["part_of"] in have else None
    json.dump({"found": found, "w": W, "h": H}, open(a.out, "w")); print("@@" + json.dumps({"found": len(found), "seconds": round(time.time() - t0), "on": dev}), flush=True)

if __name__ == "__main__": main()
