"""The texture baker's rasterizer in plain PyTorch, for installs without the compiled custom_rasterizer.

Same two functions and the same answers (tests/test_native.py compares them with stored results of the compiled one): which
triangle is in front at each pixel, and where in it the pixel is. Works on any device PyTorch has; no compiler needed.
"""
import torch

BIG = 2**31 - 1
BATCH = 4_000_000                # pixels looked at in one go: about 300 MB

def _screen(pos, w, h):
    q = pos[:, 3]
    return torch.stack([(pos[:, 0] / q * 0.5 + 0.5) * (w - 1) + 0.5, (0.5 + 0.5 * pos[:, 1] / q) * (h - 1) + 0.5, pos[:, 2] / q * 0.49999 + 0.5], 1)

def _area(a, b, c): return (c[..., 0] - a[..., 0]) * (b[..., 1] - a[..., 1]) - (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1])

def _bary(t, p):
    a, b, c = t[:, 0], t[:, 1], t[:, 2]; area = _area(a, b, c); inv = torch.where(area == 0, 0, 1 / area)
    beta, gamma = _area(a, p, c) * inv, _area(a, b, p) * inv
    out = torch.stack([1 - beta - gamma, beta, gamma], 1)
    return torch.where((area == 0)[:, None], -1.0, out)

def rasterize(pos, tri, resolution, clamp_depth=None, use_depth_prior=0):
    if use_depth_prior: raise NotImplementedError("a depth prior needs the compiled custom_rasterizer")
    h, w = int(resolution[0]), int(resolution[1]); V = pos[0].float(); F = tri.long(); dev = V.device
    S = _screen(V, w, h); T = S[F]                                                # faces x corners x (x, y, depth)
    lo = T[..., :2].amin(1).trunc().clamp(min=0); hi = (T[..., :2].amax(1) + 1).ceil() - 1        # first and last pixel, as the compiled one counts
    hi = torch.minimum(hi, torch.tensor([w - 1, h - 1], device=dev, dtype=hi.dtype))
    n = (hi - lo + 1).nan_to_num(0).clamp(min=0).long(); lo = lo.nan_to_num(0).long(); count = n[:, 0] * n[:, 1]
    best = torch.full((h * w,), BIG * BIG + BIG - 1, dtype=torch.int64, device=dev)
    faces = count.nonzero()[:, 0]; ends = count[faces].cumsum(0); start = 0; done = 0
    while start < len(faces):
        stop = max(start + 1, int(torch.searchsorted(ends, done + BATCH, right=True))); f = faces[start:stop]; c = count[f]
        first = c.cumsum(0) - c; total = int(c.sum())
        for a in range(0, total, BATCH):                                          # (more than once only for a single huge triangle)
            k = torch.arange(a, min(total, a + BATCH), device=dev); i = torch.searchsorted(first, k, right=True) - 1; face = f[i]; k = k - first[i]
            x, y = lo[face, 0] + k % n[face, 0], lo[face, 1] + k // n[face, 0]
            b = _bary(T[face], torch.stack([x, y], 1).float() + 0.5); ok = ((b >= 0) & (b <= 1)).all(1)
            depth = (b * T[face][..., 2]).sum(1); ok &= depth >= 0
            z = (depth[ok] * (2 << 17)).trunc().long()
            best.scatter_reduce_(0, (y * w + x)[ok], z * BIG + face[ok] + 1, "amin")
        done = int(ends[stop - 1]); start = stop
    ids = best % BIG; ids = torch.where(ids == BIG - 1, 0, ids); hit = ids.nonzero()[:, 0]
    out = torch.zeros((h * w, 3), device=dev)
    if len(hit):
        t = F[ids[hit] - 1]; b = _bary(S[t], torch.stack([hit % w, hit // w], 1).float() + 0.5) / V[t][..., 3]
        out[hit] = b * (1 / b.sum(1, keepdim=True))
    return ids.view(h, w).int(), out.view(h, w, 3)

def interpolate(col, findices, barycentric, tri):
    f = (findices - 1).clamp(min=0).long()
    return (barycentric[..., None] * col[0, tri.long()[f]]).sum(-2)[None]
