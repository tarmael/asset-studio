"""Makes the files a game engine wants from one finished model.

  python package3d.py model.glb OUTDIR --name SM_Chest [--lods 2] [--hulls 1] [--fbx] [--textures] [--engine unity] [--thumb out.png]

  SM_Chest.glb              the model as it is (with bones and animation, if it has them)
  SM_Chest_LOD1.glb, ...    half the faces each time, with the same textures (and bones)
  UCX_SM_Chest.glb          collision: 1 to 16 convex shapes of at most 64 corners, UCX_SM_Chest_00, _01...
  SM_Chest.fbx              all of the above in one file, textures included
  T_Chest_BaseColor.png     with --textures: the maps as files (_BaseColor, _Normal, _MetallicRoughness)

With --engine only what that engine takes in without extra work is written (ENGINES says what), with a README.txt.

Runs on the CPU. Prints one line of JSON with what it made, for the pack's manifest.
"""
import argparse, io, json, os, shutil, struct, sys, tempfile
import numpy as np, trimesh
from finish3d import load_mesh, progress
from engines import ENGINES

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

def rgba(im):
    b = io.BytesIO(); im.save(b, "PNG", compress_level=4); return b.getvalue()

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

def pbr(m):
    """{"BaseColor", "Normal" (OpenGL, green up), "AO", "Roughness", "Metallic"} as pictures, or {} for a model without a texture."""
    from PIL import Image
    mat, got = getattr(m.visual, "material", None), maps(m); base = got.get("BaseColor")
    if base is None or getattr(m.visual, "uv", None) is None: return {}
    out = {"BaseColor": base.convert("RGBA" if getattr(mat, "alphaMode", None) in ("BLEND", "MASK") else "RGB")} | ({"Normal": got["Normal"].convert("RGB")} if "Normal" in got else {})
    pic = got.get("MetallicRoughness"); pbr_ = hasattr(mat, "roughnessFactor")       # (an .obj material knows no metal or roughness)
    for k, ch, f in (("Roughness", 1, "roughnessFactor"), ("Metallic", 2, "metallicFactor")):
        x = getattr(mat, f, None); x = (1.0 if pbr_ else {"Roughness": 0.8, "Metallic": 0.0}[k]) if x is None else float(x)
        out[k] = pic.convert("RGB").getchannel(ch).point(lambda v: round(v * x)) if pic is not None else Image.new("L", base.size, round(255 * x))
    ao = getattr(mat, "occlusionTexture", None)                                       # (red in the roughness map only counts when the material says so)
    out["AO"] = (ao.convert("RGB").getchannel(0) if ao is not None else Image.new("L", out["Roughness"].size, 255)).resize(out["Roughness"].size); return out

def packed(m, engine):
    """The maps as this engine wants them: {name: picture}."""
    from PIL import Image, ImageOps
    p = pbr(m)
    if not p: return {}
    out = {k: p[k] for k in ("BaseColor", "Normal") if k in p}; ao, rough, metal = p["AO"], p["Roughness"], p["Metallic"]
    if engine == "unreal":
        if "Normal" in out: r, g, b = out["Normal"].split(); out["Normal"] = Image.merge("RGB", (r, ImageOps.invert(g), b))
        out["ORM"] = Image.merge("RGB", (ao, rough, metal))
    elif engine == "unity":
        smooth = ImageOps.invert(rough); out["MetallicSmoothness"] = Image.merge("RGBA", (metal, metal, metal, smooth))
        out["MaskMap"] = Image.merge("RGBA", (metal, ao, Image.new("L", ao.size, 0), smooth))
    else: out |= {"Roughness": rough, "Metallic": metal}
    return out

README = {
    "fbx": """{name}.fbx has the model with its colour and normal map inside. The textures are next to it as files too; most programs
don't read roughness and metal from an .fbx, so connect those yourself. The normal map is OpenGL style (green is up).""",
    "unity": """1. Drag this folder into Assets. {name}.fbx comes in with an LOD group{coll}.
2. Select T_{base}_Normal and set Texture Type to Normal map. Turn sRGB off for MetallicSmoothness and MaskMap.
3. Make a material: BaseColor as Base Map, Normal as Normal Map.
   URP or Built-in: MetallicSmoothness as Metallic Map (smoothness from its alpha). HDRP: MaskMap as Mask Map.{rig}""",
    "unreal": """1. Drag {name}.fbx into the Content Browser{coll}.
2. Turn sRGB off for T_{base}_ORM (red: occlusion, green: roughness, blue: metal). The normal map is DirectX style, as Unreal expects.
3. Levels of detail are separate files: open the mesh, LOD Settings > LOD Import > Import LOD Level 1, and so on.{rig}""",
    "godot": """Copy {name}.glb into the project. Material, maps and scale come in ready{coll}. Godot makes its own levels of detail on import.{rig}"""}

PRINT_MM, PRINT_FACES = 100, 500_000
def stl(m, high, out):
    """The bare shape for a slicer or CAD: Z up, front towards you, standing on the bed. An .stl has no units, slicers read
    millimetres. high: the shape before it was reduced, used when it really is the same one. Returns notes."""
    notes = ["100 mm at its longest, scale it in your slicer", "an .stl has no colours"]
    if high and os.path.exists(high):
        h = load_mesh(high); a, b = m.extents / m.scale, h.extents / h.scale
        if len(h.faces) > len(m.faces) and np.abs(a - b).max() < 0.02: m = h; notes.append(f"made from the full-detail shape ({min(len(m.faces), PRINT_FACES):,} faces)")
    m = trimesh.Trimesh(m.vertices, m.faces, process=False); m.merge_vertices(merge_tex=True, merge_norm=True)
    if len(m.faces) > PRINT_FACES: m = simplify(m, PRINT_FACES)
    m.update_faces(m.nondegenerate_faces()); m.update_faces(m.unique_faces()); m.remove_unreferenced_vertices()
    v = np.asarray(m.vertices)[:, [0, 2, 1]] * [1, -1, 1]; lo, hi = v.min(0), v.max(0)
    m.vertices = (v - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]) * (PRINT_MM / max((hi - lo).max(), 1e-9))
    if not m.is_watertight: notes.append("the shape has small openings: let your slicer repair it")
    m.export(out, file_type="stl"); return notes

def with_collision(path, out, name, hulls_):
    """The .glb with convex shapes next to the model, named so that Godot turns them into collision."""
    from rig import Glb
    g = Glb(path); top = g.j["scenes"][g.j.get("scene", 0)]["nodes"]
    for i, h in enumerate(hulls_):
        p = {"attributes": {"POSITION": g.add(np.asarray(h.vertices, np.float32), "VEC3", 34962, True)}, "indices": g.add(np.asarray(h.faces, np.uint32).reshape(-1, 1), "SCALAR", 34963)}
        g.j["meshes"].append({"name": f"{name}_Collision_{i:02}", "primitives": [p]}); g.j["nodes"].append({"name": f"{name}_{i:02}-convcolonly", "mesh": len(g.j["meshes"]) - 1}); top.append(len(g.j["nodes"]) - 1)
    g.save(out)

def main(a):
    os.makedirs(a.out, exist_ok=True); at = lambda n: os.path.join(a.out, n); base = a.name.removeprefix("SM_").removeprefix("SK_"); E = a.engine
    m = load_mesh(a.model); rigged = is_rigged(a.model); notes = []; s = None
    if E in ("fbx", "stl"): a.lods = a.hulls = 0
    if E == "godot": a.lods = 0
    fbx_ = a.fbx if not E else E not in ("godot", "stl")
    info = {"faces": len(m.faces), "size_m": [round(float(x), 4) for x in m.extents], "rigged": rigged}
    if rigged and (a.lods or fbx_):
        import skinned; s = skinned.read(a.model); mat = getattr(m.visual, "material", None)
        body = trimesh.Trimesh(s["v"], s["f"], vertex_normals=s["n"], process=False, visual=trimesh.visual.TextureVisuals(uv=s["uv"], material=mat) if s["uv"] is not None else None)
        info["clips"] = list(s["clips"])
        if a.lods and s["materials"] > 1: a.lods = 0; notes.append("no LODs: a character with more than one material isn't reduced")
    if not E: shutil.copyfile(a.model, at(a.name + ".glb"))
    lods, worn = [], []
    if a.lods:
        full = body if s else m; last = len(full.faces)
        for i in range(1, a.lods + 1):
            progress("LOD", n=i, of=a.lods); want = max(100, len(full.faces) // 2 ** i)
            if want >= last * 0.8: notes.append(f"stopped at LOD{i - 1}: {last} faces is few enough"); break
            l = simplify(full, want); lods.append(l); last = len(l.faces)
            if s: worn.append(skinned.weights_for(s, l.vertices))
            if not E: skinned.save_lod(a.model, at(f"{a.name}_LOD{i}.glb"), l, *worn[-1]) if s else l.export(at(f"{a.name}_LOD{i}.glb"))
        info["lods"] = [len(l.faces) for l in lods]
    coll = []
    if a.hulls and E and rigged: notes.append("no collision shapes: a moving character gets a capsule or per-bone shapes in the engine")
    elif a.hulls:
        progress("collision"); coll = hulls(m, min(16, a.hulls)); info["collision"] = [len(h.vertices) for h in coll]
        if not E:
            sc = trimesh.Scene()
            for i, h in enumerate(coll): sc.add_geometry(h, node_name=f"UCX_{a.name}_{i:02}", geom_name=f"UCX_{a.name}_{i:02}")
            sc.export(at(f"UCX_{a.name}.glb"))
    if E == "stl":
        progress("STL")
        if rigged: import skinned; s = skinned.read(a.model); m = trimesh.Trimesh(trimesh.transform_points(s["v"], s["place"]), s["f"], process=False)   # as its bones hold it
        notes += stl(m, a.high, at(a.name + ".stl"))
    elif E == "godot": with_collision(a.model, at(a.name + ".glb"), a.name, coll)
    else:
        if E: progress("textures")
        tex = {k: (f"T_{base}_{k}.png", rgba(im) if E else png(im)) for k, im in (packed(m, E) if E else maps(m)).items()} if a.textures or fbx_ else {}
        if a.textures or E:
            for n, data in tex.values():
                with open(at(n), "wb") as f: f.write(data)
            info["textures"] = [n for n, _ in tex.values()]
        if fbx_:
            import fbx; progress("FBX"); slot = {"BaseColor": "DiffuseColor", "Normal": "NormalMap"}; pics = {slot[k]: v for k, v in tex.items() if k in slot} if tex else None
            def world(x):                                    # a character stands where its bones are
                if s is None or np.allclose(s["place"], np.eye(4)): return x
                y = x.copy(); n = np.asarray(x.vertex_normals) @ np.linalg.inv(s["place"][:3, :3]); y.vertices = trimesh.transform_points(x.vertices, s["place"]); y.vertex_normals = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12); return y
            top = (world(body), (s["J"], s["W"])) if s else (m,); low = [(world(l), worn[i]) if s else (l,) for i, l in enumerate(lods)]
            put = lambda n, parts: fbx.write(at(n + ".fbx"), parts, pics, f"M_{base}", s)
            shapes = lambda n: [(f"UCX_{n}_{i:02}", h) for i, h in enumerate(coll)]
            if E == "unreal":
                put(a.name, [(a.name, *top), *shapes(a.name)])
                for i, l in enumerate(low, 1): put(f"{a.name}_LOD{i}", [(f"{a.name}_LOD{i}", *l)])
            else:
                n0 = f"{a.name}_LOD0" if lods else a.name
                put(a.name, [(n0, *top), *((f"{a.name}_LOD{i}", *l) for i, l in enumerate(low, 1)), *([] if E else shapes(n0))])
                if E == "unity" and coll: fbx.write(at(a.name + "_Collision.fbx"), [(f"{a.name}_Collision_{i:02}", h) for i, h in enumerate(coll)])
    if E and E != "stl" and not (E == "godot" and not coll):
        say = {"unity": f"; use the shapes in {a.name}_Collision.fbx as convex Mesh Colliders", "unreal": ": the UCX_ shapes in it become its collision", "godot": ", and the -convcolonly shapes become a static body with collision"}
        bones = {"unity": "\n4. In the .fbx's Rig tab choose Humanoid (or Generic). The clips are inside the .fbx.", "unreal": "\nImport it as a Skeletal Mesh, with Import Animations ticked: every clip is inside.", "godot": " Its clips are in the AnimationPlayer."}
        with open(at("README.txt"), "w", encoding="utf-8") as f: f.write(f"{a.name} for {ENGINES[E][0]}\n\n" + README[E].format(name=a.name, base=base, coll=say.get(E, "") if coll else "", rig=bones.get(E, "") if rigged else "") + "\nSizes are in metres; the front faces +Z and up is +Y (an .fbx is in centimetres, which engines convert).\n")
    if a.thumb: progress("thumbnail"); thumbnail(m, a.thumb)
    if notes: info["notes"] = notes
    with open(at("info.json"), "w") as f: json.dump(info, f)
    print("PACKAGE " + json.dumps(info), flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("model"); ap.add_argument("out"); ap.add_argument("--name", required=True)
    ap.add_argument("--lods", type=int, default=0); ap.add_argument("--hulls", type=int, default=0); ap.add_argument("--fbx", action="store_true")
    ap.add_argument("--textures", action="store_true"); ap.add_argument("--thumb"); ap.add_argument("--engine", choices=[e for e in ENGINES if e != "glb"], default=""); ap.add_argument("--high")
    main(ap.parse_args())
