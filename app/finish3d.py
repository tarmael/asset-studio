"""Game-ready finishing for generated models.

  reduce : python finish3d.py reduce model.glb --faces 20000
           keeps the full-detail mesh as model_high.glb and writes a reduced mesh to model.glb
  final  : python finish3d.py final in.glb out.glb [--high model_high.glb] [--height 1.2] [--match picture.png]
           bakes a tangent-space normal map from the high-detail mesh (textured models only),
           adds a roughness map, puts the origin at the feet (centre of the base), and scales
           the model to --height metres. --match: gives the texture the picture's range of colours and darks.
           Front stays +Z, up stays +Y (glTF convention).

Runs on the CPU (numpy + scipy), so it works the same on every GPU vendor.
"""
import argparse, json, os, sys, time
import numpy as np
import trimesh
from PIL import Image, ImageFilter


def progress(stage, **kw):
    print("@@" + json.dumps({"stage": stage, **kw}), flush=True)


def load_mesh(path):
    s = trimesh.load(path)
    if isinstance(s, trimesh.Scene):
        geoms = list(s.dump()) if hasattr(s, "dump") else [s.to_geometry()]
        if len(geoms) == 1:
            return geoms[0]
        return trimesh.util.concatenate(geoms)
    return s


# ---------------------------------------------------------------- reduce
def reduce(path, faces):
    import pymeshlab
    high = os.path.splitext(path)[0] + "_high.glb"
    if not os.path.exists(path) and os.path.exists(high): os.replace(high, path)      # an earlier try was cut off here
    m = load_mesh(path)
    if len(m.faces) <= faces:
        print(f"{len(m.faces)} faces, already at or under {faces}: left as is")
        return
    os.replace(path, high)
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=m.vertices.astype(np.float64), face_matrix=m.faces.astype(np.int32)))
    ms.meshing_merge_close_vertices()
    ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(faces), preservenormal=True, preservetopology=True,
                                                 qualitythr=0.5, optimalplacement=True)
    r = ms.current_mesh()
    out = trimesh.Trimesh(r.vertex_matrix(), r.face_matrix(), process=True)
    out.export(path)
    print(f"reduced {len(m.faces)} -> {len(out.faces)} faces (full detail kept in {os.path.basename(high)})")


# ---------------------------------------------------------------- normal bake
def vertex_tangents(v, f, uv, n):
    """Per-vertex tangent frame from UVs (u -> tangent, v up -> bitangent), Gram-Schmidt against n."""
    p0, p1, p2 = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    t0, t1, t2 = uv[f[:, 0]], uv[f[:, 1]], uv[f[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = t1 - t0, t2 - t0
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(det) > 1e-12, 1.0 / np.where(det == 0, 1, det), 0.0)[:, None]
    tf = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * r
    bf = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * r
    T = np.zeros_like(v); B = np.zeros_like(v)
    for k in range(3):
        np.add.at(T, f[:, k], tf); np.add.at(B, f[:, k], bf)
    T = T - n * (T * n).sum(1, keepdims=True)
    T /= np.linalg.norm(T, axis=1, keepdims=True) + 1e-12
    w = np.sign((np.cross(n, T) * B).sum(1, keepdims=True)); w[w == 0] = 1
    return T, w


def rasterize_uv(f, uv, size):
    """For every texel: which face covers it and its barycentric weights (-1 where uncovered)."""
    H = W = size
    fid = np.full((H, W), -1, np.int32)
    bary = np.zeros((H, W, 3), np.float32)
    px = np.stack([uv[:, 0] * W - 0.5, (1.0 - uv[:, 1]) * H - 0.5], 1)
    tri = px[f]
    lo = np.floor(tri.min(1)).astype(int); hi = np.ceil(tri.max(1)).astype(int)
    lo = np.clip(lo, 0, [W - 1, H - 1]); hi = np.clip(hi, 0, [W - 1, H - 1])
    for i in range(len(f)):
        x0, y0 = lo[i]; x1, y1 = hi[i]
        a, b, c = tri[i]
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-12: continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        l0 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / den
        l1 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / den
        l2 = 1 - l0 - l1
        inside = (l0 >= -1e-4) & (l1 >= -1e-4) & (l2 >= -1e-4)
        if not inside.any(): continue
        yy, xx = ys[inside], xs[inside]
        fid[yy, xx] = i
        bary[yy, xx] = np.stack([l0[inside], l1[inside], l2[inside]], 1)
    return fid, bary


def dilate(img, mask, steps=8):
    """Grow covered texels into the gutter so mip-maps and filtering don't pull in black seams."""
    img = img.copy(); m = mask.copy()
    for _ in range(steps):
        acc = np.zeros_like(img); cnt = np.zeros(m.shape, np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            sm = np.roll(m, (dy, dx), (0, 1)); si = np.roll(img, (dy, dx), (0, 1))
            acc += si * sm[..., None]; cnt += sm
        grow = (~m) & (cnt > 0)
        img[grow] = acc[grow] / cnt[grow][:, None]
        m = m | grow
    return img


def bake_normals(low, high, size):
    from scipy.spatial import cKDTree
    v, f = low.vertices.astype(np.float64), low.faces
    uv = np.asarray(low.visual.uv, np.float64)
    n = low.vertex_normals.astype(np.float64)
    T, w = vertex_tangents(v, f, uv, n)
    fid, bary = rasterize_uv(f, uv, size)
    cov = fid >= 0
    fi, bc = fid[cov], bary[cov].astype(np.float64)
    corner = f[fi]
    P = (v[corner] * bc[..., None]).sum(1)
    N = (n[corner] * bc[..., None]).sum(1); N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
    Tt = (T[corner] * bc[..., None]).sum(1)
    Tt -= N * (Tt * N).sum(1, keepdims=True); Tt /= np.linalg.norm(Tt, axis=1, keepdims=True) + 1e-12
    Bt = np.cross(N, Tt) * w[corner[:, 0]]
    # high-detail normal at each texel: inverse-distance mix of the nearest high-mesh vertex normals
    tree = cKDTree(high.vertices)
    d, idx = tree.query(P, k=4, workers=-1)
    wt = 1.0 / (d + 1e-6); wt /= wt.sum(1, keepdims=True)
    Nh = (high.vertex_normals[idx] * wt[..., None]).sum(1)
    Nh /= np.linalg.norm(Nh, axis=1, keepdims=True) + 1e-12
    flip = (Nh * N).sum(1) < 0                       # nearest point on the wrong side of a thin part
    Nh[flip] = N[flip]
    ts = np.stack([(Nh * Tt).sum(1), (Nh * Bt).sum(1), (Nh * N).sum(1)], 1)
    ts /= np.linalg.norm(ts, axis=1, keepdims=True) + 1e-12
    img = np.zeros((size, size, 3), np.float32); img[..., 2] = 1.0
    img[cov] = ts.astype(np.float32)
    img = dilate(img, cov)
    img[~cov] = (0, 0, 1)
    return Image.fromarray(np.clip((img * 0.5 + 0.5) * 255 + 0.5, 0, 255).astype(np.uint8)), cov.mean()


def roughness_map(base, base_rough, variation):
    """glTF metallicRoughness texture: G = roughness, B = metallic (0). Darker, busier areas read rougher."""
    lum = np.asarray(base.convert("L"), np.float32) / 255.0
    detail = np.abs(lum - np.asarray(base.convert("L").filter(ImageFilter.GaussianBlur(6)), np.float32) / 255.0)
    r = base_rough + variation * ((0.5 - lum) * 0.6 + detail * 2.0)
    r = np.clip(r, 0.25, 1.0)
    out = np.zeros(lum.shape + (3,), np.uint8)
    out[..., 0] = 255
    out[..., 1] = (r * 255 + 0.5).astype(np.uint8)
    return Image.fromarray(out)


def match_picture(m, base, picture):
    """Texture models that paint everything themselves take a dark design for shadow and lighten it. Gives the texture the
    picture's range of colours and darks (the same way a redrawn picture gets them back), measured on the model's surface."""
    import rip
    img = rip.load(picture); solid = np.asarray(img)[..., 3] > 230
    if not rip.is_cut(img): solid = rip.subject(img) > 0.9
    if solid.sum() < 200: return base, False
    px = np.asarray(base, np.float64); H, W = px.shape[:2]
    pts, fi = trimesh.sample.sample_surface(m, 60000, seed=0)[:2]
    uv = (m.visual.uv[m.faces[fi]] * trimesh.triangles.points_to_barycentric(m.triangles[fi], pts)[..., None]).sum(1)
    on = px[((1 - uv[:, 1]) * H).astype(int).clip(0, H - 1), (uv[:, 0] * W).astype(int).clip(0, W - 1)]
    out = rip.recolour(rip.to_lab(np.asarray(img)[..., :3][solid]), rip.to_lab(on), rip.to_lab(px.reshape(-1, 3)))
    return Image.fromarray(rip.from_lab(out).clip(0, 255).round().astype(np.uint8).reshape(px.shape)), True


# ---------------------------------------------------------------- placement
def place(m, height):
    """Origin at the centre of the base, optional uniform scale to `height` metres."""
    lo, hi = m.bounds
    s = height / (hi[1] - lo[1]) if height else 1.0
    M = np.eye(4)
    M[:3, :3] *= s
    M[:3, 3] = -np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]) * s
    m.apply_transform(M)
    return s


def final(src, dst, high_path, height, normal_size, base_rough, variation, least_rough=0.0, match=None):
    t0 = time.time()
    m = load_mesh(src)
    mat = getattr(m.visual, "material", None)
    textured = getattr(m.visual, "uv", None) is not None and mat is not None
    notes = []
    if textured:
        base = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
        if base is not None:
            base = base.convert("RGB")
            if match:
                progress("matching colours to your picture")
                base, done = match_picture(m, base, match)
                notes.append("colours matched to your picture" if done else "colours not matched: nothing found in the picture")
            nm = None
            if high_path and os.path.exists(high_path):
                progress("baking normals")
                high = load_mesh(high_path)
                if len(high.faces) > len(m.faces) * 1.5:
                    nm, cover = bake_normals(m, high, normal_size or base.size[0])
                    notes.append(f"normal map {nm.size[0]}px from {len(high.faces)} faces ({cover:.0%} of the atlas)")
            rough = getattr(mat, "metallicRoughnessTexture", None)
            if rough is not None:       # the texture model painted its own (Paint 2.1): keep it
                r = np.asarray(rough.convert("RGB")).copy(); r[..., 1] = np.maximum(r[..., 1], round(least_rough * 255))
                rough = Image.fromarray(r); notes.append("metal/roughness map from the texture model" + (f", roughness at least {least_rough}" if least_rough else ""))
            else:
                rough = roughness_map(base, base_rough, variation)
                notes.append(f"roughness map (base {base_rough})")
            m.visual.material = trimesh.visual.material.PBRMaterial(
                baseColorTexture=base, normalTexture=nm, metallicRoughnessTexture=rough,
                metallicFactor=1.0, roughnessFactor=1.0, doubleSided=False)
    s = place(m, height)
    notes.append(f"origin at the feet, height {m.bounds[1][1]:.3f}" + (f" m (scaled x{s:.3f})" if height else " units"))
    m.export(dst)
    print(f"finished {os.path.basename(dst)}: {len(m.faces)} faces; " + "; ".join(notes) + f" ({time.time()-t0:.0f}s)", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reduce"); r.add_argument("mesh"); r.add_argument("--faces", type=int, required=True)
    f = sub.add_parser("final"); f.add_argument("src"); f.add_argument("dst")
    f.add_argument("--high"); f.add_argument("--height", type=float)
    f.add_argument("--normal-size", type=int, default=0)
    f.add_argument("--roughness", type=float, default=0.8)
    f.add_argument("--roughness-variation", type=float, default=0.3)
    f.add_argument("--least-roughness", type=float, default=0.0)
    f.add_argument("--match")
    a = ap.parse_args()
    if a.cmd == "reduce":
        progress("reducing"); reduce(a.mesh, a.faces)
    else:
        progress("finishing"); final(a.src, a.dst, a.high, a.height, a.normal_size, a.roughness, a.roughness_variation, a.least_roughness, a.match)
