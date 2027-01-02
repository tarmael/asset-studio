"""Use the studio in a real browser the way a person does: start a project, draw, rip things out of a photo, send them on.

  python tests/webui.py                   # needs playwright and Chrome (or: playwright install chromium); no GPU and no models
  python tests/webui.py --show            # watch it
  python tests/webui.py --python PATH     # run the studio with another Python, e.g. native/venv/bin/python

It starts the studio without a container, in a temporary folder. Three things are stand-ins: sd-cli (draws a red shape on
white), the background remover (anything colourful is the subject) and the asset finder (things by their colour). Pictures of a failed step go into tests/webui-failed/.
"""
import argparse, json, math, os, runpy, shutil, socket, subprocess, sys, tempfile, time, traceback, urllib.request, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); FAILED = os.path.join(HERE, "webui-failed")

SD = '''import json, os, sys, time
from PIL import Image, ImageDraw
a = sys.argv[1:]; at = lambda k: a[a.index(k) + 1]
if "slow" in at("-p"): time.sleep(60)
w, h = int(at("-W")), int(at("-H")); im = Image.new("RGB", (w, h), "white")
ImageDraw.Draw(im).ellipse((w * .25, h * .15, w * .75, h * .85), fill=(200, 40, 40), outline=(60, 10, 10), width=6); im.save(at("-o"))
'''
REMBG = '''import numpy as np
from PIL import Image
def new_session(*a, **k): return None
def remove(img, session=None, only_mask=False, **k):
    a = np.asarray(img.convert("RGB"), np.int16); m = Image.fromarray(((a.max(-1) - a.min(-1) > 40) * 255).astype("uint8"))
    if only_mask: return m
    out = img.convert("RGBA"); out.putalpha(m); return out
'''

FIND = '''import json, sys
import cv2, numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(int); H, W = a.shape[:2]; found = []
for i, (part, m) in enumerate(((None, a[..., 0] - a[..., 2] > 60), (None, a[..., 2] - a[..., 0] > 60), (0, a[..., 1] > 180))):
    if not m.any(): continue
    c = max(cv2.findContours(m.astype("uint8"), 0, 2)[0], key=len)[:, 0]
    found.append({"id": i, "name": "", "score": 1, "area": float(m.mean()), "part_of": part, "backdrop": False, "box": [0, 0, 1, 1], "loops": [{"erase": False, "points": [[x / W, y / H] for x, y in c.tolist()]}]})
json.dump({"found": found, "w": W, "h": H}, open(sys.argv[2], "w"))
'''

def serve():
    """The studio itself, with its calls to sd-cli sent to the stand-in (Windows can't start a script by its name)."""
    real = subprocess.Popen
    class Popen(real):
        def __init__(self, cmd, *a, **k):
            fake = os.path.dirname(os.environ["FAKE_SD"]); isl = isinstance(cmd, list)
            super().__init__([sys.executable, os.environ["FAKE_SD"], *cmd[1:]] if isl and cmd[0] == "sd-cli" else [sys.executable, fake + "/find.py", *cmd[2:]] if isl and len(cmd) > 1 and cmd[1].endswith("find.py") else cmd, *a, **k)
    subprocess.Popen = Popen; app = os.path.join(ROOT, "app"); sys.path.insert(0, app); os.chdir(app)
    runpy.run_path(os.path.join(app, "server.py"), run_name="__main__")

def make_inputs(T):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (900, 600), (128, 128, 128)); d = ImageDraw.Draw(im)
    d.rectangle((120, 150, 400, 450), fill=(200, 60, 30)); d.ellipse((200, 230, 320, 350), fill=(240, 200, 20)); d.ellipse((560, 180, 800, 420), fill=(30, 90, 200))
    im.save(T + "/scene.png")
    open(T + "/crate.obj", "w").write("".join(f"v {x} {y} {z}\n" for x in (0, 1) for y in (0, 1) for z in (0, 1)) +
        "".join(f"f {a} {b} {c}\n" for a, b, c in ((1, 2, 4), (1, 4, 3), (5, 7, 8), (5, 8, 6), (1, 5, 6), (1, 6, 2), (3, 4, 8), (3, 8, 7), (1, 3, 7), (1, 7, 5), (2, 6, 8), (2, 8, 4))))

def start(T, py):
    with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
    os.makedirs(T + "/fake/rembg"); os.makedirs(T + "/data"); os.makedirs(T + "/bin")
    for f, s in (("sd.py", SD), ("find.py", FIND), ("rembg/__init__.py", REMBG)): open(f"{T}/fake/{f}", "w").write(s)
    sd = T + "/bin/sd-cli" + (".exe" if os.name == "nt" else ""); open(sd, "w").close(); os.chmod(sd, 0o755)
    shutil.copy(os.path.join(ROOT, "config", "config.json"), T + "/config.json")
    env = {**os.environ, "DATA": T + "/data", "STUDIO": T + "/studio", "CONFIG": T + "/config.json", "GPU_SYSFS": T + "/nogpu", "MODELS_ROOT": T + "/models", "HOST": "127.0.0.1", "PORT": str(port),
           "AS_NATIVE": "1", "AS_3D": "1", "FAKE_SD": T + "/fake/sd.py", "PYTHONPATH": T + "/fake", "PYTHONUTF8": "1", "PATH": T + "/bin" + os.pathsep + os.path.dirname(py) + os.pathsep + os.environ["PATH"]}
    log = open(T + "/server.log", "w"); p = subprocess.Popen([py, os.path.abspath(__file__), "--serve"], env=env, stdout=log, stderr=subprocess.STDOUT); url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try: urllib.request.urlopen(url + "/api/health", timeout=2); return p, url
        except OSError: time.sleep(.5)
        if p.poll() is not None: break
    print(open(T + "/server.log").read()[-4000:]); raise SystemExit("the studio didn't start")

class Person:
    def __init__(self, page, url, T): self.p, self.url, self.T, self.n, self.bad = page, url, T, 0, 0
    def state(self): return json.load(urllib.request.urlopen(self.url + "/api/state", timeout=20))
    def post(self, path, body): return urllib.request.urlopen(urllib.request.Request(self.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}))
    def step(self, what, fn):
        t = time.time(); self.n += 1
        try: fn(); print(f"ok   {what}  ({time.time() - t:.1f}s)", flush=True)
        except Exception as e:
            self.bad += 1; print(f"FAIL {what}\n{''.join(traceback.format_exception(e))[-1800:]}", flush=True); os.makedirs(FAILED, exist_ok=True)
            self.p.screenshot(path=f"{FAILED}/{self.n:02}.png"); self.p.keyboard.press("Escape"); close = self.p.locator("#modal.on [data-close]")
            if close.count(): close.first.click()
    def queue(self, click, secs=90):
        """Click something that queues a job, see it arrive, and wait until everything is done."""
        old = {j["id"] for j in self.state()["jobs"]}; click(); end = time.time() + 15
        while {j["id"] for j in self.state()["jobs"]} <= old:
            if time.time() > end: raise AssertionError("no job was added to the queue")
            time.sleep(.1)
        return self.idle(secs)
    def idle(self, secs=60):
        """Wait like a person does: until the queue is empty. Nothing may have failed."""
        end = time.time() + secs
        while time.time() < end:
            js = self.state()["jobs"]; bad = [(j["name"], j["error"]) for j in js if j["status"] == "failed"]
            if bad: raise AssertionError(f"failed jobs: {bad}")
            if not any(j["status"] in ("queued", "running") for j in js): return js
            time.sleep(.3)
        raise AssertionError("the queue never emptied")
    def loop(self, cx, cy, rx, ry):
        """A pencil loop on the outline picture; the numbers are parts of the picture's width and height."""
        b = self.p.locator("#olc").bounding_box(); w, h = self.p.evaluate("async () => { const i = new Image(); i.src = document.querySelector('#ripimg').src; await i.decode(); return [i.naturalWidth, i.naturalHeight] }")
        s = min(b["width"] / w, b["height"] / h); x0, y0 = b["x"] + (b["width"] - w * s) / 2, b["y"] + (b["height"] - h * s) / 2
        for i in range(25):
            a = i / 24 * 2 * math.pi; x, y = x0 + (cx + rx * math.cos(a)) * w * s, y0 + (cy + ry * math.sin(a)) * h * s
            self.p.mouse.move(x, y)
            if not i: self.p.mouse.down()
        self.p.mouse.up()
    def piece(self, name): self.p.locator("#rip .card", has=self.p.locator(f'b[title="{name}"]')).get_by_text("Open", exact=True).click(); self.p.locator(".riphead b", has_text=name).wait_for()

def scenario(me):
    p, T = me.p, me.T; tab = lambda ws: p.locator(f'[data-ws="{ws}"]').click(); modal = p.locator("#modal"); shown = lambda sel: p.locator(sel).first.wait_for(timeout=20000)
    def choose(click, *files):
        with p.expect_file_chooser() as f: click()
        f.value.set_files(list(files))

    def project():
        p.goto(me.url); p.locator("#projname").fill("Goblin Market"); p.get_by_role("button", name="Create project").click()
        p.locator("#place b", has_text="Goblin Market").wait_for()
        p.locator("#fnew").click(); p.locator("#fname").fill("Props"); p.get_by_role("button", name="Create").click(); p.locator("#place b", has_text="Props").wait_for()
        p.locator("#place a", has_text="Goblin Market").click(); p.locator("#place b", has_text="Goblin Market").wait_for()
    def draw():
        tab("visual"); p.locator("#prompt").fill("a red clay pot"); me.queue(p.locator("#t2igo").click); shown("#history .job.done time"); shown('.ws-visual [data-zoom]')
        p.locator(".ws-visual [data-zoom]").first.click(); modal.locator("img").wait_for(); p.keyboard.press("Escape"); modal.wait_for(state="hidden")
    def turnaround():
        p.locator("#prompt").fill("a stocky kobold scout"); p.locator("#t2igoal").select_option("turnset"); js = me.queue(p.locator("#t2igo").click); j = next(j for j in js if j["params"].get("turnaround")); views = [o.get("view") for o in j["outputs"]]
        assert views and views == ["front", "left", "back"] * (len(views) // 3), views; assert not any(o["type"] == "model" for o in j["outputs"])
        p.locator(".ws-visual [data-set3d]").first.wait_for()
    def adjust():
        p.locator(".ws-visual .card", has=p.locator("[data-adjust]")).first.locator("[data-more]").click(); p.locator(".morebox:visible [data-adjust]").click(); p.wait_for_function("document.querySelector('#t2igoal').value === 'turnset'"); assert "kobold" in p.locator("#prompt").input_value()
        p.locator("#t2iclear").click(); assert p.locator("#t2igoal").input_value() == "images"
        # a picture in a size the menu doesn't have keeps it (it went out as 0 wide, and the model refused)
        js = me.queue(lambda: p.evaluate("api('api/t2i', {prompt: 'a tall odd lamp', name: 'Odd-lamp', models: ['klein'], width: 640, height: 960, folder: target()})")); assert any(j["name"] == "Odd-lamp" for j in js), js
        card = p.locator(".ws-visual .card", has_text="Odd-lamp").first; card.wait_for(); card.locator("[data-more]").click(); p.locator(".morebox:visible [data-adjust]").click()
        p.wait_for_function("document.querySelector('#size').value === '640x960'"); js = me.queue(p.locator("#t2igo").click); assert [(j["params"]["width"], j["params"]["height"]) for j in js if "lamp" in j["params"].get("prompt", "")] and all(j["params"]["width"] == 640 for j in js if "lamp" in j["params"].get("prompt", "")), js
        p.locator("#t2iclear").click(); assert p.locator("#size").input_value() == "1024x1024"
    def board():
        tab("rip"); choose(p.locator("#boardNew").click, T + "/scene.png"); shown("#fdlist .fdrow"); assert p.locator("#fdlist .fdrow").count() == 2, "two things found, the lid is a part"
        full = "[...document.querySelectorAll('#fdlist canvas')].map(c => c.getContext('2d').getImageData(0, 0, 88, 88).data.filter((v, i) => i % 4 === 3 && v > 200).length)"
        p.wait_for_function("document.querySelectorAll('#fdlist .fdrow canvas').length === 2"); assert all(n > 1500 for n in p.evaluate(full)), "each row shows its thing"
        for w in (390, 830, 1280):
            p.set_viewport_size({"width": w, "height": 900}); p.wait_for_timeout(150); b = p.locator("#fdlist canvas").first.bounding_box(); assert (round(b["width"]), round(b["height"])) == (44, 44), f"thumbnail is {b} in a {w}px window"
        p.locator("#fdparts").check(); assert p.locator("#fdlist .fdrow").count() == 3; p.locator('[data-fm="join"]').click(); b = p.locator("#fdc").bounding_box(); s = min(b["width"] / 900, b["height"] / 600)
        at = lambda x, y: p.mouse.click(b["x"] + b["width"] / 2 + (x - 450) * s, b["y"] + b["height"] / 2 + (y - 300) * s)
        at(150, 180); at(680, 300); p.locator("#fdgo", has_text="Rip 1 piece").wait_for(); p.locator("#fdundo").click(); p.locator("#fdgo", has_text="Rip 2 pieces").wait_for()
        p.locator('[data-fm="pick"]').click(); at(680, 300); p.locator("#fdgo", has_text="Rip 1 piece").wait_for(); at(680, 300); p.locator("#fdgo", has_text="Rip 2 pieces").wait_for()
        p.locator("#fdlist input[type=text]").nth(0).fill("Box"); p.locator("#fdgo").click(); modal.wait_for(state="hidden"); p.locator('#rip .card b[title="Box"]').wait_for(); assert p.locator("#rip .card").count() == 2; assert p.locator("#notes .note", has_text="scene").count() == 0, "no note for what is already on the page"
        p.locator("#findpick").wait_for(); p.wait_for_function("document.querySelector('#ripimg')?.naturalWidth === 900")
    def exact():
        p.locator("#ripnew").click(); p.wait_for_timeout(400); assert p.locator("#olgo").is_disabled(), "nothing outlined yet"
        me.loop(.29, .5, .24, .38); p.locator("#olundo").click(); assert p.locator("#olgo").is_disabled(), "undo takes the loop away"
        p.locator("#olredo").click(); p.locator("#olname").fill("Crate"); p.locator("#olgo").click(); p.locator("#olgo", has_text="Rip next piece").wait_for(timeout=30000)
        me.loop(.755, .5, .17, .26); p.locator("#olname").fill("Orb"); p.locator("#olleft").check(); p.locator("#olgo").click()
        p.wait_for_function("document.querySelector('#olname').value === ''", timeout=30000); modal.locator("[data-close]").click()
        me.piece("Crate"); w, h = p.evaluate("async () => { const i = document.querySelector('#ripimg'); await i.decode(); return [i.naturalWidth, i.naturalHeight] }"); assert abs(w - 285) < 12 and abs(h - 305) < 12, f"cut to the object: {w}x{h}"
    def further():
        p.locator("#ripnew").click(); p.wait_for_timeout(400); me.loop(.5, .47, .26, .24); p.locator("#olname").fill("Lid"); p.locator("#olgo").click()
        p.locator("#olgo", has_text="Rip next piece").wait_for(timeout=30000); modal.locator("[data-close]").click(); p.locator("#rip .card b", has_text="Lid").wait_for()
        me.piece("Lid"); p.locator("#rip nav a", has_text="Crate").click(); p.locator(".riphead b", has_text="Crate").wait_for()
    def cleanup():
        p.locator("#rerip").click(); p.wait_for_timeout(400); modal.locator(".opts label", has_text="Clean up").click(); assert p.locator("#olwhole").is_checked(), "a piece of a photo gets its hidden parts"; js = me.queue(p.locator("#olgo").click); assert any(j["params"].get("whole") for j in js), "and the job knows"; modal.wait_for(state="hidden"); p.locator("[data-take]").nth(1).wait_for(); p.locator(".ripside .hint", has_text="hidden parts finished").wait_for(); p.locator("#rerip").click(); assert p.locator("#olwhole").is_checked(), "ripping that take again keeps the setting"; modal.locator("[data-close]").click(); p.wait_for_function("document.querySelector('#ripimg')")
    def redraw():
        p.locator('[data-remake="redraw"]').click(); p.locator("#rmnote").fill("remove the rust"); me.queue(modal.get_by_role("button", name="Redraw").click); p.locator("[data-take]").nth(2).wait_for()
        p.locator("[data-take]").first.click(); p.locator('[data-take][aria-pressed="true"]', has_text="Exact").wait_for()
        assert p.locator("[data-take] .use").count() == 1 and p.locator('[data-take][aria-pressed="true"] .use').count() == 0, "looking at a take doesn't pick it"
        p.reload(); p.locator('[data-take][aria-pressed="true"]', has_text="Exact").wait_for(); p.locator("#usebox", has_text="Take 3 is in use").wait_for()
        p.locator("#usetake").click(); p.locator('[data-take][aria-pressed="true"] .use').wait_for(); assert p.locator("#usebox").count() == 0
    def compare():
        p.locator("#compare").click(); box = modal.locator(".cmpbox"); box.wait_for(); clip = lambda: p.evaluate("document.querySelector('#cmpa').style.clipPath"); assert "50%" in clip()
        for i in ("#cmpa", "#cmpb"): assert p.evaluate("i => { const a = document.querySelector(i).getBoundingClientRect(), b = document.querySelector('.cmpbox').getBoundingClientRect(); return Math.abs(a.width - b.width) + Math.abs(a.height - b.height) + Math.abs(a.left - b.left) }", i) < 3, "both takes fill the box, so the line is where they meet"
        b = box.bounding_box(); p.mouse.move(b["x"] + b["width"] / 2, b["y"] + 50); p.mouse.down(); p.mouse.move(b["x"] + b["width"] * .2, b["y"] + 60, steps=4); p.mouse.move(b["x"] - 30, b["y"] + 60); p.mouse.move(b["x"] + b["width"] * .2, b["y"] + 60); p.mouse.up(); assert "80%" in clip(), clip()
        p.locator("#cmpr").press("ArrowRight"); assert "79%" in clip(), clip(); modal.locator('[data-cs="b"]').select_option(index=2); modal.get_by_text("Side by side").click(); assert not clip(); modal.get_by_text("Slider").click()
        modal.get_by_role("button", name="Use take 3").click(); modal.wait_for(state="hidden"); p.locator('[data-take][aria-pressed="true"] .use').wait_for(); assert p.locator('[data-take]').nth(2).get_attribute("aria-pressed") == "true"
        p.locator("[data-take]").first.click(); p.locator("#usetake").click(); p.locator("[data-take]").first.locator(".use").wait_for()
    def links():
        p.locator("#place a").first.click(); p.locator("#home .folder").first.wait_for()
        me.queue(lambda: me.post("/api/t2i", {"prompt": "a blue jug", "name": "blue-jug", "models": ["klein"]})); n = p.locator("#notes .note", has_text="blue-jug"); n.wait_for()
        n.get_by_text("View").click(); p.locator("#place b, #place a", has_text="Unsorted").first.wait_for(); p.locator(".ws-visual .card.found", has_text="blue-jug").wait_for(); assert n.count() == 0, "the note goes once followed"
        p.locator("#place a").first.click(); p.locator("#home .folder").first.wait_for(); j = p.locator("#history .job.done", has_text="blue-jug"); assert j.locator(".jp img").evaluate("async i => { await i.decode(); return i.naturalWidth }") <= 96
        p.locator("#history .job.done", has_text="Crate").first.locator(".jl").click(); p.locator(".riphead b", has_text="Crate").wait_for()
        p.evaluate("Object.defineProperty(document, 'hidden', {value: true, configurable: true})"); me.queue(lambda: me.post("/api/t2i", {"prompt": "a green cup", "name": "green-cup", "models": ["klein"]}))
        p.wait_for_function("document.title.startsWith('(1 done)')"); p.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))"); assert p.title() == "Asset Studio", p.title()
        p.locator("#notes .note", has_text="green-cup").get_by_label("Dismiss").click()
    def turn_piece():
        p.locator("#rip [data-turn]").click(); assert modal.locator("#turnstraight").is_hidden(); modal.locator("#turnkind").select_option("building"); assert modal.locator("#turnfront").is_checked() and "drawn again" in modal.locator("#turnhow").inner_text()
        assert modal.locator("#turnwords").is_hidden(); modal.locator("#turnsign").select_option("words"); modal.get_by_role("button", name="Add to queue").click(); assert modal.locator("#turnwords").is_visible(), "a sign needs its words"
        modal.locator("#turnkind").select_option(""); assert modal.locator("#turnsigns").is_hidden(); me.queue(modal.get_by_role("button", name="Add to queue").click); modal.wait_for(state="hidden")
        p.locator("#rip h3", has_text="Turnarounds").wait_for(); p.locator("#rip [data-set3d]").nth(2).wait_for()
    def steps():
        n = len(me.state()["jobs"]); api = lambda path, body: urllib.request.urlopen(urllib.request.Request(me.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}))
        api("/api/t2i", {"prompt": "slow", "models": ["klein"]})           # keeps the queue busy, so the 3D job (which needs a graphics card) only waits
        p.locator("#rip [data-to3d]").first.click(); modal.locator('[name="shape"]').first.wait_for(); assert len(me.state()["jobs"]) == n + 1, "nothing is queued before the steps are chosen"
        assert not modal.locator('[name="tex"]:checked').count(), "no texture is picked for you"; assert "pick one" in modal.locator(".flow").inner_text(); p.locator("#pipedone").click(); assert modal.is_visible() and len(me.state()["jobs"]) == n + 1, "it asks for a texture first"
        box = modal.locator('[name="tex"]').last; other = box.get_attribute("value"); modal.locator('[name="bare"]').click(); box.click(); assert not modal.locator('[name="bare"]').is_checked(); p.locator("#pipedone", has_text="Add to queue").click(); modal.wait_for(state="hidden")
        q = p.locator("#queue .job.queued", has_text="Crate"); q.wait_for(); js = me.state()["jobs"]; assert len(js) == n + 2 and any(j["kind"] == "3d" and j["status"] == "queued" and j["params"]["texture"] == [other] for j in js), "the 3D job is in the queue, with the texture chosen"
        q.get_by_role("button", name="Cancel").click(); p.locator("#history .job.cancelled", has_text="Crate").wait_for(); p.locator("#queue .job.running").get_by_role("button", name="Stop").click(); me.idle()
    def steps_elsewhere():
        n = len(me.state()["jobs"]); p.locator("#rip [data-turn]").click(); modal.locator("#turngoal").select_option("3d"); modal.get_by_role("button", name="Add to queue").click()
        modal.locator('.pipe [name="tex"]').first.wait_for(); assert p.locator("#pipedone").inner_text() == "Add to queue"; modal.locator("[data-close]").click(); modal.wait_for(state="hidden")
        was = p.evaluate("PIPE.job.tex.join()"); p.evaluate("() => many3d([{name: 'a', path: 'a.png', ref: {}}, {name: 'b', path: 'b.png', ref: {}}])"); modal.locator('.pipe [name="tex"]').first.wait_for(); assert p.locator("#pipedone").inner_text() == "Add 2 jobs to the queue"
        modal.locator('[name="bare"]').click(); p.mouse.click(3, 500); modal.wait_for(state="hidden"); assert p.evaluate("PIPE.job.tex.join()") == was, "closing it keeps the form's own choice"; assert len(me.state()["jobs"]) == n, "closing the steps queues nothing"
    def material():
        tab("visual"); p.locator('[data-tab="mat"]').click(); p.locator('[data-matmode="photo"]').click(); choose(p.locator("#matdrop").click, T + "/scene.png"); shown("#matcrop img, #matcrop canvas"); p.wait_for_timeout(300)
        js = me.queue(p.locator("#matgo").click); j = next(j for j in js if j["kind"] == "material"); assert {"height", "normal", "roughness"} <= {o.get("map") for o in j["outputs"]}, j["outputs"]
    def edit():
        tab("visual"); p.locator('[data-tab="edit"]').click(); note = p.locator("#editrefs")
        for i in (0, 1): choose(p.locator(f'[data-edit="{i}"]').click, T + "/scene.png")
        p.locator("#editprompt").fill("Make me look like the puppet"); note.wait_for(); assert "image 2" in note.inner_text(), "a reference the prompt leaves out is pointed out"
        p.locator("#editprompt").fill("Give image 1 the felt skin of Image 2"); note.wait_for(state="hidden")
        p.locator("#editprompt").fill("Make it red"); note.wait_for(); p.locator('[data-edit="1"] .x').click(); note.wait_for(state="hidden")
        js = me.queue(p.locator("#editgo").click); assert any(j["params"].get("edit") and j["status"] == "done" for j in js), js
        p.locator('[data-edit="0"] .x').click(); p.locator("#editprompt").fill("")
    def upload():
        tab("home"); p.locator("#fup").click(); p.locator("#upfile").set_input_files(T + "/crate.obj"); modal.get_by_role("button", name="Upload").click(); modal.wait_for(state="hidden", timeout=30000)
        shown('#home [data-exmenu]'); p.locator("#history .job.done", has_text="crate").first.locator(".jl").click(); p.locator("#res-models .card.found", has_text="crate").wait_for(); tab("home")
        shown('#home [data-exmenu]'); m = p.locator("#home [data-exmenu]").first       # in one go: the list may be drawn again at any moment
        p.evaluate("document.querySelector('#home [data-exmenu]').scrollIntoView({block: 'center'})"); p.wait_for_timeout(500); m.click()
        p.evaluate("scrollBy(0, scrollY > 20 ? -20 : 20)"); p.wait_for_timeout(200); assert p.locator(".exmenu").count() == 1, "a small shift of the page doesn't shut the menu"
        with p.expect_download(timeout=60000) as got: p.locator('.exmenu [data-to="stl"]').click()
        assert got.value.suggested_filename.endswith(".stl") and os.path.getsize(got.value.path()) > 84, "a model downloads as .stl"
        shown('#home [data-exmenu]'); p.wait_for_timeout(500); p.locator("#home [data-exmenu]").first.click()
        slow = []; p.route("**/file?path=slow*", lambda r: slow.append(r))        # downloads that take for ever
        p.evaluate("""() => { const box = document.createElement('div'); box.id = 'slowbox'; box.style = 'position:fixed;top:0;left:0';
            box.innerHTML = [...Array(8).keys()].map(i => `<model-viewer data-src="file?path=slow${i}"></model-viewer>`).join(''); document.body.append(box) }"""); p.wait_for_timeout(500)
        got = p.locator("#slowbox [src]").count(); assert got == 2, f"3D previews load two at a time, not {got}"
        p.evaluate("document.querySelector('#slowbox').remove()"); [r.abort() for r in slow]; p.unroute("**/file?path=slow*")
        with p.expect_download(timeout=60000) as d: p.locator('.exmenu [data-to="godot"]').click()
        assert os.path.getsize(d.value.path()) > 500, d.value.suggested_filename
    def cover():
        p.locator("#fcover").click(); modal.locator("[data-covimg]").first.click(); shown("#covsave"); p.wait_for_timeout(500); p.locator("#covsave").click(); modal.wait_for(state="hidden")
        assert next(f for f in me.state()["folders"] if f["name"] == "Goblin Market")["cover"]
    def share():
        p.locator('#home [data-place="share"]').first.click(); modal.locator("label", has_text="Props").click(); p.locator("#pgo").click(); modal.wait_for(state="hidden")
        p.locator("#home a", has_text="Props").first.click(); p.locator("#place b", has_text="Props").wait_for(); shown("#home .card img")
    def many():
        p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click(); tab("visual"); p.locator('[data-res="images"]').click(); cards = p.locator("#res-images .card"); cards.first.wait_for(); [b.click() for b in p.locator("#allvis button", has_text="Show all").all()]; n = cards.count(); assert n >= 4, n
        cards.nth(0).locator("[data-pick]").check(); cards.nth(2).locator("[data-pick]").click(modifiers=["Shift"]); bar = p.locator("#selbar"); bar.get_by_text("3 selected").wait_for()
        p.wait_for_timeout(2700); assert p.locator("#res-images .card.picked").count() == 3, "still selected after a refresh"
        with p.expect_download(timeout=30000) as d: bar.get_by_role("button", name="Download").click()
        assert len(zipfile.ZipFile(d.value.path()).namelist()) == 3 and d.value.suggested_filename == "Goblin-Market.zip", d.value.suggested_filename
        bar.get_by_role("button", name="Delete").click(); modal.get_by_role("button", name="Delete").click(); modal.wait_for(state="hidden"); p.wait_for_function(f"document.querySelectorAll('#res-images .card').length === {n - 3}"); assert bar.is_hidden()
        p.locator("#toast").get_by_role("button", name="Undo").click(); p.wait_for_function(f"document.querySelectorAll('#res-images .card').length === {n}")
        m = cards.first.locator("[data-more]"); m.click(); p.keyboard.press("Escape"); assert p.locator(".morebox:visible").count() == 0 and m.evaluate("e => e === document.activeElement"), "Escape closes the list"; m.click(); cards.first.locator("[data-del]").click(); p.wait_for_function(f"document.querySelectorAll('#res-images .card').length === {n - 1}")        # one file: no question, Undo instead
        cards.first.locator("[data-pick]").check(); bar.get_by_text("Move").click(); modal.locator("label", has_text="Props").click(); p.locator("#pgo").click(); modal.wait_for(state="hidden"); p.wait_for_function(f"document.querySelectorAll('#res-images .card').length === {n - 2}")
    def bin_page():
        tab("rip"); p.locator("#rip .card a").first.click(); p.locator("#rip nav.trail").wait_for(); k = p.locator("#rip .card").count(); p.locator("#rip [data-pick]").first.check(); bar = p.locator("#selbar"); assert bar.get_by_text("Move").count() == 0, "a piece stays on its board"
        bar.get_by_text("Select all").click(); bar.get_by_text(f"{k} selected").wait_for(); bar.get_by_role("button", name="Delete").click(); modal.get_by_role("button", name="Delete").click(); p.locator("#rip .empty", has_text="None yet").wait_for()
        p.locator("#place a").first.click(); p.locator("#home a", has_text="Bin (").click(); p.locator("#home h1", has_text="Bin").wait_for(); shown("#home .card"); assert p.locator("#home .card").count() == k + 1, "the pieces and one picture"
        p.locator("#home .card", has_text="Crate").get_by_role("button", name="Put back").click(); p.wait_for_function(f"document.querySelectorAll('#home .card').length === {k}"); p.go_back(); p.go_back(); p.locator('#rip .card b[title="Crate"]').wait_for()
        p.goto(me.url + "/#bin"); p.locator("#binall").click(); modal.get_by_role("button", name="Delete for good").click(); p.locator("#home .empty", has_text="empty").wait_for(); assert not os.listdir(T + "/studio/bin")
    def history():
        # made up jobs in the page: old ones and new ones, here and elsewhere (the page's own refresh is held back meanwhile)
        p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.wait_for(); st = me.state(); g = next(f for f in st["folders"] if f["name"] == "Goblin Market"); sub = next(f for f in st["folders"] if f["name"] == "Props")
        mk = lambda n, hours, folder, **k: {"id": n, "kind": "t2i", "name": n, "params": {"prompt": "x"}, "inputs": {}, "outputs": [], "log": [], "status": "done", "folder": folder, "ago": hours, **k}
        jobs = [mk(f"old{i}", 20 + i, g["id"]) for i in range(8)] + [mk("else", 1, None), mk("sub", 13, sub["id"], status="failed", error="no")]; rows = lambda: p.locator("#history .job .n").all_inner_texts()
        show = """([jobs, f]) => { window.api0 ??= api; refresh = async () => {}; const t = Date.now() + (S.utc_offset || 0) * 6e4; S.jobs = jobs.map(j => ({...j, finished: new Date(t - j.ago * 36e5).toISOString().slice(0, 19)})); F = f; renderQueue() }"""
        p.evaluate(show, [jobs, g["id"]]); assert rows() == ["sub", "old0", "old1", "old2", "old3"], f"the latest 5 of the project and its folders: {rows()}"
        p.evaluate(show, [jobs + [mk(f"new{i}", i, g["id"]) for i in range(7)], sub["id"]]); assert rows() == [f"new{i}" for i in range(7)], f"everything of the last 12 hours: {rows()}"
        p.evaluate(show, [jobs, "unsorted"]); assert rows() == ["else"], rows(); p.evaluate(show, [jobs, None]); assert rows()[:2] == ["else", "sub"] and len(rows()) == 5, rows()
        p.goto(me.url + "/#folder/" + g["id"]); p.reload(); p.locator("#history .job.done", has_text="Crate").first.wait_for(); assert p.locator("#history .job", has_text="blue-jug").count() == 0, "a job in Unsorted isn't this project's"
        p.locator("#clear").click(); p.locator("#history .empty", has_text="in this project yet").wait_for(); assert any(j["name"] == "blue-jug" and not j.get("cleared") for j in me.state()["jobs"]), "Clear finished leaves other projects alone"
    def look():
        p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click(); p.locator("#place b").wait_for(); tab("visual"); p.locator("#res-images .card").first.wait_for(); have = p.evaluate("assetsHere().filter(o => o.type === 'image').length")
        me.post("/api/batch", {"prompts": [f"zebra {w}" for w in "apple bread cloud drum eagle fern grape hill".split()], "models": ["klein"], "folder": p.evaluate("F")}); p.wait_for_function("n => assetsHere().filter(o => o.type === 'image').length === n + 8 && !S.jobs.some(j => j.status === 'running')", arg=have, timeout=30000)
        cards = p.locator("#res-images .card"); p.locator("#allvis button", has_text=f"Show all {have + 8}").wait_for(); assert cards.count() == 6; p.locator("#allvis button").click(); assert cards.count() == have + 8; p.locator("#allvis button").click(); assert cards.count() == 6
        q = p.locator("#lookvis [data-look=q]"); q.click(); p.keyboard.type("zebra hill", delay=30); assert cards.count() == 1 and q.input_value() == "zebra hill", "typing keeps its place while the list changes"
        p.locator("#lookvis button", has_text="Show everything").click(); p.locator("#lookvis [data-look=no3d]").check(); p.locator("#lookvis [role=status]").wait_for(); p.locator("#lookvis button", has_text="Show everything").click(); assert not p.locator("#lookvis [data-look=no3d]").is_checked()
        q.fill("nothing like this"); p.locator("#res-images .empty", has_text="Nothing here matches").wait_for(); tab("home"); assert p.locator("#home [data-look=q]").input_value() == "", "a search stays on its page"
        p.locator("#home [data-look=q]").fill("zebra drum"); assert p.locator("#home .card").count() == 1; p.locator("#home button", has_text="Show everything").click()
        assert p.evaluate("[53, 60, 2199].map(mins)") == ["53s", "1m 0s", "36m 39s"]
    def tagging():
        p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click(); tab("visual"); cards = p.locator("#res-images .card"); cards.nth(1).wait_for(); bar = p.locator("#selbar")
        cards.nth(0).locator("[data-pick]").check(); cards.nth(1).locator("[data-pick]").check(); bar.get_by_role("button", name="Tags").click(); modal.locator("#tagnew").fill("Snow & ice, lamp"); modal.get_by_role("button", name="Save").click(); modal.wait_for(state="hidden"); assert p.locator("#res-images .card .tag", has_text="lamp").count() == 2
        # one in a folder inside the project, and a piece on a board
        p.goto(me.url + "/#folder/" + next(f["id"] for f in me.state()["folders"] if f["name"] == "Props")); c = p.locator("#home .card", has=p.locator("[data-zoom]")).first; c.locator("[data-more]").click(); p.locator(".morebox:visible [data-tags]").click(); modal.locator("label", has_text="Snow & ice").click(); modal.get_by_role("button", name="Save").click(); modal.wait_for(state="hidden")
        tab("rip"); p.goto(me.url + "/#board/" + p.evaluate("bApi('').then(l => l.find(b => b.photos).id)")); p.locator(".tagrow [data-tags]").click(); modal.locator("#tagnew").fill("snow & ICE"); modal.get_by_role("button", name="Save").click(); modal.wait_for(state="hidden")
        p.locator(".tagrow .tag", has_text="Snow & ice").click(); p.locator("#home h1", has_text="Tag: Snow & ice").wait_for(); p.wait_for_function("document.querySelectorAll('#home .card').length === 4"); assert p.locator("#home .also", has_text="Goblin Market / Props").count() == 1 and p.locator("#home .meta", has_text="on the board").count() == 1
        assert "4" in p.locator(".tagbar .tag.on").inner_text(); p.reload(); p.locator("#home h1", has_text="Tag: Snow & ice").wait_for(); shown("#home .card img")
        p.locator("#tagren").click(); modal.locator("#tagname").fill("Winter"); modal.get_by_role("button", name="Save").click(); p.locator("#home h1", has_text="Tag: Winter").wait_for(); p.wait_for_function("document.querySelectorAll('#home .card').length === 4")
        p.locator("#home [data-pick]").first.check(); bar.get_by_role("button", name="Tags").click(); modal.locator("label", has_text="Winter").click(); modal.get_by_role("button", name="Save").click(); p.wait_for_function("document.querySelectorAll('#home .card').length === 3")
        p.locator("#tagoff").click(); modal.get_by_role("button", name="Remove tag").click(); p.locator("#home h1", has_text="Goblin Market").wait_for(); assert p.locator(".tagbar .tag").all_inner_texts() == ["lamp 2"], p.locator(".tagbar .tag").all_inner_texts()
        p.locator("#toast").get_by_role("button", name="Undo").click(); p.locator(".tagbar .tag", has_text="Winter 3").wait_for(); p.locator(".tagbar .tag", has_text="lamp").click(); p.wait_for_function("document.querySelectorAll('#home .card').length === 2"); p.go_back(); p.locator("#home h1", has_text="Goblin Market").wait_for()
    def grow():
        p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click(); tab("visual"); card = p.locator("#res-images .card", has=p.locator("[data-extend]")).first; card.locator("[data-more]").click(); p.locator(".morebox:visible [data-extend]").click(); size = modal.locator("#exsize")
        p.wait_for_function("/→/.test(document.querySelector('#exsize')?.textContent)"); modal.locator("[data-none]").click(); a, b = size.inner_text().replace(" pixels", "").split(" → "); assert a == b, (a, b)
        modal.get_by_role("button", name="16:9").click(); w, h = map(int, size.inner_text().replace(" pixels", "").split(" → ")[1].split(" × ")); assert abs(w / h - 16 / 9) < .02 or h > w, (w, h)
        modal.locator("[data-none]").click(); r = modal.locator('i[data-side="right"]').bounding_box(); x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2; p.mouse.move(x, y); p.mouse.down(); p.mouse.move(x + 60, y, steps=4); p.mouse.up()
        assert float(modal.locator('[data-ex="right"]').input_value()) > 5, "dragging an edge extends that side"; js = me.queue(modal.get_by_role("button", name="Add to queue").click); j = next(j for j in js if j["params"].get("extend")); assert j["status"] == "done" and j["params"]["extend"]["left"] == 0, j.get("error")
        c = p.locator("#res-images .card", has_text="extended").first; c.wait_for(); c.locator("[data-more]").click(); p.locator(".morebox:visible [data-adjust]").click(); modal.locator(".expage").wait_for(); assert float(modal.locator('[data-ex="right"]').input_value()) > 5; p.keyboard.press("Escape"); modal.wait_for(state="hidden")
    def pausing():
        p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click(); tab("visual"); b = p.locator("#pausebtn"); b.click(); assert [modal.locator(f'[name="{n}"]:checked').input_value() for n in ("ptop", "pmin", "pcancel")] == ["yes", "15", "no"]
        modal.locator("label", has_text="Other…").click(); modal.locator("#pausemin").fill("45"); modal.get_by_role("button", name="Pause", exact=True).click(); modal.wait_for(state="hidden"); p.locator("#pausetext", has_text="paused: 45 min left").wait_for(); assert b.inner_text() == "Paused · 45 min"
        p.locator('[data-tab="t2i"]').click(); p.locator("textarea#prompt").fill("a held lamp"); p.locator("#t2igo").click(); p.locator("#queue .job.queued").first.wait_for(); p.wait_for_timeout(700); assert not [j for j in me.state()["jobs"] if j["status"] == "running"]
        b.click(); modal.locator("label", has_text="No end").click(); modal.get_by_role("button", name="Save").click(); p.locator("#pausetext", has_text="no end set").wait_for()
        p.locator("#pauseresume").click(); p.locator("#pausebar").wait_for(state="hidden"); me.idle(); assert b.inner_text() == "Pause queue"
    def pinned():
        p.set_viewport_size({"width": 1280, "height": 620}); p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click(); tab("visual")
        inview = "id => { const r = document.getElementById(id).getBoundingClientRect(), t = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return r.top >= 0 && r.bottom <= innerHeight && t?.id === id }"
        for t, b in (("t2i", "t2igo"), ("i3d", "i3dgo")): p.locator(f'[data-tab="{t}"]').click(); p.evaluate("scrollTo(0, 0)"); assert p.evaluate(inview, b), f"{b} is out of view"
        p.locator('[data-tab="t2i"]').click(); assert not p.locator("#disk").is_visible(); p.locator("#hwsum").click(); assert "GB" in p.locator("#disk").inner_text() and p.locator("#disk").is_visible()
        p.keyboard.press("Escape"); assert not p.locator("#disk").is_visible(); p.locator("#hwsum").click(); p.locator("main").click(position={"x": 3, "y": 3}); assert not p.locator("#disk").is_visible(); p.set_viewport_size({"width": 1440, "height": 900})
    def back():
        p.goto(me.url); p.locator("#home", has_text="Goblin Market").wait_for(); p.goto(me.url + "/settings"); p.wait_for_load_state("networkidle"); assert p.locator("body").inner_text().strip()
    def settings():
        p.goto(me.url + "/settings?tab=_models"); p.locator("#mdlshow").wait_for(); shown = lambda: p.locator("[data-mdl]").count(); n = shown(); assert "Ordinary memory" in p.locator("#body").inner_text()
        p.locator("#mdlshow").select_option("free"); assert 0 < shown() < n and not p.locator('[data-mdl="hy21"]').count() and p.locator('[data-mdl="triposg"]').count(); p.reload(); p.locator("#mdlshow").wait_for(); assert shown() < n
        p.locator("#mdlshow").select_option("all"); assert shown() == n
        p.goto(me.url + "/settings?tab=_update"); p.locator("#repmake").click(); p.locator("#reptext").wait_for(); assert "Asset Studio report" in p.locator("#reptext").input_value(); p.locator("#repcopy").click(); p.get_by_text("Copied").wait_for()
        p.goto(me.url + "/settings?tab=_me"); p.get_by_text("No password set").wait_for(); p.locator("#pwnew").fill("test-pass-1"); p.locator("#pwnew2").fill("test-pass-1"); p.locator("#pwsave").click()
        p.get_by_text("Password set", exact=True).wait_for(); assert not p.get_by_text("No password set").count(); p.locator("#pwcur").fill("test-pass-1"); p.locator("#pwsave").click(); p.get_by_text("No password set").wait_for()
        p.goto(me.url + "/settings?tab=_access"); p.locator('[data-who="me"]').click(); assert p.locator("#alallow").input_value() == "127.0.0.1, ::1"; p.locator('[data-who="ask"]').click(); assert not p.locator("#alon").is_checked()
        p.locator("#alsave").click(); p.get_by_text("lock you out").wait_for()
    def phone():
        p.set_viewport_size({"width": 390, "height": 844}); p.goto(me.url); p.locator("#home a", has_text="Goblin Market").first.click()
        h = p.evaluate("[document.querySelector('header').offsetHeight, document.querySelector('header').innerText]"); assert h[0] < 170, f"the header is too tall for a phone: {h}"
        p.locator("#hwsum").click(); r = p.locator(".hwbox").bounding_box(); assert r["x"] >= 0 and r["x"] + r["width"] <= 390, r; p.keyboard.press("Escape")
        for ws in ("home", "visual", "rip"):
            tab(ws); p.wait_for_timeout(400); over = p.evaluate("document.documentElement.scrollWidth - innerWidth"); assert over <= 1, f"{ws} is {over}px too wide for a phone"
    def first():
        """Last: from here on the studio has a models folder with nothing in it."""
        p.set_viewport_size({"width": 1440, "height": 900}); os.makedirs(T + "/models"); p.evaluate("localStorage.clear()"); asked = []
        p.route("**/api/models/*/download", lambda r: (asked.append(r.request.url.split("/")[-2]), r.fulfill(json={})))      # (nothing is really downloaded)
        try:
            p.goto(me.url); p.wait_for_url("**/settings?tab=_start"); pick = lambda n: p.locator(f'[data-pick="{n}"]'); pick("qwen").wait_for(); assert pick("klein").is_checked() and not pick("qwen").is_checked()
            p.locator('[data-make="3d"]').check(); pick("hy21").wait_for(); p.locator('[name="stsell"][value="1"]').check(); pick("qwen").wait_for(state="detached"); p.locator("#stregion").check(); pick("hy21").wait_for(state="detached"); assert pick("triposg").is_checked()
            pick("upscaler").uncheck(); assert "Download 4 models" in p.locator("#stget").inner_text() or p.locator("#stget").is_disabled(), p.locator("#stget").inner_text()
            if p.locator("#stget").is_enabled(): p.locator("#stget").click(); p.locator("#mdlshow").wait_for(); assert asked == ["klein", "klein-outpaint", "triposg", "kandinsky3d-tex"], asked
            p.goto(me.url); p.locator(".firstrun a").wait_for(); assert "settings" not in p.url, "it only opens by itself once"
        finally: p.unroute("**/api/models/*/download"); os.rmdir(T + "/models")
    for what, fn in (("start a project, with a folder in it", project), ("draw a picture and look at it", draw), ("draw a turnaround without 3D", turnaround), ("Adjust prompt keeps the turnaround; Clear resets it", adjust),
                     ("drop a photo: its assets are found; join, undo, choose, rip", board), ("outline two things, undo, redo, rip both", exact), ("rip a piece out of a piece", further), ("re-rip with Clean up", cleanup), ("Redraw, then back to the first take", redraw),
                     ("compare two takes, use one", compare), ("job done: a note, the tab title, and links to the result", links), ("turnaround from a ripped piece", turn_piece), ("3D, choose steps: lands in the queue; cancel it", steps), ("the same steps before a turnaround's 3D and for several pictures", steps_elsewhere), ("material from a photo", material), ("edit a picture with a reference", edit), ("upload a model and export it for Godot", upload),
                     ("pick a cover photo", cover), ("share a result with a folder", share), ("select several: download, delete, undo, move", many), ("rip board: delete all pieces, put one back from the bin, empty it", bin_page), ("history: this project, last 12 hours or latest 5", history), ("search, filters and Show all", look), ("tags: several at once, one page for the whole project, rename, remove, undo", tagging), ("extend a picture: shape, dragged edge, and again", grow), ("pause the queue, change the pause, resume", pausing), ("Add to queue stays in view; the hardware box opens and closes", pinned), ("everything is there after a reload; Settings opens", back), ("settings: licences, report, password, sign-in choices", settings), ("it fits a phone", phone), ("the first time: three questions, then the models that suit you", first)):
        me.step(what, fn)
        if me.bad and me.n == 1: break                 # the page itself doesn't work: no use trying the rest

def main():
    a = argparse.ArgumentParser(); a.add_argument("--serve", action="store_true"); a.add_argument("--show", action="store_true"); a.add_argument("--python", default=sys.executable); a = a.parse_args()
    if a.serve: return serve()
    from playwright.sync_api import sync_playwright
    shutil.rmtree(FAILED, ignore_errors=True); T = tempfile.mkdtemp(); make_inputs(T); t = time.time(); srv, url = start(T, os.path.abspath(a.python))
    try:
        with sync_playwright() as pw:
            try: b = pw.chromium.launch(channel="chrome", headless=not a.show)
            except Exception: b = pw.chromium.launch(headless=not a.show)
            page = b.new_page(viewport={"width": 1400, "height": 1000}); page.set_default_timeout(10000); errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            me = Person(page, url, T); scenario(me); b.close()
        if errs: me.bad += 1; print("FAIL errors in the page:", *errs, sep="\n  ")
        else: print("ok   no errors in the page")
        if me.bad: shutil.copy(T + "/server.log", FAILED + "/server.log") if os.path.isdir(FAILED) else None; print(open(T + "/server.log").read()[-2500:])
        print(f"{me.bad} failed, {time.time() - t:.0f}s"); return 1 if me.bad else 0
    finally:
        srv.terminate(); srv.wait(20)

if __name__ == "__main__": sys.exit(main())
