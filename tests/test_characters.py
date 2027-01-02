"""Saved characters and the consistency LoRA through the studio's own API and worker, with a stand-in for sd-cli.

  python tests/test_characters.py        # needs fastapi, python-multipart, httpx, pillow; no GPU and no models
"""
import io, json, os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(HERE, "..", "app"); T = tempfile.mkdtemp()
os.environ.update(DATA=T + "/data", STUDIO=T + "/studio", CONFIG=T + "/config.json", GPU_SYSFS=T + "/nogpu", MODELS_ROOT=T + "/models", PATH=T + "/bin" + os.pathsep + os.environ["PATH"], FAKE_LOG=T + "/calls")
os.makedirs(T + "/bin"); os.makedirs(T + "/data")
cfg = json.load(open(os.path.join(HERE, "..", "config", "config.json"), encoding="utf-8")); P = cfg["t2i"]["profiles"]
P["klein9b"] = P["klein"] | {"files": P["klein"]["files"] | {"--diffusion-model": "/models/FLUX2-klein-9B/flux-2-klein-9b-Q3_K_M.gguf"}}
P["my-klein"] = P["klein"]; P["other"] = P["klein"] | {"files": P["klein"]["files"] | {"--diffusion-model": "/models/mine.gguf"}}
json.dump(cfg, open(T + "/config.json", "w"))
with open(T + "/bin/sd-cli", "w") as f: f.write(f"""#!{sys.executable}
import json, os, sys
from PIL import Image
a = sys.argv[1:]; at = lambda k: a[a.index(k) + 1]
assert all(os.path.isfile(a[i + 1]) for i, x in enumerate(a) if x == "-r")
open(os.environ["FAKE_LOG"], "a").write(json.dumps(a) + "\\n")
Image.new("RGB", (int(at("-W")), int(at("-H"))), (200, 30, 30)).save(at("-o"))
""")
os.chmod(T + "/bin/sd-cli", 0o755)
sys.path.insert(0, APP)
import server, catalog
from PIL import Image
from fastapi.testclient import TestClient

if os.name == "nt":       # Windows can't run a script by its first line
    run = server.run_logged; server.run_logged = lambda job, cmd, *a, **k: run(job, ([sys.executable, T + "/bin/sd-cli"] if cmd[0] == "sd-cli" else [cmd[0]]) + cmd[1:], *a, **k)

fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg, flush=True)

for kind in server.STAGE:
    for sub in server.SUBS: os.makedirs(server.sdir(kind, sub), exist_ok=True)
for d in (server.T2I_IN, server.library.disk(None)): os.makedirs(d, exist_ok=True)
server.auth.store()
threading.Thread(target=server.worker, daemon=True).start()
c = TestClient(server.app, client=("127.0.0.1", 5000), base_url="http://localhost")

def png(size=(64, 96)):
    b = io.BytesIO(); Image.new("RGB", size, (10, 200, 10)).save(b, "PNG"); b.seek(0); return b
def wait(r, secs=20):
    if r.status_code != 200: raise SystemExit(f"not queued: {r.status_code} {r.text}")
    end = time.time() + secs
    while time.time() < end:
        j = next((j for j in server.state["jobs"] if j["id"] == r.json()["id"]), None)
        if j and j["status"] not in ("queued", "running"): return j
        time.sleep(0.05)
    raise SystemExit("job never finished")
calls = lambda: [json.loads(l) for l in open(T + "/calls")]
at = lambda a, k: a[a.index(k) + 1]
refs = lambda a: [os.path.basename(a[i + 1]) for i, x in enumerate(a) if x == "-r"]
def new(n=1, **data): return c.post("/api/characters", data={"name": "Mira", **data}, files=[("files", (f"p{i}.png", png())) for i in range(n)])
def draw(**kw): return c.post("/api/t2i", json={"prompt": "running in the rain", "models": ["klein"], "character": "mira"} | kw)

check(c.post("/api/t2i", json={"prompt": "a lamp", "models": ["klein"], "width": 0}).status_code == 422, "a picture 0 wide is refused, not queued to fail")

# ---- saving
r = new(2, notes="silver hair, blue ribbon."); check(r.status_code == 200 and len(r.json()["pictures"]) == 2, f"a character is saved from two pictures {r.text[:80] if r.status_code != 200 else ''}")
mira = r.json(); st = c.get("/api/state").json()["characters"]
check([x["name"] for x in st["list"]] == ["Mira"] and st["models"] == ["klein", "klein9b", "my-klein"], f"the page gets it, for klein 4B, 9B and copies of them only: {st['models']}")
check(c.get("/file", params={"path": mira["pictures"][0]}).status_code == 200, "its pictures can be shown")
for why, code, r in [("the same name", 409, new(name="MIRA")), ("no picture", 400, new(0, name="a")), ("five pictures", 400, new(5, name="a")), ("no name", 400, new(name="  ")),
                     ("a file outside the studio", 400, new(0, name="a", paths=json.dumps([T + "/config.json"]))), ("not a picture", 400, c.post("/api/characters", data={"name": "a"}, files=[("files", ("x.png", io.BytesIO(b"hi")))]))]:
    check(r.status_code == code, f"refused: {why} ({r.json().get('detail')})")
check(len(os.listdir(T + "/studio/characters")) == 1, "refused ones leave nothing behind")

# ---- drawing
j = wait(draw()); a = calls()[-1]; m = j["outputs"][0]["meta"]
check(j["status"] == "done" and refs(a) == ["character1.png", "character2.png"], "both pictures reach klein")
check("silver hair, blue ribbon" in at(a, "-p") and at(a, "-p").endswith("running in the rain"), "with what must stay the same, then the prompt")
check(m["prompt"] == "running in the rain" and m["character"] == "Mira" and "edit" not in m, "the result remembers the prompt as written, and who it is")
check(at(a, "-W") == "1024", "the size is the one asked for")
wait(draw(models=[])); check(at(calls()[-1], "--diffusion-model").endswith("4b-Q6_K.gguf") and len(calls()) == 2, "no model named: the usual ones that can, not qwen")
wait(draw(models=["klein9b"], style="toon")); a = calls()[-1]; check("9b" in at(a, "--diffusion-model") and "Cartoon" in at(a, "-p") and refs(a), "klein 9B, together with a style")
for why, code, kw in [("qwen", 400, {"models": ["klein", "qwen"]}), ("a model of your own", 400, {"models": ["other"]}), ("nobody by that name", 404, {"character": "Bob"})]:
    r = draw(**kw); check(r.status_code == code, f"refused: {why} ({r.json().get('detail')})")
r = c.post("/api/batch", json={"prompts": ["one", "two"], "models": ["klein"], "character": mira["id"]}); js = [wait(type("R", (), {"status_code": 200, "json": lambda s, x=x: x})()) for x in r.json()["jobs"]]
check(all(len(x["inputs"]) == 2 and x["status"] == "done" for x in js), "a batch draws it in every picture")
n = len(calls()); server.views_to_3d = lambda *a: None; wait(draw(turnaround=True)); t = calls()[n:]
check(len(t) == 3 and refs(t[0]) == ["character1.png", "character2.png"] and all(len(refs(x)) == 1 and "front" in refs(x)[0] for x in t[1:]), "a turnaround: the front from its pictures, side and back from the front")
# ---- turnarounds: only the pictures, from a picture, and a model from a finished one
made = []; server.views_to_3d = lambda j, model, views, then: made.append((model, sorted(views), then)) or j
def turn(path, **kw): return c.post("/api/turnaround", json={"path": path, "models": ["klein"]} | kw)
j = wait(c.post("/api/t2i", json={"prompt": "a knight", "models": ["klein"], "turnaround": True, "views_only": True}))
check([o["view"] for o in j["outputs"]] == ["front", "left", "back"] and not made and "then3d" not in j["params"], "views_only: three pictures and no model")
wait(c.post("/api/t2i", json={"prompt": "a knight", "models": ["klein"], "turnaround": True})); check(len(made) == 1, "without it, a model as before"); made.clear()
check(c.post("/api/t2i", json={"prompt": "a knight", "views_only": True}).status_code == 400, "views_only alone is refused")
long = "A squat goblin, three-quarter front view. A deep void in its hood with two yellow eyes. A torn cape down its back, plain background."
n = len(calls()); j2 = wait(c.post("/api/t2i", json={"prompt": long, "models": ["klein"], "turnaround": True, "views_only": True})); f, l, b = (at(x, "-p") for x in calls()[n:])
check(long in f and all("A torn cape down its back" in x and "yellow" not in x and "three-quarter" not in x and "{" not in x for x in (l, b)), "side and back don't hear what the front looks like, only what is behind")
check([bool(o.get("same")) for o in j2["outputs"]] == [False, True, True], "a view that is the front again is marked")
cfg["turnaround"] = {"side": server.OLD_VIEWS[0], "back": "From behind. {prompt}"}; json.dump(cfg, open(T + "/config.json", "w")); tc = server.turnaround_cfg()
check(tc["side"] == server.DEFAULT_TURNAROUND["side"] and tc["back"] == "From behind. {prompt}", "a config with the old wording gets the new one, your own wording stays")
im = Image.new("RGBA", (64, 64), (255, 255, 255, 240)); im.putpixel((5, 5), (0, 0, 0, 255)); q = T + "/q.png"; im.save(q); server.flatten(q)
im = Image.new("RGBA", (64, 64), (9, 9, 9, 0)); im.putpixel((5, 5), (0, 0, 0, 255)); k = T + "/k.png"; im.save(k); server.flatten(k)
check(Image.open(q).mode == "RGB" and Image.open(q).getpixel((0, 0)) == (255, 255, 255) and Image.open(k).mode == "RGBA", "a faint see-through layer goes, a real cut-out stays")
from PIL import ImageDraw
def tower(x, f): im = Image.new("RGB", (200, 200), "white"); d = ImageDraw.Draw(im); d.rectangle((40, 100, 160, 180), fill=(40, 20, 60)); d.rectangle((x, 20, x + 30, 100), fill=(40, 20, 60)); im.save(f); return f
check(server.unflipped(tower(40, T + "/a.png"), tower(40, T + "/b.png")) and not server.unflipped(tower(130, T + "/c.png"), T + "/b.png"), "a building's back with the front's outline is noticed, a mirrored one is right")
n = len(calls()); h = wait(turn(pic0 := j["outputs"][0]["path"], subject="building", prompt="a red door")); x = calls()[n:]
check(len(x) == 3 and "front elevation" in at(x[0], "-p") and "rear elevation" in at(x[2], "-p") and all("a red door" in at(y, "-p") and "{" not in at(y, "-p") and len(refs(y)) == 1 for y in x), "a building: the front is drawn again, then side and back in their own words")
n = len(calls()); wait(turn(pic0, subject="building", keep_front=True)); check(len(calls()) == n + 2 and turn(pic0, subject="ship").status_code == 400, "keep_front keeps the picture; other subjects are refused")
check("without lettering or signs" in at(x[0], "-p") and "no sign, no lettering" in at(x[1], "-p"), "without a sign the model is told so")
n = len(calls()); wait(turn(pic0, subject="building", sign_words=' FERROX  "SYNDICATE" ', front_notes="a purple panel")); x = calls()[n:]
check('with its "FERROX SYNDICATE" sign flat' in at(x[0], "-p") and "without lettering" not in at(x[0], "-p"), "the words on the sign are spelled out")
check("a purple panel" in at(x[0], "-p") and not any("purple panel" in at(y, "-p") for y in x[1:]), "the front's lights are only told to the front")
n = len(calls()); wait(turn(pic0, subject="building", sign="picture")); check("banner or symbol" in at(calls()[n], "-p"), "a banner without words")
check(turn(pic0, subject="building", sign="words").status_code == 400 and turn(pic0, subject="building", sign="neon").status_code == 400 and turn(pic0, subject="building", sign_words="x" * 61).status_code == 400, "a sign needs its words, and not too many")
import extend, numpy as np
g = Image.fromarray(np.dstack([np.tile(np.linspace(20, 230, 300), (200, 1)), np.tile(np.linspace(30, 200, 200)[:, None], (1, 300)), np.full((200, 300), 90)]).astype(np.uint8)); src = server.library.disk(None) + "/scene.png"; g.save(src)
n = len(calls()); e = wait(c.post("/api/extend", json={"path": src, "left": .5, "bottom": .25, "note": "a stone bridge.", "seed": 7})); x = calls()[n]; big = Image.open(e["outputs"][0]["path"])
check(e["status"] == "done" and big.size == (450, 250) and e["outputs"][0]["meta"]["extend"]["left"] == .5, f"a picture is extended at its own size {big.size}")
check(at(x, "-p") == "Fill the green spaces according to the image. a stone bridge.<lora:flux-outpaint-lora:1.1>" and "--lora-model-dir" in x and int(at(x, "-W")) % 32 == 0, "the outpainting LoRA and the words for the new part are used")
check((np.asarray(big)[:180, 172:450] == np.asarray(g)[:180, 22:300]).all() and np.asarray(big)[240, 10, 0] > 150, "inside the join the picture's own pixels are untouched; the new part is what was drawn")
cut = np.dstack([np.asarray(g), np.zeros((200, 300), np.uint8)]); cut[60:140, 100:200, 3] = 255; src2 = server.library.disk(None) + "/piece.png"; Image.fromarray(cut).save(src2)
e = wait(c.post("/api/extend", json={"path": src2, "left": .25, "right": .25, "seed": 7})); big = np.asarray(Image.open(e["outputs"][0]["path"]).convert("RGB")).astype(int); own = big[:, 75:375]
check(e["status"] == "done" and (own[60:140, 100:200] == np.asarray(g)[60:140, 100:200]).all() and own[30:170, 30:270].min(-1)[np.asarray(cut)[30:170, 30:270, 3] == 0].max() < 250, "round a cut-out piece, what was drawn is kept: no white box")
check([c.post("/api/extend", json={"path": src, **b}).status_code for b in ({}, {"left": 2}, {"left": 1.2, "top": 1.2}, {"left": .5, "models": ["klein9b"]})] == [400] * 4, "nothing to extend, too much, and a model that can't are refused")
import struct
h = json.dumps({"base_model.model.a.lora_A.weight": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}).encode(); open(T + "/l.safetensors", "wb").write(struct.pack("<Q", len(h)) + h + b"\x01\x02"); out = open(extend.names(T + "/l.safetensors", T + "/o/l.safetensors"), "rb").read(); k = struct.unpack("<Q", out[:8])[0]
check(list(json.loads(out[8:8 + k])) == ["diffusion_model.a.lora_A.weight"] and out[8 + k:] == b"\x01\x02", "the LoRA's parts are renamed for the engine, its weights aren't touched")
pic = j["outputs"][0]["path"]; n = len(calls()); t = wait(turn(pic, prompt="a red cape", seed=5)); a = calls()[n:]
check(len(a) == 2 and all(refs(x)[0].endswith("_front.png") for x in a) and "a red cape" in at(a[0], "-p"), "from a picture: only the side and back are drawn, with it as the reference")
check([o["view"] for o in t["outputs"]] == ["front", "left", "back"] and all(os.path.isfile(o["path"]) for o in t["outputs"]) and not made, "the set has all three pictures")
r = c.post("/api/turnaround/3d", json={"path": t["outputs"][1]["path"], "texture": ["project"]})
check(r.status_code == 200 and made[0][:2] == ("klein", ["back", "front", "left"]) and made[0][2]["texture"] == ["project"], f"a model from a finished turnaround {r.text[:80] if r.status_code != 200 else ''}"); made.clear()
wait(turn(pic, then3d=True)); check(len(made) == 1, "or in one go")
b = c.post("/api/boards", files=[("files", ("photo.png", png((200, 300))))]).json(); t = wait(turn(b["sources"][0]["path"]))
check(t.get("board", {}).get("board") == b["id"], "one made from a board's picture is listed on its board")
for why, r in [("a file outside the studio", turn(T + "/config.json")), ("a file that is gone", turn(pic + "x")), ("a model that isn't there", turn(pic, models=["nope"])), ("3D from an ordinary picture", c.post("/api/turnaround/3d", json={"path": b["sources"][0]["path"]}))]:
    check(r.status_code == 400, f"refused: {why} ({r.json().get('detail')})")
wait(c.post("/api/t2i", json={"prompt": "a cat", "models": ["klein"]})); a = calls()[-1]
check("-r" not in a and at(a, "-p") == "a cat" and "--lora-model-dir" not in a, "without a character nothing changes")

# ---- the consistency LoRA
r = draw(models=["klein9b"], consistency=True); check(r.status_code == 409 and "klein9b-consistency" in r.json()["detail"], f"not downloaded: {r.json()['detail']}")
rel = catalog.MODELS["klein9b-consistency"]["files"][0]; os.makedirs(os.path.dirname(T + "/m/" + rel))
with open(T + "/m/" + rel, "wb") as f: f.truncate(catalog.FILES[rel]["size"])
real, catalog.ROOT = catalog.ROOT, T + "/m"; gone, catalog.missing = catalog.missing, lambda *a: []       # (only the LoRA is there)
check(c.get("/api/state").json()["characters"]["lora"] == ["klein9b"], "downloaded: offered for klein 9B")
n = len(calls()); j = wait(draw(models=["klein", "klein9b"], consistency=True)); four, nine = calls()[n:]
check("<lora:" not in at(four, "-p") and "--lora-model-dir" not in four, "4B is drawn without it")
name = os.path.splitext(os.path.basename(rel))[0]
check(at(nine, "-p").endswith(f"<lora:{name}:1>") and at(nine, "--lora-model-dir") == server.plat.real("/models/FLUX2-klein-9B"), "9B gets it")
check([o["meta"].get("consistency") for o in j["outputs"]] == [None, True] and "<lora" not in j["outputs"][1]["meta"]["prompt"], "only that result says so")
check(draw(consistency=True).status_code == 400, "refused with 4B alone")
check(draw(models=["klein9b"], character="", consistency=True).status_code == 400, "refused with nothing to be consistent with")
ed = lambda **d: c.post("/api/edit", data={"prompt": "red cape", "models": "klein9b", **d}, files=[("files", ("a.png", png()))])
wait(ed(consistency="1")); check("<lora:" in at(calls()[-1], "-p"), "an edit can use it"); wait(ed()); check("<lora:" not in at(calls()[-1], "-p"), "but only when asked")
catalog.ROOT, catalog.missing = real, gone

# ---- deleting
may = server.auth.can; server.auth.can = lambda p: p != "queue" and may(p); owner = server.characters.can_change
server.characters.can_change = lambda x: False; check(c.post(f"/api/characters/{mira['id']}/delete").status_code == 403, "someone else's can't be deleted"); server.characters.can_change = owner; server.auth.can = may
check(c.post("/api/characters/../delete").status_code in (404, 405) and c.post("/api/characters/nonsense/delete").status_code == 404, "only a real one")
r = draw(); check(c.post(f"/api/characters/{mira['id']}/delete").status_code == 200 and wait(r)["status"] == "done", "a job queued before still finishes")
check(draw().status_code == 404 and not os.listdir(T + "/studio/characters"), "and it is gone")
server.auth.can = lambda p: not p.startswith("gen."); check(c.get("/api/characters").status_code == 403 and c.get("/api/state").json()["characters"]["list"] == [], "hidden without permission for klein"); server.auth.can = may
print("FAILED" if fails else "all good", flush=True); os._exit(bool(fails))
