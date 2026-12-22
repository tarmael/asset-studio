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
| RX 5000/6000 (gfx101x/gfx103x) | `compose.rocm.yaml` | `DOCKERFILE=docker/Dockerfile.rocm-dev GFX=gfx1012` (RX 5500–5700) or `gfx1030`/`gfx1031`/`gfx1032`: AMD's dev builds, nightly, tell the user |
| Older AMD, Intel, no GPU | none here | tell the user: not supported by these builds |

**No Docker, or Windows?** Use the install without a container: `./install.sh` (Linux x86-64) or `install.bat` (Windows), then `./start.sh` or `start.bat`.
README, "Set up without a container", has the options and what is left out (no 3D on RX 5000/6000, Intel or no GPU). Do the licence step below first,
skip the `docker compose` lines in step 3, and go on with step 4 (`python` instead of `python3` on Windows). It is newer than the container: read what
the installer prints under "Checking" and tell the user about anything that says FAILED. `docs/TESTED.md` lists which cards and systems have really been run.

Needs: about 100 GB free disk for the usual models (about 60 GB with `SKIP_AUDIO=1 SKIP_PAINT_FULL=1`; `--plan` gives the exact number) (SSD preferred), 32 GB RAM recommended, 8 GB+ VRAM (or 32 GB+
unified memory on Strix Halo). If short on any of these, tell the user before downloading.

## 2. Tell the user about licences, and ask

Before downloading, tell the user:
- Qwen-Image-2.1 is **non-commercial**. Offer `SKIP_QWEN=1` if they might sell what they make.
- Hunyuan3D (all 3D and Paint models) uses Tencent's community licence: commercial use is allowed under
  1M monthly users, but **not in the EU, UK or South Korea**, and their output can't be distributed or
  displayed there (which rules it out for a game sold worldwide). Ask where they are and where they'll
  sell. TripoSG (MIT) + klein (Apache-2.0) + Project texturing has no such limits.
- FLUX.2 klein 9B (part of the download from 16 GB of VRAM up) is **non-commercial**: `SKIP_KLEIN9B=1` leaves it out.
- FLUX 3 Image Klein (only downloaded when asked for) allows selling the pictures if the user makes under US$5M a year.
- `SKIP_PAINT_FULL=1` saves ~5 GB (the full Paint model is slow and rarely better than turbo).
- `SKIP_PAINT21=1` saves ~11.5 GB (Paint 2.1, colour plus metal/roughness; ~40 min a model on an 8 GB card).

## 3. Download models and build

```bash
bash scripts/download-models.sh --plan          # show the user: files, sizes and VRAM estimates for this card
SKIP_PAINT_FULL=1 bash scripts/download-models.sh     # into ./models; resumable, every file is checked. SKIP_AUDIO=1 saves 28 GB
docker compose -f compose.nvidia.yaml up -d --build               # or: GFX=... docker compose -f compose.rocm.yaml up -d --build
```

The script exits with an error and names the models that aren't complete: run it again, it goes on where it stopped. It refuses to start when
the disk is too small. One model by name: `bash scripts/download-models.sh triposg`. All models, files, versions, checksums and licences are in
`scripts/models.json`; don't download model files any other way. An image model in another size: `bash scripts/download-models.sh klein --size Q4_K_M`.

The user can also do all of this in the browser once the studio runs: Settings → Models and disk. Ask which they prefer; if they choose the browser, skip the
download here and go on with the build. Sizes other than the 8 GB choices for klein and Qwen are untested estimates: say so.

The studio's code (`app/`, `scripts/`) is mounted, not built in: later updates are Settings → Updates, or `stop`, `git pull`, `start`,
with a rebuild only when `docker/` changed. The first build compiles stable-diffusion.cpp and two GPU extensions: 15–40 minutes. Run it in the
background and read the log; don't assume success. If a pip or compile step fails, the likely cause is a
version mismatch with the CUDA/ROCm base image: fix the Dockerfile, don't skip the step.

Models that aren't downloaded are left out of the studio by themselves; `GET /api/state` lists them under `not_downloaded`.

## 4. Check it really works

```bash
curl -s localhost:29995/api/state | python3 -m json.tool | head -40   # gpu.family, gpu.name, config_error must be null
curl -s localhost:29995/api/health      # {"ok": true, "stopped": [], "warnings": []}
```

`python3 scripts/smoke-test.py` does the steps below in one go and waits for the queue; still read its output.

Then run one job of each kind and **read each log**, not just the status:
1. Text → image with `klein`: an image in `asset-studio/library/Unsorted/` in about 1 minute (longer on first load).
2. Image → 3D on that image with `hy21` at 10 steps: a `.glb` in `asset-studio/library/Unsorted/`.
3. Texture it with `project` and `hunyuan`: two more `.glb` files.

A failed step is tried a second time by itself (`system.max_attempts`), so also look for `retries` on a finished job and read its `.try1.log`.

In the 3D and Paint logs, check "peak VRAM" against the card. If one runs out of memory, lower
settings in `config.json` → `gpu.overrides` (e.g. `{"shape_resident_gb": 3, "paint21_attn_mb": 128}`); it applies from the
next job, no restart. Check `GPU PROFILE` in the run log for what was used. The 12/16/24 GB profiles are
unverified estimates: tell the user, and ask them to report their results as a GitHub issue (`docs/TESTED.md`, "Adding yours").

Watch the queue with `GET /api/state` and wait until **no job is queued or running**; report every job
that finished, including failures, with its error. Don't trust a waiting script you haven't run once.

## 5. Connect an agent (ask first)

Ask the user whether they want an AI agent (you, or another harness) to use the studio. If so, follow
`docs/CONNECT-AGENTS.md`:

1. The **user** makes the agent's account in Settings → Users: only the roles it needs (usually
   Generation → 3D models), API access on, then Generate key. Don't create it yourself through the API
   and don't give an agent Admin, User administrator or System administrator.
2. Register the studio's own MCP endpoint with the harness: URL `http://<studio LAN address>:29995/mcp`,
   header `Authorization: Bearer <key>`, in the user-level config (snippets per harness in that file).
   Check the startup log says `MCP endpoint on at /mcp`. Only if the harness can't use a URL with a
   header (Claude Desktop, claude.ai), install the local server instead (section 3 of that file).
3. Check it through MCP, not curl: `whoami` (how = "api key"), `list_models`, then one small
   `generate_image` → `wait_for_job` → `view_image`. Report what each returned.

If the user doesn't want MCP, the same steps work over HTTP with the key (see "Without MCP" in that file).

## 6. Hand over

Tell the user the URL (`http://<host>:29995`), that the `studio` user has no password and is
auto-logged-in from private network addresses (Settings → My account / Access to lock it down, `docs/ACCOUNTS.md`), the drop folders, that `config.json` is where models are
added (see `docs/MODELS.md`), which agents you connected and as which user, what you tested and what you didn't.

## Things that will trip you up

- `config.json` lives at `config/config.json`, re-read before every job; restart not needed.
- stable-diffusion.cpp on Vulkan/AMD: a single model file over 4 GiB can fail to load (driver allocation
  limit). Use a smaller quant.
- Hunyuan Paint 2.0 takes **one** reference image; passing more runs out of memory. The app already handles
  this; don't "fix" it.
- Distilled models (klein, Qwen Turbo) use cfg 1, where negative prompts do nothing.
