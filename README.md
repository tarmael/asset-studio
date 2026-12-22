# Asset Studio

A local web app with one GPU queue for game assets:

- **Projects and folders**: everything you make lives in a project. Any asset or board can be moved, shared with another
  folder (one asset, shown in both) or duplicated into one
- **Text → image** with FLUX.2 klein (4B or 9B), FLUX 3 Image Klein and/or Qwen-Image-2.1 Turbo (stable-diffusion.cpp)
- **Edit image**: change a picture with a prompt, using up to three more as references; the original is kept
- **Image → 3D** with Hunyuan3D-2.1 or TripoSG (one image), or Hunyuan3D-2mv turbo (a front/back[/left/right] view set)
- **Texturing** with four methods you pick per job: project your references, Hunyuan3D-2.0 Paint,
  klein repaint, Qwen repaint
- **Full pipeline**: one prompt → an image per model → a 3D model per image → textured `.glb` files
- **Turnaround**: one prompt → front, side and back views of the same character → one view-set model
- **Game-ready models**: reduced to a face budget (default 20k) with the full detail baked into a normal
  map, a roughness map, origin at the feet, front +Z / up +Y, optional scale to real metres
- **Asset ripping** (its own tab): put photos on a board, outline things with a pencil and rip each into its own
  picture (transparent and on white); rip pieces out of pieces, try again as a new take, optionally keep what's left,
  and send anything on to 3D. *Exact* keeps the photo's pixels; *Clean up* has an image model redraw it.
  *Redraw*, *Regenerate*, *Focus* (one outlined detail) and *Upscale* (2× or 4×, up to 4096 px) make new takes of a piece
- **Audio** (its own tab): music with ACE-Step 1.5, sound effects with Stable Audio 3 Small SFX, narration with
  Kokoro and voice cloning with Chatterbox; build with `docker/Dockerfile.audio` on top of an image (see `docs/MODELS.md`)
- **Materials**: seamless tiling colour textures plus normal, roughness, height and AO maps
- Drag-to-reorder queue, drop folders for prompt files and images, GPU/CPU/RAM stats, fan control on
  discrete Radeons

Open it at `http://<host>:29995`.

## Which build

| Your hardware | Use | Status |
|---|---|---|
| NVIDIA (RTX 30/40/50) | `compose.nvidia.yaml` | **untested**: written for CUDA 12.8, not yet run |
| AMD Strix Halo (Ryzen AI Max) | `compose.rocm.yaml` (default `GFX=gfx1151`) | **untested** |
| AMD RX 7000 / RX 9000 | `compose.rocm.yaml` with `GFX=gfx110X-all` / `gfx120X-all` | **untested** |
| AMD RX 5000 / RX 6000 (RDNA1/2) | `compose.rocm.yaml` with `DOCKERFILE=docker/Dockerfile.rocm-dev GFX=gfx1012` (RX 5500–5700) or `gfx1030` etc. | tested on an RX 5500 XT (gfx1012); uses AMD's development builds (PyTorch 2.17, ROCm 10.4) |

The app itself detects the GPU family at start-up (see `app/gpuinfo.py`) and adapts its stats and fan
control; the Dockerfile is what differs per vendor.

## Version

0.1 (`app/VERSION`, git tag `v0.1.0`). Check a running build with `python3 scripts/smoke-test.py`: one
prompt through image, 3D and two texture methods, failing if any job fails.

## Set up

Needs Docker with Compose. NVIDIA also needs the NVIDIA Container Toolkit.

```bash
bash scripts/download-models.sh --plan   # what suits your card, with download sizes and VRAM estimates; downloads nothing
bash scripts/download-models.sh          # ~55 GB into ./models; SKIP_QWEN=1 leaves out Qwen-Image, SKIP_PAINT_FULL=1 the full Paint model, SKIP_PAINT21=1 Paint 2.1 (~11.5 GB)
docker compose -f compose.nvidia.yaml up -d --build     # or compose.rocm.yaml
```

The image models' files are picked for the size of your card (`VRAM=16` in front overrides what it finds). Estimated VRAM
for one 1024×1024 picture, which editing raises with every reference:

| | 8 GB | 12 GB | 16 GB | 24 GB | Licence |
|---|---|---|---|---|---|
| `klein` FLUX.2 klein 4B | Q6_K, 5.2 GB | Q8_0, 8.3 GB | same | same | Apache-2.0 |
| `klein9b` FLUX.2 klein 9B | Q3_K_M, 6.4 GB | Q6_K, 9.3 GB | **Q8_0, 11.5 GB** | Q8_0, 19.7 GB | non-commercial |
| `flux3` FLUX 3 Image Klein | UD-Q4_K_XL, 5.7 GB | Q8_0, 7.6 GB | Q8_0, 11.6 GB | same | commercial pictures if you make under US$5M a year |
| `qwen` Qwen-Image-2.1 Turbo | Q4_K_S, 5.6 GB | Q6_K, 7.8 GB | Q8_0, 9.1 GB | Q8_0, 13.8 GB | non-commercial |

These are file sizes plus 2 GB to work in, not measurements. The jumps come from also putting the text encoder on the card.
From 16 GB up, 9B is downloaded too and ticked instead of 4B; 4B stays for materials, asset ripping and repainting
(`SKIP_KLEIN9B=1` leaves 9B out). FLUX 3 is only downloaded when you ask for it, by name like any single model:

```bash
bash scripts/download-models.sh flux3
```

It uses [unsloth's](https://huggingface.co/unsloth/flux-3-image-klein-GGUF) or
[AtomicChat's](https://huggingface.co/AtomicChat/FLUX-3-Image-Klein-GGUF) model file with AtomicChat's
[uncensored text encoder](https://huggingface.co/AtomicChat/FLUX-3-Image-Klein-TE-Uncensored-GGUF)
(`FLUX3_ENCODER=standard` for the ordinary one). The script adds each model it downloads to `config.json`.

For an RX 7000 card: `GFX=gfx110X-all docker compose -f compose.rocm.yaml up -d --build`.
For an RX 5000/6000 card: `DOCKERFILE=docker/Dockerfile.rocm-dev GFX=gfx1012 docker compose -f compose.rocm.yaml up -d --build`
(`gfx1030` for an RX 6800/6900; the GPU names are listed in `docker/Dockerfile.rocm-dev`). This uses AMD's nightly
development builds of PyTorch and ROCm; the first build compiles torchvision, about 20 minutes more.

The first build takes a while (it compiles stable-diffusion.cpp and two small CUDA/HIP extensions).

**Updating.** Settings → Updates has **Update now** and an automatic option (checks at start and every 24 hours).
Each check or update is a job in the queue: it waits its turn, never overlaps another job, and can be moved or cancelled there.
*Stable* follows published releases, *Nightly* the latest commit on `main`, and *Another branch* the latest commit on any other branch of the repository. The studio downloads the new version
into its data folder (`asset-studio/system/updates/`), checks that it starts, then replaces its own process; the container isn't restarted. A version that fails to start three times is dropped for the
one before it. Your `config.json` is left alone, so models added to the shipped one don't appear by themselves.

The image holds the GPU software and the third-party model code, which an update can't change. If a version needs
a newer image, the Updates page says so; then, with the queue empty:

```bash
git pull
docker compose -f compose.nvidia.yaml up -d --build     # or compose.rocm.yaml
```

Updating by hand this way (without `--build`: `stop`, `git pull`, `start`) always works too, and the code you pulled
then replaces an update installed from the page.

*Publishing a release* (maintainers): raise `app/VERSION` and push to `main`, then push a tag with the same number; its
message becomes the release notes: `git tag -a v0.2.0 && git push origin v0.2.0`. GitHub builds both images (about an hour)
and publishes the release if they pass. If the change needs a rebuilt image, raise `docker/IMAGE_VERSION` too. A fork can point its studio at itself with the `UPDATE_REPO` environment variable.

## Accounts

Out of the box there is one user, `studio` (Admin, no password), auto-logged-in from this computer and
private home-network addresses, so it works with no sign-in. Under **Settings** you can set a password, add
users with only some roles or models, narrow the auto-login allow list, and give each user an API key for
scripts and agents. See `docs/ACCOUNTS.md`.

To let an AI agent use the studio (Claude Code, Claude Desktop, Cursor, VS Code, Codex, Gemini CLI or
anything that speaks MCP or HTTP), see [docs/CONNECT-AGENTS.md](docs/CONNECT-AGENTS.md). The studio serves MCP itself at
`http://<host>:29995/mcp`: an agent needs only that URL and an API key.

## Folders

Everything the app reads and writes is under `asset-studio/` (plus `config/` from this repo):

```
asset-studio/
  library/    finished files, in the same projects and folders as in the app: library/<project>/<folder>/
              (Unsorted/ holds what isn't in a project)
  inbox/      drop files here and they join the queue: images/, models/, textures/
  boards/     asset ripping: one folder per board, with its photos, pieces and board.json
  jobs/       working files: jobs/<kind>/processing|done|failed/<job>/
              (kinds: images, models, textures, materials, audio, rips, updates)
  system/     the queue, the list of folders, and caches (leave alone)
```

Each kind of work has the same name in `inbox/` and `jobs/`. What the inbox takes (results go to Unsorted):

- `inbox/images/`: a prompt `.txt` file (copy `config/TEMPLATE.txt`).
- `inbox/models/`: one image, or a view set named `name_front.png`, `name_back.png` (+ optional `_left`, `_right`).
- `inbox/textures/`: `name.glb` with `name_front.png` (+ optional `_back`, `_left`, `_right`).

A job's folder has its inputs, logs and work files. It starts in `processing/` and moves to `done/`, or to `failed/` with an
`error.txt`; the finished files are copied to the library. Rename, move and delete library files in the app rather than
on disk: it keeps track of each one. A shared asset is one file, in the first folder it was put in.

`config/` holds `config.json` (every model and texture method, re-read every job), `GUIDE.md` (folders, the
queue, how stable-diffusion.cpp works) and `IDEAS.md` (a big searchable list of prompt descriptors).

## Adding or comparing models: config.json

`config/config.json` is re-read before every job, so no restart is needed. It has one section per
stage, each a set of named profiles that appear as tick boxes in the UI:

- `t2i`: text → image models (stable-diffusion.cpp). To test a new model next to an old one, copy a
  profile under a new name (e.g. `qwen` → `qwen3`), point its `files` at the new model and tick both.
- `i2m`: image → 3D models. `input` is `single` or `views`; `code` is `hy3dshape` (Hunyuan3D-2.1) or
  `hy3dgen` (2.0/2mv); `model`/`load_args` say which weights. Tick several to get one model each.
- `m2t`: texturing. `method` is `project`, `hunyuan-paint` (with `paint_model`: the turbo or full Paint
  2.0 folder, or `hunyuan3d-paintpbr-v2-1` for Paint 2.1, which also paints a metal/roughness map; on an
  8 GB card it needs `attn_mb` ~192 and takes ~40 min at 30 steps; `use_refs` = `all`, `front` or `none` says which
  of your pictures replace the model's own views in the bake: `hunyuan21` uses `front`, keeping faces exact; `hunyuan21-own` uses `none`, Paint 2.1's own clean colour everywhere) or `repaint` (with `t2i`: which image profile repaints). A new image model can repaint
  textures just by adding an `m2t` profile that names it.

Prompt files use the same names: `models:` (t2i), `shape3d:` (i2m) and `texture:` (m2t).

## Tuning for your GPU

**Settings** is split in two. *Pipeline* (Text → image, Turnaround, Image → 3D, Texture, Finishing, Materials, Audio)
holds what gets made and how it looks; *Hardware* (Graphics card, Memory limits) holds how the work fits your computer.
They are the studio's defaults: any one job can change them on the studio page, under **Choose steps… → Advanced**
(agents and scripts: `tune`, with every setting and its range listed at `GET /api/tuning`). A job's own value wins over
the model's profile, which wins over the graphics card settings. Memory settings on a job need the System administrator role.

Hardware settings live in `config.json` → `gpu` (Settings → Graphics card). A **GPU profile** is a baseline for a
card size: which parts of each model sit on the GPU or the CPU, how big Paint 2.1's views are, how
attention is sliced to fit, and the texture size. `gpu.profile` is `auto` (the largest profile whose
`vram_gb` fits your card; Settings → Graphics card shows which is in use) or a profile name, and `gpu.overrides`
holds your own changes on top, e.g. `{"paint21_view_size": 768, "paint21_image_encoder": "gpu"}`. A
setting written in a model's own profile (`m2t.offload`, `m2t.attn_mb`) still wins. Each run's log shows
the profile and values it used under `GPU PROFILE`.

| | 8gb | 12gb | 16gb | 24gb |
|---|---|---|---|---|
| Status | **tested** (RX 5500 XT) | estimate | estimate | estimate |
| `shape_resident_gb` (3D shape model on the GPU; 64 = all) | 4 | 8 | 64 | 64 |
| `attn_chunk` (attention rows per slice) | 1024 | 2048 | 4096 | 8192 |
| `texture_size` (atlas px) | 2048 | 4096 | 4096 | 4096 |
| `upscale_tile` (px) | 256 | 512 | 512 | 1024 |
| `paint20_offload` (Paint 2.0) | model | model | none | none |
| `paint21_view_size` (Paint 2.1 views, px) | 512 | 512 | 768 | 768 |
| `paint21_attn_mb` (largest attention block, MiB) | 192 | 512 | 768 | 2048 |
| `paint21_text_encoder` | cpu | cpu | gpu | gpu |
| `paint21_image_encoder` (dinov2) | cpu | gpu | cpu | gpu |

**The 12, 16 and 24 GB profiles are estimates and have not been run on real cards.** They are scaled from
the 8 GB measurements (Paint 2.1 at 512 px peaked at 6.5 GiB; 768 px ran out of memory on 8 GB). If you
run one, please [open an issue](https://github.com/tarmael/asset-studio/issues) with your card, the
profile and overrides you used, which jobs you ran, their times and the "peak VRAM" lines from the logs,
including anything that ran out of memory. That is how these get verified.

Other things to tune:
- `config.json` → each `t2i` profile's `args` include `--backend te=cpu`, which runs the text encoder on the
  CPU to save VRAM. With 16 GB+ remove those two entries for faster prompts.
- `config.json` → `system.free_ram_extra_gb`: Hunyuan Paint refuses to start below its profile's `min_free_gb`
  of free RAM. If your system keeps RAM in a cache it frees on demand but Linux doesn't count as available
  (some filesystem caches do), put that many GiB here, or lower `min_free_gb`.
- klein and Qwen model files are 4-bit/6-bit quantised to fit 8 GB. With more VRAM you can download a Q8_0
  file and point `config.json` at it.

## More docs

- [docs/MODELS.md](docs/MODELS.md): which models fit your GPU, and adding or comparing models in `config.json`
- [AGENTS.md](AGENTS.md): step-by-step build instructions for an AI agent setting this up for someone
- [docs/CONNECT-AGENTS.md](docs/CONNECT-AGENTS.md): connecting an AI agent to a running studio (MCP for each harness, or HTTP)
- [docs/ACCOUNTS.md](docs/ACCOUNTS.md): users, roles, auto-login, API keys, logs
- `config/GUIDE.md`: how stable-diffusion.cpp works and how to write prompts; `config/IDEAS.md`: prompt ideas

## Licences, read before selling anything

| Model | Licence | Selling assets made with it |
|---|---|---|
| FLUX.2 klein 4B | Apache-2.0 | Yes, anywhere |
| TripoSG | MIT | Yes, anywhere |
| Project texturing, finishing, materials | this repo (MIT) | Yes, anywhere |
| Hunyuan3D-2.1, 2mv, 2.0 Paint | Tencent Hunyuan Community | Royalty-free under 1M monthly users, but **not in the EU, UK or South Korea**: output can't be used, distributed or displayed there |
| Qwen-Image-2.1 | Qwen Research | **No**: research and evaluation only |

For a game sold worldwide, the clear route is klein → TripoSG (or a turnaround with the Hunyuan
view-set model, if you'll never sell in those regions) → Project texturing.

This repository's own code is MIT licensed (see `LICENSE`); the models keep their own licences above.
