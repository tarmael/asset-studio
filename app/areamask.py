"""Repaint-area brush maths, shared by texture3d.py (the real job) and the server's preview.

The brush is a list of spheres [x, y, z, radius] placed on the model as shown in the browser (the finished
copy, which finishing may have moved and scaled). map_points() moves them onto the working copy the job
paints; a texel's weight is 1 well inside a sphere and fades to 0 at its edge (FEATHER of the radius).
A texel counts as "in the area" above 0.5.

  python areamask.py model.glb area.json out_prefix     # writes out_prefix.glb (area tinted red) and _mask.png
"""
import json, sys
import numpy as np

FEATHER = 0.35          # fraction of a sphere's radius over which the weight fades from 1 to 0
MIN_TEXELS = 50         # fewer texels than this over 0.5: the job refuses ("doesn't touch the model")

def map_points(area, model_bounds):
    """The brush spheres as an (n, 4) array in the coordinates of a model with model_bounds."""
    pts = np.asarray(area.get("points", []), dtype=np.float64).reshape(-1, 4).copy()
    if "bounds" in area and len(pts):
        fb, wb = np.asarray(area["bounds"], float), np.asarray(model_bounds, float)
        s = (wb[1] - wb[0]).max() / max((fb[1] - fb[0]).max(), 1e-9)
        pts[:, :3] = (pts[:, :3] - fb[0]) * s + wb[0]; pts[:, 3] *= s
    return pts

def sphere_weights(pos, pts):
    """pos: (..., 3) positions (NaN where no surface). Weight per position, 0..1 (numpy)."""
    flat = pos.reshape(-1, 3); w = np.zeros(len(flat))
    ok = ~np.isnan(flat[:, 0]); idx = np.nonzero(ok)[0]; p = flat[idx]
    for x, y, z, r in pts:
        near = np.all(np.abs(p - (x, y, z)) < r, axis=1)          # cheap box test first
        if not near.any(): continue
        d = np.linalg.norm(p[near] - (x, y, z), axis=1)
        k = idx[near]; w[k] = np.maximum(w[k], np.clip((r - d) / (FEATHER * r), 0, 1))
    return w.reshape(pos.shape[:-1])

def texel_positions(vertices, faces, uv, W, H):
    """Model position of each texel centre of a W x H texture (NaN where no triangle covers it).
    uv as trimesh loads it (v up); row 0 is the top of the image."""
    pos = np.full((H, W, 3), np.nan)
    px = np.stack([uv[:, 0] * W - 0.5, (1 - uv[:, 1]) * H - 0.5], 1)
    for f in faces:
        a, b, c = px[f]
        x0, y0 = np.floor(np.minimum(np.minimum(a, b), c)).astype(int)
        x1, y1 = np.ceil(np.maximum(np.maximum(a, b), c)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W - 1), min(y1, H - 1)
        if x1 < x0 or y1 < y0: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-12: continue
        l1 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / den
        l2 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / den
        l3 = 1 - l1 - l2
        inside = (l1 >= -1e-4) & (l2 >= -1e-4) & (l3 >= -1e-4)
        if not inside.any(): continue
        v = vertices[f]
        p = l1[..., None] * v[0] + l2[..., None] * v[1] + l3[..., None] * v[2]
        pos[gy[inside], gx[inside]] = p[inside]
    return pos

# The preview's views, orthographic, glTF axes (Y up, front = +Z): (screen x axis, sign), (screen y axis, sign),
# (axis towards the camera, sign). A view's frame is the model's bounding box centre, half-width = 0.55 x its
# largest side, so it is the same for a moved or scaled copy (the finished file vs the working copy).
VIEWS = {"front": ((0, 1), (1, 1), (2, 1)), "right": ((2, -1), (1, 1), (0, 1)), "back": ((0, -1), (1, 1), (2, -1)),
         "left": ((2, 1), (1, 1), (0, -1)), "top": ((0, 1), (2, -1), (1, 1))}
HEADER = 18           # px of label strip above the panels

def view_frame(bounds):
    lo, hi = np.asarray(bounds, float); return (lo + hi) / 2, (hi - lo).max() * 0.55 or 1

def pick_points(mesh, picks):
    """picks: [[view, x, y, radius], ...], x and y from 0 to 1 across that view's panel of the preview image
    (0, 0 = its top left, under the label strip). Casts a ray from that view, as a click in the brush does;
    returns brush spheres [[x, y, z, radius], ...] where the rays hit, and the indices of picks that missed."""
    V = np.asarray(mesh.vertices, float); T = V[np.asarray(mesh.faces)]
    ctr, ext = view_frame(mesh.bounds); out, missed = [], []
    for i, (v, x, y, r) in enumerate(picks):
        if v not in VIEWS: raise ValueError(f"unknown view '{v}' (have: {', '.join(VIEWS)})")
        (ax, sx), (ay, sy), (az, sz) = VIEWS[v]
        # the ray runs along axis az: find triangles whose (ax, ay) shadow holds the spot, then the nearest one
        px, py = ctr[ax] + (2 * x - 1) * ext * sx, ctr[ay] + (1 - 2 * y) * ext * sy
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        den = (b[:, ay] - c[:, ay]) * (a[:, ax] - c[:, ax]) + (c[:, ax] - b[:, ax]) * (a[:, ay] - c[:, ay])
        ok = np.abs(den) > 1e-15; den = np.where(ok, den, 1)
        l1 = ((b[:, ay] - c[:, ay]) * (px - c[:, ax]) + (c[:, ax] - b[:, ax]) * (py - c[:, ay])) / den
        l2 = ((c[:, ay] - a[:, ay]) * (px - c[:, ax]) + (a[:, ax] - c[:, ax]) * (py - c[:, ay])) / den
        l3 = 1 - l1 - l2; hit = ok & (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        if not hit.any(): missed.append(i); continue
        P = l1[hit, None] * a[hit] + l2[hit, None] * b[hit] + l3[hit, None] * c[hit]
        p = P[np.argmax(P[:, az] * sz)]                               # nearest the camera
        out.append([*map(float, p), float(r)])
    return out, missed

def render_views(pos, rgb, bounds, size=320):
    """Front, right, back, left and top views of coloured surface points (texel centres), side by side:
    what an agent with no 3D viewer can look at. Ticks every 0.1 along each panel's edges, for picks."""
    from PIL import Image, ImageDraw
    ok = ~np.isnan(pos[..., 0]); p, c = pos[ok], rgb[ok]
    ctr, ext = view_frame(bounds); views = VIEWS
    out = Image.new("RGB", (size * len(views), size + HEADER), (24, 24, 28)); dr = ImageDraw.Draw(out)
    for i, (name, ((ax, sx), (ay, sy), (az, sz))) in enumerate(views.items()):
        q = p - ctr
        x = ((q[:, ax] * sx / ext + 1) / 2 * (size - 1)).astype(int)
        y = ((1 - (q[:, ay] * sy / ext + 1) / 2) * (size - 1)).astype(int)
        z = q[:, az] * sz
        img = np.full((size, size, 3), 40, np.uint8); depth = np.full((size, size), -np.inf)
        order = np.argsort(z)                                   # far first: nearer points overwrite
        for dx in (-1, 0, 1):                                   # 3x3 splats close the gaps (else the far side shows through)
            for dy in (-1, 0, 1):
                xx, yy = np.clip(x[order] + dx, 0, size - 1), np.clip(y[order] + dy, 0, size - 1)
                near = z[order] >= depth[yy, xx]                # depth test against earlier passes
                img[yy[near], xx[near]] = c[order][near]; depth[yy[near], xx[near]] = z[order][near]
        out.paste(Image.fromarray(img), (i * size, HEADER)); dr.text((i * size + 6, 3), name, fill=(220, 220, 220))
        for k in range(1, 10):
            t = round(k / 10 * (size - 1)); L = 8 if k == 5 else 4
            dr.line([(i * size + t, HEADER), (i * size + t, HEADER + L)], fill=(150, 150, 150))
            dr.line([(i * size, HEADER + t), (i * size + L, HEADER + t)], fill=(150, 150, 150))
    return out

def preview(model_path, area, out_prefix, max_res=1024):
    """Tint the brushed area of a textured model red, as the job would select it. Returns stats; writes
    <out_prefix>.glb (the model with the tinted texture) and <out_prefix>_mask.png (the UV mask)."""
    import trimesh
    from PIL import Image
    m = trimesh.load(model_path, force="mesh", process=False)
    mat = getattr(m.visual, "material", None)
    tex = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
    uv = getattr(m.visual, "uv", None)
    if tex is None or uv is None: raise ValueError("the model has no UVs and colour texture")
    tex = tex.convert("RGB"); TW, TH = tex.size
    sc = min(1.0, max_res / max(TW, TH)); W, H = max(1, round(TW * sc)), max(1, round(TH * sc))
    pts = map_points(area, m.bounds)
    pos = texel_positions(np.asarray(m.vertices, float), np.asarray(m.faces), np.asarray(uv, float), W, H)
    cov = ~np.isnan(pos[..., 0])
    w = sphere_weights(pos, pts) if len(pts) else cov.astype(float)
    sel, full = int((w > 0.5).sum()), int(cov.sum())
    mask = Image.fromarray((w * 255).astype(np.uint8))
    mask.save(out_prefix + "_mask.png")
    wt = np.asarray(mask.resize((TW, TH), Image.BILINEAR), np.float32)[..., None] / 255
    t = np.asarray(tex, np.float32)
    tinted = t * (1 - 0.7 * wt) + np.array([255, 40, 90], np.float32) * 0.7 * wt
    tinted = Image.fromarray(tinted.clip(0, 255).astype(np.uint8))
    m.visual.material.baseColorTexture = tinted
    m.export(out_prefix + ".glb")
    # nothing brushed: the views show the model as it is (all red would hide what there is to pick)
    render_views(pos, np.asarray((tinted if len(pts) else tex).resize((W, H))), m.bounds).save(out_prefix + "_views.png")
    scale = 1 / (sc * sc)
    return {"points": len(pts), "bounds": np.round(m.bounds, 4).tolist(), "texels": round(sel * scale), "surface_texels": round(full * scale),
            "fraction": sel / full if full else 0.0, "too_small": bool(len(pts)) and sel * scale < MIN_TEXELS}

if __name__ == "__main__":
    print(json.dumps(preview(sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3])))
