"""What scripts/models.json says about the models in config.json: are their files here, and may you sell what they make.

A profile is matched to a model by the files or folder it points to, not by its name, so a copied or renamed profile
keeps its licence. Models the list doesn't know (your own files) are only checked for being there.
"""
import json, os, time

HERE = os.path.dirname(os.path.abspath(__file__))
GET = "models.bat get" if os.name == "nt" else "bash scripts/download-models.sh"     # how to get a model without the page
ROOT = os.environ.get("MODELS_ROOT", "/models")
# every texture method in app/texture3d.py (all but the method "views", app/paint6.py) renders and bakes with Hunyuan3D's own code, so its licence counts whatever drew the picture
RENDERER = {"name": "Tencent Hunyuan Community (renderer code)", "sell": "limited", "not_in": ["the EU", "the UK", "South Korea"],
            "note": "The colours were put on with Hunyuan3D's code. Free under 1M monthly users. Not in the EU, UK or South Korea."}
UNKNOWN = {"name": "unknown", "sell": "unknown", "note": "Not in the studio's list of models: check its licence yourself."}
_seen = {}                      # model or path -> (when, what is missing); the page asks every few seconds

def _load():
    try:
        with open(os.path.join(HERE, "..", "scripts", "models.json"), encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return {"models": {}, "files": {}}
LIST = _load()
MODELS, FILES = LIST["models"], LIST["files"]

def _files(m, only=None):
    """Every file a model can have; `only`: those of the card size whose diffusion model this is."""
    if "tiers" not in m: return m["files"]
    t = [x for x in m["tiers"].values() if not only or x[0] == only]
    return list(dict.fromkeys([f for x in t for f in x[:2]] + ([] if only else list(m.get("sizes", {}).values()))))

def inside(path):
    """A path under the models folder, relative to it; None for any other."""
    return path[len("/models/"):] if isinstance(path, str) and path.startswith("/models/") else None

def folder(sec, prof):
    """The model folder a profile uses, relative to the models folder (None: it has none, or loads from the internet)."""
    if sec == "audio": return inside(prof.get("model"))
    if sec == "m2t" and prof.get("method") == "views": return inside(prof.get("model") or "/models/Kandinsky3D-tex")
    if sec == "i2m":
        m = prof.get("model", "")
        if m.startswith("/") or os.path.isabs(m): return inside(m)
        return m if prof.get("code") == "triposg" else "Hunyuan/" + m + ("/" + s if (s := (prof.get("load_args") or {}).get("subfolder")) else "")
    if sec == "m2t" and prof.get("method") == "hunyuan-paint":
        p = prof.get("paint_model", "hunyuan3d-paint-v2-0-turbo")
        return ("Hunyuan/Hunyuan3D-2.1/" if "paintpbr" in p else "Hunyuan/tencent/Hunyuan3D-2/") + p

def model_of(sec, name, cfg):
    """The name in models.json of the model behind a profile, or None."""
    prof = ((cfg.get(sec) or {}).get("profiles") or {}).get(name) or {}
    if sec == "m2t" and prof.get("method") == "repaint": return model_of("t2i", prof.get("t2i", name), cfg)
    if sec == "t2i":
        dit = inside((prof.get("files") or {}).get("--diffusion-model"))
        return next((n for n, m in MODELS.items() if dit in m.get("sizes", {}).values() or any(t[0] == dit for t in m.get("tiers", {}).values())), None)
    d = folder(sec, prof)
    return next((n for n, m in MODELS.items() if m["kind"] == sec and "files" in m and any(f.startswith(d + "/") for f in m["files"])), None) if d else None

def licence(sec, name, cfg):
    prof = ((cfg.get(sec) or {}).get("profiles") or {}).get(name)
    if prof and prof.get("licence"): return UNKNOWN | prof["licence"] if isinstance(prof["licence"], dict) else UNKNOWN | {"name": str(prof["licence"])}
    if sec == "m2t" and prof and prof.get("method") == "project": return RENDERER
    m = model_of(sec, name, cfg)
    lic = MODELS[m]["licence"] if m else UNKNOWN
    return RENDERER if sec == "m2t" and lic["sell"] == "yes" and prof.get("method") != "views" else lic          # klein's repaint is baked with the same code

def _gone(rel):
    """True if a file isn't there, or is a cut-off download."""
    p = os.path.join(ROOT, rel)
    try: n = os.path.getsize(p)
    except OSError: return True
    want = FILES.get(rel, {}).get("size", 0)
    return n == 0 or want > 2**20 and n != want

def here(m):
    """Are all files of this model (its name in models.json) here? Like `missing`, it doesn't check without a models folder."""
    return not os.path.isdir(ROOT) or not any(_gone(f) for f in MODELS[m]["files"])

def missing(sec, name, cfg):
    """The files a profile needs that aren't here. Without a models folder at all (tests, a dry run) nothing is checked."""
    if not os.path.isdir(ROOT): return []
    prof = ((cfg.get(sec) or {}).get("profiles") or {}).get(name)
    if not prof: return []
    if sec == "m2t" and prof.get("method") == "repaint": return missing("t2i", prof.get("t2i", name), cfg)
    if sec == "t2i": need = [r for f in {**(prof.get("files") or {}), **(prof.get("edit_files") or {})}.values() if (r := inside(f))]
    else:
        m, d = model_of(sec, name, cfg), folder(sec, prof)
        if m: need = MODELS[m]["files"]
        elif d and sec != "i2m": need = [d]                   # (an unknown 3D model can be a Hugging Face name)
        else: return []
    key = tuple(need); hit = _seen.get(key)
    if not hit or time.time() - hit[0] > 10:
        hit = _seen[key] = (time.time(), [r for r in need if (_gone(r) if not os.path.isdir(os.path.join(ROOT, r)) else False)])
    return hit[1]

def status(cfg):
    """The models in the list, for Settings -> Models: what is here, what is not, and how to get it."""
    out = []
    used = {}
    for sec in ("t2i", "i2m", "m2t", "audio"):
        for n in (cfg.get(sec) or {}).get("profiles") or {}:
            if m := model_of(sec, n, cfg): used.setdefault(m, []).append((sec, n))
    every = {n: {*_files(m), *([m["vae"], *m.get("edit_files", {}).values()] if "tiers" in m else [])} for n, m in MODELS.items()}
    for n, m in MODELS.items():
        if "tiers" in m:
            te = dict.fromkeys(t[1] for t in m["tiers"].values()); rest = [m["vae"], *m.get("edit_files", {}).values()]
            sets = [t[:2] for t in m["tiers"].values()] + [(d, e) for d in m.get("sizes", {}).values() for e in te]
            best = min(sets, key=lambda s: sum(_gone(f) for f in s)); need = [*best, *rest]
        else: need = m["files"]
        gone = [f for f in need if _gone(f)]; own = [f for f in need if not any(f in fs for k, fs in every.items() if k != n)]   # (a shared file says nothing)
        out.append({"name": n, "title": m["title"], "kind": m["kind"], "licence": m["licence"], "size": sum(FILES[f].get("size", 0) for f in need),
                    "state": "here" if not gone else "not here" if all(f in gone and not os.path.exists(os.path.join(ROOT, f)) for f in own or need) else "incomplete", "missing": gone[:5],
                    "profiles": [f"{s}.{p}" for s, p in used.get(n, [])], "command": f"{GET} {n}"})
    return out
