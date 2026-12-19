"""Seamless material maps from one tileable colour image.

  python material.py basecolor.png outdir/name [--normal-strength 4] [--roughness 0.8]

Writes  name_basecolor.png  name_height.png  name_normal.png (OpenGL / glTF, green up)
        name_roughness.png  name_ao.png  name_tiled.png (2x2 tile check)  name_preview.glb
Every filter wraps around the edges, so the maps tile exactly like the colour image.
"""
import argparse, json, os, time
import numpy as np
from PIL import Image
import trimesh


def progress(stage):
    print("@@" + json.dumps({"stage": stage}), flush=True)


def blur(a, sigma):
    """Gaussian blur with wrap-around edges (FFT), so seams stay invisible."""
    if sigma <= 0: return a
    h, w = a.shape
    fy = np.fft.fftfreq(h)[:, None]; fx = np.fft.fftfreq(w)[None, :]
    g = np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))
    return np.real(np.fft.ifft2(np.fft.fft2(a) * g))


def norm01(a):
    lo, hi = np.percentile(a, 1), np.percentile(a, 99)
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1)


def make_maps(base, strength, rough_base):
    rgb = np.asarray(base.convert("RGB"), np.float32) / 255.0
    lum = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    h, w = lum.shape
    # height: mid-frequency detail (bright = raised), large shading gradients removed
    s = max(h, w) / 1024
    height = norm01(blur(lum, 1.0 * s) - blur(lum, 48 * s) * 0.85)
    # normal from the height's slopes, wrapping at the edges
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.5
    k = strength * 8.0 * s
    n = np.stack([-dx * k, dy * k, np.ones_like(height)], -1)   # +Y up in the image = green
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    # ambient occlusion: how far each point sits below its surroundings
    ao = np.clip(1.0 - np.maximum(blur(height, 6 * s) - height, 0) * 3.0, 0, 1)
    # roughness: recesses and dark areas rougher, raised/bright areas a little smoother
    detail = np.abs(lum - blur(lum, 4 * s))
    rough = np.clip(rough_base + 0.25 * (0.5 - height) + 0.15 * (0.5 - lum) + detail, 0.2, 1.0)
    return height, n, ao, rough


def to_img(a):
    a = np.asarray(a)
    return Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8))


def preview_glb(path, base, normal, orm, tiles=2):
    """A 2 m square with the material repeated tiles x tiles, for the 3D viewer."""
    v = np.array([[-1, 0, -1], [1, 0, -1], [1, 0, 1], [-1, 0, 1]], float)
    f = np.array([[0, 2, 1], [0, 3, 2]])
    uv = np.array([[0, tiles], [tiles, tiles], [tiles, 0], [0, 0]], float)
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=base, normalTexture=normal,
                                              metallicRoughnessTexture=orm, metallicFactor=1.0, roughnessFactor=1.0)
    m = trimesh.Trimesh(v, f, visual=trimesh.visual.TextureVisuals(uv=uv, material=mat), process=False)
    m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))   # stand it up, facing +Z
    m.export(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("basecolor"); ap.add_argument("prefix")
    ap.add_argument("--normal-strength", type=float, default=4.0)
    ap.add_argument("--roughness", type=float, default=0.8)
    a = ap.parse_args()
    t0 = time.time(); progress("material maps")
    base = Image.open(a.basecolor).convert("RGB")
    height, n, ao, rough = make_maps(base, a.normal_strength, a.roughness)
    p = a.prefix
    out = {}
    if os.path.abspath(a.basecolor) != os.path.abspath(p + "_basecolor.png"): base.save(p + "_basecolor.png")
    out["basecolor"] = p + "_basecolor.png"
    to_img(height).save(p + "_height.png"); out["height"] = p + "_height.png"
    nimg = to_img(n * 0.5 + 0.5); nimg.save(p + "_normal.png"); out["normal"] = p + "_normal.png"
    to_img(rough).save(p + "_roughness.png"); out["roughness"] = p + "_roughness.png"
    to_img(ao).save(p + "_ao.png"); out["ao"] = p + "_ao.png"
    w, h = base.size
    tiled = Image.new("RGB", (w * 2, h * 2))
    for i in range(2):
        for j in range(2): tiled.paste(base, (i * w, j * h))
    tiled.resize((w, h), Image.LANCZOS).save(p + "_tiled.png"); out["tiled"] = p + "_tiled.png"
    orm = np.stack([ao, rough, np.zeros_like(rough)], -1)         # glTF: R = occlusion, G = roughness, B = metal
    preview_glb(p + "_preview.glb", base, nimg, to_img(orm)); out["preview"] = p + "_preview.glb"
    print("@@" + json.dumps({"stage": "done", "files": out}), flush=True)
    print(f"material maps for {os.path.basename(p)} in {time.time()-t0:.1f}s", flush=True)
