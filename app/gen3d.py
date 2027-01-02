"""Image(s) -> .glb with Hunyuan3D on the RX 5500 XT (ROCm, gfx1012).

  single image : python gen3d.py out.glb --image kobold.png              (Hunyuan3D-2.1)
  view set     : python gen3d.py out.glb --front a.png --back b.png [--left c.png] [--right d.png]
                                                                         (Hunyuan3D-2mv turbo)

Card-specific workarounds baked in:
  * the shape model doesn't fit next to its working memory in 8 GB, so the first RESIDENT_GB of
    transformer blocks stay on the GPU and the rest are copied in per step;
  * only one part (image encoder / shape model / mesh decoder) sits on the GPU at a time;
  * attention is split into query chunks, and the "math" attention kernel is allowed
    (gfx1012 has no flash / memory-efficient kernels);
  * never set PYTORCH_HIP_ALLOC_CONF=expandable_segments:True here: it hangs on this card.
"""
import argparse, os, sys, time, json
import warnings
# said on every run, nothing to act on: library versions that are pinned together on purpose
for w in ("Support for Transformers", "The TBB threading layer", "Using a non-tuple sequence"): warnings.filterwarnings("ignore", message=w)

# Third-party model code (Hunyuan3D 2.0/2.1, TripoSG) lives in the image, not in this repo: /opt/vendor in images
# built from the current Dockerfiles, /app in older ones. $VENDOR overrides.
VENDOR = os.environ.get("VENDOR") or next((d for d in ("/opt/vendor", "/app") if os.path.isdir(os.path.join(d, "hy3d2"))), "/opt/vendor")

ap = argparse.ArgumentParser()
ap.add_argument("output")
ap.add_argument("--image")
for v in ("front", "back", "left", "right"):
    ap.add_argument("--" + v)
ap.add_argument("--steps", type=int)
ap.add_argument("--octree", type=int, default=int(os.environ.get("OCTREE", "256")))
ap.add_argument("--guidance", type=float, default=5.0)
ap.add_argument("--tokens", type=int, default=2048, help="TripoSG: how many pieces the shape is described with")
ap.add_argument("--seed", type=int, default=1234)
# which model: normally filled in from an "i2m" profile in config.json
ap.add_argument("--code", choices=["hy3dshape", "hy3dgen", "triposg"],
                help="hy3dshape = Hunyuan3D-2.1 code, hy3dgen = Hunyuan3D-2.0/2mv code, triposg = TripoSG (MIT licence)")
ap.add_argument("--model", help="model folder under $HY3DGEN_MODELS (or a Hugging Face repo id)")
ap.add_argument("--load-args", default="{}", help="JSON: extra from_pretrained arguments, e.g. subfolder/variant")
ap.add_argument("--rotate", default="", help="rotate the result to the app's frame (front +Z, up +Y), e.g. 'y:90' or 'y:-90,x:90'")
a = ap.parse_args()

views = {v: getattr(a, v) for v in ("front", "back", "left", "right") if getattr(a, v)}
if not a.image and not views:
    sys.exit("give --image, or --front and --back (plus optional --left/--right)")
multiview = bool(views)
if multiview and not ("front" in views and "back" in views):
    sys.exit("a view set needs at least --front and --back")

import torch
import torch.nn.functional as F
from PIL import Image

# ---- attention in query chunks (keeps the attention matrix small) ----
_sdpa = F.scaled_dot_product_attention
CHUNK = int(os.environ.get("ATTN_CHUNK", "1024"))
def chunked_sdpa(q, k, v, attn_mask=None, dropout_p=0.0, is_causal=False, scale=None, **kw):
    if q.is_cuda and attn_mask is None and not is_causal and q.shape[-2] > CHUNK:
        return torch.cat([_sdpa(q[..., i:i + CHUNK, :], k, v, dropout_p=dropout_p, scale=scale, **kw)
                          for i in range(0, q.shape[-2], CHUNK)], dim=-2)
    return _sdpa(q, k, v, attn_mask=attn_mask, dropout_p=dropout_p, is_causal=is_causal, scale=scale, **kw)
F.scaled_dot_product_attention = chunked_sdpa

# defaults when run by hand without a profile: 2.1 for one image, 2mv turbo for a view set
if multiview:
    CODE, MODEL, KW, STEPS = "hy3dgen", "tencent/Hunyuan3D-2mv", \
        {"subfolder": "hunyuan3d-dit-v2-mv-turbo", "variant": "fp16", "use_safetensors": True}, 10
else:
    CODE, MODEL, KW, STEPS = "hy3dshape", "Hunyuan3D-2.1", {}, 30
if a.model:
    CODE, MODEL, KW = a.code or CODE, a.model, json.loads(a.load_args)


def progress(stage, **kw):
    print("@@" + json.dumps({"stage": stage, **kw}), flush=True)


_rembg = None
def cutout(path):
    """Cut out the background (rembg, MIT) unless the image already has real transparency."""
    global _rembg
    img = Image.open(path)
    if img.mode != "RGBA" or img.getextrema()[3][0] >= 200:     # (a real cut-out goes down to 0)
        if _rembg is None:
            from rembg import new_session
            _rembg = new_session(os.environ.get("REMBG_MODEL", "u2net"))
        from rembg import remove
        img = remove(img.convert("RGB"), session=_rembg)
    return img


def rotate_mesh(mesh):
    import numpy as np, trimesh
    for part in filter(None, a.rotate.split(",")):
        axis, deg = part.split(":")
        vec = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}[axis.strip().lower()]
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.radians(float(deg)), vec))
    return mesh


def run_triposg():
    """TripoSG (VAST, MIT licence): one image -> untextured mesh. The CPU marching-cubes decoder is
    used (the fast one needs a CUDA-only extension); background removal uses rembg (TripoSG's own
    remover, BRIA RMBG-1.4, is non-commercial)."""
    import numpy as np, trimesh
    sys.path.insert(0, os.path.join(VENDOR, "triposg"))
    from triposg.pipelines.pipeline_triposg import TripoSGPipeline
    root = os.environ.get("TRIPOSG_MODELS", "/models")
    path = MODEL if os.path.isabs(MODEL) or not os.path.isdir(os.path.join(root, MODEL)) else os.path.join(root, MODEL)
    t0 = time.time()
    progress("loading", model=MODEL)
    pipe = TripoSGPipeline.from_pretrained(path).to("cuda", torch.float16)
    print(f"loaded in {time.time()-t0:.0f}s", flush=True)
    progress("background")
    img = cutout(a.image)
    rgba = np.asarray(img.convert("RGBA"))
    ys, xs = np.nonzero(rgba[..., 3] > 16)
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
    crop = img.convert("RGBA").crop((x0, y0, x1, y1))
    side = int(max(crop.size) * 1.2)                         # 10% margin all round, square, white background
    canvas = Image.new("RGBA", (side, side), (255, 255, 255, 255))
    canvas.alpha_composite(crop, ((side - crop.size[0]) // 2, (side - crop.size[1]) // 2))
    image = canvas.convert("RGB").resize((512, 512), Image.LANCZOS)
    pipe.set_progress_bar_config(disable=True)               # sampled() says it instead, as server.py reads it: "Sampling: 40%"
    progress("sampling", n=1, of=2)
    steps_ = a.steps or int(os.environ.get("STEPS", "30"))
    depth = max(7, min(10, int(round(np.log2(max(a.octree, 128))))))   # octree 256 -> 256^3 grid, 512 -> 512^3
    # Reading out the surface: a coarse grid first, then the points near the surface (about a fifth as many)
    parts_, meter = iter([(0, 80), (80, 20)]), {}
    plain = pipe.vae._decode
    def _decode(z, sampled_points, num_chunks=50000, **kw):
        lo, span = next(parts_, (100, 0)); meter.update(lo=lo, span=span, done=0, of=max(1, -(-sampled_points.shape[1] // num_chunks)))
        return plain(z, sampled_points, num_chunks=num_chunks, **kw)
    pipe.vae._decode = _decode
    def chunk_done(*_):
        torch.cuda.synchronize(); meter["done"] += 1         # without waiting, the count runs ahead of the card
        pct = meter["lo"] + meter["span"] * min(1, meter["done"] / meter["of"])
        if int(pct) != meter.get("said"): meter["said"] = int(pct); print(f"Decoding: {int(pct)}%", flush=True)
    pipe.vae.decoder.register_forward_hook(chunk_done)
    def sampled(p, i, t, kw):                                # the shape is decided: the card is free for reading out its surface
        torch.cuda.synchronize(); print(f"Sampling: {100 * (i + 1) // steps_}% (step {i + 1} of {steps_}, {time.time()-t0:.0f}s)", flush=True)
        if i == steps_ - 1:
            print(f"shape sampled at {time.time()-t0:.0f}s ({a.tokens} tokens), peak VRAM {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB", flush=True)
            p.transformer.to("cpu"); p.image_encoder_dinov2.to("cpu"); torch.cuda.empty_cache(); progress("decoding", n=2, of=2)
        return kw
    out = pipe(image=image, generator=torch.Generator(device="cuda").manual_seed(a.seed),
               num_inference_steps=steps_, guidance_scale=a.guidance, num_tokens=a.tokens, callback_on_step_end=sampled,
               use_flash_decoder=False, dense_octree_depth=depth - 1, hierarchical_octree_depth=depth)
    v, f = out.samples[0]
    if v is None: sys.exit("TripoSG: the decoder found no surface")
    progress("exporting")
    mesh = rotate_mesh(trimesh.Trimesh(np.asarray(v, np.float32), np.ascontiguousarray(f)))
    mesh.export(a.output)
    peak = torch.cuda.max_memory_allocated() / 2**30
    print(f"generated {a.output} in {time.time()-t0:.0f}s ({len(mesh.faces)} faces), peak VRAM {peak:.2f} GiB", flush=True)
    progress("done", seconds=round(time.time() - t0), faces=len(mesh.faces))


if CODE == "triposg":
    if multiview: sys.exit("TripoSG takes one image, not a view set")
    run_triposg()
    sys.exit(0)

if CODE == "hy3dgen":
    sys.path.insert(0, os.path.join(VENDOR, "hy3d2"))
    from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
else:
    sys.path.insert(0, os.path.join(VENDOR, "hy3dshape"))
    from hy3dshape.pipelines import Hunyuan3DDiTFlowMatchingPipeline
steps = a.steps or int(os.environ.get("STEPS", STEPS))

t0 = time.time()
progress("loading", model=MODEL + ("/" + KW["subfolder"] if KW.get("subfolder") else ""))
pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(MODEL, device="cpu", dtype=torch.float16, **KW)
if os.environ.get("FLASHVDM", "1") == "1":
    pipe.enable_flashvdm(mc_algo="mc")   # fast decoder: only refines near the surface
print(f"loaded in {time.time()-t0:.0f}s", flush=True)

# ---- GPU placement ----
parts = [pipe.conditioner, pipe.model, pipe.vae]
budget = float(os.environ.get("RESIDENT_GB", "4.0")) * 2**30
size = lambda m: sum(x.numel() * x.element_size() for x in m.parameters())
m = pipe.model
blocks = list(m.blocks) if hasattr(m, "blocks") else list(m.double_blocks) + list(m.single_blocks)
used, streamed = size(m) - sum(size(b) for b in blocks), []
for b in blocks:
    if used + size(b) <= budget:
        used += size(b)
    else:
        streamed.append(b)
        b.register_forward_pre_hook(lambda m, *_a, **_k: m.to("cuda") and None, with_kwargs=True)
        b.register_forward_hook(lambda m, *_a: m.to("cpu") and None)
print(f"shape model: {len(blocks)-len(streamed)} blocks on GPU, {len(streamed)} streamed", flush=True)
streamed_ids = {id(x) for b in streamed for x in b.modules()}

def to_gpu(mod):
    if mod is pipe.model:
        for child in mod.modules():
            if id(child) in streamed_ids:
                continue
            for p in child.parameters(recurse=False):
                p.data = p.data.to("cuda")
            for n, buf in child.named_buffers(recurse=False):
                child._buffers[n] = buf.to("cuda")
    else:
        mod.to("cuda")

def swap_in(mod, *_a, **_k):
    if not getattr(mod, "_on_gpu", False):
        for other in parts:
            if other is not mod and getattr(other, "_on_gpu", False):
                other.to("cpu"); other._on_gpu = False
        torch.cuda.empty_cache()
        to_gpu(mod); mod._on_gpu = True
        stage, half = {id(pipe.conditioner): ("encoding", {}), id(pipe.model): ("sampling", {"n": 1, "of": 2}), id(pipe.vae): ("decoding", {"n": 2, "of": 2})}[id(mod)]
        progress(stage, **half)
for m in parts:
    m.register_forward_pre_hook(swap_in, with_kwargs=True)
pipe.device = torch.device("cuda")

# ---- inputs: cut out the background unless the image already has real transparency ----
prep = cutout

progress("background")
image = {v: prep(p) for v, p in views.items()} if multiview else prep(a.image)

mesh = pipe(image=image, num_inference_steps=steps, octree_resolution=a.octree, guidance_scale=a.guidance,
            num_chunks=int(os.environ.get("CHUNKS", "20000")), generator=torch.manual_seed(a.seed),
            output_type="trimesh")[0]
progress("exporting")
rotate_mesh(mesh).export(a.output)
peak = torch.cuda.max_memory_allocated() / 2**30
print(f"generated {a.output} in {time.time()-t0:.0f}s ({len(mesh.faces)} faces), peak VRAM {peak:.2f} GiB", flush=True)
progress("done", seconds=round(time.time() - t0), faces=len(mesh.faces))
