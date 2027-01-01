"""Settings -> First steps: which models to download, from what someone wants to make, whether they sell it and where.

Only proposes: the page downloads what is still ticked, through the same route as Settings -> Models and disk.
"""
import os

import catalog, downloads, plat
gm, im = downloads.gm, downloads.im

S = None                       # server.py
MAKE = ("pictures", "ripping", "3d", "audio")
RAM_3D = 30                    # GB of ordinary memory below which 3D gets a warning (a 32 GB computer reports a little less)

def first(cfg):
    """Nothing that makes anything is downloaded yet. False without a models folder: then nothing can be checked."""
    if not os.path.isdir(catalog.ROOT): return False
    return not any(not S.absent(sec, n, cfg) for sec in ("t2i", "i2m", "audio") for n in (cfg.get(sec) or {}).get("profiles") or {})

def wishes(make, gb, region):
    """{model: (ticked, what it is for)}, the most useful first."""
    out = {}
    def add(name, ticked, why):
        old = out.get(name); out[name] = (ticked or bool(old and old[0]), old[1] if old else why)
    big = "klein9b" in im.usual(im.tier_of(gb))
    if make & {"pictures", "ripping", "3d"}: add("klein", True, "Makes and changes pictures in about a minute. Asset ripping and materials use it too")
    if "pictures" in make:
        add("klein9b", big, "The bigger klein: follows a prompt more closely"); add("upscaler", True, "Makes pictures and textures sharper and larger")
        add("klein-outpaint", True, "Extends a picture past its edges"); add("flux3", False, "Another style, better at words in a picture, slower"); add("qwen", False, "Detailed and painterly, good at words in a picture, slower")
    if "ripping" in make:
        add("find-outlines", True, "Finds and outlines the things in a photo"); add("find-names", True, "Finds things by name"); add("upscaler", True, "Makes pieces sharper and larger")
    if "3d" in make:
        add("hy21", True, "Makes a 3D shape from one picture"); add("hy2mv-turbo", True, "Makes a 3D shape from front, side and back pictures")
        add("paint-turbo", True, "Colours a 3D shape in a few minutes"); add("paint21", False, "Better colours, with metal and roughness, but slow"); add("kandinsky3d-tex", region, "Colours a 3D shape, with metal and roughness and no limit on where you sell, but slow and large"); add("triposg", region, "Makes a 3D shape from one picture, with no limits on selling")
    if "audio" in make:
        add("ace-step", True, "Music, with or without singing"); add("kokoro", True, "Clear narration"); add("chatterbox", True, "Character voices"); add("stable-audio", True, "Sound effects")
    return out

def allowed(lic, sell, region):
    """Why this licence rules a model out, or None."""
    if region and lic.get("not_in"): return "its licence doesn't cover " + " or ".join([", ".join(lic["not_in"][:-1]), lic["not_in"][-1]])
    if sell and lic["sell"] not in ("yes", "limited"): return "what it makes may not be sold"

def plan(make, sell, region):
    cfg = S.config(); card = downloads.card(); gb = card["gb"]; ram = card["ram_gb"]; use, out, notes = [], [], []
    here = {x["name"]: x["state"] == "here" for x in catalog.status(cfg)} if os.path.isdir(catalog.ROOT) else {}
    for name, (ticked, why) in wishes(set(make), gb, region).items():
        m = gm.M[name]
        if no := allowed(m["licence"], sell, region): out.append({"name": name, "title": m["title"], "why": no}); continue
        stop = downloads.problem(name)
        if stop and m["kind"] in ("i2m", "m2t") and plat.NO_3D: continue                      # said once, below
        best = next((z for z in downloads.sizes(name, gb, cfg) if z["recommended"]), None) if "sizes" in m else None
        files = list(dict.fromkeys(gm.files_of(name, gb, best and best["size"]))); gone = [f for f in files if not gm.here(f)]
        terms = bool(m.get("gated") and not gm.token() and gone)
        use.append({"name": name, "title": m["title"], "for": why, "size": best and best["size"], "bytes": gm.still_to_get(gone), "ready": not gone and here.get(name, True), "ticked": ticked and not terms and (not best or best["fits"]),
                    "licence": m["licence"]["name"], "note": m["licence"].get("note", ""), "terms": terms, "too_big": bool(best and not best["fits"]), "files": {f: gm.still_to_get([f]) for f in gone}})
    if "3d" in make:
        if plat.NO_3D: notes.append(plat.NO_3D_TEXT + ". So no 3D models are listed.")
        else:
            if region: notes.append("For 3D, TripoSG makes the shape, and it may be sold anywhere. Colour it with Kandinsky3D-tex: every other way to colour a shape, Project too, uses code from Hunyuan3D, whose licence leaves out the EU, the UK and South Korea. TripoSG works from one picture, so the turnaround's 3D step isn't available.")
            if ram and ram < RAM_3D: notes.append(f"This computer has {ram:.0f} GB of ordinary memory. We recommend 32 GB for 3D: with less it may be slow or stop. Try one model before you plan around it.")
            if gb < 7.5: notes.append("3D needs a graphics card with about 8 GB or more.")
    if "audio" in make and not os.path.isdir(plat.AUDIO):
        notes.append("Audio also needs its programs, which this install left out: run " + ("install.bat --audio" if plat.WIN else "./install.sh --audio") + " once more (8 GB)." if plat.NATIVE else "Audio also needs its programs, which this container was built without: build it again without SKIP_AUDIO.")
    if not card["found"]: notes.append(f"Your graphics card couldn't be read, so the sizes are for a card with {gb:.0f} GB.")
    if not downloads.writable(): notes.append(downloads.problem("klein") or "The studio can't write to its models folder.")
    return {"card": card, "models": use, "left_out": out, "notes": notes, "free": gm.space() if os.path.isdir(catalog.ROOT) else None, "spare": gm.SPARE, "writable": downloads.writable()}

def mount(app, server):
    global S; S = server
    from fastapi import HTTPException

    @app.get("/api/setup")
    def api_setup(make: str = "pictures", sell: bool = False, region: bool = False):
        """The models that suit what someone wants to make. `make`: pictures, ripping, 3d, audio (comma separated); `sell`: they
        sell what they make; `region`: they are in the EU, the UK or South Korea, or people there will get it."""
        S.require("system"); want = [x.strip() for x in make.split(",") if x.strip()]
        if bad := [x for x in want if x not in MAKE]: raise HTTPException(400, f"make is {', '.join(MAKE)}, not {bad[0][:30]}")
        return plan(want, sell, region)
