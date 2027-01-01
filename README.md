# Asset Studio

A local web app with one GPU queue for game assets:

- **Projects and folders**: everything you make lives in a project. Any asset or board can be moved, shared with another
  folder (one asset, shown in both) or duplicated into one
- **Tags**: put words of your own on images, models, audio, boards and ripped pieces, one at a time or on everything selected
  (**Tags…**). Click a tag to see everything in the project that has it, whatever folder or board it is in
- **Text → image** with FLUX.2 klein (4B or 9B), FLUX 3 Image Klein and/or Qwen-Image-2.1 Turbo (stable-diffusion.cpp)
- **Edit image**: change a picture with a prompt, using up to three more as references; the original is kept
- **Characters** (optional, klein 4B and 9B): save one from 1 to 4 pictures and draw it again in new poses and scenes
- **Image → 3D** with Hunyuan3D-2.1 or TripoSG (one image), or Hunyuan3D-2mv turbo (a front/back[/left/right] view set)
- **Texturing** with five methods you pick per job: project your references, Kandinsky3D-tex (may be sold anywhere), Hunyuan3D-2.0 Paint,
  klein repaint, Qwen repaint
- **Full pipeline**: one prompt → an image per model → a 3D model per image → textured `.glb` files
- **Extend a picture** past its edges (outpainting): drag the edges out or pick a shape such as 16:9, and FLUX.2 klein 4B draws the
  rest to match. The original's own pixels stay. Needs a 76 MB add-on (Apache-2.0), part of the usual download.
- **Turnaround**: one prompt, or a picture you have (any image, or a ripped piece), → front, side and back views of the
  same character. Stop there, or go on to one view-set model, straight away or after a look at the pictures
  For houses and shops choose *Building*: the front is drawn again straight on and whole, on a flat base, and gets a real side and back.
  Say what its sign reads, or that it has none: image models make up lettering otherwise.
  Describe coloured lights too, or they often turn yellow.
- **Game-ready models**: reduced to a face budget (default 20k) with the full detail baked into a normal
  map, a roughness map, origin at the feet, front +Z / up +Y, optional scale to real metres
- **Asset ripping** (its own tab): drop a photo on a board and the assets in it are found and outlined (Segment Anything), or
  only the ones you name, such as "barrel, sword" (Grounding DINO). Untick, join or name them and rip them all at once, each into its own
  picture (transparent and on white). Outline anything else, or refine a piece, with a pencil; rip pieces out of pieces, try again as a new take, optionally keep what's left,
  and send anything on to 3D. *Exact* keeps the photo's pixels; *Clean up* has an image model redraw it and, if you like,
  finish what the edge of the photo or something in front hides.
  *Redraw*, *Regenerate*, *Focus* (one outlined detail) and *Upscale* (2× or 4×, up to 4096 px) make new takes of a piece
- **Audio** (its own tab): music with ACE-Step 1.5, sound effects with Stable Audio 3 Small SFX, narration with
  Kokoro and voice cloning with Chatterbox; build with `docker/Dockerfile.audio` on top of an image (see `docs/MODELS.md`)
- **Your own models**: upload a `.glb`, `.obj`, `.stl`, `.ply`… and texture it, clean it up, give it bones or export it
- **Clean topology**: any model without bones laid again as an even grid of quads, with its texture carried over
- **Export for an engine**: any model as `.glb`, FBX, STL for 3D printing, or ready for Unity, Unreal or Godot, with levels of detail, collision and packed maps
- **Asset packs**: a folder, or a whole project, as one `.zip` for a game project: named models as `.glb` and `.fbx` with levels
  of detail, collision shapes and textures, plus thumbnails, a manifest and the licence of every model that was used
- **Bones and animation**: gives a standing two-legged character a skeleton and the clips idle, walk, run and wave
- **Styles and batches**: one look for a whole set, and a list of prompts queued in one go
- **Materials**: seamless tiling colour textures plus normal, roughness, height and AO maps, from a prompt or from part of a photo (its own pixels, made to tile; no AI model needed)
- **Pause queue** (top of the page, and for agents): before the next job or after the waiting ones, for a set time or until you resume it
- Drag-to-reorder queue, drop folders for prompt files and images, GPU/CPU/RAM stats, fan control on
  discrete Radeons (can be switched off under **GPU** at the top, if your system looks after the fan)

Open it at `http://<host>:29995`.

## Which build

Two ways to run it: in a **container** (Linux with Docker), or **without one** on Windows or Linux with an install script.

| Your hardware | OS | Container | Without a container |
|---|---|---|---|
| NVIDIA RTX 30 / 40 / 50 | Linux | `compose.nvidia.yaml` | `./install.sh` |
| NVIDIA RTX 30 / 40 / 50 | Windows | – | `install.bat` |
| AMD RX 7000 / RX 9000 | Linux | `compose.rocm.yaml` with `GFX=gfx110X-all` / `gfx120X-all` | `./install.sh` |
| AMD RX 7000 / RX 9000 | Windows | – | `install.bat` |
| AMD Strix Halo (Ryzen AI Max) | Linux | `compose.rocm.yaml` | `./install.sh` |
| AMD Strix Halo (Ryzen AI Max) | Windows | – | `install.bat` |
| AMD RX 5000 / RX 6000 (RDNA 1/2) | Linux | `compose.rocm.yaml` with `DOCKERFILE=docker/Dockerfile.rocm-dev GFX=gfx1012` (RX 5500–5700) or `gfx1030` etc.; uses AMD's development builds | `./install.sh`: pictures only |
| AMD RX 5000 / RX 6000, Intel and others | Windows | – | `install.bat`: pictures only |

**Confirmed on real cards so far: the RX 5500 – 5700 container row, and pictures and asset ripping on an RTX 4070 SUPER under Windows.** [docs/TESTED.md](docs/TESTED.md) lists what has been run, on what, and how to add yours.

The app itself detects the GPU family at start-up (see `app/gpuinfo.py`) and adapts its stats and fan
control; what differs per vendor is the Dockerfile, or what the install script fetches.

## Version

0.1 (`app/VERSION`, git tag `v0.1.0`). Check a running build with `python3 scripts/smoke-test.py`: one
prompt through image, 3D and two texture methods, failing if any job fails.

## Set up in a container

Needs Docker with Compose. NVIDIA also needs the NVIDIA Container Toolkit.

```bash
bash scripts/download-models.sh --plan   # what suits your card, with download sizes and VRAM estimates; downloads nothing
docker compose -f compose.nvidia.yaml up -d --build     # or compose.rocm.yaml
```

The first time you open it, **Settings → First steps** suggests models from what you want to make, whether you sell it and where. Or open
**Settings → Models and disk** and choose them yourself. For each image model the size that suits your card is chosen
already, with settings to match; pick another (Q4_K_M, Q8_0…) if you like, and change to a different one later. Only the 8 GB choices for klein 4B and
Qwen have been tested, the rest are estimates: **Tell us how it runs** on a model opens a GitHub issue to fill in. When a model is ready, **Settings** next to it opens
its own settings. Downloads run next to the job queue and go on after a restart.

*Coming from an older version?* The studio could only read the models folder then. `git pull` and `docker compose -f … up -d` once, with the
queue empty; with a compose file of your own, take `:ro` off its `/models` line first.

Or download from the command line, before or after starting it:

```bash
bash scripts/download-models.sh                          # the usual set: ~94 GB into ./models for an 8 GB card, more for a bigger one
bash scripts/download-models.sh klein --size Q4_K_M      # one model, in a size of your choice
```

To download less, put any of these in front: `SKIP_AUDIO=1` (28 GB), `SKIP_PAINT21=1` (11 GB), `SKIP_QWEN=1` (11 GB), `SKIP_PAINT_FULL=1`
(5 to 10 GB). Or name just the models you want: `bash scripts/download-models.sh klein triposg`. Every file is pinned to one version and
checked before it is used, and a download that was cut off goes on where it stopped. `--status` lists what you have and `--verify` checks every
file for damage. A model that isn't downloaded isn't offered in the studio.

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

The image holds the GPU software, Blender and the third-party model code, which an update can't change. If a version needs
a newer image, the Updates page says so; then, with the queue empty:

```bash
git pull
docker compose -f compose.nvidia.yaml up -d --build     # or compose.rocm.yaml
```

Updating by hand this way (without `--build`: `stop`, `git pull`, `start`) always works too, and the code you pulled
then replaces an update installed from the page.

*Publishing a release* (maintainers): raise `app/VERSION` and push to `main`, then push a tag with the same number; its
message becomes the release notes: `git tag -a v0.2.0 && git push origin v0.2.0`. GitHub installs the studio on Linux and
Windows without a container, uses it in a real browser (`tests/webui.py`), runs the other tests (`tests/run.py`) and then publishes the release.
If the change needs a rebuilt image, raise `docker/IMAGE_VERSION` too, and first run the CI workflow by hand: only that builds the container images. A fork can point its studio at itself with the `UPDATE_REPO` environment variable.

## Set up without a container (Windows and Linux)

Get the code (`git clone`, or on GitHub **Code → Download ZIP** and unpack it, on Windows somewhere short like `C:\AssetStudio`). Then:

| | Windows | Linux (x86-64) |
|---|---|---|
| Install | double-click `install.bat` | `./install.sh` |
| Start | double-click `start.bat` | `./start.sh` |
| Download models from the command line | `models.bat plan`, `models.bat get klein` | `bash scripts/download-models.sh` |

You only need an up-to-date graphics driver. The installer finds your card and puts everything (its own Python, PyTorch, stable-diffusion.cpp's
ready-made build, the 3D models' code, Blender) into `native/`: about 16 GB for NVIDIA, 22 GB for AMD, 7 GB for pictures only. Nothing goes anywhere else, and
no administrator rights are needed; deleting `native/` removes it. If it stops half-way, run it again. It ends with a summary (also in
`native/INSTALLED.txt`), and on Windows offers a desktop shortcut; `start.bat --shortcut` makes one later. The first time you open the studio,
**First steps** asks what you want to make, whether you sell it and where, and suggests the models to download.

Options for the installer: `--audio` adds music, sound effects and narration (8 GB more); `--no-blender` leaves Blender out (1.5 GB); `--gpu nvidia`, `rx7000`, `rx9000`, `strix` or `none` when it
picked the wrong card. For starting: `--lan` lets other computers on your network in (otherwise only this one can open it), `--port 8000`, `--no-browser`.

What is different from the container:

- **3D and texturing need an NVIDIA card, or an RX 7000, RX 9000 or Strix Halo.** On other cards you get pictures (through Vulkan), asset ripping,
  materials, rigging and packs, and the studio says that 3D is left out. An RX 5000 or 6000 can do 3D in the container on Linux.
- Texture baking uses a rasterizer written in PyTorch (`app/soft_raster.py`) instead of a compiled one, so you don't need a compiler. It gives the same result, more slowly.
- On Windows, AMD cards show no load or temperature, and there is no fan control.
- For music and narration with `--audio` on Linux, also install `espeak-ng` and `ffmpeg` from your distribution.

Models, library and settings are in the same folders either way (`models/`, `asset-studio/`, `config/`), so you can change between container and
no container; just don't run both at once. **Settings → Updates** works too. When it says a version needs newer parts, get the code again and run the
installer once more. `python scripts/native.py check` (with the Python in `native/venv`) shows whether every part loads.

## Exporting one model

The export button on a model makes your default type; the arrow next to it has the others. Set the default, the levels of detail and the
collision shapes under Settings → My account (each user has their own). The `.glb` is the master copy: every other type is made from it when you ask.

| Type | You get |
|---|---|
| glTF | the `.glb` itself |
| FBX | one `.fbx`, plus the maps as files |
| Unity | `.fbx` with an LOD group, a second `.fbx` with collision shapes, `MetallicSmoothness` (URP, Built-in) and `MaskMap` (HDRP) |
| Unreal | `.fbx` with `UCX_` collision, one `.fbx` per extra LOD, an `ORM` map and a DirectX normal map |
| STL | one `.stl` for 3D printing or CAD: the shape only, in full detail if the studio still has it, Z up, 100 mm at its longest |
| Godot | one `.glb` with `-convcolonly` collision; Godot makes its own LODs |

A `README.txt` in the `.zip` says what to do in the engine. Characters keep their bones and clips in every type, and get no collision shapes.
The `.fbx` files have been checked in Blender, **not yet in Unity, Unreal or Godot themselves**.

## Your own models and clean topology

**Upload a model** (on a folder's page, in the results, or drop the file on the page) takes `.glb`, `.gltf`, `.obj`, `.stl`, `.ply`, `.off`, `.3mf`, or a
`.zip` with one of them and its textures. `.fbx` can't be read: export it as `.glb` from Blender first. Say which way is up and where its front is, and it
is turned to match the studio's own models. To texture it, add a picture of it (at least the front). Files over 500 MB are refused (`UPLOAD_MB`).

**Clean topology…** lays a model again in quads (with [Instant Meshes](https://github.com/wjakob/instant-meshes), BSD-3), then carries colour, roughness, metal and
the normal map over. It bends better than the triangles a generated model has. Do it before *Add bones*. It follows the shape, not the anatomy: no
hand-placed loops round eyes or joints, and thin parts such as cloth edges and fingers can come out rough: compare it with the original, and try more quads. Quads are kept in `.fbx`; a `.glb` can only hold triangles. It needs a package that
images built before December 2026 don't have: rebuild the image, or run the installer again.

## Asset packs

**Export pack…** on any folder makes a job that builds the `.zip` and puts it in that folder:

```
Goblin-Market/
  Models/SM_OakBarrel/   SM_OakBarrel.glb, _LOD1.glb, _LOD2.glb, UCX_SM_OakBarrel.glb (collision), SM_OakBarrel.fbx, T_OakBarrel_BaseColor.png...
  Images/  Audio/  Materials/MAT_MossyStone/  Thumbnails/
  manifest.json          every asset: files, sizes, checksums, faces, prompt, seed, licence
  LICENCES.txt           what each model used allows, and what to check yourself
```

- Each level of detail has half the faces of the one before and uses the same textures. In the `.fbx` the names are the ones
  Unity (`_LOD0`, `_LOD1`…) and Unreal (`UCX_…`) look for.
- The dialog shows what may be sold before you export; *Only what may be sold* leaves the rest out. An asset counts as every model behind it:
  the picture, the shape and the texture. This is a summary of the licences, not legal advice.
- *Models for* makes the pack for one engine, with only the files it takes in (see above).
- The `.fbx` carries colour and normal maps; roughness and metal are in the `.glb` and the separate textures.

**Add bones…** on a model (texture it first) makes a new `.glb` with a skeleton and four clips. It fits the bones to the shape on the CPU,
without an AI model, so it has rules: one character, standing on two legs, facing forward, arms held away from the body. It refuses what it can't
read, and very bulky or shaggy characters may stretch at the joints: **Joints…** shows how it came out and lets you correct a joint. Models with
bones keep them in the `.fbx` and in every level of detail.

## When something goes wrong

- **A step fails**: it is tried once more, then the job fails. Settings → Limits and retries → *Attempts* (`system.max_attempts`, 2) changes that;
  each failed try keeps its log as `….try1.log`. Steps that worked aren't repeated.
- **The card gets too hot**: Settings → Limits and retries → *Rest at* (`system.rest_at_c`, off by default) holds the running job at that temperature
  and lets it go on once the card has cooled down to `system.rest_until_c`. For a card with weak cooling or a broken fan. Linux only.
- **The disk fills up**: the queue waits while less than 2 GB is free (`system.min_free_disk_gb`) and goes on by itself. Settings → Models and disk
  shows what takes the space and can delete working folders that nothing uses any more.
- **Deleted by mistake**: what you delete in the app goes to the bin (on the Projects page), where it can be put back for 30 days (Settings → Limits
  and retries → *Keep in the bin*, `system.bin_days`). Emptying the bin frees the disk space at once.
- **Monitoring**: `GET /api/health` answers 503 if the queue has stopped for good, and lists passing problems under `warnings`.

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
  covers/     pictures made for project covers
  bin/        what was deleted in the app, until it is put back or its days are over
  boards/     asset ripping: one folder per board, with its photos, pieces and board.json
  jobs/       working files: jobs/<kind>/processing|done|failed/<job>/
              (kinds: images, models, textures, materials, audio, rips, rigs, packs, updates)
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
- `styles`: the style presets, each a `prompt` with `{prompt}` where yours goes (Settings → Styles).
- `i2m`: image → 3D models. `input` is `single` or `views`; `code` is `hy3dshape` (Hunyuan3D-2.1) or
  `hy3dgen` (2.0/2mv); `model`/`load_args` say which weights. Tick several to get one model each.
- `m2t`: texturing. `method` is `project`, `hunyuan-paint` (with `paint_model`: the turbo or full Paint
  2.0 folder, or `hunyuan3d-paintpbr-v2-1` for Paint 2.1, which also paints a metal/roughness map; on an
  8 GB card it needs `attn_mb` ~192 and takes ~40 min at 30 steps; `use_refs` = `all`, `front` or `none` says which
  of your pictures replace the model's own views in the bake: `hunyuan21` uses `front`, keeping faces exact; `hunyuan21-own` uses `none`: Paint 2.1 paints every side, and the result is matched to your picture's range of colours, unless `color_match` is false), `views` (Kandinsky3D-tex, with the studio's own renderer) or `repaint` (with `t2i`: which image profile repaints). A new image model can repaint
  textures just by adding an `m2t` profile that names it.

Prompt files use the same names: `models:` (t2i), `shape3d:` (i2m) and `texture:` (m2t).

## Tuning for your GPU

**Settings** is split in two. *Pipeline* (Text → image, Turnaround, Image → 3D, Texture, Finishing, Materials, Audio)
holds what gets made and how it looks; *Hardware* (Graphics card, Limits and retries) holds how the work fits your computer.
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

- [docs/TESTED.md](docs/TESTED.md): confirmed graphics cards and systems, and how to add yours
- [docs/MODELS.md](docs/MODELS.md): which models fit your GPU, and adding or comparing models in `config.json`
- [AGENTS.md](AGENTS.md): step-by-step build instructions for an AI agent setting this up for someone
- [docs/CONNECT-AGENTS.md](docs/CONNECT-AGENTS.md): connecting an AI agent to a running studio (MCP for each harness, or HTTP)
- [docs/ACCOUNTS.md](docs/ACCOUNTS.md): users, roles, auto-login, API keys, logs
- `config/GUIDE.md`: how stable-diffusion.cpp works and how to write prompts; `config/IDEAS.md`: prompt ideas

## Licences, read before selling anything

| Model | Licence | Selling assets made with it |
|---|---|---|
| FLUX.2 klein 4B | Apache-2.0 | Yes, anywhere |
| FLUX.2 klein 9B | FLUX Non-Commercial | **No** |
| FLUX 3 Image Klein | FLUX Kommunity | Yes, if you make under US$5M a year |
| Qwen-Image-2.1 | Qwen Research | **No**: research and evaluation only |
| TripoSG | MIT | Yes, anywhere |
| Hunyuan3D-2.1, 2mv, 2.0 Paint, 2.1 Paint | Tencent Hunyuan Community | Royalty-free under 1M monthly users, but **not in the EU, UK or South Korea**: output can't be used, distributed or displayed there |
| Finishing, materials, bones, clean topology | this repo (MIT) | Yes, anywhere (the picture's own model counts too) |
| Kandinsky3D-tex (`kandinsky`) | Apache-2.0 | No limits. The one texture method that runs nothing of Hunyuan3D's |
| Every other texture method, **Project and klein repaint too** | Tencent Hunyuan Community | They run Hunyuan3D's renderer code, so the same limits: **not in the EU, UK or South Korea** |
| Blender | GPL | Yes, anywhere: its licence doesn't cover what you make with it |
| RealESRGAN x4 (upscaling) | BSD-3-Clause | Yes, anywhere |
| ACE-Step 1.5, Chatterbox | MIT | Yes, anywhere |
| Kokoro | Apache-2.0 | Yes, anywhere |
| Stable Audio 3 Small SFX | Stability AI Community | Yes, if you make under US$1M a year |

The studio works from the same list (`scripts/models.json`) and shows it under Settings → Models and disk and in every pack.
From 16 GB of VRAM up, klein 9B is ticked instead of 4B: untick it for anything you want to sell.

For a game sold worldwide, klein → TripoSG is clear for the **shape** and `kandinsky` for the **texture** (37 GB, about an hour a model on an 8 GB card).
Earlier versions of this page said Project was too, which was wrong.

This repository's own code is MIT licensed (see `LICENSE`); the models keep their own licences above.
