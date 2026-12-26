"""Find the assets in a picture and outline them, for the Asset ripping tab (app/boards.py runs this).

  find.py IMAGE OUT.json [--names "barrel, sword"] [--most 120]

Without names Segment Anything looks everywhere and keeps the whole objects; what lies inside another object is listed as
its part. With names Grounding DINO finds those things first and Segment Anything outlines them.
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

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("image"); ap.add_argument("out"); ap.add_argument("--names", default=""); ap.add_argument("--most", type=int, default=120); a = ap.parse_args(); t0 = time.time()
    dev = os.environ.get("FIND_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
    img, alpha = flat(a.image); W, H = img.size; names = [n for n in (re.sub(r"[^\w\s'-]", " ", x).strip().lower() for x in a.names.split(",")) if n]
    say("reading the picture"); sam = Outliner(img, dev); print(f"picture read on {dev}, {time.time() - t0:.0f}s", flush=True)
    got = named(img, names, sam, dev) if names else everything(sam, W, H, alpha); print(f"{len(got)} candidates, {time.time() - t0:.0f}s", flush=True)
    found, whole = [], set()
    solid = (alpha > 128).mean() if alpha is not None else 0
    for i, (m, score, word, area, logits, back, up) in enumerate(choose(got, bool(names), .0004, .9 if names else .75)):
        if solid and area > .85 * solid: whole.add(i); continue             # a piece: all of it is no news, its parts are
        if len(found) >= a.most: break
        full = cv2.resize(logits, (W, H), interpolation=cv2.INTER_CUBIC) > 0; near = cv2.dilate(cv2.resize(m.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST), np.ones((5, 5), np.uint8)) > 0
        full &= near
        if alpha is not None: full &= alpha > 40
        if not full.any(): continue
        ys, xs = np.nonzero(full); L = loops_of(full, W, H)
        if L: found.append({"id": i, "name": word, "score": round(score, 3), "area": round(float(area), 5), "box": [round(v, 5) for v in (xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H)], "part_of": up, "backdrop": back, "loops": L})
    have = {f["id"] for f in found}
    for f in found: f["part_of"] = f["part_of"] if f["part_of"] in have else None
    json.dump({"found": found, "w": W, "h": H}, open(a.out, "w")); print("@@" + json.dumps({"found": len(found), "seconds": round(time.time() - t0), "on": dev}), flush=True)

if __name__ == "__main__": main()
