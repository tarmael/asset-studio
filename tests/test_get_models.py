"""The model downloader (scripts/get_models.py) against a small server on this computer: resume, damage, refusals.
Run: python tests/test_get_models.py"""
import hashlib, http.server, json, os, re, shutil, subprocess, sys, tempfile, threading
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp(); SRC = os.path.join(HERE, "..", "scripts"); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what); fails.extend([] if ok else [what])
for f in os.listdir(SRC):
    if f.endswith((".py", ".sh", ".json")): os.makedirs(T + "/scripts", exist_ok=True); shutil.copy(os.path.join(SRC, f), T + "/scripts/" + f)
man = json.load(open(T + "/scripts/models.json")); name = "upscaler"; files = man["models"][name]["files"]
DATA = {f: (f.encode() * 90000)[:1_500_000 + i] for i, f in enumerate(files)}
for f in files: man["files"][f] |= {"size": len(DATA[f]), "sha256": hashlib.sha256(DATA[f]).hexdigest()}; man["files"][f].pop("git", None)
json.dump(man, open(T + "/scripts/models.json", "w"))
mode, seen = {"now": "ok"}, []
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        seen.append((self.path, self.headers.get("Range"))); m = mode["now"]
        d = next((DATA[f] for f in files if os.path.basename(f) in self.path), None)
        if m == "deny" or d is None: self.send_response(401 if m == "deny" else 404); self.end_headers(); return
        if m == "junk": d = b"<html>sorry</html>" + d[18:]
        at = int(re.match(r"bytes=(\d+)-", self.headers["Range"])[1]) if self.headers.get("Range") else 0
        self.send_response(206 if at else 200); self.send_header("Content-Length", str(len(d) - at))
        if at: self.send_header("Content-Range", f"bytes {at}-{len(d) - 1}/{len(d)}")
        self.end_headers()
        if m == "cut" and not at: self.wfile.write(d[:700_000]); self.wfile.flush(); self.connection.close(); return
        self.wfile.write(d[at:])
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
def run(*a, **env):
    r = subprocess.run([sys.executable, T + "/scripts/get_models.py", *a], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "HF_ENDPOINT": f"http://127.0.0.1:{srv.server_port}", "MODELS_DIR": T + "/models", "RETRY_WAIT": "0", "CONFIG": os.path.join(HERE, "..", "config", "config.json"), **env})
    return r.returncode, r.stdout + r.stderr
at = lambda f: os.path.join(T, "models", f); here = lambda: all(os.path.isfile(at(f)) and open(at(f), "rb").read() == DATA[f] for f in files)
try:
    mode["now"] = "junk"; rc, out = run("get", name); check(rc != 0 and not any(os.path.exists(at(f)) for f in files), "a file with the wrong contents is never put in place")
    mode["now"] = "cut"; seen.clear(); rc, out = run("get", name); check(rc == 0 and here() and any(r for _, r in seen), f"a broken connection carries on where it stopped")
    check(all("/resolve/" + man["files"][f]["rev"] + "/" in p for p, _ in seen for f in files if os.path.basename(f) in p), "and always asks for the pinned version")
    mode["now"] = "ok"; seen.clear(); rc, out = run("get", name); check(rc == 0 and not seen, "files that are there aren't downloaded again")
    with open(at(files[0]), "r+b") as f: f.seek(1000); f.write(b"damaged")
    rc, out = run("verify", name); check(rc != 0 and os.path.basename(files[0]) in out, "verify finds a damaged file")
    os.truncate(at(files[0]), 1000); rc, out = run("get", name); check(rc == 0 and here(), "a cut-off file is fetched again")
    shutil.rmtree(T + "/models"); mode["now"] = "deny"; rc, out = run("get", name); check(rc != 0 and "Traceback" not in out, "a refusal is an error in words: " + out.strip().splitlines()[-1][:110])
    rc, out = run("get", "nonsense"); check(rc != 0 and "nonsense" in out and "Traceback" not in out, "an unknown name")
    man["files"][files[0]]["size"] = 10**16; json.dump(man, open(T + "/scripts/models.json", "w")); mode["now"] = "ok"; seen.clear()
    rc, out = run("get", name); check(rc != 0 and not seen and "Traceback" not in out, "not enough disk space: nothing is started")
finally: srv.shutdown(); shutil.rmtree(T, ignore_errors=True)
print("\nFAILED: " + "; ".join(fails) if fails else "\nall good"); sys.exit(bool(fails))
