"""Downloading models from Settings: sizes, defaults per card, progress, stop and go on, config.json. Against a small server
on this computer. Run: python tests/test_downloads.py   (needs the app's Python packages and httpx)"""
import hashlib, http.server, json, os, re, shutil, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp(); CFG = T + "/config.json"; REPO = os.path.join(HERE, "..")
for d in ("app", "scripts"): shutil.copytree(os.path.join(REPO, d), f"{T}/{d}", ignore=shutil.ignore_patterns("__pycache__"))
shutil.copy(os.path.join(REPO, "config", "config.json"), CFG); os.makedirs(T + "/system"); os.makedirs(T + "/models")
man = json.load(open(T + "/scripts/models.json")); DATA = {}
for i, (d, f) in enumerate(man["files"].items()):              # the same list, with small files; relative sizes don't matter here
    DATA[f["repo"] + "/" + f["rev"] + "/" + f["file"]] = b = (d.encode() * 9000)[:200_000 + i]; f.pop("git", None); f.update(real=f["size"], size=len(b), sha256=hashlib.sha256(b).hexdigest())
json.dump(man, open(T + "/scripts/models.json", "w")); slow = {"on": False}; asked = []
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = DATA[self.path[1:].replace("/resolve/", "/")]; asked.append((self.path, self.headers.get("Range"), self.headers.get("Authorization")))
        at = int(re.match(r"bytes=(\d+)-", self.headers["Range"])[1]) if self.headers.get("Range") else 0
        self.send_response(206 if at else 200); self.send_header("Content-Length", str(len(b) - at)); self.end_headers()
        try:
            for k in range(at, len(b), 20000): self.wfile.write(b[k:k + 20000]); self.wfile.flush(); time.sleep(0.3 if slow["on"] else 0)
        except OSError: pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=CFG, GPU_SYSFS="/nonexistent", MODELS_ROOT=T + "/models", HF_ENDPOINT=f"http://127.0.0.1:{srv.server_port}", RETRY_WAIT="0"); os.environ.pop("HF_TOKEN", None)
sys.path.insert(0, T + "/app")
from fastapi.testclient import TestClient
import server as S, auth, downloads as D
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5)); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what); fails.extend([] if ok else [what])
def until(fn, secs=20):
    end = time.time() + secs
    while time.time() < end and not fn(): time.sleep(0.05)
    return fn()
models = lambda: c.get("/api/models").json(); dl = lambda n: next((d for d in models()["downloads"] if d["model"] == n), None)
cfg = lambda: json.load(open(CFG)); get = lambda n, size=None: c.post(f"/api/models/{n}/download", json={"size": size})
done = lambda n: until(lambda: dl(n)["status"] in ("done", "failed")) and dl(n)["status"] == "done"
card = {"gb": 8.0}; S.gpu.stats = lambda: {"vram_total_gb": card["gb"]}
try:
    # what is suggested, with the real sizes
    real = json.load(open(os.path.join(REPO, "scripts", "models.json"))); fake = dict(D.im.FILES), {k: v["size"] for k, v in D.gm.FILES.items()}
    for k, f in real["files"].items(): D.im.FILES[k] = (f["repo"], f["file"], f["size"]); D.gm.FILES[k]["size"] = f["size"]
    best = {}
    for g in (8, 12, 16, 24):
        card["gb"] = g - 0.02; m = models(); best[g] = {n: next(z for z in zs if z["recommended"]) for n, zs in m["sizes"].items()}
        if not all(z["fits"] for z in best[g].values()): check(False, f"the suggestion for {g} GB fits")
    check([best[g]["klein9b"]["size"] for g in best] == ["Q3_K_M", "Q6_K", "Q8_0", "Q8_0"], "a bigger card gets a bigger size")
    check((best[8]["klein"]["tested"], best[12]["klein"]["tested"], best[8]["flux3"]["tested"]) == (True, False, False), "tested only where it is")
    card["gb"] = 8; z = {x["size"]: x for x in models()["sizes"]["klein9b"]}; check(z["Q3_K_M"]["fits"] and not z["Q8_0"]["fits"], "too big for the card is said")
    card["gb"] = 24; z = {x["size"]: x for x in models()["sizes"]["qwen"]}; check(z["Q4_K_M"]["encoder"] == "gpu", "a small size on a big card: the text encoder goes on the card"); card["gb"] = 8
    g = cfg(); g["gpu"]["profile"] = "16gb"; json.dump(g, open(CFG, "w")); check(models()["card"]["gb"] == 16, "a card profile picked by hand decides"); g["gpu"]["profile"] = "auto"; json.dump(g, open(CFG, "w"))
    for k, f in fake[0].items(): D.im.FILES[k] = f; D.gm.FILES[k]["size"] = fake[1][k]

    D.start()
    c.get("/api/config"); before = c.get("/api/config").json(); r = get("klein", "Q4_K_M"); check(r.status_code == 200 and done("klein"), "a size of my own choice is downloaded")
    p = cfg()["t2i"]["profiles"]["klein"]; check(p["files"]["--diffusion-model"].endswith("Q4_K_M.gguf") and p["defaults"]["steps"] == 4, "and the profile uses it")
    check(not any("Q6_K" in a for a, *_ in asked), "nothing else was downloaded"); check(any(z["size"] == "Q4_K_M" and z["here"] and z["in_use"] for z in models()["sizes"]["klein"]) and next(x for x in models()["models"] if x["name"] == "klein")["state"] == "here", "and it shows as ready")
    r = c.put("/api/config", json={"config": before["config"], "rev": before["rev"]}); check(r.status_code == 409 and cfg()["t2i"]["profiles"]["klein"] == p, "a page opened before that can't put the old settings back")
    new = c.get("/api/config").json(); new["config"]["t2i"]["profiles"]["klein"]["defaults"]["steps"] = 6; check(c.put("/api/config", json={"config": new["config"], "rev": new["rev"]}).status_code == 200, "tweaking it afterwards")
    get("klein"); done("klein"); p = cfg()["t2i"]["profiles"]["klein"]; check(p["files"]["--diffusion-model"].endswith("Q6_K.gguf") and p["defaults"]["steps"] == 6, "without a choice: the size for the card, and my own settings stay")
    asked.clear(); r = get("klein", "Q4_K_M"); check(r.json()["status"] == "done" and not asked and "Q4_K_M" in cfg()["t2i"]["profiles"]["klein"]["files"]["--diffusion-model"], "back to one that is here: at once, no download")

    slow["on"] = True; r = get("flux3"); check(until(lambda: 0 < dl("flux3")["done"] < dl("flux3")["bytes"]), "progress is shown"); check(get("flux3").status_code == 409, "not twice at once")
    get("triposg"); check(dl("triposg")["status"] == "queued", "the next one waits"); saved = json.load(open(T + "/system/downloads.json")); check([x["model"] for x in saved][-2:] == ["flux3", "triposg"], "the list is kept for after a restart")
    check(c.post("/api/models/triposg/stop").status_code == 200 and not dl("triposg"), "take one off the list")
    until(lambda: any(f.endswith(".part") and os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(T + "/models") for f in fs)); proc = D.now_["proc"]; D.halt(); check(proc.poll() is not None and dl("flux3")["status"] == "downloading", "a restart stops the download, not the plan")
    slow["on"] = False; asked.clear(); D.LIST.clear(); time.sleep(0.3); D.start(); check(done("flux3") and any(r for _, r, _ in asked) and "flux3" in cfg()["t2i"]["profiles"], "and afterwards it goes on where it stopped")
    slow["on"] = True; get("qwen"); until(lambda: D.now_["proc"] and dl("qwen")["done"] > 0); t = time.time(); c.post("/api/models/qwen/stop"); check(time.time() - t < 5 and not dl("qwen") and D.now_["proc"] is None or until(lambda: D.now_["proc"] is None, 5), "stop"); slow["on"] = False

    g = cfg(); del g["i2m"]["profiles"]["triposg"]; del g["audio"]; json.dump(g, open(CFG, "w"))
    get("triposg"); check(done("triposg") and cfg()["i2m"]["profiles"]["triposg"] == man["models"]["triposg"]["profiles"]["i2m"]["triposg"], f"a 3D model missing from config.json is added: {dl('triposg')}")
    get("kokoro"); check(done("kokoro") and "kokoro" in cfg()["audio"]["profiles"], "and an audio model, with its section")
    os.environ["HF_TOKEN_PATH"] = T + "/hf-login"; check(D.gm.token() == "", "no token yet"); open(T + "/hf-login", "w").write("hf_login_1\n"); check(D.gm.token() == "hf_login_1", "a login with `hf auth login` is found"); os.remove(T + "/hf-login")
    r = get("stable-audio"); check(r.status_code == 409 and "terms" in r.json()["detail"], "a model with terms asks for a token first")
    check(c.post("/api/models/token", json={"token": "../x y"}).status_code == 400, "nonsense isn't a token"); r = c.post("/api/models/token", json={"token": "test_only_1"}); f = T + "/models/audio/hf/token"
    check((os.name == "nt" or os.stat(f).st_mode & 0o777 == 0o600) and "test_only_1" not in r.text + c.get("/api/models").text, "it is kept private"); asked.clear(); get("stable-audio"); check(done("stable-audio") and all(a[2] == "Bearer test_only_1" for a in asked), f"and used: {dl('stable-audio')} {set(a[2] for a in asked)}")

    check(get("klein", "Q99").status_code == 400 and get("nonsense").status_code == 404, "unknown sizes and models are refused")
    sp = D.gm.space; D.gm.space = lambda: 1000; r = get("klein9b"); check(r.status_code == 409 and "disk space" in r.json()["detail"], "not enough disk space: refused before it starts"); D.gm.space = sp
    w = D.writable; D.writable = lambda: False; r = get("klein9b"); check(r.status_code == 409 and ":ro" in r.json()["detail"], "a read-only models folder is explained"); D.writable = w
    can = S.auth.can; S.auth.can = lambda p, *a: p != "system" and can(p, *a); check(get("klein9b").status_code == 403 and c.post("/api/models/token", json={"token": "x"}).status_code == 403, "System administrators only"); S.auth.can = can
    # the tunings that come with the list are the shipped ones
    ship = json.load(open(os.path.join(REPO, "config", "config.json")))
    check(all(ship[s]["profiles"].get(n) == p for m in real["models"].values() for s, ps in m.get("profiles", {}).items() for n, p in ps.items()), "models.json and the shipped config.json agree")
finally: D.halt(); srv.shutdown(); shutil.rmtree(T, ignore_errors=True)
print("\nFAILED: " + "; ".join(fails) if fails else "\nall good"); sys.exit(bool(fails))
