"""Writes a binary FBX 7.4 file: static meshes with UVs, normals, one material and its textures inside the file.

Made for game engines: Y up, front +Z, metres (stored as centimetres, FBX's own unit). Meshes keep their names, so
Unity sees Name_LOD0, Name_LOD1... as one LOD group and Unreal takes UCX_Name_00 as the collision of Name.
Bones and animation are not written: use the .glb for rigged models.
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
    kind = {"float64": b"d", "int32": b"i"}[v.dtype.name]; raw = v.tobytes(); z = zlib.compress(raw, 1)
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

def _mesh(i, name, m):
    v = np.asarray(m.vertices, np.float64) * 100; f = np.asarray(m.faces, np.int32); idx = f.copy(); idx[:, 2] = -idx[:, 2] - 1
    n = np.asarray(m.vertex_normals, np.float64)[f].reshape(-1)
    kids = [N("Properties70"), N("GeometryVersion", 124), N("Vertices", v.reshape(-1)), N("PolygonVertexIndex", idx.reshape(-1).astype(np.int32)),
            N("LayerElementNormal", 0, kids=[N("Version", 101), N("Name", ""), N("MappingInformationType", "ByPolygonVertex"), N("ReferenceInformationType", "Direct"), N("Normals", n)])]
    layer = [N("Version", 100), N("LayerElement", kids=[N("Type", "LayerElementNormal"), N("TypedIndex", 0)])]
    uv = getattr(m.visual, "uv", None)
    if uv is not None:
        kids += [N("LayerElementUV", 0, kids=[N("Version", 101), N("Name", "UVMap"), N("MappingInformationType", "ByPolygonVertex"), N("ReferenceInformationType", "IndexToDirect"),
                                               N("UV", np.asarray(uv, np.float64).reshape(-1)), N("UVIndex", f.reshape(-1).astype(np.int32))]),
                 N("LayerElementMaterial", 0, kids=[N("Version", 101), N("Name", ""), N("MappingInformationType", "AllSame"), N("ReferenceInformationType", "IndexToDirect"), N("Materials", np.zeros(1, np.int32))])]
        layer += [N("LayerElement", kids=[N("Type", t), N("TypedIndex", 0)]) for t in ("LayerElementUV", "LayerElementMaterial")]
    return N("Geometry", I64(i), name_of(name, "Geometry"), "Mesh", kids=kids + [N("Layer", 0, kids=layer)])

def write(path, meshes, textures=None, material="Material"):
    """meshes: [(name, trimesh mesh)]. textures: {"DiffuseColor" | "NormalMap" | "ShininessExponent"...: (file name, png bytes)},
    put on every mesh that has UVs."""
    ids = iter(range(1000001, 2**40)); objs, links = [], []; new = lambda: next(ids)
    link = lambda a, b, prop=None: links.append(N("C", "OP" if prop else "OO", I64(a), I64(b), *([prop] if prop else [])))
    mat = new() if textures is not None else None
    for name, m in meshes:
        g, o = new(), new(); objs += [_mesh(g, name, m), N("Model", I64(o), name_of(name, "Model"), "Mesh", kids=[N("Version", 232),
            props(P("DefaultAttributeIndex", "int", "Integer", "", 0), P("InheritType", "enum", "", "", 1)), N("Shading", True), N("Culling", "CullingOff")])]
        link(o, 0); link(g, o)
        if mat and getattr(m.visual, "uv", None) is not None: link(mat, o)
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
             P("UnitScaleFactor", "double", "Number", "", 1.0), P("OriginalUnitScaleFactor", "double", "Number", "", 1.0))]),
           N("Documents", kids=[N("Count", 1), N("Document", I64(999), "Scene", "Scene", kids=[N("Properties70"), N("RootNode", I64(0))])]), N("References"),
           N("Definitions", kids=[N("Version", 100), N("Count", 1 + len(objs)), N("ObjectType", "GlobalSettings", kids=[N("Count", 1)]), *(N("ObjectType", k, kids=[N("Count", c)]) for k, c in count.items())]),
           N("Objects", kids=objs), N("Connections", kids=links)]
    out = io.BytesIO(); out.write(HEAD + struct.pack("<I", VERSION))
    for n in top: _write(out, n)
    out.write(b"\0" * 13 + FOOT_ID + b"\0" * 4); out.write(b"\0" * (16 - out.tell() % 16)); out.write(struct.pack("<I", VERSION) + b"\0" * 120 + FOOT_END)
    with open(path, "wb") as fh: fh.write(out.getvalue())
