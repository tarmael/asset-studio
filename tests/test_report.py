"""The report to copy, the memory figure, and not being locked out by the auto-login page. No GPU and no models.

  python tests/test_report.py
"""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp()
os.environ.update(DATA=T + "/data", STUDIO=T + "/studio", CONFIG=T + "/config.json", GPU_SYSFS=T + "/nogpu", MODELS_ROOT=T + "/models", HOST="127.0.0.1")
for d in ("data", "studio", "models", "secretjob"): os.makedirs(os.path.join(T, d))
json.dump(json.load(open(os.path.join(HERE, "..", "config", "config.json"), encoding="utf-8")), open(T + "/config.json", "w"))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
import server, report
from fastapi.testclient import TestClient
fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg, flush=True)
c = TestClient(server.app, client=("127.0.0.1", 5000), base_url="http://localhost"); server.auth.store()

job = lambda i, kind, outs, **k: {"id": str(i), "kind": kind, "name": "Secret Dragon", "params": {"prompt": "a hidden dragon"}, "inputs": {}, "status": "done", "created": "2026-12-31T10:00:00",
                                  "finished": f"2026-12-31T10:0{i}:00", "outputs": outs, "dir": T + "/secretjob", "log": [], "error": None, "stage": None} | k
server.state["jobs"] = [job(1, "t2i", [{"model": "klein", "path": T + "/x.png", "seconds": 42}]), job(2, "t2i", [{"model": "klein", "path": T + "/y.png", "seconds": 39}]),
    job(3, "3d", [{"shape": "hy21", "path": T + "/lib/d.glb", "work": T + "/secretjob/z.glb", "seconds": 825}, {"method": "hunyuan21", "path": T + "/lib/d_h.glb", "work": T + "/secretjob/z_h.glb", "seconds": 2189}]), job(4, "t2i", [], status="failed", error="no")]
with open(T + "/secretjob/z_h.log", "w") as f: f.write(f"textured {T}/z_h.glb in 2170s, peak VRAM 6.52 GiB\n")
with open(T + "/secretjob/z.log", "w") as f: f.write(f"generated {T}/z.glb in 820s (9 faces), peak VRAM 6.14 GiB\n")
server.trouble["x"] = "x"; server.trouble["can't write /home/someone/studio/queue.json from 192.168.1.20"] = "y"
r = c.get("/api/report"); t = r.json()["text"]
check(r.status_code == 200 and "Picture, klein: 39 s, 42 s" in t, "times, the latest first"); check("Texture, hunyuan21: 36 min 29 s; peak VRAM 6.5 GB" in t, "peak memory from the job's log"); check("3D shape, hy21: 13 min 45 s; peak VRAM 6.1 GB" in t, "a shape and its texture each have their own")
check("Failed jobs in the list: 1 (Picture)" in t, "failures are counted"); check("- Memory: " in t and "- Card profile: " in t, "memory and card profile")
check(not any(w in t for w in ("Dragon", "dragon", T, "/home/", "someone", "192.168")), "no names, prompts, folders or addresses")
check(report.clean(r"it is at C:\Users\someone\studio, sorry") == "it is at <path>, sorry", "nor Windows folders")
check(c.get("/api/models").json()["card"]["ram_gb"] > 0, "Settings knows the ordinary memory")
server.state["jobs"] = []; server.trouble.clear(); check("none yet" in c.get("/api/report").json()["text"], "a new studio has a report too")

a = c.get("/api/auth").json(); check(a["this_computer_only"] is True, "says when only this computer can reach it")
base = {"user": "studio", "hosts": "", "trusted_proxies": ""}; put = lambda **k: c.put("/api/auth/access", json=base | k)
check(put(enabled=False, allow="").status_code == 400, "no password: auto-login can't be switched off"); check(put(enabled=True, allow="10.0.0.5").status_code == 400, "nor taken from your own computer")
check(put(enabled=True, allow="127.0.0.1, ::1").status_code == 200, "only this computer is fine")
c.post("/api/me/password", json={"new": "a test password"}); check(c.get("/api/me").json()["has_password"], "a password shows as set")
check(put(enabled=False, allow="").status_code == 200, "with a password it can be switched off"); check(c.get("/api/me").status_code == 401, "and then you have to sign in")
print(f"\n{fails} failed"); sys.exit(bool(fails))
