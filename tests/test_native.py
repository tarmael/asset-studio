"""The install without a container: Windows paths, the launcher and the plain PyTorch rasterizer. No GPU or network needed.
Run: python tests/test_native.py   (the rasterizer part needs torch and is skipped without it)"""
import json, ntpath, os, re, shutil, signal, subprocess, sys, tempfile, time, types, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); T = tempfile.mkdtemp(); fails = []
sys.path[:0] = [os.path.join(REPO, "app"), os.path.join(REPO, "scripts")]
def check(ok, what): print("ok  " if ok else "FAIL", what); fails.extend([] if ok else [what])
import plat, native
try:
    # paths, with this system's rules and with Windows' (its path functions work anywhere)
    j = os.path.join; a = j(T, "lib", "Goblins")
    check(plat.under(j(a, "x.png"), a) and plat.under(a, a) and not plat.under(a + " 2", a), "a folder isn't inside one whose name it starts with")
    check(plat.rebase(j(a, "sub", "x.png"), a, j(T, "new")) == j(T, "new", "sub", "x.png") and plat.rebase(a + "2", a, "n") == a + "2" and plat.rebase(None, a, "n") is None, "paths follow a moved folder")
    src = open(plat.__file__, encoding="utf-8").read()
    fake = types.SimpleNamespace(**{k: getattr(os, k) for k in ("environ", "symlink", "link", "replace", "rename")}, name="nt", path=ntpath, sep="\\")
    ns = {"os": fake, "__name__": "plat_win"}; exec(compile(src.replace("import json, mimetypes, os, signal,", "import json, mimetypes, signal,"), "plat_win", "exec"), ns)
    ns["MODELS"], ns["AUDIO"] = r"D:\AI\models", r"D:\AI\native\audio"
    check(ns["real"]("/models/diffusion/x.gguf") == r"D:\AI\models\diffusion\x.gguf", "config.json's model files are found on Windows")
    check(ns["real"]("/audio/ace/bin/python") == r"D:\AI\native\audio\ace\Scripts\python.exe" and ns["real"]("--steps") == "--steps", "and the audio programs")
    check(ns["under"](r"D:\Studio\Jobs\a\x.png", "d:\\studio\\jobs") and not ns["under"](r"D:\Studio\Jobs2", r"D:\Studio\Jobs"), "Windows folders compare without regard to case")
    check(ns["rebase"](r"C:\s\a\b.png", r"C:\s\a", r"C:\s\c d") == r"C:\s\c d\b.png", "moved folders on Windows")
    used = open(os.path.join(REPO, "app", "storage.py"), encoding="utf-8").read(); check('startswith("/")' not in used, "the disk cleanup sees Windows paths as in use")

    # what there is to know about the computer
    total, free = plat.memory(); check(0 < free <= total, "memory"); i, t = plat.cpu_times(); check(0 <= i <= t and t > 0, "processor time")
    p = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(1,flush=True);time.sleep(60)"], stdout=subprocess.PIPE, start_new_session=True)
    p.stdout.readline(); plat.kill_tree(p, force=True); check(p.wait(10) is not None, "a model run can be stopped")

    # Blender: unpacked whole or not at all, and the same one in every install
    import get_blender as gb, tarfile, zipfile
    for ext in (".tar.xz", ".zip"):
        box = j(T, "blender-9-" + ext[1:3]); os.makedirs(box); open(j(box, os.path.basename(gb.program(""))), "w").close(); arc = j(T, "b" + ext)
        if ext == ".zip":
            with zipfile.ZipFile(arc, "w") as z: z.write(gb.program(box), "blender-9/" + os.path.basename(gb.program(box)))
        else:
            with tarfile.open(arc, "w:xz") as t: t.add(box, "blender-9")
        gb.unpack(arc, j(T, "bl")); check(gb.here(j(T, "bl")) and not os.path.exists(j(T, "bl.new")), f"Blender unpacks from {ext}")
    os.remove(j(T, "bl", "asset-studio-version")); check(not gb.here(j(T, "bl")), "one without its mark is fetched again")
    check(all("get_blender.py /opt/blender" in open(os.path.join(REPO, "docker", n), encoding="utf-8").read() for n in ("Dockerfile.nvidia", "Dockerfile.rocm", "Dockerfile.rocm-dev")), "the containers use the same script")

    # the installer: right downloads, and the versions the Dockerfiles use
    docker = {n: open(os.path.join(REPO, "docker", n), encoding="utf-8").read() for n in ("Dockerfile.nvidia", "Dockerfile.rocm", "Dockerfile.audio")}
    ref = re.search(r"SDCPP_REF=(\w+)", docker["Dockerfile.nvidia"])[1]; check(all(ref[:7] in f for l in native.SD_FILES.values() for f, _ in l if f.startswith("sd-")), "stable-diffusion.cpp is the version of the Dockerfiles")
    check(all(re.fullmatch(r"[0-9a-f]{64}", s) for l in native.SD_FILES.values() for _, s in l), "with a checksum for each file")
    check(all(c[:7] in docker["Dockerfile.nvidia"] and c[:7] in docker["Dockerfile.rocm"] for _, c, _ in native.CODE), "so is the 3D models' code")
    nums = lambda t: dict(re.findall(r"([\w-]+)(?:\[\w+\])?==([\d.]+)", t)); d = nums(docker["Dockerfile.nvidia"]); here = nums(" ".join(native.PACKAGES))
    check(all(d.get(k, v) == v for k, v in here.items()), "and the pinned Python packages"); d = nums(docker["Dockerfile.audio"]); here = nums(" ".join(x for pair in native.AUDIO.values() for l in pair for x in l))
    check(all(d.get(k, v) == v for k, v in here.items()), "and those for audio")
    for f in ("install.bat", "start.bat", "models.bat"):
        b = open(os.path.join(REPO, f), "rb").read(); check(b.count(b"\r\n") == b.count(b"\n") > 0 and b.isascii(), f"{f} has Windows line ends")
    ps = open(os.path.join(REPO, "scripts", "install-windows.ps1"), "rb").read(); sh = open(os.path.join(REPO, "install.sh"), encoding="utf-8").read()
    check(ps.isascii() and re.search(rb'version = "([\d.]+)"', ps)[1].decode() == re.search(r"VERSION=([\d.]+)", sh)[1], "both installers use the same uv")

    # the launcher runs the studio with this install's folders, only for this computer, and starts it again when it asks for that
    native.N = T; native.STATE = j(T, "install.json"); native.VENV = j(T, "venv"); native.note(gpu="none", done=True)
    e = native.environment(1234); check(e["HOST"] == "127.0.0.1" and e["AS_3D"] == "0" and e["MODELS_ROOT"].endswith("models") and e["PATH"].startswith(j(T, "bin", "sd")), "folders and port")
    native.note(gpu="nvidia"); check(native.environment()["AS_3D"] == "1", "3D when there is a card for it")
    app = j(T, "repo", "app"); os.makedirs(app); native.ROOT = j(T, "repo"); native.python_in = lambda env: sys.executable; native.repo = lambda *p: j(T, "repo", *p)
    open(j(app, "server.py"), "w").write(f"import os,sys\np={j(T, 'runs')!r}\nn=os.path.getsize(p) if os.path.exists(p) else 0\nopen(p,'a').write('x')\nsys.exit(75 if n<2 else 0)")
    args = types.SimpleNamespace(port=29876, lan=False, no_browser=True, reset_password=None)
    check(native.start(args) == 0 and os.path.getsize(j(T, "runs")) == 3, "a restart asked for by the updater is done")
    signal.signal(signal.SIGTERM, signal.SIG_DFL)

    # the end of an install says what works, what doesn't and what to do now, also in a file
    native.note(gpu="nvidia", card="Test card", audio=False, checks={"the studio": True, "texturing": False}); native.summary(False); t = open(j(T, "INSTALLED.txt"), encoding="utf-8").read()
    check("NOT EVERYTHING WORKS" in t and "FAILED:         texturing" in t and "Test card" in t and "It isn't running yet" in t and "--audio" in t, "the summary names what failed")
    native.note(checks={"the studio": True}); native.summary(True); t = open(j(T, "INSTALLED.txt"), encoding="utf-8").read(); check("FAILED" not in t and t.startswith("ASSET STUDIO IS INSTALLED\n"), "and says so when all is well")
    check(native.ask_start() is False, "it doesn't wait for an answer when nobody is there")
    if os.name == "nt":          # a real shortcut, made and read back by Windows
        desk = j(T, "it's a desktop"); os.makedirs(desk); open(j(T, "repo", "start.bat"), "w").close(); lnk = j(desk, "Asset Studio.lnk")
        target = lambda: subprocess.run(["powershell", "-NoProfile", "-Command", "(New-Object -ComObject WScript.Shell).CreateShortcut($env:AS_T).TargetPath"], env=os.environ | {"AS_T": lnk}, capture_output=True, text=True).stdout.strip()
        check(native.shortcut(desk) and os.path.isfile(lnk) and os.path.samefile(target(), j(T, "repo", "start.bat")), "the desktop shortcut starts start.bat"); check(native.shortcut(desk), "making it again is fine")
        old = native.repo; other = j(T, "other"); os.makedirs(other); native.repo = lambda *p: j(other, *p); check(not native.shortcut(desk) and os.path.samefile(target(), j(T, "repo", "start.bat")), "one for another copy is left alone")
        os.remove(j(T, "repo", "start.bat")); check(native.shortcut(desk), "unless that copy is gone"); native.repo = old
    else: check(native.shortcut(T) is False, "no Windows shortcut elsewhere")

    # without a card for 3D: pictures are offered, 3D is not, and it says why
    code = "import server as S; c=S.config(); print(S.absent('i2m','hy21',c), S.absent_text('m2t','project',c)); import downloads; print(downloads.problem('triposg')); print(S.plat.NATIVE)"
    env = os.environ | {"AS_NATIVE": "1", "AS_3D": "0", "STUDIO": j(T, "s"), "DATA": j(T, "s", "system"), "CONFIG": j(REPO, "config", "config.json"), "MODELS_ROOT": T, "GPU_SYSFS": "/nonexistent", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    os.makedirs(j(T, "s", "system")); r = subprocess.run([sys.executable, "-c", code], cwd=j(REPO, "app"), env=env, capture_output=True, text=True)
    check(r.returncode == 0 and r.stdout.count("need an NVIDIA card") == 2, "without a card for 3D it says so"); r.returncode and print(r.stderr[-1500:])

    # the rasterizer gives the same as the compiled one (tests/models/raster.npz was made with that)
    try: import torch
    except ImportError: torch = None; print("--   rasterizer: skipped, no torch here")
    if torch:
        import numpy as np, soft_raster
        z = np.load(j(HERE, "models", "raster.npz"))
        for n in sorted({k.split(".")[0] for k in z.files}):
            ids, bary = soft_raster.rasterize(torch.tensor(z[n + ".v"]), torch.tensor(z[n + ".f"]), z[n + ".ids"].shape)
            same = ids.numpy() == z[n + ".ids"]; off = np.abs(bary.numpy() - z[n + ".bary"])[same].max()
            check(same.mean() > 0.9995 and off < 1e-3, f"rasterizer, {n}: {(~same).sum()} pixels differ, {off:.1e} off at most")
        col = torch.rand(1, 4, 3); out = soft_raster.interpolate(col, torch.tensor([[1, 0]]), torch.tensor([[[1., 0, 0], [0, 0, 0]]]), torch.tensor([[2, 1, 0]]))
        check(out.shape == (1, 1, 2, 3) and torch.equal(out[0, 0, 0], col[0, 2]) and not out[0, 0, 1].any(), "colours between corners, nothing where nothing is")
finally: shutil.rmtree(T, ignore_errors=True)
print("\n" + (f"{len(fails)} FAILED" if fails else "all ok")); sys.exit(bool(fails))
