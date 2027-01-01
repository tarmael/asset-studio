"""First steps: which models are suggested for what someone makes, sells and where. No GPU, models or network.

  python tests/test_setup.py
"""
import json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp()
os.environ.update(DATA=T + "/data", STUDIO=T + "/studio", CONFIG=T + "/config.json", GPU_SYSFS=T + "/nogpu", MODELS_ROOT=T + "/models"); os.environ.pop("HF_TOKEN", None)
for d in ("data", "studio", "models"): os.makedirs(os.path.join(T, d))
shutil.copy(os.path.join(HERE, "..", "config", "config.json"), T + "/config.json")
sys.path.insert(0, os.path.join(HERE, "..", "app"))
import server as S, setup, downloads
from fastapi.testclient import TestClient
fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg, flush=True)
S.auth.store(); c = TestClient(S.app, client=("127.0.0.1", 5000), base_url="http://localhost"); gb = {"v": 8.0}; S.gpu.stats = lambda: {"vram_total_gb": gb["v"]}
def ask(make, **k): r = c.get("/api/setup", params={"make": make} | k); assert r.status_code == 200, r.text; return r.json()
names = lambda p: {x["name"] for x in p["models"]}; on = lambda p: {x["name"] for x in p["models"] if x["ticked"]}; out = lambda p: {x["name"] for x in p["left_out"]}

check(c.get("/api/state").json()["first"] is True, "a new studio says that it has no model")
p = ask("pictures"); check({"klein", "upscaler"} <= on(p) and "qwen" in names(p) - on(p) and not p["left_out"], "pictures for yourself: klein, others to choose")
p = ask("pictures", sell=True); check(out(p) == {"klein9b", "qwen"} and "flux3" in names(p), "to sell: without the non-commercial ones")
p = ask("3d"); check({"klein", "hy21", "hy2mv-turbo", "paint-turbo"} <= on(p) and "triposg" not in on(p), "3D: Hunyuan3D")
p = ask("pictures,3d,ripping", sell=True, region=True); hy = {k for k, m in setup.gm.M.items() if "Hunyuan" in m["licence"]["name"]}
check(len(hy) == 5 and not names(p) & hy and {"triposg", "find-outlines", "find-names"} <= on(p), "sold worldwide: TripoSG, nothing from Hunyuan"); check("the EU, the UK or South Korea" in next(x for x in p["left_out"] if x["name"] == "hy21")["why"], "and it says why")
check("kandinsky3d-tex" in on(p) and any("Kandinsky3D-tex" in n and "Project too" in n for n in p["notes"]), "and Kandinsky3D-tex to colour it, the one way without that licence"); check(all(S.catalog.licence("m2t", n, S.config()).get("not_in") for n in ("project", "klein")) and not S.catalog.licence("m2t", "kandinsky", S.config()).get("not_in"), "Project and klein repaint say so themselves, Kandinsky3D-tex has no such limit"); check(not names(ask("3d", region=True)) & hy, "the region counts for personal use too")
p = ask("audio"); s = next(x for x in p["models"] if x["name"] == "stable-audio"); check(s["terms"] and not s["ticked"], "a model with terms to accept isn't ticked")
gb["v"] = 24.0; check("klein9b" in on(ask("pictures")), "a big card gets the bigger klein"); check("klein9b" not in names(ask("pictures", sell=True)), "but not to sell"); gb["v"] = 8.0
real = downloads.plat.memory; downloads.plat.memory = lambda: (16 * 2**30, 8 * 2**30); check(any("32 GB" in n for n in ask("3d")["notes"]) and not any("32 GB" in n for n in ask("pictures")["notes"]), "16 GB of memory: a warning, only for 3D"); downloads.plat.memory = real
setup.plat.NO_3D = True; p = ask("3d"); check(not names(p) & (hy | {"triposg"}) and any("NVIDIA" in n for n in p["notes"]), "an install without 3D says so"); setup.plat.NO_3D = False
check(c.get("/api/setup", params={"make": "coffee"}).status_code == 400, "an unknown answer is refused"); check(ask("")["models"] == [], "nothing wanted, nothing suggested")
f = [x["files"] for x in ask("pictures")["models"] if x["name"] in ("klein", "klein9b")]; check(set(f[0]) & set(f[1]), "shared files are named, so that the page counts them once")
for d in setup.gm.files_of("klein", 8.0): setup.gm.FILES[d]["size"] = S.catalog.FILES[d]["size"] = 10; os.makedirs(os.path.dirname(f"{T}/models/{d}"), exist_ok=True); open(f"{T}/models/{d}", "wb").truncate(setup.gm.FILES[d]["size"])
S.catalog._seen.clear(); p = ask("pictures"); check(next(x for x in p["models"] if x["name"] == "klein")["ready"] and c.get("/api/state").json()["first"] is False, "with a model there, it is ready and no longer the first time")
shutil.rmtree(T, ignore_errors=True); print(f"\n{fails} failed"); sys.exit(bool(fails))
