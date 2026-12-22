"""Makes the files a game engine wants from one finished model.

  python package3d.py model.glb OUTDIR --name SM_Chest [--lods 2] [--hulls 1] [--fbx] [--textures] [--thumb out.png]

  SM_Chest.glb              the model as it is (with bones and animation, if it has them)
  SM_Chest_LOD1.glb, ...    half the faces each time, with the same textures
  UCX_SM_Chest.glb          collision: 1 to 16 convex shapes of at most 64 corners, UCX_SM_Chest_00, _01...
  SM_Chest.fbx              all of the above in one file, textures included (static models only)
  T_Chest_BaseColor.png     with --textures: the maps as files (_BaseColor, _Normal, _MetallicRoughness)

Runs on the CPU. Prints one line of JSON with what it made, for the pack's manifest.
"""
import argparse, io, json, os, shutil, struct, sys, tempfile
import numpy as np, trimesh
from finish3d import load_mesh, progress

def is_rigged(path):
    try:
        with open(path, "rb") as f: f.seek(12); n, _ = struct.unpack("<II", f.read(8)); return bool(json.loads(f.read(n)).get("skins"))
    except (OSError, ValueError, struct.error): return False

def simplify(m, faces):
    """The mesh with fewer faces and its UVs kept: seams stay where they are, so the same textures fit."""
    import pymeshlab
    v, f, uv = np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int32), getattr(m.visual, "uv", None)
    # corners split for the UVs are one point again, with a UV per corner of each face
    _, first, inv = np.unique(np.round(v / max(m.scale, 1e-9), 6), axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1); g = inv[f]; keep = (g[:, 0] != g[:, 1]) & (g[:, 1] != g[:, 2]) & (g[:, 0] != g[:, 2]); g, f = g[keep].astype(np.int32), f[keep]
    ms = pymeshlab.MeshSet(verbose=False); opts = dict(targetfacenum=int(faces), preservenormal=True, preserveboundary=True, optimalplacement=True)
    if uv is None:
        ms.add_mesh(pymeshlab.Mesh(v[first], g)); ms.meshing_decimation_quadric_edge_collapse(qualitythr=0.4, **opts)
        r = ms.current_mesh(); return trimesh.Trimesh(r.vertex_matrix(), r.face_matrix(), process=False)
    with tempfile.TemporaryDirectory() as d:              # the filter needs faces that belong to a texture: only a file can say so
        from PIL import Image
        Image.new("RGB", (8, 8)).save(os.path.join(d, "t.png")); obj = os.path.join(d, "m.obj")
        with open(os.path.join(d, "m.mtl"), "w") as o: o.write("newmtl t\nmap_Kd t.png\n")
        with open(obj, "w") as o:
            o.write("mtllib m.mtl\n"); np.savetxt(o, v[first], "v %.9g %.9g %.9g"); np.savetxt(o, np.asarray(uv, np.float64), "vt %.9g %.9g")
            o.write("usemtl t\n"); np.savetxt(o, np.stack([g, f], 2).reshape(-1, 6) + 1, "f %d/%d %d/%d %d/%d")
        ms.load_new_mesh(obj)
    ms.meshing_decimation_quadric_edge_collapse_with_texture(qualitythr=0.4, extratcoordw=1.0, **opts)
    r = ms.current_mesh(); rf = r.face_matrix(); corner = np.concatenate([rf.reshape(-1, 1).astype(np.float64), np.round(r.wedge_tex_coord_matrix(), 6)], 1)
    u, back = np.unique(corner, axis=0, return_inverse=True); at = u[:, 0].astype(int)
    smooth = trimesh.Trimesh(r.vertex_matrix(), rf, process=False).vertex_normals           # across the seams, not per side
    return trimesh.Trimesh(r.vertex_matrix()[at], back.reshape(-1, 3), vertex_normals=smooth[at], process=False,
                           visual=trimesh.visual.TextureVisuals(uv=u[:, 1:], material=m.visual.material))

def hull(points, corners=64):
    """A convex shape round the points with at most `corners` corners: the points furthest out in evenly spread directions."""
    h = trimesh.convex.convex_hull(points); n = corners
    if len(h.vertices) <= corners: return h
    i = np.arange(n) + 0.5; phi, th = np.arccos(1 - 2 * i / n), np.pi * (1 + 5 ** 0.5) * i
    dirs = np.stack([np.cos(th) * np.sin(phi), np.cos(phi), np.sin(th) * np.sin(phi)], 1)
    return trimesh.convex.convex_hull(h.vertices[np.unique((h.vertices @ dirs.T).argmax(0))])

def hulls(m, most):
    """Up to `most` convex shapes that fit closer than one: cuts the part where a cut saves the most empty space."""
    pts = np.concatenate([np.asarray(m.vertices), trimesh.sample.sample_surface(m, 20000, seed=1)[0]])
    vol = lambda p: trimesh.convex.convex_hull(p).volume if len(p) > 8 and np.ptp(p, 0).min() > 1e-9 else 0.0
    def cut(p):
        """(saved volume, side a, side b) of the best cut."""
        lo, hi, whole, best = p.min(0), p.max(0), vol(p), (0, None, None)
        for ax in range(3):
            for t in (0.2, 0.35, 0.5, 0.65, 0.8):
                x = lo[ax] + t * (hi[ax] - lo[ax]); band = 0.01 * (hi[ax] - lo[ax])             # the sides overlap a little: no gap
                a, b = p[p[:, ax] <= x + band], p[p[:, ax] >= x - band]
                if min(len(a), len(b)) < 30: continue
                if (won := whole - vol(a) - vol(b)) > best[0]: best = (won, a, b)
        return best
    parts = [(pts, cut(pts) if most > 1 else (0, None, None))]; total = vol(pts)
    while len(parts) < most:
        k = max(range(len(parts)), key=lambda i: parts[i][1][0]); won, a, b = parts[k][1]
        if won < 0.02 * total: break                       # nothing worth cutting any more
        parts[k:k + 1] = [(a, cut(a)), (b, cut(b))]
    return [hull(p) for p, _ in parts]

def maps(m):
    mat = getattr(m.visual, "material", None)
    got = {"BaseColor": getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None), "Normal": getattr(mat, "normalTexture", None),
           "MetallicRoughness": getattr(mat, "metallicRoughnessTexture", None)}
    return {k: v for k, v in got.items() if v is not None}

def png(im):
    b = io.BytesIO(); im.convert("RGB").save(b, "PNG", compress_level=4); return b.getvalue()

def thumbnail(m, out, size=512):
    """A picture of the model from the front, a little from the side and above, drawn on the CPU."""
    from PIL import Image
    pts, fi = trimesh.sample.sample_surface(m, 900000, seed=1); tri = m.triangles[fi]
    n = m.face_normals[fi]; light = 0.45 + 0.55 * np.clip(n @ (np.array([0.4, 0.7, 0.6]) / np.linalg.norm([0.4, 0.7, 0.6])), 0, 1)
    col = np.full((len(pts), 3), 190.0); tex, uv = maps(m).get("BaseColor"), getattr(m.visual, "uv", None)
    if tex is not None and uv is not None:
        b = trimesh.triangles.points_to_barycentric(tri, pts); c = (np.asarray(uv)[m.faces[fi]] * b[..., None]).sum(1) % 1.0
        t = np.asarray(tex.convert("RGB")); col = t[((1 - c[:, 1]) * (t.shape[0] - 1)).astype(int), (c[:, 0] * (t.shape[1] - 1)).astype(int)].astype(float)
    ya, xa = np.radians(-30), np.radians(15)
    R = np.array([[1, 0, 0], [0, np.cos(xa), -np.sin(xa)], [0, np.sin(xa), np.cos(xa)]]) @ np.array([[np.cos(ya), 0, np.sin(ya)], [0, 1, 0], [-np.sin(ya), 0, np.cos(ya)]])
    q = (pts - m.bounds.mean(0)) @ R.T; ext = np.abs(q[:, :2]).max() * 1.06; W = size
    x, y = ((q[:, 0] / ext + 1) / 2 * (W - 1)).astype(int), ((1 - q[:, 1] / ext) / 2 * (W - 1)).astype(int)
    rgba = np.zeros((W, W, 4), np.uint8); depth = np.full((W, W), -np.inf); o = np.argsort(q[:, 2]); c = np.clip(col * light[:, None], 0, 255)[o]
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):         # nearest wins; small splats close the gaps
        xx, yy, z = np.clip(x[o] + dx, 0, W - 1), np.clip(y[o] + dy, 0, W - 1), q[o, 2]; near = z >= depth[yy, xx]
        rgba[yy[near], xx[near], :3] = c[near]; rgba[yy[near], xx[near], 3] = 255; depth[yy[near], xx[near]] = z[near]
    Image.fromarray(rgba).save(out)

def main(a):
    os.makedirs(a.out, exist_ok=True); at = lambda n: os.path.join(a.out, n); base = a.name.removeprefix("SM_").removeprefix("SK_")
    m = load_mesh(a.model); rigged = is_rigged(a.model); notes = []
    shutil.copyfile(a.model, at(a.name + ".glb"))
    info = {"faces": len(m.faces), "size_m": [round(float(x), 4) for x in m.extents], "rigged": rigged}
    lods = []
    if a.lods and rigged: notes.append("no LODs: they would lose the bones")
    elif a.lods:
        last = len(m.faces)
        for i in range(1, a.lods + 1):
            progress("LOD", n=i, of=a.lods); want = max(100, len(m.faces) // 2 ** i)
            if want >= last * 0.8: notes.append(f"stopped at LOD{i - 1}: {last} faces is few enough"); break
            l = simplify(m, want); lods.append(l); last = len(l.faces); l.export(at(f"{a.name}_LOD{i}.glb"))
        info["lods"] = [len(l.faces) for l in lods]
    coll = []
    if a.hulls:
        progress("collision"); coll = hulls(m, min(16, a.hulls)); s = trimesh.Scene()
        for i, h in enumerate(coll): s.add_geometry(h, node_name=f"UCX_{a.name}_{i:02}", geom_name=f"UCX_{a.name}_{i:02}")
        s.export(at(f"UCX_{a.name}.glb")); info["collision"] = [len(h.vertices) for h in coll]
    tex = {k: (f"T_{base}_{k}.png", png(im)) for k, im in maps(m).items()} if a.textures or a.fbx else {}
    if a.textures:
        for n, data in tex.values():
            with open(at(n), "wb") as f: f.write(data)
        info["textures"] = [n for n, _ in tex.values()]
    if a.fbx and rigged: notes.append("no FBX: it would lose the bones and animation; use the .glb")
    elif a.fbx:
        import fbx; progress("FBX")
        top = f"{a.name}_LOD0" if lods else a.name
        slot = {"BaseColor": "DiffuseColor", "Normal": "NormalMap"}
        fbx.write(at(a.name + ".fbx"), [(top, m), *((f"{a.name}_LOD{i}", l) for i, l in enumerate(lods, 1)), *((f"UCX_{top}_{i:02}", h) for i, h in enumerate(coll))],
                  {slot[k]: v for k, v in tex.items() if k in slot} if tex else None, f"M_{base}")
    if a.thumb: progress("thumbnail"); thumbnail(m, a.thumb)
    if notes: info["notes"] = notes
    with open(at("info.json"), "w") as f: json.dump(info, f)
    print(json.dumps(info), flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("model"); ap.add_argument("out"); ap.add_argument("--name", required=True)
    ap.add_argument("--lods", type=int, default=0); ap.add_argument("--hulls", type=int, default=0); ap.add_argument("--fbx", action="store_true")
    ap.add_argument("--textures", action="store_true"); ap.add_argument("--thumb")
    main(ap.parse_args())
