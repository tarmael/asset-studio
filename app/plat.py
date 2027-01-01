"""What differs between Linux and Windows, and between the container and a plain install (scripts/native.py).

config.json names files the way the container sees them (/models/..., /audio/ace/bin/python). real() turns those into where
they are here, so one config.json works everywhere.
"""
import json, mimetypes, os, signal, subprocess, sys, time

WIN = os.name == "nt"
NATIVE = os.environ.get("AS_NATIVE") == "1"                # started by scripts/native.py, not in a container
NO_3D = os.environ.get("AS_3D") == "0"                     # installed without a PyTorch for the graphics card
MODELS = os.environ.get("MODELS_ROOT", "/models")
AUDIO = os.environ.get("AUDIO_ENVS", "/audio")
NO_3D_TEXT = "3D shapes and texturing need an NVIDIA card, or an AMD RX 7000, RX 9000 or Strix Halo, in an install without a container"

def real(path):
    """Where a path from config.json is on this computer."""
    if not isinstance(path, str): return path
    if path.startswith("/models/") and MODELS != "/models": return os.path.join(MODELS, *path[8:].split("/"))
    if path.startswith("/audio/") and (AUDIO != "/audio" or WIN):
        p = path[7:].split("/")
        if WIN and p[1:] == ["bin", "python"]: p[1:] = ["Scripts", "python.exe"]
        return os.path.join(AUDIO, *p)
    return path

def read_json(path):
    """A settings file that something else may be replacing right now. Windows refuses to open it at that moment, and the
    download script writes config.json in place, so it can be half there: look again, then let the error through."""
    for n in range(20):
        try:
            with open(path, encoding="utf-8") as f: return json.load(f)
        except PermissionError:
            if n == 19: raise
        except ValueError:
            if n >= 3: raise
        time.sleep(0.03)

def under(path, folder):
    """Is path that folder, or inside it? Both as they are written: no links are followed."""
    p, f = os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(folder))
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)

def parts(path): return os.path.normpath(path).split(os.sep)

def rebase(path, old, new):
    """The path after the folder (or file) `old` became `new`; unchanged if it isn't in there."""
    if not isinstance(path, str) or not path or not under(path, old): return path
    rest = os.path.normpath(path)[len(os.path.normpath(old)):].lstrip(os.sep)
    return os.path.join(new, rest) if rest else new

def kill_tree(proc, force=False):
    """End a process started with start_new_session=True, and everything it started."""
    try:
        if WIN: subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=20)
        else: os.killpg(proc.pid, signal.SIGKILL if force else signal.SIGTERM)
    except (OSError, subprocess.SubprocessError): pass
    if WIN and proc.poll() is None:
        try: proc.kill()
        except OSError: pass

def hold(proc, on):
    """Stop a process started with start_new_session=True and everything it started, or let it go on. True if that worked; not on Windows."""
    if WIN or proc.poll() is not None: return False
    try: os.killpg(proc.pid, signal.SIGSTOP if on else signal.SIGCONT); return True
    except OSError: return False

def memory():
    """(total, available) bytes of ordinary memory."""
    if WIN:
        import ctypes
        class M(ctypes.Structure): _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "avail", "pt", "pa", "vt", "va", "ve")]
        m = M(); m.size = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return m.total, m.avail
    with open("/proc/meminfo") as f: m = dict(l.split(":", 1) for l in f)
    return int(m["MemTotal"].split()[0]) * 1024, int(m["MemAvailable"].split()[0]) * 1024

def cpu_times():
    """(idle, total) processor time so far; only differences mean something."""
    if WIN:
        import ctypes
        t = [ctypes.c_ulonglong() for _ in range(3)]; ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, t))
        return t[0].value, t[1].value + t[2].value                       # (Windows counts idle time as kernel time)
    with open("/proc/stat") as s: f = [int(x) for x in s.readline().split()[1:]]
    return f[3] + (f[4] if len(f) > 4 else 0), sum(f)

def link(src, dst):
    """A link to a large file; Windows only lets administrators make symbolic ones, so there a hard link, or else a copy."""
    try: os.symlink(src, dst)
    except OSError:
        try: os.link(src, dst)
        except OSError:
            import shutil; shutil.copy2(src, dst)

if WIN:
    # Windows refuses to replace or move a file that something (a virus scanner, a reader) has open for a moment: try again
    def patient(fn):
        def go(*a, **k):
            for n in range(20):
                try: return fn(*a, **k)
                except PermissionError:
                    if n == 19: raise
                    time.sleep(0.05)
        return go
    os.replace, os.rename = patient(os.replace), patient(os.rename)
# Windows takes these from the registry, where other programs change them: a page whose scripts are "text/plain" stays empty
for ext, kind in ((".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"), (".webp", "image/webp"), (".glb", "model/gltf-binary")): mimetypes.add_type(kind, ext)
