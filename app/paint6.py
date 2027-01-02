"""Texture a mesh with Kandinsky3D-tex: six painted views (front, right, back, left, top, bottom) baked onto the model,
your own pictures on top of them wherever they show the surface.

  python paint6.py in.glb out.glb --front f.png [--back b.png --left l.png --right r.png] [--use-refs all|front|none]

Nothing of Hunyuan3D is used here, on purpose: it may not be imported, or what this makes can't be sold in the EU, the UK
and South Korea any more. The renderer, the baker and the transformer below are the studio's own; the model is Apache-2.0.

The transformer (6B) is streamed: as many layers as fit stay on the card, the rest wait in memory in half precision.
What is finished is kept in <out>_views/, so a second try goes on after the last painted step.
"""
import argparse, glob, hashlib, json, math, os, random, sys, time
import numpy as np, trimesh
from numba import njit
from PIL import Image
from scipy.ndimage import binary_dilation, binary_erosion, binary_fill_holes, binary_opening, distance_transform_edt, find_objects, gaussian_filter, label, map_coordinates, maximum_filter, minimum_filter
from scipy.spatial import cKDTree
import plat
from finish3d import load_mesh, progress

R = 512                         # a painted view is this many pixels; the model was made for it
# right, up, towards the camera, in the model's own frame (x = front, z = up): the order its makers' cameras have
CAM = np.array([[(0,1,0),(0,0,1),(1,0,0)], [(-1,0,0),(0,0,1),(0,1,0)], [(0,-1,0),(0,0,1),(-1,0,0)], [(1,0,0),(0,0,1),(0,-1,0)], [(-1,0,0),(0,-1,0),(0,0,1)], [(-1,0,0),(0,1,0),(0,0,-1)]], float)
SIDE = {"front": 0, "back": 2, "left": 1, "right": 3}      # your pictures -> the camera that sees that side (left = the model's own left)
t0 = time.time()
def say(*a): print(f"[{time.time() - t0:5.0f}s]", *a, flush=True)
def refuse(why): print(why, flush=True); sys.exit(3)          # (3: the studio doesn't try again, it won't help)

# ---------------------------------------------------------------- drawing the mesh
@njit(cache=False)
def raster(p, f, w, h):
    """p: x, y, closeness of every vertex. -> the nearest face of every pixel (-1: none), its weights, its closeness."""
    fid = np.full((h, w), -1, np.int32); z = np.full((h, w), -np.inf); B = np.zeros((h, w, 3), np.float32)
    for i in range(len(f)):
        a, b, c = p[f[i, 0]], p[f[i, 1]], p[f[i, 2]]
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-9: continue
        x0, x1 = max(0, math.ceil(min(a[0], b[0], c[0]) - 1e-3)), min(w - 1, math.floor(max(a[0], b[0], c[0]) + 1e-3))
        y0, y1 = max(0, math.ceil(min(a[1], b[1], c[1]) - 1e-3)), min(h - 1, math.floor(max(a[1], b[1], c[1]) + 1e-3))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                u = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / den
                v = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / den; q = 1 - u - v
                if u < -1e-4 or v < -1e-4 or q < -1e-4: continue
                d = u * a[2] + v * b[2] + q * c[2]
                if d > z[y, x]: z[y, x] = d; fid[y, x] = i; B[y, x, 0] = u; B[y, x, 1] = v; B[y, x, 2] = q
    return fid, B, z

def turned(v): return np.asarray(v, float)[:, [2, 0, 1]]      # glTF (front +Z, up +Y) -> the model's frame
def world(m):
    v = turned(m.vertices); lo, hi = v.min(0), v.max(0)
    return (v - (lo + hi) / 2) / (hi - lo).max()
def proj(p, k, r=R): a, b, d = CAM[k]; return np.stack([(.5 + p @ a) * r - .5, (.5 - p @ b) * r - .5, p @ d], 1)
def unit(x): return x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)
def spread(good): return distance_transform_edt(~good, return_distances=False, return_indices=True)     # every pixel -> the nearest good one

def shade(v, f, sharp=50):
    """Normals for a mesh cut into texture islands: smooth across the cuts, hard where two faces really meet at an angle."""
    from scipy.sparse import csr_matrix
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]); at = np.unique(np.round(v / (np.ptp(v, axis=0).max() + 1e-9), 6), axis=0, return_inverse=True)[1].ravel()
    who = f.ravel(); face = np.repeat(np.arange(len(f)), 3); own = unit(np.stack([np.bincount(who, n[face, i], len(v)) for i in range(3)], 1)); u = unit(n)
    a = csr_matrix((np.ones(len(v)), (np.arange(len(v)), at))); b = csr_matrix((np.ones(len(who)), (at[who], face)), shape=(a.shape[1], len(f))); i, j = (a @ b).nonzero()
    near = (own[i] * u[j]).sum(1) > np.cos(np.radians(sharp)); i, j = i[near], j[near]; s = np.stack([np.bincount(i, n[j, k], len(v)) for k in range(3)], 1)
    return unit(np.where((np.abs(s).sum(1) > 0)[:, None], s, own))

def prepare(path, faces, size, keep):
    """One mesh with texture coordinates. Small loose bits go and a dense mesh is reduced, unless it was laid out by hand."""
    import pymeshlab, xatlas
    m = load_mesh(path); n = len(m.faces); keep = keep and n <= faces; uv = getattr(m.visual, "uv", None)
    if keep and uv is not None and len(uv) == len(m.vertices) and np.ptp(uv, axis=0).min() > .05 and uv.min() > -.01 and uv.max() < 1.01:
        say(f"mesh: {n} faces, kept with its own layout"); return m
    if not keep:
        ms = pymeshlab.MeshSet(); ms.add_mesh(pymeshlab.Mesh(vertex_matrix=m.vertices.astype(np.float64), face_matrix=m.faces.astype(np.int32))); ms.meshing_merge_close_vertices()
        if n > faces: ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(faces), preservenormal=True, preservetopology=True, qualitythr=0.5, optimalplacement=True)
        r = ms.current_mesh(); m = trimesh.Trimesh(r.vertex_matrix(), r.face_matrix(), process=True); m.update_faces(m.nondegenerate_faces())
        part = trimesh.graph.connected_component_labels(m.face_adjacency, node_count=len(m.faces)); area = np.bincount(part, m.area_faces)
        m.update_faces((area >= .002 * area.sum())[part]); m.remove_unreferenced_vertices()
    else: m = trimesh.Trimesh(m.vertices, m.faces, process=True)
    nr = np.array(m.vertex_normals); at = xatlas.Atlas(); at.add_mesh(m.vertices.astype(np.float32), m.faces.astype(np.uint32), nr.astype(np.float32))
    po = xatlas.PackOptions(); po.resolution, po.padding, po.bilinear, po.blockAlign = size, int(os.environ.get("UV_PADDING", "2")), True, True
    at.generate(xatlas.ChartOptions(), po); vm, idx, uv = at[0]
    say(f"mesh: {n} -> {len(idx)} faces, {at.chart_count} texture islands")
    return trimesh.Trimesh(m.vertices[vm], idx, vertex_normals=shade(m.vertices[vm], idx.astype(np.int64)), visual=trimesh.visual.TextureVisuals(uv=uv), process=False)

# ---------------------------------------------------------------- your pictures
def cutout(path):
    """RGBA with the subject cut out. A drawing on plain paper is cut along its own edge; anything else by the cut-out model."""
    im = Image.open(path); im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
    if im.mode == "RGBA" and im.getextrema()[3][0] < 200: return im
    im = im.convert("RGB"); a = np.asarray(im).astype(float); w = max(4, im.width // 100)
    edge = np.concatenate([a[:, :w].reshape(-1, 3), a[:, -w:].reshape(-1, 3), a[:w].reshape(-1, 3)]); paper = np.median(edge, 0)
    if np.percentile(np.abs(edge - paper).max(1), 98) < 20:
        out, _ = label(np.abs(a - paper).max(2) < 26); rim = set(np.unique(np.concatenate([out[0], out[-1], out[:, 0], out[:, -1]]))) - {0}
        on, _ = label(~np.isin(out, list(rim))); n = np.bincount(on.ravel()); n[0] = 0
        m = binary_erosion(binary_opening(binary_fill_holes(on == n.argmax())), iterations=max(1, round(im.height / 800)))
        if .02 < m.mean() < .95: o = im.convert("RGBA"); o.putalpha(Image.fromarray((m * 255).astype("uint8"))); return o
    from rembg import new_session, remove
    return remove(im, session=new_session(os.environ.get("REMBG_MODEL", "u2net")))

def guides(m, pic):
    """What the model is shown: where every pixel of the six views lies, which way it faces, and your picture."""
    v, f = world(m), np.asarray(m.faces); n = unit(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])); P, N, M = [], [], []
    for k in range(6):
        fid, B, _ = raster(proj(v, k), f, R, R); ok = fid >= 0; p = np.zeros((R, R, 3), np.float32); q = p.copy()
        p[ok] = (v[f[fid[ok]]] * B[ok][..., None]).sum(1); c = n[fid[ok]]; c = (c * np.where(c @ CAM[k, 2] < 0, -1, 1)[:, None] + 1) / 2
        q[ok] = c / (np.linalg.norm(c, axis=1, keepdims=True) + 1e-6); P.append(p); N.append(q); M.append(ok)
    a = np.asarray(pic)[..., 3]; ys, xs = np.nonzero(a > 0); crop = pic.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)); w, h = crop.size
    box = []
    for o in M: y, x = np.nonzero(o); box.append((np.ptp(x) + 1, np.ptp(y) + 1))
    bw, bh = min(box, key=lambda b: abs(b[0] / b[1] - w / h)); sx, sy = (bw - 1) * 1.1 / w, (bh - 1) * 1.1 / h
    s = min(sx if abs(1 - sx) > abs(1 - sy) else sy, R / w, R / h); crop = crop.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
    src = Image.new("RGBA", (R, R), (0, 0, 0, 0)); src.paste(crop, ((R - crop.width) // 2, (R - crop.height) // 2))
    return {"position": np.stack(P), "normal": np.stack(N), "mask": np.stack(M), "source": np.asarray(src)}

# ---------------------------------------------------------------- the model
def rotary(H, W, dim, axes):
    """Where every 2x2 patch sits, as cos and sin for the attention."""
    inv = 1.0 / 10000 ** (np.arange(0, dim // 2, 2, dtype=np.float32) / (dim // 2)); import torch
    row = np.outer(np.arange(H) * axes[0] // H, inv)[:, None].repeat(W, 1); col = np.outer(np.arange(W) * axes[1] // W, inv)[None].repeat(H, 0)
    q = np.concatenate([row, col], -1); q = torch.from_numpy(np.concatenate([q, q], -1).reshape(H * W, -1)).float(); return q.cos(), q.sin()

def waves(t, dim):
    import torch
    e = t.float()[:, None] * torch.exp(-math.log(10000) * torch.arange(dim // 2, dtype=torch.float32, device=t.device) / (dim // 2)); return torch.cat([e.cos(), e.sin()], -1)

def layer(w, h, e, emb, rope, heads, rows=512):
    """One transformer layer on the picture's patches h and the (empty) text e."""
    import torch, torch.nn.functional as F
    lin = lambda n, x: F.linear(x, w[n + ".weight"], w[n + ".bias"]); ln = lambda x: F.layer_norm(x, x.shape[-1:], eps=1e-5); T = e.shape[1]
    s1, c1, k1, d1, g1, b1, s2, c2, k2, d2, g2, b2 = (x.unsqueeze(1) for x in lin("norm1.linear", emb).chunk(12, 1))
    x = torch.cat([ln(e) * (1 + d1) + c1, ln(h) * (1 + k1) + s1], 1)
    q, k, v = (lin("attn1." + n, x).unflatten(2, (heads, -1)).transpose(1, 2) for n in ("to_q", "to_k", "to_v")); q, k = ln(q), ln(k)
    def turn(y):
        r, i = y[:, :, T:].chunk(2, -1); y[:, :, T:] = y[:, :, T:] * rope[0] + torch.cat([-i, r], -1) * rope[1]; return y
    q, k = turn(q), turn(k)
    y = torch.cat([F.scaled_dot_product_attention(q[:, :, i:i + rows], k, v) for i in range(0, q.shape[2], rows)], 2); del q, k, v
    y = lin("attn1.to_out.0", y.transpose(1, 2).flatten(2)); h, e = h + y[:, T:] * g1, e + y[:, :T] * b1; del x, y
    ff = lambda x: lin("ff.net.2", F.gelu(lin("ff.net.0.proj", x), approximate="tanh"))
    return h + ff(ln(h) * (1 + k2) + s2) * g2, e + ff(ln(e) * (1 + d2) + c2) * b2

def vae(model):
    import torch; from diffusers import AutoencoderKL
    return AutoencoderKL.from_pretrained(model, subfolder="vae", torch_dtype=torch.float32).eval()

def encode(model, g):
    """The guide views and your picture in the model's own compressed form. On the processor: it needs more than 8 GB."""
    import torch
    v = vae(model); torch.manual_seed(0); enc = lambda x: v.encode(x).latent_dist.sample() * v.config.scaling_factor
    def sheet(x): x = torch.from_numpy(np.ascontiguousarray(x)).float().permute(0, 3, 1, 2); return torch.cat([torch.cat([x[i], x[i + 1]], 2) for i in (0, 2, 4)], 1)[None]
    with torch.no_grad():
        s = torch.from_numpy(g["source"].copy()).float().permute(2, 0, 1)[None] / 255; a = (s[:, 3:] > 128 / 255).float()
        src, msk = enc(s[:, :3] * a * 2 - 1), enc(a.expand(-1, 3, -1, -1)); z = torch.zeros_like(src)
        n = sheet(g["normal"]) * 2 - 1; ctl = torch.cat([enc(sheet(g["position"])), enc(n)], 1)
        r = torch.where((n == -1).all(1, keepdim=True), -1., 1.); mat = enc(torch.cat([-torch.ones_like(r), r, -torch.ones_like(r)], 1))
    return {"img": torch.cat([src, z, z, msk], 1), "ctl": ctl, "mat": mat}

def weights(model, conf):
    """(everything but the layers, [layer, ...]) in half precision."""
    import torch; from safetensors import safe_open
    rest, layers = {}, [{} for _ in range(conf["num_layers"])]
    for p in sorted(glob.glob(model + "/transformer/*.safetensors")):
        with safe_open(p, "pt") as s:
            for k in s.keys():
                x = s.get_tensor(k); x = x.to(torch.bfloat16) if x.dtype != torch.bfloat16 else x.clone()      # a copy: some cards can't read straight from a file
                if k.startswith("transformer_blocks."): _, i, n = k.split(".", 2); layers[int(i)][n] = x
                else: rest[k] = x
    return rest, layers

def paint(model, cond, steps, seed, file, dev, cfg=2.5, mcfg=1.5):
    """Colours and metal/roughness of the six views, from noise. `file` keeps the last finished step."""
    import torch, torch.nn.functional as F
    conf = json.load(open(model + "/transformer/config.json")); rest, W = weights(model, conf); heads, dim = conf["num_attention_heads"], conf["attention_head_dim"]
    rest = {k: x.to(dev).float() for k, x in rest.items()}; buf = {k: torch.empty(x.shape, device=dev) for k, x in W[0].items()}; on = 0
    spare = float(os.environ.get("PAINT6_SPARE_GB", "2.8"))             # room for the work itself
    for w in W:
        if dev != "cuda" or torch.cuda.mem_get_info()[0] / 2**30 - sum(x.numel() * 2 for x in w.values()) / 2**30 <= spare: break
        for k in w: w[k] = w[k].to(dev)
        on += 1
    say(f"{on} of {len(W)} layers stay on the card")
    img, ctl, mat = (cond[k].to(dev) for k in ("img", "ctl", "mat")); H, Wd = ctl.shape[2:]; lin = lambda n, x: F.linear(x, rest[n + ".weight"], rest[n + ".bias"])
    sc = json.load(open(model + "/scheduler/scheduler_config.json")); ts = np.linspace(sc["num_train_timesteps"], 1.0, steps).astype(np.int64).astype(np.float32)
    mu = (H * Wd // 4 / sc["base_image_seq_len"]) ** .5 * sc["max_shift"] + sc["base_shift"]; sg = ts / sc["num_train_timesteps"]; sg = np.append(mu / (mu + (1 / sg - 1)), 0.)
    patch = lambda x: lin("patch_embed.proj", x.unflatten(3, (-1, 2)).unflatten(2, (-1, 2)).permute(0, 2, 4, 1, 3, 5).flatten(3).flatten(1, 2))
    n = img.shape[2] * img.shape[3] // 4; co, si = rotary((img.shape[2] + H) // 2, Wd // 2, dim, conf["rope_axes_dim"]); whole = [torch.cat([r[:n], r[2 * n:]]).to(dev) for r in (co, si)]
    size = torch.tensor([H * 8., Wd * 8., 0, 0, H * 8., Wd * 8.], device=dev); said = waves(size, conf["condition_dim"]).reshape(1, -1); txt = lin("patch_embed.text_proj", torch.zeros(1, 16, conf["text_embed_dim"], device=dev))
    first = 0
    if os.path.exists(file): d = torch.load(file, weights_only=True); first, x = d["step"], d["x"].to(dev); say(f"going on after step {first}")
    else: x = torch.randn((1, 32, H, Wd), generator=torch.Generator("cpu").manual_seed(seed)).to(dev); x[:, 16:] = mat
    last = -1
    for j in range(first, steps):
        t1 = time.time(); t = torch.tensor([ts[j]], device=dev); mlp = lambda n, y: lin(f"time_condition_embed.{n}.linear_2", F.silu(lin(f"time_condition_embed.{n}.linear_1", y)))
        emb = F.silu(mlp("timestep_embedder", waves(t, heads * dim)) + mlp("condition_embedder", said)); h = patch(torch.cat([x, ctl], 1)); st = [[torch.cat([patch(i), h], 1), txt] for i in (img, torch.zeros_like(img))]
        for i, w in enumerate(W):
            for k, b in buf.items(): b.copy_(w[k].to(dev))
            for q in st: q[0], q[1] = layer(buf, q[0], q[1], emb, whole, heads)
            if dev == "cuda": torch.cuda.synchronize()
            pct = int(100 * (j + (i + 1) / len(W)) / steps)
            if pct != last: last = pct; print(f"Sampling: {pct}% (step {j + 1} of {steps})", flush=True)
        out = []
        for h, _ in st:
            s, m = lin("norm_out.linear", emb).chunk(2, 1); y = lin("proj_out", F.layer_norm(h, h.shape[-1:], eps=1e-5) * (1 + s)[:, None] + m[:, None])[:, n:]
            out.append(y.reshape(1, H // 2, Wd // 2, -1, 2, 2).permute(0, 3, 1, 4, 2, 5).flatten(4, 5).flatten(2, 3))
        d = out[0] - out[1]; y = out[1] + cfg * d; y[:, 16:] = out[1][:, 16:] + mcfg * d[:, 16:]; x = x + float(sg[j + 1] - sg[j]) * y
        if not torch.isfinite(x).all(): sys.exit("the painting ran out of range (not a number)")
        torch.save({"step": j + 1, "x": x.cpu()}, file + ".part"); os.replace(file + ".part", file)
        say(f"step {j + 1}/{steps} in {time.time() - t1:.0f}s" + (f", peak VRAM {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB" if dev == "cuda" else ""))
    return x.cpu()

def decode(model, x):
    import torch
    v = vae(model); out = []
    with torch.no_grad():
        for c in x.float().chunk(2, 1):
            y = ((v.decode(c / v.config.scaling_factor).sample[0].clamp(-1, 1) + 1) / 2).permute(1, 2, 0).numpy(); out.append(np.stack([y[r * R:(r + 1) * R, k * R:(k + 1) * R] for r in range(3) for k in range(2)]))
    return np.concatenate(out, -1)              # six views, each: colour (3), metal, roughness, unused

# ---------------------------------------------------------------- onto the model
def rim(z, M, jump, wide):
    """0 at the edge of something nearer (a hand in front of the hip), 1 away from it: paint right there may belong to the nearer thing."""
    zz = np.where(M, z, -9.); return np.clip(distance_transform_edt(~((maximum_filter(zz, size=3) - zz > jump) & M)) / wide - .15, 0, 1)

def creep(x, know, z, M, jump, steps):
    """Colours grow from where they are known across the same surface, never over the edge of something nearer or further."""
    was = know; x, know, todo = x.astype(np.float32) * 1, know.copy(), M & ~know; zz = np.where(M, z, -9.).astype(np.float32)
    for _ in range(steps):
        s, n = np.zeros_like(x), np.zeros(M.shape, np.float32)
        for a, d in ((0, 1), (0, -1), (1, 1), (1, -1)):
            k = np.roll(know, d, a) & todo & (np.abs(np.roll(zz, d, a) - zz) < jump); s += np.roll(x, d, a) * k[..., None]; n += k
        new = n > 0
        if not new.any(): break
        x[new] = s[new] / n[new][:, None]; know |= new; todo &= ~new
    q = np.flatnonzero((know & ~was).ravel())                # and then evened out, or the steps they grew in stay visible as blocks
    if len(q):
        flat, zf, kf, h = x.reshape(-1, 3), zz.ravel(), know.ravel(), M.shape[1]; nb = np.stack([q - 1, q + 1, q - h, q + h]).clip(0, len(zf) - 1); w = (kf[nb] & (np.abs(zf[nb] - zf[q]) < jump)).astype(np.float32); t = np.maximum(w.sum(0), 1e-6)[:, None]
        for _ in range(150): flat[q] = np.where(t > .5, (flat[nb] * w[..., None]).sum(0) / t, flat[q])
    return x, know

LUM = np.array([.3, .59, .11], np.float32)
def unline(im, z, M, wide, jump=.008, dark=.85, drawing=False):
    """Drawn outlines follow the edges of things: the line round a lock of hair lands on the cheek behind it. Next to such an edge, what
    is darker than the same surface a little further in takes that surface's colour. -> (the picture, where it was changed, with what)."""
    zz = np.where(M, z, -9.).astype(np.float32); edge = (maximum_filter(zz, size=3) - minimum_filter(zz, size=3) > jump) & M; far = distance_transform_edt(~edge)
    x, know = creep(im[..., :3], M & (far > wide), z, M, jump, wide * 3)
    hit = know & (far <= wide) & (im[..., :3] @ LUM < dark * (x @ LUM)); hit = binary_dilation(hit) & know & M; hit &= ~features(im, M, wide) if drawing else True; out = im.copy(); out[hit, :3] = x[hit]; return out, hit, x

def features(im, M, wide):
    """Eyebrows and eyelids lie along the edge of the brow, just as an outline would. But an outline is thin, and a brow is a thick dark
    shape of its own with something lighter all round it. (Only in your own picture: in the small painted views both are a few pixels.) -> where those are, with the thin lines that touch them."""
    import cv2
    i = spread(M); Y = (im[..., :3] @ LUM)[i[0], i[1]].clip(0, 1); near = cv2.blur(Y.astype(np.float32), (10 * wide + 1,) * 2); ink = M & (Y < .5 * near)
    r = max(1, round(.3 * wide)); disc = np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) <= r + .3; lb, n = label(binary_opening(ink, disc)); keep = np.zeros(n + 1, bool)
    for j, q in enumerate(find_objects(lb), 1):
        h, w = (t.stop - t.start for t in q); keep[j] = (lb[q] == j).sum() > 2 * r * wide and max(h, w) < 10 * wide      # not a speck, not a head of hair
    return binary_dilation(keep[lb], iterations=2 * r + 1, mask=ink) & M if keep.any() else np.zeros(M.shape, bool)

def figure(M):
    """Someone standing, seen from the front: a head much narrower than the whole and two legs apart. -> where the neck ends (a row), or 0."""
    ys, xs = np.nonzero(M); top, h = ys.min(), np.ptp(ys) + 1; runs = lambda y: np.flatnonzero(np.diff(np.r_[0, M[top + int(y * h)], 0].astype(int))).reshape(-1, 2)
    legs = [runs(y) for y in (.75, .8, .85)]; head = [runs(y) for y in (.05, .08)]; wide = np.ptp(xs)
    two = all(len(r) == 2 and .5 < np.ptp(r[0]) / np.ptp(r[1]) < 2 for r in legs); one = all(len(r) == 1 and np.ptp(r[0]) < .4 * max(wide, .3 * h) for r in head)
    return top + int(.17 * h) if two and one and wide < 1.3 * h else 0

def profile(z, M):
    """Where the chin and the tip of the nose are on a figure seen from the front, from its shape: below each the surface falls back at once.
    A cartoon's head may be a quarter of its height, so no fixed share will do. -> (chin row, nose row, nose column), or None."""
    ys, xs = np.nonzero(M); top, h = ys.min(), np.ptp(ys) + 1; mid = int(np.median(np.nonzero(M[top:top + h // 6])[1])); r = max(2, h // 90); zz = np.where(M, z, np.nan)[:, mid - r:mid + r + 1]
    with np.errstate(all="ignore"): import warnings; warnings.simplefilter("ignore", RuntimeWarning); line = np.nanmedian(zz, 1)
    def drop(a, b, d): y = np.arange(top + int(a), min(top + int(b), len(line) - d)); e = np.nan_to_num(line[y] - line[y + d]); return int(y[e.argmax()]) if len(y) and e.max() > 0 else None
    chin = drop(.1 * h, .32 * h, max(2, int(.015 * h)))
    if chin is None: return None
    head = chin - top; tip = drop(.55 * head, .88 * head, max(2, int(.06 * head)))
    if tip is None: return None
    band = np.where(M, z, -9.)[tip - max(1, head // 40):tip + 1, mid - head // 5:mid + head // 5 + 1].max(0); return chin, tip, mid - head // 5 + int(np.median(np.flatnonzero(band > band.max() - .002)))

def drawn_nose(q, lum, face, shown):
    """A cartoon's nose is a black line with a flat shadow beside it. On a modelled nose that looks like a cut: the shape casts its own shadow.
    q: where each texel is in the front view, lum: how light it is, shown: whether that view shows it. -> the texels of such a line and its shadow (none for a shaded, painted nose)."""
    chin, tip, x, top = face; head = chin - top; up = (tip - q[:, 1]) / head; side = np.abs(q[:, 0] - x) / head; near = (up > -.03) & (up < .3) & (side < .3); on = near & (side < np.interp(up, [-.03, .05, .22, .3], [.1, .1, .05, .03]))
    see = on & shown; beside = near & shown & (side > .1) & (up < .1)
    if see.sum() < 50 or beside.sum() < 50: return on & False
    r = lum / max(np.median(lum[beside]), 1e-3); ink = see & (r < .6); rows = np.unique((up[ink] * 40).astype(int))
    flat = (np.abs(r[see] - 1) < .1).mean() > .5 and (r[see] > 1.15).mean() < .08          # one tone with a few dark strokes: a cartoon. Painted skin has highlights and every shade between
    return on & (r < .93) if flat and len(rows) >= 7 and ink.sum() > .04 * see.sum() else on & False        # as long as a nose, not just two nostrils

def unink(im, z, M, wide=5, dark=.62):
    """Thin lines much darker than what is round them, painted by the model as if the side of a figure were a drawing of its own: taken off."""
    import cv2
    i = spread(M); Y = im[..., :3] @ LUM; mid = cv2.medianBlur((Y[i[0], i[1]].clip(0, 1) * 255).astype("uint8"), 31).astype(np.float32) / 255; ink = M & (Y < dark * mid)
    d = distance_transform_edt(ink); lb, n = label(ink)
    if n: thick = np.maximum.reduceat(d.ravel()[np.argsort(lb.ravel(), kind="stable")], np.searchsorted(np.sort(lb.ravel()), np.arange(n + 1))); ink &= thick[lb] <= wide
    hole = binary_dilation(ink, iterations=3) & M; x, know = creep(im[..., :3], M & ~hole, z, M, .02, 30); hole &= know; out = im.copy(); out[hole, :3] = x[hole]; return out

def along(m, f, fid, b, ok, col, conf):
    """What no view shows well, from what is next to it on the surface itself: every point between the known ones gets the average of its
    neighbours. Nearest in space would take the shirt's colour for the arm beside it. -> the colours of every texel."""
    from scipy.sparse import coo_matrix, diags; from scipy.sparse.linalg import cg; from scipy.sparse.csgraph import connected_components
    v = np.asarray(m.vertices); at = np.unique(np.round(v / (np.ptp(v, axis=0).max() + 1e-9), 6), axis=0, return_inverse=True)[1].ravel(); n = at.max() + 1; T = at[f[fid[ok]]]; B = b[..., 0]; sure = conf > .6
    w = B[sure] ** 2; c = np.stack([np.bincount(T[sure].ravel(), (w * col[sure, i][:, None]).ravel(), n) for i in range(col.shape[1])], 1); k = np.bincount(T[sure].ravel(), w.ravel(), n); all_ = np.bincount(T.ravel(), (B ** 2).ravel(), n); know = k > .5 * all_ + 1e-9
    c = c / np.maximum(k, 1e-9)[:, None]; F = at[f]; e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); p = np.zeros((n, 3)); p[at] = v; h = 1 / (np.linalg.norm(p[e[:, 0]] - p[e[:, 1]], axis=1) + 1e-4 * np.ptp(v, axis=0).max())
    G = coo_matrix((np.r_[h, h], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n, n)).tocsr(); part = connected_components(G, False)[1]; has = np.bincount(part, know) > 0; lost = ~has[part]
    if lost.any() and know.any(): c[lost] = c[know][cKDTree(p[know]).query(p[lost])[1]]; know |= lost
    u = np.flatnonzero(~know)
    if len(u) and know.any():
        L = diags(np.asarray(G.sum(1)).ravel()) - G; A, R_ = L[u][:, u], -L[u][:, np.flatnonzero(know)] @ c[know]; D = diags(1 / A.diagonal())
        for i in range(c.shape[1]): c[u, i] = cg(A, R_[:, i], x0=np.full(len(u), c[know, i].mean()), rtol=1e-4, maxiter=3000, M=D)[0]
    return (c[T] * B[..., None]).sum(1)

def settle(W, paint, M, most=.03):
    """Matching outlines isn't enough for a face: the drawn eyes, nose and mouth must sit on the modelled ones. The painted view
    follows the shape, so your picture (W, laid by its outline) is shifted bit by bit until it looks the same. -> (dx, dy) per pixel."""
    import cv2
    H = len(M); u = H / 2048; gy, gx = np.mgrid[:H, :H].astype(np.float32); Y = np.array([.3, .59, .11], np.float32); M1 = M.astype(np.float32); blur = lambda x, s: cv2.GaussianBlur(x, (0, 0), max(s * u, .5))
    def even(g, w, s):                                    # light and contrast of the neighbourhood taken out: only the shapes count
        n = blur(w, s) + 1e-3; mu = blur(g * w, s) / n; return np.clip(128 + 55 * (g - mu) / (np.sqrt(blur((g - mu) ** 2 * w, s) / n) + .02) * w, 0, 255).astype("uint8")
    K = blur(cv2.resize(paint.astype(np.float32), (H, H), interpolation=cv2.INTER_CUBIC) @ Y, 2); W = W.astype(np.float32); fx = fy = np.zeros((H, H), np.float32)
    def moved(fx, fy): w = cv2.remap(W, gx + fx, gy + fy, 1); return blur(w[..., :3] @ Y, 3), (w[..., 3] > .5).astype(np.float32)
    D = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); D.setFinestScale(1); D.setPatchSize(16); D.setPatchStride(4); D.setVariationalRefinementAlpha(40)
    for s, soft in ((40, 30), (24, 16), (16, 10)):
        g, a = moved(fx, fy); fl = D.calc(even(K, M1, s), even(g, a, s), None); w = M1 * a; n = blur(w, soft) + 1e-3; dx, dy = blur(fl[..., 0] * w, soft) / n, blur(fl[..., 1] * w, soft) / n
        fx, fy = cv2.remap(fx, gx + dx, gy + dy, 1) + dx, cv2.remap(fy, gx + dx, gy + dy, 1) + dy
    far = np.hypot(fx, fy); k = np.minimum(1, most * H / (far + 1e-6)); fx, fy = fx * k, fy * k
    off = lambda fx, fy: (lambda g, a: blur((even(K, M1, 24).astype(np.float32) - even(g, a, 24)) ** 2 * M1, 40))(*moved(fx, fy)); z = np.zeros_like(fx)
    better = blur((off(fx, fy) < off(z, z)).astype(np.float32), 24); return fx * better, fy * better      # only where it helped

def lay(pic, v, f, P, N, k, name, paint, H=1536):
    """Your picture of one side, its outline laid on the model's. -> (colour, how far to trust it) per texel, or None when it shows another shape."""
    fi, _, z = raster(proj(v, k, H), f, H, H); M = fi >= 0; a = np.asarray(pic.convert("RGBA")).astype(np.float32) / 255; A = a[..., 3] > .5; h, w = A.shape
    ys, xs = np.nonzero(A); Y, X = np.nonzero(M); sx, sy = np.ptp(xs) / np.ptp(X), np.ptp(ys) / np.ptp(Y); at = lambda x, y: (xs.min() + (x - X.min()) * sx, ys.min() + (y - Y.min()) * sy)
    gy, gx = np.mgrid[:H, :H]; ax, ay = at(gx, gy); on = map_coordinates(A.astype(np.float32), [ay, ax], order=1) > .5; match = (on & M).sum() / (on | M).sum()
    ok = match >= .75 and .8 < sx / sy < 1.25; say(f"your {name} picture: outlines match {100 * match:.0f}%, stretch {sx / sy:.2f}" + ("" if ok else ": too different from the model, so it isn't used"))
    if not ok: return None
    px = np.ptp(ys) / 1500; D = distance_transform_edt(A); keep = D > 5 * px           # the outline itself stays off the model
    if (~A).any():                                       # and so does what shows of the background between strands of hair
        bg = np.median(a[~A][:, :3], 0); keep &= ~binary_dilation(A & (D <= 40 * px) & (np.abs(a[..., :3] - bg).max(2) < .09), iterations=3) if bg.max() > .02 else True
    i = spread(keep); c = a[i[0], i[1], :3]
    W = np.stack([map_coordinates(a[..., i], [ay, ax], order=1) for i in range(4)], -1); dx, dy = settle(W, paint, M); say(f"your {name} picture: moved by up to {np.hypot(dx, dy)[M].max() / H * 100:.1f}% to sit on the shape")
    Q = proj(P, k, H); xi, yi = (np.clip(np.rint(Q[:, i]), 0, H - 1).astype(int) for i in (0, 1)); ux, uy = at(*(Q[:, i] + map_coordinates(e, [Q[:, 1], Q[:, 0]], order=1, mode="nearest") for i, e in enumerate((dx, dy)))); ux, uy = ux.clip(0, w - 1), uy.clip(0, h - 1)
    near = map_coordinates(D, [uy, ux], order=1); trust = (Q[:, 2] > z[yi, xi] - .008) * rim(z, M, .02, 10)[yi, xi] * np.clip((N @ CAM[k, 2] - .2) / .3, 0, 1) * np.clip(near / (8 * px), 0, 1)
    col = np.stack([map_coordinates(c[..., i], [uy, ux], order=1) for i in range(3)], 1); gx, gy = at(gx + dx, gy + dy); L = np.stack([map_coordinates(c[..., i], [gy, gx], order=1) for i in range(3)], -1)
    _, hit, x = unline(L, z, M, H // 128, drawing=True); w = map_coordinates(gaussian_filter(hit.astype(np.float32), 1), [Q[:, 1], Q[:, 0]], order=1)[:, None]; x = np.stack([map_coordinates(x[..., i], [Q[:, 1], Q[:, 0]], order=1) for i in range(3)], 1)
    return col * (1 - w) + x * w, trust

def follow(x, want, n=17):
    """Takes painted colours x to what your picture has in the same spots: the average there, learnt colour by colour. Red, green and
    blue on their own would pull blond hair towards skin, which is just as red. It moves colours and never makes a flat area blotchy."""
    at = lambda v: np.clip(v, 0, 1).T * (n - 1); i = np.rint(at(x)).astype(int); i = (i[0] * n + i[1]) * n + i[2]
    size = np.bincount(i, minlength=n ** 3).reshape(n, n, n) / len(x); off = [np.bincount(i, want[:, c] - x[:, c], n ** 3).reshape(n, n, n) / len(x) for c in range(3)]
    d = [np.full((n, n, n), float(o.sum())) for o in off]
    for s in (4, 2, 1):                                  # from all colours together to just the ones alike, as far as there is enough to learn from
        w = gaussian_filter(size, s) * s ** 3; d = [(gaussian_filter(o, s) * s ** 3 + 1e-4 * e) / (w + 1e-4) for o, e in zip(off, d)]
    return lambda v: np.clip(v + np.stack([map_coordinates(e, at(v), order=1) for e in d], 1), 0, 1)

def bake(m, g, maps, pics, size, out, metal="model"):
    v, f, uv = world(m), np.asarray(m.faces), np.asarray(m.visual.uv); nr = turned(m.vertex_normals)
    fid, B, _ = raster(np.stack([uv[:, 0] * size - .5, (1 - uv[:, 1]) * size - .5, np.zeros(len(uv))], 1), f, size, size); ok = fid >= 0; t = f[fid[ok]]; b = B[ok][..., None]
    P, N = (v[t] * b).sum(1), unit((nr[t] * b).sum(1)); col, W = np.zeros((len(P), 9)), np.zeros(len(P))         # 6-8: the colours without their detail
    neck = figure(g["mask"][SIDE["front"]]); F = g["mask"][SIDE["front"]]; face = profile(raster(proj(v, SIDE["front"]), f, R, R)[2], F) if neck else None
    if face: face = (*face, int(np.nonzero(F)[0].min())); neck = max(neck, face[0] + R // 60)
    for k in range(6):
        mask = g["mask"][k]; z = raster(proj(v, k), f, R, R)[2]; D = distance_transform_edt(mask); i = spread((D > 3) | (mask & (D > 1) & (D >= .7 * maximum_filter(D, size=9)))); im = unline(maps[k][i[0], i[1]], z, mask, 4)[0]
        if neck and k in (1, 2, 3): im[:neck] = unink(im, z, mask)[:neck]
        im = np.concatenate([im, gaussian_filter(im[..., :3], (5, 5, 0))], -1)
        q = proj(P, k); x, y = np.clip(q[:, 0], 0, R - 1), np.clip(q[:, 1], 0, R - 1); xi, yi = np.rint(x).astype(int), np.rint(y).astype(int); cos = np.clip(N @ CAM[k, 2], 0, 1)
        w = (q[:, 2] > z[yi, xi] - .012) * rim(z, mask, .03, 14)[yi, xi] * np.where(cos > .15, cos, 0) ** 4 * np.clip(D[yi, xi] / 5, 0, 1)
        col += w[:, None] * np.stack([map_coordinates(im[..., i], [y, x], order=1) for i in range(9)], 1); W += w
    good = W > .01; col[good] /= W[good][:, None]; left = np.ones(len(P)); mine = np.zeros((len(P), 3))
    for name, pic in pics.items():
        r = lay(pic, v, f, P, N, SIDE[name], name, maps[SIDE[name]][..., :3])
        if r is None: continue
        c, trust = r; s = good & (trust > .8)
        if name == "front" and s.sum() > 500:             # the painted colours follow your picture's, learnt where both are known
            # only the broad colours move. The painted detail stays as light and dark; its own hue only where that really changes (an edge)
            broad, fine = col[good, 6:], col[good, :3] - col[good, 6:]; Y = np.array([.3, .59, .11]); hue = fine - (fine @ Y)[:, None]
            new = follow(col[s, 6:], c[s])(broad); light = ((broad + fine) @ Y + .04) / (broad @ Y + .04)
            col[good, :3] = (new * light.clip(.5, 1.7)[:, None] + np.sign(hue) * np.maximum(np.abs(hue) - .08, 0)).clip(0, 1)
        take = trust * left; mine += c * take[:, None]; left -= take
    if not good.any() and left.min() > .5: sys.exit("none of the painted views reached the model")
    seen = np.clip((W - .03) / .15, 0, 1); conf = 1 - left * (1 - seen); own = np.where(good[:, None], col[:, :3], 0) * (left * seen)[:, None]; col[:, :3] = np.where(conf[:, None] > .01, (mine + own) / np.maximum(conf, .01)[:, None], 0)
    say(f"{100 * (1 - left).mean():.0f}% of the surface from your pictures, {100 * (conf > .6).mean():.0f}% coloured directly")
    if face:
        cut = drawn_nose(proj(P, SIDE["front"]), col[:, :3] @ LUM, face, (conf > .6) & (N @ CAM[SIDE["front"], 2] > .15)) & (N @ CAM[SIDE["front"], 2] > -.2)
        if cut.any(): conf = np.where(cut, 0, conf); say("the drawn line of the nose is left off: the shape has a nose of its own")
    fill = along(m, f, fid, b, ok, np.concatenate([col[:, :3], col[:, 3:6]], 1), np.where(good | (left < .5), conf, 0)); u = conf[:, None]; u = u * u * (3 - 2 * u); col[:, :3] = col[:, :3] * u + fill[:, :3] * (1 - u); u = seen[:, None]; col[:, 3:6] = col[:, 3:6] * u + fill[:, 3:6] * (1 - u)
    if metal == "none": col[:, 3] = 0; col[:, 4] = np.maximum(col[:, 4], .8)      # skin, cloth, wood: dark skin is easily taken for bronze
    T = np.zeros((size, size, 6)); T[ok] = col[:, :6]; i = spread(ok); T = (T[i[0], i[1]].clip(0, 1) * 255).astype("uint8")
    mr = np.stack([np.full((size, size), 255, "uint8"), T[..., 4], T[..., 3]], -1)                 # glTF: green = roughness, blue = metal
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(T[..., :3]), metallicRoughnessTexture=Image.fromarray(mr), metallicFactor=1.0, roughnessFactor=1.0, name="asset")
    trimesh.Trimesh(m.vertices, f, vertex_normals=m.vertex_normals, visual=trimesh.visual.TextureVisuals(uv=uv, material=mat), process=False).export(out, include_normals=True)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("mesh"); ap.add_argument("output"); ap.add_argument("--model", required=True)
    for s in SIDE: ap.add_argument("--" + s)
    ap.add_argument("--use-refs", choices=["all", "front", "none"], default="all"); ap.add_argument("--metal", choices=["model", "none"], default="model"); ap.add_argument("--steps", type=int, default=20); ap.add_argument("--seed", type=int, default=-1, help="-1: any")
    ap.add_argument("--faces", type=int, default=40000); ap.add_argument("--size", type=int, default=2048); ap.add_argument("--keep-mesh", action="store_true")
    ap.add_argument("--min-free-gb", type=float, default=0); ap.add_argument("--extra-free-gb", type=float, default=0); a = ap.parse_args()
    if not a.front: refuse("a front picture is needed")
    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu" and not os.environ.get("PAINT6_CPU"): refuse("no graphics card that PyTorch can use")
    free = plat.memory()[1] / 2**30 + max(0., a.extra_free_gb)
    if free < a.min_free_gb: refuse(f"only {free:.1f} GB of memory is free, {a.min_free_gb:g} GB is needed: close other programs, or lower 'Free RAM needed to start'")
    d = os.path.splitext(a.output)[0] + "_views"; os.makedirs(d, exist_ok=True); at = lambda n: os.path.join(d, n)
    # the same work as an earlier try? then go on with it
    sig = hashlib.sha256(json.dumps([a.faces, a.size, a.steps, a.seed, a.keep_mesh]).encode())
    for p in (a.mesh, a.front): sig.update(open(p, "rb").read())
    try: old = json.load(open(at("work.json")))
    except (OSError, ValueError): old = {}
    if old.get("sig") != sig.hexdigest():
        for n in ("cond.pt", "latent.pt", "mesh.glb"):
            if os.path.exists(at(n)): os.remove(at(n))
        old = {"sig": sig.hexdigest(), "seed": a.seed if a.seed >= 0 else random.randrange(2**31)}; json.dump(old, open(at("work.json"), "w"))
    say("seed", old["seed"])
    progress("preparing the shape", at=0, to=2)
    front = cutout(a.front)
    if not (np.asarray(front)[..., 3] > 128).any(): refuse("nothing could be cut out of the front picture")
    if not os.path.exists(at("mesh.glb")): prepare(a.mesh, a.faces, a.size, a.keep_mesh).export(at("part.glb"), include_normals=True); os.replace(at("part.glb"), at("mesh.glb"))
    m = load_mesh(at("mesh.glb")); g = guides(m, front)
    if not os.path.exists(at("cond.pt")): progress("reading the shape and your picture", at=2, to=5); torch.save(encode(a.model, g), at("part.pt")); os.replace(at("part.pt"), at("cond.pt"))
    progress("painting six views", at=5, to=94); x = paint(a.model, torch.load(at("cond.pt"), weights_only=True), a.steps, old["seed"], at("latent.pt"), dev)
    progress("developing the views", at=94, to=97); maps = decode(a.model, x)
    Image.fromarray((np.concatenate([np.concatenate([*maps[..., i:i + 3]], 1) for i in (0, 3)]) * 255).astype("uint8")).save(at("painted.png"))
    progress("baking", at=97, to=100); pics = {} if a.use_refs == "none" else {"front": front} | ({s: cutout(getattr(a, s)) for s in ("back", "left", "right") if getattr(a, s)} if a.use_refs == "all" else {})
    bake(m, g, maps, pics, a.size, a.output, a.metal)
    for n in ("cond.pt", "latent.pt", "mesh.glb", "work.json"):
        if os.path.exists(at(n)): os.remove(at(n))
    say(f"textured {a.output}"); progress("done", seconds=round(time.time() - t0))

if __name__ == "__main__": main()
