"""Writes a binary FBX 7.4 file: meshes with UVs, normals, one material and its textures inside the file, and for a
character its bones, weights and clips (skinned.py reads them from the .glb). Pairs of triangles that were a quad
(remesh.py) are written as that quad.

Made for game engines: Y up, front +Z, metres (stored as centimetres, FBX's own unit). Meshes keep their names, so
Unity sees Name_LOD0, Name_LOD1... as one LOD group and Unreal takes UCX_Name_00 as the collision of Name.
"""
import io, struct, zlib
import numpy as np

HEAD = b"Kaydara FBX Binary  \x00\x1a\x00"
VERSION = 7400
FILE_ID = b"\x28\xb3\x2a\xeb\xb6\x24\xcc\xc2\xbf\xc8\xb0\x2a\xa9\x2b\xfc\xf1"
TIME_ID = b"1970-01-01 10:00:00:000"
FOOT_ID = b"\xfa\xbc\xab\x09\xd0\xc8\xd4\x66\xb1\x76\xfb\x83\x1c\xf7\x26\x7e"
FOOT_END = b"\xf8\x5a\x8c\x6a\xde\xf5\xd9\x7e\xec\xe9\x0c\xe3\x75\x8f\x29\x0b"

class I64(int): pass              # an object id

def _prop(v):
    if isinstance(v, I64): return b"L" + struct.pack("<q", v)
    if isinstance(v, bool): return b"C" + struct.pack("<?", v)
    if isinstance(v, int): return b"I" + struct.pack("<i", v)
    if isinstance(v, float): return b"D" + struct.pack("<d", v)
    if isinstance(v, str): v = v.encode(); return b"S" + struct.pack("<I", len(v)) + v
    if isinstance(v, bytes): return b"R" + struct.pack("<I", len(v)) + v
    kind = {"float64": b"d", "int32": b"i", "float32": b"f", "int64": b"l"}[v.dtype.name]; raw = v.tobytes(); z = zlib.compress(raw, 1)
    return kind + struct.pack("<III", v.size, 1, len(z)) + z

def N(name, *props, kids=()): return (name, props, list(kids))

def _write(out, node, last_level=False):
    name, props, kids = node; start = out.tell(); data = [_prop(p) for p in props]
    out.write(b"\0" * 12 + struct.pack("<B", len(name)) + name.encode()); [out.write(d) for d in data]
    if kids or not props:
        for k in kids: _write(out, k)
        out.write(b"\0" * 13)
    end = out.tell(); out.seek(start); out.write(struct.pack("<III", end, len(data), sum(map(len, data)))); out.seek(end)

def P(name, kind, label, flags, *v): return N("P", name, kind, label, flags, *v)
def props(*p): return N("Properties70", kids=p)
def name_of(name, cls): return f"{name}\x00\x01{cls}"

def quads(f, same):
    """(quads, triangles) of a mesh. A quad is stored as two triangles in a row, a b c and a c d; same[i] is the point that
    corner i sits on. Nearly all must pair up, or they are ordinary triangles that happen to be neighbours."""
    n = len(f) // 2; a, b = f[:2 * n:2], f[1:2 * n:2]; g = same[f]; ga, gb = g[:2 * n:2], g[1:2 * n:2]
    if not n or ((ga[:, 0] == gb[:, 0]) & (ga[:, 2] == gb[:, 1])).mean() < 0.9: return np.zeros((0, 4), int), f
    ok = (a[:, 0] == b[:, 0]) & (a[:, 2] == b[:, 1])                        # (not when a texture seam runs across it)
    return np.c_[a[ok], b[ok][:, 2]], np.concatenate([a[~ok], b[~ok], f[2 * n:]])

def _mesh(i, name, m):
    """(the Geometry node, the point each vertex of m became): vertices split for the texture are one point again."""
    f = np.asarray(m.faces, np.int64); v, first, inv = np.unique(np.asarray(m.vertices, np.float64), axis=0, return_index=True, return_inverse=True); inv = inv.reshape(-1)
    q, t = quads(f, inv); corner = np.concatenate([q.reshape(-1), t.reshape(-1)]); idx = inv[corner].astype(np.int32); last = np.r_[np.arange(3, q.size, 4), q.size + np.arange(2, t.size, 3)].astype(int)
    idx[last] = -idx[last] - 1; n = np.asarray(m.vertex_normals, np.float64)[corner].reshape(-1)
    kids = [N("Properties70"), N("GeometryVersion", 124), N("Vertices", v.reshape(-1) * 100), N("PolygonVertexIndex", idx),
            N("LayerElementNormal", 0, kids=[N("Version", 101), N("Name", ""), N("MappingInformationType", "ByPolygonVertex"), N("ReferenceInformationType", "Direct"), N("Normals", n)])]
    layer = [N("Version", 100), N("LayerElement", kids=[N("Type", "LayerElementNormal"), N("TypedIndex", 0)])]
    uv = getattr(m.visual, "uv", None)
    if uv is not None:
        kids += [N("LayerElementUV", 0, kids=[N("Version", 101), N("Name", "UVMap"), N("MappingInformationType", "ByPolygonVertex"), N("ReferenceInformationType", "IndexToDirect"),
                                               N("UV", np.asarray(uv, np.float64).reshape(-1)), N("UVIndex", corner.astype(np.int32))]),
                 N("LayerElementMaterial", 0, kids=[N("Version", 101), N("Name", ""), N("MappingInformationType", "AllSame"), N("ReferenceInformationType", "IndexToDirect"), N("Materials", np.zeros(1, np.int32))])]
        layer += [N("LayerElement", kids=[N("Type", t), N("TypedIndex", 0)]) for t in ("LayerElementUV", "LayerElementMaterial")]
    return N("Geometry", I64(i), name_of(name, "Geometry"), "Mesh", kids=kids + [N("Layer", 0, kids=layer)]), first

TICKS = 46186158000                 # FBX's clock, per second
def _cm(M): M = np.array(M, np.float64); M[..., :3, 3] *= 100; return M
def _flat(M): return M.T.reshape(-1).copy()

def _bones(s, new, link):
    """Objects for the bones; returns (objects, the id of each bone)."""
    objs, ids = [], [new() for _ in s["names"]]; rest = _cm(s["rest"])
    from skinned import split
    for i, name in enumerate(s["names"]):
        a = new(); T, E, S = (x[0] for x in split(rest[i][None]))
        objs += [N("NodeAttribute", I64(a), name_of(name, "NodeAttribute"), "LimbNode", kids=[props(P("Size", "double", "Number", "", 1.0)), N("TypeFlags", "Skeleton")]),
                 N("Model", I64(ids[i]), name_of(name, "Model"), "LimbNode", kids=[N("Version", 232), props(P("RotationActive", "bool", "", "", 1), P("InheritType", "enum", "", "", 1),
                     P("Lcl Translation", "Lcl Translation", "", "A", *map(float, T)), P("Lcl Rotation", "Lcl Rotation", "", "A", *map(float, E)), P("Lcl Scaling", "Lcl Scaling", "", "A", *map(float, S))),
                     N("Shading", True), N("Culling", "CullingOff")])]
        link(a, ids[i]); link(ids[i], 0 if s["parent"][i] is None else ids[s["parent"][i]])
    return objs, ids

def _skin(name, geo, first, J, W, s, bones, new, link):
    sk = new(); objs = [N("Deformer", I64(sk), name_of(name, "Deformer"), "Skin", kids=[N("Version", 101), N("Link_DeformAcuracy", 50.0)])]; link(sk, geo); J, W = J[first], W[first]
    for i, bone in enumerate(s["names"]):
        w = np.where(J == i, W, 0).sum(1); at = np.nonzero(w > 1e-5)[0]
        if not len(at): continue
        c = new(); B = _cm(s["bind"][i])
        objs.append(N("Deformer", I64(c), name_of(bone, "SubDeformer"), "Cluster", kids=[N("Version", 100), N("UserData", "", ""), N("Indexes", at.astype(np.int32)), N("Weights", w[at].astype(np.float64)),
                                                                                     N("Transform", _flat(np.linalg.inv(B))), N("TransformLink", _flat(B))]))
        link(c, sk); link(bones[i], c)
    return objs

def _clips(s, bones, new, link):
    objs, takes = [], []
    for name, (t, moves) in s["clips"].items():
        st, la = new(), new(); key = np.round(t * TICKS).astype(np.int64); end = I64(int(key[-1])); time = lambda k, v: P(k, "KTime", "Time", "", v)
        objs += [N("AnimationStack", I64(st), name_of(name, "AnimStack"), "", kids=[props(time("LocalStart", I64(0)), time("LocalStop", end), time("ReferenceStart", I64(0)), time("ReferenceStop", end))]),
                 N("AnimationLayer", I64(la), name_of(name, "AnimLayer"), "")]; link(la, st)
        takes.append(N("Take", name, kids=[N("FileName", name + ".tak"), N("LocalTime", I64(0), end), N("ReferenceTime", I64(0), end)]))
        for b, (T, E, S) in moves.items():
            for short, prop, x in (("T", "Lcl Translation", T * 100), ("R", "Lcl Rotation", E), ("S", "Lcl Scaling", S)):
                if short == "S" and np.abs(x - x[0]).max() < 1e-5: continue
                n = new(); objs.append(N("AnimationCurveNode", I64(n), name_of(short, "AnimCurveNode"), "", kids=[props(*(P("d|" + a, "Number", "", "A", float(x[0, k])) for k, a in enumerate("XYZ")))])); link(n, la); link(n, bones[b], prop)
                for k, a in enumerate("XYZ"):
                    c = new(); link(c, n, "d|" + a)                      # (24836: straight lines between the keys)
                    objs.append(N("AnimationCurve", I64(c), name_of("", "AnimCurve"), "", kids=[N("Default", float(x[0, k])), N("KeyVer", 4008), N("KeyTime", key), N("KeyValueFloat", x[:, k].astype(np.float32)),
                        N("KeyAttrFlags", np.array([24836], np.int32)), N("KeyAttrDataFloat", np.zeros(4, np.float32)), N("KeyAttrRefCount", np.array([len(key)], np.int32))]))
    return objs, takes

def write(path, meshes, textures=None, material="Material", bones=None):
    """meshes: [(name, trimesh mesh)], or [(name, mesh, (bones, weights) per vertex)] with bones = skinned.read(). textures: {"DiffuseColor" | "NormalMap" | "ShininessExponent"...: (file name, png bytes)},
    put on every mesh that has UVs."""
    ids = iter(range(1000001, 2**40)); objs, links = [], []; new = lambda: next(ids)
    link = lambda a, b, prop=None: links.append(N("C", "OP" if prop else "OO", I64(a), I64(b), *([prop] if prop else [])))
    mat = new() if textures is not None else None
    limbs, takes, pose = [], [], []
    if bones: o_, limbs = _bones(bones, new, link); objs += o_; pose = [(b, _cm(bones["bind"][i])) for i, b in enumerate(limbs)]
    for name, m, *worn in meshes:
        g, o = new(), new(); geo, first = _mesh(g, name, m); objs += [geo, N("Model", I64(o), name_of(name, "Model"), "Mesh", kids=[N("Version", 232),
            props(P("DefaultAttributeIndex", "int", "Integer", "", 0), P("InheritType", "enum", "", "", 1)), N("Shading", True), N("Culling", "CullingOff")])]
        link(o, 0); link(g, o)
        if mat and getattr(m.visual, "uv", None) is not None: link(mat, o)
        if bones and worn: objs += _skin(name, g, first, *worn[0], bones, limbs, new, link); pose.append((o, np.eye(4)))
    if bones:
        objs.append(N("Pose", I64(new()), name_of("BindPose", "Pose"), "BindPose", kids=[N("Type", "BindPose"), N("Version", 100), N("NbPoseNodes", len(pose)), *(N("PoseNode", kids=[N("Node", I64(i)), N("Matrix", _flat(M))]) for i, M in pose)]))
        o_, takes = _clips(bones, limbs, new, link); objs += o_
    if mat:
        objs.append(N("Material", I64(mat), name_of(material, "Material"), "", kids=[N("Version", 102), N("ShadingModel", "phong"), N("MultiLayer", 0),
            props(P("DiffuseColor", "Color", "", "A", 1.0, 1.0, 1.0), P("DiffuseFactor", "Number", "", "A", 1.0), P("SpecularFactor", "Number", "", "A", 0.0))]))
        for slot, (fname, data) in textures.items():
            t, vid = new(), new(); stem = fname.rsplit(".", 1)[0]
            objs += [N("Video", I64(vid), name_of(stem, "Video"), "Clip", kids=[N("Type", "Clip"), props(P("Path", "KString", "XRefUrl", "", fname)), N("UseMipMap", 0),
                                                                         N("Filename", fname), N("RelativeFilename", fname), N("Content", data)]),
                     N("Texture", I64(t), name_of(stem, "Texture"), "", kids=[N("Type", "TextureVideoClip"), N("Version", 202), N("TextureName", name_of(stem, "Texture")),
                        props(P("UseMaterial", "bool", "", "", 1)), N("Media", name_of(stem, "Video")), N("FileName", fname), N("RelativeFilename", fname)])]
            link(vid, t); link(t, mat, slot)
    count = {}
    for o in objs: count[o[0]] = count.get(o[0], 0) + 1
    top = [N("FBXHeaderExtension", kids=[N("FBXHeaderVersion", 1003), N("FBXVersion", VERSION), N("EncryptionType", 0),
             N("CreationTimeStamp", kids=[N(k, x) for k, x in (("Version", 1000), ("Year", 1970), ("Month", 1), ("Day", 1), ("Hour", 10), ("Minute", 0), ("Second", 0), ("Millisecond", 0))]), N("Creator", "Asset Studio")]),
           N("FileId", FILE_ID), N("CreationTime", TIME_ID.decode()), N("Creator", "Asset Studio"),
           N("GlobalSettings", kids=[N("Version", 1000), props(*(P(k, "int", "Integer", "", x) for k, x in (("UpAxis", 1), ("UpAxisSign", 1), ("FrontAxis", 2), ("FrontAxisSign", 1), ("CoordAxis", 0), ("CoordAxisSign", 1))),
             P("UnitScaleFactor", "double", "Number", "", 1.0), P("OriginalUnitScaleFactor", "double", "Number", "", 1.0), P("TimeMode", "enum", "", "", 6))]),
           N("Documents", kids=[N("Count", 1), N("Document", I64(999), "Scene", "Scene", kids=[N("Properties70"), N("RootNode", I64(0))])]), N("References"),
           N("Definitions", kids=[N("Version", 100), N("Count", 1 + len(objs)), N("ObjectType", "GlobalSettings", kids=[N("Count", 1)]), *(N("ObjectType", k, kids=[N("Count", c)]) for k, c in count.items())]),
           N("Objects", kids=objs), N("Connections", kids=links), *([N("Takes", kids=[N("Current", ""), *takes])] if takes else [])]
    out = io.BytesIO(); out.write(HEAD + struct.pack("<I", VERSION))
    for n in top: _write(out, n)
    out.write(b"\0" * 13 + FOOT_ID + b"\0" * 4); out.write(b"\0" * (16 - out.tell() % 16)); out.write(struct.pack("<I", VERSION) + b"\0" * 120 + FOOT_END)
    with open(path, "wb") as fh: fh.write(out.getvalue())
