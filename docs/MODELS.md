# Fitting models and using config.json

Everything the app can run is listed in `config/config.json`. It's re-read before every job, so
edit it while the app runs; new profiles appear as tick boxes after a page refresh. If the file has an
error, the UI shows it and keeps using the last good version.

Three sections, one per stage. Each has named `profiles`; tick several to get one result from each.

## Will it fit my GPU?

`bash scripts/download-models.sh --plan` lists the image models with the files, download size and estimated VRAM for your card
(the table is in `scripts/models.json`). Rough guide for the model weights on the GPU at once:

| VRAM | Text → image | Image → 3D | Texture |
|---|---|---|---|
| 8 GB | klein Q6_K, FLUX 3 UD-Q4_K_XL, Qwen Q4_K_S, text encoder on CPU | 2.1 with `shape_resident_gb` 3.5, 2mv turbo | Paint turbo (5 GB peak) |
| 12–16 GB | klein 4B Q8_0 with its text encoder on GPU; at 16 GB klein 9B Q8_0 with its encoder on CPU | 2.1 fully resident | Paint turbo or full (6.3 GB peak) |
| 24 GB+ / Strix Halo | anything here, F16 if you like | everything resident | everything |

Settings → Models and disk shows this for every size of each image model, and downloads it. The text encoder goes on the card when there is room for it.

Rules of thumb:
- A GGUF quant uses about its file size in VRAM, plus 1–2 GB to work in at 1024×1024.
- On AMD with Vulkan, keep each model file under 4 GiB.
- Run out of memory? Use a smaller quant, add `"--backend", "te=cpu"` to a t2i profile's `args`, or
  lower "Shape model kept on the card" for 3D (Settings → Graphics card; README, "Tuning for your GPU").

## t2i: text → image (stable-diffusion.cpp)

```json
"klein": {
  "description": "Shown in the UI.",
  "files": {
    "--diffusion-model": "/models/FLUX2-klein-4B/flux-2-klein-4b-Q6_K.gguf",
    "--llm": "/models/FLUX2-klein-4B/Qwen3-4B-Q4_K_M.gguf",
    "--vae": "/models/FLUX2-klein-4B/flux2-vae.safetensors"
  },
  "defaults": {"steps": 4, "cfg": 1.0, "sampler": "euler"},
  "args": ["--backend", "te=cpu", "--attn-type", "off,diffusion=flash"],
  "edit_files": {}
}
```

- `files`: sd-cli flag → file. Paths are inside the container (`/models` = your models folder). Which
  flags a model needs is in stable-diffusion.cpp's `docs/models/` page for it.
- `defaults`: what the model is tuned for. Distilled/Turbo models want few steps and cfg 1.
- `args`: any other sd-cli flags.
- `edit_files`: extra flags only used when this model is given pictures: editing, asset ripping, turnarounds and repainting
  (Qwen needs its vision projector here).
- `edit`: `false` keeps a model that can't take reference pictures out of Edit image.

**Compare a new model with an old one:** copy a profile under a new name, change `files` (and
`defaults` to what the new model's card says), tick both. You get one image from each, same prompt
and seed.

```json
"qwen3": { ...copy of "qwen"..., "files": { "--diffusion-model": "/models/Qwen-Image-3/....gguf", ... } }
```

`default_models` sets which boxes start ticked.

## i2m: image → 3D (Hunyuan3D, TripoSG)

```json
"hy21": {"input": "single", "code": "hy3dshape", "model": "Hunyuan3D-2.1", "load_args": {},
         "steps": 30, "guidance": 5.0, "octree": 256}
```

- `input`: `single` (one image) or `views` (front + back, optional left/right).
- `code`: `hy3dshape` for Hunyuan3D-2.1, `hy3dgen` for 2.0 / 2mv, `triposg` for TripoSG.
- `model`: a folder under `/models/Hunyuan` (TripoSG: under `/models`), or a Hugging Face repo id;
  `load_args` go to `from_pretrained` (subfolder, variant…).
- `rotate`: if a model comes out facing the wrong way, turn it to front +Z / up +Y, e.g. `"y:90"`.
  Texturing and finishing assume that frame.
- `steps` (fewer = faster, rougher), `guidance`, `octree` (mesh resolution; 256 is plenty).

Add a variant, e.g. 2mv non-turbo: copy `hy2mv-turbo`, set `load_args.subfolder` to
`hunyuan3d-dit-v2-mv` and `steps` to 30. `default_single` / `default_views` set the starting ticks.

## finish, turnaround, material, rip

- `finish`: `faces` (reduce before texturing, default 20000, 0 = off), `height` (metres, null = keep),
  `roughness`, `roughness_variation`, `least_roughness` (the glossiest a texture model's own roughness map may get), `normal_size`, `normal_map`.
- `turnaround`: the wording added for the `front`, `side` and `back` views, and the default `texture`. The side and back are drawn from the front picture with this wording alone: `{notes}` is where the
  parts of your prompt about the back or sides go ("a torn cape down its back"). `{prompt}` puts in the whole prompt, but a long description of the front makes most models draw the front again.
- `material`: `model`, `width`/`height`, `normal_strength`, `roughness`, `prompt_suffix`.

- `rip`: `model` (the image model asset ripping starts with) and its wording: `clean_prompt`, `whole_prompt` (Clean up that also finishes hidden parts), `left_prompt`, `redraw_prompt`, `redraw_small_prompt` (Redraw for a small piece, one enlarged more than 8 times; without a note, Redraw also gets the original's colours back afterwards),
  `regenerate_prompt`, `focus_prompt`.

All are optional in `config.json`; missing keys use the built-in defaults.

## styles: one look for many assets

```json
"styles": {"profiles": {"toon": {"description": "Cartoon, bold and clean", "prompt": "{prompt} Cartoon game asset, rounded shapes...", "negative": ""}}}
```

Your prompt goes where it says `{prompt}`. Pick one next to the prompt, with `style: toon` in a prompt file, or as `style` over the API.
Without this section the five built-in ones are used.

## m2t: texturing

| `method` | Extra keys | What it does |
|---|---|---|
| `project` | none | Fits your reference image(s) to the model and paints them on. Fast; best with a view set. |
| `hunyuan-paint` | `paint_model`: `hunyuan3d-paint-v2-0-turbo` or `hunyuan3d-paint-v2-0` | Hunyuan Paint fills every side; uses your back/side images when you have them. |
| `views` | `model`: the folder of Kandinsky3D-tex; `use_refs`: `all`, `front` or `none`; `metal`: `model` or `none` (people, animals, cloth, wood: the model can take dark skin for bronze); `steps` (20); `min_free_gb` | Your pictures go straight onto the shape, shifted a little (at most 3%) so that a drawn face sits on the modelled one; drawn outlines that would land on the surface behind are taken off, and on a standing figure also the thin lines painted on the sides of the head; Kandinsky3D-tex paints six views for what they don't show, with metal and roughness. Runs nothing of Hunyuan3D's, so there is no limit on where you sell. 37 GB, about an hour on an 8 GB card. Takes no `prompt`. |
| `repaint` | `t2i`: a t2i profile name | That image model redraws the model's four sides in the style of your picture. A side that comes out in another pose is tried again, then the opposite side is turned over if the model is symmetrical. Slow; some seams. |

Optional on any: `prompt` (always added for this method; not `views`), `faces` (mesh is reduced to this before
painting, default 40000), `size` (texture size, default 2048).

A new image model can texture models with no code: add a `t2i` profile for it, then an `m2t` profile
with `"method": "repaint", "t2i": "<its name>"`.

`default_folder` lists the methods applied to images dropped in `inbox/models/`.

## Prompt files and the UI use the same names

In a prompt `.txt`: `models: klein, qwen3`, `shape3d: hy21`, `texture: project, hunyuan`. Unknown names
send the file to `failed/` with a note saying which name was wrong.

## audio: music, sound effects, narration

The **Audio** tab (top left) has its own form and results; the queue is shared with images and 3D.
Each profile in `config.json → audio.profiles` names an `engine` (`ace-step`, `stable-audio`, `kokoro`,
`chatterbox`), a `mode` (`music`, `sfx`, `speech`: which form it shows in), the `python` of the engine's
own environment (`/audio/<env>/bin/python`, built by `docker/Dockerfile.audio`) and its `model` folder.

| Profile | Licence | Notes |
|---|---|---|
| `ace-step` | MIT | ACE-Step 1.5 turbo, 8 steps. Caption = style; lyrics with `[verse]`/`[chorus]` tags, empty = instrumental. Runs without its 5 Hz LM (less VRAM). |
| `stable-audio` | Stability AI Community (free under US$1M revenue) | Stable Audio 3 Small SFX. Gated download: accept its terms on its page, then `hf auth login` on the computer that downloads (or put a token in `models/audio/hf/token`) and rerun the download script. |
| `kokoro` | Apache-2.0 | 82M, fast; `voices` lists the presets shown in the UI (first letter = language: a US, b UK English). |
| `chatterbox` | MIT | Give a 5–10 s reference `.wav` path (inside `/studio`) to clone a voice. |

The audio engines need library versions that clash with the 3D ones, so `docker/Dockerfile.audio` builds them
into separate venvs on top of a finished image, reusing its PyTorch, and builds torchaudio from source to match.

## scripts/models.json: what can be downloaded

The list behind `download-models.sh`, Settings → Models and disk, and the licences in asset packs. To add a model:

1. Under `models`, add an entry: `title`, `kind` (`t2i`, `i2m`, `m2t` or `audio`), `licence` and its `files` (paths under the models folder).
   An image model has `sizes` (name → file) and `tiers` (card size in GB → model file, text encoder, and `cpu` or `gpu` for the encoder: the choice for that card)
   instead of `files`; add a card size to `tested` once someone has really run it. Other kinds have `profiles`: what goes into `config.json` with the model.
2. Under `files`, add each file with only its Hugging Face `repo` and `file`.
3. `python3 scripts/get_models.py lock <name>` fills in the version, size and checksum. Run it again to move to a newer version.
4. `bash scripts/download-models.sh <name>`, which also adds its profile to `config.json`.

`licence.sell` is `yes`, `limited` or `no`; `note` is shown next to it. A model of your own that isn't in the list works too, but its licence counts as
unknown in a pack. Say what it is in its profile: `"licence": {"name": "MIT", "sell": "yes"}`.
