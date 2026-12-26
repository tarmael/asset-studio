"""Materials from a photo, when files were made, and folder covers, in a temporary studio. No GPU or AI models needed.
Run: python tests/test_materials.py   (needs tests/requirements.txt)"""
import io, json, os, shutil, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp(); CFG = T + "/config.json"
shutil.copy(os.path.join(HERE, "..", "config", "config.json"), CFG)
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=CFG, GPU_SYSFS="/nonexistent", RETRY_WAIT_SECONDS="0", MODELS_ROOT=T + "/none", PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
os.makedirs(T + "/system"); sys.path.insert(0, os.path.join(HERE, "..", "app"))
import numpy as np
from PIL import Image
from fastapi.testclient import TestClient
import server as S, auth, library, packs, tile
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5)); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what, flush=True); fails.extend([] if ok else [what])
def send(url, code=200, **kw):
    r = c.post(url, **kw)
    if r.status_code != code: check(False, f"{url} -> {r.status_code} {r.text[:300]}")
    return r.json()
def png(im): b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()
def wait(jid, secs=90):
    end = time.time() + secs
    while time.time() < end and S.find(jid)["status"] in ("queued", "running"): time.sleep(0.05)
    return S.find(jid)

def bricks(w=700, h=600, bw=97, bh=41):
    """A wall whose repeat doesn't fit the picture, lit from the right, no two bricks alike."""
    y, x = np.mgrid[:h, :w]; row = y // bh; at = x + (row % 2) * (bw // 2); col = at // bw
    shade = np.random.default_rng(3).uniform(.45, .75, (h // bh + 2, w // bw + 3))[row, col]
    mortar = (y % bh < 5) | (at % bw < 5); a = np.where(mortar, .85, shade)[..., None] * np.array([1, .6, .45])
    a = a + np.random.default_rng(4).normal(0, .02, a.shape); a = a * np.linspace(.6, 1.2, w)[None, :, None]
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
def seam(a):
    """How much bigger the step over the join is than the ordinary steps inside, the worse of the two directions."""
    a = np.asarray(a.convert("RGB"), float); s = lambda b: np.abs(b[:, 0] - b[:, -1]).mean() / np.abs(np.diff(b, axis=1)).mean()
    return max(s(a), s(a.transpose(1, 0, 2)))

try:
    # ---- tile.py by itself
    wall = bricks().crop((20, 0, 620, 600)).transform((580, 580), Image.AFFINE, (1, 0, 0, 0, 1, 20)); out, used = tile.make(wall, 512)
    check(out.size == (512, 512) and seam(wall) > 2 and seam(out) < 1.35, f"opposite edges meet: step at the join {seam(wall):.2f}x before, {seam(out):.2f}x after")
    rows, cols = used[1] * 580 / 82, used[0] * 580 / 97
    check(abs(rows - round(rows)) < .06 and abs(cols - round(cols)) < .06, f"the tile holds whole bricks: {cols:.2f} across, {rows:.2f} pairs of rows")
    g = np.asarray(out.convert("L"), float); left, right = g[:, :128].mean(), g[:, -128:].mean(); w0 = np.asarray(wall.convert("L"), float)
    check(abs(left / right - 1) < .06 and w0[:, :150].mean() / w0[:, -150:].mean() < .75, "the light from one side is gone")
    same, used = tile.make(Image.fromarray(np.full((300, 300, 3), 120, np.uint8)), 512); check(np.asarray(same).std() < 2, "a plain colour stays plain")
    rng = np.random.default_rng(1); noise = Image.fromarray(rng.integers(0, 255, (512, 512, 3), dtype=np.uint8)); kept, _ = tile.make(noise, 512, light=False, join=False)
    check(np.array_equal(np.asarray(kept), np.asarray(noise)), "with both ticks off the picture is used as it is")
    check([tile.fit(n) for n in (200, 600, 1000, 1500, 4096)] == [512, 512, 1024, 1024, 2048], "the size suits the picture")

    # ---- through the studio
    threading.Thread(target=S.worker, daemon=True).start()
    fid = send("/api/folders", json={"name": "Walls"})["id"]; wide = bricks()
    j = send("/api/material/photo", files={"file": ("My wall.png", png(wide))}, data={"area": "0.1,0.1,0.571428,0.666667", "folder": fid, "size": "512"})
    check(Image.open(j["inputs"]["image"]).size == (400, 400), "only the chosen square is used")
    j = wait(j["id"]); maps = [o.get("map") for o in j["outputs"]]
    check(j["status"] == "done" and maps == ["basecolor", "height", "normal", "roughness", "ao", "tiled", None], f"all maps are made: {j['status']} {j.get('error')} {maps}")
    check(all(os.path.isfile(o["path"]) and "/library/Walls/" in o["path"].replace(os.sep, "/") for o in j["outputs"]) and seam(Image.open(j["outputs"][2]["path"])) < 1.6, "they are in the folder, and the normal map tiles too")
    check(all(j["started"] <= o["made"] <= j["finished"] for o in j["outputs"]), "every file says when it was made")
    use, notes = packs.origins(j, j["outputs"][0], S.state["jobs"]); check(not use and any("someone supplied" in n for n in notes), "an export says the photo's rights are yours to check")
    base = j["outputs"][0]["path"]; k = wait(send("/api/material/photo", data={"path": base, "tile": "0", "even": "0", "tune": json.dumps({"material": {"normal_strength": 9}})})["id"])
    check(k["status"] == "done" and k["parent"] == j["id"] and k.get("folder") == fid and np.array_equal(np.asarray(Image.open(k["outputs"][0]["path"])), np.asarray(Image.open(base))), "a picture made here: same folder, linked, pixels kept")
    f = lambda **d: {"files": {"file": ("a.png", png(wide))}, "data": d}
    for kw, why in ((f(area="0,0,1,1"), "not square"), (f(area="0.5,0.5,0.9,0.9"), "outside"), (f(area="x"), "not numbers"), (f(area="nan,0,0.5,0.58"), "nan"), (f(area="0,0,0.1,0.116667"), "too small"), (f(size="100"), "odd size"),
                    ({"data": {}}, "no picture"), ({"files": {"file": ("a.png", b"no")}}, "not a picture"), ({"files": {"file": ("a.png", png(Image.new("RGBA", (300, 300), (9, 9, 9, 0))))}}, "see-through"), ({"data": {"path": T + "/system/auth.json"}}, "a system file")):
        send("/api/material/photo", 400, **kw); check(True, "refused: " + why)
    check(not os.listdir(S.sdir("material", "processing")), "nothing is left behind by refusals")
    d = send("/api/assets/place", json={"items": [{"path": base}], "action": "duplicate", "folder": ""})["items"][0]["path"]; check(library.find(d)[1]["made"] == j["outputs"][0]["made"], "a duplicate keeps the time it was made")
    check(isinstance(c.get("/api/state").json()["utc_offset"], int), "the page knows the studio's time zone")

    # ---- covers
    cov = lambda im, code=200: send(f"/api/folders/{fid}/cover", code, files={"file": ("cover.png", png(im))})
    one = cov(Image.new("RGB", (3000, 2250), "red"))["cover"]; check(max(Image.open(one).size) == 1600 and library.get(fid)["own_cover"] and c.get("/file", params={"path": one}).status_code == 200, "a cropped cover is stored and shown")
    two = cov(Image.new("RGB", (400, 300), "blue"))["cover"]; check(not os.path.exists(one) and os.path.exists(two), "a new one replaces it")
    send(f"/api/folders/{fid}", json={"name": "Old walls"}); check(library.get(fid)["cover"] == two and os.path.exists(two), "renaming the folder keeps it")
    send(f"/api/folders/{fid}/cover", 400, files={"file": ("x.png", b"no")}); check(os.path.exists(two), "a broken file changes nothing")
    pic = j["outputs"][0]["path"]; send(f"/api/folders/{fid}", json={"cover": pic}); check(not os.path.exists(two) and not library.get(fid)["own_cover"] and os.path.isfile(pic), "an image as cover: the made one is deleted, the image isn't")
    send(f"/api/folders/{fid}", json={"cover": ""}); check(library.get(fid)["cover"] is None and os.path.isfile(pic), "back to the newest picture")
    three = cov(Image.new("RGB", (400, 300)))["cover"]; c.delete(f"/api/folders/{fid}"); check(not os.path.exists(three), "deleting the folder deletes its made cover")
    s = auth.store(); s["users"]["eve"] = {"roles": ["gen"], "api": {"enabled": True, "key": "", "hint": ""}, "created": 1, "password": ""}; auth.save()
    mine = send("/api/folders", json={"name": "Mine"})["id"]; t = auth.current.set("eve")
    try: library.mine(mine); check(False, "someone else's cover can't be changed")
    except Exception as e: check(getattr(e, "status_code", 0) == 403, "someone else's cover can't be changed")
    finally: auth.current.reset(t)
finally: shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "all good", flush=True); os._exit(1 if fails else 0)
