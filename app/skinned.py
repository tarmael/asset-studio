"""Bones, weights and clips of a .glb, for its .fbx and its levels of detail (package3d.py).

FBX wants rotations as angles and every bone's place in the world; a .glb has quaternions and inverse bind matrices.
"""
import numpy as np
from rig import Glb, matrix, WIDTH

FPS = 30

def _floats(x):
    """Weights and colours may be stored as whole numbers."""
    return x.astype(np.float64) / (np.iinfo(x.dtype).max if x.dtype.kind in "iu" else 1)

def _turn(q):
    """Quaternions (n, 4) as rotation matrices (n, 3, 3)."""
    x, y, z, w = (q / (np.linalg.norm(q, axis=1, keepdims=True) + 1e-12)).T
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
                     2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)

def split(M):
    """Matrices (n, 4, 4) as positions, angles in degrees (turned by x, then y, then z) without jumps, and sizes."""
    S = np.linalg.norm(M[:, :3, :3], axis=1); S[:, 0] *= np.where(np.linalg.det(M[:, :3, :3]) < 0, -1, 1); R = M[:, :3, :3] / np.where(S == 0, 1, S)[:, None]
    E = np.stack([np.arctan2(R[:, 2, 1], R[:, 2, 2]), np.arcsin(np.clip(-R[:, 2, 0], -1, 1)), np.arctan2(R[:, 1, 0], R[:, 0, 0])], 1)
    for i in range(1, len(E)):                    # each rotation can be written two ways, and any number of full turns on: the closest
        a, b = E[i], np.array([E[i][0] + np.pi, np.pi - E[i][1], E[i][2] + np.pi])
        a, b = (x - 2 * np.pi * np.round((x - E[i - 1]) / (2 * np.pi)) for x in (a, b)); E[i] = min((a, b), key=lambda x: np.abs(x - E[i - 1]).sum())
    return M[:, :3, 3].copy(), np.degrees(E), S

def _sample(t, x, how, at, turning):
    if how == "CUBICSPLINE": x = x.reshape(len(t), 3, -1)[:, 1]
    x = x.astype(np.float64)
    if len(t) == 1: return np.repeat(x, len(at), 0)
    i = np.clip(np.searchsorted(t, at, "right") - 1, 0, len(t) - 2); a, b = x[i], x[i + 1]; u = np.clip((at - t[i]) / np.maximum(t[i + 1] - t[i], 1e-9), 0, 1)[:, None]
    if how == "STEP": return np.where(u >= 1, b, a)
    if not turning: return a + (b - a) * u
    d = (a * b).sum(1, keepdims=True); b = np.where(d < 0, -b, b); th = np.arccos(np.clip(np.abs(d), 0, 1)); s = np.sin(th); near = s < 1e-5
    return np.where(near, a + (b - a) * u, (np.sin((1 - u) * th) * a + np.sin(u * th) * b) / np.where(near, 1, s))

def read(path):
    """{"v", "f", "uv", "n": the mesh as it is stored; "J", "W": 4 bones and weights per point; "place": what puts the mesh in the
    world; "names", "parent", "bind", "rest": the bones; "clips": {name: (times, {bone: (positions, angles, sizes)})}; "materials"}"""
    g = Glb(path); j = g.j; N = j["nodes"]; up = {c: i for i, n in enumerate(N) for c in n.get("children", [])}
    wearing = [n for n in N if "skin" in n and "mesh" in n]; skin = j["skins"][wearing[0]["skin"]]; joints = skin["joints"]; ix = {n: i for i, n in enumerate(joints)}
    def world(i): return world(up[i]) @ matrix(N[i]) if i in up else matrix(N[i])
    inv = g.read(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1).astype(float) if "inverseBindMatrices" in skin else np.repeat(np.eye(4)[None], len(joints), 0)
    names, parent, before = [], [], []
    for n in joints:
        name = N[n].get("name") or f"Bone{len(names)}"; k = 2
        while name in names: name, k = f"{N[n].get('name') or 'Bone'}_{k}", k + 1
        P, u = np.eye(4), up.get(n)
        while u is not None and u not in ix: P, u = matrix(N[u]) @ P, up.get(u)       # (things between two bones that aren't bones)
        names.append(name); parent.append(ix.get(u)); before.append(P)
    root = parent.index(None); place = world(joints[root]) @ inv[root]
    V, F, UV, NO, J, W, n, mats = [], [], [], [], [], [], 0, set()
    for node in wearing:
        if node["skin"] != wearing[0]["skin"]: continue
        for p in j["meshes"][node["mesh"]]["primitives"]:
            a = p["attributes"]; v = g.read(a["POSITION"]).astype(float); V.append(v); mats.add(p.get("material"))
            F.append((g.read(p["indices"]).reshape(-1, 3).astype(int) if "indices" in p else np.arange(len(v)).reshape(-1, 3)) + n); n += len(v)
            uv = _floats(g.read(a["TEXCOORD_0"])) if "TEXCOORD_0" in a else np.full((len(v), 2), np.nan); UV.append(np.c_[uv[:, 0], 1 - uv[:, 1]])
            NO.append(g.read(a["NORMAL"]).astype(float) if "NORMAL" in a else np.full((len(v), 3), np.nan)); J.append(g.read(a["JOINTS_0"]).astype(int)); W.append(_floats(g.read(a["WEIGHTS_0"])))
    V, F, UV, NO, J, W = map(np.concatenate, (V, F, UV, NO, J, W)); clips = {}
    for c, an in enumerate(j.get("animations", [])):
        got = {}
        for ch in an["channels"]:
            s = an["samplers"][ch["sampler"]]; node, path_ = ch["target"].get("node"), ch["target"]["path"]
            if node in ix and path_ != "weights": got.setdefault(ix[node], {})[path_] = (g.read(s["input"]).ravel().astype(float), _floats(g.read(s["output"])), s.get("interpolation", "LINEAR"))
        if not got: continue
        end = max(t[-1] for x in got.values() for t, *_ in x.values()); at = np.linspace(0, end, max(2, round(end * FPS) + 1)); out = {}
        for b, x in got.items():
            M0 = matrix(N[joints[b]]); T0, _, S0 = split(M0[None]); L = np.repeat(M0[None], len(at), 0)
            S = _sample(*x["scale"], at, False) if "scale" in x else np.repeat(S0, len(at), 0)
            R = _turn(_sample(*x["rotation"], at, True)) if "rotation" in x else np.repeat((M0[:3, :3] / S0)[None], len(at), 0)
            L[:, :3, :3] = R * S[:, None]; L[:, :3, 3] = _sample(*x["translation"], at, False) if "translation" in x else T0
            out[b] = split(before[b] @ L)
        clips[an.get("name") or f"Clip{c + 1}"] = (at, out)
    return {"v": V, "f": F, "uv": None if np.isnan(UV).any() else UV, "n": None if np.isnan(NO).any() else NO, "J": J, "W": W / np.maximum(W.sum(1, keepdims=True), 1e-9), "place": place,
            "names": names, "parent": parent, "bind": np.stack([place @ np.linalg.inv(m) for m in inv]), "rest": np.stack([before[i] @ matrix(N[n]) for i, n in enumerate(joints)]), "clips": clips, "materials": len(mats)}

def weights_for(s, v):
    """The bones and weights of the nearest point of the full model, for a mesh with fewer points."""
    from scipy.spatial import cKDTree
    i = cKDTree(s["v"]).query(v)[1]; return s["J"][i], s["W"][i]

def used_only(g):
    """The same file without the data nothing points to any more."""
    new = Glb.__new__(Glb); new.j = {**g.j, "accessors": [], "bufferViews": []}; new.b = bytearray(); seen = {}
    def keep(i):
        if i not in seen:
            a = g.j["accessors"][i]; seen[i] = new.add(g.read(i), a["type"], bounds="min" in a)
            if a.get("normalized"): new.j["accessors"][seen[i]]["normalized"] = True
        return seen[i]
    for m in new.j["meshes"]:
        for p in m["primitives"]:
            p["attributes"] = {k: keep(i) for k, i in p["attributes"].items()}; p.pop("targets", None)
            if "indices" in p: p["indices"] = keep(p["indices"])
    for s in new.j.get("skins", []):
        if "inverseBindMatrices" in s: s["inverseBindMatrices"] = keep(s["inverseBindMatrices"])
    for a in new.j.get("animations", []):
        for s in a["samplers"]: s["input"], s["output"] = keep(s["input"]), keep(s["output"])
    for im in new.j.get("images", []):
        if "bufferView" in im:
            v = g.j["bufferViews"][im["bufferView"]]; at = v.get("byteOffset", 0); new.b += b"\0" * (-len(new.b) % 4)
            new.j["bufferViews"].append({"buffer": 0, "byteOffset": len(new.b), "byteLength": v["byteLength"]}); new.b += g.b[at:at + v["byteLength"]]; im["bufferView"] = len(new.j["bufferViews"]) - 1
    return new

def save_lod(path, out, m, J, W):
    """The .glb with its mesh replaced by `m`, bones and clips kept."""
    g = Glb(path); worn = [n for n in g.j["nodes"] if "skin" in n and "mesh" in n]; old = g.j["meshes"][worn[0]["mesh"]]["primitives"][0]
    a = {"POSITION": g.add(np.asarray(m.vertices, np.float32), "VEC3", 34962, True), "NORMAL": g.add(np.asarray(m.vertex_normals, np.float32), "VEC3", 34962),
         "JOINTS_0": g.add(J.astype(np.uint16), "VEC4", 34962), "WEIGHTS_0": g.add(W.astype(np.float32), "VEC4", 34962)}
    if getattr(m.visual, "uv", None) is not None: uv = np.asarray(m.visual.uv, np.float32); a["TEXCOORD_0"] = g.add(np.c_[uv[:, 0], 1 - uv[:, 1]], "VEC2", 34962)
    p = {"attributes": a, "indices": g.add(np.asarray(m.faces, np.uint32).reshape(-1, 1), "SCALAR", 34963)} | ({"material": old["material"]} if "material" in old else {})
    for n in worn[1:]: n.pop("mesh"); n.pop("skin")
    keep = [n for n in g.j["nodes"] if "mesh" in n]; g.j["meshes"] = [g.j["meshes"][n["mesh"]] if n is not worn[0] else {"name": "Body", "primitives": [p]} for n in keep]
    for i, n in enumerate(keep): n["mesh"] = i
    used_only(g).save(out)
