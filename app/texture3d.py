"""Texture a mesh. One script, five methods:

  hunyuan  Hunyuan3D-2.0 Paint: multiview diffusion from the front image; your front reference replaces
           Paint's 512 px front view at full resolution; the other views are Paint's (upscaled with
           RealESRGAN, colour-matched), replaced by your back/side pictures when you give a view set;
           neighbouring views are colour-matched where they meet
  project  paste the reference image(s) straight onto the model from the matching sides (fast, exact colours)
  klein    FLUX.2 klein repaints grey renders of the model to match the reference, then projects them
  qwen     same as klein with Qwen-Image-2.1
  repaint-area  repaint part of an already textured model (brush spheres) with klein/qwen, masked img2img
           from renders of it, guided by the reference images; no --area = refine the whole model

  python texture3d.py in.glb out.glb --method project --front f.png [--back b.png --left l.png --right r.png]
  python texture3d.py in.glb out.glb --method klein --front f.png --prompt "mossy stone" --sd-args '<json>'
  python texture3d.py in.glb out.glb --method repaint-area --start textured.glb --area area.json --front f.png \
      --prompt "dark leather wraps" --strength 0.6 --sd-args '<json>'

--front is the main reference (a single image counts as the front).
"""
import argparse, os, sys, time, json, subprocess, tempfile
import warnings
# said on every run, nothing to act on: library versions that are pinned together on purpose
for w in ("Support for Transformers", "The TBB threading layer", "Using a non-tuple sequence"): warnings.filterwarnings("ignore", message=w)

# Third-party model code (Hunyuan3D 2.0/2.1, TripoSG) lives in the image, not in this repo: /opt/vendor in images
# built from the current Dockerfiles, /app in older ones. $VENDOR overrides.
VENDOR = os.environ.get("VENDOR") or next((d for d in ("/opt/vendor", "/app") if os.path.isdir(os.path.join(d, "hy3d2"))), "/opt/vendor")
ap = argparse.ArgumentParser()
ap.add_argument("mesh"); ap.add_argument("output")
ap.add_argument("--method", choices=["hunyuan", "project", "repaint", "repaint-area", "klein", "qwen"], required=True,
                help="klein/qwen are old names for repaint (the model comes from --sd-args)")
ap.add_argument("--paint-model", default="hunyuan3d-paint-v2-0-turbo",
                help="hunyuan: hunyuan3d-paint-v2-0-turbo or hunyuan3d-paint-v2-0 (Paint 2.0, from tencent/Hunyuan3D-2), "
                     "or hunyuan3d-paintpbr-v2-1 (Paint 2.1: colour plus a metal/roughness map, from tencent/Hunyuan3D-2.1)")
ap.add_argument("--attn-mb", type=float, default=None,
                help="Paint: largest attention block in MiB; slices it smaller to fit (0 = fixed 1024-row slices). "
                     "Paint 2.1 attends across all its views at once and needs this on an 8 GB card (about 192)")
for v in ("front", "back", "left", "right"):
    ap.add_argument("--" + v)
ap.add_argument("--use-refs", choices=["all", "front", "none"], default="all",
                help="hunyuan: which of your pictures replace Paint's own views in the bake: all (front, back, sides), "
                     "front only, or none (keep the model's own views: Paint 2.1's clean albedo, no baked-in lighting)")
ap.add_argument("--offload", choices=["model", "sequential", "none"], default=os.environ.get("AS_PAINT20_OFFLOAD", "model"),
                help="Paint: model = whole parts swap between RAM and GPU (default); sequential = layer by layer "
                     "(least VRAM, slowest); none = everything on the GPU (fastest, needs the most VRAM)")
ap.add_argument("--min-free-gb", type=float, default=0,
                help="Paint: refuse to load unless this much system RAM is free (stops the kernel killing the job)")
ap.add_argument("--extra-free-gb", type=float, default=0,
                help="GiB of RAM the system frees on demand that /proc/meminfo doesn't count as available")
ap.add_argument("--prompt", default="")
ap.add_argument("--start", help="repaint-area: the textured model to change (its UVs and texture are kept)")
ap.add_argument("--area", help="repaint-area: JSON {points: [[x, y, z, radius], ...], bounds: [[min xyz], [max xyz]]}, "
                "brush spheres in the coordinates of a model with those bounds (the finished copy); none = whole model")
ap.add_argument("--strength", type=float, default=0.6, help="repaint-area: 1 = repaint freely, lower keeps more of the current texture")
ap.add_argument("--views", type=int, default=0, help="repaint-area: most camera angles to paint (0 = 3 for an area, 6 for the whole model)")
ap.add_argument("--painted", help="repaint: folder with front/back/left/right.png painted earlier; only bake them")
ap.add_argument("--sd-args", default="[]", help="JSON list: sd-cli model flags for klein/qwen")
ap.add_argument("--faces", type=int, default=int(os.environ.get("PAINT_FACES", "40000")))
ap.add_argument("--keep-mesh", action="store_true", help="don't clean or reduce the mesh: it was laid in quads (remesh.py), and that would break them")
ap.add_argument("--size", type=int, default=int(os.environ.get("PAINT_SIZE", "2048")))
ap.add_argument("--seed", type=int, default=1234)
ap.add_argument("--steps", type=int, default=0,
                help="Paint: diffusion steps for the full model (Tencent's default 30). Turbo always runs its 10 distilled steps")
a = ap.parse_args()
if a.attn_mb is None:   # the GPU profile's value applies to Paint 2.1, which attends across all its views at once
    a.attn_mb = float(os.environ.get("AS_PAINT21_ATTN_MB", "0")) if "paintpbr" in a.paint_model else 0
if not a.front: sys.exit("--front (the main reference image) is required")

import torch, torch.nn.functional as F
_sdpa = F.scaled_dot_product_attention
CHUNK = int(os.environ.get("ATTN_CHUNK", "1024"))
def chunked_sdpa(q, k, v, attn_mask=None, dropout_p=0.0, is_causal=False, scale=None, **kw):
    rows = CHUNK
    if a.attn_mb:      # as many query rows as keep this slice's attention scores within the budget
        per_row = q[..., :1, :1].numel() * k.shape[-2] * q.element_size()
        rows = max(8, int(a.attn_mb * 2**20 // max(per_row, 1)))
    if q.is_cuda and attn_mask is None and not is_causal and q.shape[-2] > rows:
        return torch.cat([_sdpa(q[..., i:i + rows, :], k, v, dropout_p=dropout_p, scale=scale, **kw)
                          for i in range(0, q.shape[-2], rows)], dim=-2)
    return _sdpa(q, k, v, attn_mask=attn_mask, dropout_p=dropout_p, is_causal=is_causal, scale=scale, **kw)
F.scaled_dot_product_attention = chunked_sdpa

import plat
try: import custom_rasterizer                              # compiled, in the Docker images
except ImportError: import soft_raster; sys.modules["custom_rasterizer"] = soft_raster
sys.path.insert(0, os.path.join(VENDOR, "hy3d2"))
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
    if img.mode == "RGBA" and img.getextrema()[3][0] < 200:     # (a real cut-out goes down to 0)
        return img
    from rembg import new_session, remove
    _rembg = _rembg or new_session(os.environ.get("REMBG_MODEL", "u2net"))
    return remove(img.convert("RGB"), session=_rembg)

def free_ram_gb(extra=0.0):
    """MemAvailable, plus `extra` GiB the system frees on demand but doesn't report as available
    (config.json system.free_ram_extra_gb, e.g. for a filesystem cache that sits outside the page cache)."""
    return plat.memory()[1] / 2**30 + max(0.0, extra)

AZIM_PAINT = [0, 90, 180, 270, 0, 180]          # Paint's six cameras (front, left, back, right, top, bottom)
_upscaler = False
def upscale(img, size):
    """A view stretched to size x size. RealESRGAN (x4) when spandrel and the weights are there, else Lanczos."""
    global _upscaler
    img = img.convert("RGB")
    if img.size[0] >= size: return img.resize((size, size), Image.LANCZOS)
    path = os.environ.get("UPSCALE_MODEL", "/models/upscale/RealESRGAN_x4plus.pth")
    if _upscaler is False:
        _upscaler = None
        try:
            from spandrel import ModelLoader
            _upscaler = ModelLoader().load_from_file(path).eval()
            print(f"upscaling views with {os.path.basename(path)} (x{_upscaler.scale})", flush=True)
        except Exception as e:
            print(f"no upscaler ({type(e).__name__}: {e}); views are only resized", flush=True)
    if _upscaler is None: return img.resize((size, size), Image.LANCZOS)
    try:
        m = _upscaler.to("cuda")
        half = getattr(m, "supports_half", False)
        if half: m.model.half()
        x = torch.from_numpy(np.array(img)).permute(2, 0, 1)[None].float().div(255)
        # in overlapping tiles: a whole 512 px view peaks at ~5.5 GiB on the GPU, a 256+32 px tile at ~1.5
        T, O, s = int(os.environ.get("UPSCALE_TILE", "256")), 16, _upscaler.scale
        H, W = x.shape[2:]
        y = torch.zeros(1, 3, H * s, W * s)
        with torch.no_grad():
            for t0 in range(0, H, T):
                for l0 in range(0, W, T):
                    a0, b0 = max(t0 - O, 0), max(l0 - O, 0)
                    tile = x[:, :, a0:min(t0 + T + O, H), b0:min(l0 + T + O, W)].cuda()
                    r = m(tile.half() if half else tile).float().cpu()
                    y[:, :, t0 * s:min(t0 + T, H) * s, l0 * s:min(l0 + T, W) * s] = \
                        r[:, :, (t0 - a0) * s:(min(t0 + T, H) - a0) * s, (l0 - b0) * s:(min(l0 + T, W) - b0) * s]
        out = Image.fromarray((y[0].permute(1, 2, 0).clamp(0, 1) * 255).byte().numpy())
        m.to("cpu"); torch.cuda.empty_cache()
    except torch.cuda.OutOfMemoryError:
        print("upscaler ran out of VRAM; this view is only resized", flush=True)
        _upscaler.to("cpu"); torch.cuda.empty_cache()
        return img.resize((size, size), Image.LANCZOS)
    return out.resize((size, size), Image.LANCZOS)

def mask_at(elev, azim, res):
    """Where the model covers the image from this camera."""
    n = np.asarray(pipe.render.render_normal(elev, azim, resolution=res, use_abs_coor=True, return_type="pl").convert("RGB")).astype(int)
    return np.abs(n - 255).sum(-1) > 6

def match_colors(img, ref, ref_mask, mask, amount=0.7):
    """Shift an invented view's colours (LAB mean and spread, inside the model) toward the reference's."""
    if ref_mask.sum() < 500 or mask.sum() < 500: return img
    lab = lambda im: cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2LAB).astype(np.float32)
    a_, r_ = lab(img), lab(ref)
    rm = cv2.resize(ref_mask.astype(np.uint8), r_.shape[1::-1], interpolation=cv2.INTER_NEAREST) > 0
    m = cv2.resize(mask.astype(np.uint8), a_.shape[1::-1], interpolation=cv2.INTER_NEAREST) > 0
    out = a_.copy()
    for c in range(3):
        mu, sd = a_[..., c][m].mean(), a_[..., c][m].std() + 1e-3
        rmu, rsd = r_[..., c][rm].mean(), r_[..., c][rm].std() + 1e-3
        t = (a_[..., c] - mu) * np.clip(rsd / sd, 0.7, 1.4) + rmu
        out[..., c] = np.where(m, a_[..., c] + amount * (t - a_[..., c]), a_[..., c])
    return Image.fromarray(cv2.cvtColor(out.clip(0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB))

# ------------------------------------------------------------------ mesh prep
progress("preparing mesh")
if a.method != "repaint-area":         # area repaint keeps the textured model exactly as it is
    mesh = trimesh.load(a.mesh, force="mesh")
    n0 = len(mesh.faces)
    if not (a.keep_mesh and n0 <= a.faces): mesh = FaceReducer()(DegenerateFaceRemover()(FloaterRemover()(mesh)), max_facenum=a.faces)
    print(f"mesh {n0} -> {len(mesh.faces)} faces", flush=True)

def clean_uv_wrap(m):
    """Tencent's unwrap with xatlas packing tuned for the real texture: islands packed for a.size pixels with a
    2-texel gap (no colour bleeding between islands at full size or the first mip level) and best-fit packing
    (more of the atlas used). The number of islands follows the model's folds (fur flaps, spikes) and can't be
    tuned away: measured on Mawg, every chart setting and smoothing/remeshing first left ~2,600 islands."""
    import xatlas
    if isinstance(m, trimesh.Scene): m = m.dump(concatenate=True)
    at = xatlas.Atlas(); at.add_mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32))
    po = xatlas.PackOptions()
    po.resolution, po.padding, po.bilinear, po.blockAlign = a.size, int(os.environ.get("UV_PADDING", "2")), True, True
    po.bruteForce = os.environ.get("UV_BRUTE", "1") != "0"
    t = time.time(); at.generate(xatlas.ChartOptions(), po)
    vm, idx, uv = at[0]
    m.vertices, m.faces = m.vertices[vm], idx
    m.visual.uv = uv
    print(f"UV unwrap: {at.chart_count} islands, {at.utilization if np.isscalar(at.utilization) else float(np.mean(at.utilization)):.0%} "
          f"of the {a.size}px atlas used, {po.padding}px gaps ({time.time() - t:.1f}s)", flush=True)
    return m
tp.mesh_uv_wrap = clean_uv_wrap      # Paint calls this name from its own module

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
    # the mesh is cut apart where the texture is: shaded piece by piece, every cut shows as a crease that isn't there
    at = np.unique(np.round(np.asarray(pipe.render.vtx_pos.cpu()), 5), axis=0, return_inverse=True)[1].ravel(); real = trimesh.geometry.mean_vertex_normals
    trimesh.geometry.mean_vertex_normals = lambda vertex_count, faces, face_normals, **k: real(vertex_count=at.max() + 1, faces=at[np.asarray(faces)], face_normals=np.asarray(face_normals), **k)[at]
    try: n = np.asarray(pipe.render.render_normal(0, AZIM[view], use_abs_coor=False, return_type="pl").convert("RGB")).astype(np.float32) / 127.5 - 1
    finally: trimesh.geometry.mean_vertex_normals = real
    bg = (np.abs(n - 1).sum(-1) < 0.05)
    # In these normals x points to the picture's left and z away from the camera. (Lit as if z came towards it, the model was one
    # near-black shape without a face: the image model had to guess where the eyes go, and took a side for a front.)
    light = np.array([0.35, 0.45, -0.82]); light /= np.linalg.norm(light)
    shade = np.clip((n * light).sum(-1), 0, 1) * 0.65 + 0.3
    img = np.repeat((shade * 235)[..., None], 3, -1)
    img[bg] = 255
    return Image.fromarray(img.astype(np.uint8))

def mesh_mask(view):
    n = np.asarray(normal_view(view)).astype(int)
    return (np.abs(n - 255).sum(-1) > 6)      # background renders pure white

MATCH = {}         # view -> how well the last picture's outline covered the model's, before it was bent to it (0..1)
CONF = {}          # view image id -> per-pixel confidence (0..1), used by the bake
_KEEP = []         # every image keyed in CONF/MIRRORED stays alive, so Python never reuses its id for another
                   # image (a reused id handed one view another view's mask: half a back left unpainted)
MIRRORED = {}      # view image id -> azimuth of the real side it was mirrored from
VIEW_MIRROR = []   # same by view position, for Paint
VIEW_CONF = []     # same, by view position, for Paint (it resizes the views, which makes new images)
BAKE_EXP = float(os.environ.get("BAKE_EXP", "6"))
# front priority: reference side/back views fade out where the front faces the surface (cos above LO..HI)
# (cos 0.5..0.75 = 41..60 degrees off the front: past that the front's picture is stretched across the surface,
#  and the side views, laid out by Paint, fit the mesh and see it more squarely)
FRONT_LO, FRONT_HI = float(os.environ.get("FRONT_LO", "0.5")), float(os.environ.get("FRONT_HI", "0.75"))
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
    crop = img_rgba.crop((int(ix.min()), int(iy.min()), int(ix.max()) + 1, int(iy.max()) + 1))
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
    MATCH[view] = iou0
    # confidence: covered by the image, fading in from its edge (edges carry background halo)
    # (edges carry background halo; it grows with how far the picture was enlarged: 2 source pixels)
    e = max(2, int(round(2 * sc)))
    conf = cv2.GaussianBlur(cv2.erode(am2.astype(np.uint8), np.ones((2 * e + 1, 2 * e + 1), np.uint8)).astype(np.float32),
                            (0, 0), max(3.0, e / 2))
    rgb = rgba[..., :3].copy()
    hole = (~am2).astype(np.uint8)
    small = cv2.resize(rgb, (256, 256), interpolation=cv2.INTER_AREA)
    filled = cv2.inpaint(small, cv2.resize(hole, (256, 256), interpolation=cv2.INTER_NEAREST), 6, cv2.INPAINT_TELEA)
    rgb[hole > 0] = cv2.resize(filled, (R, R), interpolation=cv2.INTER_LINEAR)[hole > 0]
    out = Image.fromarray(rgb)
    CONF[id(out)] = conf; _KEEP.append(out)
    return out

def sit(img, view):
    """A matching outline says nothing about the face inside it: a model that repaints a grey render keeps the outline and draws the eyes,
    nose and mouth where it likes. Shift the painted view until its features sit on the modelled ones (the grey render shows where those
    are), then fill what the shift uncovered at the edge with the colour next to it. Returns a new picture with its own CONF."""
    from paint6 import settle, spread
    conf = CONF[id(img)]; R = conf.shape[0]; M = mesh_mask(view)
    rgb = np.asarray(img).astype(np.float32) / 255; W = np.dstack([rgb, (conf > 0.5).astype(np.float32)])
    dx, dy = settle(W, np.asarray(clay_view(view).resize((R, R))).astype(np.float32) / 255, M)
    w = M.astype(np.float32); raw = dx * w, dy * w
    for soft in (12, 20, 30, 45):                    # a face squeezed or folded is worse than one a little off: as smooth as it takes
        k = cv2.GaussianBlur(w, (0, 0), soft * R / 1024) + 1e-3; dx, dy = (cv2.GaussianBlur(x, (0, 0), soft * R / 1024) / k for x in raw)
        fold = ((1 + np.gradient(dx, axis=1)) * (1 + np.gradient(dy, axis=0)) - np.gradient(dx, axis=0) * np.gradient(dy, axis=1))[M]
        if np.percentile(fold, 0.1) > 0.45 and np.percentile(fold, 99.9) < 1.9: break
    else:
        print(f"  {view}: its features can't be moved onto the shape without tearing, left where they were painted", flush=True); return img
    gy, gx = np.mgrid[:R, :R].astype(np.float32); W = cv2.remap(W, gx + dx, gy + dy, cv2.INTER_LINEAR)
    good = W[..., 3] > 0.99
    if not good.any(): return img
    iy, ix = spread(good); out = Image.fromarray((W[iy, ix, :3].clip(0, 1) * 255).astype(np.uint8))
    print(f"  {view}: moved by up to {np.hypot(dx, dy)[M].max() / R * 100:.1f}% to sit on the shape", flush=True)
    CONF[id(out)] = conf; _KEEP.append(out)
    return out

def tones(img, drawn, conf, conf_drawn):
    """An image model that paints a sculpture also lights it: dark skin comes back pale, a flat cartoon as a photo of a toy. The painted front
    and your picture show the same spots of the model, so read off which colour each painted colour should have been.
    -> a function that corrects any painted view the same way, or None."""
    lab = lambda x: cv2.cvtColor(np.asarray(x.convert("RGB")).astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    small = lambda x, how: cv2.resize(x, (256, 256), interpolation=how)
    on = (small(conf, cv2.INTER_AREA) > 0.9) & (small(conf_drawn, cv2.INTER_AREA) > 0.9)
    if on.sum() < 500: return None
    p, d = small(lab(img), cv2.INTER_AREA)[on], small(lab(drawn), cv2.INTER_AREA)[on]
    cv2.setRNGSeed(1); _, l, c = cv2.kmeans(p, 20, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 0.1), 3, cv2.KMEANS_PP_CENTERS)
    l = l.ravel(); keep = [i for i in range(len(c)) if (l == i).sum() >= max(20, 0.003 * len(l))]
    c = c[keep]; to = np.array([np.median(d[l == i], 0) for i in keep], np.float32)      # the middle one: ink lines and small shifts don't count
    print(f"  colours read from your picture: off by {np.linalg.norm(np.median(d - p, 0)):.0f} (of 100) before", flush=True)
    def fix(im):
        x = lab(im); q = x.reshape(-1, 3); out = np.empty_like(q)
        for i in range(0, len(q), 200000):
            r = ((q[i:i + 200000, None] - c) ** 2).sum(-1) / (2 * 8.0 ** 2); w = np.exp(r.min(1, keepdims=True) - r)
            out[i:i + 200000] = q[i:i + 200000] + (w / w.sum(1, keepdims=True)) @ (to - c)
        return Image.fromarray((cv2.cvtColor(out.reshape(x.shape), cv2.COLOR_LAB2RGB).clip(0, 1) * 255).astype(np.uint8))
    return fix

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

HARMONISE = os.environ.get("HARMONISE", "1") != "0"
def harmonise(img, target, ov, name):
    """Shift a view's colours toward what the views already baked show where both cover the model, so
    neighbouring views meet without a visible change of colour or brightness (different lighting in your
    pictures, Paint's drift). The shift is smooth and local: it fades away from where the views overlap, so a
    view is never re-tinted as a whole from what a thin rim seen at a grazing angle shows (that turned a whole
    back pink). Low frequencies only: it never moves or copies detail."""
    if ov.sum() < 0.002 * ov.size: return img
    R = img.shape[0]; S = 512
    d = target - img
    small = lambda x: cv2.resize(x, (S, S), interpolation=cv2.INTER_AREA)
    om = cv2.resize(ov.astype(np.uint8), (S, S), interpolation=cv2.INTER_NEAREST) > 0
    loc, w = _low(small(d.astype(np.float32)), om, 8)
    loc *= np.clip(w / 0.5, 0, 1)[..., None]
    print(f"  {name}: colours matched to the views baked before it where they meet "
          f"(median shift there {' '.join(f'{x * 255:+.0f}' for x in np.median(d[ov], axis=0))} RGB)", flush=True)
    return np.clip(img + cv2.resize(loc, (R, R)), 0, 1)

def solid(t, c):
    """A view is laid on the texture pixel by pixel; where the texture is finer than the view, unpainted pinholes stay between them, and another
    view's colour shows through as speckles. Fill them from the painted texels next to them."""
    x = torch.cat([t * (c > 0), c, (c > 0).float()], -1).permute(2, 0, 1)[:, None].float()
    g = torch.tensor([1., 3., 4., 3., 1.], device=x.device); k = (g[:, None] * g)[None, None] / g.sum() ** 2
    x = F.conv2d(x, k, padding=2)[:, 0].permute(1, 2, 0); w = x[..., -1:]
    hole = (c <= 0) & (w > 0.12)
    return torch.where(hole, x[..., :-2] / w.clamp(min=1e-6), t.float()), torch.where(hole, x[..., -2:-1] / w.clamp(min=1e-6), c.float())

def confident_bake(self, views, camera_elevs, camera_azims, view_weights, method="fast"):
    """Tencent's bake, but each view's texels are weighted by that view's confidence, so model areas
    a reference doesn't cover (gaps, mismatched pose) are left to other views or the inpaint."""
    texs, coss = [], []
    # The front image matches the model best (the shape was built mostly from it). Your side/back drawings
    # often put features elsewhere (a bigger eye further back), so where the front sees the surface well,
    # those reference views are faded out and the front's features win. They still fill everything the front
    # can't see properly (far side of the head, ears, back).
    fcos = ftex = None
    for i, (view, el, az) in enumerate(zip(views, camera_elevs, camera_azims)):
        if el == 0 and az % 360 == 0:
            ftex, fcos = solid(*self.render.back_project(view, el, az)[:2])
            # only the front's own picture counts here, not the gaps Paint filled in
            fc = CONF.get(id(view), VIEW_CONF[i] if i < len(VIEW_CONF) else None)
            if fc is not None:
                fct, _ = solid(*self.render.back_project(cv2.resize(fc.astype(np.float32), view.size)[..., None], el, az)[:2])
                fcos = fcos * fct[..., :1]
            break
    flows = {}
    order = sorted(range(len(views)), key=lambda i: (MIRRORED.get(id(views[i])) is not None) or
                   (i < len(VIEW_MIRROR) and VIEW_MIRROR[i] is not None))
    res = [None] * len(views)
    acc_t = acc_w = None
    for i in order:
        view, el, az, w = views[i], camera_elevs[i], camera_azims[i], view_weights[i]
        mirror_of = MIRRORED.get(id(view), VIEW_MIRROR[i] if i < len(VIEW_MIRROR) else None)
        conf = CONF.get(id(view))
        if conf is None and i < len(VIEW_CONF): conf = VIEW_CONF[i]
        if HARMONISE and acc_w is not None:
            rgb0 = np.asarray(view.convert("RGB")).astype(np.float32) / 255
            Rv = rgb0.shape[0]
            comp = torch.cat([acc_t / torch.clamp(acc_w, min=1e-8), (acc_w > 1e-3).float()], -1)
            seen, vis = _view_of_texture(self.render, comp, el, az, Rv)
            ov = vis & (seen[..., 3] > 0.5)
            if conf is not None: ov &= cv2.resize(conf.astype(np.float32), (Rv, Rv)) > 0.5
            view = Image.fromarray((harmonise(rgb0, seen[..., :3], ov, f"view{int(az)}/{int(el)}") * 255).astype(np.uint8))
        if conf is not None:
            rgb = np.asarray(view.resize(conf.shape[::-1])).astype(np.float32) / 255
            if ftex is not None and not (el == 0 and az % 360 == 0):
                trusted = torch.cat([ftex, (fcos > FRONT_TRUST).float()], -1)
                seen, vis = _view_of_texture(self.render, trusted, el, az, conf.shape[0])
                rgb, conf, fl = _feature_align(rgb, conf, seen[..., :3], vis & (seen[..., 3] > 0.5), f"view{int(az)}",
                                               given=flows.get(mirror_of) if mirror_of is not None else None)
                if fl is not None: flows[int(az) % 360] = fl
            im = np.concatenate([rgb, conf[..., None]], -1)
            t, c = solid(*self.render.back_project(im, el, az)[:2])
            c = c * t[..., 3:4]; t = t[..., :3]
            if fcos is not None and not (el == 0 and az % 360 == 0):
                c = c * torch.clamp((FRONT_HI - fcos) / (FRONT_HI - FRONT_LO), 0, 1)
        else:
            t, c = solid(*self.render.back_project(view, el, az)[:2])
        res[i] = (t, w * c ** BAKE_EXP)
        acc_t = t * res[i][1] if acc_t is None else acc_t + t * res[i][1]
        acc_w = res[i][1] if acc_w is None else acc_w + res[i][1]
    texs, coss = [r[0] for r in res], [r[1] for r in res]      # back in the caller's view order
    texture, trust = self.render.fast_bake_texture(texs, coss)
    if os.environ.get("BAKE_DEBUG"):
        # the model coloured by which camera painted each part: front white, left red, back blue,
        # right green, top yellow, bottom magenta; black = no view, left to the inpaint
        d = os.environ["BAKE_DEBUG"]; os.makedirs(d, exist_ok=True)
        pal = [(1, 1, 1), (1, 0, 0), (0, 0, 1), (0, 1, 0), (1, 1, 0), (1, 0, 1)]
        tot = sum(c for c in coss)
        mix = sum(torch.tensor(pal[i % 6], device=c.device, dtype=torch.float32).view(1, 1, 3) * c
                  for i, c in enumerate(coss)) / torch.clamp(tot, min=1e-8)
        self.render.set_texture(mix.clamp(0, 1)); self.render.save_mesh().export(os.path.join(d, "views.glb"))
        self.render.set_texture(texture.clamp(0, 1)); self.render.save_mesh().export(os.path.join(d, "raw.glb"))
    return texture, trust > 1e-8
_tencent_bake = tp.Hunyuan3DPaintPipeline.bake_from_multiview     # plain weighted bake: for Paint 2.1's metal/roughness views
tp.Hunyuan3DPaintPipeline.bake_from_multiview = confident_bake

def _low(x, ok, sigma):
    """x averaged over the pixels in ok, smoothly spread to the rest (normalised convolution)."""
    w = cv2.GaussianBlur(ok.astype(np.float32), (0, 0), sigma)
    v = cv2.GaussianBlur(x * ok[..., None], (0, 0), sigma) / np.maximum(w, 1e-4)[..., None]
    return v, w

# off by default: on fresh seeds it blurred backs (Mawg's belt) and ghosted features (doubled horns) more often
# than it fixed misplaced ones; REF_CHECK=1 turns it on for a view set whose side/back pictures disagree with the mesh
REF_CHECK = os.environ.get("REF_CHECK", "0") != "0"
PAINT_TRUST = float(os.environ.get("PAINT_TRUST", "0.35"))
AGREE_LO, AGREE_HI = float(os.environ.get("AGREE_LO", "1.6")), float(os.environ.get("AGREE_HI", "2.6"))
COLOUR_SCALE = float(os.environ.get("COLOUR_SCALE", "20"))   # px at 512: how local the re-colouring is
DETAIL_SCALE = float(os.environ.get("DETAIL_SCALE", "3"))    # px at 512: finer than this comes from your picture
def check_against_paint(img, conf, guide, view):
    """Your side/back pictures are drawn separately from the front and rarely match this model part for part:
    an eye sits where the mesh has mane, a tail is drawn across the shorts while the mesh's tail points
    straight back. Pasting them on puts those parts in the wrong place. Paint's own view of the same side is
    drawn from the model's shape and the front image, so its layout always fits the mesh.
    So the view baked from this side takes its layout and broad colours from Paint's view, re-coloured to
    your picture over large areas, and its fine texture (fur, spots, cloth grain: finer than DETAIL_SCALE)
    from your picture, lined up with Paint's view first, except where the two clearly show different things.
    When the two can't be lined up at all your picture is used as it is.
    Returns the image to bake and its confidence."""
    mm = mesh_mask(view); R = mm.shape[0]; S = 512
    ref = np.asarray(img.convert("RGB")).astype(np.float32) / 255
    gd = np.asarray(guide.convert("RGB").resize((R, R), Image.LANCZOS)).astype(np.float32) / 255
    sm = cv2.resize(mm.astype(np.uint8), (S, S), interpolation=cv2.INTER_NEAREST) > 0
    def g8(x):
        g = cv2.resize(cv2.cvtColor((np.clip(x, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY), (S, S),
                       interpolation=cv2.INTER_AREA)
        g = np.where(sm, g, int(g[sm].mean())).astype(np.uint8)
        return cv2.createCLAHE(2.0, (8, 8)).apply(g)
    # 1) move your picture's features onto Paint's layout (smooth, never folding)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setFinestScale(1)
    raw = dis.calc(g8(gd), g8(ref), None)
    ok = cv2.erode(sm.astype(np.float32), np.ones((5, 5), np.uint8))
    for sigma in (6, 9, 14, 20, 30, 45):
        fl, wb = _low(raw, ok > 0, sigma)
        fl *= np.clip(wb / 0.15, 0, 1)[..., None]
        dux, duy = np.gradient(fl[..., 0], axis=1), np.gradient(fl[..., 0], axis=0)
        dvx, dvy = np.gradient(fl[..., 1], axis=1), np.gradient(fl[..., 1], axis=0)
        det = (1 + dux) * (1 + dvy) - duy * dvx
        if det[sm].min() > 0.5 and det[sm].max() < 2.0: break
    folds = not (det[sm].min() > 0.5 and det[sm].max() < 2.0)
    if folds or np.abs(fl[sm]).max() > 0.08 * S:
        # no smooth, fold-free warp lines them up, or it would move things a long way: the two pictures differ
        # too much for that, so don't warp at all (only fine detail is taken from it anyway)
        # no smooth, fold-free warp lines your picture up with Paint's view, or it would move things a long way:
        # they differ too much for Paint's layout to be worth more than your own picture (often Paint's view
        # is the poor one, e.g. a near-flat turbo view), so use your picture as it is
        print(f"  {view}: using your picture as it is (it can't be lined up with Paint's view: "
              f"{'the warp would fold' if folds else 'shift too large'})", flush=True)
        return img, conf
    flow = cv2.resize(fl * (R / S), (R, R))
    gx, gy = np.meshgrid(np.arange(R, dtype=np.float32), np.arange(R, dtype=np.float32))
    ref = cv2.remap(ref, gx + flow[..., 0], gy + flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    conf = cv2.remap(conf.astype(np.float32), gx + flow[..., 0], gy + flow[..., 1], cv2.INTER_LINEAR, borderValue=0)
    # 2) where do they still disagree? blurred Lab colour, each scaled to its own spread on the model
    def lab(x):
        l = cv2.resize(cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_RGB2LAB), (S, S), interpolation=cv2.INTER_AREA)
        l = cv2.GaussianBlur(l, (0, 0), 4)
        for c in range(3): l[..., c] = (l[..., c] - l[..., c][sm].mean()) / (l[..., c][sm].std() + 1e-3)
        return l
    d = np.sqrt(((lab(ref) - lab(gd)) ** 2 * np.array([0.5, 1, 1], np.float32)).sum(-1))
    agree = np.clip((AGREE_HI - d) / (AGREE_HI - AGREE_LO), 0, 1)
    agree = cv2.GaussianBlur(np.where(sm, agree, 1).astype(np.float32), (0, 0), 3)
    # 3) Layout and broad colour from Paint (it always fits the mesh), re-coloured to your picture over large
    #    areas; fine texture (fur, spots, cloth grain) from your picture, except where the two clearly show
    #    different things. Nothing the size of an eye or a tail can come from your picture in the wrong place.
    small = lambda x: cv2.resize(x, (S, S), interpolation=cv2.INTER_AREA)
    shift, _ = _low(small(ref - gd), sm, COLOUR_SCALE)
    gd = np.clip(gd + cv2.resize(shift, (R, R)), 0, 1)
    sd = DETAIL_SCALE * R / S
    hp = ref - cv2.GaussianBlur(ref, (0, 0), sd)
    A = cv2.resize(agree, (R, R))[..., None]
    out = cv2.GaussianBlur(gd, (0, 0), sd) + hp * A + (gd - cv2.GaussianBlur(gd, (0, 0), sd)) * (1 - A)
    mv = np.abs(flow).max() if flow is not None else 0
    print(f"  {view}: Paint's {view} view in your picture's colours, with your picture's fine detail "
          f"({f'lined up: smoothing {sigma}, max shift {mv:.0f}px; ' if mv else ''}"
          f"detail left out on {(1 - agree[sm]).mean():.0%})", flush=True)
    if os.environ.get("ALIGN_DEBUG"):
        dd = os.environ["ALIGN_DEBUG"]; os.makedirs(dd, exist_ok=True)
        Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8)).save(f"{dd}/{view}_checked.png")
        Image.fromarray((agree * 255).astype(np.uint8)).save(f"{dd}/{view}_agree.png")
    # covers the whole model from this side now, not just where your picture reached
    return Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8)), np.maximum(conf, mm.astype(np.float32) * 0.8)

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
            if f: out[v], weight[v] = f, 0.4; MIRRORED[id(f)] = AZIM[other]; _KEEP.append(f)
    return out, weight

def model_dir(*names):
    """The first of these folders that exists under $HY3DGEN_MODELS (where download-models.sh puts them)."""
    root = os.environ.get("HY3DGEN_MODELS", "/models/Hunyuan")
    for n in names:
        if os.path.isdir(os.path.join(root, n)): return os.path.join(root, n)
    sys.exit(f"model folder not found under {root}: {' or '.join(names)} (run scripts/download-models.sh)")

MR_VIEWS = []      # Paint 2.1's metal/roughness views, baked after its colour views
class Paint21:
    """Hunyuan3D-2.1 Paint (PBR) standing in for Paint 2.0's multiview model: same six cameras and the same
    normal + position renders in, colour views out (it paints albedo itself, so it gets your picture as it is,
    not delighted), plus a metal/roughness view per camera kept in MR_VIEWS.
    Fitting it on an 8 GB card: dinov2-giant (4.5 GB) and the CLIP text encoder run once per job, on the CPU;
    the UNet (3.9 GB fp16) and VAE stay on the GPU; attention across all views is sliced (--attn-mb); the
    12 output images are decoded one at a time. Measured on an RX 5500 XT: 6 views at 512 px, about 130 s a
    step after the first, 15 steps in 36 min, peak 6.5 GiB."""
    SIZE = int(os.environ.get("AS_PAINT21_VIEW_SIZE", "512"))          # GPU profile: paint21_view_size
    TEXT_DEV = "cuda" if os.environ.get("AS_PAINT21_TEXT_ENCODER", "cpu") == "gpu" else "cpu"
    DINO_DEV = "cuda" if os.environ.get("AS_PAINT21_IMAGE_ENCODER", "cpu") == "gpu" else "cpu"
    def __init__(self):
        from diffusers import DiffusionPipeline, UniPCMultistepScheduler
        code = os.environ.get("HY3DPAINT21", os.path.join(VENDOR, "hy3dpaint21", "hunyuanpaintpbr"))
        p = DiffusionPipeline.from_pretrained(
            model_dir("Hunyuan3D-2.1/hunyuan3d-paintpbr-v2-1", "tencent/Hunyuan3D-2.1/hunyuan3d-paintpbr-v2-1"),
            custom_pipeline=code, torch_dtype=torch.float16)
        p.scheduler = UniPCMultistepScheduler.from_config(p.scheduler.config, timestep_spacing="trailing")
        p.set_progress_bar_config(disable=True)
        p.to("cuda")
        if self.TEXT_DEV == "cpu":
            p.text_encoder.to("cpu", torch.float32)        # one prompt per job: not worth 0.7 GB of VRAM
            _enc = p.encode_prompt
            def enc_cpu(*args, **kw):
                kw["device"] = "cpu"; args = list(args)
                if len(args) > 1: args[1] = "cpu"
                return tuple(t.to("cuda", torch.float16) if torch.is_tensor(t) else t for t in _enc(*args, **kw))
            p.encode_prompt = enc_cpu
        print(f"Paint 2.1 placement: UNet and VAE on the GPU, text encoder on the {self.TEXT_DEV.replace('cuda', 'GPU').upper()}, "
              f"image encoder (dinov2) on the {self.DINO_DEV.replace('cuda', 'GPU').upper()}; {self.SIZE} px views, "
              f"attention slices up to {a.attn_mb:g} MiB", flush=True)
        # diffusers takes the pipeline's device from the first of its parts it looks at, in an order that
        # changes from run to run (a set); when that is the text encoder it decides everything runs on the
        # CPU and fails ("Cannot generate a cpu tensor from a generator of type cuda"). It runs on the GPU.
        type(p)._execution_device = property(lambda self: torch.device("cuda"))
        p.vae.enable_slicing()
        self.pipe, self.dino = p, model_dir("dinov2-giant", "facebook/dinov2-giant")

    def __call__(self, images, conds, camera_info=None):
        from transformers import AutoImageProcessor, AutoModel
        S, nv = self.SIZE, len(conds) // 2
        img = images[0]
        if img.mode == "RGBA":
            bg = Image.new("RGB", img.size, (255, 255, 255)); bg.paste(img, mask=img.getchannel("A")); img = bg
        img = img.convert("RGB").resize((S, S))
        kw = {}
        if getattr(self.pipe.unet, "use_dino", False):
            dt = torch.float16 if self.DINO_DEV == "cuda" else torch.float32
            dino = AutoModel.from_pretrained(self.dino, torch_dtype=dt).to(self.DINO_DEV).eval()
            px = AutoImageProcessor.from_pretrained(self.dino)(images=[img], return_tensors="pt").pixel_values.to(self.DINO_DEV, dt)
            with torch.no_grad(): kw["dino_hidden_states"] = dino(px)[0].to("cuda", torch.float16)
            del dino; torch.cuda.empty_cache()
        with torch.no_grad():
            out = self.pipe([img], num_inference_steps=a.steps or 15, prompt="high quality", guidance_scale=3.0,
                            generator=torch.Generator(device="cuda").manual_seed(a.seed), width=S, height=S,
                            num_in_batch=nv, images_normal=[[c.resize((S, S)) for c in conds[:nv]]],
                            images_position=[[c.resize((S, S)) for c in conds[nv:]]], **kw).images
        self.pipe.to("cpu"); torch.cuda.empty_cache()     # free the GPU for upscaling and baking (it runs once)
        MR_VIEWS[:] = out[nv:]
        return out[:nv]

if a.method == "hunyuan":
    free = free_ram_gb(a.extra_free_gb)
    print(f"free RAM {free:.1f} GiB" + (f" (incl. {a.extra_free_gb:g} GiB from system.free_ram_extra_gb)" if a.extra_free_gb else "")
          + f" (needs {a.min_free_gb:g}), offload: {a.offload}", flush=True)
    if free < a.min_free_gb:
        sys.exit(f"not enough free RAM to load {a.paint_model}: {free:.1f} GiB free, profile asks for "
                 f"{a.min_free_gb:g} GiB (min_free_gb in config.json). Close other programs, lower min_free_gb, or if your "
                 f"system holds RAM in a cache it frees on demand, set system.free_ram_extra_gb in config.json.")
    progress("loading", model=a.paint_model)
    # offload keeps the pipelines' fp16 weights on the CPU between steps on purpose; diffusers warns about
    # that every time ("cannot run with cpu device"), which is noise here
    import logging; logging.getLogger("diffusers.pipelines.pipeline_utils").setLevel(logging.ERROR)
    PBR21 = "paintpbr" in a.paint_model
    if PBR21:
        from hy3dgen.texgen.differentiable_renderer.mesh_render import MeshRender
        cfg = tp.Hunyuan3DTexGenConfig("", "", "hunyuan3d-paint-v2-0")      # Paint 2.0's cameras, sizes and bake
        pipe = tp.Hunyuan3DPaintPipeline.__new__(tp.Hunyuan3DPaintPipeline)
        pipe.config, pipe.models = cfg, {}
        pipe.render = MeshRender(default_resolution=cfg.render_size, texture_size=cfg.texture_size)
        pipe.models["delight_model"] = lambda im: im    # Paint 2.1 paints albedo itself, from the picture as it is
        pipe.models["multiview_model"] = Paint21()
        ref = cutout(Image.open(a.front))
        _mv_call = pipe.models["multiview_model"]
        if "--offload" in sys.argv and a.offload != "none": print(f"--offload {a.offload} ignored: Paint 2.1 keeps its UNet on the GPU and "
                                      f"its image and text encoders on the CPU", flush=True)
        print(f"paint seed {a.seed}, {a.steps or 15} steps, Paint 2.1 (colour + metal/roughness)", flush=True)
    else:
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
        # Tencent's Multiview_Diffusion_Net hard-codes seed 0 and 30 steps, so --seed did nothing and every run on
        # the same mesh and image gave the same texture. Swap in ours on the way into the diffusion pipeline.
        turbo = "turbo" in a.paint_model
        if a.steps and turbo:
            print(f"--steps {a.steps} ignored: turbo always runs its 10 distilled steps", flush=True)
        _pipe_cls = type(mv.pipeline); _pipe_call = _pipe_cls.__call__
        def seeded_call(self, *args, **kw):
            if "generator" in kw:
                kw["generator"] = torch.Generator(device=kw["generator"].device).manual_seed(a.seed)
            if a.steps and not turbo: kw["num_inference_steps"] = a.steps
            return _pipe_call(self, *args, **kw)
        _pipe_cls.__call__ = seeded_call
        print(f"paint seed {a.seed}" + (f", {a.steps} steps" if a.steps and not turbo else ""), flush=True)
        _mv_call = mv.__call__
    ORDER = ["front", "left", "back", "right", "top", "bottom"]      # Paint's six cameras, in its order
    ELEV = [0, 0, 0, 0, 90, -90]
    RS = pipe.config.render_size
    def mv_save(*args, **kw):
        # PAINT_VIEWS_CACHE=<dir>: keep Paint's own six 512 px views there and reuse them on the next run of the
        # same mesh and front image (skips the diffusion; for tuning the bake, not for normal use)
        cache = os.environ.get("PAINT_VIEWS_CACHE")
        files = [os.path.join(cache, n + ".png") for n in ORDER] if cache else []
        if files and all(map(os.path.exists, files)):
            views = [Image.open(f).convert("RGB") for f in files]
            print(f"using Paint's views cached in {cache}", flush=True)
        else:
            views = _mv_call(*args, **kw)
            if cache:
                os.makedirs(cache, exist_ok=True)
                for f, im in zip(files, views): im.save(f)
        VIEW_CONF.extend([None] * (len(ORDER) - len(VIEW_CONF)))
        VIEW_MIRROR.extend([None] * (len(ORDER) - len(VIEW_MIRROR)))
        # Paint draws every view at 512 px and Tencent's pipeline only stretches them to the render size
        # (its super-resolution step is commented out), which is why Paint textures look soft and muddy.
        torch.cuda.empty_cache()
        made = [upscale(v, RS) for v in views]
        # The front: your own reference at full resolution, fitted to the model, instead of Paint's 512 px
        # redraw of it. Paint's front fills only where the reference doesn't reach (thin gaps, edges).
        ref_fit = fit_to_mesh(cutout(Image.open(a.front)), "front") if a.use_refs != "none" else None
        if ref_fit is not None:
            conf = cv2.resize(CONF[id(ref_fit)], (RS, RS))[..., None]
            comp = np.asarray(ref_fit.resize((RS, RS), Image.LANCZOS)).astype(np.float32) * conf + \
                   np.asarray(made[0]).astype(np.float32) * (1 - conf)
            made[0] = Image.fromarray(comp.clip(0, 255).astype(np.uint8))
            # where the front is Paint's guess (gaps in your picture), your other pictures may outrank it
            VIEW_CONF[0] = conf[..., 0] + (1 - conf[..., 0]) * PAINT_TRUST
            print("using your front reference at full resolution in place of Paint's front view", flush=True)
            # Paint delights its views and draws them from a 512 px copy, so their colours drift from your
            # reference: pull each invented view's colour statistics toward the reference's.
            if os.environ.get("PAINT_COLOR_MATCH", "1") != "0":
                for i in range(1, len(made)):
                    made[i] = match_colors(made[i], ref_fit, CONF[id(ref_fit)] > 0.5, mask_at(ELEV[i], AZIM_PAINT[i], RS))
        views[:] = made
        # Paint only sees the front image and invents the rest (the back comes out as a flat silhouette).
        # With a view set, use the user's real back/side images instead, at full resolution, with proper weight.
        real, w = reference_views() if a.use_refs == "all" else ({}, {})
        if a.use_refs != "all": print(f"use_refs {a.use_refs}: keeping Paint's own "
                                      + ("views" if a.use_refs == "none" else "back, side, top and bottom views"), flush=True)
        if real:
            weights = pipe.config.candidate_view_weights   # same list object Paint already holds: edit in place
            for v, img in list(real.items()):
                i = ORDER.index(v)
                mirror = MIRRORED.get(id(img))
                if REF_CHECK:
                    img2, c2 = check_against_paint(img, CONF[id(img)], made[i], v)
                    CONF[id(img2)] = c2; _KEEP.append(img2); real[v] = img = img2
                VIEW_CONF[i] = CONF.get(id(img)); VIEW_MIRROR[i] = mirror
                views[i] = img if img.size == (RS, RS) else img.resize((RS, RS), Image.LANCZOS); weights[i] = w[v]
            print(f"using your own {', '.join(real)} view(s) in place of Paint's", flush=True)
        if os.environ.get("PAINT_SAVE_VIEWS"):
            d = os.path.splitext(a.output)[0] + "_views"; os.makedirs(d, exist_ok=True)
            for name, im in zip(ORDER, views): im.save(f"{d}/{name}.png")
        return views
    pipe.models["multiview_model"] = type("MV", (), {"__call__": lambda self, *a2, **k2: mv_save(*a2, **k2)})()
    progress("painting")
    out = pipe(mesh, image=ref)
    if MR_VIEWS:
        # Paint 2.1's metal/roughness views: Tencent's plain weighted bake (your pictures hold no such
        # information, so none of the reference handling applies), with Tencent's view weights. Its images
        # carry metal in red and roughness in green; glTF wants roughness in green and metal in blue.
        progress("baking metal/roughness")
        RSz = pipe.config.render_size
        mr = [v.convert("RGB").resize((RSz, RSz), Image.BILINEAR) for v in MR_VIEWS]
        tex, mask = _tencent_bake(pipe, mr, pipe.config.candidate_camera_elevs, pipe.config.candidate_camera_azims,
                                  [1, 0.1, 0.5, 0.1, 0.05, 0.05], method="fast")
        mr_np = np.asarray(pipe.render.uv_inpaint(tex, (mask.squeeze(-1).cpu().numpy() * 255).astype(np.uint8)))
        gltf_mr = np.zeros_like(mr_np[..., :3]); gltf_mr[..., 1] = mr_np[..., 1]; gltf_mr[..., 2] = mr_np[..., 0]
        mat = out.visual.material
        base = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
        out.visual.material = trimesh.visual.material.PBRMaterial(
            baseColorTexture=base, metallicRoughnessTexture=Image.fromarray(gltf_mr.astype(np.uint8)),
            metallicFactor=1.0, roughnessFactor=1.0)
        print(f"metal/roughness map baked: roughness {gltf_mr[..., 1].mean() / 255:.2f} on average, "
              f"metal on {(gltf_mr[..., 2] > 127).mean():.0%} of the atlas", flush=True)
    out.export(a.output)
    print(f"textured {a.output} in {time.time()-t0:.0f}s, peak VRAM {torch.cuda.max_memory_allocated()/2**30:.2f} GiB", flush=True)
    progress("done", seconds=round(time.time() - t0)); sys.exit(0)

# the other methods only need Tencent's renderer/baker, not its paint models
from hy3dgen.texgen.differentiable_renderer.mesh_render import MeshRender
cfg = tp.Hunyuan3DTexGenConfig("", "", "hunyuan3d-paint-v2-0-turbo")
pipe = tp.Hunyuan3DPaintPipeline.__new__(tp.Hunyuan3DPaintPipeline)
pipe.config, pipe.models = cfg, {}

# ------------------------------------------------------------------ repaint an area of a textured model
if a.method == "repaint-area":
    # Like Meshy's Texture Edit / Tripo's Magic Brush: the brushed part of the model is rendered from the
    # cameras that see it best (zoomed in), klein repaints only inside the brush mask starting from that
    # render (so the outline and layout stay put) with your reference image(s) as the guide, and the result
    # is blended back into just those texels. Views are painted one after another, each starting from the
    # texture the previous one left, so they agree. With no --area the whole model is refined this way.
    import math
    src = trimesh.load(a.start or a.mesh, force="mesh", process=False)
    mat = getattr(src.visual, "material", None)
    tex_img = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
    if tex_img is None or getattr(src.visual, "uv", None) is None:
        sys.exit("repaint-area needs a textured model (UVs and a colour texture)")
    tex_img = tex_img.convert("RGB")
    RR, K = 2048, 1024                       # render resolution; size of the image klein paints
    render = pipe.render = MeshRender(default_resolution=RR, texture_size=(tex_img.height, tex_img.width))
    render.load_mesh(src)
    tex = torch.from_numpy(np.asarray(tex_img).astype(np.float32) / 255).cuda()
    V = torch.from_numpy(np.asarray(src.vertices, dtype=np.float32)).cuda()
    pos = render.uv_feature_map(V)                                            # model coordinates of each texel
    cov = render.uv_feature_map(torch.ones(len(V), 1, device="cuda"))[..., 0] > 0.5

    # texel weights: 1 inside the brush, fading to 0 at each sphere's edge
    if a.area:
        from areamask import map_points, FEATHER, MIN_TEXELS   # same maths as the server's area preview
        pts = map_points(json.load(open(a.area)), src.bounds)   # brushed on the finished copy: map to this model
        w = torch.zeros(cov.shape, device="cuda")
        for x, y, z, r in torch.from_numpy(pts).float().cuda():
            d = torch.linalg.norm(pos - torch.stack([x, y, z]), dim=-1)
            w = torch.maximum(w, ((r - d) / (FEATHER * r)).clamp(0, 1))
        w = w * cov
        print(f"area: {len(pts)} brush points, {int((w > 0.5).sum())} texels", flush=True)
        if (w > 0.5).sum() < MIN_TEXELS: sys.exit("the brushed area doesn't touch the model")
    else:
        w = cov.float()
        print("no area given: refining the whole model", flush=True)

    # cameras: greedily pick the angles that see the most of what is still unpainted, face-on
    progress("choosing views")
    small = lambda m: F.adaptive_avg_pool2d(m[None, None], 512)[0, 0]
    # projected at full render size: a 512 px image marks only ~1 texel in 16 of a 2048 px texture, which made
    # every camera look like it saw a few % of the area, so the whole-model refine found no camera at all and
    # brushed areas got painted from one view only
    ones = torch.ones(RR, RR, 1)
    cands = {(el, az): small(render.back_project(ones, el, az)[1][..., 0])
             for el in (0, 20, -20, 40) for az in range(0, 360, 30)}
    rem = small(w); total = float(rem.sum()); chosen = []
    while len(chosen) < (a.views or (3 if a.area else 6)) and cands:
        k = max(cands, key=lambda k: float((rem * cands[k] ** 2).sum()))
        if float((rem * cands[k] ** 2).sum()) < 0.04 * total: break
        chosen.append(k); rem = rem * (1 - (cands.pop(k) / 0.5).clamp(0, 1))
    if not chosen: sys.exit("no camera sees the area")
    print("views (elevation, azimuth): " + ", ".join(f"({e}, {z})" for e, z in chosen), flush=True)

    sd_args = json.loads(a.sd_args)
    steps = int(sd_args[sd_args.index("--steps") + 1]) if "--steps" in sd_args else 4
    steps = max(steps, math.ceil(3 / max(a.strength, 0.05)))      # img2img runs only the last strength x steps
    work = tempfile.mkdtemp(prefix="area_")
    refs = {}
    for v in ("front", "back", "left", "right"):
        if getattr(a, v):
            refs[v] = os.path.join(work, f"ref_{v}.png"); cutout(Image.open(getattr(a, v))).save(refs[v])
    want = a.prompt.strip()
    vdir = os.path.splitext(a.output)[0] + "_views"; os.makedirs(vdir, exist_ok=True)
    blur = lambda m: F.avg_pool2d(F.avg_pool2d(m.permute(2, 0, 1)[None], 3, 1, 1), 3, 1, 1)[0].permute(1, 2, 0)
    for n, (el, az) in enumerate(chosen):
        progress("painting area", n=n + 1, of=len(chosen))
        img, vis = _view_of_texture(render, tex, el, az, RR)
        mimg = _view_of_texture(render, w[..., None], el, az, RR)[0][..., 0]
        sel = (mimg > 0.05) & vis
        if sel.sum() < 64: print(f"  view ({el}, {az}): area not visible, skipped", flush=True); continue
        # zoom in on the area: a square crop around it (at least a quarter of the view, for context)
        ys, xs = np.nonzero(sel)
        side = int(min(max(max(np.ptp(ys), np.ptp(xs)) * 1.3 + 32, RR // 4), RR))
        y0 = int(np.clip((ys.min() + ys.max()) / 2 - side / 2, 0, RR - side))
        x0 = int(np.clip((xs.min() + xs.max()) / 2 - side / 2, 0, RR - side))
        cr = (slice(y0, y0 + side), slice(x0, x0 + side))
        view = np.where(vis[..., None], img, 1.0).astype(np.float32)             # white background
        init_p, mask_p, out_p = (os.path.join(work, f"v{n}_{k}.png") for k in ("init", "mask", "painted"))
        Image.fromarray((view[cr] * 255).astype(np.uint8)).resize((K, K), Image.LANCZOS).save(init_p)
        # klein may only change the brushed area (grown a little so its edge blends), never the background
        mk = cv2.dilate(cv2.resize(sel[cr].astype(np.uint8) * 255, (K, K), interpolation=cv2.INTER_NEAREST), np.ones((25, 25), np.uint8))
        vk = cv2.dilate(cv2.resize(vis[cr].astype(np.uint8) * 255, (K, K), interpolation=cv2.INTER_NEAREST), np.ones((9, 9), np.uint8))
        mk = np.minimum(mk, vk); Image.fromarray(mk).save(mask_p)
        # guides: the front reference, plus the reference taken from nearest this camera's side
        near = min(refs, key=lambda v: abs((AZIM[v] - az + 180) % 360 - 180))
        rl = [refs["front"]] + ([refs[near]] if near != "front" else [])
        # A close-up gives the model no idea which body part it shows, and "match the reference" made klein
        # paint the character's face onto a wrist (tested on Mawg). So the reference is a colour and style
        # guide only, and copying faces or other parts into the close-up is ruled out in words.
        refs_said = "image 1" if len(rl) == 1 else "images 1 and 2"
        if want:
            prompt = (f"This is a close-up of the surface of a 3D model of a game character. Repaint the surface as: {want}. "
                      f"Keep the existing shape, folds, outline and camera angle exactly. Use the full character in {refs_said} "
                      "only as a guide to colours, materials and painting style; do not copy its face, head, eyes or any other "
                      "body part into this close-up. Even, flat studio lighting. Plain white background.")
        else:
            prompt = (f"This is a close-up of part of a roughly painted 3D model of the character in {refs_said}. Sharpen and "
                      "correct the surface so its colours, materials and fine detail match that character, keeping what is "
                      "already there: do not add a face, head, eyes or any new part. Keep the shape, outline and camera angle "
                      "exactly. Even, flat studio lighting. Plain white background.")
        cmd = ["sd-cli", "-p", prompt, "-i", init_p, "--mask", mask_p, "--strength", f"{a.strength:g}",
               "-o", out_p, "-W", str(K), "-H", str(K), "-s", str(a.seed + n)]
        for r in rl: cmd += ["-r", r]
        cmd += sd_args + ["--steps", str(steps)]
        print(f"  view ({el}, {az}): crop {side}px, strength {a.strength:g}, {steps} steps", flush=True)
        rc = subprocess.run(cmd).returncode
        if rc != 0 or not os.path.exists(out_p): sys.exit(f"sd-cli failed on view ({el}, {az}) (exit {rc})")
        painted = Image.open(out_p).convert("RGB")
        painted.save(os.path.join(vdir, f"view{n}_e{el}_a{az}.png")); Image.open(init_p).save(os.path.join(vdir, f"view{n}_before.png"))
        full = view.copy(); full[cr] = np.asarray(painted.resize((side, side), Image.LANCZOS)).astype(np.float32) / 255
        conf = np.zeros((RR, RR), np.float32)
        conf[cr] = cv2.GaussianBlur(cv2.resize(mk, (side, side)).astype(np.float32) / 255, (0, 0), 1 + 6 * side / K)
        t, c, _ = render.back_project(np.concatenate([full, (conf * vis)[..., None]], -1), el, az)
        b = w[..., None] * t[..., 3:4].clamp(0, 1) * (c / 0.35).clamp(0, 1)
        col = t[..., :3]
        # close pinholes the projection leaves between texels: fill from painted neighbours
        bs = blur(b); col = torch.where(b > 1e-4, col, blur(col * b) / bs.clamp(min=1e-6))
        b = torch.maximum(b, bs * w[..., None])
        tex = tex * (1 - b) + col * b
        print(f"  view ({el}, {az}): changed {int((b[..., 0] > 0.5).sum())} texels", flush=True)
    render.set_texture(tex.clamp(0, 1).cpu().numpy())
    render.save_mesh().export(a.output)
    print(f"repainted {a.output} in {time.time()-t0:.0f}s", flush=True)
    progress("done", seconds=round(time.time() - t0)); sys.exit(0)

R = 1024                                     # view resolution used for projection
pipe.render = MeshRender(default_resolution=R, texture_size=a.size)
mesh = clean_uv_wrap(mesh)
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
def repaint_words(side, want="", agreed=False):
    """What the image model is asked for. "Redraw in the style of image 1", not "paint the sculpture": that came back as a photo of a painted toy, with a real man's face on an anime character."""
    return ("Redraw the subject of image 1 in exactly the same art style, line work, colours, tones and materials as image 1, but with the exact outline, pose, "
            f"proportions, position and camera angle of the grey figure in image 2, {side}. Every colour, marking, face, hair and piece of clothing is on the matching part of the figure"
            + (" (the front view in the last image shows the agreed colours)" if agreed else "")
            + f". {want}No grey left. Plain white background.")
MIRROR = 0.85     # one side's picture turned over stands in for the other only when it fits this well (most people and objects do; something carried on one hip doesn't)
NEED = 0.7        # a painted view whose outline covers less of the model's than this shows another pose: a person's side came back as a front with both arms out (0.2), good views are 0.85 and up
vdir = os.path.splitext(a.output)[0] + "_views"; os.makedirs(vdir, exist_ok=True)
def painted(v, n, again=False):
    """One side painted by the image model -> where the picture is. again: the second try, without the painted front, whose pose it may have copied."""
    render = os.path.join(work, f"{v}_render.png"); clay_view(v).save(render)
    refs = [ref, render]
    if v in extra_refs: refs.append(extra_refs[v])
    agreed = "front" in views and not again
    if agreed: refs.append(os.path.join(work, "front_painted.png"))
    prompt = repaint_words(side_words[v], want, agreed)
    out = os.path.join(work, f"{v}_painted.png")
    cmd = ["sd-cli", "-p", prompt, "-o", out, "-W", str(R), "-H", str(R), "-s", str(a.seed + n + (10 if again else 0))]
    for r in refs: cmd += ["-r", r]
    cmd += sd_args
    print(" ".join(cmd[:6]) + " ...", flush=True)
    rc = subprocess.run(cmd).returncode
    if rc != 0 or not os.path.exists(out): sys.exit(f"sd-cli failed on the {v} view (exit {rc})")
    Image.open(out).save(os.path.join(vdir, f"{v}{'_2' if again else ''}.png"))   # keep the painted views to look at
    return out
views, fix = {}, None
drawn = None if want else fit_to_mesh(cutout(Image.open(a.front)), "front")       # your own picture on the model, for its colours (unless you asked for other ones)
drawn = sit(drawn, "front") if drawn is not None and MATCH["front"] >= NEED else None
good = {}         # view -> its painted picture that fitted
def take(v, pic, need, mirror_of=None):
    """Use this picture for the side, if it shows the model's own pose there."""
    global fix
    fitted = fit_to_mesh(pic, v)
    if fitted is None or MATCH[v] < need: return False
    views[v] = sit(fitted, v); conf = CONF[id(views[v])]
    if v == "front" and drawn is not None: fix = tones(views[v], drawn, conf, CONF[id(drawn)])
    if fix: views[v] = fix(views[v]); CONF[id(views[v])] = conf; _KEEP.append(views[v])
    if mirror_of is not None: MIRRORED[id(views[v])] = mirror_of
    good[v] = pic
    return True
for i, v in enumerate(("front", "back", "left", "right")):
    progress(f"painting {v} view", n=i + 1, of=4)
    for again in (False, True):
        kept = os.path.join(a.painted, f"{v}.png") if a.painted else None          # (baking again from views painted earlier)
        if kept and again: break
        if take(v, cutout(Image.open(kept or painted(v, i, again))), NEED): break
        print(f"  {v}: the painted view shows another pose than the model ({MATCH.get(v, 0):.0%} of the outline matches)", flush=True)
    if v == "front" and v not in views: sys.exit("the front could not be painted to match the model, two tries: use another texture method")
for v, other in (("left", "right"), ("right", "left"), ("back", None)):
    if v in views: continue
    # a side that failed twice: the other side's picture turned over, but only where the model itself is as good as the same on both sides
    if other in good and not (v in extra_refs or other in extra_refs) and take(v, good[other].transpose(Image.FLIP_LEFT_RIGHT), MIRROR, AZIM[other]):
        print(f"  {v}: the {other} view turned over, as the model is the same shape on both sides", flush=True)
    else: print(f"  {v}: left out, its surface is coloured from the other views", flush=True)
bake(views)
