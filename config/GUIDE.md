# Asset Studio: folders, the queue and stable-diffusion.cpp

## Folders

Everything lives in one `asset-studio/` folder:

```
asset-studio/
  config/     config.json, TEMPLATE.txt, GUIDE.md (this file), IDEAS.md
  library/    finished files, in the same projects and folders as in the app: library/<project>/<folder>/
              (Unsorted/ holds what isn't in a project)
  inbox/      drop files here and they join the queue: images/, models/, textures/
  boards/     asset ripping: one folder per board, with its photos, pieces and board.json
  jobs/       working files: jobs/<kind>/processing|done|failed/<job>/
              (kinds: images, models, textures, materials, audio, rips, updates)
  system/     the queue, the list of folders, and caches (leave alone)
```

Each kind of work has the same name in `inbox/` and `jobs/`:

| Folder | What's in it |
|---|---|
| `jobs/<kind>/processing/<job>/` | A queued or running job: its inputs, logs and work files |
| `jobs/<kind>/done/<job>/` | The same folder once it finished: inputs, every log, every file it made |
| `jobs/<kind>/failed/<job>/` | Same, for jobs that failed or were cancelled, with `error.txt` saying why |
| `library/<project>/<folder>/` | Just the finished files, copied here so they're easy to grab |

What the inbox takes (results go to Unsorted; move them to a project in the app):
- `inbox/images/`: a prompt `.txt` file (copy `config/TEMPLATE.txt`).
- `inbox/models/`: one image, or a view set named `name_front.png`, `name_back.png` (+ optional `_left`, `_right`).
- `inbox/textures/`: `name.glb` with `name_front.png` (+ optional `_back`, `_left`, `_right`). Uses the methods ticked
  under Jobs in the web UI, or Project if none are ticked.

Rename, move and delete library files in the app rather than on disk: it keeps track of each one.

## Using the text-to-image queue

1. Copy `config/TEMPLATE.txt` into `inbox/images/` and give it a name, for example `kobold-scout.txt`.
2. Edit the settings above the `---` line and the prompt below it.
3. While it runs, everything is in `jobs/images/processing/kobold-scout/`. When it finishes, that folder moves to
   `jobs/images/done/kobold-scout/` (your prompt file, one `.log` per image starting with the full `sd-cli` command,
   the images and their settings), and the images are copied to `library/Unsorted/`:
   `kobold-scout_klein_<seed>.png`, `kobold-scout_qwen_<seed>.png`.
4. A prompt file that can't be read goes to `jobs/images/failed/<name>/` with an `error.txt` beside it.

Prompts run oldest first, one at a time. Within a prompt, each model runs in turn.
`config/config.json` is re-read before every job, so changes apply without restarting the app. It has three
sections, each a list of named profiles: `t2i` (text → image models), `i2m` (image → 3D models) and `m2t`
(texturing methods). Every profile shows up as a tick box in the web UI. Tick several in one stage to
compare them side by side; each makes its own output file.

The models stay in the models folder on the SSD, outside `asset-studio/`.

### Prompt file settings

| Setting | Example | Meaning |
|---|---|---|
| `models` | `klein`, `qwen`, `klein, qwen`, `all` | Which profiles to run. If left out, it uses `default_models` from config.json's `t2i` section. |
| `count` | `4` | Images per model. Each one uses the next seed up. |
| `seed` | `-1` or `12345` | `-1` picks a random seed. A fixed seed with the same settings gives the same image. |
| `size` | `1024x1024`, `832x1216` | Width × height. Use multiples of 16. |
| `steps`, `cfg`, `sampler`, `scheduler` | | Override that model's tuned defaults. Only for experiments. |
| `negative` | `blurry, text` | Things to avoid. This has **no effect** at cfg 1 (explained below). |

If a file has no `---` line, the whole file is the prompt and every setting uses its default.
A misspelt setting fails the prompt with a clear error instead of being silently ignored.

### Reproducing and iterating

The seed is in every filename. To refine an image you like, put `seed: <that number>` in a new prompt file and change one thing at a time. The same seed with a slightly different prompt usually keeps the composition and changes the details.

## Game-ready models

Every model gets finished before it's copied to the library (the `finish` section of `config.json`):

- **Fewer faces.** Shapes are reduced to `faces` (default 20,000) before texturing. The full-detail
  mesh stays in the project folder as `<name>_high.glb`.
- **Normal map.** For textured models, the full-detail shape is baked into a normal map, so the
  20k-face model shades like the 400k one. There's also a roughness map worked out from the colours.
- **Placed.** The origin goes to the centre of the base (the feet), front faces +Z and up is +Y,
  the glTF convention that Three.js, Blender and Godot all expect. Set `height` (metres) to scale
  every model to a real size, or set it per job.
- Per job: the **Faces** and **Height (m)** boxes in the web UI, or `faces3d:` and `height3d:` in a
  prompt file. Faces 0 keeps every face (and skips the normal map).
- `done/<job>/` keeps the unfinished working files (used by Texture/Repaint); `done/<job>/final/`
  and the library have the finished ones.

## Turnaround: one prompt to a model that's right on every side

Tick **Turnaround** in the Text → image tab (or `turnaround: yes` in a prompt file). For each image
model it draws:

1. a front view from your prompt,
2. a side view (face pointing left) of the same character, using the front as a reference image,
3. a back view, the same way,

then builds one model from all three with the view-set 3D model, textured with Project unless you
pick other methods. Side and back views from an image model don't always match the front perfectly,
so check the three images in `jobs/images/done/<job>/` if the model looks odd. The wording used for each
view is in the `turnaround` section of `config.json`.

## Characters: the same one in many pictures

Optional, for `klein` and `klein9b` only. In the Text → image tab press **Save a new character…**, or **Save character** on an
image in Results: give it a name, 1 to 4 pictures and, if you like, what must stay the same ("silver hair, blue ribbon").
Then pick it under **Character** and write only the new pose or scene. It works with styles, one job per line, turnarounds
and 3D. Small details can still change from picture to picture, and each saved picture needs more memory: start with one
clear full-body picture on a plain background. Deleting a character keeps the pictures made with it.

**Consistency LoRA** (klein 9B only, 0.3 GB): `bash scripts/download-models.sh klein9b-consistency`, or Settings → Models. A tick
box then appears when klein9b is ticked. It is used when drawing from pictures: a character, an edit, or the side and back of a
turnaround. klein 9B is non-commercial, with or without it. There is none for klein 4B, which uses the saved pictures alone.

## Materials: seamless textures for buildings and scenery

The **Material** tab (or `material: yes` in a prompt file) makes a tiling texture set in
`jobs/materials/done/<job>/` and the library:

| File | What it is |
|---|---|
| `<name>_basecolor.png` | the colour texture, drawn with wrap-around edges so it tiles |
| `<name>_normal.png` | normal map (OpenGL / glTF convention, green = up) |
| `<name>_roughness.png` | roughness (white = rough) |
| `<name>_height.png` | height / displacement (white = raised) |
| `<name>_ao.png` | ambient occlusion |
| `<name>_tiled.png` | 2×2 copies side by side, to check for seams |
| `<name>_preview.glb` | a panel with the material on it, for the 3D viewer |

Describe the surface, not a scene: "mossy cobblestone, rounded grey stones with moss in the gaps".
"Seamless tileable texture, top-down, even lighting..." is added for you (`material.prompt_suffix`).
The maps are worked out from the colours, so they suit stylised and painted textures best.

## Licences for what you make

| Model | Licence | Selling assets made with it |
|---|---|---|
| FLUX.2 klein | Apache-2.0 | Yes, anywhere |
| TripoSG (`triposg`) | MIT | Yes, anywhere |
| Finishing, materials | this app's own code (MIT) | Yes, anywhere |
| Every texture method, Project too | runs Hunyuan3D's renderer code | As Hunyuan3D, below |
| Hunyuan3D 2.1 / 2mv / Paint | Tencent Hunyuan Community | Yes, royalty-free under 1M monthly users, but **not in the EU, UK or South Korea**: their output can't be used, distributed or displayed there |
| Qwen-Image-2.1 | non-commercial | No |

For a game sold worldwide, klein → TripoSG is clear for the shape. Texturing is not yet: every method, Project and klein repaint too, runs Hunyuan3D's renderer code, and its licence leaves out the EU, the UK and South Korea.

## How stable-diffusion.cpp works

Every model here has three parts, and each profile names all three:

| Part | Flag | What it does | klein | qwen |
|---|---|---|---|---|
| Text encoder | `--llm` | Turns your prompt into numbers the image model understands. It runs once per image. | Qwen3-4B | Qwen3-VL-8B |
| Diffusion model | `--diffusion-model` | Starts from noise and removes it over the steps, guided by the text. This is the slow, GPU-heavy part. | FLUX.2 klein 4B | Qwen-Image-2.1 Turbo |
| VAE | `--vae` | Turns the model's small "latent" image into real pixels at the end. | FLUX.2 VAE | Qwen-Image VAE |

The parts must match each other. A VAE or text encoder from another model loads, but gives garbage or crashes.
The log's timing lines map to these parts: `encode_prompt` is the text encoder, `sample` is the diffusion model, and `vae_decode` is the VAE.

### Quantisation (the Q-names in file names)

GGUF files store weights in fewer bits:

- **Q8_0**: almost no quality loss, but the largest file.
- **Q6_K / Q5_K**: very close to Q8 and noticeably smaller.
- **Q4_K_S / Q4_K_M**: the usual sweet spot. Slight softening of fine detail.
- **Q3 / Q2**: visible quality loss. Only use them if nothing else fits.

On this card, **the diffusion model file must be under 4 GiB (about 4.29 GB)**. The AMD Vulkan driver won't allocate a single buffer larger than that. That's why klein uses Q6_K (3.4 GB) rather than Q8_0 (4.3 GB), and Qwen uses Q4_K_S (3.9 GB) rather than Q4_K_M (4.2 GB, which is borderline).

### Steps and cfg

- **Distilled "Turbo" models** (both of these) were trained to finish in a few steps: klein in 4, Qwen Turbo in 8. More steps mostly cost time and can even look worse.
- **cfg (guidance)** is how strongly each step is pushed towards your prompt and away from the negative prompt.
  - At cfg above 1, every step runs the model twice (once with the prompt, once with the negative), so it takes twice as long.
  - Distilled models have that guidance built in and expect **cfg 1**, which runs the model only once. That's why `negative:` does nothing for these two.
  - To keep something out of the image, write it into the prompt instead, for example "plain white background, no text".
- If you later add a non-distilled base model (for example Qwen-Image-2.1 non-Turbo, or SDXL), give its profile something like `steps: 20–30` and `cfg: 3–7`, and negatives will matter again.

### Samplers and schedulers

The **sampler** is the maths for each denoising step. The **scheduler** decides how big each step is.
`euler` is the safe default for flow-matching models like these two. The others (`dpm++2m`, `euler_a`, and so on) are mostly for SD1.5/SDXL-era models.
When you're experimenting, change one setting at a time and keep the seed fixed.

### Image size

- Both models were trained around **1 megapixel**. 1024×1024, 832×1216 (portrait) and 1216×832 (landscape) work well.
- Going much bigger tends to duplicate subjects (two heads, repeated patterns) and uses more VRAM.
- Going much smaller loses detail fast.
- Time grows with pixel count: 2× the pixels is roughly 2× the sample time.

### Where things run (`--backend`)

`--backend te=cpu` keeps the text encoder on the CPU. The text encoder only runs once and takes a few seconds there, which leaves the 8 GB of VRAM for the diffusion model and VAE. Without it, klein crashed on this card.

Other options to add to a profile's `args` if you ever run out of memory:

| Option | What it does |
|---|---|
| `--vae-tiling` | Decodes the image in tiles. Needed for very large sizes. |
| `--offload-to-cpu` | Keeps weights in RAM and moves them to the GPU as needed. Slower, but fits bigger models. |
| `--backend vae=cpu` | Runs the VAE decode on the CPU. Slow, but frees VRAM. |

`--attn-type off,diffusion=flash` turns on flash attention for the diffusion model. It's faster and uses less memory. Leave it on.

### Writing prompts

- **klein (FLUX.2)** and **Qwen-Image** both have LLM text encoders, so write plain descriptive sentences, not comma-separated tag lists like `masterpiece, best quality, 8k`. Those tags were for SD1.5/SDXL and do nothing here.
- Describe the following, roughly in this order:
  - subject
  - pose and view ("three-quarter view", "front view, T-pose")
  - clothing and props
  - background
  - lighting
  - style ("cel-shaded", "painterly", "pixel art", "low-poly game asset")
- **For images you'll turn into 3D models with Hunyuan3D**, ask for:
  - a single subject, full body, in frame
  - a plain white or grey background
  - a neutral pose with arms slightly away from the body
  - even lighting with no harsh shadows
  - "front view" or "three-quarter view"

  This gives the background remover and the 3D model the cleanest silhouette.
- Qwen-Image is noticeably better at **rendering words** (signs, labels, UI text). Put the exact text in quotes in the prompt.

### Adding a new model

1. Download its files into `<models folder>/<Name>/`. Remember the 4 GiB limit for the diffusion model file.
2. Add a profile to the `t2i` section of `config.json`, copying an existing one (e.g. copy `qwen` to `qwen3` to
   test Qwen-Image-3 next to Qwen-Image-2.1). Set its three `files`, its `defaults` (steps and cfg from the model's card), and keep the `args` line.
3. Use the profile's name in a prompt file's `models:` line. No restart is needed.

The supported model families and their exact files are listed in the stable-diffusion.cpp docs: https://github.com/leejet/stable-diffusion.cpp/tree/master/docs/models

### Licences

- **FLUX.2 klein 4B** is Apache-2.0: fine for commercial use.
- **Qwen-Image-2.1** is non-commercial only (research and evaluation). Don't ship its output in a paid game without a licence from Qwen.
