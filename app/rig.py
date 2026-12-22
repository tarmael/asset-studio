"""Gives a two-legged character bones and basic animation: a .glb with a skeleton, skin weights and the clips
idle, walk, run and wave (in place, looping).

  python rig.py model.glb OUT.glb [--joints '{"LeftLowerArm": [x, y, z]}'] [--preview OUT.png]

The skeleton is fitted to the shape itself (no AI model, CPU only), so it runs on every machine but has rules: one
character standing up, facing +Z, arms held away from the body. It refuses what it can't read. A joint in the wrong
place can be given in --joints, in the model's own coordinates; the preview shows where they all are.
Bone names are the ones Unity's humanoid setup looks for. The model's materials and textures are not touched.
"""
import argparse, json, struct, sys, time
import numpy as np

PARENT = {"Hips": None, "Spine": "Hips", "Chest": "Spine", "Neck": "Chest", "Head": "Neck"}
for S_ in ("Left", "Right"):
    PARENT |= {S_ + "Shoulder": "Chest", S_ + "UpperArm": S_ + "Shoulder", S_ + "LowerArm": S_ + "UpperArm", S_ + "Hand": S_ + "LowerArm",
               S_ + "UpperLeg": "Hips", S_ + "LowerLeg": S_ + "UpperLeg", S_ + "Foot": S_ + "LowerLeg", S_ + "Toes": S_ + "Foot"}
NAMES = list(PARENT)
def refuse(why): print(why, flush=True); sys.exit(3)            # (3: the studio doesn't try again, it won't help)
def progress(stage, **kw): print("@@" + json.dumps({"stage": stage, **kw}), flush=True)

# ---------------------------------------------------------------- glb in and out
KIND = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
class Glb:
    def __init__(self, path):
        d = open(path, "rb").read()
        if d[:4] != b"glTF": refuse("not a .glb file")
        n = struct.unpack("<I", d[12:16])[0]; self.j = json.loads(d[20:20 + n]); rest = d[20 + n:]
        self.b = bytearray(rest[8:8 + struct.unpack("<I", rest[:4])[0]])
    def read(self, i):
        a = self.j["accessors"][i]; v = self.j["bufferViews"][a["bufferView"]]; t = np.dtype(KIND[a["componentType"]]); w = WIDTH[a["type"]]
        at = v.get("byteOffset", 0) + a.get("byteOffset", 0); step = v.get("byteStride") or t.itemsize * w
        raw = np.ndarray((a["count"], w), t, bytes(self.b), at, (step, t.itemsize)); return raw.copy()
    def add(self, x, kind, target=None, bounds=False):
        x = np.ascontiguousarray(x); self.b += b"\0" * (-len(self.b) % 4)
        self.j["bufferViews"].append({"buffer": 0, "byteOffset": len(self.b), "byteLength": x.nbytes} | ({"target": target} if target else {})); self.b += x.tobytes()
        comp = next(k for k, t in KIND.items() if np.dtype(t) == x.dtype)
        self.j["accessors"].append({"bufferView": len(self.j["bufferViews"]) - 1, "componentType": comp, "count": len(x), "type": kind} |
                                   ({"min": np.atleast_1d(x.min(0)).tolist(), "max": np.atleast_1d(x.max(0)).tolist()} if bounds else {}))
        return len(self.j["accessors"]) - 1
    def save(self, path):
        self.b += b"\0" * (-len(self.b) % 4); self.j["buffers"] = [{"byteLength": len(self.b)}]
        t = json.dumps(self.j, separators=(",", ":")).encode(); t += b" " * (-len(t) % 4)
        with open(path, "wb") as f:
            f.write(struct.pack("<4sII", b"glTF", 2, 28 + len(t) + len(self.b)) + struct.pack("<I4s", len(t), b"JSON") + t + struct.pack("<I4s", len(self.b), b"BIN\0") + self.b)

def matrix(n):
    if "matrix" in n: return np.array(n["matrix"], float).reshape(4, 4).T
    M = np.eye(4); x, y, z, w = n.get("rotation", (0, 0, 0, 1))
    M[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * np.array(n.get("scale", (1, 1, 1)))
    M[:3, 3] = n.get("translation", (0, 0, 0)); return M

def parts(g):
    """[(mesh index, primitive, world matrix)] of the scene."""
    out = []
    def walk(i, M):
        n = g.j["nodes"][i]; M = M @ matrix(n)
        if "mesh" in n: out.extend((n["mesh"], p, M) for p in g.j["meshes"][n["mesh"]]["primitives"])
        for c in n.get("children", []): walk(c, M)
    for r in g.j["scenes"][g.j.get("scene", 0)]["nodes"]: walk(r, np.eye(4))
    return out

# ---------------------------------------------------------------- where the joints are
def samples(v, f, n=60000):
    t = v[f]; area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1); r = np.random.default_rng(1)
    i = r.choice(len(f), n, p=area / area.sum()); a, b = np.sqrt(r.random(n)), r.random(n)
    return (1 - a)[:, None] * t[i, 0] + (a * (1 - b))[:, None] * t[i, 1] + (a * b)[:, None] * t[i, 2]

def fit(v, f):
    """({joint: position}, notes)."""
    P = samples(v, f); lo, hi = P.min(0), P.max(0); H = hi[1] - lo[1]; notes = []
    if H < 1.05 * (hi[2] - lo[2]) or H < 0.6 * (hi[0] - lo[0]): refuse("this doesn't look like a standing two-legged character: it is wider or deeper than it is tall")
    core = P[(P[:, 1] > lo[1] + 0.35 * H) & (P[:, 1] < lo[1] + 0.95 * H)]; cx = float(np.median(core[:, 0]))
    X, Y = P[:, 0] - cx, (P[:, 1] - lo[1]) / H; N = 100; rows = []
    for k in range(N):                               # for each height: the stretches of x that hold something
        x = np.sort(X[(Y >= k / N) & (Y < (k + 1) / N)]) / H
        if len(x) < 5: rows.append([]); continue
        cut = np.nonzero(np.diff(x) > 0.018)[0] + 1; rows.append([(s[0], s[-1]) for s in np.split(x, cut) if len(s) > 2])
    middle = lambda r: next((s for s in r if s[0] < 0.004 and s[1] > -0.004), None)
    legs = lambda r: middle(r) is None and any(s[1] <= 0.004 for s in r) and any(s[0] >= -0.004 for s in r)
    top = 0
    for k in range(3, 70):
        if legs(rows[k]): top = k
        elif top and k > top + 3: break
    split = sum(legs(rows[k]) for k in range(3, max(top, 4)))
    if top >= 10 and split > 0.6 * (top - 3): crotch = min(top / N, 0.6)
    else: crotch = 0.45; notes.append("the legs touch or are covered: hips and knees are a guess")
    if top and top < 14: refuse("no two separate legs found: only standing two-legged characters can be rigged")
    wide = np.array([(m[1] - m[0]) if (m := middle(r)) else np.nan for r in rows])
    # the arms: from the armpit (where one first comes free of the body) down to the hand, row by row
    def trace(s, top=90):
        side = lambda k: [(q[0] * s, q[1] * s) if s > 0 else (q[1] * s, q[0] * s) for q in rows[k]]
        for k in range(top, max(int(100 * crotch) - 5, 10), -1):
            out = [q for q in side(k) if q[0] > 0.03 and np.isfinite(wide[k])]
            if not out: continue
            cur, path = max(out), []; first = k
            while k >= 0:
                hit = [q for q in side(k) if q[0] < cur[1] and q[1] > cur[0] and q[0] > 0.004]
                if not hit: break
                q = max(hit)
                if len(path) > 3 and q[1] - q[0] > 2.2 * np.median([w for _, _, w in path]): break       # it ran into the body or a leg
                body = min((b for b in side(k) if b[1] > 0 and b != q), default=None)      # the trunk or the leg next to it; fingers in between are hand
                path.append(((k + 0.5) / N, (min(body[1] + 0.004, q[0]) if body and body[0] < 0.6 * q[0] else q[0], q[1], q[0]), q[1] - q[0])); cur = q; k -= 1
            if len(path) >= 5: return path                 # (shorter: an ear, a strap)
        return []
    paths = {"Left": trace(1), "Right": trace(-1)}
    if all(paths.values()) and abs(gap := paths["Left"][0][0] - paths["Right"][0][0]) > 0.08:        # one began at an ear or a horn
        hi_, lo_ = ("Left", "Right") if gap > 0 else ("Right", "Left"); paths[hi_] = trace(1 if hi_ == "Left" else -1, int(100 * paths[lo_][0][0]) + 3) or paths[hi_]
    y0 = lambda y: lo[1] + y * H
    z0 = float(np.median(core[:, 2])); J = {}; arms = {}
    row_z = lambda y, w=0.12: float((lambda q: (q.min() + q.max()) / 2 if len(q) else z0)(P[(np.abs(Y - y) < 0.015) & (np.abs(X) < w * H)][:, 2]))
    for side, s in (("Left", 1), ("Right", -1)):     # facing +Z, a character's own left is +X
        x = X * s; path = paths[side]; far = x[Y > 0.2].max()
        if not path: refuse(f"the {side.lower()} arm can't be told from the body: it needs a picture with the arms held away from it")
        line = []
        for y, q, _ in path:
            sel = (np.abs(Y - y) < 0.006) & (x > q[2] * H - 1e-6) & (x < q[1] * H + 1e-6); z = P[sel][:, 2]
            line.append([cx + s * (q[2] + q[1]) / 2 * H, y0(y), (z.min() + z.max()) / 2 if len(z) else z0])
        thick = float(np.median([w for *_, w in path])); y_, q_, _ = path[0]
        sh = np.array([cx + s * (q_[2] + 0.3 * min(q_[1] - q_[2], thick)) * H, y0(min(y_ + 0.45 * thick, 0.9)), row_z(min(y_ + 0.45 * thick, 0.9), 0.25)])
        tip = P[(Y > 0.2) & (x > far - 0.02 * H)].mean(0)           # arms held level: the hand is the furthest out, not the lowest
        if abs(tip[0] - sh[0]) > 1.2 * abs(sh[1] - line[-1][1]): line = [sh + t * (tip - sh) for t in np.linspace(0, 1, 12)]
        line = np.array([sh, *line[1:]]); n = min(9, len(line) | 1) // 2             # smoothed: shaggy outlines wobble
        line = np.array([sh, *(line[max(0, i - n):i + n + 1].mean(0) for i in range(1, len(line) - 1)), line[-1]]); L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))] / max(np.linalg.norm(np.diff(line, axis=0), axis=1).sum(), 1e-9)
        on = lambda t: np.array([np.interp(t, L, line[:, i]) for i in range(3)])
        J |= {side + "UpperArm": sh, side + "LowerArm": on(0.47), side + "Hand": on(0.82), side + "_tip": on(1.0)}
        arms[side] = np.array([[y0(y), q[0] * H, q[1] * H] for y, q, _ in path][::-1])
    shy = np.mean([(J[s + "UpperArm"][1] - lo[1]) / H for s in ("Left", "Right")]); half = np.mean([abs(J[s + "UpperArm"][0] - cx) for s in ("Left", "Right")]) / H
    # the neck: the narrowest height above the shoulders with something wider above it
    best = None
    for k in range(int(100 * shy) + 1, 94):
        up = np.nanmax(wide[k + 1:97]) if np.isfinite(wide[k + 1:97]).any() else 0
        if np.isfinite(wide[k]) and up > 1.15 * wide[k] and (best is None or wide[k] < wide[best]): best = k
    neck = (best + 0.5) / N if best else shy + 0.2 * (1 - shy)
    if best is None: notes.append("no neck found: head and neck are a guess")
    torso = shy - crotch
    for n, y in (("Hips", crotch + 0.12 * torso), ("Spine", crotch + 0.38 * torso), ("Chest", crotch + 0.68 * torso), ("Neck", max(neck - 0.02, shy + 0.01)), ("Head", max(neck, shy + 0.03) + 0.02)): J[n] = np.array([cx, y0(y), row_z(y)])
    for side, s in (("Left", 1), ("Right", -1)):
        x = X * s; J[side + "Shoulder"] = np.array([cx + s * 0.3 * half * H, J[side + "UpperArm"][1], J[side + "UpperArm"][2]])
        def leg(y):
            q = P[(np.abs(Y - y) < 0.015) & (x > 0) & (x < (half + 0.06) * H)]; r = [r_ for r_ in rows[int(y * N)] if r_[0 if s > 0 else 1] * s >= -0.004 and abs(r_[0]) < half + 0.06]
            if y < crotch and r: a_, b_ = r[0] if s > 0 else r[-1]; q = q[(q[:, 0] - cx > a_ * H - 1e-6) & (q[:, 0] - cx < b_ * H + 1e-6)] if len(q) else q
            return (q.min(0) + q.max(0)) / 2 if len(q) > 5 else np.array([cx + s * 0.5 * half * H, y0(y), z0])
        thigh, ankle, knee = leg(crotch * 0.8), leg(min(max(0.07, crotch * 0.14), 0.3 * crotch)), leg(crotch * 0.52)
        foot = P[(Y < 0.06) & (x > 0)]; toe = foot[:, 2].max()
        J |= {side + "UpperLeg": np.array([thigh[0], y0(crotch + 0.04), thigh[2]]), side + "LowerLeg": knee + [0, 0, 0.004 * H], side + "Foot": ankle,
              side + "Toes": np.array([ankle[0], y0(0.02), ankle[2] + 0.6 * max(toe - ankle[2], 0.02 * H)]), side + "_toe": np.array([ankle[0], y0(0.015), max(toe, ankle[2] + 0.04 * H)])}
    J["_top"] = np.array([cx, hi[1], J["Head"][2]]); J["_arms"] = arms
    return J, notes, H

ENDS = {"Hips": "Spine", "Spine": "Chest", "Chest": "Neck", "Neck": "Head", "Head": "_top"} | {s + a: s + b for s in ("Left", "Right") for a, b in (
    ("Shoulder", "UpperArm"), ("UpperArm", "LowerArm"), ("LowerArm", "Hand"), ("Hand", "_tip"), ("UpperLeg", "LowerLeg"), ("LowerLeg", "Foot"), ("Foot", "Toes"), ("Toes", "_toe"))}

def weights(v, f, J, H):
    """(vertices, joints) weights: near bones win, sides don't mix, then smoothed over the surface."""
    from scipy.sparse import coo_matrix, diags
    D = np.zeros((len(v), len(NAMES)))
    for i, n in enumerate(NAMES):
        a, b = J[n], J[ENDS[n]]; d = b - a; t = np.clip((v - a) @ d / max(d @ d, 1e-12), 0, 1); D[:, i] = np.linalg.norm(v - a - t[:, None] * d, axis=1)
    cx = J["Hips"][0]; ix = NAMES.index; torso = [ix(n) for n in ("Hips", "Spine", "Chest")]
    half = abs(J["LeftUpperArm"][0] - J["RightUpperArm"][0]) / 2
    # the trunk is thick: measure from its surface, not from its middle
    D[:, torso] = np.maximum(D[:, torso] - half, 0.008 * H)
    D[:, [ix(s + "Shoulder") for s in ("Left", "Right")]] += 0.03 * H
    for s, sg in (("Left", 1), ("Right", -1)):
        x = (v[:, 0] - cx) * sg; own = [ix(s + p) for p in ("Shoulder", "UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot", "Toes")]
        D[np.ix_(x < -0.004 * H, own)] = 1e9
        arm = [ix(s + p) for p in ("UpperArm", "LowerArm", "Hand")]; leg = [ix(s + p) for p in ("UpperLeg", "LowerLeg", "Foot", "Toes")]
        D[np.ix_(x < 1.05 * half, arm)] *= 3
        D[np.ix_(v[:, 1] > J["Hips"][1] + 0.02 * H, leg)] *= 4
        # below the hips only the legs and the arms reach; above the shoulder joint's inside only the trunk
        nearest = D[:, leg].min(1) < D[:, arm].min(1); low = v[:, 1] < J[s + "UpperLeg"][1] - 0.05 * H
        D[np.ix_(low & nearest & (x >= 0), torso)] *= 6
        # what the arm was traced through is arm, everything else below the armpit is not
        r = J["_arms"][s]; y = v[:, 1]; within = (y >= r[0, 0] - 0.04 * H) & (y <= r[-1, 0]); level = D[:, arm].min(1) > 0.2 * H
        isarm = within & (x > np.interp(y, r[:, 0], r[:, 1]) ) & ~level
        D[np.ix_(isarm, [i for i in range(len(NAMES)) if i not in arm])] = 1e9; D[np.ix_(within & ~isarm, arm)] = 1e9
    W = (1 / np.maximum(D, 0.004 * H)) ** 5
    head = np.clip((v[:, 1] - J["Neck"][1]) / max(J["Head"][1] - J["Neck"][1], 1e-6), 0, 1) * (D[:, [ix(s + p) for s in ("Left", "Right") for p in ("LowerArm", "Hand")]].min(1) > 0.05 * H)
    W /= W.sum(1, keepdims=True); W *= (1 - head)[:, None]; W[:, ix("Head")] += head
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]); e = np.concatenate([e, e[:, ::-1]])
    A = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(v), len(v))).tocsr(); A.data[:] = 1; deg = np.asarray(A.sum(1)).ravel(); A = diags(1 / np.maximum(deg, 1)) @ A
    for _ in range(4): W = np.where(deg[:, None] > 0, 0.5 * W + 0.5 * (A @ W), W)
    k = np.argsort(-W, 1)[:, :4]; w = np.take_along_axis(W, k, 1); w[w < 0.01] = 0; return k.astype(np.uint8), (w / w.sum(1, keepdims=True)).astype(np.float32)

# ---------------------------------------------------------------- clips: rotations against the rest pose, in degrees
def quat(x=0.0, y=0.0, z=0.0):
    """Turned by z, then x, then y degrees."""
    q = np.array([0, 0, 0, 1.0])
    for ax, d in ((2, z), (0, x), (1, y)):
        h = np.radians(d) / 2; r = np.zeros(4); r[ax], r[3] = np.sin(h), np.cos(h)
        q = np.array([*(r[3] * q[:3] + q[3] * r[:3] + np.cross(r[:3], q[:3])), r[3] * q[3] - r[:3] @ q[:3]])
    return q

def clips(J, H):
    """{name: (times, {joint: quaternions}, hip positions)}"""
    down = {}                                          # how far each arm has to come down to hang at the side
    for s, sg in (("Left", 1), ("Right", -1)):
        d = J[s + "Hand"] - J[s + "UpperArm"]; now_ = np.degrees(np.arctan2(d[0] * sg, -d[1])); down[s] = -sg * max(0.0, now_ - 14)
    s, c, tau = np.sin, np.cos, 2 * np.pi; out = {}
    def clip(name, secs, pose, n=24):
        t = np.linspace(0, secs, n + 1, dtype=np.float32); R = {}; hip = []
        for u in np.linspace(0, 1, n + 1):
            p, lift = pose(u); hip.append(J["Hips"] + [0, lift * H, 0])
            for j in NAMES: R.setdefault(j, []).append(quat(**p.get(j, {})))
        out[name] = (t, {j: np.array(q, np.float32) for j, q in R.items() if np.ptp(q, 0).max() > 1e-4 or abs(q[0][3]) < 0.9999}, np.array(hip, np.float32))
    def idle(u):
        b = s(tau * u)
        return {"Spine": {"x": 0.6 * b}, "Chest": {"x": -1.4 * b}, "Head": {"x": 0.8 * b, "y": 2 * s(tau * u)}, "LeftUpperArm": {"z": down["Left"] + 1.2 * b}, "RightUpperArm": {"z": down["Right"] - 1.2 * b},
                "LeftLowerArm": {"x": -8 - b}, "RightLowerArm": {"x": -8 - b}}, 0.002 * b
    def stride(leg, knee, arm, elbow, lean, bob):
        def pose(u):
            p = {"Spine": {"x": lean, "y": 4 * s(tau * u)}, "Chest": {"y": -8 * s(tau * u)}, "Head": {"x": -lean * 0.7, "y": 4 * s(tau * u)}, "Hips": {"y": 0}}
            for side, ph in (("Left", 0.0), ("Right", 0.5)):
                a = tau * (u + ph); bend = knee * max(0, c(a)) ** 1.5 + 4         # bent while the leg comes forward
                p |= {side + "UpperLeg": {"x": -leg * s(a) - 0.25 * bend}, side + "LowerLeg": {"x": bend + 3}, side + "Foot": {"x": -8 * s(a)},
                      side + "UpperArm": {"x": arm * s(a), "z": down[side]}, side + "LowerArm": {"x": -elbow - 0.3 * arm * max(0, -s(a))}}
            return p, -bob * abs(s(tau * u)) + bob * 0.3
        return pose
    def wave(u):
        up = np.clip(min(u, 1 - u) * 5, 0, 1); up = up * up * (3 - 2 * up); p, lift = idle(u); d = J["RightLowerArm"] - J["RightUpperArm"]
        now_ = np.degrees(np.arctan2(-d[0], -d[1])); p["RightUpperArm"] = {"z": down["Right"] * (1 - up) - (100 - now_) * up}
        p["RightLowerArm"] = {"x": -8 * (1 - up), "z": -up * (65 + 22 * s(tau * 3 * u))}; p["Head"] = {"z": 4 * up}
        return p, lift
    clip("idle", 3.0, idle); clip("walk", 1.05, stride(24, 42, 20, 12, 2, 0.012)); clip("run", 0.68, stride(38, 80, 38, 70, 9, 0.02)); clip("wave", 2.6, wave, 40)
    return out

def posed(v, k, w, J, clip, i):
    """The vertices at key i of a clip, for the preview and the tests."""
    _, R, hip = clip; M = {}
    for n in NAMES:
        L = np.eye(4); L[:3, 3] = J[n] - J[PARENT[n]] if PARENT[n] else hip[i]
        if n in R: L[:3, :3] = matrix({"rotation": R[n][i]})[:3, :3]
        M[n] = M[PARENT[n]] @ L if PARENT[n] else L
    S = np.stack([M[n] @ np.block([[np.eye(3), -J[n][:, None]], [np.zeros((1, 3)), 1]]) for n in NAMES]); vh = np.c_[v, np.ones(len(v))]
    return np.einsum("vb,vbij,vj->vi", w, S[k], vh)[:, :3]

def torn(v, f, k, w, J, C, H):
    """{clip: % of the edges that get stretched far too long at its worst moment}: a rig that tears is told, not hidden."""
    e = np.unique(np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1), axis=0)
    if len(e) > 60000: e = e[np.random.default_rng(1).choice(len(e), 60000, replace=False)]
    l0 = np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1); out = {}
    for n, c in C.items():
        worst = 0
        for i in range(0, len(c[0]) - 1, 4):
            q = posed(v, k, w, J, c, i); l = np.linalg.norm(q[e[:, 0]] - q[e[:, 1]], axis=1); worst = max(worst, float(((l > 3 * l0) & (l - l0 > 0.02 * H)).mean()))
        out[n] = round(100 * worst, 2)
    return out

def preview(path, v, f, k, w, J, C):
    """The joints on the model, then a step of walk and run and the wave."""
    from PIL import Image, ImageDraw
    size, H = 420, np.ptp(v[:, 1]); shown = [(v, "joints", 0), (posed(v, k, w, J, C["walk"], 6), "walk", 55), (posed(v, k, w, J, C["run"], 6), "run", 55), (posed(v, k, w, J, C["wave"], 14), "wave", 0)]
    out = Image.new("RGB", (size * len(shown), size), (34, 36, 42)); dr = ImageDraw.Draw(out); ctr = (v.min(0) + v.max(0)) / 2; ext = np.abs(v - ctr).max() * 1.25
    for n, (q, name, turn) in enumerate(shown):
        a = np.radians(turn); R = np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]])
        t = q[f]; nr = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) @ R.T; nr /= np.linalg.norm(nr, axis=1, keepdims=True) + 1e-12
        p = (samples(q, f, 200000) - ctr) @ R.T; r = np.random.default_rng(1); area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        i = r.choice(len(f), 200000, p=area / area.sum()); sh = (70 + 150 * np.clip(nr[i] @ [0.3, 0.5, 0.8], 0, 1)).astype(np.uint8)       # (the same triangles samples() drew)
        px = lambda c: ((c[..., 0] / ext + 1) / 2 * (size - 1), (1 - c[..., 1] / ext) / 2 * (size - 1)); x, y = (c.astype(int).clip(0, size - 1) for c in px(p))
        o = np.argsort(p[:, 2]); im = np.asarray(out).copy(); im[y[o], x[o] + n * size] = sh[o, None]; out = Image.fromarray(im); dr = ImageDraw.Draw(out)
        if name == "joints":
            P2 = {j: tuple(map(float, px((J[j] - ctr) @ R.T))) for j in [*NAMES, *ENDS.values()]}
            for j in NAMES: dr.line([P2[j], P2[ENDS[j]]], fill=(255, 170, 60), width=2)
            for j in NAMES: X_, Y_ = P2[j]; dr.ellipse([X_ - 3, Y_ - 3, X_ + 3, Y_ + 3], fill=(90, 220, 255))
        dr.text((n * size + 8, 6), name, fill=(230, 230, 230))
    out.save(path)

def rig(src, dst, given=None, picture=None):
    t0 = time.time(); g = Glb(src)
    if g.j.get("skins"): refuse("this model already has bones: rig the one it was made from")
    if any("KHR_draco" in e or "meshopt" in e for e in g.j.get("extensionsRequired", [])): refuse("this model is compressed: export it without compression")
    ps = parts(g); V, F, n = [], [], 0; progress("finding the joints")
    for _, p, M in ps:
        x = g.read(p["attributes"]["POSITION"]).astype(float) @ M[:3, :3].T + M[:3, 3]; V.append(x)
        F.append((g.read(p["indices"]).reshape(-1, 3).astype(int) if "indices" in p else np.arange(len(x)).reshape(-1, 3)) + n); n += len(x)
    v, f = np.concatenate(V), np.concatenate(F); J, notes, H = fit(v, f)
    for name, at in (given or {}).items():
        if name not in PARENT: refuse(f"no joint named {name} (have: {', '.join(NAMES)})")
        J[name] = np.array(at, float)
    progress("weights"); scale = H * 1e-5                # the same point split for UVs gets the same weights
    _, first, inv = np.unique(np.round(v / scale).astype(np.int64), axis=0, return_index=True, return_inverse=True); inv = inv.reshape(-1)
    fw = inv[f]; fw = fw[(fw[:, 0] != fw[:, 1]) & (fw[:, 1] != fw[:, 2]) & (fw[:, 0] != fw[:, 2])]; k, w = weights(v[first], fw, J, H); K, W = k[inv], w[inv]
    progress("animation"); C = clips(J, H); at = 0; prims = []
    for _, p, M in ps:
        c = len(V[len(prims)]); a = dict(p["attributes"]); s = slice(at, at + c); at += c
        if not np.allclose(M, np.eye(4)):                 # a skinned mesh ignores its node's place: put it in the points
            a["POSITION"] = g.add(v[s].astype(np.float32), "VEC3", 34962, True)
            if "NORMAL" in a:
                q = g.read(a["NORMAL"]) @ np.linalg.inv(M[:3, :3]); a["NORMAL"] = g.add((q / (np.linalg.norm(q, axis=1, keepdims=True) + 1e-12)).astype(np.float32), "VEC3", 34962)
            a.pop("TANGENT", None)
        a |= {"JOINTS_0": g.add(K[s], "VEC4", 34962), "WEIGHTS_0": g.add(W[s], "VEC4", 34962)}; prims.append(p | {"attributes": a})
    j = g.j; j["meshes"] = [{"name": "Body", "primitives": prims}]
    nodes = [{"name": m, "translation": (J[m] - J[PARENT[m]] if PARENT[m] else J[m]).tolist()} | ({"children": [i for i, c in enumerate(NAMES) if PARENT[c] == m]} if m in PARENT.values() else {}) for m in NAMES]
    inv_bind = np.zeros((len(NAMES), 16), np.float32)
    for i, m in enumerate(NAMES): B = np.eye(4); B[:3, 3] = -J[m]; inv_bind[i] = B.T.reshape(-1)
    b = len(NAMES); j["nodes"] = [*nodes, {"name": "Character", "mesh": 0, "skin": 0}, {"name": "Armature", "children": [0]}]
    j["skins"] = [{"name": "Armature", "joints": list(range(b)), "inverseBindMatrices": g.add(inv_bind, "MAT4"), "skeleton": 0}]
    j["scenes"], j["scene"], j["animations"] = [{"nodes": [b + 1, b]}], 0, []
    for name, (t, R, hip) in C.items():
        T = g.add(t[:, None], "SCALAR", bounds=True); ch, sa = [], []
        for m, q in [*R.items(), ("Hips", hip)]:
            move = q is hip; sa.append({"input": T, "output": g.add(q, "VEC3" if move else "VEC4"), "interpolation": "LINEAR"})
            ch.append({"sampler": len(sa) - 1, "target": {"node": NAMES.index(m), "path": "translation" if move else "rotation"}})
        j["animations"].append({"name": name, "channels": ch, "samplers": sa})
    g.save(dst)
    if picture: progress("preview"); preview(picture, v, f, K, W, J, C)
    tear = torn(v[first], fw, k, w, J, C, H); bad = [m for m, x in tear.items() if x > 0.15]
    if bad: notes.append(f"parts of the surface stretch in {', '.join(bad)}: look at the preview; correcting joints can help, very bulky or shaggy shapes don't rig well")
    info = {"stretched_percent": tear, "joints": {m: np.round(J[m], 4).tolist() for m in NAMES}, "clips": {m: round(float(c[0][-1]), 2) for m, c in C.items()}, "notes": notes}
    print("RIG " + json.dumps(info)); [print("note: " + x) for x in notes]
    print(f"rigged {dst}: {len(NAMES)} bones, clips {', '.join(C)} ({time.time() - t0:.0f}s)", flush=True); return info

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("model"); ap.add_argument("out"); ap.add_argument("--joints", default=""); ap.add_argument("--preview")
    a = ap.parse_args(); rig(a.model, a.out, json.loads(a.joints) if a.joints else None, a.preview)
