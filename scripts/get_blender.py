"""Blender (GPL; what you make with it is yours), the official build, for adjusting shapes before they are textured.

  python scripts/get_blender.py FOLDER     puts it in FOLDER (about 1.3 GB). Used by the Dockerfiles and by scripts/native.py.
To move to another version, change VERSION and both checksums (https://download.blender.org/release/, blender-<version>.sha256).
"""
import hashlib, os, shutil, subprocess, sys, tarfile, tempfile, urllib.request, zipfile

VERSION = "5.3.1"; WIN = os.name == "nt"
FILES = {"linux": (f"blender-{VERSION}-linux-x64.tar.xz", "32949925325bb85ee4273ea4c05841aa7abad81c5549c1543409f6824bc182fe"),
         "win": (f"blender-{VERSION}-windows-x64.zip", "7545c1e6e505297e8ba63d2cd6939daeba6c90c91946a8f6b7ef741e334b8005")}
NAME, SHA = FILES["win" if WIN else "linux"]
URL = f"https://download.blender.org/release/Blender{VERSION.rsplit('.', 1)[0]}/{NAME}"
program = lambda folder: os.path.join(folder, "blender.exe" if WIN else "blender")

def here(folder):
    """Whether this version is in the folder, complete."""
    try:
        with open(os.path.join(folder, "asset-studio-version")) as f: return f.read().strip() == VERSION and os.path.isfile(program(folder))
    except OSError: return False

def unpack(archive, folder):
    """Into a folder next to it first, so a half-unpacked one is never taken for the real thing."""
    new = folder + ".new"; shutil.rmtree(new, ignore_errors=True); os.makedirs(new)
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z: z.extractall(new)
    else:
        with tarfile.open(archive) as t: t.extractall(new, filter="tar")
    top, = os.listdir(new); shutil.rmtree(folder, ignore_errors=True); os.replace(os.path.join(new, top), folder); os.rmdir(new)
    with open(os.path.join(folder, "asset-studio-version"), "w") as f: f.write(VERSION)

def main(folder):
    if here(folder): print(f"Blender {VERSION} is there already"); return
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, NAME); h = hashlib.sha256()
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "asset-studio-install"}), timeout=60) as r, open(path, "wb") as f:
            while b := r.read(2**20): f.write(b); h.update(b)
        if h.hexdigest() != SHA: sys.exit(f"{NAME}: the checksum is wrong")
        unpack(path, folder)
    print(f"Blender {VERSION} in {folder}")

if __name__ == "__main__": main(os.path.abspath(sys.argv[1]))
