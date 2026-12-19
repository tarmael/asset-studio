"""Texture a mesh. One script, four methods:

  hunyuan  Hunyuan3D-2.0 Paint turbo: multiview diffusion from the front image; with a view set your
           own back/side images replace the views Paint would otherwise invent
  project  paste the reference image(s) straight onto the model from the matching sides (fast, exact colours)
  klein    FLUX.2 klein repaints grey renders of the model to match the reference, then projects them
  qwen     same as klein with Qwen-Image-2.1

  python texture3d.py in.glb out.glb --method project --front f.png [--back b.png --left l.png --right r.png]
  python texture3d.py in.glb out.glb --method klein --front f.png --prompt "mossy stone" --sd-args '<json>'

--front is the main reference (a single image counts as the front).
"""
import argparse, os, sys, time, json, subprocess, tempfile
ap = argparse.ArgumentParser()
ap.add_argument("mesh"); ap.add_argument("output")
ap.add_argument("--method", choices=["hunyuan", "project", "repaint", "klein", "qwen"], required=True,
                help="klein/qwen are old names for repaint (the model comes from --sd-args)")
ap.add_argument("--paint-model", default="hunyuan3d-paint-v2-0-turbo",
                help="hunyuan: Paint subfolder of tencent/Hunyuan3D-2 (hunyuan3d-paint-v2-0-turbo or hunyuan3d-paint-v2-0)")
for v in ("front", "back", "left", "right"):
    ap.add_argument("--" + v)
ap.add_argument("--offload", choices=["model", "sequential", "none"], default="model",
                help="Paint: model = whole parts swap between RAM and GPU (default); sequential = layer by layer "
                     "(least VRAM, slowest); none = everything on the GPU (fastest, needs the most VRAM)")
ap.add_argument("--min-free-gb", type=float, default=0,
                help="Paint: refuse to load unless this much system RAM is free (stops the kernel killing the job)")
ap.add_argument("--prompt", default="")
ap.add_argument("--sd-args", default="[]", help="JSON list: sd-cli model flags for klein/qwen")
ap.add_argument("--faces", type=int, default=int(os.environ.get("PAINT_FACES", "40000")))
ap.add_argument("--size", type=int, default=int(os.environ.get("PAINT_SIZE", "2048")))
ap.add_argument("--seed", type=int, default=1234)
a = ap.parse_args()
if not a.front: sys.exit("--front (the main reference image) is required")

import torch, torch.nn.functional as F
_sdpa = F.scaled_dot_product_attention
CHUNK = int(os.environ.get("ATTN_CHUNK", "1024"))
def chunked_sdpa(q, k, v, attn_mask=None, dropout_p=0.0, is_causal=False, scale=None, **kw):
    if q.is_cuda and attn_mask is None and not is_causal and q.shape[-2] > CHUNK:
        return torch.cat([_sdpa(q[..., i:i + CHUNK, :], k, v, dropout_p=dropout_p, scale=scale, **kw)
                          for i in range(0, q.shape[-2], CHUNK)], dim=-2)
    return _sdpa(q, k, v, attn_mask=attn_mask, dropout_p=dropout_p, is_causal=is_causal, scale=scale, **kw)
F.scaled_dot_product_attention = chunked_sdpa

sys.path.insert(0, "/app/hy3d2")
import numpy as np, cv2, trimesh
from PIL import Image
from hy3dgen.shapegen import FaceReducer, FloaterRemover, DegenerateFaceRemover
from hy3dgen.texgen import pipelines as tp

def progress(stage, **kw): print("@@" + json.dumps({"stage": stage, **kw}), flush=True)
t0 = time.time()
# camera azimuths in Hunyuan's renderer: 0 front, 90 the model's left side, 180 back, 270 its right side
AZIM = {"front": 0, "left": 90, "back": 180, "right": 270}
WEIGHT = {"front": 1.0, "back": 0.8, "left": 0.6, "right": 0.6}

_rembg = None
def cutout(img):
    """RGBA with the subject cut out (keeps existing transparency)."""
    global _rembg
    img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
    if img.mode == "RGBA" and img.getextrema()[3][0] < 255:
        return img
    from rembg import new_session, remove
    _rembg = _rembg or new_session(os.environ.get("REMBG_MODEL", "u2net"))
    return remove(img.convert("RGB"), session=_rembg)

def free_ram_gb():
    """MemAvailable plus what the ZFS ARC would give back (the kernel doesn't count it as available)."""
    info = dict(l.split(":", 1) for l in open("/proc/meminfo"))
    free = int(info["MemAvailable"].split()[0]) * 1024
    try:
        arc = {l.split()[0]: int(l.split()[2]) for l in open("/proc/spl/kstat/zfs/arcstats").readlines()[2:]}
        free += max(0, arc["size"] - arc["c_min"])
    except (OSError, KeyError, ValueError, IndexError):
        pass
    return free / 2**30

# ------------------------------------------------------------------ mesh prep
progress("preparing mesh")
mesh = trimesh.load(a.mesh, force="mesh")
n0 = len(mesh.faces)
mesh = FaceReducer()(DegenerateFaceRemover()(FloaterRemover()(mesh)), max_facenum=a.faces)
print(f"mesh {n0} -> {len(mesh.faces)} faces", flush=True)

_init = tp.Hunyuan3DTexGenConfig.__init__
def cfg_init(self, *args, **kw):
    _init(self, *args, **kw)
    self.device = "cpu"            # models load on the CPU; offload moves each part to the GPU in turn
    self.render_size = self.texture_size = a.size
tp.Hunyuan3DTexGenConfig.__init__ = cfg_init

def normal_view(view):
    return pipe.render.render_normal(0, AZIM[view], use_abs_coor=True, return_type="pl").convert("RGB")

def clay_view(view):
    """Plain light-grey clay shading (no colour hints for the image model to copy)."""
    n = np.asarray(pipe.render.render_normal(0, AZIM[view], use_abs_coor=False, return_type="pl").convert("RGB")).astype(np.float32) / 127.5 - 1
    bg = (np.abs(n - 1).sum(-1) < 0.05)
    light = np.array([-0.35, 0.45, 0.82]); light /= np.linalg.norm(light)
    shade = np.clip((n * light).sum(-1), 0, 1) * 0.65 + 0.3
    img = np.repeat((shade * 235)[..., None], 3, -1)
    img[bg] = 255
    return Image.fromarray(img.astype(np.uint8))

def mesh_mask(view):
    n = np.asarray(normal_view(view)).astype(int)
    return (np.abs(n - 255).sum(-1) > 6)      # background renders pure white

CONF = {}          # view image id -> per-pixel confidence (0..1), used by the bake
MIRRORED = {}      # view image id -> azimuth of the real side it was mirrored from
VIEW_MIRROR = []   # same by view position, for Paint
VIEW_CONF = []     # same, by view position, for Paint (it resizes the views, which makes new images)
BAKE_EXP = float(os.environ.get("BAKE_EXP", "6"))
# front priority: reference side/back views fade out where the front faces the surface (cos above LO..HI)
FRONT_LO, FRONT_HI = float(os.environ.get("FRONT_LO", "0.35")), float(os.environ.get("FRONT_HI", "0.6"))
FRONT_TRUST = float(os.environ.get("FRONT_TRUST", "0.65"))   # where the front is reliable enough to align other views to   # higher = each texel taken from its most face-on view (less ghosting)

def _sdf(m):
    m = m.astype(np.uint8)
    return cv2.distanceTransform(m, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - m, cv2.DIST_L2, 5)

def fit_to_mesh(img_rgba, view, warp=True):
    """Line the cut-out subject up with the model's silhouette for this view.
    1) uniform scale + shift chosen by best overlap (not the bounding box, which tails/ears throw off);
    2) a smooth non-rigid warp from the image's outline onto the model's outline.
    Returns an RGB image; its confidence (where the reference really covers the model) goes in CONF."""
    mm = mesh_mask(view)
    R = mm.shape[0]
    ys, xs = np.nonzero(mm)
    if not len(xs): return None
    al = np.asarray(img_rgba)[..., 3]
    iy, ix = np.nonzero(al > 128)
    crop = img_rgba.crop((ix.min(), iy.min(), ix.max() + 1, iy.max() + 1))
    cw, ch = crop.size
    mh, mw = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
    S = 256; k = S / R; small_mm = cv2.resize(mm.astype(np.uint8), (S, S), interpolation=cv2.INTER_NEAREST) > 0
    ca = np.asarray(crop)[..., 3] > 128
    best = (-1, None)
    base = min(mh / ch, mw / cw) if view in ("left", "right") else mh / ch
    for sc in np.linspace(0.85, 1.15, 13) * base:
        w, h = max(1, int(cw * sc * k)), max(1, int(ch * sc * k))
        a_s = cv2.resize(ca.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        cy0, cx0 = (ys.min() + mh / 2) * k - h / 2, (xs.min() + mw / 2) * k - w / 2
        for dy in range(-12, 13, 3):
            for dx in range(-24, 25, 3):
                y0, x0 = int(cy0 + dy), int(cx0 + dx)
                c = np.zeros((S, S), bool)
                ya, xa = max(y0, 0), max(x0, 0); yb, xb = min(y0 + h, S), min(x0 + w, S)
                if yb <= ya or xb <= xa: continue
                c[ya:yb, xa:xb] = a_s[ya - y0:yb - y0, xa - x0:xb - x0]
                iou = (c & small_mm).sum() / max((c | small_mm).sum(), 1)
                if iou > best[0]: best = (iou, (sc, y0 / k, x0 / k))
    iou0, (sc, y0, x0) = best
    big = crop.resize((max(1, int(cw * sc)), max(1, int(ch * sc))), Image.LANCZOS)
    canvas = Image.new("RGBA", (R, R), (0, 0, 0, 0)); canvas.paste(big, (int(x0), int(y0)), big)
    rgba = np.asarray(canvas).copy()
    am = rgba[..., 3] > 128
    if warp:
        # flow on the two signed-distance fields pulls the image outline onto the model outline
        def norm(d): return np.clip(d * 2 + 128, 0, 255).astype(np.uint8)
        dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        dis.setFinestScale(1)
        a8, b8 = (cv2.resize(norm(_sdf(m)), (512, 512)) for m in (mm, am))
        raw = dis.calc(a8, b8, None)                   # for each model pixel: where to sample the image
        # A warp that folds over itself copies features twice (a second "ghost" eye). Smooth it until
        # it never folds: the local stretch (Jacobian determinant) must stay positive everywhere on the model.
        m512 = cv2.resize(mm.astype(np.uint8), (512, 512), interpolation=cv2.INTER_NEAREST) > 0
        for sigma in (8, 12, 18, 27, 40, 60, 90):
            fl = cv2.GaussianBlur(raw, (0, 0), sigma)
            dux, duy = np.gradient(fl[..., 0], axis=1), np.gradient(fl[..., 0], axis=0)
            dvx, dvy = np.gradient(fl[..., 1], axis=1), np.gradient(fl[..., 1], axis=0)
            det = (1 + dux) * (1 + dvy) - duy * dvx
            if det[m512].min() > 0.5 and det[m512].max() < 2.0: break
        print(f"  {view}: warp smoothing {sigma}, stretch {det[m512].min():.2f}..{det[m512].max():.2f}", flush=True)
        flow = cv2.resize(fl * (R / 512), (R, R))
        gx, gy = np.meshgrid(np.arange(R, dtype=np.float32), np.arange(R, dtype=np.float32))
        rgba = cv2.remap(rgba, gx + flow[..., 0], gy + flow[..., 1], cv2.INTER_LINEAR, borderValue=0)
    am2 = rgba[..., 3] > 128
    iou1 = (am2 & mm).sum() / max((am2 | mm).sum(), 1)
    print(f"  {view}: overlap {iou0:.2f} after fit, {iou1:.2f} after warp", flush=True)
    # confidence: covered by the image, fading in from its edge (edges carry background halo)
    conf = cv2.GaussianBlur(cv2.erode(am2.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32), (0, 0), 3)
    rgb = rgba[..., :3].copy()
    hole = (~am2).astype(np.uint8)
    small = cv2.resize(rgb, (256, 256), interpolation=cv2.INTER_AREA)
    filled = cv2.inpaint(small, cv2.resize(hole, (256, 256), interpolation=cv2.INTER_NEAREST), 6, cv2.INPAINT_TELEA)
    rgb[hole > 0] = cv2.resize(filled, (R, R), interpolation=cv2.INTER_LINEAR)[hole > 0]
    out = Image.fromarray(rgb)
    CONF[id(out)] = conf
    return out

def _view_of_texture(render, tex, el, az, R):
    """What a texture looks like from a camera (Tencent's own render() is broken: it passes wrong arguments)."""
    from hy3dgen.texgen.differentiable_renderer.camera_utils import get_mv_matrix, transform_pos
    r_mv = get_mv_matrix(elev=el, azim=az, camera_distance=render.camera_distance, center=None)
    clip = transform_pos(render.camera_proj_mat, transform_pos(r_mv, render.vtx_pos, keepdim=True))
    rast, _ = render.raster_rasterize(clip, render.pos_idx, resolution=(R, R))
    uv, _ = render.raster_interpolate(render.vtx_uv[None, ...], rast, render.uv_idx)
    vis = torch.clamp(rast[..., -1:], 0, 1)[0]
    out = F.grid_sample(tex.permute(2, 0, 1)[None].float(), (uv[0] * 2 - 1)[None].float(), align_corners=True)
    return (out[0].permute(1, 2, 0) * vis).cpu().numpy(), vis[..., 0].cpu().numpy() > 0

def _feature_align(img, conf, ref, ref_ok, name, given=None):
    """Warp a reference drawing so its features (eye, mouth, ear) land where the front image already painted
    them on the model. Flow is measured only where the front is trusted, spread smoothly elsewhere, and
    smoothed until it never folds. img/ref: HxWx3 floats, conf: HxW, ref_ok: HxW bool."""
    R = img.shape[0]; S = 512
    if given is not None:                       # mirrored side: reuse the real side's correction, flipped
        flow = given[:, ::-1].copy(); flow[..., 0] *= -1
        print(f"  {name}: mirrored side, using the other side's feature alignment", flush=True)
        return _apply_flow(img, conf, flow, R, ref, name) + (None,)
    def g8(x): return cv2.resize((cv2.cvtColor((np.clip(x, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)), (S, S))
    a, b = g8(ref), g8(img)
    ok = cv2.resize(ref_ok.astype(np.uint8), (S, S), interpolation=cv2.INTER_NEAREST).astype(np.float32)
    ok = cv2.erode(ok, np.ones((9, 9), np.uint8))
    if ok.sum() < 500: return img, conf, None
    clahe = cv2.createCLAHE(2.0, (8, 8)); a, b = clahe.apply(a), clahe.apply(b)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setFinestScale(1)
    raw = dis.calc(a, b, None)
    for sigma in (6, 9, 14, 20, 30, 45):
        wb = cv2.GaussianBlur(ok, (0, 0), sigma)
        fl = cv2.GaussianBlur(raw * ok[..., None], (0, 0), sigma) / np.maximum(wb, 1e-3)[..., None]
        fl *= np.clip(wb / 0.15, 0, 1)[..., None]            # fade to no change far from trusted areas
        dux, duy = np.gradient(fl[..., 0], axis=1), np.gradient(fl[..., 0], axis=0)
        dvx, dvy = np.gradient(fl[..., 1], axis=1), np.gradient(fl[..., 1], axis=0)
        det = (1 + dux) * (1 + dvy) - duy * dvx
        if det.min() > 0.5 and det.max() < 2.0: break
    mag = np.linalg.norm(fl, axis=-1)
    print(f"  {name}: features aligned to the front (smoothing {sigma}, mean shift {mag[ok > 0].mean() * R / S:.1f}px, "
          f"max {mag.max() * R / S:.1f}px)", flush=True)
    flow = cv2.resize(fl * (R / S), (R, R))
    return _apply_flow(img, conf, flow, R, ref, name) + (flow,)

def _apply_flow(img, conf, flow, R, ref, name):
    gx, gy = np.meshgrid(np.arange(R, dtype=np.float32), np.arange(R, dtype=np.float32))
    mx, my = gx + flow[..., 0], gy + flow[..., 1]
    img2 = cv2.remap(img.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    conf2 = cv2.remap(conf.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderValue=0)
    if os.environ.get("ALIGN_DEBUG"):
        d = os.environ["ALIGN_DEBUG"]; os.makedirs(d, exist_ok=True)
        for k, im in (("front_seen", ref), ("before", img), ("after", img2)):
            Image.fromarray((np.clip(im, 0, 1) * 255).astype(np.uint8)).save(f"{d}/{name}_{k}.png")
    return img2, conf2

def confident_bake(self, views, camera_elevs, camera_azims, view_weights, method="fast"):
    """Tencent's bake, but each view's texels are weighted by that view's confidence, so model areas
    a reference doesn't cover (gaps, mismatched pose) are left to other views or the inpaint."""
    texs, coss = [], []
    # The front image matches the model best (the shape was built mostly from it). Your side/back drawings
    # often put features elsewhere (a bigger eye further back), so where the front sees the surface well,
    # those reference views are faded out and the front's features win. They still fill everything the front
    # can't see properly (far side of the head, ears, back).
    fcos = ftex = None
    for view, el, az in zip(views, camera_elevs, camera_azims):
        if el == 0 and az % 360 == 0:
            ftex, fcos, _ = self.render.back_project(view, el, az)
            break
    flows = {}
    order = sorted(range(len(views)), key=lambda i: (MIRRORED.get(id(views[i])) is not None) or
                   (i < len(VIEW_MIRROR) and VIEW_MIRROR[i] is not None))
    res = [None] * len(views)
    for i in order:
        view, el, az, w = views[i], camera_elevs[i], camera_azims[i], view_weights[i]
        mirror_of = MIRRORED.get(id(view), VIEW_MIRROR[i] if i < len(VIEW_MIRROR) else None)
        conf = CONF.get(id(view))
        if conf is None and i < len(VIEW_CONF): conf = VIEW_CONF[i]
        if conf is not None:
            rgb = np.asarray(view.resize(conf.shape[::-1])).astype(np.float32) / 255
            if ftex is not None and not (el == 0 and az % 360 == 0):
                trusted = torch.cat([ftex, (fcos > FRONT_TRUST).float()], -1)
                seen, vis = _view_of_texture(self.render, trusted, el, az, conf.shape[0])
                rgb, conf, fl = _feature_align(rgb, conf, seen[..., :3], vis & (seen[..., 3] > 0.5), f"view{int(az)}",
                                               given=flows.get(mirror_of) if mirror_of is not None else None)
                if fl is not None: flows[int(az) % 360] = fl
            im = np.concatenate([rgb, conf[..., None]], -1)
            t, c, _ = self.render.back_project(im, el, az)
            c = c * t[..., 3:4]; t = t[..., :3]
            if fcos is not None and not (el == 0 and az % 360 == 0):
                c = c * torch.clamp((FRONT_HI - fcos) / (FRONT_HI - FRONT_LO), 0, 1)
        else:
            t, c, _ = self.render.back_project(view, el, az)
        res[i] = (t, w * c ** BAKE_EXP)
    texs, coss = [r[0] for r in res], [r[1] for r in res]      # back in the caller's view order
    texture, trust = self.render.fast_bake_texture(texs, coss)
    return texture, trust > 1e-8
tp.Hunyuan3DPaintPipeline.bake_from_multiview = confident_bake

def reference_views():
    """The user's own back/left/right images, fitted to the model's silhouette from that side.
    A missing side is filled with the other side mirrored (weight dropped, as it's a guess)."""
    out, weight = {}, {}
    for v in ("back", "left", "right"):
        if getattr(a, v):
            f = fit_to_mesh(cutout(Image.open(getattr(a, v))), v)
            if f: out[v], weight[v] = f, WEIGHT[v]
    for v, other in (("left", "right"), ("right", "left")):
        if v not in out and getattr(a, other):
            f = fit_to_mesh(cutout(Image.open(getattr(a, other))).transpose(Image.FLIP_LEFT_RIGHT), v)
            if f: out[v], weight[v] = f, 0.4; MIRRORED[id(f)] = AZIM[other]
    return out, weight

if a.method == "hunyuan":
    free = free_ram_gb()
    print(f"free RAM {free:.1f} GiB (needs {a.min_free_gb:g}), offload: {a.offload}", flush=True)
    if free < a.min_free_gb:
        sys.exit(f"not enough free RAM to load {a.paint_model}: {free:.1f} GiB free, profile asks for "
                 f"{a.min_free_gb:g} GiB (min_free_gb in config.json). Close other programs or lower the ZFS ARC cap.")
    progress("loading", model=a.paint_model)
    # offload keeps the pipelines' fp16 weights on the CPU between steps on purpose; diffusers warns about
    # that every time ("cannot run with cpu device"), which is noise here
    import logging; logging.getLogger("diffusers.pipelines.pipeline_utils").setLevel(logging.ERROR)
    pipe = tp.Hunyuan3DPaintPipeline.from_pretrained("tencent/Hunyuan3D-2", subfolder=a.paint_model)
    pipe.config.device = "cuda"
    for m in pipe.models.values():
        m.device = "cuda"
        if a.offload == "model": m.pipeline.enable_model_cpu_offload()
        elif a.offload == "sequential": m.pipeline.enable_sequential_cpu_offload()
        else: m.pipeline.to("cuda")
        if hasattr(m.pipeline, "encode_prompt"):
            # the full (non-turbo) Paint builds its prompt embedding from a unet weight, which CPU offload
            # leaves on the CPU; its guidance step then mixes it with GPU tensors. Hand both back on the GPU.
            def _enc(*args, _orig=m.pipeline.encode_prompt, **kw):
                return tuple(t.to("cuda") if torch.is_tensor(t) else t for t in _orig(*args, **kw))
            m.pipeline.encode_prompt = _enc
    # Paint 2.0 is a single-reference model: extra views only add attention memory (3 views ran out of
    # VRAM on 8 GB), so it always gets the front image. Use "project" to apply the other views.
    ref = cutout(Image.open(a.front))
    mv = pipe.models["multiview_model"]
    _mv_call = mv.__call__
    ORDER = ["front", "left", "back", "right", "top", "bottom"]      # Paint's six cameras, in its order
    def mv_save(*args, **kw):
        views = _mv_call(*args, **kw)
        # Paint only sees the front image and invents the rest (the back comes out as a flat silhouette).
        # With a view set, use the user's real back/side images instead and give them proper weight.
        real, w = reference_views()
        if real:
            weights = pipe.config.candidate_view_weights   # same list object Paint already holds: edit in place
            for v, img in real.items():
                i = ORDER.index(v)
                VIEW_CONF.extend([None] * (len(ORDER) - len(VIEW_CONF))); VIEW_CONF[i] = CONF.get(id(img))
                VIEW_MIRROR.extend([None] * (len(ORDER) - len(VIEW_MIRROR))); VIEW_MIRROR[i] = MIRRORED.get(id(img))
                views[i] = img.resize(views[i].size, Image.LANCZOS); weights[i] = w[v]
            print(f"using your own {', '.join(real)} view(s) in place of Paint's", flush=True)
        if os.environ.get("PAINT_SAVE_VIEWS"):
            d = os.path.splitext(a.output)[0] + "_views"; os.makedirs(d, exist_ok=True)
            for name, im in zip(ORDER, views): im.save(f"{d}/{name}.png")
        return views
    pipe.models["multiview_model"] = type("MV", (), {"__call__": lambda self, *a2, **k2: mv_save(*a2, **k2)})()
    progress("painting")
    out = pipe(mesh, image=ref)
    out.export(a.output)
    print(f"textured {a.output} in {time.time()-t0:.0f}s, peak VRAM {torch.cuda.max_memory_allocated()/2**30:.2f} GiB", flush=True)
    progress("done", seconds=round(time.time() - t0)); sys.exit(0)

# the other methods only need Tencent's renderer/baker, not its paint models
from hy3dgen.texgen.differentiable_renderer.mesh_render import MeshRender
from hy3dgen.texgen.utils.uv_warp_utils import mesh_uv_wrap
cfg = tp.Hunyuan3DTexGenConfig("", "", "hunyuan3d-paint-v2-0-turbo")
pipe = tp.Hunyuan3DPaintPipeline.__new__(tp.Hunyuan3DPaintPipeline)
pipe.config, pipe.models = cfg, {}
R = 1024                                     # view resolution used for projection
pipe.render = MeshRender(default_resolution=R, texture_size=a.size)
mesh = mesh_uv_wrap(mesh)
pipe.render.load_mesh(mesh)

def bake(views):
    progress("baking", views=list(views))
    names = list(views)
    tex, mask = pipe.bake_from_multiview([views[v] for v in names], [0] * len(names),
                                         [AZIM[v] for v in names], [WEIGHT[v] for v in names], method="fast")
    tex = pipe.texture_inpaint(tex, (mask.squeeze(-1).cpu().numpy() * 255).astype(np.uint8))
    pipe.render.set_texture(tex)
    pipe.render.save_mesh().export(a.output)
    print(f"textured {a.output} from {', '.join(names)} in {time.time()-t0:.0f}s", flush=True)
    progress("done", seconds=round(time.time() - t0))

if a.method == "project":
    views = {"front": fit_to_mesh(cutout(Image.open(a.front)), "front")}
    real, w = reference_views(); views.update(real); WEIGHT.update(w)
    bake({k: v for k, v in views.items() if v is not None}); sys.exit(0)

# ------------------------------------------------------------------ klein / qwen repaint
sd_args = json.loads(a.sd_args)
work = tempfile.mkdtemp(prefix="tex_")
ref = os.path.join(work, "reference.png")
cutout(Image.open(a.front)).save(ref)
extra_refs = {v: getattr(a, v) for v in ("back", "left", "right") if getattr(a, v)}
want = (a.prompt.strip() + ". ") if a.prompt.strip() else ""
side_words = {"front": "front view", "back": "back view, seen from behind", "left": "side view of its left side",
              "right": "side view of its right side"}
views = {}
for i, v in enumerate(("front", "back", "left", "right")):
    progress(f"painting {v} view", n=i + 1, of=4)
    render = os.path.join(work, f"{v}_render.png"); clay_view(v).save(render)
    refs = [ref, render]
    if v in extra_refs: refs.append(extra_refs[v])
    if "front" in views: refs.append(os.path.join(work, "front_painted.png"))
    prompt = (f"Image 1 shows a character. Image 2 is an unpainted grey clay sculpture of the same character, "
              f"{side_words[v]}. Paint the clay sculpture in image 2 so it looks exactly like the character in image 1: "
              f"the same skin colour, eye colour, clothing colours, materials and markings, each on the matching body part"
              + (" (the painted front view in the last image shows the agreed colours)" if "front" in views else "")
              + f". {want}Keep the exact outline, pose, proportions and camera angle of image 2; only change the "
              "surface colours. No grey clay left. Even, flat studio lighting. Plain white background.")
    out = os.path.join(work, f"{v}_painted.png")
    cmd = ["sd-cli", "-p", prompt, "-o", out, "-W", str(R), "-H", str(R), "-s", str(a.seed + i)]
    for r in refs: cmd += ["-r", r]
    cmd += sd_args
    print(" ".join(cmd[:6]) + " ...", flush=True)
    rc = subprocess.run(cmd).returncode
    if rc != 0 or not os.path.exists(out):
        sys.exit(f"sd-cli failed on the {v} view (exit {rc})")
    fitted = fit_to_mesh(cutout(Image.open(out)), v)
    if fitted is None: sys.exit(f"nothing usable in the {v} view")
    views[v] = fitted
    vdir = os.path.splitext(a.output)[0] + "_views"; os.makedirs(vdir, exist_ok=True)
    Image.open(out).save(os.path.join(vdir, f"{v}.png"))   # keep the painted views to look at
bake(views)
