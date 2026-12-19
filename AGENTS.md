# Building Asset Studio for someone (instructions for an AI agent)

You are setting this up on the user's machine. Work through these steps in order, check each result,
and stop to ask the user where a step says so.

## 1. Find out the hardware

```bash
nvidia-smi --query-gpu=name,memory.total --format=csv 2>/dev/null
lspci -nn | grep -Ei 'vga|display|3d'
free -g; df -h .
docker --version; docker compose version
```

Pick the build:

| GPU | Compose file | Extra |
|---|---|---|
| NVIDIA RTX 30/40/50 | `compose.nvidia.yaml` | needs the NVIDIA Container Toolkit (`docker info | grep -i nvidia`) |
| Strix Halo (Radeon 8050S/8060S, gfx1151) | `compose.rocm.yaml` | default `GFX=gfx1151` |
| RX 7000 (gfx110x) | `compose.rocm.yaml` | `GFX=gfx110X-all` |
| RX 9000 (gfx120x) | `compose.rocm.yaml` | `GFX=gfx120X-all` |
| Older AMD (RX 5000/6000), Intel, no GPU | none here | tell the user: not supported by these builds |

Needs: about 60 GB free disk for models (SSD preferred), 32 GB RAM recommended, 8 GB+ VRAM (or 32 GB+
unified memory on Strix Halo). If short on any of these, tell the user before downloading.

## 2. Tell the user about licences, and ask

Before downloading, tell the user:
- Qwen-Image-2.1 is **non-commercial**. Offer `SKIP_QWEN=1` if they might sell what they make.
- Hunyuan3D (all 3D and Paint models) uses Tencent's community licence: commercial use is allowed under
  1M monthly users, but **not in the EU, UK or South Korea**, and their output can't be distributed or
  displayed there (which rules it out for a game sold worldwide). Ask where they are and where they'll
  sell. TripoSG (MIT) + klein (Apache-2.0) + Project texturing has no such limits.
- `SKIP_PAINT_FULL=1` saves ~5 GB (the full Paint model is slow and rarely better than turbo).

## 3. Download models and build

```bash
SKIP_QWEN=0 SKIP_PAINT_FULL=1 bash scripts/download-models.sh     # into ./models, ~50 GB; resumable
docker compose -f compose.nvidia.yaml up -d --build               # or: GFX=... docker compose -f compose.rocm.yaml up -d --build
```

The first build compiles stable-diffusion.cpp and two GPU extensions: 15–40 minutes. Run it in the
background and read the log; don't assume success. If a pip or compile step fails, the likely cause is a
version mismatch with the CUDA/ROCm base image: fix the Dockerfile, don't skip the step.

If you remove the Qwen download, also delete the `qwen` profiles from `config/config.json` (sections `t2i`
and `m2t`) so they don't show as broken options.

## 4. Check it really works

```bash
curl -s localhost:29995/api/state | python3 -m json.tool | head -40   # gpu.family, gpu.name, config_error must be null
```

`python3 scripts/smoke-test.py` does the steps below in one go and waits for the queue; still read its output.

Then run one job of each kind and **read each log**, not just the status:
1. Text → image with `klein`: an image in `asset-studio/t2i/output/` in about 1 minute (longer on first load).
2. Image → 3D on that image with `hy21` at 10 steps: a `.glb` in `asset-studio/hy3d/output/`.
3. Texture it with `project` and `hunyuan`: two more `.glb` files.

In the 3D and Paint logs, check "peak VRAM" against the card. If one runs out of memory, lower
`RESIDENT_GB` in the compose file (try 4 on an 8 GB card, 8 on 12 GB) and recreate the container.

Watch the queue with `GET /api/state` and wait until **no job is queued or running**; report every job
that finished, including failures, with its error. Don't trust a waiting script you haven't run once.

## 5. Hand over

Tell the user the URL (`http://<host>:29995`), the drop folders, that `config.json` is where models are
added (see `docs/MODELS.md`), what you tested and what you didn't.

## Things that will trip you up

- `config.json` lives at `config/config.json`, re-read before every job; restart not needed.
- stable-diffusion.cpp on Vulkan/AMD: a single model file over 4 GiB can fail to load (driver allocation
  limit). Use a smaller quant.
- Hunyuan Paint 2.0 takes **one** reference image; passing more runs out of memory. The app already handles
  this; don't "fix" it.
- Distilled models (klein, Qwen Turbo) use cfg 1, where negative prompts do nothing.
