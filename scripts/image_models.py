#!/usr/bin/env python3
"""Which image model files suit which graphics card, and their profiles in config.json. Used by get_models.py.

VRAM figures are estimates: the size of what sits on the card, plus WORK GiB to draw one 1024 x 1024 picture.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
GIB, WORK = 2**30, 2.0
TIERS = (8, 12, 16, 24)

# The models and their files are in models.json. Each tier names its diffusion model, its text encoder and where that runs.
with open(os.path.join(HERE, "models.json"), encoding="utf-8") as _f: MANIFEST = json.load(_f)
FILES = {d: (f["repo"], f["file"], f.get("size", 0)) for d, f in MANIFEST["files"].items()}
MODELS = {n: {**m, "tiers": {int(t): tuple(v) for t, v in m["tiers"].items()}} for n, m in MANIFEST["models"].items() if "tiers" in m}
if os.environ.get("FLUX3_ENCODER") == "standard":
    MODELS["flux3"]["tiers"] = {t: (dit, MODELS["flux3"]["encoder_standard"], where) for t, (dit, _, where) in MODELS["flux3"]["tiers"].items()}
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

def label(name, dit):
    """What a size is called: Q4_K_M, Q8_0..."""
    return next((k for k, f in MODELS[name].get("sizes", {}).items() if f == dit), os.path.basename(dit))

def choose(name, gb, size=None):
    """(diffusion model, text encoder, cpu | gpu) for a card of gb, in the size asked for or else the one that suits the card.
    With another size the text encoder goes on the card only if that leaves 1 GiB over."""
    best = pick(name, tier_of(gb))
    if not size or MODELS[name]["sizes"][size] == best[0]: return best
    dit, te = MODELS[name]["sizes"][size], best[1]
    return dit, te, "gpu" if (FILES[dit][2] + FILES[te][2]) / GIB + WORK + 1 <= gb else "cpu"

def usual(tier):
    return [n for n, m in MODELS.items() if not m.get("optional") and tier >= m.get("from_gb", 0) and not os.environ.get(m.get("skip", "-"))]

def files_of(name, gb, size=None):
    m = MODELS[name]; dit, te, _ = choose(name, gb, size)
    return [dit, te, m["vae"], *m.get("edit_files", {}).values()]

def need(name, gb, size=None):
    """Estimated GiB on the card, and in system RAM for a text encoder that runs on the CPU."""
    dit, te, where = choose(name, gb, size); g = lambda f: FILES[f][2] / GIB
    return g(dit) + WORK + (g(te) if where == "gpu" else 0), g(te) if where == "cpu" else 0

def plan(names, tier, gb, what):
    print(f"Graphics card: {gb:g} GB ({what}). Using the files for {tier} GB cards.\n")
    print(f"  {'model':9}{'file':42}{'download':>9}{'VRAM':>8}{'RAM':>7}  licence")
    for n in MODELS:
        v, r = need(n, tier); get = sum(FILES[f][2] for f in files_of(n, tier)) / 1e9
        print(f"{'*' if n in names else ' '} {n:9}{os.path.basename(pick(n, tier)[0]):42}{get:6.1f} GB{v:5.1f} GB{r:4.1f} GB  {MODELS[n]['licence']['name']}")
    print("\n  * = will be downloaded.  Add another by name: bash scripts/download-models.sh flux3")
    print("  VRAM and RAM are estimates for one 1024x1024 picture; each picture you edit from needs more.\n")
    print("  Files by card size, with estimated VRAM (- = no better file than the size before):")
    print(f"  {'':9}" + "".join(f"{f'{t} GB':>19}" for t in TIERS))
    for n in MODELS:
        cells = []
        for i, t in enumerate(TIERS):
            q = label(n, pick(n, t)[0])
            same = i and pick(n, t) == pick(n, TIERS[i - 1])
            cells.append("-" if same else f"{q} {need(n, t)[0]:.1f}")
        print(f"  {n:9}" + "".join(f"{c:>19}" for c in cells))
    print("\n  Every size there is (pick one yourself with --size, for example: bash scripts/download-models.sh klein --size Q4_K_M):")
    for n in MODELS: print(f"  {n:9} " + ", ".join(MODELS[n]["sizes"]))
    if names != ["flux3"]:
        print("\n  3D and texture models are the same files on every card; the studio's GPU profile fits them to it. Measured on 8 GB:")
        print("  Paint turbo peaks at 5 GB, Paint full 6.3 GB, Paint 2.1 6.5 GB. The 12, 16 and 24 GB profiles are untested estimates.")
    big = [n for n in names if FILES[pick(n, tier)[0]][2] > 4 * GIB]
    if big and any(w in what for w in ("AMD", "Radeon")):
        print(f"\n  AMD: {', '.join(big)} is one file over 4 GiB, which some drivers can't load. If it fails, use VRAM=8.")
    print()

def set_up(c, n, gb, size=None, root="models"):
    """Put a downloaded model into a config (changed in place): its files and what suits a card of gb. Settings people changed
    themselves (steps, sampler...) stay, and so does a profile pointing at files of their own. Returns what was done, or None."""
    inside = lambda f: "/models/" + f; m = MANIFEST["models"][n]
    if "tiers" not in m:                                     # other models: only add the profiles that aren't there
        new = [(sec, name, p) for sec, ps in m.get("profiles", {}).items() for name, p in ps.items() if name not in c.setdefault(sec, {}).setdefault("profiles", {})]
        for sec, name, p in new: c[sec]["profiles"][name] = json.loads(json.dumps(p))
        return "added " + ", ".join(name for _, name, _ in new) if new else None
    m = MODELS[n]
    gone = [f for f in files_of(n, gb, size) if not os.path.isfile(os.path.join(root, f))]
    if gone: return f"{n} not set up, missing {', '.join(gone)}"
    dit, te, where = choose(n, gb, size); t2i = c["t2i"]
    files = {"--diffusion-model": inside(dit), "--llm": inside(te), "--vae": inside(m["vae"])}
    p = t2i["profiles"].get(n)
    if p is None:
        p = t2i["profiles"][n] = {"description": m["description"], "files": files, "defaults": dict(m["defaults"]),
                                  "args": [*(TE_CPU if where == "cpu" else []), "--attn-type", "off,diffusion=flash"]}
        if m.get("edit_files"): p["edit_files"] = {k: inside(f) for k, f in m["edit_files"].items()}
        return f"added {n}"
    args = list(p.get("args", [])); at = next((i for i in range(len(args) - 1) if args[i:i + 2] == TE_CPU), None)
    if p.get("files") == files: return None
    if not all(v in map(inside, FILES) for v in p.get("files", {}).values()): return f"{n} uses files of your own, left alone"
    if where == "gpu" and at is not None: del args[at:at + 2]
    if where == "cpu" and "--backend" not in args: args = TE_CPU + args
    p["files"], p["args"] = files, args
    return f"{n} now uses {os.path.basename(dit)}"

def config(names, gb, path, size=None):
    """set_up() for models that were just downloaded, in the config.json at path."""
    c = json.load(open(path, encoding="utf-8")); t2i = c["t2i"]; before = json.dumps(c)
    for n in names:
        done = set_up(c, n, gb, size, os.environ.get("MODELS_DIR", "models"))
        if done: print("config: " + done)
        if done == "added klein9b" and tier_of(gb) >= 16 and "klein" in t2i.get("default_models", []):
            t2i["default_models"] = [n if x == "klein" else x for x in t2i["default_models"]]
    if json.dumps(c) == before: return
    with open(path + ".tmp", "w", encoding="utf-8") as f: json.dump(c, f, indent=2, ensure_ascii=False); f.write("\n")
    # written over the old file rather than renamed: config.json can be a mount of its own
    with open(path + ".tmp", encoding="utf-8") as f: new = f.read()
    with open(path, "w", encoding="utf-8") as f: f.write(new)
    os.remove(path + ".tmp")
