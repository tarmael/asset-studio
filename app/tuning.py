"""Every setting that can be tuned, in one place, for both the studio's defaults and a single job.

A profile in config.json holds the studio's default for a setting; a job's `tune` holds that job's own value.
Settings, the Advanced part of the studio's pipeline overlay and GET /api/tuning are all drawn from these lists,
so a new knob is one line here plus the place that uses it.

  tune = {"t2i":        {profile: {steps, cfg, ...}},      image models
          "turnaround": {front, side, back},               the wording added for each view
          "i2m":        {profile: {steps, octree, ...}},   image -> 3D models
          "m2t":        {profile: {steps, size, ...}},     texture methods
          "finish":     {normal_map, roughness, ...},
          "material":   {normal_strength, ...},
          "audio":      {profile: {steps, speed, ...}},
          "gpu":        {shape_resident_gb, ...}}

Fields marked hw, and everything under gpu, are about fitting the machine: a job may set them only when its user is a
System administrator. Only these names and value ranges are accepted, so a job can never pass a file path or a raw
command-line argument.
"""

def F(key, label, type, help="", default=None, env=None, **kw):
    return {"key": key, "label": label, "type": type, "help": help, "default": default} | ({"env": env} if env else {}) | kw

SAMPLERS = ["euler", "euler_a", "heun", "dpm2", "dpm++2s_a", "dpm++2m", "dpm++2mv2", "ipndm", "ipndm_v", "lcm", "ddim_trailing", "tcd"]
SCHEDULERS = ["discrete", "karras", "exponential", "ays", "gits"]
ATLAS = [1024, 2048, 4096]

STEPS = F("steps", "Steps", "int", "More steps: slower, usually cleaner.", min=1, max=100)
CFG = F("cfg", "Prompt strength (CFG)", "float", "Distilled models (klein, Qwen Turbo) are made for 1.", 1.0, min=0, max=30, step=0.1)
SAMPLER = F("sampler", "Sampler", "choice", choices=SAMPLERS)

T2I = [STEPS, CFG, SAMPLER,
       F("scheduler", "Scheduler", "choice", "How noise is spread over the steps.", choices=SCHEDULERS),
       F("negative", "Negative prompt", "text", "What to avoid. Does nothing when prompt strength is 1.")]

def i2m_fields(prof):
    out = [STEPS,
           F("guidance", "Image strength (guidance)", "float", "How closely the shape follows the picture.", 5.0, min=0, max=30, step=0.5),
           F("octree", "Shape detail (octree)", "choice", "Resolution the surface is read out at. Higher: finer detail, slower, more memory.", 256,
             choices=[128, 192, 256, 384, 512])]
    if prof.get("code") == "triposg":
        out.append(F("tokens", "Shape tokens", "choice", "How many pieces the shape is described with. More can keep small parts, such as fingers, apart; slower, more memory.", 2048, choices=[1024, 2048, 3072, 4096]))
    else:
        out += [F("chunks", "Decoder chunk", "int", "Points decoded at once. Lower it if decoding runs out of memory.", 20000, "CHUNKS", min=1000, max=500000, step=1000),
                F("flashvdm", "Fast decoder", "bool", "Only refines near the surface. Off: much slower, occasionally cleaner.", True, "FLASHVDM")]
    out.append(F("seed", "Shape seed", "int", "Blank = always the same one. Another number gives another try at the same picture, when a shape has parts that aren't in it.", min=0, max=2**31 - 1))
    return out

def m2t_fields(prof):
    method, pbr = prof.get("method"), "paintpbr" in prof.get("paint_model", "")
    turbo = "turbo" in prof.get("paint_model", "hunyuan3d-paint-v2-0-turbo")
    out = []
    if method == "views":
        return [STEPS | {"default": 20},
                F("use_refs", "Your pictures go straight on", "choice", "all: every picture. front: only the front one. none: they only show the model what to paint.", "all", choices=["all", "front", "none"]),
                F("metal", "Metal parts", "choice", "model: the model decides what is metal. It can take dark skin for bronze. none: nothing is metal, for people, animals, cloth, wood and stone.", "model", choices=["model", "none"]),
                F("min_free_gb", "Free RAM needed to start (GB)", "float", "Refuses to start below this, instead of being killed half-way. 0 = don't check.", 0, hw=True, min=0, max=4096, step=1),
                F("seed", "Texture seed", "int", "Blank = random. Keep one to repeat a result.", min=0, max=2**31 - 1),
                F("size", "Texture size (px)", "choice", "Width of the texture image.", 2048, choices=ATLAS),
                F("faces", "Most faces while texturing", "int", "Denser meshes are reduced to this before unwrapping.", 40000, min=500, max=500000, step=1000),
                F("uv_padding", "Gap between texture islands (px)", "int", "", 2, "UV_PADDING", min=0, max=32)]
    if method == "hunyuan-paint":
        if pbr or not turbo: out.append(STEPS | {"default": 15 if pbr else 30})
        out += [F("use_refs", "Your pictures replace", "choice", "Which of the model's own views your pictures are baked over.", "all",
                  choices=["all", "front", "none"]),
                F("color_match", "Match colours to your picture", "bool", "Pull what the model painted itself toward your front picture's colours.", True, "PAINT_COLOR_MATCH"),
                F("paint_trust", "Trust in painted gaps", "float", "Weight of the model's own front where your picture has gaps.", 0.35, "PAINT_TRUST", min=0, max=1, step=0.05),
                F("ref_check", "Check side/back pictures", "bool", "Re-fit side and back pictures that disagree with the shape. Can blur; needs your pictures to replace all views.", False, "REF_CHECK")]
        out += [F("offload", "Where it runs", "choice", "model: parts swap between RAM and card. sequential: layer by layer, least VRAM, slowest. none: all on the card, fastest.",
                  "model", hw=True, choices=["model", "sequential", "none"])] if not pbr else []
        out += [F("attn_mb", "Largest attention block (MiB)", "float", "Lower it if this runs out of memory. 0 = fixed slices.", 0, hw=True, min=0, max=1048576, step=32),
                F("min_free_gb", "Free RAM needed to start (GB)", "float", "Refuses to start below this, instead of being killed half-way. 0 = don't check.", 0, hw=True, min=0, max=4096, step=1)]
    elif method == "repaint":
        out += [STEPS, CFG, SAMPLER]
    if method != "project": out.append(F("seed", "Texture seed", "int", "Blank = random. Keep one to repeat a result.", min=0, max=2**31 - 1))
    return out + [
        F("size", "Texture size (px)", "choice", "Width of the texture image.", 2048, choices=ATLAS),
        F("faces", "Most faces while texturing", "int", "Denser meshes are reduced to this before unwrapping.", 40000, min=500, max=500000, step=1000),
        F("bake_exp", "View sharpness", "float", "Higher: each spot comes from its most face-on view (less ghosting, harder seams).", 6.0, "BAKE_EXP", min=0.5, max=20, step=0.5),
        F("harmonise", "Even out colours between views", "bool", "", True, "HARMONISE"),
        F("front_trust", "Front view reach", "float", "How face-on the front must see a spot before other views line up with it.", 0.65, "FRONT_TRUST", min=0, max=1, step=0.05),
        F("front_lo", "Front blend: starts", "float", "Side and back views fade out between these two.", 0.5, "FRONT_LO", min=0, max=0.95, step=0.05),
        F("front_hi", "Front blend: front only", "float", "Must be above the start.", 0.75, "FRONT_HI", min=0.05, max=1, step=0.05),
        F("uv_padding", "Gap between texture islands (px)", "int", "", 2, "UV_PADDING", min=0, max=32)]

FINISH = [F("normal_map", "Bake a normal map", "bool", "Keeps the full shape's detail on the reduced model.", True),
          F("normal_size", "Normal map size (px)", "choice", "0 = same as the texture.", 0, choices=[0, *ATLAS]),
          F("roughness", "Roughness", "float", "0 = mirror, 1 = matte.", 0.8, min=0, max=1, step=0.05),
          F("roughness_variation", "Roughness variation", "float", "How much the colours vary it.", 0.3, min=0, max=1, step=0.05),
          F("least_roughness", "Glossiest allowed", "float", "For texture models that paint their own roughness: never smoother than this. 0 = as they painted it.", 0.35, min=0, max=1, step=0.05)]

TURNAROUND = [F(v, f"{v.capitalize()} view wording", "text", h) for v, h in (
    ("front", "Added to your prompt."), ("side", "{notes}: the parts of your prompt about the back or sides. {prompt}: all of it, which often makes the model draw the front again."), ("back", "The same."))]

MATERIAL = [F("normal_strength", "Normal map strength", "float", "How deep the surface looks.", 4.0, min=0.1, max=50, step=0.5),
            F("roughness", "Roughness", "float", "0 = mirror, 1 = matte.", 0.8, min=0, max=1, step=0.05),
            F("prompt_suffix", "Added to every prompt", "text", "What makes it tile and keeps shadows out.")]

def audio_fields(prof):
    e = prof.get("engine")
    if e in ("ace-step", "stable-audio"): return [STEPS]
    if e == "kokoro": return [F("speed", "Speaking speed", "float", "1 = normal.", 1.0, min=0.3, max=3, step=0.05)]
    if e == "chatterbox": return [
        F("exaggeration", "Emotion", "float", "Higher: more dramatic, and faster.", 0.5, min=0, max=2, step=0.05),
        F("cfg_weight", "Pacing (CFG weight)", "float", "Lower: slower, more deliberate speech.", 0.5, min=0, max=1, step=0.05),
        F("temperature", "Variation (temperature)", "float", "Higher: less predictable delivery.", 0.8, min=0.05, max=5, step=0.05)]
    return []

# Hardware: how the work fits on the card. `stage` groups them on the Hardware page.
GPU = [
    F("shape_resident_gb", "Shape model kept on the card (GB)", "float", "The rest is streamed in at every step. 64 = all of it. More: faster, more VRAM.", stage="Image → 3D", min=0, max=1024, step=0.5),
    F("attn_chunk", "Attention rows at once", "int", "More: faster, more VRAM.", stage="Image → 3D and Texture", min=1, max=1048576, step=256),
    F("texture_size", "Texture size (px)", "int", "Used unless a texture method sets its own.", stage="Texture", min=256, max=16384, step=1024),
    F("upscale_tile", "Upscaler tile (px)", "int", "Smaller tiles use less VRAM.", stage="Texture", min=32, max=8192, step=64),
    F("paint20_offload", "Paint 2.0: where it runs", "choice", "model: parts swap between RAM and card. sequential: layer by layer, least VRAM, slowest. none: all on the card, fastest.", stage="Texture", choices=["model", "sequential", "none"]),
    F("paint21_view_size", "Paint 2.1: view size (px)", "choice", "768 is sharper but ran out of memory on 8 GB.", stage="Texture", choices=[512, 768]),
    F("paint21_attn_mb", "Paint 2.1: largest attention block (MiB)", "float", "Lower it if Paint 2.1 runs out of memory. 0 = fixed slices.", stage="Texture", min=0, max=1048576, step=32),
    F("paint21_text_encoder", "Paint 2.1: text encoder on", "choice", stage="Texture", choices=["cpu", "gpu"]),
    F("paint21_image_encoder", "Paint 2.1: image encoder on", "choice", stage="Texture", choices=["cpu", "gpu"]),
]
JOB_GPU = [f for f in GPU if f["key"] not in ("texture_size", "paint20_offload", "paint21_attn_mb")]   # a texture method has its own

PROFILES = {"t2i": lambda prof: T2I, "i2m": i2m_fields, "m2t": m2t_fields, "audio": audio_fields}   # sections with named profiles
SINGLE = {"turnaround": TURNAROUND, "finish": FINISH, "material": MATERIAL, "gpu": JOB_GPU}
IN_DEFAULTS = ("t2i", "audio")                 # these profiles keep their settings under "defaults"


def with_defaults(fields, *sources):
    """The fields with the value a job would use today: the first source that has one."""
    return [{k: v for k, v in f.items() if k != "env"} |
            {"default": next((s[f["key"]] for s in sources if s.get(f["key"]) not in (None, "")), f["default"])} for f in fields]

def _value(f, v, where):
    bad = lambda what: ValueError(f"{where}: {f['label']} must be {what}")
    if f["type"] == "bool":
        if not isinstance(v, bool): raise bad("on or off")
        return v
    if f["type"] == "text":
        if not isinstance(v, str) or len(v) > 2000: raise bad("text, at most 2000 characters")
        return " ".join(v.split())
    if f["type"] == "choice":
        hit = next((c for c in f["choices"] if str(c) == str(v)), None)
        if hit is None: raise bad("one of " + ", ".join(map(str, f["choices"])))
        return hit
    try: n = float(v) if not isinstance(v, bool) else None
    except (TypeError, ValueError): n = None
    if n is None or not f["min"] <= n <= f["max"]: raise bad(f"a number from {f['min']} to {f['max']}")
    if f["type"] == "float": return n
    if n != int(n): raise bad("a whole number")
    return int(n)

def _group(fields, values, where):
    if not isinstance(values, dict): raise ValueError(f"tune.{where} must be an object")
    known = {f["key"]: f for f in fields}
    bad = [k for k in values if k not in known]
    if bad: raise ValueError(f"{where}: unknown setting {', '.join(map(str, bad))} (known: {', '.join(known)})")
    return {k: _value(known[k], v, where) for k, v in values.items() if v not in (None, "")}

NOT_HW = "memory settings need the System administrator role"

def _blend(p, name):
    lo, hi = p.get("front_lo") or 0.5, p.get("front_hi") or 0.75
    if lo >= hi: raise ValueError(f"{name}: the front blend must start below where it ends ({lo:g} and {hi:g})")

def check_profile(sec, name, prof):
    """Problems with the tunable numbers and switches in a config.json profile (other keys are checked elsewhere)."""
    values, errs = (prof.get("defaults") or {}) if sec in IN_DEFAULTS else prof, []
    for f in PROFILES[sec](prof):
        v = values.get(f["key"])
        if v in (None, "") or f["type"] not in ("int", "float", "bool") or (f["key"] == "steps" and v == 0): continue
        try: _value(f, v, f"{sec}.{name}")
        except ValueError as e: errs.append(str(e))
    if sec == "m2t" and not errs:
        try: _blend(prof, f"m2t.{name}")
        except ValueError as e: errs.append(str(e))
    return errs

def clean(tune, cfg, may_hw=False):
    """A job's tune, checked; empty values and groups dropped. ValueError names what's wrong."""
    if not tune: return {}
    if not isinstance(tune, dict): raise ValueError("tune must be an object")
    out = {}
    for sec, values in tune.items():
        if sec in PROFILES:
            if not isinstance(values, dict): raise ValueError(f"tune.{sec} must be an object")
            got = {}
            for name, v in values.items():
                prof = ((cfg.get(sec) or {}).get("profiles") or {}).get(name)
                if prof is None: raise ValueError(f"tune.{sec}: no profile named {name}")
                fields = PROFILES[sec](prof); got[name] = _group(fields, v, name)
                if not may_hw and any(f.get("hw") and f["key"] in got[name] for f in fields): raise PermissionError(NOT_HW)
                if sec == "m2t": _blend({**prof, **got[name]}, name)
            out[sec] = {k: v for k, v in got.items() if v}
        elif sec in SINGLE:
            out[sec] = _group(SINGLE[sec], values, sec)
            if sec == "gpu" and out[sec] and not may_hw: raise PermissionError(NOT_HW)
        else: raise ValueError(f"tune: unknown section {sec}")
    return {k: v for k, v in out.items() if v}

def env(fields, values):
    """The settings that reach the model process as environment variables."""
    return {f["env"]: str(int(values[f["key"]]) if f["type"] == "bool" else values[f["key"]])
            for f in fields if f.get("env") and values.get(f["key"]) not in (None, "")}
