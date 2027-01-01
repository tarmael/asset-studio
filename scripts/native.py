#!/usr/bin/env python3
"""Asset Studio without a container, on Windows and Linux. Started by install.bat / install.sh and start.bat / start.sh.

  install   everything the studio needs into native/ (Python packages, stable-diffusion.cpp, the 3D models' code). Run it
            again after an update or to change something: what is there already is kept.
              --gpu auto|nvidia|rx7000|rx9000|strix|none    the card to install for (none: pictures, no 3D)
              --audio                                       also music, sound effects and narration
              --shortcut                                    Windows: put a shortcut to start.bat on the desktop
  start     run the studio at http://localhost:29995
              --lan          let other computers on your network use it too   --port N   --no-browser   --shortcut (Windows: only make the desktop shortcut)
              --reset-password NAME     set a new password for a user, then stop
  check     does everything that was installed load?
  models    the model downloader: scripts/get_models.py with this install's folders

Nothing is installed outside native/, and nothing needs administrator rights: deleting native/ removes it all. The
library, the models and config/ are the same folders the container uses, so you can change between the two.
"""
import argparse, hashlib, json, os, re, shutil, signal, socket, subprocess, sys, tarfile, threading, time, urllib.request, webbrowser, zipfile
import get_blender

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); WIN = os.name == "nt"
N = os.path.join(ROOT, "native"); STATE = os.path.join(N, "install.json"); PY = "3.12"
at = lambda *p: os.path.join(N, *p); repo = lambda *p: os.path.join(ROOT, *p)
python_in = lambda env: os.path.join(env, *(("Scripts", "python.exe") if WIN else ("bin", "python")))
VENV = at("venv"); UV = at("bin", "uv.exe" if WIN else "uv")
AGAIN = 75                       # app/updater.py: start me again

# stable-diffusion.cpp's own builds of the commit the Dockerfiles pin (SDCPP_REF)
SD = "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1278-f5917dd/"
SD_FILES = {("win", "cuda"): [("sd-master-f5917dd-bin-win-cuda12-x64.zip", "dc814cb8bdb7e07225e1d354fdcf4dc281617fe4c1f56cad241c31aa18afd420"),
                              ("cudart-sd-bin-win-cu12-x64.zip", "fe20366827d357c00797eebb58244dddab7fd9a348d70090c3871004c320f38d")],
            ("win", "vulkan"): [("sd-master-f5917dd-bin-win-vulkan-x64.zip", "0c2b339282763ffcaba16ea177e5176fb6cb11f3370c48610bb255f7c234afc4")],
            ("linux", "vulkan"): [("sd-master-f5917dd-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip", "428d3af2dd36176cfc1201e48bbeda56a3cf86f67bf5a2b02e23abfa270a8974")]}
# the 3D models' code, the same commits as in the Dockerfiles: repository, commit, {folder there: folder here}
CODE = [("Tencent-Hunyuan/Hunyuan3D-2.1", "82920d6", {"hy3dshape": "hy3dshape", "hy3dpaint/hunyuanpaintpbr": "hy3dpaint21/hunyuanpaintpbr"}),
        ("Tencent-Hunyuan/Hunyuan3D-2", "f8db63096c8282cb27354314d896feba5ba6ff8a", {"hy3dgen": "hy3d2/hy3dgen"}),
        ("VAST-AI-Research/TripoSG", "fc5c40990181e2a756c4e0b1c2f4d6b5202faf8c", {"triposg": "triposg/triposg"})]
PACKAGES = ["diffusers==0.31.0", "transformers==4.46.0", "accelerate", "einops", "omegaconf", "trimesh", "pymeshlab", "pygltflib", "networkx", "scipy",
            "opencv-python-headless", "scikit-image", "timm", "peft<1", "torchdiffeq", "matplotlib", "tqdm", "rembg[cpu]", "onnxruntime", "xatlas", "pyinstantmeshes==1.0.0",
            "fastapi", "uvicorn[standard]", "python-multipart", "httpx", "mcp==2.4.0", "jaxtyping", "typeguard", "setuptools<81"]
TORCH = {"nvidia": ["--index-url", "https://download.pytorch.org/whl/cu128", "torch==2.7.1", "torchvision==0.22.1"],
         "none": ["--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.7.1", "torchvision==0.22.1"]}
AMD = {"rx7000": "gfx110X-all", "rx9000": "gfx120X-all", "strix": "gfx1151"}
# audio: each engine in an environment of its own, on top of the studio's PyTorch (docker/Dockerfile.audio)
GH = "https://github.com/{}/archive/{}.zip"
AUDIO = {"tts": (["kokoro==0.9.4", "misaki==0.9.4", "chatterbox-tts==0.1.7"],
                 ["huggingface-hub", "loguru", "addict", "regex", "num2words", "spacy", "phonemizer-fork", "espeakng-loader", "librosa==0.11.0", "setuptools<81", "s3tokenizer",
                  "transformers==5.2.0", "diffusers==0.29.0", "resemble-perth", "conformer==0.3.2", "pyloudnorm", "omegaconf", "soundfile",
                  "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"]),
         "sa3": ([GH.format("Stability-AI/stable-audio-3", "4007b6f2987bcb760626c2b4ae3e3541753984e9")],
                 ["einops", "einops-exts", "packaging", "tqdm", "huggingface-hub>=1.7.1", "transformers>=5.8.0", "soundfile", "sentencepiece"]),
         "ace": ([GH.format("ace-step/ACE-Step-1.5", "2e59c9d00d62c86ddb3d3b779203a20663f001f7")],
                 ["transformers>=4.51.0,<4.58.0", "diffusers>=0.37.0", "loguru", "einops", "accelerate", "diskcache", "numba", "vector-quantize-pytorch", "toml", "peft",
                  "pytorch-wavelets", "pywavelets", "soundfile", "scipy", "typer-slim", "matplotlib"])}

class Problem(Exception): pass
def say(t): print(f"\n== {t}", flush=True)

def state():
    try:
        with open(STATE, encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return {}

def note(**kw):
    s = state() | kw
    with open(STATE + ".tmp", "w", encoding="utf-8") as f: json.dump(s, f, indent=1)
    os.replace(STATE + ".tmp", STATE)

def run(*cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], **kw)
    if r.returncode: raise Problem(f"this step failed (exit code {r.returncode}): {' '.join(map(str, cmd))[:300]}")
    return r

def fetch(url, sha=None):
    """A download as bytes on disk (it can be 500 MB), checked. Returns the file, which the caller removes."""
    os.makedirs(at("tmp"), exist_ok=True); path = at("tmp", re.sub(r"[^\w.-]", "_", url.rsplit("/", 1)[-1])); why = ""
    for n in range(4):
        try:
            h = hashlib.sha256(); got = told = 0
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "asset-studio-install"}), timeout=60) as r, open(path, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                while b := r.read(2**20):
                    f.write(b); h.update(b); got += len(b)
                    if got - told >= 50 * 2**20: told = got; print(f"   {got >> 20} MB" + (f" of {total >> 20}" if total else ""), flush=True)
            if total and got != total: why = "it was cut off"
            elif sha and h.hexdigest() != sha: why = "the checksum is wrong"
            else: return path
        except OSError as e: why = str(getattr(e, "reason", e))
        print(f"   {why}: trying again", flush=True); time.sleep(2 ** n)
    raise Problem(f"couldn't download {url}: {why}")

def uv(*a, env=None):
    run(UV, *a, env={**os.environ, "UV_CACHE_DIR": at("cache"), "UV_PYTHON_INSTALL_DIR": at("python"), "UV_PYTHON_PREFERENCE": "only-managed", "UV_HTTP_TIMEOUT": "120"} | (env or {}))

# ---------------------------------------------------------------- install
def card():
    """Which install suits the card that is found: (kind, its name)."""
    sys.path.insert(0, repo("app"))
    import gpuinfo
    g = gpuinfo.GPU(); n = g.name.lower()
    if g.family == "nvidia": return "nvidia", g.name
    if g.family.startswith("amd"):
        for kind, pat in (("strix", r"80[56]0s|gfx1151"), ("rx7000", r"rx 7[5-9]\d0"), ("rx9000", r"rx 90\d0")):
            if re.search(pat, n): return kind, g.name
    return "none", g.name

def get_sd(kind):
    want = SD_FILES[("win" if WIN else "linux", "cuda" if WIN and kind == "nvidia" else "vulkan")]; names = [n for n, _ in want]
    if state().get("sd") == names and os.path.isfile(at("bin", "sd", "sd-cli" + (".exe" if WIN else ""))): return print("   here already")
    shutil.rmtree(at("bin", "sd"), ignore_errors=True); os.makedirs(at("bin", "sd"))
    for name, sha in want:
        f = fetch(SD + name, sha)
        with zipfile.ZipFile(f) as z: z.extractall(at("bin", "sd"))
        os.remove(f)
    if not WIN: os.chmod(at("bin", "sd", "sd-cli"), 0o755)
    note(sd=names)

def edit(path, old, new):
    with open(path, encoding="utf-8") as f: s = f.read()
    if old in s:
        with open(path, "w", encoding="utf-8", newline="\n") as f: f.write(s.replace(old, new))

def get_code():
    want = [f"{r}@{c}" for r, c, _ in CODE]
    if state().get("code") == want: return print("   here already")
    shutil.rmtree(at("vendor"), ignore_errors=True)
    for r, commit, parts in CODE:
        print("   " + r, flush=True); f = fetch(f"https://codeload.github.com/{r}/tar.gz/{commit}")
        with tarfile.open(f) as t:
            for m in t:
                rel = m.name.partition("/")[2]; hit = next(((a, b) for a, b in parts.items() if rel.startswith(a + "/")), None)
                if hit and m.isfile():
                    m.name = hit[1] + rel[len(hit[0]):]; t.extract(m, at("vendor"), filter="data")
        os.remove(f)
    # the same changes as in the Dockerfiles: attention that also runs on older cards, and TripoSG without its CUDA-only extra
    for d, _, fs in os.walk(at("vendor")):
        for f in fs:
            if "denoisers" in d and f.endswith(".py"): edit(os.path.join(d, f), "enable_math=False", "enable_math=True")
    edit(at("vendor", "triposg", "triposg", "inference_utils.py"), "\nfrom diso import DiffDMC", "\ntry:\n    from diso import DiffDMC\nexcept ImportError:\n    DiffDMC = None")
    note(code=want)

def get_torch(kind):
    if kind in TORCH: return uv("pip", "install", "-p", VENV, *TORCH[kind])
    index = f"https://rocm.nightlies.amd.com/v2/{AMD[kind]}/"
    r = subprocess.run([python_in(VENV), repo("docker", "pick-rocm-build.py"), index], capture_output=True, text=True)
    if r.returncode: raise Problem(f"AMD's server has no matching PyTorch now: {r.stderr.strip()[-300:]}")
    need = r.stdout.replace("[libraries,devel]", "[libraries]").split(); print("   " + ", ".join(need))
    if state().get("torch") == need: return print("   here already")
    uv("pip", "install", "-p", VENV, "--index-url", index, "--prerelease", "allow", *need); note(torch=need)

def get_audio(kind):
    base = subprocess.run([python_in(VENV), "-c", "import site;print([p for p in site.getsitepackages() if p.endswith('site-packages')][0])"], capture_output=True, text=True, check=True).stdout.strip()
    index = TORCH[kind][1] if kind in TORCH else f"https://rocm.nightlies.amd.com/v2/{AMD[kind]}/"
    for name, (bare, full) in AUDIO.items():
        print("   " + name, flush=True); env = at("audio", name)
        if not os.path.isfile(python_in(env)): uv("venv", env, "-p", PY, "--seed")
        lib = os.path.join(env, "Lib", "site-packages") if WIN else os.path.join(env, "lib", "python" + PY, "site-packages")
        with open(os.path.join(lib, "base-venv.pth"), "w") as f: f.write(base + "\n")
        # pip, not uv: it sees the studio's PyTorch through the .pth file and leaves it alone
        pip = [python_in(env), "-m", "pip", "install", "-q", "--no-cache-dir", "--disable-pip-version-check"]
        run(*pip, "--no-deps", "--index-url", index, "torchaudio" + ("==2.7.1" if kind in TORCH else ""), *(["--pre"] if kind in AMD else []))
        run(*pip, "--no-deps", "--ignore-requires-python", *bare); run(*pip, *full)

def install(a):
    if sys.version_info[:2] != (3, 12): raise Problem("start this with install.bat (Windows) or install.sh (Linux): they bring the right Python")
    found, name = card(); kind = found if a.gpu == "auto" else a.gpu; os.makedirs(at("bin"), exist_ok=True); old = state()
    say(f"Your card: {name}. Installing for: {kind}")
    if kind == "none": print("   Pictures, asset ripping, materials, rigging and packs. No 3D shapes or texturing: those need an NVIDIA card, or an AMD RX 7000,\n"
                             "   RX 9000 or Strix Halo. If that is what you have, run this again with --gpu nvidia, rx7000, rx9000 or strix." + ("" if WIN else "\n   An RX 5000 or 6000 can do 3D in the container (README)."))
    need, free = {"nvidia": 14, "none": 5}.get(kind, 20) + (0 if a.no_blender else 2) + (8 if a.audio else 0), shutil.disk_usage(ROOT).free / 1e9
    if not old and free < need: raise Problem(f"this needs about {need} GB of disk space, and {free:.0f} GB is free (the models come on top)")
    if WIN and len(ROOT) > 90: print(f"   Note: {ROOT} is a long path, and Windows has a limit. If files go missing below, move the studio to a shorter one, like C:\\AssetStudio.")
    if old.get("gpu") not in (None, kind): shutil.rmtree(VENV, ignore_errors=True); shutil.rmtree(at("audio"), ignore_errors=True); note(torch=None)
    if not os.path.isfile(python_in(VENV)): say("Python"); uv("venv", VENV, "-p", PY)
    note(gpu=kind, card=name, checks={}, done=False)
    say("PyTorch (the largest part)"); get_torch(kind)
    say("Python packages"); uv("pip", "install", "-p", VENV, *PACKAGES); uv("pip", "install", "-p", VENV, "--no-deps", "spandrel==0.4.2")
    say("stable-diffusion.cpp"); get_sd(kind)
    if kind != "none": say("Code of the 3D models (Tencent's and TripoSG's own licences: README, Licences)"); get_code()
    blender = not a.no_blender and old.get("blender") is not False or a.blender
    if blender and not get_blender.here(at("blender")): say("Blender (adjusts shapes before they are textured)"); z = fetch(get_blender.URL, get_blender.SHA); get_blender.unpack(z, at("blender")); os.remove(z)
    note(blender=blender)
    audio = a.audio or old.get("audio", False)
    if audio: say("Audio"); get_audio(kind)
    for d in ("asset-studio/inbox/images", "asset-studio/inbox/models", "asset-studio/inbox/textures", "asset-studio/library", "asset-studio/boards", "asset-studio/jobs", "asset-studio/system", "models"):
        os.makedirs(repo(*d.split("/")), exist_ok=True)
    shutil.copy(repo("docker", "IMAGE_VERSION"), at("IMAGE_VERSION")); note(audio=audio)
    for d in ("cache", "tmp"): shutil.rmtree(at(d), ignore_errors=True)
    say("Checking"); bad = check()
    note(done=not bad); summary(not bad)
    if bad: raise Problem("installed, but not everything works: see above")

# ---------------------------------------------------------------- start
def environment(port=29995, host="127.0.0.1"):
    s = state(); studio = os.environ.get("STUDIO", repo("asset-studio")); data = os.environ.get("DATA", os.path.join(studio, "system")); models = os.environ.get("MODELS_ROOT", repo("models"))
    e = {"AS_NATIVE": "1", "AS_3D": "0" if s.get("gpu") == "none" else "1", "STUDIO": studio, "DATA": data, "CONFIG": os.environ.get("CONFIG", repo("config", "config.json")),
         "MODELS_ROOT": models, "MODELS_DIR": models, "HY3DGEN_MODELS": os.path.join(models, "Hunyuan"), "TRIPOSG_MODELS": models, "UPSCALE_MODEL": os.path.join(models, "upscale", "RealESRGAN_x4plus.pth"),
         "VENDOR": at("vendor"), "AUDIO_ENVS": at("audio"), "AUDIO_HF_HOME": os.path.join(models, "audio", "hf"), "AUDIO_CACHE": os.path.join(data, "cache", "ace"),
         "HF_MODULES_CACHE": os.path.join(data, "cache", "hf-modules"), "U2NET_HOME": os.path.join(data, "cache", "rembg"), "RESIDENT_GB": "64",
         "IMAGE_VERSION_FILE": at("IMAGE_VERSION"), "PORT": str(port), "HOST": host, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    if s.get("gpu") in AMD: e |= {"MIOPEN_USER_DB_PATH": os.path.join(data, "cache", "miopen"), "MIOPEN_CUSTOM_CACHE_DIR": os.path.join(data, "cache", "miopen")}
    if os.path.isfile(get_blender.program(at("blender"))): e["BLENDER"] = get_blender.program(at("blender"))
    e["PATH"] = os.pathsep.join([at("bin", "sd"), os.path.dirname(python_in(VENV)), os.environ.get("PATH", "")])
    return {k: v for k, v in os.environ.items() if k not in ("ASSET_STUDIO_BASE", "PYTHONHOME", "PYTHONPATH")} | e

def summary(done):
    """How the install went, printed at the end and kept in native/INSTALLED.txt."""
    s = state(); checks = s.get("checks") or {}; good, bad = [n for n, ok in checks.items() if ok], [n for n, ok in checks.items() if not ok]
    left = [] if s.get("audio") else [f"audio: {'install.bat' if WIN else './install.sh'} --audio adds it"]
    if s.get("blender") is False: left.append(f"Blender: {'install.bat' if WIN else './install.sh'} --blender adds it")
    if s.get("gpu") == "none": left.insert(0, "3D shapes and texturing: they need an NVIDIA card, or an AMD RX 7000, RX 9000 or Strix Halo")
    lines = ["ASSET STUDIO IS INSTALLED" if done else "ASSET STUDIO IS INSTALLED, BUT NOT EVERYTHING WORKS", f"  Folder:         {ROOT}", f"  Graphics card:  {s.get('card') or 'not found'} (installed for: {s.get('gpu')})",
             f"  Working:        {', '.join(good) or 'nothing'}"] + ([f"  FAILED:         {', '.join(bad)} (the reasons are above, under Checking)"] if bad else []) + [f"  Not installed:  {x}" for x in left] + \
            ["", "It isn't running yet.", f"  Start it:       {'start.bat' if WIN else './start.sh'}   (opens http://localhost:29995; close that window or press Ctrl+C to stop it)",
             "  Then:           the page asks what you want to make, and suggests models to download. Nothing can be made without one."]
    t = "\n".join(lines)
    with open(at("INSTALLED.txt"), "w", encoding="utf-8") as f: f.write(t + "\n")
    print("\n" + "=" * 70 + "\n" + t + "\n" + "=" * 70 + f"\nThis is also in {at('INSTALLED.txt')}", flush=True)

LINK = r"""
$ErrorActionPreference = 'Stop'
$dir = if ($env:AS_LINK_DIR) { $env:AS_LINK_DIR } else { [Environment]::GetFolderPath('Desktop') }
if (-not $dir -or -not (Test-Path -LiteralPath $dir)) { Write-Output 'no desktop folder'; exit 3 }
$file = Join-Path $dir 'Asset Studio.lnk'
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($file)
if ((Test-Path -LiteralPath $file) -and $link.TargetPath -ne $env:AS_LINK_TARGET -and (Test-Path -LiteralPath $link.TargetPath)) { Write-Output $link.TargetPath; exit 4 }
$link.TargetPath = $env:AS_LINK_TARGET
$link.WorkingDirectory = $env:AS_LINK_ROOT
$link.Description = 'Start Asset Studio'
$link.IconLocation = $env:AS_LINK_ICON
$link.Save()
Write-Output $file
"""

def shortcut(folder=None):
    """A desktop shortcut to start.bat (Windows). One that starts another copy of the studio is left alone. Returns whether there is one now."""
    if not WIN: print("The desktop shortcut is for Windows. Here, start the studio with ./start.sh"); return False
    env = {**os.environ, "AS_LINK_TARGET": repo("start.bat"), "AS_LINK_ROOT": ROOT, "AS_LINK_ICON": repo("app", "static", "studio.ico"), "AS_LINK_DIR": folder or ""}
    try: r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", LINK], env=env, capture_output=True, text=True, errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e: print(f"The desktop shortcut couldn't be made: {e}"); return False
    said = (r.stdout.strip().splitlines() or [""])[-1]
    if r.returncode == 0: print(f"On your desktop: {said}"); return True
    if r.returncode == 4:                     # the same file can have two names: C:\\Users\\RUNNER~1 is C:\\Users\\runneradmin
        try: same = os.path.samefile(said, repo("start.bat"))
        except OSError: same = False
        if same: print("The shortcut is on your desktop already."); return True
    print(f"There is an Asset Studio shortcut on the desktop already, for another copy: {said}. It was left as it is." if r.returncode == 4 else f"The desktop shortcut couldn't be made: {(r.stderr.strip() or said)[:300]}")
    return False

def someone(): return not os.environ.get("CI") and bool(sys.stdin and sys.stdin.isatty() and sys.stdout.isatty())

def ask(question, yes):
    """A yes/no question; `yes` is what Enter means."""
    try: a = input(f"\n{question} [{'Y/n' if yes else 'y/N'}] ").strip().lower()
    except EOFError: return False
    return a in ("y", "yes") or yes and not a

def ask_start():
    """Offer to start it now. Only when a person is there to answer."""
    return someone() and ask("Start Asset Studio now?", True)

def ready():
    if not os.path.isfile(python_in(VENV)) or not state().get("gpu"): raise Problem(f"not installed yet: run {'install.bat' if WIN else './install.sh'} first")

def start(a):
    ready(); env = environment(a.port, "0.0.0.0" if a.lan else "127.0.0.1"); py = python_in(VENV)
    if a.reset_password: return subprocess.run([py, repo("app", "auth.py"), "reset", a.reset_password], env=env).returncode
    if not state().get("done"): print("The last install didn't finish well, so some things may not work. Run the installer again to see what.")
    with socket.socket() as k:
        if not WIN: k.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try: k.bind(("127.0.0.1", a.port))
        except OSError: raise Problem(f"port {a.port} is in use: is the studio (or its container) running already? Otherwise choose another with --port")
    url = f"http://localhost:{a.port}"; print(f"Asset Studio: {url}   (Ctrl+C stops it)" + ("\nOther computers on your network can use it too: set a password under Settings -> My account." if a.lan else ""), flush=True)
    def show():
        for _ in range(120):
            try: urllib.request.urlopen(url + "/api/health", timeout=2); break
            except OSError: time.sleep(1)
        else: return
        try: webbrowser.open(url)
        except Exception: pass
    if not a.no_browser and (WIN or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")): threading.Thread(target=show, daemon=True).start()
    p = None
    def end(*_):                                             # stopped by a service manager, say: don't leave the server behind
        if p and p.poll() is None: p.terminate()
        else: sys.exit(0)
    signal.signal(signal.SIGTERM, end)
    while True:
        p = subprocess.Popen([py, repo("app", "server.py")], env=env, cwd=repo("app"))
        while True:
            try: rc = p.wait(); break
            except KeyboardInterrupt: pass                   # it got the Ctrl+C too, and is stopping
        if rc != AGAIN: return rc

# ---------------------------------------------------------------- check
LOADS = {"the studio": "import sys; sys.path.insert(0, 'app'); import server, rip, package3d, rig",
         "pictures": None,
         "3D shapes": "import os, sys; v = os.environ['VENDOR']; sys.path[:0] = [v + '/hy3dshape', v + '/triposg']; from hy3dshape.pipelines import Hunyuan3DDiTFlowMatchingPipeline; from triposg.pipelines.pipeline_triposg import TripoSGPipeline",
         "texturing": "import os, sys; sys.path[:0] = ['app', os.environ['VENDOR'] + '/hy3d2']; import soft_raster; sys.modules['custom_rasterizer'] = soft_raster; from hy3dgen.shapegen import FaceReducer; from hy3dgen.texgen import pipelines; "
                      "from hy3dgen.texgen.differentiable_renderer.mesh_render import MeshRender",
         "the graphics card": "import torch; assert torch.cuda.is_available(), 'PyTorch does not see the card: is its driver up to date?'; x = torch.ones(8, device='cuda'); print(torch.cuda.get_device_name(0), 'works:', float(x.sum()) == 8)"}

def check():
    """Load every part in a process of its own. Returns how many failed."""
    kind = state().get("gpu"); env = environment() | {"CUDA_MODULE_LOADING": "LAZY"}; bad = 0; results = {}
    todo = [(n, [python_in(VENV), "-c", c] if c else [at("bin", "sd", "sd-cli" + (".exe" if WIN else "")), "--version"]) for n, c in LOADS.items()
            if kind != "none" or n in ("the studio", "pictures")]
    if state().get("audio"): todo += [("audio " + n, [python_in(at("audio", n)), "-c", c]) for n, c in (("tts", "import torchaudio, kokoro, chatterbox"), ("sa3", "import torchaudio, stable_audio_3"), ("ace", "import torchaudio, acestep"))]
    if state().get("blender"): todo.append(("Blender", [get_blender.program(at("blender")), "-b", "--version"]))
    for n, cmd in todo:
        try: r = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=400); ok = r.returncode == 0; out = (r.stdout + r.stderr).strip().splitlines()
        except (OSError, subprocess.TimeoutExpired) as e: ok, out = False, [str(e)]
        bad += not ok; results[n] = ok; print(f"   {'ok    ' if ok else 'FAILED'} {n}" + (f": {out[-1][:400]}" if out and (not ok or n == "the graphics card") else ""), flush=True)
    note(checks=results)
    if bad and not WIN: print("   A missing lib….so comes from your system. On Debian and Ubuntu:  sudo apt install libgl1 libopengl0 libegl1 libgomp1 libvulkan1 mesa-vulkan-drivers")
    return bad

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = p.add_subparsers(dest="do", required=True)
    i = sub.add_parser("install"); i.add_argument("--gpu", choices=["auto", "nvidia", *AMD, "none"], default="auto"); i.add_argument("--audio", action="store_true"); i.add_argument("--no-blender", action="store_true"); i.add_argument("--blender", action="store_true"); i.add_argument("--shortcut", action="store_true")
    s = sub.add_parser("start"); s.add_argument("--lan", action="store_true"); s.add_argument("--port", type=int, default=29995); s.add_argument("--no-browser", action="store_true"); s.add_argument("--shortcut", action="store_true"); s.add_argument("--reset-password", metavar="NAME")
    sub.add_parser("check"); sub.add_parser("models", add_help=False)
    a, rest = p.parse_known_args()
    if rest and a.do != "models": p.error("unknown: " + " ".join(rest))
    try:
        if a.do == "install":
            install(a)
            if a.shortcut or WIN and someone() and ask("Put a shortcut on your desktop?", True): shortcut()
            if ask_start(): return start(argparse.Namespace(port=29995, lan=False, no_browser=False, reset_password=None))
        elif a.do == "start" and a.shortcut: return 0 if shortcut() else 1
        elif a.do == "start": return start(a)
        elif a.do == "check": ready(); return min(1, check())
        else: ready(); return subprocess.run([python_in(VENV), repo("scripts", "get_models.py"), *(rest or ["plan"])], env=environment(), cwd=ROOT).returncode
    except Problem as e: print(f"\nStopped: {e}"); return 1
    except KeyboardInterrupt: print("\nStopped. Run it again to go on."); return 1
    return 0

if __name__ == "__main__": sys.exit(main())
