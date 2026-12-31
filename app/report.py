"""Settings -> Updates -> Report: what someone needs to help with a problem, or to add a card to docs/TESTED.md, as text to copy.

Nothing is sent. It leaves out names of projects and people, prompts, folders on disk and network addresses.
"""
import os, platform, re, shutil, sys

import catalog, downloads, plat

S = None                       # server.py
KINDS = {"t2i": "Picture", "3d": "3D shape", "3dmv": "3D shape from views", "texture": "Texture", "audio": "Audio", "material": "Material", "rip": "Asset ripping"}
PEAK = re.compile(r"generated \S.*?peak VRAM ([\d.]+) GiB|textured \S.*?peak VRAM ([\d.]+) GiB")
clock = lambda s: f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"

def peak(job, o):
    """The "peak VRAM" in the log of the run that made this output, or None: the picture models don't report it."""
    made = os.path.basename(o.get("work") or o.get("path") or "")
    try:
        with open(os.path.join(job["dir"], os.path.splitext(made)[0] + ".log"), encoding="utf-8", errors="replace") as f: found = [float(a or b) for a, b in PEAK.findall(f.read())]
    except (OSError, KeyError, TypeError): return None
    return max(found, default=None)

def runs(jobs, per=3):
    """The latest finished runs of each model: (kind, model, how long they took, highest peak)."""
    seen = {}
    for j in sorted(jobs, key=lambda j: j.get("finished") or "", reverse=True):
        if j["status"] != "done" or j["kind"] not in KINDS: continue
        for o in j.get("outputs") or []:
            who, s = o.get("method") or o.get("shape") or o.get("model"), o.get("seconds")
            if not who or not s: continue
            r = seen.setdefault(("Texture" if o.get("method") else KINDS[j["kind"]], str(who)), [])
            if len(r) < per: r.append((round(s), peak(j, o)))
    return [(what, who, [t for t, _ in r], max((p for _, p in r if p), default=None)) for (what, who), r in seen.items()]

def text():
    c = S.config(); card = downloads.card(); g = S.gpu_cfg(); L = []
    ram, free = plat.memory(); disk = shutil.disk_usage(S.ROOT)
    run = S.update_info()["running"]; kind = "without a container" if plat.NATIVE else "container"
    try: torch = __import__("importlib.metadata", fromlist=["version"]).version("torch")
    except Exception: torch = "not installed"
    system = platform.platform(terse=True) if plat.WIN else next((l.split("=", 1)[1].strip().strip('"') for l in open("/etc/os-release") if l.startswith("PRETTY_NAME=")), "Linux") if os.path.isfile("/etc/os-release") else platform.system()
    L += ["## Asset Studio report", "", f"- Studio: {run.get('name') or run.get('version')}, {kind}", f"- System: {system}, Python {platform.python_version()}, PyTorch {torch}",
          f"- Graphics card: {card['name']}, {card['gb']:.1f} GB" + ("" if card["found"] else " (assumed: it couldn't be read)"),
          f"- Card profile: {card['profile']} ({'tested' if card['profile_tested'] else 'an estimate'})" + (f", changed: {g['overrides']}" if g.get("overrides") else ""),
          f"- Memory: {ram / 2**30:.0f} GB, {free / 2**30:.0f} GB free now", f"- Disk: {disk.free / 1e9:.0f} of {disk.total / 1e9:.0f} GB free"]
    dead = [n for n, t in S.threads.items() if not t.is_alive()]; bad = [*(f"stopped: {n}" for n in dead), *sorted(S.trouble)]
    L += [f"- Health: {'; '.join(bad) if bad else 'ok'}", "", "### Models"]
    size = {n: next((z["size"] for z in downloads.sizes(n, card["gb"], c) if z["in_use"]), "") for n, m in downloads.gm.M.items() if "sizes" in m}
    st = catalog.status(c)
    L += [f"- {x['title']}{' ' + size[x['name']] if size.get(x['name']) else ''}: {x['state']}" for x in st if x["state"] != "not here"] or ["- none"]
    L += ["", "### Finished jobs (the latest of each model)"]
    with S.lock: jobs = [dict(j) for j in S.state["jobs"]]
    L += [f"- {what}, {who}: {', '.join(map(clock, t))}" + (f"; peak VRAM {p:.1f} GB" if p else "") for what, who, t, p in runs(jobs)] or ["- none yet"]
    failed = [j for j in jobs if j["status"] == "failed"]
    L += ["", f"Failed jobs in the list: {len(failed)}" + (" (" + ", ".join(sorted({KINDS.get(j['kind'], j['kind']) for j in failed})) + ")" if failed else "")]
    return clean("\n".join(L) + "\n")

def clean(t):
    """No folders, home names or addresses, wherever they came from (a warning can hold a path)."""
    t = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<address>", t)
    return re.sub(r"(?:[A-Za-z]:\\|(?<![\w/])/(?=[\w.]))[^\s;,)'\"]*", "<path>", t)

def mount(app, server):
    global S; S = server

    @app.get("/api/report")
    def api_report():
        S.require("system")
        return {"text": text()}
