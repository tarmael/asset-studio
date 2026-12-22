#!/usr/bin/env python3
"""End-to-end smoke test against a running Asset Studio (AGENTS.md step 4).

Queues one full pipeline: text -> image (klein) -> 3D (hy21, 10 steps) -> texture (project, hunyuan),
waits until no job is queued or running, then reports every job it started, with errors, outputs and
peak VRAM lines from the logs. Exits non-zero if any job failed or an expected output is missing.

    python3 scripts/smoke-test.py [--url http://localhost:29995] [--timeout 7200] [--key as_...]

From this computer the default auto-login answers; otherwise pass an API key (Settings > My account),
or set ASSET_STUDIO_KEY.
"""
import argparse, json, os, sys, time, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://localhost:29995")
ap.add_argument("--timeout", type=int, default=7200, help="seconds to wait for the queue to empty")
ap.add_argument("--model", default="klein")
ap.add_argument("--shape", default="hy21")
ap.add_argument("--texture", default="project,hunyuan")
ap.add_argument("--key", default=os.environ.get("ASSET_STUDIO_KEY", ""), help="API key, if auto-login doesn't cover this computer")
a = ap.parse_args()

def call(path, body=None):
    req = urllib.request.Request(a.url + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"} | ({"Authorization": "Bearer " + a.key} if a.key else {}))
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def fail(msg):
    print(f"FAIL: {msg}"); sys.exit(1)

st = call("/api/state")
if st.get("config_error"): fail(st["config_error"])
print(f"gpu: {json.dumps(st.get('gpu'))[:200]}")
for kind, have, want in (("t2i model", st["profiles"], [a.model]), ("shape", st["shapes"], [a.shape]),
                         ("texture method", st["tex_methods"], a.texture.split(","))):
    missing = [w for w in want if w not in have]
    if missing: fail(f"{kind} not in config.json: {', '.join(missing)}")
before = {j["id"] for j in st["jobs"]}

job = call("/api/t2i", {"prompt": "a wooden treasure chest with iron bands, game asset, plain white background",
                        "name": "smoke-test", "models": [a.model], "count": 1, "seed": 42,
                        "then3d": True, "shape": [a.shape], "steps3d": 10, "texture": a.texture.split(",")})
print(f"queued t2i job {job['id']}")

t0 = time.time()
while True:
    alljobs = call("/api/state")["jobs"]
    jobs = [j for j in alljobs if j["id"] not in before]
    busy = [j for j in alljobs if j["status"] in ("queued", "running")]
    if not busy: break
    if time.time() - t0 > a.timeout: fail(f"timed out after {a.timeout}s; still busy: {[j['id'] for j in busy]}")
    running = next((j for j in busy if j["status"] == "running"), None)
    print(f"[{int(time.time() - t0):>5}s] {len(busy)} busy" + (f", running {running['kind']} {running['name']} ({running.get('stage')})" if running else ""), flush=True)
    time.sleep(15)

ok, kinds = True, {}
for j in jobs:
    kinds[j["kind"]] = kinds.get(j["kind"], 0) + 1
    print(f"\n{j['kind']:8} {j['name']:30} {j['status']}" + (f"  ERROR: {j['error']}" if j.get("error") else ""))
    for o in j["outputs"]: print(f"    {o.get('type')}: {o.get('path')}")
    for line in j.get("log", []):
        if "peak VRAM" in str(line): print(f"    {str(line).strip()}")
    if j["status"] != "done": ok = False

models = [o for j in jobs for o in j["outputs"] if o.get("type") == "model" and str(o.get("path", "")).endswith(".glb")]
images = [o for j in jobs if j["kind"] == "t2i" for o in j["outputs"] if o.get("type") == "image"]
want_models = 1 + len(a.texture.split(","))
print(f"\njobs: {kinds}; images: {len(images)}; .glb models: {len(models)} (want >= {want_models}); {int(time.time() - t0)}s")
if not images: ok = False; print("no image produced")
if len(models) < want_models: ok = False; print("too few models produced")
print("PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
