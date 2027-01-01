"""The queue under bad luck: failing steps, a full disk, missing models, crashes. In a temporary studio, no GPU needed.
Run: python tests/test_queue.py   (needs the app's Python packages and httpx)"""
import errno, json, os, shutil, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp(); CFG = T + "/config.json"
shutil.copy(os.path.join(HERE, "..", "config", "config.json"), CFG)
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=CFG, GPU_SYSFS="/nonexistent", RETRY_WAIT_SECONDS="0", MODELS_ROOT=T + "/no-models",
                  PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
os.makedirs(T + "/system"); sys.path.insert(0, os.path.join(HERE, "..", "app"))
from fastapi.testclient import TestClient
import server as S, catalog, auth
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5)); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what); fails.extend([] if ok else [what])
def setting(**kw):
    cfg = json.load(open(CFG)); cfg["system"].update(kw); json.dump(cfg, open(CFG, "w"))
def until(fn, secs=15):
    end = time.time() + secs
    while time.time() < end and not fn(): time.sleep(0.05)
    return fn()
ended = lambda j: j["status"] not in ("queued", "running")
script = {}                                      # job name -> the python its one step runs
def step(job):
    S.set_stage(job, "step")
    rc = S.run_logged(job, [sys.executable, "-c", script[job["name"]]], os.path.join(job["dir"], "step.log"))
    if rc and not job.get("cancel"): raise RuntimeError(f"exit {rc}")
S.run_t2i = step; S.needs = lambda job, real=S.needs: [] if job["name"] in script else real(job)
def job(name, code): script[name] = code; return S.add_job("t2i", name, {"prompt": "x"})
def flaky(name, good_on): return f"import os,sys;p={T + '/' + name!r};n=len(open(p).read()) if os.path.exists(p) else 0;open(p,'a').write('x');print('try',n+1);sys.exit(0 if n+1>={good_on} else 1)"
tries = lambda name: len(open(f"{T}/{name}").read())
for k in S.STAGE:
    for sub in S.SUBS: os.makedirs(S.sdir(k, sub), exist_ok=True)
th = threading.Thread(target=S.worker, daemon=True); S.threads["worker"] = th; th.start()
try:
    # config.json is read while it is being saved
    bad, over = [], time.time() + 2; whole = S.config()
    def read():
        while time.time() < over:
            try: S.config()["system"]
            except Exception as e: bad.append(repr(e))
    readers = [threading.Thread(target=read) for _ in range(3)]; [t.start() for t in readers]; log_, S.log = S.log, lambda m: None; n = 0
    while time.time() < over: S.write_config(whole, "test"); n += 1
    [t.join() for t in readers]; S.log = log_; check(not bad and n > 5, f"config.json can be read while it is saved ({n} times): {bad[:2]}")

    # retries
    check(S.DEFAULT_SYSTEM["max_attempts"] == 2 and S.max_attempts() == 2, "2 attempts unless set otherwise")
    j = job("second-time", flaky("second-time", 2)); until(lambda: ended(j))
    check(j["status"] == "done" and tries("second-time") == 2 and j["retries"] == 1, "a step that fails once is tried again")
    check(sorted(f for f in os.listdir(j["dir"]) if f.startswith("step")) == ["step.log", "step.try1.log"], "both logs are kept")
    j = job("never", flaky("never", 99)); until(lambda: ended(j)); check(j["status"] == "failed" and tries("never") == 2, "and fails after the second")
    j = job("says", """print('@@{"stage": "cutting", "n": 1, "of": 2}');print('@@{"stage": "done", "note": "too large", "scale": 13}');print('peak')"""); until(lambda: ended(j))
    said = S.boards.result(open(j["dir"] + "/step.log", encoding="utf-8").read()); check((said.get("note"), said.get("scale")) == ("too large", 13), f"what a step found out can be read back from its log {said}")
    # the percentage: making a shape is nearly all of the job, and it never goes back
    d = {"kind": "3d", "params": {"shape": ["triposg"], "texture": [], "faces": 20000}, "name": "pct"}; d.update(steps_total=S.plan_steps(d), weight={"plan": S.plan_weight(d), "past": 0, "now": 0}); pct = []
    def at(p=None): d.update(progress=p) if p is not None else None; S.update_overall(d); pct.append(d["overall"])
    S.set_stage(d, "3D triposg"); at()
    for n in (1, 2): S.set_substage(d, {"stage": "part", "n": n, "of": 2}); at(); at(50); at(100)
    S.set_stage(d, "reducing to 20000 faces"); at(); S.set_stage(d, "finishing (1/1)"); at(); check(d["steps_total"] == 3 and pct == sorted(pct) and pct[2] in range(22, 27) and pct[6] >= 95, f"3D: the percentage follows the time it takes {pct}")
    j = job("bar", "print('Sampling: 40% (step 20 of 50, 300s)', flush=True);import time;time.sleep(1.5)"); until(lambda: j.get("progress") == 40, 5); check(j.get("progress") == 40, "TripoSG's own count is read"); check("Sampling: 40%" in open(j["dir"] + "/step.log", encoding="utf-8").read(), "and the log is current while it runs"); until(lambda: ended(j))
    j = job("loads", "print('|####| 180/180 - 2.15GB/s');print('|==>   |  4/16 -  20.10s/it - ETA 04:00', flush=True);import time;time.sleep(1.5)"); seen = set(); until(lambda: (seen.add(j.get("progress")), ended(j))[1]); check(seen - {None} == {25}, f"loading the model isn't counted as drawing {seen}")
    setting(max_attempts=1); j = job("once", flaky("once", 2)); until(lambda: ended(j)); check(j["status"] == "failed" and tries("once") == 1, "max_attempts 1: no retry")
    setting(max_attempts=4); j = job("four", flaky("four", 4)); until(lambda: ended(j)); check(j["status"] == "done" and tries("four") == 4, "max_attempts 4")
    j = job("refused", f"import sys;open({T + '/refused'!r},'a').write('x');sys.exit({S.REFUSED})"); until(lambda: ended(j)); check(j["status"] == "failed" and tries("refused") == 1, "an input that can't work isn't tried again")
    S.RETRY_WAIT = 30; j = job("stopped", flaky("stopped", 99)); until(lambda: j.get("retries")); c.post(f"/api/jobs/{j['id']}/cancel"); until(lambda: ended(j), 5)
    check(j["status"] == "cancelled" and tries("stopped") == 1, "Stop works while it waits to try again"); S.RETRY_WAIT = 0
    for bad in (0, 11, 1.5, "2", True):
        cfg = json.load(open(CFG)); cfg["system"]["max_attempts"] = bad
        if not any("max_attempts" in e for e in S.check_config(cfg)): check(False, f"max_attempts {bad!r} is refused")
    setting(max_attempts=2); check(S.check_config(json.load(open(CFG))) == [], "the shipped config is valid")

    # cleaning up at the very moment a job ends
    real_transfer = S.transfer; S.transfer = lambda *a, **k: (real_transfer(*a, **k), time.sleep(0.4) if a[2] == "move" else None)[0]
    j = job("just-done", "pass"); left = []
    while not ended(j): left += c.get("/api/storage").json()["leftovers"]; c.post("/api/storage/clean", json={}); time.sleep(0.02)
    S.transfer = real_transfer; check(j["status"] == "done" and os.path.isdir(j["dir"]) and not [x for x in left if "just-done" in x], "the clean-up leaves a job that is just finishing alone")

    # a full disk
    real, full = os.replace, {"on": False}
    def replace(a, b):
        if full["on"] and str(b).endswith("queue.json"): raise OSError(errno.ENOSPC, "No space left on device")
        return real(a, b)
    S.os.replace = replace; full["on"] = True
    a, b = job("disk-1", "pass"), job("disk-2", "pass"); until(lambda: ended(b))
    check((a["status"], b["status"]) == ("done", "done") and th.is_alive(), "jobs go on while the queue can't be saved")
    r = c.get("/api/health"); check(r.status_code == 200 and r.json()["warnings"] == ["save"], "health warns about it")
    check(any("can't be saved" in t for t in c.get("/api/state").json()["trouble"]), "and the page can say so")
    full["on"] = False; S.save(); check(c.get("/api/health").json()["warnings"] == [] and any(x["name"] == "disk-2" for x in json.load(open(T + "/system/queue.json"))["jobs"]), "saved again once there is room")
    S.save, keep = (lambda: (_ for _ in ()).throw(RuntimeError("anything"))), S.save; time.sleep(0.2)
    try: job("worse", "pass")
    except RuntimeError: pass
    S.wake.set(); time.sleep(1.5); S.save = keep; j = job("after", "pass"); until(lambda: ended(j)); check(th.is_alive() and j["status"] == "done", "the worker outlives any other error in saving")
    stats = S.disk_stats; S.disk_stats = lambda: {"disk_free_gb": 1.0, "disk_total_gb": 100.0}; time.sleep(0.1)
    j = job("waits", "pass"); time.sleep(1); check(j["status"] == "queued" and "disk" in c.get("/api/health").json()["warnings"], "too little disk: the queue waits")
    setting(min_free_disk_gb=0); S.wake.set(); until(lambda: ended(j)); check(j["status"] == "done" and S.disk_low() is None, "min_free_disk_gb 0: it doesn't"); S.disk_stats = stats

    # pausing
    pause = lambda **kw: c.post("/api/queue/pause", json=kw); view = lambda: c.get("/api/queue/pause").json()["pause"]; slow = "import time;time.sleep(30)"
    r = pause(); check(r.json() == {"pause": view(), "cancelled": None} and view()["paused"] and view()["left"] is None, "paused with nothing running: it starts at once, with no end")
    j = job("held", "pass"); time.sleep(.6); check(j["status"] == "queued" and c.get("/api/state").json()["pause"]["paused"], "a new job waits, and the page can say so")
    check(json.load(open(T + "/system/queue.json"))["pause"]["since"] > 0, "a restart keeps the pause")
    r = c.post("/api/queue/resume").json(); until(lambda: ended(j)); check(r["was_paused"] and j["status"] == "done" and view() is None, "Resume lets it go on")
    a = job("runs", slow); until(lambda: a["status"] == "running"); b = job("next", "pass"); pause(minutes=15); v = view()
    check((v["paused"], v["after"], v["left"]) == (False, 1, 900) and a["status"] == "running", "the running job is left to finish, and the time hasn't started")
    r = pause(minutes=15, cancel_current=True).json(); until(lambda: ended(a)); until(lambda: view()["paused"]); check(r["cancelled"] == a["id"] and a["status"] == "cancelled" and b["status"] == "queued", "cancel_current stops it, and the next one waits")
    S.state["pause"]["since"] -= 890; check(view()["left"] in (9, 10), "the time counts down"); S.state["pause"]["since"] -= 20; S.wake.set(); until(lambda: ended(b)); check(b["status"] == "done" and view() is None, "and then the queue goes on by itself")
    a = job("one", "import time;time.sleep(.5)"); b = job("two", "pass"); pause(top=False); d = job("later", "pass"); until(lambda: view()["paused"]); check((a["status"], b["status"], d["status"]) == ("done", "done", "queued"), "top false: the waiting jobs first, later ones wait")
    u = S.add_job("update", "update", {"what": "check"}); until(lambda: ended(u)); check(ended(u) and d["status"] == "queued", "an update still runs"); c.post("/api/queue/resume"); until(lambda: ended(d)); check(d["status"] == "done", "then the later one")
    check([pause(minutes=m).status_code for m in (0, 10081, "x")] == [422] * 3 and view() is None, "a silly time is refused")
    can = auth.can; auth.can = lambda p: p != "queue" and can(p); codes = (pause().status_code, c.post("/api/queue/resume").status_code, c.get("/api/queue/pause").status_code); auth.can = can; check(codes == (403, 403, 200), f"only a Queue manager may: {codes}")

    # the fan: switched off, the studio doesn't touch it
    class Card:
        fan_controllable, set = True, []
        def set_fan(self, p): self.set.append(p)
        def stats(self): return {}
    real_gpu, S.gpu, card = S.gpu, Card(), Card.set; fan = lambda **kw: c.post("/api/fan", json=kw).json()
    time.sleep(.3); fan(percent=90, auto_when_idle=False); check(card[-1] == 90, "the fan speed is set"); r = fan(percent=90, auto_when_idle=False, control=False); check(card[-1] is None and r["control"] is False, "switched off: given back to the card")
    n = len(card); fan(percent=70, auto_when_idle=False); j = job("no-fan", "pass"); until(lambda: ended(j)); S.wake.set(); time.sleep(.3); check(len(card) == n and c.get("/api/state").json()["fan"]["control"] is False, "and then left alone, also during jobs")
    fan(percent=80, auto_when_idle=True, control=True); j = job("fan", "pass"); until(lambda: ended(j)); check(80 in card[n:], "switched on again: back to the set speed"); S.gpu = real_gpu

    # models that aren't there
    check(S.absent("t2i", "klein") == [], "no models folder at all: nothing is checked")
    os.makedirs(T + "/models"); catalog.ROOT = T + "/models"; catalog._seen.clear(); s = c.get("/api/state").json()
    check(not s["profiles"] and "klein" in s["not_downloaded"].get("t2i.klein", ""), "a model that isn't downloaded isn't offered")
    r = c.post("/api/t2i", json={"prompt": "x", "models": ["klein"]}); check(r.status_code == 409 and catalog.GET + " klein" in r.json()["detail"], f"and asking for it says how to get it: {r.json()['detail']}")
    j = S.add_job("t2i", "inbox-job", {"prompt": "x", "models": ["klein"]}); until(lambda: ended(j)); check(j["status"] == "failed" and catalog.GET + " klein" in j["error"], "also for a job from the inbox")
    m = c.get("/api/models").json()["models"]; check(all(x["state"] == "not here" for x in m) and len(m) == len(catalog.MODELS), "Settings lists them all as not here")
    f = json.load(open(CFG))["t2i"]["profiles"]["klein"]["files"]
    for x in f.values():
        q = catalog.ROOT + "/" + catalog.inside(x); os.makedirs(os.path.dirname(q), exist_ok=True); open(q, "wb").truncate(catalog.FILES[catalog.inside(x)]["size"])     # (empty files of the right size)
    catalog._seen.clear(); check("klein" in c.get("/api/state").json()["profiles"], "with its files in place it is offered")
    r = c.post("/api/t2i", json={"prompt": "x"}); check(r.status_code == 200 and S.t2i_models({})[1] == ["klein"] and S.needs(r.json()) == [], f"without a choice, the default models that are here are used: {r.text[:120]}")
    check(c.post("/api/t2i", json={"prompt": "x", "models": ["klein", "qwen"]}).status_code == 409, "a missing one asked for by name is still refused")
    open(q, "wb").truncate(2**20); catalog._seen.clear(); check("klein" not in c.get("/api/state").json()["profiles"], "but not with a cut-off file")
    catalog.ROOT = T + "/no-models"; catalog._seen.clear()

    # a card that gets too hot
    sensors, heat = S.gpu_stats, {"edge_c": 50, "hotspot_c": 60}; S.gpu_stats = lambda: dict(heat); beat = T + "/beat"
    long = f"import time\nfor i in range(600):\n open({beat!r},'a').write('x'); time.sleep(0.05)"; size = lambda: os.path.getsize(beat) if os.path.exists(beat) else 0
    def still(secs=1.0): a = size(); time.sleep(secs); return size() == a
    j = job("warm", long); until(lambda: size() > 3); heat.update(hotspot_c=99); time.sleep(1.5); check(not still() and not j.get("resting"), "switched off: a hot card doesn't hold a job")
    c.post(f"/api/jobs/{j['id']}/cancel"); until(lambda: ended(j))
    if S.plat.WIN: setting(rest_at_c=88)
    else:
        heat.update(hotspot_c=60); setting(rest_at_c=88, rest_until_c=62); os.remove(beat); j = job("hot", long); until(lambda: size() > 3)
        heat.update(edge_c=74, hotspot_c=89); until(lambda: j.get("resting")); time.sleep(0.2); check(j.get("resting") == 89 and still() and j["status"] == "running", "a hot card: the job is held")
        import subprocess as sp; sp.run(["pkill", "-CONT", "-f", beat]); time.sleep(1.5); check(still(), "something else woke it up: it is held again")
        heat.update(edge_c=66, hotspot_c=67); check(still(1.5), "not before the card itself is cool"); heat.update(edge_c=61, hotspot_c=62); until(lambda: not j.get("resting")); check(not still() and j["rests"] == 1 and j["rest_seconds"] >= 1, "then it goes on by itself")
        heat.update(edge_c=74, hotspot_c=90); until(lambda: j.get("resting")); S.REST_BLIND = 2; heat.clear(); until(lambda: not j.get("resting")); check(not still(), "no reading any more (a sleeping card): it goes on too")
        heat.update(edge_c=74, hotspot_c=90); until(lambda: j.get("resting")); t = time.time(); c.post(f"/api/jobs/{j['id']}/cancel"); until(lambda: ended(j)); check(j["status"] == "cancelled" and time.time() - t < 5 and not j.get("resting"), "a job that rests can be cancelled")
        heat.update(edge_c=50, hotspot_c=60); j = job("next-one", "print('fine')"); until(lambda: ended(j)); check(j["status"] == "done", "and the next one runs")
    for bad in ({"rest_at_c": 20}, {"rest_at_c": 88, "rest_until_c": 86}, {"rest_at_c": "hot"}):
        cfg = json.load(open(CFG)); cfg["system"].update(bad); check(any("rest_at_c" in e for e in S.check_config(cfg)), f"{bad} is refused")
    setting(rest_at_c=0); S.gpu_stats = sensors

    # crashes
    with S.lock: S.state["jobs"].clear()
    os.makedirs(T + "/jobs/images/processing/crash"); q = {"id": "c1", "kind": "t2i", "name": "crash", "params": {"prompt": "x"}, "inputs": {}, "status": "running", "created": S.now(), "outputs": [], "log": [], "dir": T + "/jobs/images/processing/crash", "interrupted": 0}
    states = []
    S.current["job"] = None; wk, S.work = S.work, lambda: time.sleep(0.05); time.sleep(6)          # (the worker sits this one out)
    for i in range(3):
        json.dump({**S.state, "jobs": [q]}, open(T + "/system/queue.json", "w")); S.load(); q = S.state["jobs"][0]; states.append(q["status"]); q = dict(q, status="running")
    check(states == ["queued", "queued", "failed"], f"a job that takes the studio down three times is given up: {states}"); S.work = wk

    def boom(): raise SystemExit
    dead = threading.Thread(target=lambda: None); dead.start(); dead.join(); S.threads["watcher"] = dead
    r = c.get("/api/health"); check(r.status_code == 503 and r.json()["stopped"] == ["watcher"], "health is 503 when a thread has died")
finally: shutil.rmtree(T, ignore_errors=True)
print("\nFAILED: " + "; ".join(fails) if fails else "\nall good", flush=True); os._exit(bool(fails))
