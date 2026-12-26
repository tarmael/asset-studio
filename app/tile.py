"""A seamless square texture from a photo, keeping the photo's own pixels.

  python tile.py photo.png out.png [--size 1024] [--no-even] [--no-tile]

1. Even light: the slow change of brightness across the photo (a lamp, a shaded corner) is taken out.
2. Tiling: opposite edges are laid over each other and joined along the line where they differ least. How far they
   overlap is searched for, so the join of a regular pattern (bricks, planks, tiles) falls on a repeat of it.
"""
import argparse
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, gaussian_filter1d

SIZES = (512, 1024, 2048)


def soft(a, s): return gaussian_filter(a, (s, s) + (0,) * (a.ndim - 2), mode="reflect")
def grey(a): return a @ np.array([0.299, 0.587, 0.114], np.float32)


def even(a):
    """Take out the light's fall-off, keep the colours and the average brightness."""
    lum = grey(a); low = soft(lum, max(a.shape[:2]) / 5)
    return np.clip(a * np.clip(lum.mean() / np.maximum(low, 1e-3), 0.4, 2.5)[..., None], 0, 1)


def repeats(a):
    """[(how badly the edges match, repeat length as a share of the width)], best first: at every length, the strip after
    it is compared with the strip at the start."""
    n = a.shape[1]; out = []
    var = max(float(a.var()), 1e-6)
    for p in range(round(n * 0.6), round(n * 0.88) + 1):
        d = ((a[:, p:] - a[:, :n - p]) ** 2).mean() / (2 * var)
        out.append((float(d), p / n))
    return sorted(out)


def lengths(a):
    """How much of the picture, across and down, becomes one tile."""
    k = 256 / max(a.shape[:2]); im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    s = np.asarray(im.resize([max(32, round(v * k)) for v in im.size], Image.LANCZOS), np.float32) / 255
    s = s - soft(s, 24)
    def few(l):                                             # the best ones that aren't neighbours of each other
        keep = []
        for d, p in l:
            if all(abs(p - q) > 0.02 for _, q in keep): keep.append((d, p))
            if len(keep) == 8: break
        return keep
    # a small push towards a big tile, and towards the same length both ways (the result is square: anything else is stretched)
    best = min(((dx + dy + 0.3 * (1.76 - px - py) + 0.8 * abs(np.log(px / py)), px, py)
                for dx, px in few(repeats(s)) for dy, py in few(repeats(s.transpose(1, 0, 2)))))
    return best[1], best[2]


def cut(cost, ring):
    """For every row the column where the join is cheapest, moving one column a row at most. ring: the first and last row meet."""
    h, w = cost.shape
    def path(start=None):
        c = cost.copy(); back = np.zeros((h, w), np.int8)
        if start is not None: c[0] = np.inf; c[0, start] = cost[0, start]
        for y in range(1, h):
            up = np.full((3, w), np.inf); up[0, 1:] = c[y - 1, :-1]; up[1] = c[y - 1]; up[2, :-1] = c[y - 1, 1:]
            k = up.argmin(0); back[y] = k - 1; c[y] += up[k, np.arange(w)]
        last = c[-1]
        if start is not None: near = np.abs(np.arange(w) - start) > 1; last = np.where(near, np.inf, last)
        x = int(last.argmin()); total = float(last[x]); line = np.empty(h, int)
        for y in range(h - 1, -1, -1): line[y] = x; x += int(back[y, x])
        return total, line
    total, line = path()
    if not ring: return line
    # the join must meet itself: try starting where the free one passes at a few places
    starts = sorted({int(line[0]), int(line[-1]), int(line[h // 2]), *np.linspace(w * .2, w * .8, 6).astype(int).tolist()})
    return min((path(s) for s in starts), key=lambda r: r[0])[1]


def close(a, p, ring):
    """Make `a` repeat after p columns. The pixels after p are laid over the start, and joined there."""
    ov = a.shape[1] - p; A, B = a[:, :ov], a[:, p:]         # at column 0 only B may show (it goes on from p-1), at ov only A
    diff = ((A - B) ** 2).sum(-1); smooth = ("wrap" if ring else "reflect", "nearest")
    cost = gaussian_filter(diff, 1.0, mode=smooth) + 1e-4
    edge = max(2, ov // 8); cost[:, :edge] += 1e3; cost[:, -edge:] += 1e3
    line = cut(cost, ring); x = np.arange(ov)[None, :]
    sharp = np.clip((x - line[:, None]) / max(2.0, ov / 48) + 0.5, 0, 1)[..., None]      # fine detail: joined at the line
    wide = np.clip((x - edge / 2) / (ov - edge), 0, 1); wide = (wide * wide * (3 - 2 * wide))[..., None]     # colour: over the whole strip
    s = ov / 10; lo = lambda v: gaussian_filter(v, (s, s, 0), mode=(smooth[0], "nearest", "nearest"))
    la, lb = lo(A), lo(B)
    out = a[:, :p].copy(); out[:, :ov] = np.clip(la * wide + lb * (1 - wide) + (A - la) * sharp + (B - lb) * (1 - sharp), 0, 1)
    return out


def tile(a):
    px, py = lengths(a); h, w = a.shape[:2]
    a = close(a, round(w * px), False)
    return close(a.transpose(1, 0, 2), round(h * py), True).transpose(1, 0, 2), (px, py)


def fit(side):
    """The size that suits a picture this many pixels wide: not blown up, not much thrown away."""
    return max([s for s in SIZES if s <= side * 1.1] or [SIZES[0]])


def shrink(a, size):
    """Resize without breaking the tiling: with a margin that goes round."""
    h, w = a.shape[:2]; mh, mw = h // 8, w // 8
    big = Image.fromarray((np.pad(a, ((mh, mh), (mw, mw), (0, 0)), mode="wrap") * 255 + 0.5).astype(np.uint8))
    return big.resize((size, size), Image.LANCZOS, box=(mw, mh, mw + w, mh + h))


def make(im, size=0, light=True, join=True):
    a = np.asarray(im.convert("RGB"), np.float32) / 255
    work = (size or fit(max(a.shape[:2]))) * 1.4            # no need to join more pixels than the result can show
    if max(a.shape[:2]) > work:
        im = im.convert("RGB").resize([round(v * work / max(im.size)) for v in im.size], Image.LANCZOS); a = np.asarray(im, np.float32) / 255
    if light: a = even(a)
    used = (1, 1)
    if join: a, used = tile(a)
    size = size or fit(max(a.shape[:2]))
    return shrink(a, size) if join else Image.fromarray((a * 255 + 0.5).astype(np.uint8)).resize((size, size), Image.LANCZOS), used


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("photo"); ap.add_argument("out")
    ap.add_argument("--size", type=int, default=0); ap.add_argument("--no-even", action="store_true"); ap.add_argument("--no-tile", action="store_true")
    a = ap.parse_args()
    im, used = make(Image.open(a.photo), a.size, not a.no_even, not a.no_tile); im.save(a.out)
    print(f"{a.out}: {im.width} px, one tile is {used[0]:.0%} x {used[1]:.0%} of the picture", flush=True)
