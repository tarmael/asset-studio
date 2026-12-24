"""Turns an uploaded 3D file into the .glb the studio works with.

  python importmesh.py FILE OUT.glb [--up y|z] [--front +z|-z|+x|-x] [--height METRES]

Takes .glb, .gltf, .obj, .stl, .ply, .off, .3mf, or a .zip with one of them and its textures. A .glb that needs no turning or
scaling is kept byte for byte, with its bones, clips and materials. Files a model names may only be the ones next to it.
"""
import argparse, json, os, shutil, sys, tempfile, zipfile
import numpy as np, trimesh
from finish3d import progress

KINDS = (".glb", ".gltf", ".obj", ".stl", ".ply", ".off", ".3mf")
MOST_FACES, MOST_BYTES = 5_000_000, 2 << 30
def refuse(why): print(why, flush=True); sys.exit(3)

class NextTo(trimesh.resolvers.Resolver):
    """Reads textures and buffers beside the model, never anywhere else on the disk."""
    def __init__(self, d): self.d = os.path.realpath(d)
    def get(self, name):
        p = os.path.realpath(os.path.join(self.d, str(name).strip().replace("\\", "/")))
        if not p.startswith(self.d + os.sep) or not os.path.isfile(p): raise FileNotFoundError(f"{os.path.basename(str(name))} is missing")
        with open(p, "rb") as f: return f.read()
    def keys(self): return os.listdir(self.d)
    def namespaced(self, namespace): return NextTo(os.path.join(self.d, namespace))
    def write(self, name, data): raise ValueError("read only")

def unpack(path, d):
    """The one model in a .zip, unpacked with everything beside it."""
    try: z = zipfile.ZipFile(path); infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
    except zipfile.BadZipFile: refuse("that .zip can't be read")
    if len(infos) > 2000 or sum(i.file_size for i in infos) > MOST_BYTES: refuse("that .zip is too big once unpacked")
    try:
        for i in infos: z.extract(i, d)                          # (extract drops drive letters, leading slashes and "..")
    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as e: refuse(f"that .zip can't be unpacked: {e}")
    got = [os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs if f.lower().endswith(KINDS)]
    if not got: refuse(f"no 3D model in that .zip (looked for {', '.join(KINDS)})")
    if len(got) > 1: refuse("there is more than one model in that .zip: " + ", ".join(sorted(map(os.path.basename, got))[:8]))
    return got[0]

def main(a):
    with tempfile.TemporaryDirectory() as d:
        src = a.file; ext = os.path.splitext(src)[1].lower(); progress("reading the file")
        if ext == ".zip": src = unpack(src, d); ext = os.path.splitext(src)[1].lower()
        if ext == ".fbx" or ext == ".blend": refuse(f"{ext} files can't be read here: open it in Blender and export it as glTF Binary (.glb)")
        if ext not in KINDS: refuse(f"not a 3D file the studio knows (it takes {', '.join(KINDS)} and .zip)")
        try:
            with open(src, "rb") as f: s = trimesh.load_scene(f, file_type=ext[1:], resolver=NextTo(os.path.dirname(src)), **({"process": False} if ext in (".glb", ".gltf") else {}))
        except Exception as e: refuse(f"this file can't be read: {str(e)[:200] or type(e).__name__}" + (" (compressed .glb files don't work: export it without compression)" if ext in (".glb", ".gltf") else ""))
        s.geometry = {k: g for k, g in s.geometry.items()}; meshes = [g for g in s.geometry.values() if isinstance(g, trimesh.Trimesh) and len(g.faces)]
        if not meshes: refuse("there are no surfaces in this file" + (" (only points)" if s.geometry else ""))
        faces = sum(len(g.faces) for g in meshes)
        if faces > MOST_FACES: refuse(f"{faces:,} faces is too many (at most {MOST_FACES:,}): reduce it first")
        if not np.isfinite(s.bounds).all() or np.ptp(s.bounds, 0).max() <= 0: refuse("the model has no size")
        turn = np.eye(4)
        if a.up == "z": turn = trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0])
        deg = {"+z": 0, "-z": 180, "+x": -90, "-x": 90}[a.front]                                       # its front, as it is with up already up
        if deg: turn = trimesh.transformations.rotation_matrix(np.radians(deg), [0, 1, 0]) @ turn
        bones = False
        if ext == ".glb": from package3d import is_rigged; bones = is_rigged(src)
        moved = a.up == "z" or deg or a.height
        if bones and moved: refuse("a model with bones is taken as it is: leave Up, Front and Height alone")
        if ext == ".glb" and not moved: shutil.copyfile(src, a.out)
        else:
            s.apply_transform(turn)
            if a.height:
                k = a.height / max(np.ptp(s.bounds, 0)[1], 1e-9); lo, hi = s.bounds; M = np.eye(4); M[:3, :3] *= k; M[:3, 3] = -np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]) * k; s.apply_transform(M)
            s.export(a.out, file_type="glb")
        look = any(getattr(g.visual, "kind", None) == "vertex" or any(getattr(getattr(g.visual, "material", None), k, None) is not None for k in ("image", "baseColorTexture")) for g in meshes)
        info = {"faces": faces, "size_m": [round(float(x), 4) for x in np.ptp(s.bounds, 0)], "rigged": bones, "textured": look, "notes": []}
        if bones:
            from rig import Glb; info["clips"] = [c.get("name") or f"Clip{i + 1}" for i, c in enumerate(Glb(a.out).j.get("animations", []))]
        if max(info["size_m"]) > 100: info["notes"].append(f"it is {max(info['size_m']):.0f} m across: it was probably made in centimetres or millimetres. Upload it again with a height")
        print("IMPORT " + json.dumps(info), flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("out"); ap.add_argument("--up", choices=["y", "z"], default="y")
    ap.add_argument("--front", choices=["+z", "-z", "+x", "-x"], default="+z"); ap.add_argument("--height", type=float, default=0); main(ap.parse_args())
