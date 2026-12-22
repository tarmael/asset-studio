#!/usr/bin/env python3
"""Which image model files suit which graphics card. download-models.sh uses this; it needs only Python itself.

  image_models.py plan  [--vram GB] [model ...]    what each model would download and need on this card, and on others
  image_models.py files [--vram GB] [model ...]    one "repo <tab> file <tab> destination" line per file
  image_models.py config [--vram GB] [model ...]   add or update their profiles in config.json (after the download)

Without --vram the card is detected; without models it is the usual set for that card.
VRAM figures are estimates: the size of what sits on the card, plus WORK GiB to draw one 1024 x 1024 picture.
"""
import argparse, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
GIB, WORK = 2**30, 2.0
TIERS = (8, 12, 16, 24)

# files: destination -> (repo, file in the repo, bytes). Each tier names its diffusion model, its text encoder and where that runs.
K4, K9, F3, QW = "FLUX2-klein-4B/", "FLUX2-klein-9B/", "FLUX3-klein/", "Qwen-Image-2.1/"
VAE2 = K4 + "flux2-vae.safetensors"
FILES = {
    VAE2: ("black-forest-labs/FLUX.2-klein-4B", "vae/diffusion_pytorch_model.safetensors", 168_000_000),
    K4 + "flux-2-klein-4b-Q6_K.gguf": ("unsloth/FLUX.2-klein-4B-GGUF", "flux-2-klein-4b-Q6_K.gguf", 3409125952),
    K4 + "flux-2-klein-4b-Q8_0.gguf": ("unsloth/FLUX.2-klein-4B-GGUF", "flux-2-klein-4b-Q8_0.gguf", 4300644928),
    K4 + "Qwen3-4B-Q4_K_M.gguf": ("unsloth/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf", 2497281312),
    K9 + "flux-2-klein-9b-Q3_K_M.gguf": ("unsloth/FLUX.2-klein-9B-GGUF", "flux-2-klein-9b-Q3_K_M.gguf", 4769503520),
    K9 + "flux-2-klein-9b-Q6_K.gguf": ("unsloth/FLUX.2-klein-9B-GGUF", "flux-2-klein-9b-Q6_K.gguf", 7865162016),
    K9 + "flux-2-klein-9b-Q8_0.gguf": ("unsloth/FLUX.2-klein-9B-GGUF", "flux-2-klein-9b-Q8_0.gguf", 10245691680),
    K9 + "Qwen3-8B-Q4_K_M.gguf": ("unsloth/Qwen3-8B-GGUF", "Qwen3-8B-Q4_K_M.gguf", 5027784512),
    K9 + "Qwen3-8B-Q8_0.gguf": ("unsloth/Qwen3-8B-GGUF", "Qwen3-8B-Q8_0.gguf", 8709519168),
    F3 + "flux-3-image-klein-UD-Q4_K_XL.gguf": ("unsloth/flux-3-image-klein-GGUF", "flux-3-image-klein-UD-Q4_K_XL.gguf", 3929944992),
    F3 + "FLUX-3-Image-Klein-Q8_0.gguf": ("AtomicChat/FLUX-3-Image-Klein-GGUF", "FLUX-3-Image-Klein-Q8_0.gguf", 5991734240),
    F3 + "Qwen3-VL-4B-Instruct-Uncensored-Q8_0.gguf": ("AtomicChat/FLUX-3-Image-Klein-TE-Uncensored-GGUF", "Qwen3-VL-4B-Instruct-Uncensored-Q8_0.gguf", 4280406688),
    F3 + "Qwen3-VL-4B-Instruct-Q8_0.gguf": ("AtomicChat/FLUX-3-Image-Klein-GGUF", "text_encoders/Qwen3-VL-4B-Instruct-Q8_0.gguf", 4280406272),
    QW + "qwen-image-2.1-turbo-Q4_K_S.gguf": ("unsloth/Qwen-Image-2.1-Turbo-GGUF", "qwen-image-2.1-turbo-Q4_K_S.gguf", 3906357056),
    QW + "qwen-image-2.1-turbo-Q6_K.gguf": ("unsloth/Qwen-Image-2.1-Turbo-GGUF", "qwen-image-2.1-turbo-Q6_K.gguf", 6271551296),
    QW + "qwen-image-2.1-turbo-Q8_0.gguf": ("unsloth/Qwen-Image-2.1-Turbo-GGUF", "qwen-image-2.1-turbo-Q8_0.gguf", 7640860480),
    QW + "Qwen3VL-8B-Instruct-Q4_K_M.gguf": ("Qwen/Qwen3-VL-8B-Instruct-GGUF", "Qwen3VL-8B-Instruct-Q4_K_M.gguf", 5027784800),
    QW + "mmproj-Qwen3VL-8B-Instruct-F16.gguf": ("Qwen/Qwen3-VL-8B-Instruct-GGUF", "mmproj-Qwen3VL-8B-Instruct-F16.gguf", 1159029824),
    QW + "qwen_image_2.1_vae_bf16.safetensors": ("Comfy-Org/Qwen-Image-2.1", "vae/qwen_image_2.1_vae_bf16.safetensors", 675509688),
}
ENCODER3 = F3 + ("Qwen3-VL-4B-Instruct-Q8_0.gguf" if os.environ.get("FLUX3_ENCODER") == "standard" else "Qwen3-VL-4B-Instruct-Uncensored-Q8_0.gguf")
MODELS = {
    "klein": {"title": "FLUX.2 klein 4B", "licence": "Apache-2.0", "vae": VAE2, "defaults": {"steps": 4, "cfg": 1.0, "sampler": "euler"},
              "description": "FLUX.2 klein 4B (Apache-2.0). Fast (~1 min), clean, cartoony.",
              "tiers": {8: (K4 + "flux-2-klein-4b-Q6_K.gguf", K4 + "Qwen3-4B-Q4_K_M.gguf", "cpu"),
                        12: (K4 + "flux-2-klein-4b-Q8_0.gguf", K4 + "Qwen3-4B-Q4_K_M.gguf", "gpu")}},
    "klein9b": {"title": "FLUX.2 klein 9B", "licence": "FLUX Non-Commercial", "vae": VAE2, "defaults": {"steps": 4, "cfg": 1.0, "sampler": "euler"},
                "description": "FLUX.2 klein 9B (NON-COMMERCIAL licence). The bigger klein: follows prompts and edits more closely than 4B.",
                "tiers": {8: (K9 + "flux-2-klein-9b-Q3_K_M.gguf", K9 + "Qwen3-8B-Q4_K_M.gguf", "cpu"),
                          12: (K9 + "flux-2-klein-9b-Q6_K.gguf", K9 + "Qwen3-8B-Q4_K_M.gguf", "cpu"),
                          16: (K9 + "flux-2-klein-9b-Q8_0.gguf", K9 + "Qwen3-8B-Q8_0.gguf", "cpu"),
                          24: (K9 + "flux-2-klein-9b-Q8_0.gguf", K9 + "Qwen3-8B-Q8_0.gguf", "gpu")}},
    "flux3": {"title": "FLUX 3 Image Klein", "licence": "FLUX Kommunity (sell pictures if under US$5M revenue)", "vae": VAE2,
              "defaults": {"steps": 16, "cfg": 1.0, "sampler": "euler"},
              "description": "FLUX 3 Image Klein 5.6B (FLUX Kommunity licence: pictures may be sold if you make under US$5M a year). Wants a full description of the finished picture, also when editing.",
              "tiers": {8: (F3 + "flux-3-image-klein-UD-Q4_K_XL.gguf", ENCODER3, "cpu"),
                        12: (F3 + "FLUX-3-Image-Klein-Q8_0.gguf", ENCODER3, "cpu"),
                        16: (F3 + "FLUX-3-Image-Klein-Q8_0.gguf", ENCODER3, "gpu")}},
    "qwen": {"title": "Qwen-Image-2.1 Turbo", "licence": "non-commercial", "vae": QW + "qwen_image_2.1_vae_bf16.safetensors",
             "edit_files": {"--llm_vision": QW + "mmproj-Qwen3VL-8B-Instruct-F16.gguf"}, "defaults": {"steps": 8, "cfg": 1.0, "sampler": "euler"},
             "description": "Qwen-Image-2.1 Turbo (NON-COMMERCIAL licence). Slower (~3.5 min), detailed, painterly, good at text in images.",
             "tiers": {8: (QW + "qwen-image-2.1-turbo-Q4_K_S.gguf", QW + "Qwen3VL-8B-Instruct-Q4_K_M.gguf", "cpu"),
                       12: (QW + "qwen-image-2.1-turbo-Q6_K.gguf", QW + "Qwen3VL-8B-Instruct-Q4_K_M.gguf", "cpu"),
                       16: (QW + "qwen-image-2.1-turbo-Q8_0.gguf", QW + "Qwen3VL-8B-Instruct-Q4_K_M.gguf", "cpu"),
                       24: (QW + "qwen-image-2.1-turbo-Q8_0.gguf", QW + "Qwen3VL-8B-Instruct-Q4_K_M.gguf", "gpu")}},
}
TE_CPU = ["--backend", "te=cpu"]

def detect():
    """(GB, what was found); a card that can't be read counts as 8 GB."""
    sys.path.insert(0, os.path.join(HERE, "..", "app"))
    try:
        import gpuinfo
        g = gpuinfo.GPU(os.environ.get("GPU_SYSFS", "/gpu")); total = g.stats().get("vram_total_gb")
        if total: return float(total), g.name
    except Exception: pass
    return 8.0, "card not detected, assuming 8 GB: set VRAM=<GB> if that's wrong"

def tier_of(gb):
    """The largest card size that fits; cards report a little less than their name says."""
    return max((t for t in TIERS if t <= gb + 0.6), default=TIERS[0])

def pick(name, tier):
    """(diffusion model, text encoder, cpu | gpu) for a card size."""
    t = MODELS[name]["tiers"]; return t[max(k for k in t if k <= tier)]

def usual(tier):
    return [m for m in ("klein", *(["klein9b"] if tier >= 16 else []), "qwen")
            if not os.environ.get({"klein9b": "SKIP_KLEIN9B", "qwen": "SKIP_QWEN"}.get(m, "SKIP_NOTHING"))]

def files_of(name, tier):
    m = MODELS[name]; dit, te, _ = pick(name, tier)
    return [dit, te, m["vae"], *m.get("edit_files", {}).values()]

def need(name, tier):
    """Estimated GiB on the card, and in system RAM for a text encoder that runs on the CPU."""
    dit, te, where = pick(name, tier); size = lambda f: FILES[f][2] / GIB
    return size(dit) + WORK + (size(te) if where == "gpu" else 0), size(te) if where == "cpu" else 0

def plan(names, tier, gb, what):
    print(f"Graphics card: {gb:g} GB ({what}). Using the files for {tier} GB cards.\n")
    print(f"  {'model':9}{'file':42}{'download':>9}{'VRAM':>8}{'RAM':>7}  licence")
    for n in MODELS:
        v, r = need(n, tier); get = sum(FILES[f][2] for f in files_of(n, tier)) / 1e9
        print(f"{'*' if n in names else ' '} {n:9}{os.path.basename(pick(n, tier)[0]):42}{get:6.1f} GB{v:5.1f} GB{r:4.1f} GB  {MODELS[n]['licence']}")
    print("\n  * = will be downloaded.  Add another by name: bash scripts/download-models.sh flux3")
    print("  VRAM and RAM are estimates for one 1024x1024 picture; each picture you edit from needs more.\n")
    print("  Files by card size, with estimated VRAM (- = no better file than the size before):")
    print(f"  {'':9}" + "".join(f"{f'{t} GB':>19}" for t in TIERS))
    for n in MODELS:
        cells = []
        for i, t in enumerate(TIERS):
            q = os.path.basename(pick(n, t)[0]).rsplit(".", 1)[0]
            q = q[q.index("UD-"):] if "UD-" in q else q[q.rindex("Q"):]
            same = i and pick(n, t) == pick(n, TIERS[i - 1])
            cells.append("-" if same else f"{q} {need(n, t)[0]:.1f}")
        print(f"  {n:9}" + "".join(f"{c:>19}" for c in cells))
    if set(names) != {"flux3"}:
        print("\n  3D and texture models are the same files on every card; the studio's GPU profile fits them to it. Measured on 8 GB:")
        print("  Paint turbo peaks at 5 GB, Paint full 6.3 GB, Paint 2.1 6.5 GB. The 12, 16 and 24 GB profiles are untested estimates.")
    big = [n for n in names if FILES[pick(n, tier)[0]][2] > 4 * GIB]
    if big and any(w in what for w in ("AMD", "Radeon")):
        print(f"\n  AMD: {', '.join(big)} is one file over 4 GiB, which some drivers can't load. If it fails, use VRAM=8.")
    print()

def config(names, tier, path):
    """Profiles for models whose files are all here. A profile pointing at files of your own is left alone."""
    models = os.environ.get("MODELS_DIR", "models"); c = json.load(open(path, encoding="utf-8")); t2i = c["t2i"]; before = json.dumps(c)
    inside = lambda f: "/models/" + f
    for n in names:
        gone = [f for f in files_of(n, tier) if not os.path.isfile(os.path.join(models, f))]
        if gone: print(f"config: {n} not set up, missing {', '.join(gone)}"); continue
        m = MODELS[n]; dit, te, where = pick(n, tier)
        files = {"--diffusion-model": inside(dit), "--llm": inside(te), "--vae": inside(m["vae"])}
        p = t2i["profiles"].get(n)
        if p is None:
            p = t2i["profiles"][n] = {"description": m["description"], "files": files, "defaults": m["defaults"],
                                      "args": [*(TE_CPU if where == "cpu" else []), "--attn-type", "off,diffusion=flash"]}
            if m.get("edit_files"): p["edit_files"] = {k: inside(f) for k, f in m["edit_files"].items()}
            if n == "klein9b" and tier >= 16 and "klein" in t2i.get("default_models", []):
                t2i["default_models"] = [n if x == "klein" else x for x in t2i["default_models"]]
            print(f"config: added {n}")
        elif p.get("files") != files:
            if not all(v in map(inside, FILES) for v in p.get("files", {}).values()):
                print(f"config: {n} uses files of your own, left alone"); continue
            args = list(p.get("args", []))
            at = next((i for i in range(len(args) - 1) if args[i:i + 2] == TE_CPU), None)
            if where == "gpu" and at is not None: del args[at:at + 2]
            if where == "cpu" and "--backend" not in args: args = TE_CPU + args
            p["files"], p["args"] = files, args; print(f"config: {n} now uses {os.path.basename(dit)}")
    if json.dumps(c) == before: return
    with open(path + ".tmp", "w", encoding="utf-8") as f: json.dump(c, f, indent=2, ensure_ascii=False); f.write("\n")
    # written over the old file rather than renamed: config.json can be a mount of its own
    with open(path + ".tmp", encoding="utf-8") as f: new = f.read()
    with open(path, "w", encoding="utf-8") as f: f.write(new)
    os.remove(path + ".tmp")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=["plan", "files", "config"]); ap.add_argument("models", nargs="*"); ap.add_argument("--vram", type=float)
    a = ap.parse_args()
    bad = [m for m in a.models if m not in MODELS]
    if bad: sys.exit(f"no image model named {', '.join(bad)} (have: {', '.join(MODELS)})")
    gb, what = (a.vram, "set by you") if a.vram else detect()
    tier = tier_of(gb); names = a.models or usual(tier)
    if a.do == "plan": plan(names, tier, gb, what)
    elif a.do == "files":
        for f in dict.fromkeys(f for n in names for f in files_of(n, tier)): print(*FILES[f][:2], f, sep="\t")
    else: config(names, tier, os.environ.get("CONFIG", os.path.join(HERE, "..", "config", "config.json")))
