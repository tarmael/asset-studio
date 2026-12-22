"""The downloader's table of image models (scripts/image_models.py): python tests/test_image_models.py"""
import copy, json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import image_models as im

fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg)

for t in im.TIERS:
    over = [n for n in im.MODELS if im.need(n, t)[0] > t]
    check(not over, f"{t} GB: every model's estimate fits the card")
check(all(im.FILES[f][2] > 0 for n in im.MODELS for t in im.TIERS for f in im.files_of(n, t)), "every file has a size")
check(all(im.FILES[im.pick(n, 8)[0]][2] < 4 * im.GIB for n in ("klein", "flux3", "qwen")), "8 GB: one file stays under 4 GiB (Vulkan)")
check("klein9b" in im.usual(16) and "klein9b" not in im.usual(12), "klein 9B is part of the set from 16 GB up")
check((im.tier_of(7.98), im.tier_of(15.9), im.tier_of(6), im.tier_of(96)) == (8, 16, 8, 24), "cards that report a little less than their name")

d = tempfile.mkdtemp(); os.environ["MODELS_DIR"] = d; path = os.path.join(d, "config.json")
orig = open(os.path.join(HERE, "..", "config", "config.json"), encoding="utf-8").read(); open(path, "w", encoding="utf-8").write(orig)
read = lambda: json.load(open(path, encoding="utf-8")); P = lambda: read()["t2i"]["profiles"]
def have(n, t):
    for f in im.files_of(n, t): os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True); open(os.path.join(d, f), "w").close()
im.config(["flux3"], 8, path); check(open(path, encoding="utf-8").read() == orig, "nothing downloaded: config.json untouched")
have("klein", 8); have("qwen", 8); im.config(["klein", "qwen"], 8, path); check(open(path, encoding="utf-8").read() == orig, "the shipped config.json is the 8 GB set already")
have("flux3", 8); im.config(["flux3"], 8, path)
check(P()["flux3"]["defaults"]["steps"] == 16 and "Uncensored" in P()["flux3"]["files"]["--llm"] and "te=cpu" in P()["flux3"]["args"], "flux3 is added")
for n in ("klein", "klein9b"): have(n, 16)
im.config(["klein", "klein9b"], 16, path); c = read()
check(c["t2i"]["default_models"] == ["klein9b", "qwen"] and "te=cpu" not in P()["klein"]["args"] and "Q8_0" in P()["klein"]["files"]["--diffusion-model"], "16 GB: 9B is ticked instead of 4B, 4B gets better files")
im.config(["klein"], 8, path); check("te=cpu" in P()["klein"]["args"], "and back to 8 GB")
c = read(); c["t2i"]["profiles"]["klein"]["files"]["--vae"] = "/models/mine.safetensors"; json.dump(c, open(path, "w")); im.config(["klein"], 16, path)
check(read() == c, "a profile with files of your own is left alone")
print("FAILED" if fails else "all good"); sys.exit(bool(fails))
