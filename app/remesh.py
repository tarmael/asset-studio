"""Clean topology: the model again as an even grid of quads that follows its shape, with the look of the old one baked on.

  python remesh.py model.glb OUT.glb --quads 10000 [--size 2048]

  OUT.glb             the new mesh, with a new unwrap and the colour, normal and metal/roughness maps carried over
  OUT_bare.glb        the same mesh without a texture, for texturing it again
  OUT_bare_high.glb   the old shape, for the normal map of that

Generated and decimated models are triangles in every direction, which crease when a character bends and are hard to edit.
Instant Meshes (Jakob et al. 2015, BSD licence) lays the quads; CPU only. A .glb can only hold triangles, so each quad is
two in a row and fbx.py joins them again. It follows the shape, not the anatomy: no loops placed round joints by hand.
"""
import argparse, json, os, shutil, sys, tempfile, time
import numpy as np, trimesh
from PIL import Image
from finish3d import load_mesh, progress, rasterize_uv, vertex_tangents, dilate
from package3d import is_rigged

def refuse(why): print(why, flush=True); sys.exit(3)            # (3: the studio doesn't try again, it won't help)

def weld(m):
    """(points, faces) with the vertices that were split for the texture joined again."""
    v = np.asarray(m.vertices, float); _, first, inv = np.unique(np.round(v / max(m.scale, 1e-9), 6), axis=0, return_index=True, return_inverse=True)
    f = inv.reshape(-1)[np.asarray(m.faces)]; return v[first], f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]

def split_quads(q): return np.stack([q[:, [0, 1, 2]], q[:, [0, 2, 3]]], 1).reshape(-1, 3)

def close(v, q, most=60):
    """Small holes filled with quads round a new middle point. Edges of the hole run against the faces next to them."""
    e = np.concatenate([q[:, [k, (k + 1) % 4]] for k in range(4)]); key = lambda x: x[:, 0] * len(v) + x[:, 1]
    open_ = e[~np.isin(key(e), key(e[:, ::-1]))]; nxt = {}
    for a, b in open_: nxt.setdefault(int(b), []).append(int(a))
    pts, more, left = [], [], 0
    while nxt:
        s = next(iter(nxt)); loop, at = [s], s
        while True:
            to = nxt[at].pop()
            if not nxt[at]: del nxt[at]
            if to == s or to not in nxt: break
            loop.append(to); at = to
        if to != s or len(loop) < 4 or len(loop) % 2 or len(loop) > most: left += 1; continue
        if len(loop) == 4: more.append(loop); continue
        c = len(v) + len(pts); pts.append(v[loop].mean(0)); more += [x for i in range(0, len(loop), 2) if len(set(x := [c, loop[i], loop[i + 1], loop[(i + 2) % len(loop)]])) == 4]
    return (np.concatenate([v, pts]) if pts else v), (np.concatenate([q, np.array(more, int)]) if more else q), left

TRIES = [dict(extrinsic=x, crease_angle=c) for x in (True, False) for c in (-1, 20, 40)]      # which suits a model can't be told beforehand

def lay(m, quads):
    """(points, quads, openings left) of the new mesh: the best of a few tries, a second or so each."""
    try: import pyinstantmeshes
    except ImportError: refuse("clean topology needs a part this install doesn't have yet (pyinstantmeshes): rebuild the image, or run the installer again")
    from scipy.spatial import cKDTree
    v, f = weld(m); c, s = v.mean(0), max(np.ptp(v, 0).max(), 1e-9); best = None
    if len(f) < 4: refuse("there is no surface to work with")
    old = trimesh.Trimesh(v, f, process=False); probe = trimesh.sample.sample_surface(old, 40000, seed=2)[0]; was_open = count_open(f)
    with tempfile.TemporaryDirectory() as d:                     # (its numpy interface loses which triangles were a quad; its files don't)
        a, b = os.path.join(d, "in.obj"), os.path.join(d, "out.obj")
        with open(a, "w") as o: np.savetxt(o, (v - c) / s, "v %.7f %.7f %.7f"); np.savetxt(o, f + 1, "f %d %d %d")
        for how in TRIES:
            if os.path.exists(b): os.remove(b)
            pyinstantmeshes.remesh_file(a, b, target_vertex_count=max(50, quads // 4), pure_quad=True, deterministic=True, **how)
            got = tidy(b)
            if got is None: continue
            V, Q, left = got; V = settle(V * s + c, Q, old); t = trimesh.Trimesh(V, split_quads(Q), process=False)
            d_ = cKDTree(trimesh.sample.sample_surface(t, 200000, seed=1)[0]).query(probe, workers=-1)[0] / s
            score = float(np.quantile(d_, 0.95) + np.quantile(d_, 0.99)) + 0.0005 * max(0, count_open(Q) - was_open); print(f"try {how}: {len(Q)} quads, score {score:.4f}", flush=True)
            if best is None or score < best[0]: best = (score, V, Q, left)
    if best is None: refuse("no quads came out: the model may be too thin or too broken for this")
    return best[1:]

def count_open(f):
    """How many edges have no face on the other side."""
    k = f.shape[1]; e = np.concatenate([f[:, [i, (i + 1) % k]] for i in range(k)]).astype(np.int64); n = e.max() + 1; return int((~np.isin(e[:, 0] * n + e[:, 1], e[:, 1] * n + e[:, 0])).sum())

def tidy(path):
    """(points, quads, openings left) from the file, with small holes closed and crumbs gone; None when there is nothing in it."""
    if not os.path.exists(path): return None
    V, Q = [], []
    with open(path) as o:
        for l in o:
            if l.startswith("v "): V.append([float(x) for x in l.split()[1:4]])
            elif l.startswith("f "): Q.append([int(x.split("/")[0]) - 1 for x in l.split()[1:]])
    Q = np.array([x for x in Q if len(x) == 4 and len(set(x)) == 4], int).reshape(-1, 4)
    if len(Q) < 6: return None
    V, Q, left = close(np.array(V), Q)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    i = np.r_[Q[:, 0], Q[:, 1], Q[:, 2]]; j = np.r_[Q[:, 1], Q[:, 2], Q[:, 3]]; _, part = connected_components(coo_matrix((np.ones(len(i)), (i, j)), (len(V), len(V))), False)
    n = np.bincount(part[Q[:, 0]], minlength=part.max() + 1); Q = Q[n[part[Q[:, 0]]] >= 6]
    if len(Q) < 6: return None
    used, Q = np.unique(Q, return_inverse=True); return V[used], Q.reshape(-1, 4), left

def settle(v, q, old, rounds=8):
    """Puts the new points on the old surface. Pure quads come from a grid four times as coarse, with every cell cut in four, so
    three points in four lie on straight lines between the others. Each round evens them out along the surface, then puts them back."""
    from scipy.sparse import coo_matrix
    from scipy.spatial import cKDTree
    pts, fi = trimesh.sample.sample_surface(old, 600000, seed=1); on = old.face_normals[fi]; tree = cKDTree(pts); f = split_quads(q)
    i = np.r_[q[:, 0], q[:, 1], q[:, 2], q[:, 3]]; j = np.r_[q[:, 1], q[:, 2], q[:, 3], q[:, 0]]; A = coo_matrix((np.ones(2 * len(i)), (np.r_[i, j], np.r_[j, i])), (len(v), len(v))).tocsr(); A.data[:] = 1
    deg = np.maximum(np.asarray(A.sum(1)).ravel(), 1)[:, None]; edge = np.linalg.norm(v[i] - v[j], axis=1); reach = 1.5 * np.asarray(coo_matrix((np.r_[edge, edge], (np.r_[i, j], np.r_[j, i])), A.shape).sum(1)).ravel() / np.maximum(np.bincount(np.r_[i, j], minlength=len(v)), 1)
    start = v.copy()
    for k in range(rounds):
        n = np.asarray(trimesh.Trimesh(v, f, process=False).vertex_normals); d = A @ v / deg - v; d -= n * (d * n).sum(1, keepdims=True); w = v + 0.4 * d * (k < rounds - 1)
        far, at = tree.query(w, k=12, workers=-1); far = far + np.where((on[at] * n[:, None]).sum(2) < 0.3, 1e6, 0); b = far.argmin(1); r = np.arange(len(v)); hit = at[r, b]
        ok = (far[r, b] < 1e5) & (np.linalg.norm(pts[hit] - start, axis=1) < reach); c = pts[hit]; c = w - on[hit] * ((w - c) * on[hit]).sum(1, keepdims=True); v = np.where(ok[:, None], c, v)
    return v

def unwrap(v, q, size):
    """A mesh with UVs; the triangles stay in order, two to a quad. xatlas cuts between triangles, also across a quad: so its
    islands are taken as a first idea, every quad goes to one of them whole, and each is then unwrapped by itself."""
    import xatlas
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    f = split_quads(q); n = np.asarray(trimesh.Trimesh(v, f, process=False).vertex_normals); po = xatlas.PackOptions(); po.resolution, po.padding, po.bilinear, po.blockAlign = size, 4, True, True
    def islands(faces, count):
        i, j = np.r_[faces[:, 0], faces[:, 1]], np.r_[faces[:, 1], faces[:, 2]]; return connected_components(coo_matrix((np.ones(len(i)), (i, j)), (count, count)), False)[1][faces[:, 0]]
    whole = lambda idx: (idx[0::2, 0] == idx[1::2, 0]) & (idx[0::2, 2] == idx[1::2, 1])
    first = xatlas.Atlas(); first.add_mesh(v.astype(np.float32), f.astype(np.uint32), n.astype(np.float32)); first.generate(xatlas.ChartOptions(), xatlas.PackOptions()); vm, idx, _ = first[0]
    lab = islands(idx.astype(int), len(vm)).reshape(-1, 2); e = np.concatenate([q[:, [k, (k + 1) % 4]] for k in range(4)]); own = np.tile(np.arange(len(q)), 4)
    o = np.lexsort(np.sort(e, 1).T); se, so = np.sort(e, 1)[o], own[o]; twin = np.nonzero((se[1:] == se[:-1]).all(1))[0]; near = [[] for _ in q]
    for i in twin: near[so[i]].append(so[i + 1]); near[so[i + 1]].append(so[i])
    pick = lab[:, 0].copy()
    for k in np.nonzero(lab[:, 0] != lab[:, 1])[0]:                  # a quad that was cut goes where most of its neighbours are
        votes = [x for m in near[k] for x in lab[m]]; pick[k] = max(lab[k], key=votes.count)
    i, j = so[twin], so[twin + 1]; same = pick[i] == pick[j]; _, pick = connected_components(coo_matrix((np.ones(same.sum()), (i[same], j[same])), (len(q), len(q))), False)
    at = xatlas.Atlas(); co = xatlas.ChartOptions(); co.max_cost = 1000.0; groups = [np.nonzero(pick == g)[0] for g in range(pick.max() + 1)]; came = []
    for g in groups: u, x = np.unique(q[g], return_inverse=True); came.append(u); at.add_mesh(v[u].astype(np.float32), split_quads(x.reshape(-1, 4)).astype(np.uint32), n[u].astype(np.float32))
    at.generate(co, po); V, UV, F, off = [], [], np.zeros((len(f), 3), int), 0
    for m, g in enumerate(groups): vm, idx, uv = at[m]; F[np.c_[2 * g, 2 * g + 1].reshape(-1)] = idx.astype(int) + off; V.append(came[m][vm]); UV.append(uv); off += len(vm)
    V = np.concatenate(V); print(f"UV unwrap: {at.chart_count} islands, {whole(F).mean():.1%} of the quads whole", flush=True)
    return trimesh.Trimesh(v[V], F, vertex_normals=n[V], process=False, visual=trimesh.visual.TextureVisuals(uv=np.concatenate(UV)))

def look_up(im, uv):
    """Colours (n, channels) at UVs, blended between pixels."""
    a = np.asarray(im, np.float32); a = a[..., None] if a.ndim == 2 else a; h, w = a.shape[:2]; x, y = uv[:, 0] * w - 0.5, (1 - uv[:, 1]) * h - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int); fx, fy = (x - x0)[:, None], (y - y0)[:, None]; g = lambda i, j: a[j % h, i % w]
    return (g(x0, y0) * (1 - fx) + g(x0 + 1, y0) * fx) * (1 - fy) + (g(x0, y0 + 1) * (1 - fx) + g(x0 + 1, y0 + 1) * fx) * fy

def nearest(old, P, N, n=1500000):
    """For each point: the face of the old model it lies on, and where on it. Faces looking the other way (the far side of
    something thin) only count when there is nothing else."""
    from scipy.spatial import cKDTree
    pts, fi = trimesh.sample.sample_surface(old, n, seed=1); fn = old.face_normals; d, i = cKDTree(pts).query(P, k=6, workers=-1)
    d = d + 1e3 * old.scale * ((fn[fi[i]] * N[:, None]).sum(2) < 0); face = fi[i[np.arange(len(P)), d.argmin(1)]]
    t = old.vertices[old.faces[face]]; b = trimesh.triangles.points_to_barycentric(t, P); b = np.clip(np.nan_to_num(b, nan=1 / 3), 0, None); return face, b / np.maximum(b.sum(1, keepdims=True), 1e-9)

def bake(new, old, size):
    """The old model's maps on the new unwrap."""
    mat, uv0 = getattr(old.visual, "material", None), getattr(old.visual, "uv", None)
    pic = lambda *names: next((x for n in names if (x := getattr(mat, n, None)) is not None), None); base, rough, bump = pic("baseColorTexture", "image"), pic("metallicRoughnessTexture"), pic("normalTexture")
    corner = np.asarray(old.visual.vertex_colors, np.float64)[:, :3] if old.visual.kind == "vertex" else None
    if uv0 is None: base = rough = bump = None
    v, f, uv = np.asarray(new.vertices, float), new.faces, np.asarray(new.visual.uv, float); n = np.asarray(new.vertex_normals, float)
    fid, bary = rasterize_uv(f, uv, size); on = fid >= 0; c = f[fid[on]]; w = bary[on].astype(float)[..., None]; unit = lambda x: x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-12)
    P, Nn = (v[c] * w).sum(1), unit((n[c] * w).sum(1)); face, b = nearest(old, P, Nn); oc = old.faces[face]; mix = lambda x: (np.asarray(x, float)[oc] * b[..., None]).sum(1)
    def paint(x, empty):
        a = np.zeros((size, size, x.shape[1]), np.float32); a[on] = x; a = dilate(a, on, 12); far = ~dilate(on[..., None].astype(np.float32), on, 12)[..., 0].astype(bool); a[far] = empty
        return Image.fromarray(np.clip(a + 0.5, 0, 255).astype(np.uint8))
    out = {}; at = mix(uv0) if uv0 is not None else None; f0 = getattr(mat, "baseColorFactor", None)
    if base is not None:
        x = look_up(base.convert("RGB"), at); x = x * (np.asarray(f0[:3], float) / (255 if np.asarray(f0).dtype.kind in "iu" else 1)) if f0 is not None else x; out["baseColorTexture"] = paint(x, x.mean(0))
    elif corner is not None: x = mix(corner); out["baseColorTexture"] = paint(x, x.mean(0))
    if rough is not None: x = look_up(rough.convert("RGB"), at); out["metallicRoughnessTexture"] = paint(x, x.mean(0))
    # the old surface's direction, with its own normal map, seen from the new surface
    n0 = np.asarray(old.vertex_normals, float); D = unit(mix(n0))
    if bump is not None:
        T, s = vertex_tangents(np.asarray(old.vertices, float), old.faces, np.asarray(uv0, float), n0); t = unit(mix(T) - D * (mix(T) * D).sum(1, keepdims=True)); B = np.cross(D, t) * s[oc[:, 0]]
        x = look_up(bump.convert("RGB"), at) / 127.5 - 1; D = unit(t * x[:, :1] + B * x[:, 1:2] + D * x[:, 2:3])
    D = np.where((D * Nn).sum(1, keepdims=True) < 0.05, Nn, D)
    T, s = vertex_tangents(v, f, uv, n); t = (T[c] * w).sum(1); t = unit(t - Nn * (t * Nn).sum(1, keepdims=True)); B = np.cross(Nn, t) * s[c[:, 0]]
    out["normalTexture"] = paint((np.stack([(D * t).sum(1), (D * B).sum(1), (D * Nn).sum(1)], 1) * 0.5 + 0.5) * 255, (128, 128, 255))
    return out, (base is not None or corner is not None)

def main(a):
    t0 = time.time()
    if is_rigged(a.model): refuse("this model has bones: clean up the one it was made from, then add bones to that")
    m = load_mesh(a.model); progress("laying quads"); v, q, left = lay(m, a.quads); mat = getattr(m.visual, "material", None); flat = split_quads(q)
    stem = os.path.splitext(a.out)[0]; trimesh.Trimesh(v, flat, process=False).export(stem + "_bare.glb"); trimesh.Trimesh(m.vertices, m.faces, process=False).export(stem + "_bare_high.glb")
    base = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None); textured = m.visual.kind == "vertex" or base is not None and getattr(m.visual, "uv", None) is not None
    if textured:
        size = a.size or min(4096, max(1024, base.size[0] if base is not None else 2048)); progress("unwrapping"); new = unwrap(v, q, size); progress("carrying the texture over"); got, _ = bake(new, m, size)
        # (in glTF a factor that is left out counts as 1; an .obj or vertex colours have none)
        spec = hasattr(mat, "metallicFactor"); k = lambda n, d: d if getattr(mat, n, None) is None else float(getattr(mat, n))
        new.visual.material = trimesh.visual.material.PBRMaterial(**got, metallicFactor=k("metallicFactor", 1.0 if spec else 0.0), roughnessFactor=k("roughnessFactor", 1.0 if spec else 0.8), doubleSided=bool(getattr(mat, "doubleSided", False)))
        new.export(a.out)
    else: shutil.copyfile(stem + "_bare.glb", a.out)
    from scipy.spatial import cKDTree
    H = np.ptp(m.bounds, 0).max(); d = cKDTree(trimesh.sample.sample_surface(trimesh.Trimesh(v, flat, process=False), 200000, seed=1)[0]).query(np.asarray(m.vertices))[0] / H; val = np.bincount(q.reshape(-1), minlength=len(v))
    info = {"quads": len(q), "from_faces": len(m.faces), "regular_percent": round(100 * float((val == 4).mean())), "off_percent": round(100 * float(np.quantile(d, 0.95)), 2), "notes": []}
    if left: info["notes"].append(f"{left} opening{'s' if left > 1 else ''} left as they are")
    if np.quantile(d, 0.99) > 0.015: info["notes"].append("thin or small parts lost some shape: compare it with the original, and try more quads")
    print("REMESH " + json.dumps(info)); print(f"{len(m.faces)} triangles -> {len(q)} quads ({time.time() - t0:.0f}s)", flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("model"); ap.add_argument("out"); ap.add_argument("--quads", type=int, default=10000); ap.add_argument("--size", type=int, default=0)
    main(ap.parse_args())
