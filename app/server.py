"""Asset Studio: one GPU queue for text-to-image (stable-diffusion.cpp) and image-to-3D (Hunyuan3D).

Jobs come from the web UI or from the inbox folders and run one at a time, top of the
queue first. The queue is saved to /data/queue.json, so it survives restarts.
"""
import functools, hashlib, hmac, io, json, os, random, re, secrets, shutil, signal, subprocess, sys, threading, time, urllib.parse, uuid
from datetime import datetime
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.requests import Request
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageChops, ImageOps
from PIL.PngImagePlugin import PngInfo
from pydantic import BaseModel, Field

HERE = os.path.dirname(os.path.abspath(__file__))     # this folder: the studio's code, wherever it is mounted
here = lambda *p: os.path.join(HERE, *p)

DATA = os.environ.get("DATA", "/data")                 # queue + caches (asset-studio/system)
ROOT = os.environ.get("STUDIO", "/studio")             # asset-studio/: config/, inbox/, library/, boards/, jobs/
CONFIG = os.environ.get("CONFIG", os.path.join(ROOT, "config", "config.json"))
CONFIG_DIR = os.path.dirname(CONFIG)
OLD_T2I_CFG = os.path.join(CONFIG_DIR, "profiles.json")
# On disk every kind of work has one name: inbox/<kind>/ is watched for files, jobs/<kind>/<state>/<job>/ holds a job's
# working files, and finished files go to library/<project>/<folder>/ (library.py)
STAGE = {"t2i": "images", "3d": "models", "3dmv": "models", "texture": "textures", "material": "materials", "audio": "audio", "rip": "rips", "rig": "rigs", "import": "uploads", "remesh": "topology", "export": "packs", "update": "updates"}
SUBS = ("processing", "done", "failed")
def sdir(kind, sub): return os.path.join(ROOT, "jobs", STAGE[kind], sub)
def inbox(kind): return os.path.join(ROOT, "inbox", STAGE[kind])
T2I_IN, HY_IN, TEX_IN = inbox("t2i"), inbox("3d"), inbox("texture")
GPU = os.environ.get("GPU_SYSFS", "/gpu")
SETTLE = int(os.environ.get("SETTLE_SECONDS", "30"))   # a view set must be untouched this long
POLL = int(os.environ.get("POLL", "10"))
VIEWS = ("front", "back", "left", "right")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
T2I_KEYS = {"style", "turnaround", "material", "to3d", "shape3d", "texture", "texture_notes", "steps3d", "faces3d", "height3d", "models", "count", "seed", "size", "width", "height", "steps", "cfg", "sampler", "scheduler", "negative"}

lock = threading.RLock()
wake = threading.Event()
state = {"jobs": [], "fan": {"percent": int(os.environ.get("FAN_PERCENT", "85")), "auto_when_idle": True},
         "folders": [],          # projects and folders (library.py)
         "folder_texture": []}   # texture methods applied to 3D jobs that come from the inbox
current = {"proc": None, "job": None}
threads = {}                             # worker and watcher, for /api/health

def now(): return datetime.now().isoformat(timespec="seconds")
def log(msg): print(f"{datetime.now():%F %T} {msg}", flush=True)

# ---------------------------------------------------------------- run journal
# Every project folder gets job.log: what was queued and by whom, every file copied or moved in or out
# (from where, to where, why), each stage, each model run (with a pointer to its own log) and the result.
# Each model run's own .log starts with what it was handed (arguments, input files, environment) and ends
# with its exit code and the files it made.
JOURNAL = "job.log"
BAR = "=" * 4

def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB": return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024

def file_line(path):
    try:
        st = os.stat(path)
        return f"{path}  ({human(st.st_size)}, modified {datetime.fromtimestamp(st.st_mtime):%F %T})"
    except OSError:
        return f"{path}  (missing)"

def heading(title): return f"\n{BAR} {title} {BAR}  {datetime.now():%F %T}\n"

def journal(d, title, lines=()):
    """Append a headed section to <d>/job.log. Never raises: logging mustn't break a job."""
    if not d or not os.path.isdir(d): return
    try:
        with open(os.path.join(d, JOURNAL), "a", encoding="utf-8") as f:
            f.write(heading(title))
            for l in ([lines] if isinstance(lines, str) else lines): f.write(f"  {l}\n")
    except OSError as e:
        log(f"couldn't write {d}/{JOURNAL}: {e}")

def transfer(src, dst, op="copy", why="", d=None):
    """Copy or move a file (or a folder, for move) and record it under FILE TRANSFER in the project's job.log
    (`d`, or the folder it lands in). Returns the destination path, like shutil.copy/move."""
    if op != "move" and os.path.isdir(dst): dst = os.path.join(dst, os.path.basename(src))
    before = file_line(src) if os.path.isfile(src) else f"{src}  (folder)"
    out = {"copy": shutil.copy, "copy2": shutil.copy2, "move": shutil.move}[op](src, dst)
    target = d or (out if os.path.isdir(out) else os.path.dirname(out))
    journal(target, "FILE TRANSFER", [f"what:  {why or op}", f"how:   {op}" + (f" by {auth.current.get()}" if auth.current.get() else ""),
                                      f"from:  {before}", f"to:    {file_line(out) if os.path.isfile(out) else out + '  (folder)'}"])
    return out

trouble = {}                             # what is wrong right now, in words: shown on the page and by /api/health

def save():
    """Write the queue. A full or broken disk must not stop the studio: it goes on from memory, and the watcher
    tries again until it works."""
    with lock:
        for j in state["jobs"]:                 # when each file was made: results are saved the moment they are there
            if j["status"] == "running":
                for o in j["outputs"]: o.setdefault("made", now())
        tmp = os.path.join(DATA, "queue.json.tmp")
        try:
            with open(tmp, "w") as f: json.dump(state, f, indent=1)
            os.replace(tmp, os.path.join(DATA, "queue.json"))
        except OSError as e:
            if "save" not in trouble: log(f"the queue can't be saved: {e}")
            trouble["save"] = f"the queue can't be saved ({e.strerror or e}): a restart now would lose recent changes"
            try: os.remove(tmp)
            except OSError: pass
            return False
        if trouble.pop("save", None): log("the queue is saved again")
        return True

def load():
    p = os.path.join(DATA, "queue.json")
    if os.path.exists(p):
        state.update(json.load(open(p)))
    for j in state["jobs"]:           # anything cut off by a restart goes back in the queue
        if j["status"] == "running":
            # a job that takes the whole studio down each time must not run for ever
            j["interrupted"] = j.get("interrupted", 0) + 1; most = max(3, max_attempts() + 1)
            j["status"], j["stage"] = "queued", None
            if j["interrupted"] >= most:
                try: finish_project(j, "failed", why := f"the studio stopped {j['interrupted']} times while this job was running")
                except Exception as e: log(f"couldn't file away '{j['name']}': {e}")
                j.update(status="failed", error=why, finished=now())

def new_project(kind, base):
    """Reserve a project name for this stage and create <stage>/processing/<name>/."""
    with lock:
        name = unique_name(safe_name(base), kind)
        d = os.path.join(sdir(kind, "processing"), name); os.makedirs(d)
    return name, d

def add_job(kind, name, params, inputs=None, source="ui", front=False, after=None, parent=None, folder=None, place=""):
    """`folder` is the job's own processing folder (made by new_project); inputs should already be in it.
    `place` is the library folder its results go to (None = Unsorted; not given = the same as the parent job's)."""
    if folder is None: name, folder = new_project(kind, name)
    j = {"id": uuid.uuid4().hex[:10], "kind": kind, "name": name, "params": params, "inputs": inputs or {},
         "status": "queued", "source": source, "created": now(), "outputs": [], "stage": None, "error": None,
         "log": [], "dir": folder}
    if parent: j["parent"] = parent
    with lock:
        if place == "": place = next((x.get("folder") for x in state["jobs"] if x["id"] in (parent, after)), None)
        if place: j["folder"] = place
        owner = auth.current.get()
        if not owner:   # follow-up jobs made by the worker belong to whoever queued the first one
            src = next((x for x in state["jobs"] if x["id"] in (parent, after)), None)
            owner = src and src.get("user")
        if owner: j["user"] = owner
        if after:   # keep a pipeline's follow-up jobs together, after the job (and its earlier follow-ups)
            idx = next((i for i, x in enumerate(state["jobs"]) if x["id"] == after), None)
            if idx is None:
                state["jobs"].append(j)
            else:
                idx += 1
                while idx < len(state["jobs"]) and state["jobs"][idx].get("source") == source: idx += 1
                state["jobs"].insert(idx, j)
        elif front:
            state["jobs"].insert(0, j)
        else:
            state["jobs"].append(j)
        save()
    wake.set()
    log(f"queued {kind} '{name}' from {source}")
    journal(folder, "JOB QUEUED", [f"id:      {j['id']}", f"kind:    {kind}", f"name:    {name}",
            f"by:      {j.get('user') or '(no user: ' + source + ')'}", f"source:  {source}",
            f"parent:  {parent or after or '-'}", f"folder:  {folder}", "params:"] +
            ["  " + l for l in json.dumps(params, indent=2, default=str).splitlines()] +
            ["inputs:"] + ([f"  {k}: {file_line(v)}" for k, v in (inputs or {}).items()] or ["  (none)"]))
    return j

def safe_name(s, fallback="job"):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-._")[:60]
    return s or fallback

def unique_name(base, kind, ext=""):
    """A job name not used yet for this kind of work (processing, done, failed or the queue)."""
    taken = set()
    for sub in ("processing", "done", "failed"):
        d = sdir(kind, sub)
        if os.path.isdir(d): taken.update(os.listdir(d))
    taken.update(j["name"] for j in state["jobs"] if STAGE.get(j["kind"]) == STAGE[kind])
    n, i = base, 2
    while n in taken:
        n, i = f"{base}-{i}", i + 1
    return n

# ---------------------------------------------------------------- gpu / fan
import catalog, plat, tuning, updater
from gpuinfo import GPU as _GPU, host_stats
gpu = _GPU(GPU)
_fan_last = ["unset"]
def fan_set(percent=None):
    """percent None = hand the fan back to the card's automatic curve. No-op where the fan can't be set."""
    if not gpu.fan_controllable or not state["fan"].get("control", True) or _fan_last[0] == percent: return
    _fan_last[0] = percent
    err = gpu.set_fan(percent)
    if err: log(f"fan control failed: {err}")

def gpu_stats():
    return gpu.stats()

# ---------------------------------------------------------------- t2i
# config.json has one section per stage, each with named profiles; it is re-read for every job,
# so a new model is a new profile (no restart). See the _help keys in the file.
DEFAULT_I2M = {
    "_help": "Image -> 3D model profiles. input: single (one image) or views (front/back[/left/right]). code: hy3dshape (Hunyuan3D-2.1 code), hy3dgen (2.0/2mv code) or triposg. model: folder under /models/Hunyuan (TripoSG: under /models), or a HF repo id. rotate: turn the result to front +Z, up +Y, e.g. 'y:90'. load_args: passed to from_pretrained. steps/guidance/octree: defaults a job can override.",
    "default_single": ["hy21"],
    "default_views": ["hy2mv-turbo"],
    "profiles": {
        "hy21": {"description": "Hunyuan3D-2.1, one image. ~8 min at 10 steps, ~25 min at 30.", "input": "single",
                 "code": "hy3dshape", "model": "Hunyuan3D-2.1", "load_args": {}, "steps": 30, "guidance": 5.0, "octree": 256},
        "hy2mv-turbo": {"description": "Hunyuan3D-2mv turbo, view set (front+back, optional left/right). ~7 min.", "input": "views",
                        "code": "hy3dgen", "model": "tencent/Hunyuan3D-2mv",
                        "load_args": {"subfolder": "hunyuan3d-dit-v2-mv-turbo", "variant": "fp16", "use_safetensors": True},
                        "steps": 10, "guidance": 5.0, "octree": 256},
        "triposg": {"description": "TripoSG (MIT licence: assets can be sold anywhere), one image. ~25 min on an 8 GB card; octree 256 and 30 steps: ~9 min, coarser.", "input": "single",
                    "code": "triposg", "model": "TripoSG", "steps": 50, "guidance": 7.0, "octree": 512, "rotate": ""}}}
DEFAULT_M2T = {
    "_help": "Model -> texture profiles. method: project (paste your references on), views (Kandinsky3D-tex paints six views and the studio's own code puts them on, nothing of Hunyuan3D's; use_refs = all | front | none), hunyuan-paint (paint_model = a Paint subfolder of tencent/Hunyuan3D-2; offload = model | sequential | none: how much stays in system RAM between steps; min_free_gb = refuse to start below this much free RAM; steps = diffusion steps for the full Paint model, default 30, turbo always runs 10, Paint 2.1 default 15; attn_mb = largest attention block in MiB, smaller slices to fit VRAM, 0 = fixed slices; offload and attn_mb come from the GPU profile (gpu section) unless set here; paint_model hunyuan3d-paintpbr-v2-1 = Paint 2.1, colour plus a metal/roughness map; use_refs = all | front | none: which of your pictures replace the model's own views in the bake, default all), repaint (an image model from the t2i section repaints renders; t2i = that profile's name).",
    "default_folder": [],
    "profiles": {
        "project": {"description": "Paints your reference image(s) straight on. ~1 min. Best with a view set.", "method": "project"},
        "hunyuan": {"description": "Hunyuan3D-2.0 Paint turbo. ~3 min. Uses your back/side images with a view set; otherwise invents them (plain).",
                    "method": "hunyuan-paint", "paint_model": "hunyuan3d-paint-v2-0-turbo", "min_free_gb": 8},
        "hunyuan-full": {"description": "Hunyuan3D-2.0 Paint, full (non-turbo) model: more steps, more detail on unseen sides. Slower.",
                         "method": "hunyuan-paint", "paint_model": "hunyuan3d-paint-v2-0", "min_free_gb": 14, "steps": 30},
        "hunyuan21": {"description": "Hunyuan3D-2.1 Paint, PBR (colour plus metal/roughness), 30 steps, ~40 min on an 8 GB card. Your front picture is baked over the front (keeps faces exact); back and sides are Paint's own clean colour.",
                      "method": "hunyuan-paint", "paint_model": "hunyuan3d-paintpbr-v2-1", "min_free_gb": 12,
                      "steps": 30, "use_refs": "front"},
        "hunyuan21-own": {"description": "Hunyuan3D-2.1 Paint, PBR, 30 steps, ~40 min on an 8 GB card. Painted by the model on every side, then matched to your picture's colours. A looser redraw of your picture (faces hidden in hair or fur can get lost).",
                          "method": "hunyuan-paint", "paint_model": "hunyuan3d-paintpbr-v2-1", "min_free_gb": 12,
                          "steps": 30, "use_refs": "none"},
        "kandinsky": {"description": "Kandinsky3D-tex, colour plus metal/roughness, 20 steps, about 1 hour on an 8 GB card. Your picture goes straight onto the front, the model paints what it doesn't show. No limits on where you sell.",
                      "method": "views", "model": "/models/Kandinsky3D-tex", "min_free_gb": 14, "steps": 20, "use_refs": "all"},
        "klein": {"description": "FLUX.2 klein repaints 4 renders to match the reference. ~35 min. Covers every side; some seams.",
                  "method": "repaint", "t2i": "klein"},
        "qwen": {"description": "Qwen-Image-2.1 repaints 4 renders (non-commercial licence). Untested; expect well over an hour.",
                 "method": "repaint", "t2i": "qwen"}}}


config_file = threading.Lock()           # Windows can't replace a file that is being read: reading and saving take turns

def config():
    """The whole config. Made once from the old profiles.json plus built-in 3D/texture profiles."""
    if not os.path.exists(CONFIG):
        t2i = json.load(open(OLD_T2I_CFG)) if os.path.exists(OLD_T2I_CFG) else {"profiles": {}}
        cfg = {"_help": "Asset Studio config. Re-read before every job: add a profile to any section and it appears in the UI on the next refresh.",
               "t2i": t2i, "i2m": DEFAULT_I2M, "m2t": DEFAULT_M2T}
        json.dump(cfg, open(CONFIG, "w"), indent=2)
        log(f"wrote {CONFIG}")
    with config_file: return plat.read_json(CONFIG)


def profiles():
    return config()["t2i"]

DEFAULT_FINISH = {
    "_help": "Game-ready finishing, applied to every model. faces: reduce shapes to this many faces before texturing (0 = keep full detail; the full mesh is kept as <name>_high.glb and baked into a normal map). height: scale to this many metres tall (null = keep the generator's size). Origin always goes to the centre of the base; front is +Z, up is +Y. roughness / roughness_variation: the roughness map's base value and how much the colour texture varies it. least_roughness: the glossiest a roughness map painted by the texture model may get (0 = as it painted it). normal_size: normal map size in pixels (0 = same as the colour texture). A job's own Faces/Height settings win over these.",
    "faces": 20000, "height": None, "normal_map": True, "normal_size": 0, "roughness": 0.8, "roughness_variation": 0.3, "least_roughness": 0.35}

DEFAULT_MATERIAL = {
    "_help": "Material jobs: a seamless tiling colour image from a t2i model (sd-cli --circular), then height, normal, roughness and ambient-occlusion maps worked out from it. prompt_suffix is added to every material prompt. normal_strength: how deep the normal map looks.",
    "model": "klein", "width": 1024, "height": 1024, "normal_strength": 4.0, "roughness": 0.8,
    "prompt_suffix": "Seamless tileable texture filling the whole frame, flat top-down orthographic view, even diffuse lighting, no shadows, no perspective, no objects, no border, no text."}

DEFAULT_TURNAROUND = {
    "_help": "Turnaround mode: one prompt -> a front image, then a side and a back image drawn by the same t2i model with the front as a reference image, then a view-set 3D model. Front is added to your prompt. Side and back stand alone, because the picture shows the rest and a long description of the front makes the model draw the front again: {notes} is replaced by the parts of your prompt about the back or sides, {prompt} by all of it. The building_ ones are for a turnaround of a building from a picture; {notes} is then what was typed in.",
    "front": "Full body, standing straight and facing the viewer, front view, arms held slightly away from the body, centred, plain white background, soft even lighting.",
    "side": "The same subject as in the reference image, photographed from its side. The camera has moved 90 degrees around it: a true side profile, with its front pointing to the left edge of the picture. The front is turned away from the viewer. Same design, proportions, materials, colours and art style, same size in the picture. Centred, plain white background, soft even lighting. {notes}",
    "back": "The same subject as in the reference image, photographed from directly behind. The camera has moved to the opposite side: only the back is visible, and nothing of the front, no face and no eyes. Same design, proportions, materials, colours and art style, same size in the picture. Centred, plain white background, soft even lighting. {notes}",
    "building_front": "The front elevation of this building, seen straight on at eye level, the front facade {sign} flat to the viewer. Only the building: no ground, cables, puddles or reflections, and nothing cut off. Every wall and post goes straight down to one thin flat slab of dark concrete it stands on. Keep the outline of the building with everything that sticks out on one side, its towers and awnings where they are, open parts open, the art style, the weathered materials and the deep colours of the reference image. Every window and lamp glows in the same colour as in the reference image. {plain} The whole building in the picture, centred, plain white background. {notes}",
    "building_no_sign": "The walls are plain, without lettering or signs.",
    "building_sign_picture": "with its banner or symbol",
    "building_sign_words": "with its \"{words}\" sign",
    "building_side": "The side elevation of the building in the reference image, turned by 90 degrees and seen straight on at eye level, the narrow side wall flat to the viewer. The front of the building points to the left edge of the picture, so nothing of the front is seen flat: this wall has no sign, no lettering and no symbol. The side wall is made of the same materials as the front, with a few lit windows and pipes, and the roofs and towers stand one behind the other. Keep the art style, the materials, the colours and the lit windows of the reference image: every wall is as worn and detailed as the front. Standing on the same flat dark base. The whole building in the picture, centred, plain white background. {notes}",
    "building_back": "The rear elevation of the building in the reference image, turned around by 180 degrees and seen straight on at eye level, the back wall flat to the viewer. The back has no sign, no lettering, no symbol and no main entrance: walls of the same materials as the front, with a small service door, pipes, vents and a few lit windows. The same roofs and towers rise above it, in mirrored order. Keep the art style, the materials, the colours and the lit windows of the reference image: every wall is as worn and detailed as the front. Standing on the same flat dark base. The whole building in the picture, centred, plain white background. {notes}",
    "texture": ["project"]}

def material_cfg(): return {**DEFAULT_MATERIAL, **config().get("material", {})}
# the wording shipped before {notes}: a config.json that still has it gets the new one
OLD_VIEWS = ("The exact same character as in the reference image, now seen from its side: a full-body profile view with the face pointing to the left of the picture. Same proportions, colours, outfit and art style. Centred, plain white background, soft even lighting. {prompt}",
             "The exact same character as in the reference image, now seen from directly behind: a full-body back view. Same proportions, colours, outfit and art style. Centred, plain white background, soft even lighting. {prompt}")
def turnaround_cfg(): return {**DEFAULT_TURNAROUND, **{k: v for k, v in config().get("turnaround", {}).items() if v not in OLD_VIEWS}}

DEFAULT_SYSTEM = {
    "_help": "Settings for the computer Asset Studio runs on. free_ram_extra_gb: GiB of RAM your system frees on demand but doesn't report as available in /proc/meminfo (some filesystem caches work like this); it's added to free RAM before a texture profile's min_free_gb check. 0 = believe the kernel. "
             "max_attempts: how often each step of a job is tried before it counts as failed (2 = one retry, 1 = none); steps that worked aren't repeated. "
             "min_free_disk_gb: the queue waits while less disk space than this is free. 0 = don't check. "
             "bin_days: what is deleted in the app stays in the bin this many days. 0 = until someone empties it. "
             "rest_at_c: a running job is held when the graphics card's hottest point reaches this temperature, and goes on once the card is down to rest_until_c. 0 = never (not on Windows).",
    "free_ram_extra_gb": 0, "max_attempts": 2, "min_free_disk_gb": 2, "bin_days": 30, "rest_at_c": 0, "rest_until_c": 62}

def system_cfg(): return {**DEFAULT_SYSTEM, **config().get("system", {})}

def max_attempts():
    try: return min(10, max(1, int(system_cfg()["max_attempts"])))
    except Exception: return DEFAULT_SYSTEM["max_attempts"]         # config.json is being edited

# ---- a card that gets too hot: the running job is held until it has cooled down
def rest_limits():
    """(hold at, go on at) in degrees, or None when that is switched off."""
    try: c = system_cfg(); hot, cool = float(c["rest_at_c"] or 0), float(c["rest_until_c"] or 0)
    except Exception: return rest_limits.last                        # config.json is being edited: as it was
    rest_limits.last = (hot, min(cool, hot - 5)) if hot > 0 else None
    return rest_limits.last
rest_limits.last = None

REST_BLIND = 60          # seconds without a reading while resting: the card has gone to sleep, so it is cool
def rest_watch(job, proc, done, every=1.0):
    """Runs beside one step. done: set when the step is over."""
    held, since, blind = False, 0, 0
    while not done.wait(every):
        lim = rest_limits()
        if not lim and not held: continue
        try: g = gpu_stats()
        except Exception: g = {}
        edge, spot = g.get("edge_c"), g.get("hotspot_c") or g.get("edge_c")
        if not held:
            if spot is None or spot < lim[0] or job.get("cancel"): continue
            if not plat.hold(proc, True): return                     # can't be held here (Windows), or it just ended
            held, since, blind = True, time.time(), 0
            with lock: job["resting"] = spot; job["rests"] = job.get("rests", 0) + 1; save()
            if job["rests"] == 1: log(f"'{job['name']}': the graphics card reached {spot} degrees: resting until it is down to {lim[1]:g}")
        else:
            blind = blind + every if edge is None else 0
            if lim and not job.get("cancel") and blind < REST_BLIND and (edge is None or edge > lim[1]):
                plat.hold(proc, True); continue                      # again: something else may have woken it up
            plat.hold(proc, False); held = False
            with lock: job["resting"] = None; job["rest_seconds"] = job.get("rest_seconds", 0) + round(time.time() - since); save()
    if held:
        plat.hold(proc, False)
        with lock: job["resting"] = None

def disk_stats():
    try: u = shutil.disk_usage(ROOT)
    except OSError: return {}
    return {"disk_free_gb": round(u.free / 2**30, 1), "disk_total_gb": round(u.total / 2**30, 1)}

def disk_low():
    """Why the queue has to wait for disk space, or None."""
    try: least = float(system_cfg().get("min_free_disk_gb") or 0)
    except Exception: least = DEFAULT_SYSTEM["min_free_disk_gb"]
    free = disk_stats().get("disk_free_gb")
    return f"only {free:g} GB of disk space is free: the queue waits until there is {least:g} GB" if least and free is not None and free < least else None

# ---- models that aren't downloaded (catalog.py): not offered, and refused with the command that gets them
def absent(sec, name, cfg=None): return ["PyTorch for this card"] if plat.NO_3D and sec in ("i2m", "m2t") else catalog.missing(sec, name, cfg or config())

def present(sec, names, cfg=None):
    """Defaults without the models that aren't downloaded; all of them if none is, so the error can say how to get them."""
    return [n for n in names if not absent(sec, n, cfg)] or list(names)

def absent_text(sec, name, cfg):
    if plat.NO_3D and sec in ("i2m", "m2t"): return plat.NO_3D_TEXT
    m = catalog.model_of(sec, name, cfg); gone = absent(sec, name, cfg)
    return f"{name} isn't downloaded" + (f": get it under Settings → Models, or run  {catalog.GET} {m}" if m else f" (missing: {', '.join(gone[:3])})")

# ---- GPU profiles: hardware baselines (which parts sit on the GPU or CPU, view sizes, memory slicing).
# The chosen profile, plus gpu.overrides, reaches every model process as environment variables; a setting
# written in a model's own profile (i2m/m2t) still wins over it.
GPU_KEYS = {   # key: (environment variable, type, allowed values or None)
    "shape_resident_gb":     ("RESIDENT_GB", float, None),
    "attn_chunk":            ("ATTN_CHUNK", int, None),
    "texture_size":          ("PAINT_SIZE", int, None),
    "upscale_tile":          ("UPSCALE_TILE", int, None),
    "paint20_offload":       ("AS_PAINT20_OFFLOAD", str, ("model", "sequential", "none")),
    "paint21_view_size":     ("AS_PAINT21_VIEW_SIZE", int, (512, 768)),
    "paint21_attn_mb":       ("AS_PAINT21_ATTN_MB", float, None),
    "paint21_text_encoder":  ("AS_PAINT21_TEXT_ENCODER", str, ("cpu", "gpu")),
    "paint21_image_encoder": ("AS_PAINT21_IMAGE_ENCODER", str, ("cpu", "gpu")),
}
DEFAULT_GPU = {
    "_help": "Hardware baselines. shape_resident_gb 64 = the whole shape model on the GPU. profile: auto (the largest profile whose vram_gb fits this card) or a profile name. "
             "overrides: your own settings on top of it, e.g. {\"paint21_view_size\": 768}. A setting in a model's own "
             "profile (Image \u2192 3D, Texture) wins over both. Keys: shape_resident_gb (GB of the 3D shape model kept on the GPU, "
             "the rest streamed in per step), attn_chunk (attention rows per slice), texture_size (texture atlas px), "
             "upscale_tile (upscaler tile px), paint20_offload (model | sequential | none), paint21_view_size (512 | 768 px "
             "views Paint 2.1 paints), paint21_attn_mb (largest attention block in MiB, 0 = fixed slices), "
             "paint21_text_encoder / paint21_image_encoder (cpu | gpu). Only 8gb is tested; the others are estimates: "
             "please report what works on your card.",
    "profile": "auto",
    "overrides": {},
    "profiles": {
        "8gb":  {"vram_gb": 8, "verified": True,
                 "description": "Tested on an RX 5500 XT (8 GB). Paint 2.1 ~40 min at 30 steps, peak 6.5 GiB.",
                 "shape_resident_gb": 4, "attn_chunk": 1024, "texture_size": 2048, "upscale_tile": 256,
                 "paint20_offload": "model", "paint21_view_size": 512, "paint21_attn_mb": 192,
                 "paint21_text_encoder": "cpu", "paint21_image_encoder": "cpu"},
        "12gb": {"vram_gb": 12, "verified": False,
                 "description": "Estimate, untested. Report your results.",
                 "shape_resident_gb": 8, "attn_chunk": 2048, "texture_size": 4096, "upscale_tile": 512,
                 "paint20_offload": "model", "paint21_view_size": 512, "paint21_attn_mb": 512,
                 "paint21_text_encoder": "cpu", "paint21_image_encoder": "gpu"},
        "16gb": {"vram_gb": 16, "verified": False,
                 "description": "Estimate, untested. Report your results.",
                 "shape_resident_gb": 64, "attn_chunk": 4096, "texture_size": 4096, "upscale_tile": 512,
                 "paint20_offload": "none", "paint21_view_size": 768, "paint21_attn_mb": 768,
                 "paint21_text_encoder": "gpu", "paint21_image_encoder": "cpu"},
        "24gb": {"vram_gb": 24, "verified": False,
                 "description": "Estimate, untested. Report your results.",
                 "shape_resident_gb": 64, "attn_chunk": 8192, "texture_size": 4096, "upscale_tile": 1024,
                 "paint20_offload": "none", "paint21_view_size": 768, "paint21_attn_mb": 2048,
                 "paint21_text_encoder": "gpu", "paint21_image_encoder": "gpu"},
    },
}

def gpu_cfg():
    c = config().get("gpu") or {}
    return {**DEFAULT_GPU, **c, "profiles": c.get("profiles") or DEFAULT_GPU["profiles"]}

def active_gpu_profile():
    """(profile name, how it was chosen, merged settings)."""
    g = gpu_cfg(); profs = g["profiles"]; name = g.get("profile", "auto"); how = "set in config"
    if name == "auto" or name not in profs:
        total = None
        try: total = gpu_stats().get("vram_total_gb")
        except Exception: pass
        fits = sorted((p.get("vram_gb", 0), n) for n, p in profs.items() if total and p.get("vram_gb", 0) <= total + 0.5)
        smallest = min(profs, key=lambda n: profs[n].get("vram_gb", 0))
        how = f"auto: {total:g} GB on this card" if total else "auto: card memory unknown, smallest profile"
        name = fits[-1][1] if fits else smallest
    settings = {k: v for k, v in profs[name].items() if k in GPU_KEYS}
    settings.update({k: v for k, v in (g.get("overrides") or {}).items() if k in GPU_KEYS})
    return name, how, settings

def gpu_env(job=None):
    """The GPU settings as environment variables; a job's own memory settings (tune.gpu) go on top."""
    _, _, s = active_gpu_profile()
    s.update(job_tune(job, "gpu"))
    return {GPU_KEYS[k][0]: str(v) for k, v in s.items()}

def job_tune(job, *path):
    """A job's tuned settings for one section (and profile): {} when it has none."""
    t = ((job or {}).get("params") or {}).get("tune") or {}
    for k in path: t = t.get(k) or {}
    return t

def finish_cfg():
    return {**DEFAULT_FINISH, **config().get("finish", {})}

def finish_params(faces="", height=""):
    """Per-job overrides from a form/prompt file: '' = use config.json."""
    out = {}
    if str(faces).strip() != "": out["faces"] = max(0, int(float(faces)))
    if str(height).strip() != "": out["height"] = float(height) if float(height) > 0 else None
    return out


def tex_names():
    return list(config()["m2t"]["profiles"])


def shape_profiles(kind=None):
    """i2m profiles, optionally only those for 'single' or 'views' input."""
    pr = config()["i2m"]["profiles"]
    return {k: v for k, v in pr.items() if kind is None or v.get("input", "single") == kind}


def check_shapes(names, kind):
    ok = shape_profiles(kind)
    bad = [n for n in names if n not in ok]
    if bad: raise ValueError(f"no {kind} 3D profile named {', '.join(bad)} (have: {', '.join(ok)})")
    return names

def parse_prompt_file(text):
    lines = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    settings, body = {}, lines
    if any(l.strip() == "---" for l in lines):
        i = next(i for i, l in enumerate(lines) if l.strip() == "---")
        body = lines[i + 1:]
        for l in lines[:i]:
            if not l.strip(): continue
            k, sep, v = l.partition(":")
            k = k.strip().lower()
            if not sep or k not in T2I_KEYS:
                raise ValueError(f"unknown setting line: {l.strip()!r} (known: {', '.join(sorted(T2I_KEYS))})")
            settings[k] = v.strip()
    prompt = " ".join(" ".join(body).split())
    if not prompt: raise ValueError("the prompt is empty")
    if "size" in settings:
        m = re.fullmatch(r"(\d+)\s*[xX]\s*(\d+)", settings.pop("size"))
        if not m: raise ValueError("size must look like 1024x1024")
        settings["width"], settings["height"] = m.groups()
    if "models" in settings:
        settings["models"] = [m.strip() for m in settings["models"].split(",") if m.strip()]
    yes = lambda k: settings.pop(k, "").lower() in ("yes", "true", "1", "on")
    if yes("material"): settings["material"] = True
    if yes("turnaround"): settings["turnaround"] = True
    to3d = yes("to3d")
    tex = [t.strip().lower() for t in settings.pop("texture", "").split(",") if t.strip()]
    notes = settings.pop("texture_notes", ""); steps3d = settings.pop("steps3d", "")
    fin = finish_params(settings.pop("faces3d", ""), settings.pop("height3d", ""))
    shapes = [x.strip() for x in settings.pop("shape3d", "").split(",") if x.strip()]
    if (tex or shapes) and not to3d: to3d = True          # asking for a texture/3D model implies making it
    if to3d:
        names = tex_names()
        bad = [t for t in tex if t not in names]
        if bad: raise ValueError(f"unknown texture method(s): {', '.join(bad)} (have: {', '.join(names)})")
        check_shapes(shapes, "single")
        settings["then3d"] = ({"steps": int(steps3d)} if steps3d else {}) | ({"texture": tex} if tex else {}) \
            | ({"tex_prompt": notes} if notes else {}) | ({"shape": shapes} if shapes else {}) | fin
    settings |= {k: v for k, v in styles.apply(settings.pop("style", ""), prompt).items() if k not in settings}
    return settings

def sd_cmd(prof, s, prompt, out, seed, refs=(), extra=()):
    """sd-cli command for one image with a t2i profile and merged settings `s`."""
    cmd = ["sd-cli", "-p", prompt, "-o", out, "-W", str(s["width"]), "-H", str(s["height"]),
           "--steps", str(s["steps"]), "--cfg-scale", str(s["cfg"]), "-s", str(seed)]
    if s.get("sampler"): cmd += ["--sampling-method", s["sampler"]]
    if s.get("scheduler"): cmd += ["--scheduler", s["scheduler"]]
    if s.get("negative"): cmd += ["-n", s["negative"]]
    files = dict(prof["files"])
    if refs: files.update(prof.get("edit_files", {}))
    for flag, f in files.items(): cmd += [flag, f]
    for r in refs: cmd += ["-r", r]
    return cmd + list(extra) + prof.get("args", [])

def t2i_models(p):
    cfg = profiles()
    names = list(cfg["profiles"])
    models = p.get("models") or present("t2i", cfg.get("default_models", names))
    if models == ["all"]: models = present("t2i", names)
    bad = [m for m in models if m not in cfg["profiles"]]
    if bad: raise ValueError(f"no profile named {', '.join(bad)} (have: {', '.join(names)})")
    return cfg, models

def t2i_settings(cfg, model, p):
    prof = cfg["profiles"][model]
    s = {**cfg.get("defaults", {}), **prof.get("defaults", {}), **{k: v for k, v in p.items() if v not in (None, "")},
         **(((p.get("tune") or {}).get("t2i") or {}).get(model) or {})}
    seed = int(s.get("seed", -1))
    return prof, s, (seed if seed >= 0 else random.randrange(2**31))

def gen_image(job, model, meta_extra, cmd, out, logname):
    t0 = time.time()
    rc = run_logged(job, cmd, os.path.join(job["dir"], logname + ".log"))
    if rc != 0 or not os.path.exists(out): return None, rc
    flatten(out)
    meta = {"model": model, "name": job["name"], "seconds": round(time.time() - t0)} | meta_extra
    json.dump(meta, open(os.path.splitext(out)[0] + ".json", "w"), indent=1)
    with lock:
        job["outputs"].append({"type": "image", "path": out, "model": model, "seed": meta.get("seed"),
                               "seconds": meta["seconds"], "meta": meta} | ({"view": meta["view"]} if "view" in meta else {}))
        save()
    return out, rc

BEHIND = re.compile(r"\b(back|behind|rear|sides?|tail|wings?|cape|cloak|backpack|quiver|braid|ponytail)\b", re.I)
FACING = re.compile(r"\b(front|face|facing|eyes?|view|viewer)\b", re.I)
def view_notes(prompt):
    """The parts of a prompt that say something about the back or the sides, for the views that show them."""
    return ", ".join(x for x in (x.strip() for x in re.split(r"[.,;!?\n]+", prompt)) if BEHIND.search(x) and not FACING.search(x))[:400]

def likeness(a, b):
    """How alike two pictures are, -1 to 1. A view that came out as the front again is above 0.99."""
    x, y = (list(Image.open(f).convert("L").resize((48, 48), Image.BILINEAR).getdata()) for f in (a, b))
    mx, my = sum(x) / len(x), sum(y) / len(y); d = (sum((p - mx) ** 2 for p in x) * sum((q - my) ** 2 for q in y)) ** 0.5
    return sum((p - mx) * (q - my) for p, q in zip(x, y)) / d if d else 1.0

def outline(path, flip=False):
    """Where a subject on white is, as a 96 x 96 grid stretched to its own edges."""
    im = Image.open(path).convert("RGB"); im = ImageOps.mirror(im) if flip else im
    dark = im.resize((384, 384), Image.BOX); r, g, b = dark.split(); mask = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v < 200 else 0)
    return [v > 127 for v in (mask.crop(mask.getbbox()) if mask.getbbox() else mask).resize((96, 96), Image.BILINEAR).getdata()]

def unflipped(back, front):
    """A back view has the front's outline mirrored. Image models like to keep it as it was: True if this one did."""
    def same(a, b): return sum(x and y for x, y in zip(a, b)) / max(1, sum(x or y for x, y in zip(a, b)))
    f = outline(front); return same(outline(back), f) > same(outline(back, True), f) + 0.05

def flatten(path):
    """Qwen saves pictures with a faintly see-through layer (alpha 238 to 255). To the later steps that is a picture
    that was cut out already, and the 3D model becomes a block: put it on white, without the layer."""
    with Image.open(path) as im:
        if "A" not in im.getbands() or im.getchannel("A").getextrema()[0] < 200: return
        info = PngInfo(); [info.add_text(k, v) for k, v in getattr(im, "text", {}).items()]
        im = im.convert("RGBA"); page = Image.new("RGBA", im.size, (255, 255, 255, 255)); page.alpha_composite(im)
    page.convert("RGB").save(path, pnginfo=info)

def run_turnaround(job):
    """Front image from the prompt (or a picture that exists already), then side and back drawn with the front as a
    reference image, then one view-set 3D model per t2i model, unless only the pictures were asked for."""
    p = job["params"]; tc = {**turnaround_cfg(), **job_tune(job, "turnaround")}
    cfg, models = t2i_models(p); who = p.get("character"); pics = [job["inputs"][k] for k in sorted(job["inputs"])] if who else []
    given = job["inputs"].get("front") if p.get("from_image") else None
    house = p.get("subject") == "building"; redraw = house and given and not p.get("keep_front")
    failures = []
    for mi, model in enumerate(models):
        prof, s, seed = t2i_settings(cfg, model, p); s["prompt"] = s.get("prompt") or ""
        views = {}
        for vi, (view, slot) in enumerate((("front", "front"), ("side", "left"), ("back", "back"))):
            if job.get("cancel"): return
            if given and view == "front" and not redraw:           # each model's set gets its own copy, so every set is complete
                views[slot] = out = os.path.join(job["dir"], f"{job['name']}_{model}_{slot}.png"); shutil.copyfile(given, out)
                with lock:
                    job["outputs"].append({"type": "image", "path": out, "model": model, "seed": seed, "seconds": 0, "view": slot,
                                           "meta": {"model": model, "name": job["name"], "seed": seed, "view": slot, "prompt": s["prompt"], "width": s["width"], "height": s["height"]}}); save()
                continue
            set_stage(job, f"{model} {view} ({vi + 1}/3)" + (f", model {mi + 1}/{len(models)}" if len(models) > 1 else ""))
            prompt = f"{s['prompt']} {tc['front']}" if view == "front" else tc[view].replace("{prompt}", s["prompt"]).replace("{notes}", s["prompt"] if p.get("from_image") else view_notes(s["prompt"])).strip()
            if house:
                sign = p.get("sign") or "none"; plain = sign == "none"      # naming the sign's words keeps the letters right; colours named for one building must not reach another
                said = "" if plain else tc["building_sign_" + sign].replace("{words}", p.get("sign_words") or "")
                notes = " ".join(x for x in (p.get("front_notes") if view == "front" else "", s["prompt"]) if x)
                prompt = " ".join(tc["building_" + view].replace("{sign}", said).replace("{plain}", tc["building_no_sign"] if plain else "").replace("{notes}", notes).split())
            if who and view == "front": prompt = characters.words(who, prompt)
            fname = f"{job['name']}_{model}_{slot}"
            out = os.path.join(job["dir"], fname + ".png")
            refs = [views["front"]] if view != "front" else [given] if redraw else pics
            said, extra = characters.with_lora(p, model, prompt, refs)
            img, rc = gen_image(job, model, {"prompt": prompt, "seed": seed, "view": slot, "width": s["width"],
                                             "height": s["height"], "steps": s["steps"], "cfg": s["cfg"]} | ({"character": who["name"]} if who else {}) | ({"consistency": True} if extra else {}),
                                sd_cmd(prof, s, said, out, seed, refs, extra), out, fname)
            if not img:
                if job.get("cancel"): return
                failures.append(f"{model} {view} (exit {rc})"); break
            views[slot] = img
            if house and view == "back" and unflipped(img, views["front"]):      # no lettering on it, so it can be turned over
                with Image.open(img) as im: ImageOps.mirror(im).save(img)
                journal(job["dir"], "CHECK", [f"{model} back: drawn with the front's outline, so it was mirrored"])
            if view != "front" and any(likeness(img, f) > 0.99 for k, f in views.items() if k != slot):
                log(f"{job['name']}: {model}'s {view} view looks like the front, not turned"); journal(job["dir"], "CHECK", [f"{model} {view}: looks like the front again, not turned"])
                with lock: next(o for o in job["outputs"] if o["path"] == img)["same"] = True; save()
        if len(views) == 3 and not p.get("views_only"):
            then = dict(p.get("then3d") or {})
            then.setdefault("texture", tc.get("texture") or [])
            views_to_3d(job, model, views, then)
    if failures: raise RuntimeError("failed: " + ", ".join(failures))

def views_to_3d(job, model, views, params):
    name, d = new_project("3dmv", f"{job['name']}_{model}")
    inputs = {v: transfer(f, os.path.join(d, f"{name}_{v}.png"), why=f"{v} view from turnaround job {job['id']}") for v, f in views.items()}
    shapes = [x for x in params.pop("shape", None) or [] if x in shape_profiles("views")]   # single-image ones don't apply here
    if shapes: params["shape"] = shapes
    j = add_job("3dmv", name, params, inputs, source=f"pipeline:{job['id']}", after=job["id"],
                parent=job["id"], folder=d)
    if job.get("board"):                    # drawn from a ripped piece: its page lists the model too
        with lock: j["board"] = job["board"]; save()
    return j

def material_maps(job, base, prefix, mc, model=None):
    """The other maps, worked out from a tiling colour image. Returns the exit code."""
    t0 = time.time()
    rc = run_logged(job, ["python", here("material.py"), base, prefix, "--normal-strength", str(mc["normal_strength"]), "--roughness", str(mc["roughness"])],
                    prefix + "_maps.log")
    if rc != 0: return rc
    by = {"model": model} if model else {}
    with lock:
        for m in ("height", "normal", "roughness", "ao", "tiled"):
            if os.path.exists(f"{prefix}_{m}.png"): job["outputs"].append({"type": "image", "path": f"{prefix}_{m}.png", "map": m} | by)
        if os.path.exists(prefix + "_preview.glb"):
            job["outputs"].append({"type": "model", "path": prefix + "_preview.glb", "material": True, "seconds": round(time.time() - t0)} | by)
        save()
    return 0

def run_material(job):
    p = job["params"]; mc = {**material_cfg(), **{k: p[k] for k in ("normal_strength",) if p.get(k)}, **job_tune(job, "material")}
    if p.get("photo"):                          # the colour image is a picture someone chose, made to tile (tile.py): no image model
        prefix = os.path.join(job["dir"], job["name"]); out = prefix + "_basecolor.png"; set_stage(job, "making it tile" if p.get("tile") else "colour")
        rc = run_logged(job, ["python", here("tile.py"), job["inputs"]["image"], out, "--size", str(p.get("size") or 0)] + ([] if p.get("even") else ["--no-even"]) + ([] if p.get("tile") else ["--no-tile"]), prefix + "_tile.log")
        if rc == 0 and os.path.exists(out):
            with lock: job["outputs"].append({"type": "image", "path": out, "map": "basecolor"}); save()
            set_stage(job, "maps"); rc = material_maps(job, out, prefix, mc)
        if rc != 0 and not job.get("cancel"): raise RuntimeError(f"failed (exit {rc}), see the log")
        return
    cfg, models = t2i_models({"models": p.get("models") or [mc["model"]]})
    failures = []
    for model in models:
        prof, s, seed = t2i_settings(cfg, model, {"width": mc["width"], "height": mc["height"]} |
                                     {k: v for k, v in p.items() if k in ("seed", "width", "height", "steps", "cfg", "tune")})
        prompt = f"{p['prompt']} {mc['prompt_suffix']}".strip()
        stem = f"{job['name']}_{model}" if len(models) > 1 else job["name"]
        out = os.path.join(job["dir"], stem + "_basecolor.png")
        set_stage(job, f"{model} colour")
        img, rc = gen_image(job, model, {"prompt": prompt, "seed": seed, "width": s["width"], "height": s["height"],
                                         "steps": s["steps"], "cfg": s["cfg"], "map": "basecolor"},
                            sd_cmd(prof, s, prompt, out, seed, extra=["--circular"]), out, stem + "_basecolor")
        if not img:
            if job.get("cancel"): return
            failures.append(f"{model} (exit {rc})"); continue
        set_stage(job, f"{model} maps")
        prefix = os.path.join(job["dir"], stem)
        rc = material_maps(job, out, prefix, mc, model)
        if rc != 0: failures.append(f"{model} maps (exit {rc})")
    if failures: raise RuntimeError("failed: " + ", ".join(failures))

def outpaint_lora(profile, cfg=None):
    """(name in models.json, file) of the outpainting LoRA for a profile's model, or None."""
    m = catalog.model_of("t2i", profile, cfg or config())
    return next(((n, x["files"][0]) for n, x in catalog.MODELS.items() if m and x.get("outpaint_for") == m), None)

def extend_models(cfg=None):
    """(profiles that can extend a picture, name in models.json of a LoRA to download for one that can't yet)"""
    have = [(k, x[0]) for k in (cfg or config())["t2i"]["profiles"] if (x := outpaint_lora(k, cfg))]
    return [k for k, n in have if catalog.here(n)], next((n for k, n in have if not catalog.here(n)), "")

def run_extend(job):
    """Outpainting: green room round the picture, an image model that fills it, and the original back on top (extend.py)."""
    p = job["params"]; cfg, models = t2i_models(p); by, src, failures = p["extend"], job["inputs"]["image"], []
    at = lambda n: os.path.join(job["dir"], n)
    rc = run_logged(job, ["python", here("extend.py"), "prep", src, at("green.png"), at("plan.json")] + [x for s in extend.SIDES for x in (f"--{s}", str(by[s]))], at("prep.log"))
    if job.get("cancel"): return
    if rc: raise RuntimeError("can't make room round that picture, see the log")
    plan = json.load(open(at("plan.json"))); total, n = len(models) * p["count"], 0
    note = p["prompt"].strip().rstrip("."); said = extend.PROMPT + (f". {note}." if note else "")
    for model in models:
        prof, s, seed = t2i_settings(cfg, model, {**p, "width": plan["work"][0], "height": plan["work"][1]})
        f = outpaint_lora(model)[1]; real = os.path.join(catalog.ROOT, f); stem = os.path.splitext(os.path.basename(f))[0]
        folder = os.path.dirname(extend.names(real, os.path.join(DATA, "lora", os.path.basename(f)))) if os.path.isfile(real) else "/models/" + os.path.dirname(f)
        for i in range(p["count"]):
            n += 1; set_stage(job, f"{model} {n}/{total}"); t0 = time.time()
            name = f"{job['name']}_{model}_{seed + i}"; raw, out = at(name + "_raw.png"), at(name + ".png")
            rc = run_logged(job, sd_cmd(prof, s, f"{said}<lora:{stem}:1.1>", raw, seed + i, [at("green.png")], ["--lora-model-dir", folder]), at(name + ".log"))
            if job.get("cancel"): return
            if rc or not os.path.exists(raw): failures.append(f"{model} seed {seed + i} (exit {rc})"); continue
            flatten(raw); painted = raw; k = plan["full"][0] / plan["work"][0]
            if k > 1.25 and catalog.here("upscaler"):           # the new part as sharp as a big original
                run_logged(job, boards.helper("upscale", raw, at(name + "_big.png"), "--factor", "2" if k <= 2 else "4"), at(name + "_upscale.log"))
                if job.get("cancel"): return
                if os.path.exists(at(name + "_big.png")): painted = at(name + "_big.png")
            set_stage(job, f"join {n}/{total}")
            rc = run_logged(job, ["python", here("extend.py"), "join", at("plan.json"), painted, src, out], at(name + "_join.log"))
            if job.get("cancel"): return
            if rc or not os.path.exists(out): failures.append(f"{model} join (exit {rc})"); continue
            meta = {"prompt": p["prompt"], "model": model, "seed": seed + i, "width": plan["full"][0], "height": plan["full"][1], "steps": s["steps"], "cfg": s["cfg"],
                    "name": job["name"], "seconds": round(time.time() - t0), "extend": by}
            json.dump(meta, open(at(name + ".json"), "w"), indent=1)
            with lock: job["outputs"].append({"type": "image", "path": out, "model": model, "seed": seed + i, "seconds": meta["seconds"], "meta": meta}); save()
    if failures: raise RuntimeError("failed: " + ", ".join(failures))

def run_t2i(job):
    p = job["params"]
    if p.get("turnaround"): return run_turnaround(job)
    if p.get("extend"): return run_extend(job)
    cfg, models = t2i_models(p)
    outdir = job["dir"]; os.makedirs(outdir, exist_ok=True)
    total = len(models) * int(p.get("count") or 1); n = 0; failures = []
    who = p.get("character")
    refs = [job["inputs"][k] for k in sorted(job["inputs"])] if p.get("edit") or who else []     # the pictures an edit starts from, or a character's
    for model in models:
        prof, s, seed = t2i_settings(cfg, model, p)
        for i in range(int(s.get("count") or 1)):
            n += 1
            set_stage(job, f"{model} {n}/{total}")
            fname = f"{job['name']}_{model}_{seed + i}"
            out = os.path.join(outdir, fname + ".png")
            said, extra = characters.with_lora(p, model, characters.words(who, s["prompt"]) if who else s["prompt"], refs)
            cmd = sd_cmd(prof, s, said, out, seed + i, refs, extra)
            t0 = time.time()
            rc = run_logged(job, cmd, os.path.join(outdir, fname + ".log"))
            if rc == 0 and os.path.exists(out):
                flatten(out)
                meta = {"prompt": s["prompt"], "model": model, "seed": seed + i, "width": s["width"], "height": s["height"],
                        "steps": s["steps"], "cfg": s["cfg"], "name": job["name"], "seconds": round(time.time() - t0)} | ({"edit": True} if p.get("edit") else {}) | \
                       ({"character": who["name"]} if who else {}) | ({"consistency": True} if extra else {})
                json.dump(meta, open(os.path.join(outdir, fname + ".json"), "w"), indent=1)
                with lock:
                    job["outputs"].append({"type": "image", "path": out, "model": model, "seed": seed + i,
                                           "seconds": meta["seconds"], "meta": meta})
                    save()
                if isinstance(p.get("then3d"), dict):    # full pipeline: each image becomes its own model
                    image_to_3d(out, dict(p["then3d"]), source=f"pipeline:{job['id']}", after=job["id"])
            elif job.get("cancel"):
                return
            else:
                failures.append(f"{model} seed {seed + i} (exit {rc})")
    if failures:
        raise RuntimeError("failed: " + ", ".join(failures))

# ---------------------------------------------------------------- audio
AUDIO_EXT = (".wav", ".flac", ".mp3", ".ogg")

def audio_profiles():
    return config().get("audio", {}).get("profiles", {})

def run_audio(job):
    """Music, sound effects or speech: one file per take, made by app/audio.py in the profile's own
    Python environment (each engine needs different library versions)."""
    p = job["params"]
    prof = audio_profiles().get(p["profile"])
    if not prof: raise RuntimeError(f"no '{p['profile']}' audio profile in config.json")
    d, tuned = prof.get("defaults", {}), job_tune(job, "audio", p["profile"])
    seed = int(p.get("seed", -1))
    if seed < 0: seed = random.randrange(2**31)
    count, failures = max(1, int(p.get("count") or 1)), []
    for i in range(count):
        if job.get("cancel"): return
        set_stage(job, f"{p['profile']}" + (f" take {i + 1}/{count}" if count > 1 else ""))
        stem = f"{job['name']}_{p['profile']}_{seed + i}"
        out = os.path.join(job["dir"], stem + ".wav")
        # models are read-only under /models/audio (Stable Audio's Hugging Face cache is in /models/audio/hf)
        cmd = [prof.get("python", "python"), here("audio.py"), prof["engine"], out, "--model", prof["model"],
               "--prompt", p["prompt"], "--seed", str(seed + i)]
        secs = p.get("seconds") or d.get("seconds")
        if secs: cmd += ["--seconds", str(secs)]
        if p.get("lyrics"): cmd += ["--lyrics", p["lyrics"]]
        voice = p.get("voice") or d.get("voice")
        if voice: cmd += ["--voice", voice]
        for f in tuning.audio_fields(prof):
            v = next((x for x in (tuned.get(f["key"]), p.get(f["key"]), d.get(f["key"])) if x not in (None, "")), None)
            if v is not None: cmd += ["--" + f["key"].replace("_", "-"), str(v)]
        if prof.get("device"): cmd += ["--device", prof["device"]]
        t0 = time.time()
        rc = run_logged(job, cmd, os.path.join(job["dir"], stem + ".log"), {"HF_HUB_OFFLINE": "1", "HF_HOME": os.environ.get("AUDIO_HF_HOME", "/models/audio/hf")})
        if rc != 0 or not os.path.isfile(out):
            failures.append(f"take {i + 1}: " + (job["log"][-1] if job["log"] else f"exit {rc}")); continue
        with lock:
            job["outputs"].append({"type": "audio", "path": out, "model": p["profile"], "seed": seed + i,
                                   "seconds": round(time.time() - t0)})
            save()
    if failures: raise RuntimeError("; ".join(failures))

# ---------------------------------------------------------------- 3d
def run_3d(job):
    """One model per chosen i2m profile (several profiles = side-by-side comparison), each textured."""
    p = job["params"]
    kind = "views" if job["kind"] == "3dmv" else "single"
    cfg = config()["i2m"]
    shapes = check_shapes(default_shapes(p.get("shape"), kind), kind)
    outdir = job["dir"]; os.makedirs(outdir, exist_ok=True)
    failures = []
    for si, sname in enumerate(shapes):
        prof = cfg["profiles"][sname]
        name = job["name"] if len(shapes) == 1 else f"{job['name']}_{sname}"
        out = os.path.join(outdir, name + ".glb")
        set_stage(job, f"3D {sname}" + (f" ({si + 1}/{len(shapes)})" if len(shapes) > 1 else ""))
        cmd = ["python", here("gen3d.py"), out, "--code", prof.get("code", "hy3dshape"), "--model", prof["model"],
               "--load-args", json.dumps(prof.get("load_args", {}))]
        if prof.get("rotate"): cmd += ["--rotate", prof["rotate"]]
        if kind == "views":
            for v, f in job["inputs"].items(): cmd += ["--" + v, f]
        else:
            cmd += ["--image", job["inputs"]["image"]]
        tuned = job_tune(job, "i2m", sname); fields = tuning.i2m_fields(prof)
        for k in ("steps", "octree", "guidance", "tokens", "seed"):
            v = next((x for x in (tuned.get(k), p.get(k), prof.get(k)) if x not in (None, "")), None)
            if v not in (None, ""): cmd += ["--" + k, str(v)]
        t0 = time.time()
        rc = run_logged(job, cmd, os.path.join(outdir, name + ".log"), tuning.env(fields, {**prof, **tuned}))
        if job.get("cancel"): return
        if rc != 0 or not os.path.exists(out):
            failures.append(f"{sname} (exit {rc})"); continue
        faces = p["faces"] if p.get("faces") is not None else finish_cfg().get("faces") or 0
        high = None
        if faces:
            set_stage(job, f"reducing to {faces} faces")
            run_logged(job, ["python", here("finish3d.py"), "reduce", out, "--faces", str(faces)],
                       os.path.join(outdir, name + "_reduce.log"))
            high = os.path.splitext(out)[0] + "_high.glb"
            if not os.path.exists(high): high = None
        with lock:
            job["outputs"].append({"type": "model", "path": out, "shape": sname, "seconds": round(time.time() - t0)}
                                  | ({"high": high} if high else {}))
            save()
        if p.get("texture"):
            try: run_texturing(job, out, refs_for(job), p["texture"], p.get("tex_prompt", ""))
            except RuntimeError as e: failures.append(str(e))
    finish_models(job)
    if failures:
        raise RuntimeError("failed: " + "; ".join(failures))

def refs_for(job):
    """Reference images for texturing: the view set, or the single image as the front."""
    if job["kind"] == "3dmv": return dict(job["inputs"])
    if job["kind"] in ("texture", "import", "remesh"): return {k: v for k, v in job["inputs"].items() if k in VIEWS}
    return {"front": job["inputs"]["image"]}

def sd_edit_args(model, tuned={}):
    """sd-cli flags for repainting with a t2i profile (re-read every time)."""
    cfg = profiles()
    prof = cfg["profiles"].get(model)
    if not prof: raise ValueError(f"no '{model}' profile in profiles.json")
    d = {**cfg.get("defaults", {}), **prof.get("defaults", {}), **tuned}
    args = []
    for flag, f in {**prof["files"], **prof.get("edit_files", {})}.items(): args += [flag, plat.real(f)]
    args += ["--steps", str(d.get("steps", 4)), "--cfg-scale", str(d.get("cfg", 1.0))]
    if d.get("sampler"): args += ["--sampling-method", d["sampler"]]
    return args + prof.get("args", [])

def run_texturing(job, mesh, refs, methods, prompt):
    folder, stem = job["dir"], os.path.splitext(os.path.basename(mesh))[0]
    failures = []
    m2t = config()["m2t"]["profiles"]
    for i, m in enumerate(methods):
        prof = m2t.get(m)
        if not prof: failures.append(f"{m}: no such texture profile"); continue
        if job.get("cancel"): return
        out = os.path.join(folder, f"{stem}_{m}.glb")
        set_stage(job, f"texture {m} ({i + 1}/{len(methods)})")
        with lock: job["progress"] = None
        method = {"hunyuan-paint": "hunyuan"}.get(prof.get("method"), prof.get("method"))
        jp = job["params"]
        if jp.get("start"):                  # repaint part (or all) of an already textured model
            if method != "repaint": failures.append(f"{m}: area repaint needs a repaint (klein/qwen) profile"); continue
            method = "repaint-area"
        tuned = job_tune(job, "m2t", m); prof = {**prof, **tuned}
        own = method == "views"              # the studio's own renderer: nothing of Hunyuan3D's (paint6.py)
        seed = prof["seed"] if prof.get("seed") not in (None, "") else -1 if own else random.randrange(2**31)
        cmd = ["python", here("paint6.py" if own else "texture3d.py"), mesh, out, *(["--keep-mesh"] if job["params"].get("keep_mesh") else []),
               *(["--model", prof.get("model") or "/models/Kandinsky3D-tex"] if own else ["--method", method]), "--seed", str(seed)]
        if method == "repaint-area":
            cmd += ["--start", mesh, "--strength", str(jp.get("strength", 0.6))]
            if jp.get("area"): cmd += ["--area", jp["area"]]
            if jp.get("angles"): cmd += ["--views", str(jp["angles"])]
        for v, f in refs.items(): cmd += ["--" + v, f]
        full_prompt = " ".join(x for x in (prof.get("prompt", ""), prompt) if x)
        if full_prompt and not own: cmd += ["--prompt", full_prompt]
        if own:
            cmd += ["--use-refs", prof.get("use_refs") or "all", "--metal", prof.get("metal") or "model", "--steps", str(prof.get("steps") or 20), "--min-free-gb", str(prof.get("min_free_gb", 0)),
                    "--extra-free-gb", str(system_cfg().get("free_ram_extra_gb") or 0)]
        if method == "hunyuan":
            cmd += ["--paint-model", prof.get("paint_model", "hunyuan3d-paint-v2-0-turbo"),
                    "--min-free-gb", str(prof.get("min_free_gb", 0)),
                    "--extra-free-gb", str(system_cfg().get("free_ram_extra_gb") or 0)]
            if prof.get("offload"): cmd += ["--offload", prof["offload"]]
            if prof.get("steps"): cmd += ["--steps", str(prof["steps"])]
            if prof.get("attn_mb") not in (None, ""): cmd += ["--attn-mb", str(prof["attn_mb"])]
            if prof.get("use_refs"): cmd += ["--use-refs", prof["use_refs"]]
        for k, flag in (("faces", "--faces"), ("size", "--size")):
            if prof.get(k): cmd += [flag, str(prof[k])]
        try:
            if method in ("repaint", "repaint-area"): cmd += ["--sd-args", json.dumps(sd_edit_args(prof.get("t2i", m), {k: prof[k] for k in ("steps", "cfg", "sampler") if prof.get(k) not in (None, "")}))]
        except Exception as e:
            failures.append(f"{m}: {e}"); continue
        t0 = time.time()
        rc = run_logged(job, cmd, os.path.splitext(out)[0] + ".log", tuning.env(tuning.m2t_fields(prof), prof))
        if job.get("cancel"): return
        if rc == 0 and os.path.exists(out):
            high = os.path.splitext(mesh)[0] + "_high.glb"
            with lock:
                job["outputs"].append({"type": "model", "path": out, "method": m, "seconds": round(time.time() - t0)}
                                      | ({"high": high} if os.path.exists(high) else {}))
                save()
        else:
            failures.append(f"{m} (exit {rc})")
    if failures:
        raise RuntimeError("texturing failed: " + ", ".join(failures))

def run_texture_job(job):
    p = job["params"]
    try:
        run_texturing(job, p["mesh"], refs_for(job), p["texture"], p.get("tex_prompt", ""))
    finally:
        finish_models(job)

def finish_models(job):
    """Game-ready copies of every model the job made, in <project>/final/: normal + roughness maps
    baked for textured models, origin at the feet, optional scale. The library gets these copies."""
    if job.get("cancel"): return
    fc = {**finish_cfg(), **job_tune(job, "finish")}; p = job["params"]
    height = p["height"] if "height" in p else fc.get("height")
    fdir = os.path.join(job["dir"], "final"); os.makedirs(fdir, exist_ok=True)
    models = [o for o in job["outputs"] if o.get("type") == "model" and not o.get("final")]
    for i, o in enumerate(models):
        set_stage(job, f"finishing ({i + 1}/{len(models)})")
        dst = os.path.join(fdir, os.path.basename(o["path"]))
        cmd = ["python", here("finish3d.py"), "final", o["path"], dst, "--roughness", str(fc.get("roughness", 0.8)),
               "--roughness-variation", str(fc.get("roughness_variation", 0.3)), "--normal-size", str(fc.get("normal_size") or 0),
               "--least-roughness", str(fc.get("least_roughness") or 0)]
        # painted entirely by the texture model, none of your pictures in it: its colours drift (dark designs come out pale)
        prof = {**config()["m2t"]["profiles"].get(o.get("method"), {}), **job_tune(job, "m2t", o.get("method"))}
        if prof.get("method") == "hunyuan-paint" and prof.get("use_refs") == "none" and prof.get("color_match", True) and refs_for(job).get("front"):
            cmd += ["--match", refs_for(job)["front"]]
        if o.get("high") and fc.get("normal_map", True): cmd += ["--high", o["high"]]
        if height: cmd += ["--height", str(height)]
        rc = run_logged(job, cmd, os.path.splitext(dst)[0] + ".log")
        if rc == 0 and os.path.exists(dst):
            with lock: o["final"] = dst; save()
        else:
            log(f"finishing {o['path']} failed (exit {rc}); the unfinished model is used")

# ---------------------------------------------------------------- project folders
def _repath(job, old, new):
    """Point every path in a job that lives under `old` at `new` instead."""
    def fix(p): return plat.rebase(p, old, new)
    job["inputs"] = {k: fix(v) for k, v in job["inputs"].items()}
    for k in ("mesh", "source"):
        if k in job["params"]: job["params"][k] = fix(job["params"][k])
    for o in job["outputs"]:
        for k in ("path", "work", "final", "high", "preview"):
            if k in o: o[k] = fix(o[k])
    job["dir"] = fix(job["dir"])

def move_project(job, sub):
    """Move the job's project folder to <stage>/<sub>/<name> (a free name if that's taken)."""
    src = job.get("dir")
    if not src or not os.path.isdir(src): return
    dst_root = sdir(job["kind"], sub); os.makedirs(dst_root, exist_ok=True)
    dst, i = os.path.join(dst_root, job["name"]), 2
    with lock:                                   # in one go: in between, the folder would look like nobody's to storage.py
        while os.path.exists(dst): dst, i = os.path.join(dst_root, f"{job['name']}-{i}"), i + 1
        transfer(src, dst, "move", f"project folder → {sub}/")
        for j in state["jobs"]:                  # (a duplicate in the library shares the folder of the job it came from)
            if j is job or j.get("dir") == src: _repath(j, src, dst)

def finish_project(job, status, err):
    """done -> done/<job>/ and copy the finished files to the job's folder in the library;
    failed or cancelled -> failed/<job>/ with error.txt (files it did finish still go to the library)."""
    move_project(job, "done" if status == "done" else "failed")
    if status != "done":
        open(os.path.join(job["dir"], "error.txt"), "w").write(f"{status}: {err or 'cancelled'}\n")
    if job["kind"] == "rip": return save()      # its pictures are already on their board (boards.py)
    with lock:
        packs.remember(job)
        for o in job["outputs"]:
            if not os.path.isfile(o["path"]): continue
            src = o["final"] if o.get("final") and os.path.isfile(o["final"]) else o["path"]
            dst = library.free(library.home(job, o), os.path.basename(o["path"]))
            transfer(src, dst, "copy2", "finished file → library", d=job["dir"])
            o["work"], o["path"] = o["path"], dst
        save()

# ---------------------------------------------------------------- worker
def plan_steps(job):
    """How many set_stage() steps the job will take, for a whole-job progress bar. An estimate: if the
    job takes more steps, the total grows to match."""
    p, k = job["params"], job["kind"]
    try:
        if k == "t2i":
            n = len(p.get("models") or config()["t2i"].get("default_models") or [1])
            return n * 3 if p.get("turnaround") else n * max(1, int(p.get("count") or 1))
        if k == "material": return 2 * max(1, len(p.get("models") or [1]))
        if k == "rip": return 1 if p.get("mode") in ("upscale", "find") else 3 if p.get("left") else 2          # (Focus: repaint, join)
        if k in ("rig", "remesh"): return 1
        if k == "export": return len(p["items"]) + 1
        if k == "update": return 1 if p.get("what") == "check" else 2
        if k == "audio": return max(1, int(p.get("count") or 1))
        t = len(p.get("texture") or [])
        if k == "texture": return 2 * t or 1                  # each method, then finishing each result
        faces = p["faces"] if p.get("faces") is not None else finish_cfg().get("faces") or 0
        shapes = max(1, len(p.get("shape") or []))
        return shapes * (1 + (1 if faces else 0) + t) + shapes * (1 + t)   # make, reduce, texture; finish each model
    except Exception:
        return 1

QUICK = 0.02      # reducing and finishing take seconds, making and texturing take minutes: counted as this share of a step
def quick(job, stage): return job.get("kind") in ("3d", "3dmv", "texture") and stage.startswith(("reducing", "finishing"))

def plan_weight(job):
    """The planned steps, with the quick ones counted as QUICK."""
    n, p = plan_steps(job), job["params"]
    if job["kind"] not in ("3d", "3dmv", "texture"): return n
    t = len(p.get("texture") or [])
    slow = min(n, max(1, t) if job["kind"] == "texture" else max(1, len(p.get("shape") or [])) * (1 + t))
    return slow + QUICK * (n - slow)

def update_overall(job):
    """Whole-job percentage (call with the lock held): finished steps, plus the share of the current
    step done, from its sub-step count and the current percentage."""
    i, w = job.get("step_i") or 0, job.get("weight") or {}
    if i < 1: job["overall"] = 0; return
    sub_i, sub_n, pct, span = job.get("sub_i"), job.get("sub_n"), (job.get("progress") or 0) / 100, job.get("sub_span")
    frac = (span[0] + (span[1] - span[0]) * pct) / 100 if span else (sub_i - 1 + pct) / sub_n if sub_i and sub_n else pct
    past, now_ = w.get("past", i - 1), w.get("now", 1)
    job["overall"] = min(99, round(100 * (past + now_ * min(1, frac)) / max(w.get("plan") or job.get("steps_total") or 1, past + now_)))

def set_stage(job, stage):
    """The job's current step (e.g. "texture klein (1/2)"). A helper script's own stages are shown under it."""
    with lock:
        job["step"] = job["stage"] = stage
        job["step_i"] = (job.get("step_i") or 0) + 1
        job["steps_total"] = max(job.get("steps_total") or 1, job["step_i"])
        w = job.setdefault("weight", {"plan": job["steps_total"], "past": job["step_i"] - 1, "now": 0})
        w.update(past=w["past"] + w["now"], now=QUICK if quick(job, stage) else 1)
        job["progress"] = job["sub_i"] = job["sub_n"] = job["sub_span"] = None
        update_overall(job)
        save()
    journal(job.get("dir"), f"STAGE {job['step_i']}/{job['steps_total']}: {stage}")

def set_substage(job, info):
    sub = info.get("stage")
    if not sub or sub == "done": return
    if info.get("n") and info.get("of"): sub += f" ({info['n']}/{info['of']})"
    with lock:
        step = job.get("step")
        job["stage"] = f"{step} › {sub}" if step else sub
        job["progress"] = None      # the previous sub-step's percentage no longer applies
        job["sub_i"], job["sub_n"] = info.get("n"), info.get("of")
        job["sub_span"] = [info["at"], info["to"]] if "to" in info else None      # a part that says itself from which to which % of the step it runs
        update_overall(job)
        save()

ENV_SHOWN = re.compile(r"^(CUDA_|HIP_|HSA_|ROCM|PYTORCH_|HF_|TORCH|RESIDENT_GB|OMP_|MIOPEN|GFX|TZ$)")

def args_lines(cmd):
    """The command one argument per line, a --flag and its value together, files with size and date."""
    out, i = [f"program: {cmd[0]}"], 1
    while i < len(cmd):
        a = cmd[i]
        if a.startswith("--") and i + 1 < len(cmd) and not cmd[i + 1].startswith("--"):
            v = cmd[i + 1]; i += 2
            out.append(f"  {a} {file_line(v) if os.path.isfile(v) else v}")
        else:
            out.append(f"  {file_line(a) if os.path.isfile(a) else a}"); i += 1
    return out

RETRY_WAIT = float(os.environ.get("RETRY_WAIT_SECONDS", "5"))      # lets the card's memory settle

REFUSED = 3                              # a helper's exit code for "this input can't work": trying again won't help

def run_logged(job, cmd, logfile, extra_env=None):
    """run_once, tried again when it fails: Settings -> Limits and retries. Only this step repeats, so what the job
    already made is kept. The failed try's log is kept as <name>.try1.log. Returns the last exit code."""
    most = max_attempts()
    for n in range(1, most + 1):
        rc = run_once(job, cmd, logfile, extra_env)
        if rc in (0, REFUSED) or job.get("cancel") or n == most: return rc
        base, ext = os.path.splitext(logfile); os.replace(logfile, f"{base}.try{n}{ext}")
        why = job["log"][-1] if job["log"] else f"exit code {rc}"
        with lock:
            job["retries"] = job.get("retries", 0) + 1
            job["stage"] = f"{job.get('step') or 'step'} › trying again ({n + 1} of {most})"; job["log"] = (job["log"] + [f"-- failed (exit code {rc}), trying again ({n + 1} of {most}) --"])[-40:]
            save()
        journal(job.get("dir"), "TRYING AGAIN", [f"try {n} of {most} failed: exit code {rc}", f"last line: {why}", f"its log:   {base}.try{n}{ext}"])
        log(f"'{job['name']}': {os.path.basename(logfile)} failed (exit {rc}), trying again ({n + 1} of {most})")
        until = time.time() + RETRY_WAIT
        while time.time() < until and not job.get("cancel"): time.sleep(0.2)
        if job.get("cancel"): return rc

def run_once(job, cmd, logfile, extra_env=None):
    """Run one model/helper process, streaming its output into `logfile` between headed sections:
    what it was handed, what it printed, and what it left behind. extra_env: tuned settings (tuning.py)."""
    cmd = [sys.executable if i == 0 and a == "python" else plat.real(a) for i, a in enumerate(cmd)]
    t0, started = time.time(), now()
    watch = {os.path.dirname(logfile), job.get("dir")}
    before = {os.path.join(w, f): os.path.getmtime(os.path.join(w, f)) for w in watch if w and os.path.isdir(w)
              for f in os.listdir(w) if os.path.isfile(os.path.join(w, f))}
    journal(job.get("dir"), "MODEL RUN START", [f"stage:   {job.get('stage')}", f"log:     {logfile}",
                                               f"command: {' '.join(cmd)}"])
    gname, ghow, _ = active_gpu_profile(); genv, xenv = gpu_env(job), extra_env or {}
    with open(logfile, "w") as lf:
        w = lambda *ls: (lf.write("".join(l + "\n" for l in ls)), lf.flush())
        w(f"{BAR} ASSET STUDIO RUN {BAR}  {started}",
          f"  job:     {job['id']}  {job['kind']}  {job['name']}",
          f"  by:      {job.get('user') or '(no user)'}   source: {job.get('source')}",
          f"  stage:   {job.get('stage')}  (step {job.get('step_i') or '?'} of {job.get('steps_total') or '?'})",
          f"  project: {job.get('dir')}", "",
          f"{BAR} HANDED TO THE MODEL {BAR}", *("  " + l for l in args_lines(cmd)),
          f"  working folder: {os.getcwd()}", "",
          f"{BAR} JOB SETTINGS {BAR}", *("  " + l for l in json.dumps(job.get("params", {}), indent=2, default=str).splitlines()), "",
          f"{BAR} JOB INPUT FILES {BAR}", *([f"  {k}: {file_line(v)}" for k, v in job.get("inputs", {}).items()] or ["  (none)"]), "",
          f"{BAR} ENVIRONMENT {BAR}", *(f"  {k}={v}" for k, v in sorted(os.environ.items()) if ENV_SHOWN.match(k)), "",
          f"{BAR} GPU PROFILE {BAR}", f"  {gname} ({ghow})", *(f"  {k}={v}" for k, v in sorted(genv.items())), "",
          *([f"{BAR} TUNED SETTINGS {BAR}", *(f"  {k}={v}" for k, v in sorted(xenv.items())), ""] if xenv else []),
          f"{BAR} FULL COMMAND {BAR}", "  " + " ".join(cmd), "",
          f"{BAR} MODEL OUTPUT {BAR}")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                start_new_session=True, env={**os.environ, **genv, **xenv})
        current["proc"] = proc; done = threading.Event()
        threading.Thread(target=rest_watch, args=(job, proc, done), daemon=True, name="rest").start()
        try:
            buf = ""
            while True:
                ch = proc.stdout.read(1)
                if not ch: break
                if ch in "\r\n":
                    line = buf.strip(); buf = ""
                    if not line: continue
                    if line.startswith("@@"):
                        try:
                            info = json.loads(line[2:]); set_substage(job, info)
                            lf.write(f"\n---- {info.get('stage')}" + (f" ({info['n']}/{info['of']})" if info.get("n") else "") + f" ----  {datetime.now():%T}\n")
                            if set(info) - {"stage", "n", "of", "at", "to"}: lf.write(line + "\n")       # what the step found out: boards.py reads it back from the log
                        except ValueError:
                            lf.write(line + "\n")
                        lf.flush(); continue
                    lf.write(line + "\n"); lf.flush()       # so the log can be read while it runs
                    m = re.search(r"(Sampling|Decoding)\S*:\s+(\d+)%", line) or re.search(r"\|\s*(\d+)/(\d+)\s*-\s*[\d.]+\s*(?:s/it|it/s)", line)     # (not the bar for loading the model: that one counts GB/s)
                    with lock:
                        if m and m.re.pattern.startswith("(Sampling"):
                            job["progress"] = int(m.group(2))
                        elif m:
                            job["progress"] = round(100 * int(m.group(1)) / max(1, int(m.group(2))))
                        if m: update_overall(job)
                        job["log"] = (job["log"] + [line[:300]])[-40:]
                else:
                    buf += ch
            rc = proc.wait()
        finally:                          # (the log can't be written, say): never leave it running next to the next job
            if proc.poll() is None:
                plat.kill_tree(proc, force=True)
                proc.wait()
            current["proc"] = None; done.set()
        made = sorted(p for w in watch if w and os.path.isdir(w) for p in (os.path.join(w, f) for f in os.listdir(w))
                      if os.path.isfile(p) and p != logfile and os.path.basename(p) != JOURNAL and before.get(p) != os.path.getmtime(p))
        secs = round(time.time() - t0)
        res = [f"exit code: {rc}" + ("  (cancelled)" if job.get("cancel") else "  (ok)" if rc == 0 else "  (FAILED)"),
               f"time:      {secs // 60}m {secs % 60}s", "files written or changed:"] + ([f"  {file_line(p)}" for p in made] or ["  (none)"])
        w("", f"{BAR} RESULT {BAR}  {now()}", *("  " + l for l in res))
    journal(job.get("dir"), "MODEL RUN END", [f"log:       {logfile}"] + res)
    return rc

scanning = threading.Lock()              # held while the watcher takes files out of the inbox
inflight = {"n": 0}                      # requests that change something (uploads...), counted by AuthMiddleware

def restart_for_update():
    """Called by the worker right after the update's job, so nothing is cut off; queued jobs carry on in the new version."""
    until = time.time() + 30             # let uploads finish (an agent's long wait can also be one: don't wait for ever)
    while inflight["n"] and time.time() < until: time.sleep(0.2)
    with scanning, lock:
        save(); log("restarting for the update")
        try: downloads.halt(); updater.restart()
        except OSError as e:
            log(f"couldn't restart: {e}"); updater.ready.clear()
            updater.status.update(phase="idle", error=f"couldn't restart by itself ({e}): restart {'the studio' if plat.NATIVE else 'the container'}"); downloads.start()

def queue_update(what, auto=False):
    """An update check or install as a job in the queue. None if one is already waiting or running."""
    with lock:
        if updater.ready.is_set() or pending_update(): return None
        for j in [j for j in state["jobs"] if j["kind"] == "update"]: state["jobs"].remove(j)      # only the latest one stays in the list
        name = {"check": "Check for updates", "now": "Update the studio", "switch": "Go back to the release"}[what]
        return add_job("update", safe_name(name), {"what": what, "auto": auto}, source="schedule" if auto else "ui", place=None)

def pending_update():
    return next((j for j in state["jobs"] if j["kind"] == "update" and j["status"] in ("queued", "running")), None)

def run_update(job):
    what = job["params"]["what"]
    job["result"] = updater.run(what != "check", force=what == "switch", auto=job["params"].get("auto", False), log=log,
                                step=lambda text: set_stage(job, text), stopped=lambda: bool(job.get("cancel")))
    journal(job["dir"], "RESULT", [job["result"]])
    if updater.ready.is_set(): job.pop("cancel", None)        # installed: too late to stop, the restart follows

def needs(job):
    """Models this job uses that aren't downloaded, in words."""
    cfg, p, k = config(), job["params"], job["kind"]
    use = {"t2i": [("t2i", m) for m in (default_t2i(p.get("models")) if k == "t2i" else p.get("models") or [])] if k in ("t2i", "material") else [],
           "i2m": [("i2m", m) for m in p.get("shape") or []] if k in ("3d", "3dmv") else [],
           "m2t": [("m2t", m) for m in p.get("texture") or []] if k in ("3d", "3dmv", "texture") else [],
           "audio": [("audio", p.get("profile"))] if k == "audio" else []}
    return [absent_text(sec, n, cfg) for l in use.values() for sec, n in l if absent(sec, n, cfg)]

def worker():
    """Runs the queue. Whatever goes wrong with one job, the next one gets its turn."""
    while True:
        try: work()
        except Exception as e:
            import traceback
            log(f"worker error: {e}\n{traceback.format_exc()}")
            with lock:
                j, current["job"] = current["job"], None
                if j and j["status"] == "running": j.update(status="failed", error=f"studio error: {e}", finished=now(), stage=None)
            try: save()
            except Exception as e2: log(f"the queue can't be saved: {e2}")
            time.sleep(1)

def paused():
    """Is the queue on pause right now? Called between jobs, so the time only starts once the queue has really stopped. (with lock)"""
    p = state.get("pause")
    if not p: return False
    if not p.get("since"):
        if any(j["id"] in p["after"] and j["status"] in ("queued", "running") for j in state["jobs"]): return False
        p["since"] = time.time(); save(); log("the queue is paused" + (f" for {p['minutes']} minutes" if p["minutes"] else ""))
    if p["minutes"] and time.time() >= p["since"] + p["minutes"] * 60:
        state["pause"] = None; save(); log("the pause is over"); return False
    return True

def pause_view():
    """The pause in words a page or an agent can use, or None. after: jobs that still run before it starts. (with lock)"""
    p = state.get("pause")
    if not p: return None
    left = None if not p["minutes"] else p["minutes"] * 60 if not p.get("since") else max(0, round(p["since"] + p["minutes"] * 60 - time.time()))
    return {"paused": bool(p.get("since")), "minutes": p["minutes"], "left": left, "by": p["by"], "at": p["at"],
            "after": 0 if p.get("since") else sum(j["status"] == "running" or j["status"] == "queued" and j["id"] in p["after"] for j in state["jobs"])}

def work():
    """One round of the queue: the next job, or a short wait when there is none."""
    if updater.ready.is_set(): restart_for_update()
    low = disk_low()
    if low and "disk" not in trouble: log(low)
    if low: trouble["disk"] = low
    else: trouble.pop("disk", None)
    with lock:
        stop = paused()                  # an update may still run: it doesn't use the graphics card
        job = None if low else next((j for j in state["jobs"] if j["status"] == "queued" and (not stop or j["kind"] == "update")), None)
        if job:
            job.update(status="running", started=now(), stage="starting", step=None, progress=None, step_i=0, sub_i=None, sub_n=None, sub_span=None, overall=0,
                       steps_total=plan_steps(job), weight={"plan": plan_weight(job), "past": 0, "now": 0}, error=None, log=[])
            [job.pop(k, None) for k in ("cancel", "retries", "resting", "rests", "rest_seconds")]
            current["job"] = job
            save()
    if not job:
        fan_set(None if state["fan"].get("auto_when_idle", True) else state["fan"]["percent"])
        wake.wait(5); wake.clear()
        return
    if job["kind"] != "update": fan_set(state["fan"]["percent"])
    log(f"start {job['kind']} '{job['name']}'")
    t0 = time.time()
    journal(job.get("dir"), "JOB STARTED", [f"id: {job['id']}", f"planned steps: {job.get('steps_total')}",
                                           f"queued: {job['created']}   started: {job['started']}"])
    try:
        gone = needs(job)
        if gone: raise RuntimeError("; ".join(gone))
        {"t2i": run_t2i, "texture": run_texture_job, "material": run_material, "audio": run_audio, "rip": boards.run_rip, "rig": packs.run_rig, "remesh": meshes.run_remesh, "export": packs.run_export, "update": run_update}.get(job["kind"], run_3d)(job)
        status, err = ("cancelled", None) if job.get("cancel") else ("done", None)
    except Exception as e:
        import traceback
        status, err = "failed", str(e)
        journal(job.get("dir"), "ERROR", traceback.format_exc().rstrip().splitlines())
    try: finish_project(job, status, err)
    except Exception as e:
        log(f"couldn't file away '{job['name']}': {e}")
        status, err = "failed" if status == "done" else status, err or f"the finished files couldn't be put in the library: {e}"
    secs = round(time.time() - t0)
    journal(job.get("dir"), f"JOB {status.upper()}", [f"time: {secs // 60}m {secs % 60}s"] + ([f"error: {err}"] if err else []) +
            ["outputs:"] + ([f"  {o.get('type')}: {o['path']}" + (f"  (working copy {o['work']})" if o.get("work") else "")
                             for o in job["outputs"]] or ["  (none)"]))
    with lock:
        job.update(status=status, error=err, finished=now(), stage=None); job.pop("interrupted", None)
        current["job"] = None
        save()
    log(f"{status} {job['kind']} '{job['name']}'" + (f": {err}" if err else ""))

# ---------------------------------------------------------------- folder watcher
def stable(paths, checks=3, gap=2.0):
    """True when every file keeps the same size and mtime across several checks."""
    def snap():
        try: return [(os.path.getsize(p), os.path.getmtime(p)) for p in paths]
        except OSError: return None
    first = snap()
    for _ in range(checks - 1):
        time.sleep(gap)
        if first is None or snap() != first: return False
    return first is not None

def take(paths, d):
    """Move input files out of the watched folder into the project's processing folder."""
    moved = {}
    for key, p in paths.items():
        moved[key] = transfer(p, os.path.join(d, os.path.basename(p)), "move", f"{key}: picked up from the inbox")
    return moved

def scan_t2i():
    files = sorted((os.path.join(T2I_IN, f) for f in os.listdir(T2I_IN) if f.lower().endswith(".txt")
                    and os.path.isfile(os.path.join(T2I_IN, f))), key=os.path.getmtime)
    for f in files:
        if not stable([f]): continue
        base = os.path.splitext(os.path.basename(f))[0]
        try:
            params = parse_prompt_file(open(f, encoding="utf-8").read())
        except Exception as e:
            with lock: name = unique_name(safe_name(base), "t2i")
            d = os.path.join(sdir("t2i", "failed"), name); os.makedirs(d)
            transfer(f, os.path.join(d, os.path.basename(f)), "move", "prompt file rejected → failed/")
            open(os.path.join(d, "error.txt"), "w").write(str(e) + "\n")
            log(f"rejected {f}: {e}"); continue
        kind = "material" if params.pop("material", False) else "t2i"
        name, d = new_project(kind, base)
        transfer(f, os.path.join(d, os.path.basename(f)), "move", "prompt file picked up from the inbox")
        add_job(kind, name, params, source="folder", folder=d)

def view_of(fname):
    m = re.fullmatch(r"(.+?)[_-](front|back|left|right|side)", os.path.splitext(fname)[0], re.I)
    if not m: return (None, None)
    return (m.group(1), {"side": "left"}.get(m.group(2).lower(), m.group(2).lower()))   # _side = facing left

def scan_hy3d():
    entries = [f for f in os.listdir(HY_IN) if f.lower().endswith(IMG_EXT) and os.path.isfile(os.path.join(HY_IN, f))]
    entries.sort(key=lambda f: os.path.getmtime(os.path.join(HY_IN, f)))
    seen = set()
    for f in entries:
        if f in seen: continue
        base, view = view_of(f)
        if view:
            members = {view_of(g)[1]: os.path.join(HY_IN, g) for g in entries if view_of(g)[0] == base}
            seen.update(os.path.basename(p) for p in members.values())
            if "front" not in members or "back" not in members:
                continue          # still arriving, or missing a required view: look again next pass
            newest = max(os.path.getmtime(p) for p in members.values())
            if time.time() - newest < SETTLE or not stable(list(members.values())):
                continue
            name, d = new_project("3dmv", base)
            add_job("3dmv", name, folder_params(), take(members, d), source="folder", folder=d)
        else:
            p = os.path.join(HY_IN, f)
            if time.time() - os.path.getmtime(p) < 5 or not stable([p]): continue
            name, d = new_project("3d", os.path.splitext(f)[0])
            add_job("3d", name, folder_params(), take({"image": p}, d), source="folder", folder=d)

def scan_texture():
    """inbox/textures: <name>.glb plus <name>_front.png (and optional _back/_left/_right). Waits for the
    front image; a model still without one after 10 minutes goes to failed/ with a note."""
    files = [f for f in os.listdir(TEX_IN) if os.path.isfile(os.path.join(TEX_IN, f))]
    for g in sorted((f for f in files if f.lower().endswith(".glb")), key=lambda f: os.path.getmtime(os.path.join(TEX_IN, f))):
        base = os.path.splitext(g)[0]
        if base.endswith("_high") and os.path.exists(os.path.join(TEX_IN, base[:-5] + ".glb")): continue
        members = {"mesh": os.path.join(TEX_IN, g)}
        if os.path.exists(os.path.join(TEX_IN, base + "_high.glb")): members["high"] = os.path.join(TEX_IN, base + "_high.glb")
        for f in files:
            b, v = view_of(f)
            if b == base and v and f.lower().endswith(IMG_EXT): members[v] = os.path.join(TEX_IN, f)
        newest = max(os.path.getmtime(p) for p in members.values())
        if "front" not in members:
            if time.time() - newest > 600:
                name, d = new_project("texture", base)
                take(members, d); transfer(d, os.path.join(sdir("texture", "failed"), name), "move", "no front reference → failed/")
                open(os.path.join(sdir("texture", "failed"), name, "error.txt"), "w").write(
                    f"no {base}_front image next to {g}: texturing needs at least a front reference\n")
            continue
        if time.time() - newest < SETTLE or not stable(list(members.values())): continue
        name, d = new_project("texture", base)
        moved = take(members, d); moved.pop("high", None)
        methods = [m for m in state.get("folder_texture") or ["project"] if m in tex_names()] or ["project"]
        add_job("texture", name, {"texture": methods, "mesh": moved.pop("mesh")}, moved, source="folder", folder=d)

def folder_params():
    names = tex_names()
    t = [m for m in state.get("folder_texture", config()["m2t"].get("default_folder", [])) if m in names]
    return {"texture": t} if t else {}

def watcher():
    while True:
        for fn in (scan_t2i, scan_hy3d, scan_texture):
            try:
                with scanning: fn()
            except Exception as e: log(f"watcher error in {fn.__name__}: {e}")
        if "save" in trouble: save()
        time.sleep(POLL)

# ---------------------------------------------------------------- accounts
import auth

PUBLIC = {"/login", "/api/login", "/api/logout", "/api/health", "/favicon.ico"}
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}

class AuthMiddleware:
    """Works out who is calling (API key, X-User from the allow list, session cookie, then LAN
    auto-login) before any route runs, and puts the name in auth.current for the route to check."""
    def __init__(self, app): self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http": return await self.app(scope, receive, send)
        req = Request(scope)
        ip = auth.client_ip(req.client.host if req.client else "", req.headers)
        host = req.headers.get("host", "")
        bearer = req.headers.get("authorization", "")
        key = bearer[7:].strip() if bearer.lower().startswith("bearer ") else req.headers.get("x-api-key", "").strip()
        user, how = None, None
        if scope["path"] == "/file" and req.method in ("GET", "HEAD") and req.query_params.get("sig"):      # a link from /api/link: it is the permission
            q = req.query_params
            if not link_ok(q.get("path", ""), q.get("exp", ""), q["sig"]): return await self.deny(scope, receive, send, 403, "this download link has expired: ask for a new one")
            return await self.app(scope, receive, send)
        internal = req.headers.get("x-studio-internal")
        if internal and secrets.compare_digest(internal, auth.INTERNAL):
            # a tool of the built-in MCP server (/mcp) calling the API in-process for the user it already identified
            user, how, ip = req.headers.get("x-studio-user"), req.headers.get("x-studio-how", "mcp"), req.headers.get("x-studio-ip", ip)
            if user not in auth.store()["users"] or auth.store()["users"][user].get("disabled"):
                return await self.deny(scope, receive, send, 401, "that user no longer exists or is disabled")
        elif key:
            user, how = auth.key_user(key), "api key"
            if not user: return await self.deny(scope, receive, send, 401, "API key not valid, or API access is off for its user")
        elif req.headers.get("x-user"):
            user, how = auth.keyless_user(req.headers["x-user"], ip, host), "api (no key)"
            if not user: return await self.deny(scope, receive, send, 401,
                "X-User without a key works only for a user whose API access is on with no key set, from an address on the allow list")
        else:
            user = auth.session_user(req.cookies.get(auth.COOKIE)); how = "session" if user else None
            if not user and not req.cookies.get(auth.NOAUTO):
                user = auth.auto_user(ip, host); how = "auto-login" if user else None
            # a cookie or the caller's address is sent by the browser whatever page asks: refuse other sites
            if user and req.method in UNSAFE:
                origin = req.headers.get("origin", "")
                fwd = req.headers.get("x-forwarded-host", "")
                if req.headers.get("sec-fetch-site") == "cross-site" or \
                   (origin and origin.split("://", 1)[-1] not in (host, fwd)):
                    return await self.deny(scope, receive, send, 403, "request from another site refused")
        path = scope["path"]
        if not user and path not in PUBLIC:
            if req.method == "GET" and not path.startswith(("/api/", "/file", "/mcp")) and path not in ("/openapi.json",):
                nxt = path + (("?" + scope["query_string"].decode()) if scope.get("query_string") else "")
                return await RedirectResponse("/login?next=" + urllib.parse.quote(nxt), 303)(scope, receive, send)
            return await self.deny(scope, receive, send, 401, "sign in first" if not path.startswith("/mcp") else
                "send your API key: Authorization: Bearer as_... (Settings > My account > API access)")
        scope.setdefault("state", {}).update(as_user=user, as_how=how, as_ip=ip)   # for the MCP tools (see mount_mcp)
        t1, t2 = auth.current.set(user), auth.request_info.set({"ip": ip, "how": how, "host": host})
        changes = req.method in UNSAFE; inflight["n"] += changes          # (one event loop: no lock needed)
        try: await self.app(scope, receive, send)
        finally: inflight["n"] -= changes; auth.current.reset(t1); auth.request_info.reset(t2)

    async def deny(self, scope, receive, send, code, msg):
        hdr = {"WWW-Authenticate": 'Bearer realm="asset-studio"'} if code == 401 else None
        await JSONResponse({"detail": msg}, code, headers=hdr)(scope, receive, send)

LINK_KEY, LINK_SECONDS = secrets.token_bytes(32), 3600        # (a restart ends every link)
def link_sig(path, exp): return hmac.new(LINK_KEY, f"{exp}\n{path}".encode(), hashlib.sha256).hexdigest()
def link_ok(path, exp, sig):
    return exp.isascii() and exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(link_sig(path, exp).encode(), sig.encode())

def require(perm):
    if not auth.can(perm): raise HTTPException(403, f"{auth.current.get() or 'you'}: no permission ({perm})")

def may_touch(job):
    """Your own jobs, or anyone's with Queue manager."""
    return auth.can("queue") or (job.get("user") and job.get("user") == auth.current.get())

def need_gen(t2i=(), i2m=(), m2t=(), audio=(), material=False):
    """403 naming every model this request would use that the caller isn't allowed."""
    want = [f"gen.3d.t2i.{m}" for m in t2i] + [f"gen.3d.i2m.{m}" for m in i2m] + \
           [f"gen.3d.m2t.{m}" for m in m2t] + [f"gen.audio.{m}" for m in audio] + (["gen.3d.material"] if material else [])
    miss = [w for w in dict.fromkeys(want) if not auth.can(w)]
    if miss: raise HTTPException(403, "not allowed for " + (auth.current.get() or "you") + ": " +
                                 ", ".join(m.split(".", 2)[-1] for m in miss))
    cfg = config()
    gone = [absent_text(sec, n, cfg) for sec, l in (("t2i", t2i), ("i2m", i2m), ("m2t", m2t), ("audio", audio)) for n in dict.fromkeys(l) if absent(sec, n, cfg)]
    if gone: raise HTTPException(409, "; ".join(gone))

def default_t2i(models):
    c = config()["t2i"]
    m = models or present("t2i", c.get("default_models", list(c["profiles"])))
    return present("t2i", list(c["profiles"])) if m == ["all"] else m

def default_shapes(shapes, kind):
    if shapes: return shapes
    have = present("i2m", list(shape_profiles(kind))); return [n for n in config()["i2m"].get(f"default_{kind}") or [] if n in have] or have[:1]

def edit_models():
    """The image models that can edit pictures: all of them, unless a profile says "edit": false."""
    return [k for k, v in config()["t2i"]["profiles"].items() if v.get("edit", True)]

def readable(path):
    """A file under the studio folder, but never the system folder (queue state, auth.json)."""
    return inside(path, [ROOT]) and not inside(path, [DATA, os.path.join(ROOT, "system")])

# ---------------------------------------------------------------- API
app = FastAPI(title="Asset Studio", version=updater.file_version())
app.add_middleware(AuthMiddleware)

class T2IReq(BaseModel):
    prompt: str
    style: str = ""                             # a style preset (GET /api/state: styles)
    character: str = ""                         # a saved character, by name or id (GET /api/characters); klein 4B and 9B only
    consistency: bool = False                   # with a character or a turnaround: add the consistency LoRA (klein 9B)
    name: str = ""
    models: list[str] = []
    count: int = 1
    seed: int = -1
    width: int = Field(1024, ge=64, le=4096)
    height: int = Field(1024, ge=64, le=4096)
    steps: int | None = None
    cfg: float | None = None
    front: bool = False
    then3d: bool = False
    turnaround: bool = False
    views_only: bool = False                    # with a turnaround: stop after the front, side and back pictures
    shape: list[str] = []
    steps3d: int | None = None
    texture: list[str] = []
    tex_prompt: str = ""
    faces3d: str = ""
    height3d: str = ""
    tune: dict = {}                             # see tuning.py; GET /api/tuning lists what can be set
    folder: str = ""                            # the library folder for the results (GET /api/folders)

class MaterialReq(BaseModel):
    prompt: str
    name: str = ""
    models: list[str] = []
    seed: int = -1
    width: int | None = None
    height: int | None = None
    normal_strength: float | None = None
    front: bool = False
    tune: dict = {}
    folder: str = ""                            # the library folder for the results (GET /api/folders)

class AudioReq(BaseModel):
    profile: str
    prompt: str
    name: str = ""
    lyrics: str = ""
    seconds: float | None = None
    voice: str = ""
    seed: int = -1
    count: int = 1
    steps: int | None = None
    front: bool = False
    tune: dict = {}
    folder: str = ""                            # the library folder for the results (GET /api/folders)

class DeleteReq(BaseModel):
    path: str

class Reorder(BaseModel):
    ids: list[str]

class Pause(BaseModel):
    top: bool = True                 # yes: before the next job. no: after the jobs that are waiting now
    minutes: int | None = Field(None, ge=1, le=10080)   # none: until someone resumes it
    cancel_current: bool = False

class Fan(BaseModel):
    percent: int
    auto_when_idle: bool = True
    control: bool | None = None      # false: the studio never touches the fan, something else looks after it; none: as it was

class Send3D(BaseModel):
    path: str
    shape: list[str] = []
    steps: int | None = None
    front: bool = False
    texture: list[str] = []
    tex_prompt: str = ""
    faces: str = ""
    height: str = ""
    tune: dict = {}
    folder: str = ""                            # the library folder for the results (GET /api/folders)

class TexReq(BaseModel):
    path: str
    texture: list[str]
    tex_prompt: str = ""
    front: bool = False
    height: str | None = None
    tune: dict = {}
    folder: str = ""                            # the library folder for the results (GET /api/folders)

class AreaReq(BaseModel):
    path: str                                   # the textured model the brush was used on (as shown)
    points: list[list[float]] = []              # [x, y, z, radius] in that file's coordinates; empty = whole model
    bounds: list[list[float]] | None = None     # [[min x, y, z], [max x, y, z]] of that file, to map the points
    prompt: str = ""
    strength: float = 0.6
    method: str = ""                            # a repaint profile (klein, qwen); default: the first one
    angles: int = 0                             # most camera angles to paint (0 = 3 for an area, 6 for the whole model)
    tune: dict = {}                             # m2t settings of the method: steps, cfg, sampler, seed
    picks: list[list] = []                      # [view, x, y, radius]: a spot in a preview view (agents), added to points
    folder: str = ""                            # the library folder for the results (GET /api/folders)

class FolderTex(BaseModel):
    texture: list[str]

def tex_params(methods, prompt=""):
    m = [x.strip() for x in methods if x and x.strip()]
    bad = [x for x in m if x not in tex_names()]
    if bad: raise HTTPException(400, f"unknown texture method(s): {', '.join(bad)}")
    return ({"texture": m} | ({"tex_prompt": prompt.strip()} if prompt.strip() else {})) if m else {}

def tune_params(tune, *sections):
    """{"tune": ...} for a job's params, checked, keeping only the sections this kind of job uses."""
    try: t = tuning.clean(tune, config(), auth.can("system"))
    except PermissionError as e: raise HTTPException(403, str(e))
    except ValueError as e: raise HTTPException(400, str(e))
    t = {k: v for k, v in t.items() if k in sections}
    return {"tune": t} if t else {}
AFTER_IMAGE = ("i2m", "m2t", "finish", "gpu")

def take_off_list(j):
    """Take a job off the job list. While it still has result files it's only hidden: the results, their
    history and retexturing (which needs the job's reference images) all read the job. Call with the lock held."""
    if any(os.path.isfile(o["path"]) for o in j["outputs"]): j["cleared"] = True; j["log"] = []
    else: state["jobs"].remove(j)

def find(jid):
    j = next((j for j in state["jobs"] if j["id"] == jid), None)
    if not j: raise HTTPException(404, "no such job")
    return j

def inside(path, roots):
    rp = os.path.realpath(path)
    return any(plat.under(rp, os.path.realpath(r)) for r in roots)

def script(name): return FileResponse(here("static", name), media_type="text/javascript", headers={"Cache-Control": "no-cache"})
@app.get("/boards.js")
def boards_js(): return script("boards.js")
@app.get("/folders.js")
def folders_js(): return script("folders.js")
@app.get("/crop.js")
def crop_js(): return script("crop.js")

@app.get("/find.js")
def find_js(): return script("find.js")
@app.get("/look.js")
def look_js(): return script("look.js")
@app.get("/tags.js")
def tags_js(): return script("tags.js")
@app.get("/jobs.js")
def jobs_js(): return script("jobs.js")
@app.get("/pause.js")
def pause_js(): return script("pause.js")
@app.get("/select.js")
def select_js(): return script("select.js")
@app.get("/export.js")
def export_js(): return script("export.js")

@app.get("/", response_class=HTMLResponse)
def index():
    return open(here("static", "index.html")).read()

def md_to_html(md):
    """Small Markdown converter for IDEAS.md: headings, lists, quotes, tables, rules, bold, code, links."""
    import html as H
    def inline(s):
        s = H.escape(s, quote=False)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', s)
        return s
    def slug(t):
        return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", t.lower()).strip())
    out, para, lst, quote, table = [], [], None, [], []
    def flush():
        nonlocal lst
        if para: out.append("<p>" + inline(" ".join(para)) + "</p>"); para.clear()
        if lst: out.append(f"</{lst}>"); lst = None
        if quote: out.append("<blockquote>" + inline(" ".join(quote)) + "</blockquote>"); quote.clear()
        if table:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table if not re.match(r"^\|[\s|:-]+\|$", r.strip())]
            out.append("<table><tr>" + "".join(f"<th>{inline(c)}</th>" for c in rows[0]) + "</tr>" +
                       "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:]) + "</table>")
            table.clear()
    for line in md.splitlines():
        s = line.strip()
        m = re.match(r"^(#{1,6})\s+(.*)", s)
        if not s: flush()
        elif m:
            flush(); n, t = len(m.group(1)), m.group(2)
            out.append(f'<h{n} id="{slug(t)}">{inline(t)}</h{n}>')
        elif s == "---": flush(); out.append("<hr>")
        elif s.startswith("|"): table.append(s)
        elif s.startswith(">"): quote.append(s.lstrip("> "))
        elif re.match(r"^([-*]|\d+\.)\s", s):
            kind = "ol" if s[0].isdigit() else "ul"
            if lst != kind: flush(); out.append(f"<{kind}>"); lst = kind
            out.append("<li>" + inline(re.sub(r"^([-*]|\d+\.)\s+", "", s)) + "</li>")
        else:
            if lst or table: flush()
            para.append(s)
    flush()
    return "\n".join(out)

def check_config(cfg):
    """Problems that would break jobs; an empty list means config.json is safe to save."""
    errs = []
    if not isinstance(cfg, dict): return ["the top level must be an object { ... }"]
    for sec in ("t2i", "i2m", "m2t"):
        if not isinstance(cfg.get(sec), dict): errs.append(f"missing section '{sec}'"); continue
        prof = cfg[sec].get("profiles")
        if not isinstance(prof, dict) or not prof: errs.append(f"{sec}: needs at least one profile"); continue
        for name, p in prof.items():
            if not isinstance(p, dict): errs.append(f"{sec}.{name}: must be an object"); continue
            if sec == "m2t":
                if p.get("method") not in ("project", "hunyuan-paint", "repaint", "views"):
                    errs.append(f"m2t.{name}: method must be project, hunyuan-paint, repaint or views")
                if p.get("offload", "model") not in ("model", "sequential", "none"):
                    errs.append(f"m2t.{name}: offload must be model, sequential or none")
                if not isinstance(p.get("min_free_gb", 0), (int, float)):
                    errs.append(f"m2t.{name}: min_free_gb must be a number")
                if p.get("use_refs", "all") not in ("all", "front", "none"):
                    errs.append(f"m2t.{name}: use_refs must be all, front or none")
                if p.get("method") == "repaint" and p.get("t2i", name) not in cfg["t2i"].get("profiles", {}):
                    errs.append(f"m2t.{name}: t2i profile '{p.get('t2i', name)}' doesn't exist")
            errs += tuning.check_profile(sec, name, p)
            if sec == "i2m" and p.get("input", "single") not in ("single", "views"):
                errs.append(f"i2m.{name}: input must be single or views")
    for name, p in ((cfg.get("audio") or {}).get("profiles") or {}).items():
        errs += tuning.check_profile("audio", name, p) if isinstance(p, dict) else [f"audio.{name}: must be an object"]
    g = cfg.get("gpu") or {}
    profs = g.get("profiles") or DEFAULT_GPU["profiles"]
    if g.get("profile", "auto") not in ("auto", *profs):
        errs.append(f"gpu.profile must be auto or one of: {', '.join(profs)}")
    for where, d in [*((f"gpu.profiles.{n}", p) for n, p in profs.items()), ("gpu.overrides", g.get("overrides") or {})]:
        if not isinstance(d, dict): errs.append(f"{where} must be an object"); continue
        for k, v in d.items():
            if k.startswith("_") or k in ("vram_gb", "verified", "description"): continue
            if k not in GPU_KEYS: errs.append(f"{where}: unknown setting {k} (known: {', '.join(GPU_KEYS)})"); continue
            _, t, ok = GPU_KEYS[k]
            if t is str and not isinstance(v, str) or t is not str and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
                errs.append(f"{where}.{k} must be {'text' if t is str else 'a number, 0 or more'}")
            elif ok and v not in ok:
                errs.append(f"{where}.{k} must be one of {', '.join(map(str, ok))}")
    n = (cfg.get("system") or {}).get("max_attempts", 2)
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 10: errs.append("system.max_attempts must be a whole number from 1 to 10")
    n = (cfg.get("system") or {}).get("bin_days", 30)
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 3650: errs.append("system.bin_days must be a whole number of days, 0 to keep everything")
    least = (cfg.get("system") or {}).get("min_free_disk_gb", 0)
    if not isinstance(least, (int, float)) or isinstance(least, bool) or least < 0: errs.append("system.min_free_disk_gb must be a number, 0 or more")
    hot, cool = ((cfg.get("system") or {}).get(k, v) for k, v in (("rest_at_c", 0), ("rest_until_c", 62)))
    if any(not isinstance(x, (int, float)) or isinstance(x, bool) for x in (hot, cool)) or hot and not 50 <= hot <= 110 or not 30 <= cool <= 105 or hot and cool > hot - 5:
        errs.append("system.rest_at_c must be 0 (never) or 50 to 110 degrees, and system.rest_until_c at least 5 degrees lower (30 or more)")
    extra = (cfg.get("system") or {}).get("free_ram_extra_gb", 0)
    if not isinstance(extra, (int, float)) or isinstance(extra, bool) or extra < 0:
        errs.append("system.free_ram_extra_gb must be a number, 0 or more")
    return errs + styles.problems(cfg.get("styles"))

@app.get("/api/config")
def api_config_get():
    require("system"); rev = config_rev()
    name, how, s = active_gpu_profile()
    c = config()
    if "gpu" not in c: c = {**c, "gpu": DEFAULT_GPU}     # older config files: show the GPU page with the built-in profiles
    # defaults: sections config.json may leave out. Shown on the page, written to the file only once changed.
    return {"config": c, "rev": rev, "path": CONFIG, "gpu_active": {"profile": name, "how": how, "settings": s}, "gpu_fields": tuning.GPU,
            "fields": tunable(c, lambda perm: True, True, own=False),
            "in_defaults": tuning.IN_DEFAULTS,
            "defaults": {"finish": DEFAULT_FINISH, "material": DEFAULT_MATERIAL, "turnaround": DEFAULT_TURNAROUND, "system": DEFAULT_SYSTEM, "styles": styles.DEFAULT}}

def tunable(c, can, hw, own=True):
    """Every tunable field per section and profile, with the value it has now; own=False: the value it falls back to
    when config.json doesn't set it (what the Settings page shows as the default)."""
    gs = active_gpu_profile()[2]; common = c["t2i"].get("defaults", {})
    img = lambda n: {**common, **(c["t2i"]["profiles"].get(n) or {}).get("defaults", {})}
    def values(sec, name, p):           # where the value comes from, first one wins
        mine = [(p.get("defaults") or {}) if sec in tuning.IN_DEFAULTS else p] if own else []
        if sec == "t2i": return mine + [common]
        if sec != "m2t": return mine
        pbr = "paintpbr" in p.get("paint_model", "")
        return mine + [img(p.get("t2i", name)) if p.get("method") == "repaint" else {},
                       {"size": gs.get("texture_size"), "offload": gs.get("paint20_offload")} | ({"attn_mb": gs.get("paint21_attn_mb")} if pbr else {})]
    role = lambda sec, k: f"gen.audio.{k}" if sec == "audio" else f"gen.3d.{sec}.{k}"
    out = {sec: {k: tuning.with_defaults([f for f in fields(p) if hw or not f.get("hw")], *values(sec, k, p))
                 for k, p in ((c.get(sec) or {}).get("profiles") or {}).items() if can(role(sec, k))}
           for sec, fields in tuning.PROFILES.items()}
    single = {"turnaround": turnaround_cfg(), "finish": finish_cfg(), "material": material_cfg(), "gpu": gs} if own else \
             {"turnaround": DEFAULT_TURNAROUND, "finish": DEFAULT_FINISH, "material": DEFAULT_MATERIAL, "gpu": gs}
    return out | {sec: tuning.with_defaults(f, single[sec]) if sec != "gpu" or hw else [] for sec, f in tuning.SINGLE.items()}

@app.get("/api/tuning")
def api_tuning():
    """What a job's `tune` can set, for the models this user may use, with the value each has now."""
    return tunable(config(), auth.can, auth.can("system"))

class ConfigBody(BaseModel):
    config: dict
    rev: str | None = None            # `rev` of the answer this was made from: refused if the file has changed since

def config_rev():
    try:
        with config_file, open(CONFIG, "rb") as f: return hashlib.sha256(f.read()).hexdigest()[:16]
    except OSError: return ""

def write_config(cfg, why):
    """Replace config.json, keeping the previous one as config.json.bak. Call with the lock held."""
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False); f.write("\n")
    with config_file:
        if os.path.exists(CONFIG): shutil.copy2(CONFIG, CONFIG + ".bak")
        os.replace(tmp, CONFIG)
    log(f"config.json saved: {why} (previous copy: config.json.bak)")

@app.put("/api/config")
def api_config_put(body: ConfigBody):
    require("system")
    errs = check_config(body.config)
    if errs: raise HTTPException(400, "; ".join(errs))
    with lock:
        if body.rev is not None and body.rev != config_rev():
            raise HTTPException(409, "config.json has changed since this page was opened, for example because a model finished downloading. Reload, and make your change again.")
        write_config(body.config, "from the Settings page")
    return {"ok": True}

@app.get("/settings", response_class=HTMLResponse)
def settings_page():
    return open(here("static", "settings.html")).read()

# ---- updates (updater.py): System administrators only, since an update is new code
def update_info():
    """updater.info(), plus where the update's job is in the queue."""
    u = updater.info()
    with lock:
        j = pending_update()
        if j and j["status"] == "queued":
            before = state["jobs"][:state["jobs"].index(j)]
            u |= {"phase": "queued", "ahead": sum(x["status"] in ("queued", "running") for x in before)}
    return u

class UpdateSettings(BaseModel):
    auto: bool
    channel: str                      # stable | nightly | branch
    branch: str = ""                  # branch: which one

@app.get("/api/update")
def api_update():
    require("system")
    return update_info()

@app.get("/api/update/branches")
def api_update_branches():
    """What Settings offers to follow. Only reads the names; checks and installs are jobs."""
    require("system")
    try: return {"branches": updater.branches()}
    except updater.UpdateError as e: raise HTTPException(502, str(e))

@app.put("/api/update")
def api_update_settings(r: UpdateSettings):
    require("system")
    if r.channel not in ("stable", "nightly", "branch"): raise HTTPException(400, "channel must be stable, nightly or branch")
    was = updater.read(); branch = r.branch if r.channel == "branch" else was["branch"]
    moved = r.channel != was["channel"] or branch != was["branch"]
    if r.channel == "branch" and moved:
        try: known = updater.branches()
        except updater.UpdateError as e: raise HTTPException(502, str(e))
        if branch not in known: raise HTTPException(400, f"no branch named {branch[:100]!r} in {updater.REPO}")
    updater.write(auto=r.auto, channel=r.channel, branch=branch, **({"latest": None, "checked": None} if moved else {}))
    if r.auto and (not was["auto"] or moved): queue_update("now", auto=True)
    return update_info()

@app.post("/api/update/{what}")
def api_update_run(what: str):
    """Queue a job. check: only look. now: look, and install what's newer. switch: also go back to an older release."""
    require("system")
    if what not in ("check", "now", "switch"): raise HTTPException(404)
    j = queue_update(what)
    if not j: raise HTTPException(409, "an update is already in the queue")
    return {"ok": True, "job": j["id"]}

@app.get("/ideas", response_class=HTMLResponse)
def ideas():
    path = os.path.join(CONFIG_DIR, "IDEAS.md")
    body = md_to_html(open(path, encoding="utf-8").read()) if os.path.exists(path) else "<p>IDEAS.md not found.</p>"
    return open(here("static", "ideas.html")).read().replace("<!--BODY-->", body)

def audio_info():
    try:
        return {k: {"description": v.get("description", ""), "mode": v.get("mode", "sfx"),
                    "voices": v.get("voices", []), "defaults": v.get("defaults", {})}
                for k, v in audio_profiles().items()}
    except Exception:
        return {}

@app.get("/api/state")
def api_state():
    with lock:
        cfg, tex, shapes, err, repaint, gone = {}, {}, {}, None, [], {}
        defaults, edits, dshape, fin, grow = [], [], {}, {}, {"models": [], "get": ""}
        try:
            c = config()
            f = finish_cfg(); fin = {"faces": f.get("faces"), "height": f.get("height")}
            for sec in ("t2i", "i2m", "m2t", "audio"):
                for k in (c.get(sec) or {}).get("profiles") or {}:
                    if auth.can(f"gen.audio.{k}" if sec == "audio" else f"gen.3d.{sec}.{k}") and absent(sec, k, c): gone[f"{sec}.{k}"] = absent_text(sec, k, c)
            ok = lambda sec, k: auth.can(f"gen.3d.{sec}.{k}") and f"{sec}.{k}" not in gone   # only the models this user may use, and that are here
            cfg = {k: v.get("description", "") for k, v in c["t2i"]["profiles"].items() if ok("t2i", k)}
            defaults = [m for m in c["t2i"].get("default_models", list(cfg)) if m in cfg]
            edits = [m for m in edit_models() if m in cfg]
            grow = extend_models(c); grow = {"models": [m for m in grow[0] if m in cfg], "get": grow[1]}
            chars = {"list": [characters.view(x) for x in characters.every()] if characters.can_use() else [], "models": [m for m in characters.models(c) if m in cfg], "lora": [m for m in characters.lora_models(c) if m in cfg]}
            tex = {k: v.get("description", "") for k, v in c["m2t"]["profiles"].items() if ok("m2t", k)}
            repaint = [k for k, v in c["m2t"]["profiles"].items() if v.get("method") == "repaint" and k in tex]
            shapes = {k: {"description": v.get("description", ""), "input": v.get("input", "single")}
                      for k, v in c["i2m"]["profiles"].items() if ok("i2m", k)}
            dshape = {"single": [s for s in c["i2m"].get("default_single", []) if s in shapes],
                      "views": [s for s in c["i2m"].get("default_views", []) if s in shapes]}
        except Exception as e:
            err = f"config.json: {e}"
        return {"pause": pause_view(), "utc_offset": int(datetime.now().astimezone().utcoffset().total_seconds() // 60), "jobs": state["jobs"], "folders": state["folders"], "fan": state["fan"], "gpu": gpu_stats(), "host": host_stats() | disk_stats(), "trouble": list(trouble.values()), "no_3d": plat.NO_3D_TEXT if plat.NO_3D else None, "not_downloaded": gone, "profiles": cfg,
                "default_models": defaults, "edit_models": edits, "extend": grow, "characters": chars, "folder_texture": state.get("folder_texture", []),
                "tex_methods": tex, "repaint_methods": repaint, "shapes": shapes, "default_shapes": dshape, "config_error": err,
                "finish": fin, "material_model": material_cfg()["model"], "rip_model": boards.cfg()["model"], "build": updater.BUILD, "styles": {k: v.get("description", "") for k, v in styles.cfg().items()} if not err else {}, "audio": {k: v for k, v in audio_info().items() if auth.can(f"gen.audio.{k}") and f"audio.{k}" not in gone},
                "me": me(), "exports": meshes.exports(), "can_remesh": meshes.can_remesh(), "finders": boards.finders(), "first": not err and setup.first(c), "bin": len(trash.mine()), "bin_days": trash.days()}

@app.post("/api/t2i")
def api_t2i(r: T2IReq):
    if not r.prompt.strip(): raise HTTPException(400, "empty prompt")
    place = library.check(r.folder)
    who = characters.find(r.character) if r.character.strip() else None
    if who:
        can = characters.models(); r.models = r.models or [m for m in default_t2i([]) if m in can] or present("t2i", can)[:1]
        if bad := [m for m in default_t2i(r.models) if m not in can] or not r.models:
            raise HTTPException(400, "a saved character needs FLUX.2 klein 4B or 9B" + (f", not {', '.join(bad)}" if isinstance(bad, list) else ""))
    if r.consistency:
        if not (who or r.turnaround): raise HTTPException(400, "the consistency LoRA needs a character or a turnaround to work from")
        characters.check_lora(default_t2i(r.models))
    shapes = [x for x in r.shape if x in shape_profiles("views")] if r.turnaround else r.shape    # a turnaround builds from a view set
    if r.views_only and not r.turnaround: raise HTTPException(400, "views_only goes with turnaround")
    if r.views_only: r.then3d, r.texture, r.shape, shapes = False, [], [], []
    made = r.then3d or r.texture or r.shape or (r.turnaround and not r.views_only)
    if made:
        tex = r.texture or (turnaround_cfg().get("texture", []) if r.turnaround else [])
        need_gen(t2i=default_t2i(r.models), i2m=default_shapes(shapes, "views" if r.turnaround else "single"), m2t=tex)
    else:
        need_gen(t2i=default_t2i(r.models))
    r.front = r.front and auth.can("queue")
    try: styled = styles.apply(r.style, " ".join(r.prompt.split()))
    except ValueError as e: raise HTTPException(400, str(e))
    params = styled | {"models": r.models, "count": max(1, min(16, r.count)), "seed": r.seed, "width": r.width, "height": r.height}
    if r.steps: params["steps"] = r.steps
    if r.cfg: params["cfg"] = r.cfg
    params.update(tune_params(r.tune, "t2i", "turnaround"))
    if r.turnaround: params["turnaround"] = True
    if r.views_only: params["views_only"] = True
    if who: params["character"] = {"name": who["name"], "notes": who["notes"], "count": len(who["pictures"])}
    if r.consistency: params["consistency"] = True
    if made:
        try: check_shapes(shapes, "views" if r.turnaround else "single")
        except ValueError as e: raise HTTPException(400, str(e))
        params["then3d"] = ({"steps": r.steps3d} if r.steps3d else {}) | tex_params(r.texture, r.tex_prompt) \
            | ({"shape": shapes} if shapes else {}) | finish_params(r.faces3d, r.height3d) \
            | tune_params(r.tune, *AFTER_IMAGE)
    base = safe_name(r.name or " ".join(r.prompt.split()[:5]), "prompt")
    name, d = new_project("t2i", base)
    try:
        open(os.path.join(d, name + ".txt"), "w").write(r.prompt.strip() + "\n")
        pics = {f"character{i}": transfer(f, os.path.join(d, f"character{i}.png"), why=f"picture {i} of {who['name']}") for i, f in enumerate(who["pictures"], 1)} if who else {}
        return add_job("t2i", name, params, pics, front=r.front, folder=d, place=place)
    except Exception: shutil.rmtree(d, ignore_errors=True); raise

class TurnReq(BaseModel):
    path: str                                   # the picture to use as the front view
    prompt: str = ""                            # what the picture doesn't show, e.g. "a long braid down the back"
    name: str = ""
    models: list[str] = []
    seed: int = -1
    front: bool = False
    then3d: bool = False                        # also build a 3D model from the views
    subject: str = ""                           # "building": other wording, and the front is drawn again: straight on, whole, on a base
    keep_front: bool = False                    # with a building: use the picture as the front as it is
    sign: str = ""                              # with a building: none | picture (a banner or symbol, no words) | words
    sign_words: str = ""                        # the exact words on its sign: image models make up letters otherwise
    front_notes: str = ""                       # with a building: what glows on its front and in which colour; not told to the side and back
    shape: list[str] = []
    texture: list[str] = []
    tex_prompt: str = ""
    faces: str = ""
    height: str = ""
    tune: dict = {}
    folder: str = ""

def views_params(r):
    """The checked 3D settings of a request that builds from a view set."""
    shapes = [x for x in r.shape if x in shape_profiles("views")]
    need_gen(i2m=default_shapes(shapes, "views"), m2t=r.texture or turnaround_cfg().get("texture", []))
    try: check_shapes(shapes, "views")
    except ValueError as e: raise HTTPException(400, str(e))
    return tex_params(r.texture, r.tex_prompt) | ({"shape": shapes} if shapes else {}) | finish_params(r.faces, r.height) | tune_params(r.tune, *AFTER_IMAGE)

@app.post("/api/turnaround")
def api_turnaround(r: TurnReq):
    """Draw the side and back of what a picture shows, keeping that picture as the front."""
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(400, "that image is gone")
    if r.subject not in ("", "building"): raise HTTPException(400, "subject is building, or empty for anything else")
    words = " ".join(r.sign_words.replace('"', "").split()); sign = r.sign or ("words" if words else "none")
    if r.subject and sign not in ("none", "picture", "words"): raise HTTPException(400, "sign is none, picture or words")
    if r.subject and sign == "words" and not 0 < len(words) <= 60: raise HTTPException(400, "say what the sign reads, in at most 60 characters")
    can = edit_models(); models = r.models or [m for m in default_t2i([]) if m in can] or present("t2i", can)[:1]
    if bad := [m for m in models if m not in can] or not models:
        raise HTTPException(400, "a turnaround from a picture needs an image model that can edit" + (f", not {', '.join(bad)}" if isinstance(bad, list) else ""))
    need_gen(t2i=models); then = views_params(r) if r.then3d else None
    place = library.where(r.folder, r.path); ref = boards.ref_of(r.path)
    stem = os.path.splitext(os.path.basename(r.path))[0]
    name, d = new_project("t2i", safe_name(r.name or (ref["name"] if ref else stem) + "-turnaround", "turnaround"))
    try:
        # some room round it: a ripped piece fills its picture, and a side view can be wider
        with Image.open(r.path) as im: im = ImageOps.exif_transpose(im).convert("RGBA")
        if im.getextrema()[3][0] < 200:
            pad = round(max(im.size) * 0.06); page = Image.new("RGBA", (max(im.width, im.height // 2) + 2 * pad, max(im.height, im.width // 2) + 2 * pad), (255, 255, 255, 255))
            page.alpha_composite(im, ((page.width - im.width) // 2, (page.height - im.height) // 2)); im = page
        buf = io.BytesIO(); im.save(buf, "PNG"); buf.seek(0)
        front = os.path.join(d, "front.png"); w, h = edit_picture(buf, front, os.path.basename(r.path), None, True)
        journal(d, "FILE TRANSFER", ["what:  front view of a turnaround", f"from:  {r.path}", f"to:    {file_line(front)}"])
        params = {"prompt": " ".join(r.prompt.split()), "models": models, "count": 1, "seed": r.seed, "width": w, "height": h, "turnaround": True, "from_image": True} \
            | tune_params(r.tune, "t2i", "turnaround") | ({"views_only": True} if then is None else {"then3d": then}) \
            | ({"subject": r.subject, "keep_front": r.keep_front, "sign": sign, "front_notes": r.front_notes.strip()[:400]} | ({"sign_words": words} if sign == "words" else {}) if r.subject else {})
        j = add_job("t2i", name, params, {"front": front}, front=r.front and auth.can("queue"), parent=job_that_made(r.path), folder=d, place=place)
    except HTTPException: shutil.rmtree(d, ignore_errors=True); raise
    except Exception as e: shutil.rmtree(d, ignore_errors=True); raise HTTPException(400, f"can't use that picture: {e}")
    if ref:
        with lock: j["board"] = ref; save()
    return j

class ExtendReq(BaseModel):
    path: str                                   # the picture to extend; it is kept
    left: float = 0                             # how much to add on each side, as a share of the picture's width or height
    right: float = 0
    top: float = 0
    bottom: float = 0
    note: str = ""                              # what the new part shows (optional)
    name: str = ""
    models: list[str] = []
    count: int = 1
    seed: int = -1
    front: bool = False
    folder: str = ""

@app.post("/api/extend")
def api_extend(r: ExtendReq):
    """Extend a picture past its edges (outpainting). The original's own pixels are kept, except for a thin strip at the join."""
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(400, "that image is gone")
    can, get = extend_models(); models = r.models or can[:1]
    if not can and get: raise HTTPException(409, f"extending pictures needs a small add-on that isn't downloaded: get {get} in Settings -> Models, or run  {catalog.GET} {get}")
    if not can: raise HTTPException(400, "extending pictures needs FLUX.2 klein 4B")
    if bad := [m for m in models if m not in can]: raise HTTPException(400, f"can't extend with {', '.join(bad)} (have: {', '.join(can)})")
    by = {s: round(getattr(r, s), 4) for s in extend.SIDES}
    if not all(0 <= v <= extend.MOST for v in by.values()): raise HTTPException(400, f"each side can grow by 0 to {extend.MOST:g} times the picture")
    if max(by.values()) < 0.02: raise HTTPException(400, "choose at least one side to extend")
    if (1 + by["left"] + by["right"]) * (1 + by["top"] + by["bottom"]) > extend.TIMES + 1e-3: raise HTTPException(400, f"that is more than {extend.TIMES:g} times the picture: extend it in steps")
    need_gen(t2i=models); place = library.where(r.folder, r.path); ref = boards.ref_of(r.path)
    name, d = new_project("t2i", safe_name(r.name or (ref["name"] if ref else os.path.splitext(os.path.basename(r.path))[0]) + "-extended", "extended"))
    try:
        im = extend.load(r.path, clear=True)
        if im.width * im.height > boards.MAX_PIXELS: raise HTTPException(400, f"over {boards.MAX_PIXELS // 10**6} megapixels")
        if min(im.size) < 64: raise HTTPException(400, "that picture is too small to extend")
        w, h = extend.plan(*im.size, by)["work"]
        if max(w, h) > 3.2 * min(w, h): raise HTTPException(400, "the result would be too long and narrow for the image model")
        f = os.path.join(d, "image.png"); im.save(f)
        journal(d, "FILE TRANSFER", ["what:  picture to extend", f"from:  {r.path}", f"to:    {file_line(f)}"])
        params = {"prompt": " ".join(r.note.split())[:500], "models": models, "count": max(1, min(16, r.count)), "seed": r.seed, "extend": by}
        return add_job("t2i", name, params, {"image": f}, front=r.front and auth.can("queue"), parent=job_that_made(r.path), folder=d, place=place)
    except HTTPException: shutil.rmtree(d, ignore_errors=True); raise
    except Exception as e: shutil.rmtree(d, ignore_errors=True); raise HTTPException(400, f"can't use that picture: {e}")

class Turn3D(BaseModel):
    path: str                                   # any picture of the turnaround
    shape: list[str] = []
    texture: list[str] = []
    tex_prompt: str = ""
    faces: str = ""
    height: str = ""
    tune: dict = {}

@app.post("/api/turnaround/3d")
def api_turnaround_3d(r: Turn3D):
    """Build a 3D model from the pictures of a finished turnaround."""
    with lock:
        j = next((j for j in state["jobs"] if (j["params"] or {}).get("turnaround") and any(o.get("path") == r.path for o in j["outputs"])), None)
        o = j and next(o for o in j["outputs"] if o.get("path") == r.path)
        views = {x["view"]: x["path"] for x in j["outputs"] if x.get("view") and x.get("model") == o.get("model") and os.path.isfile(x["path"])} if j else {}
    if not j: raise HTTPException(400, "not a picture of a turnaround")
    if j["status"] in ("queued", "running"): raise HTTPException(400, "the turnaround is still being drawn")
    if not {"front", "back"} <= set(views): raise HTTPException(400, "the front or the back of this turnaround was deleted")
    then = views_params(r); then.setdefault("texture", turnaround_cfg().get("texture") or [])
    return views_to_3d(j, o["model"], views, then)

MAX_EDIT = 4                                    # pictures one edit can use; each one needs more memory

@app.post("/api/edit")
def api_edit(prompt: str = Form(...), files: list[UploadFile] = File([]), paths: str = Form(""), models: str = Form(""),
             name: str = Form(""), count: int = Form(1), seed: int = Form(-1), size: str = Form(""), front: str = Form(""),
             tune: str = Form(""), folder: str = Form(""), consistency: str = Form("")):
    """Change a picture (image 1) as the prompt says; images 2 to 4 are extra references. `paths` is a JSON list with one
    entry per picture, in order: a studio path, or "" for the next uploaded file (left out = just the files).
    size: WIDTHxHEIGHT, or empty for the shape of image 1. consistency: "1" adds the consistency LoRA (klein 9B). The result is a new image; the original is kept."""
    if not prompt.strip(): raise HTTPException(400, "say what to change")
    try: order = json.loads(paths) if paths.strip() else [""] * len(files); tuned = json.loads(tune) if tune.strip() else {}
    except json.JSONDecodeError: raise HTTPException(400, "paths and tune must be JSON")
    if not isinstance(order, list) or not all(isinstance(x, str) for x in order): raise HTTPException(400, "paths must be a list of texts")
    if order.count("") != len(files): raise HTTPException(400, 'paths needs one "" for each uploaded file')
    if not 1 <= len(order) <= MAX_EDIT: raise HTTPException(400, f"an edit takes 1 to {MAX_EDIT} pictures")
    m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", size.strip())
    if size.strip() and not (m and all(256 <= int(v) <= 2048 for v in m.groups())): raise HTTPException(400, "size must look like 1024x1024, from 256 to 2048")
    for x in order:
        if x and not (readable(x) and os.path.isfile(x)): raise HTTPException(400, "one of those images is gone")
    can, want = edit_models(), [x.strip() for x in models.split(",") if x.strip()]
    chosen = want or [x for x in default_t2i([]) if x in can]
    bad = [x for x in chosen if x not in can]
    if bad or not chosen: raise HTTPException(400, f"can't edit with {', '.join(bad) or 'the default models'} (have: {', '.join(can) or 'none'})")
    need_gen(t2i=chosen)
    if consistency == "1": characters.check_lora(chosen)
    first = next((x for x in order if x), "")
    place = library.where(folder, first) if first else library.check(folder)
    params = {"prompt": " ".join(prompt.split()), "models": chosen, "count": max(1, min(16, count)), "seed": seed, "edit": True} | tune_params(tuned, "t2i") | ({"consistency": True} if consistency == "1" else {})
    pname, d = new_project("t2i", safe_name(name or " ".join(prompt.split()[:5]), "edit"))
    try:
        inputs, up = {}, iter(files)
        for i, x in enumerate(order, 1):
            f = None if x else next(up)
            inputs[f"image{i}"] = out = os.path.join(d, f"image{i}.png")
            wh = edit_picture(x or f.file, out, x and os.path.basename(x) or f.filename, tuple(map(int, m.groups())) if m else None, i == 1)
            if i == 1: params["width"], params["height"] = wh
            journal(d, "FILE TRANSFER", [f"what:  picture {i} to edit", f"from:  {x or f.filename}", f"to:    {file_line(out)}"])
        open(os.path.join(d, pname + ".txt"), "w").write(prompt.strip() + "\n")
        return add_job("t2i", pname, params, inputs, front=front == "1" and auth.can("queue"), parent=first and job_that_made(first) or None, folder=d, place=place)
    except Exception: shutil.rmtree(d, ignore_errors=True); raise

def edit_picture(src, out, name, size, main):
    """Save a picture the way image models take it: upright, on white, about a megapixel. For the picture being changed (main)
    returns the size to draw: the one asked for, or its own shape in multiples of 32 (what every model accepts)."""
    try:
        im = Image.open(src)
        if im.width * im.height > boards.MAX_PIXELS: raise HTTPException(400, f"{name}: over {boards.MAX_PIXELS // 10**6} megapixels")
        im = ImageOps.exif_transpose(im).convert("RGBA")
    except HTTPException: raise
    except Exception: raise HTTPException(400, f"{name}: not a picture the studio can read (use JPEG, PNG or WebP)")
    if min(im.size) < 16: raise HTTPException(400, f"{name}: too small")
    page = Image.new("RGBA", im.size, (255, 255, 255, 255)); page.alpha_composite(im); im = page.convert("RGB")
    k = (1024 * 1024 / (im.width * im.height)) ** 0.5
    if main and not size:
        r = min(3.0, max(1 / 3, im.width / im.height))
        size = tuple(max(256, round(1024 * v / 32) * 32) for v in (r ** 0.5, r ** -0.5))
        # the same pixels as the result, so nothing shifts; only very long pictures keep their own shape
        im = im.resize(size, Image.LANCZOS) if abs(im.width / im.height - r) < 1e-6 else im.resize([max(16, round(v * k)) for v in im.size], Image.LANCZOS)
    elif k < 1: im = im.resize([max(16, round(v * k)) for v in im.size], Image.LANCZOS)
    im.save(out)
    return size

@app.post("/api/audio")
def api_audio(r: AudioReq):
    if not r.prompt.strip(): raise HTTPException(400, "empty prompt")
    place = library.check(r.folder)
    if r.profile not in audio_profiles(): raise HTTPException(400, f"unknown audio profile: {r.profile}")
    need_gen(audio=[r.profile]); r.front = r.front and auth.can("queue")
    params = {"profile": r.profile, "prompt": r.prompt.strip(), "seed": r.seed, "count": max(1, min(8, r.count))}
    for k in ("lyrics", "seconds", "voice", "steps"):
        if getattr(r, k): params[k] = getattr(r, k).strip() if isinstance(getattr(r, k), str) else getattr(r, k)
    params.update(tune_params(r.tune, "audio"))
    name, d = new_project("audio", safe_name(r.name or " ".join(r.prompt.split()[:5]), "audio"))
    open(os.path.join(d, name + ".txt"), "w").write(r.prompt.strip() + ("\n\n" + r.lyrics.strip() if r.lyrics.strip() else "") + "\n")
    return add_job("audio", name, params, front=r.front, folder=d, place=place)

@app.post("/api/material")
def api_material(r: MaterialReq):
    if not r.prompt.strip(): raise HTTPException(400, "empty prompt")
    place = library.check(r.folder)
    need_gen(t2i=r.models or [material_cfg()["model"]], material=True); r.front = r.front and auth.can("queue")
    params = {"prompt": " ".join(r.prompt.split()), "models": r.models, "seed": r.seed}
    for k in ("width", "height", "normal_strength"):
        if getattr(r, k): params[k] = getattr(r, k)
    params.update(tune_params(r.tune, "t2i", "material"))
    name, d = new_project("material", safe_name(r.name or " ".join(r.prompt.split()[:4]), "material"))
    open(os.path.join(d, name + ".txt"), "w").write(r.prompt.strip() + "\n")
    return add_job("material", name, params, front=r.front, folder=d, place=place)

@app.post("/api/material/photo")
def api_material_photo(file: UploadFile | None = File(None), path: str = Form(""), area: str = Form(""), size: int = Form(0), tile: str = Form("1"),
                       even: str = Form("1"), name: str = Form(""), front: str = Form(""), tune: str = Form(""), folder: str = Form("")):
    """A material from a photo or a picture made here: `file`, or `path` of a picture in the studio. The colour image is the picture's own pixels.
    area: the square to use, "x,y,w,h" in shares of the upright picture from 0 to 1 (empty = the largest square in the middle).
    size: 512, 1024 or 2048 pixels (0 = what suits the picture). tile: "0" when it already tiles. even: "0" keeps the light as it is."""
    need_gen(material=True)
    if bool(file) == bool(path): raise HTTPException(400, "give a picture: a file or the path of one in the studio")
    if path and not (readable(path) and os.path.isfile(path)): raise HTTPException(400, "that image is gone")
    if size not in (0, 512, 1024, 2048): raise HTTPException(400, "size is 512, 1024 or 2048 (0 = what suits the picture)")
    try: tuned = json.loads(tune) if tune.strip() else {}
    except json.JSONDecodeError: raise HTTPException(400, "tune must be JSON")
    place = library.where(folder, path) if path else library.check(folder)
    label = os.path.basename(path) if path else os.path.basename((file.filename or "photo").replace("\\", "/"))
    im = square_of(path or file.file, label, area)
    params = {"photo": label, "size": size, "tile": tile == "1", "even": even == "1", "models": []} | tune_params(tuned, "material")
    pname, d = new_project("material", safe_name(name or os.path.splitext(label)[0], "material"))
    try:
        im.save(inp := os.path.join(d, "photo.png"))
        j = add_job("material", pname, params, {"image": inp}, front=front == "1" and auth.can("queue"), parent=path and job_that_made(path) or None, folder=d, place=place)
    except Exception: shutil.rmtree(d, ignore_errors=True); raise
    if path and (ref := boards.ref_of(path)):
        with lock: j["board"] = ref; save()
    return j

def square_of(src, name, area):
    """The chosen square of a picture, upright, at most 4096 pixels wide."""
    try:
        im = Image.open(src)
        if im.width * im.height > boards.MAX_PIXELS: raise HTTPException(400, f"{name}: over {boards.MAX_PIXELS // 10**6} megapixels")
        im = ImageOps.exif_transpose(im).convert("RGBA")
    except HTTPException: raise
    except Exception: raise HTTPException(400, f"{name}: not a picture the studio can read (use JPEG, PNG or WebP)")
    W, H = im.size
    if area.strip():
        try: x, y, w, h = (float(v) for v in area.split(","))
        except ValueError: raise HTTPException(400, 'area must look like "0.1,0.2,0.5,0.5": x, y, width, height')
        if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1 and x + w <= 1.001 and y + h <= 1.001): raise HTTPException(400, "that area is outside the picture")
        if abs(w * W - h * H) > 0.02 * max(w * W, h * H) + 2: raise HTTPException(400, "the area has to be square")
        side = min(round(w * W), W, H); left, top = min(round(x * W), W - side), min(round(y * H), H - side)
    else: side = min(W, H); left, top = (W - side) // 2, (H - side) // 2
    if side < 128: raise HTTPException(400, f"that area is only {side} pixels wide: choose at least 128")
    im = im.crop((left, top, left + side, top + side))
    if im.getextrema()[3][0] < 200: raise HTTPException(400, "part of that area is see-through: choose an area inside the object")
    im = im.convert("RGB")
    return im.resize((4096, 4096), Image.LANCZOS) if side > 4096 else im

@app.post("/api/3d")
async def api_3d(files: list[UploadFile] = File(...), views: str = Form(""), name: str = Form(""),
                 steps: str = Form(""), front: str = Form(""), texture: str = Form(""), tex_prompt: str = Form(""),
                 shape: str = Form(""), seed: str = Form(""), faces: str = Form(""), height: str = Form(""),
                 tune: str = Form(""), folder: str = Form("")):
    """One file = single image. Several = a view set; `views` lists the view for each file in order
    (comma separated), otherwise the view is read from each filename's _front/_back/... suffix."""
    vlist = [v.strip().lower() for v in views.split(",")] if views else []
    place = library.check(folder)
    multi = len(files) > 1 or bool(vlist and vlist[0])
    need_gen(i2m=default_shapes([x.strip() for x in shape.split(",") if x.strip()], "views" if multi else "single"),
             m2t=[x.strip() for x in texture.split(",") if x.strip()])
    if not auth.can("queue"): front = ""
    try: tuned = tune_params(json.loads(tune) if tune.strip() else {}, *AFTER_IMAGE)
    except json.JSONDecodeError: raise HTTPException(400, "tune must be JSON")
    first = safe_name(files[0].filename or "image.png", "image.png")
    if name.strip(): base = name
    elif len(files) == 1 and not (vlist and vlist[0]) and not view_of(first)[1]: base = os.path.splitext(first)[0]
    else: base = view_of(first)[0] or os.path.splitext(first)[0] or "views"
    pname, d = new_project("3d", base)
    saved = []
    for i, f in enumerate(files):
        fn = safe_name(f.filename or f"image{i}.png", f"image{i}.png")
        p = os.path.join(d, fn)
        with open(p, "wb") as o: shutil.copyfileobj(f.file, o)
        journal(d, "FILE TRANSFER", [f"what:  image uploaded from the browser/API" + (f" by {auth.current.get()}" if auth.current.get() else ""),
                                     f"from:  {f.filename}", f"to:    {file_line(p)}"])
        saved.append((vlist[i] if i < len(vlist) and vlist[i] else view_of(fn)[1], p, fn))
    params = {"steps": int(steps)} if steps.strip() else {}
    params.update(tex_params(texture.split(","), tex_prompt))
    params.update(finish_params(faces, height)); params.update(tuned)
    def reject(msg): shutil.rmtree(d, ignore_errors=True); raise HTTPException(400, msg)
    if seed.strip(): params["seed"] = int(seed)
    shapes = [x.strip() for x in shape.split(",") if x.strip()]
    # one file is a single image even when its name ends in _front/_back/...: only an explicit view list
    # (the UI's view-set boxes) makes one file a view set, which then fails the front+back check below
    single = len(saved) == 1 and not (vlist and vlist[0])
    if shapes:
        try: check_shapes(shapes, "single" if single else "views")
        except ValueError as e: reject(str(e))
        params["shape"] = shapes
    if single:
        return add_job("3d", pname, params, {"image": saved[0][1]}, front=front == "1", folder=d, place=place)
    inputs = {}
    for v, p, fn in saved:
        if v not in VIEWS: reject(f"{fn}: can't tell which view this is")
        if v in inputs: reject(f"two images for the {v} view")
        inputs[v] = p
    if "front" not in inputs or "back" not in inputs:
        reject("a view set needs at least a front and a back image")
    return add_job("3dmv", pname, params, inputs, front=front == "1", folder=d, place=place)

def image_to_3d(path, params, front=False, source="ui", after=None, parent=None, place=""):
    ref = boards.ref_of(path)                # a ripped piece: its own name, not that of the take's file
    name, d = new_project("3d", ref["name"] if ref else os.path.splitext(os.path.basename(path))[0])
    p = transfer(path, d, why="image sent on to image → 3D")
    return add_job("3d", name, params, {"image": p}, source=source, front=front, after=after,
                   parent=parent or after or job_that_made(path), folder=d, place=place)

@app.post("/api/send3d")
def api_send3d(r: Send3D):
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(400, "not a generated image")
    place = library.where(r.folder, r.path)
    need_gen(i2m=default_shapes(r.shape, "single"), m2t=r.texture); r.front = r.front and auth.can("queue")
    params = ({"steps": r.steps} if r.steps else {}) | tex_params(r.texture, r.tex_prompt) | finish_params(r.faces, r.height) \
        | tune_params(r.tune, *AFTER_IMAGE)
    if r.shape:
        try: params["shape"] = check_shapes(r.shape, "single")
        except ValueError as e: raise HTTPException(400, str(e))
    j = image_to_3d(r.path, params, front=r.front, place=place)
    ref = boards.ref_of(r.path)              # from an asset ripping board: its page lists the models made from it
    if ref:
        with lock: j["board"] = ref; save()
    return j

def bare_mesh(j, o):
    """The untextured model that a job's textured output `o` was painted on."""
    return j["params"].get("mesh") or next((x.get("work") or x["path"] for x in j["outputs"]
                                            if x.get("type") == "model" and not x.get("method")), None)

@app.post("/api/texture")
def api_texture(r: TexReq):
    """Texture (or repaint) a model with the reference images of the job that made it. A textured
    model is repainted from its untextured base mesh, so textures never stack; the result is a new
    file next to the old one."""
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(400, "not a generated model")
    place = library.where(r.folder, r.path)
    need_gen(m2t=r.texture); r.front = r.front and auth.can("queue")
    params = tex_params(r.texture, r.tex_prompt)
    if not params: raise HTTPException(400, "pick at least one texture method")
    params.update(tune_params(r.tune, "m2t", "finish", "gpu"))
    hit = lambda o: r.path in (o["path"], o.get("work"), o.get("final"))
    with lock:
        src = next((j for j in state["jobs"] if any(hit(o) for o in j["outputs"])), None)
    if not src: raise HTTPException(400, "can't find the job that made this model (its reference images are needed)")
    if any(hit(o) and o.get("rigged") for o in src["outputs"]): raise HTTPException(400, "texture the model first, then rig it: texturing would lose the bones")
    refs = refs_for(src)
    if "front" not in refs: raise HTTPException(400, "add a picture of this model first: texturing copies its colours from one")
    if not all(os.path.exists(f) for f in refs.values()): raise HTTPException(400, "the reference images are gone")
    entry = next(o for o in src["outputs"] if hit(o))
    mesh = entry.get("work") or entry["path"]     # the unfinished working copy (finishing moves and scales it)
    if entry.get("method") or src["kind"] == "remesh":     # textured: go back to the bare mesh it was made from
        mesh = bare_mesh(src, entry)
        if not mesh or not os.path.isfile(mesh): raise HTTPException(400, "the untextured base model is gone")
    if src["kind"] == "remesh" or src["params"].get("keep_mesh"): params["keep_mesh"] = True
    name, d = new_project("texture", os.path.splitext(os.path.basename(mesh))[0])
    params["mesh"] = transfer(mesh, os.path.join(d, name + ".glb"), why=f"untextured model from job {src['id']}")
    high = os.path.splitext(mesh)[0] + "_high.glb"
    if os.path.exists(high): transfer(high, os.path.join(d, name + "_high.glb"), why="full-detail model (for the normal map)")
    if r.height is not None: params.update(finish_params("", r.height))
    elif "height" in src["params"]: params["height"] = src["params"]["height"]
    refs = {v: transfer(f, os.path.join(d, f"{name}_{v}{os.path.splitext(f)[1]}"), why=f"{v} reference image from job {src['id']}") for v, f in refs.items()}
    return add_job("texture", name, params, refs, front=r.front, parent=src["id"], folder=d, place=place)

@app.post("/api/repaint-area")
def api_repaint_area(r: AreaReq):
    """Repaint the brushed part of a textured model (or refine all of it) with a repaint profile, guided by
    the reference images of the job that made it. Starts from this texture: the result is a new file."""
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(400, "not a generated model")
    place = library.where(r.folder, r.path)
    m2t = config()["m2t"]["profiles"]
    methods = [k for k, v in m2t.items() if v.get("method") == "repaint"]
    method = r.method or next((m for m in methods if auth.can(f"gen.3d.m2t.{m}")), methods[0] if methods else "")
    if method not in methods: raise HTTPException(400, f"'{method}' is not a repaint profile (have: {', '.join(methods) or 'none'})")
    need_gen(m2t=[method])
    tuned = tune_params(r.tune, "m2t")
    if any(len(p) != 4 for p in r.points): raise HTTPException(400, "each point is [x, y, z, radius]")
    if area_picks(r): raise HTTPException(400, "some picks miss the model: check them with the preview first")
    if r.points and not r.bounds: r.bounds = shown_bounds(r.path)     # an agent: points in the file's own space
    hit = lambda o: r.path in (o["path"], o.get("work"), o.get("final"))
    with lock:
        src = next((j for j in state["jobs"] if any(hit(o) for o in j["outputs"])), None)
    if not src: raise HTTPException(400, "can't find the job that made this model (its reference images are needed)")
    entry = next(o for o in src["outputs"] if hit(o))
    if not entry.get("method"): raise HTTPException(400, "texture the model first: area repaint changes an existing texture")
    start = entry.get("work") or entry["path"]   # the unfinished copy: the texture and UVs as painted
    if not os.path.isfile(start): raise HTTPException(400, "the textured model's working copy is gone")
    refs = refs_for(src)
    if not all(os.path.exists(f) for f in refs.values()): raise HTTPException(400, "the reference images are gone")
    name, d = new_project("texture", os.path.splitext(os.path.basename(start))[0] + "_area")
    params = {"texture": [method], "mesh": transfer(start, os.path.join(d, name + ".glb"), why=f"textured model to repaint, from job {src['id']}"),
              "start": True, "strength": min(max(r.strength, 0.1), 1.0)}
    if r.angles: params["angles"] = max(1, min(24, r.angles))
    params.update(tuned)
    if r.prompt.strip(): params["tex_prompt"] = r.prompt.strip()
    if r.points:
        params["area"] = os.path.join(d, name + "_area.json")
        with open(params["area"], "w") as f: json.dump({"points": r.points, "bounds": r.bounds}, f)
    high = entry.get("high") or os.path.splitext(start)[0] + "_high.glb"
    if high and os.path.exists(high): transfer(high, os.path.join(d, name + "_high.glb"), why="full-detail model (for the normal map)")
    if "height" in src["params"]: params["height"] = src["params"]["height"]
    refs = {v: transfer(f, os.path.join(d, f"{name}_{v}{os.path.splitext(f)[1]}"), why=f"{v} reference image from job {src['id']}") for v, f in refs.items()}
    return add_job("texture", name, params, refs, parent=src["id"], folder=d, place=place)

@app.post("/api/repaint-area/preview")
def api_repaint_area_preview(r: AreaReq):
    """Dry run of /api/repaint-area: the texels the job would repaint, tinted red on a copy of the model the
    job starts from (same mapping and weights as texture3d.py), plus a UV mask. Nothing is queued."""
    import areamask
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(400, "not a generated model")
    if any(len(p) != 4 for p in r.points): raise HTTPException(400, "each point is [x, y, z, radius]")
    missed = area_picks(r)
    bounds = r.bounds or (shown_bounds(r.path) if r.points else None)
    hit = lambda o: r.path in (o["path"], o.get("work"), o.get("final"))
    with lock:
        src = next((j for j in state["jobs"] if any(hit(o) for o in j["outputs"])), None)
    entry = next((o for o in src["outputs"] if hit(o)), None) if src else None
    start = (entry.get("work") or entry["path"]) if entry else r.path   # a loose file: preview on itself
    if not os.path.isfile(start): raise HTTPException(400, "the textured model's working copy is gone")
    d = os.path.join(ROOT, "texture", "preview"); os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):                      # previews are throwaway: keep the last hour's
        try:
            if time.time() - os.path.getmtime(os.path.join(d, f)) > 3600: os.remove(os.path.join(d, f))
        except OSError: pass
    out = os.path.join(d, "area_" + uuid.uuid4().hex[:8])
    area = {"points": r.points} | ({"bounds": bounds} if bounds else {})
    try: stats = areamask.preview(start, area, out)
    except ValueError as e: raise HTTPException(400, str(e))
    if start != r.path: stats["bounds"] = shown_bounds(r.path)   # points are given in the shown file's space
    return stats | {"model": out + ".glb", "mask": out + "_mask.png", "views": out + "_views.png",
                    "points_used": r.points, "picks_missed": missed}

def area_picks(r):
    """Turn an agent's picks (spots in the preview's views) into brush points on the shown file, as clicks would."""
    if not r.picks: return []
    import areamask, trimesh
    if any(len(p) != 4 for p in r.picks): raise HTTPException(400, "each pick is [view, x, y, radius]")
    try: pts, missed = areamask.pick_points(trimesh.load(r.path, force="mesh", process=False), r.picks)
    except ValueError as e: raise HTTPException(400, str(e))
    r.points = list(r.points) + pts
    return missed

def shown_bounds(path):
    """[[min xyz], [max xyz]] of a model file: brush points from an agent are in this file's coordinates."""
    import trimesh
    return trimesh.load(path, force="mesh", process=False).bounds.round(5).tolist()

@app.post("/api/folder-texture")
def api_folder_texture(r: FolderTex):
    require("system")
    with lock:
        names = tex_names()
        state["folder_texture"] = [m for m in r.texture if m in names]; save()
    return {"folder_texture": state["folder_texture"]}

@app.post("/api/reorder")
def api_reorder(r: Reorder):
    require("queue")
    with lock:
        byid = {j["id"]: j for j in state["jobs"]}
        queued = [byid[i] for i in r.ids if i in byid and byid[i]["status"] == "queued"]
        rest = [j for j in state["jobs"] if j not in queued]
        # running/finished jobs keep their places; queued ones take the new order
        state["jobs"] = [j for j in rest if j["status"] != "queued"] + queued + [j for j in rest if j["status"] == "queued"]
        save()
    return {"ok": True}

@app.get("/api/queue/pause")
def api_pause_state():
    with lock: return {"pause": pause_view()}

@app.post("/api/queue/pause")
def api_pause(r: Pause):
    """Pause the queue. Asking again replaces the pause, and its time starts again."""
    require("queue")
    with lock:
        state["pause"] = {"minutes": r.minutes, "by": auth.current.get(), "at": now(), "since": None,
                          "after": [] if r.top else [j["id"] for j in state["jobs"] if j["status"] in ("queued", "running") and j["kind"] != "update"]}
        job = current["job"]; stop = job if r.cancel_current and job and job["kind"] != "update" else None
        if not job and not state["pause"]["after"]: paused()      # nothing to wait for: it starts now
        save()
        if stop: api_cancel(stop["id"])
        log(f"{state['pause']['by']} pauses the queue" + (f" for {r.minutes} minutes" if r.minutes else "") + ("" if r.top else ", after the waiting jobs"))
        out = {"pause": pause_view(), "cancelled": stop and stop["id"]}
    wake.set()
    return out

@app.post("/api/queue/resume")
def api_resume():
    require("queue")
    with lock:
        was = bool(state.get("pause")); state["pause"] = None; save()
        if was: log(f"{auth.current.get()} resumes the queue")
    wake.set()
    return {"ok": True, "was_paused": was}

def job_that_made(path):
    with lock:
        return next((j["id"] for j in state["jobs"] if any(o.get("path") == path for o in j["outputs"])), None)

def parent_of(j, by_out, by_name):
    """The job this one was made from: the recorded link, or (older jobs) worked out from file paths."""
    if j.get("parent"): return j["parent"]
    src = j.get("source") or ""
    if src.startswith("pipeline:"): return src.split(":", 1)[1]
    if j["kind"] == "texture" and j["params"].get("mesh"): return by_out.get(j["params"]["mesh"])
    img = j["inputs"].get("image")
    if j["kind"] == "3d" and img and "inputs" in plat.parts(img)[:-1]:   # sent from an image: the copy keeps the file name
        cands = by_name.get(os.path.basename(img), [])
        cands = [c for c in cands if c["created"] <= j["created"]]
        if cands: return max(cands, key=lambda c: c["created"])["id"]
    return None

@app.get("/api/jobs/{jid}/history")
def api_history(jid: str):
    """The whole family of a job: walk up to the job everything started from, then down through
    every job made from it (3D models from an image, textures and repaints from a model)."""
    with lock: jobs = [dict(j) for j in state["jobs"]]
    ids = {j["id"]: j for j in jobs}
    if jid not in ids: raise HTTPException(404, "no such job")
    by_out, by_name = {}, {}
    for j in jobs:
        for o in j["outputs"]:
            by_out.setdefault(o["path"], j["id"])
            if j["kind"] == "t2i": by_name.setdefault(os.path.basename(o["path"]), []).append(j)
    par = {j["id"]: parent_of(j, by_out, by_name) for j in jobs}
    par = {k: v for k, v in par.items() if v in ids and v != k}
    root, seen = jid, {jid}
    while root in par and par[root] not in seen: root = par[root]; seen.add(root)
    kids = {}
    for k, v in par.items(): kids.setdefault(v, []).append(k)
    def node(i, depth=0):
        j = ids[i]
        return {"id": i, "kind": j["kind"], "name": j["name"], "status": j["status"], "created": j["created"],
                "finished": j.get("finished"), "error": j.get("error"), "params": j["params"],
                "inputs": j["inputs"], "outputs": j["outputs"], "current": i == jid,
                "children": [node(c, depth + 1) for c in sorted(kids.get(i, []), key=lambda c: ids[c]["created"])]
                if depth < 20 else []}
    return node(root)

@app.post("/api/jobs/{jid}/cancel")
def api_cancel(jid: str):
    with lock:
        j = find(jid)
        if not may_touch(j): raise HTTPException(403, "not your job (needs Queue manager)")
        if j["status"] == "queued":
            j["status"] = "cancelled"
            try: finish_project(j, "cancelled", None)
            except Exception as e: log(f"couldn't file away '{j['name']}': {e}")
        elif j["status"] == "running":
            j["cancel"] = True
            if (proc := current["proc"]):
                plat.kill_tree(proc); plat.hold(proc, False)        # a job that rests can't end before it is let go
        save()
    return {"ok": True}

@app.post("/api/jobs/{jid}/retry")
def api_retry(jid: str):
    with lock:
        j = find(jid)
        if not may_touch(j): raise HTTPException(403, "not your job (needs Queue manager)")
        if j["kind"] == "update":
            require("system")
            if pending_update(): raise HTTPException(409, "an update is already in the queue")
        if j["status"] in ("failed", "cancelled"):
            if j.get("dir") and os.path.isdir(j["dir"]) and not plat.under(j["dir"], sdir(j["kind"], "processing")):
                for o in j["outputs"]:          # copies already in the library from the failed run
                    if o.get("work") and os.path.isfile(o["path"]): os.remove(o["path"])
                move_project(j, "processing")
                try: os.remove(os.path.join(j["dir"], "error.txt"))
                except OSError: pass
            state["jobs"].remove(j); j.pop("cleared", None)
            j.update(status="queued", error=None, stage=None, outputs=[], log=[])
            state["jobs"].append(j); save()
    wake.set()
    return {"ok": True}

@app.post("/api/jobs/{jid}/remove")
def api_remove(jid: str):
    with lock:
        j = find(jid)
        if not may_touch(j): raise HTTPException(403, "not your job (needs Queue manager)")
        if j["status"] == "running": raise HTTPException(400, "cancel it first")
        take_off_list(j); save()
    return {"ok": True}

@app.post("/api/delete-output")
def api_delete_output(r: DeleteReq):
    """Delete one finished file from the library: it goes to the bin (trash.py), from every folder it is shared with."""
    return {"deleted": r.path, "bin": trash.put_asset(r.path)["id"]}

class ClearReq(BaseModel):
    ids: list[str] | None = None                # only these jobs (the page sends the open project's)

@app.post("/api/clear-finished")
def api_clear(r: ClearReq | None = None):
    """Clears every finished job off the list for a Queue manager, otherwise only your own. Results stay."""
    only = r and r.ids
    with lock:
        for j in list(state["jobs"]):
            if j["status"] not in ("queued", "running") and may_touch(j) and (only is None or j["id"] in only): take_off_list(j)
        save()
    return {"ok": True}

@app.post("/api/fan")
def api_fan(f: Fan):
    require("system")
    with lock:
        was = state["fan"].get("control", True); on = was if f.control is None else f.control
        if was and not on: fan_set(None)             # not left at a fixed speed: the card's own curve, until something else sets it
        state["fan"] = {"percent": max(0, min(100, f.percent)), "auto_when_idle": f.auto_when_idle, "control": on}; save()
        if on != was: _fan_last[0] = "unset"; log(f"fan control by the studio is {'on' if on else 'off'}")
    fan_set(state["fan"]["percent"] if current["job"] or not f.auto_when_idle else None)
    return state["fan"]

@app.get("/api/meta")
def api_meta(path: str):
    with lock:
        for j in state["jobs"]:
            for o in j["outputs"]:
                if o["path"] == path or o.get("work") == path: return o.get("meta", {})
    return {}

class LinkReq(BaseModel):
    path: str

@app.post("/api/link")
def api_link(r: LinkReq):
    """A download address for one file that works for an hour without signing in, for tools that can't send a key."""
    if not readable(r.path) or not os.path.isfile(r.path): raise HTTPException(404, "no such file")
    exp = str(int(time.time()) + LINK_SECONDS)
    return {"url": "/file?" + urllib.parse.urlencode({"path": r.path, "exp": exp, "sig": link_sig(r.path, exp)}), "seconds": LINK_SECONDS}

@app.get("/api/models")
def api_models():
    """The models the studio knows: which are downloaded, their licence, the sizes there are and what suits this card, and the downloads."""
    return {"models": catalog.status(config()), "checked": os.path.isdir(catalog.ROOT), "repo": updater.REPO} | downloads.info(config()) | disk_stats()

@app.api_route("/file", methods=["GET", "HEAD"])
def api_file(path: str):
    if not readable(path) or not os.path.isfile(path):
        raise HTTPException(404)
    return FileResponse(path, filename=os.path.basename(path) if path.endswith((".glb", ".zip")) else None)

@functools.lru_cache(maxsize=512)
def small(path, changed, px):
    with Image.open(path) as im:
        im.draft("RGB", (px * 2, px * 2)); im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB"); im.thumbnail((px, px)); out = io.BytesIO(); im.save(out, "WEBP", quality=80)
    return out.getvalue()

@app.get("/api/thumb")
def api_thumb(path: str, big: bool = False):
    """A picture at most 96 px large, for lists, or 480 px (big)."""
    if not readable(path) or not os.path.isfile(path): raise HTTPException(404)
    try: data = small(path, os.path.getmtime(path), 480 if big else 96)
    except (OSError, ValueError): raise HTTPException(415, "not a picture")
    return Response(data, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"})

# ---------------------------------------------------------------- account endpoints
def me():
    name, info = auth.current.get(), auth.request_info.get()
    u = auth.store()["users"].get(name or "", {})
    return {"name": name, "roles": u.get("roles", []), "how": info.get("how"), "ip": info.get("ip"),
            "can": {p: auth.can(p) for p in ("admin", "users", "system", "queue", "gen.3d.material", "gen.3d.rip", "gen.3d.rig", "gen.3d.mesh")}, "prefs": meshes.prefs(name), "exports": meshes.exports(),
            "has_password": bool(u.get("password")), "api_enabled": bool(u.get("api", {}).get("enabled")),
            "has_key": bool(u.get("api", {}).get("key")), "key_hint": u.get("api", {}).get("hint", "")}

@app.get("/api/health")
def api_health():
    """503 when the queue can't run any more (Docker then shows the container as unhealthy); warnings are problems it can get over."""
    dead = [n for n, t in threads.items() if not t.is_alive()]
    return JSONResponse({"ok": not dead, "stopped": dead, "warnings": sorted(trouble)}, 503 if dead else 200)

@app.get("/login", response_class=HTMLResponse)
def login_page():
    return open(here("static", "login.html")).read()

class LoginReq(BaseModel):
    user: str
    password: str

def set_cookie(resp, name, value, days):
    resp.set_cookie(name, value, max_age=days * 86400, httponly=True, samesite="lax", path="/")

@app.post("/api/login")
def api_login(r: LoginReq, request: Request):
    ip = auth.request_info.get().get("ip") or auth.client_ip(request.client.host if request.client else "", request.headers)
    if auth.throttled(ip): raise HTTPException(429, "too many failed sign-ins from this address; wait a few minutes")
    if not auth.login(r.user.strip(), r.password, ip):
        log(f"failed sign-in for '{r.user}' from {ip}")
        raise HTTPException(401, "wrong user name or password")
    resp = JSONResponse({"ok": True, "user": r.user.strip()})
    set_cookie(resp, auth.COOKIE, auth.new_session(r.user.strip(), ip), auth.SESSION_DAYS)
    resp.delete_cookie(auth.NOAUTO, path="/")
    log(f"{r.user} signed in from {ip}")
    return resp

@app.post("/api/logout")
def api_logout(request: Request):
    auth.end_session(request.cookies.get(auth.COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    set_cookie(resp, auth.NOAUTO, "1", 365)    # don't auto-login this browser again until it signs in
    return resp

@app.get("/api/me")
def api_me():
    return me()

class PasswordReq(BaseModel):
    current: str = ""
    new: str

@app.post("/api/me/password")
def api_my_password(r: PasswordReq, request: Request):
    name = auth.current.get()
    with auth.lock:
        u = auth.store()["users"][name]
        if u.get("password") and not auth.check_password(r.current, u["password"]):
            raise HTTPException(400, "current password is wrong")
        u["password"] = auth.hash_password(r.new) if r.new else ""
        auth.end_sessions(name, keep=request.cookies.get(auth.COOKIE)); auth.save()
    return {"ok": True}

class ApiToggle(BaseModel):
    enabled: bool

def _api_toggle(name, enabled):
    with auth.lock:
        auth.store()["users"][name].setdefault("api", {})["enabled"] = enabled; auth.save()
    return {"ok": True}

def _clear_key(name):
    with auth.lock:
        auth.store()["users"][name].setdefault("api", {}).update(key="", hint=""); auth.save()
    return {"ok": True}

@app.post("/api/me/api")
def api_my_api(r: ApiToggle): return _api_toggle(auth.current.get(), r.enabled)

@app.post("/api/me/api-key")
def api_my_key(): return {"key": auth.new_key(auth.current.get())}

@app.delete("/api/me/api-key")
def api_my_key_clear(): return _clear_key(auth.current.get())

# -- user administration (User administrator)
@app.get("/api/auth")
def api_auth():
    require("users")
    s = auth.store()
    try: tree = auth.role_tree(config())
    except Exception: tree = auth.role_tree({})
    return {"users": [auth.public_user(n, u) for n, u in s["users"].items()], "auto_login": s["auto_login"],
            "trusted_proxies": s.get("trusted_proxies", ""), "roles": tree,
            "you": {"ip": auth.request_info.get().get("ip"), "host": auth.request_info.get().get("host"),
                    "lan_host": auth.lan_host(auth.request_info.get().get("host"))},
            "this_computer_only": os.environ.get("HOST", "0.0.0.0") in ("127.0.0.1", "::1", "localhost")}

class UserReq(BaseModel):
    roles: list[str] = []
    disabled: bool = False
    password: str | None = None      # None = leave as is, "" = remove
    api_enabled: bool = False

@app.put("/api/auth/users/{name}")
def api_user_put(name: str, r: UserReq):
    require("users")
    if not auth.USER_RE.match(name): raise HTTPException(400, "user names: letters, digits, . _ - (up to 32)")
    if "admin" in r.roles and not auth.can("admin"): raise HTTPException(403, "only an Admin can give Admin")
    with auth.lock:
        users = auth.store()["users"]
        old = users.get(name)
        if old and "admin" in old.get("roles", []) and not auth.can("admin"):
            raise HTTPException(403, "only an Admin can change an Admin")
        new = dict(old or {"api": {"enabled": False, "key": "", "hint": ""}, "created": int(time.time()), "password": ""})
        new.update(roles=sorted(set(r.roles)), disabled=r.disabled)
        new["api"] = dict(new.get("api", {}), enabled=r.api_enabled)
        if r.password is not None: new["password"] = auth.hash_password(r.password) if r.password else ""
        try: auth.lockout_check({**users, name: new})
        except ValueError as e: raise HTTPException(400, str(e))
        users[name] = new
        if r.disabled or r.password is not None: auth.end_sessions(name)
        auth.save()
    log(f"{auth.current.get()} {'changed' if old else 'added'} user {name}")
    return auth.public_user(name, new)

@app.delete("/api/auth/users/{name}")
def api_user_delete(name: str):
    require("users")
    with auth.lock:
        users = auth.store()["users"]
        if name not in users: raise HTTPException(404, "no such user")
        if "admin" in users[name].get("roles", []) and not auth.can("admin"): raise HTTPException(403, "only an Admin can remove an Admin")
        rest = {k: v for k, v in users.items() if k != name}
        try: auth.lockout_check(rest)
        except ValueError as e: raise HTTPException(400, str(e))
        del users[name]; auth.end_sessions(name)
        al = auth.store()["auto_login"]
        if al.get("user") == name: al["enabled"] = False
        auth.save()
    log(f"{auth.current.get()} removed user {name}")
    return {"ok": True}

@app.post("/api/auth/users/{name}/api-key")
def api_user_key(name: str):
    require("users")
    if name not in auth.store()["users"]: raise HTTPException(404, "no such user")
    return {"key": auth.new_key(name)}

@app.delete("/api/auth/users/{name}/api-key")
def api_user_key_clear(name: str):
    require("users")
    if name not in auth.store()["users"]: raise HTTPException(404, "no such user")
    return _clear_key(name)

class AccessReq(BaseModel):
    enabled: bool
    user: str
    allow: str
    hosts: str = ""
    trusted_proxies: str = ""

@app.put("/api/auth/access")
def api_access(r: AccessReq):
    require("users")
    if r.enabled and r.user not in auth.store()["users"]: raise HTTPException(400, f"no user named {r.user}")
    bad = auth.check_spec(r.allow) + auth.check_spec(r.trusted_proxies)
    if bad: raise HTTPException(400, "can't read: " + ", ".join(bad))
    me = auth.request_info.get()
    if not (r.enabled and auth.address_matches(me.get("ip") or "", r.allow)) and not auth.password_manager():
        raise HTTPException(400, "this would lock you out: no user who can manage accounts has a password yet. Set one under My account first")
    with auth.lock:
        auth.store()["auto_login"] = {"enabled": r.enabled, "user": r.user, "allow": r.allow.strip(), "hosts": r.hosts.strip()}
        auth.store()["trusted_proxies"] = r.trusted_proxies.strip(); auth.save()
    log(f"{auth.current.get()} changed auto-login: {'on for ' + r.user if r.enabled else 'off'}, allow {r.allow!r}")
    return {"ok": True}

# -- for scripts and agents
@app.get("/api/jobs/{jid}")
def api_job(jid: str):
    with lock: return dict(find(jid))

@app.get("/api/jobs/{jid}/wait")
def api_job_wait(jid: str, timeout: float = 60):
    """Returns when the job is no longer queued or running, or after `timeout` seconds (max 300),
    so a script can wait without polling the whole state."""
    end = time.time() + max(0, min(timeout, 300))
    while True:
        with lock: j = dict(find(jid))
        if j["status"] not in ("queued", "running") or time.time() >= end: return j
        time.sleep(1)

@app.get("/api/jobs")
def api_jobs(status: str = "", kind: str = "", user: str = "", limit: int = 100):
    """The queue, filtered: status/kind/user are comma-separated; 'me' as user means the caller."""
    st = {x for x in status.split(",") if x}; kd = {x for x in kind.split(",") if x}
    us = {auth.current.get() if x == "me" else x for x in user.split(",") if x}
    with lock:
        out = [dict(j) for j in state["jobs"] if (not st or j["status"] in st) and (not kd or j["kind"] in kd)
               and (not us or j.get("user") in us) and not j.get("cleared")]
    return out[-max(1, min(limit, 1000)):]

# ---------------------------------------------------------------- asset ripping (boards.py), projects and folders (library.py)
import sys, boards, characters, downloads, extend, library, report, setup, meshes, packs, storage, styles, tags, trash
for m in (boards, characters, library, packs, meshes, storage, tags, trash, downloads, styles, report, setup): m.mount(app, sys.modules[__name__])

# ---------------------------------------------------------------- MCP for agents, at /mcp
def mount_mcp():
    """Serve the tools of scripts/mcp_server.py (the repo's scripts/ folder) at /mcp over streamable HTTP, so an agent
    needs only the URL and its API key. The middleware has already identified the caller; each tool calls this
    app in-process as that user, so every permission check is the API's own."""
    try:
        import sys
        for d in (HERE, os.path.join(HERE, "..", "scripts")):    # a copy next to this file, or the repo's scripts/
            if os.path.exists(os.path.join(d, "mcp_server.py")): sys.path.insert(0, os.path.abspath(d)); break
        import mcp_server
        try: import httpx2 as hx
        except ImportError: import httpx as hx
    except Exception as e:
        log(f"MCP endpoint off (/mcp): {e}"); return
    def headers(req):
        st = (req.scope.get("state") or {}) if req is not None else {}
        if not st.get("as_user"): raise mcp_server.StudioError("not signed in: send Authorization: Bearer <API key>")
        return {"x-studio-internal": auth.INTERNAL, "x-studio-user": st["as_user"],
                "x-studio-how": f"mcp ({st.get('as_how')})", "x-studio-ip": st.get("as_ip") or ""}
    mcp_server.EMBEDDED = {"transport": hx.ASGITransport(app=app), "headers": headers,
                           "url": lambda req: str(req.base_url).rstrip("/") if req is not None else ""}
    srv = mcp_server.mcp
    try:                                                    # mcp 2.x
        from mcp.server.transport_security import TransportSecuritySettings
        sub = srv.streamable_http_app(streamable_http_path="/mcp", stateless_http=True,
                                      transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    except TypeError:                                       # mcp 1.x: the same, through settings
        srv.settings.streamable_http_path, srv.settings.stateless_http = "/mcp", True
        try:
            from mcp.server.transport_security import TransportSecuritySettings
            srv.settings.transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
        except ImportError: pass
        sub = srv.streamable_http_app()
    # (the accounts middleware does the host and origin checks; the SDK's own would refuse LAN host names)
    app.router.routes.extend(sub.routes)
    app.router.lifespan_context = lambda _app: sub.router.lifespan_context(sub)
    log("MCP endpoint on at /mcp")

mount_mcp()

if __name__ == "__main__":
    updater.boot(log)                    # may hand over to an installed update and not come back
    import uvicorn
    auth.store()
    for kind in STAGE:
        for sub in SUBS: os.makedirs(sdir(kind, sub), exist_ok=True)
    for d in (T2I_IN, HY_IN, TEX_IN, library.disk(None), boards.root()): os.makedirs(d, exist_ok=True)
    load(); save()
    try: config()
    except Exception as e: log(f"config problem: {e}")
    log(f"GPU: {gpu.name} ({gpu.family}), fan control {'on' if gpu.fan_controllable else 'not available'}")
    for name, fn in (("worker", worker), ("watcher", watcher)):
        threads[name] = threading.Thread(target=fn, daemon=True, name=name); threads[name].start()
    downloads.start(); trash.start()
    updater.schedule(lambda: queue_update("now", auto=True))
    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8190")), log_level="warning")
    # stopped: without a container around it, a running model would stay behind. Its job starts again next time.
    with lock:
        if current["proc"]: plat.kill_tree(current["proc"], force=True)
        downloads.halt(); sys.stdout.flush(); os._exit(0)
