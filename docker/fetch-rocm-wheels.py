#!/usr/bin/env python3
"""Download one matching set of AMD dev-repository PyTorch wheels into a folder pip can install from.

AMD's dev repository (https://dev.repo.amd.com/rocm) builds torch, triton and the per-GPU device packages
for each ROCm build, and tags every file with that build's hash. Two things stop a plain
`pip install --index-url ...` from working there:
  - the torch 2.17 wheels are misnamed: the file name has the hash as a wheel build tag
    (`...dev0-<hash>-cp314-...`) while the metadata inside says `...dev0.<hash>`, so pip rejects them
    ("inconsistent version"). Renaming the file to the version in its own metadata fixes that; the
    contents are untouched.
  - several builds share one version number and differ only by hash, so asking for a version can mix
    a torch from one ROCm build with a triton or ROCm runtime from another.
So this picks files by hash, downloads them, and names each after the version its metadata states
(normalised the way pip reads it). triton is the exact build torch's own metadata asks for.

usage: fetch-rocm-wheels.py <dest> --build <rocm build hash> --python cp314 --gfx gfx1012 \
         --torch 2.17.0a0+gitc9373e99 [--package <another package of the same build>] ...
"""
import argparse, html, os, re, sys, urllib.parse, urllib.request, zipfile

ap = argparse.ArgumentParser()
ap.add_argument("dest")
ap.add_argument("--index", default="https://dev.repo.amd.com/rocm/pytorch/whl-next")
ap.add_argument("--build", required=True, help="ROCm build hash shared by the set (or a unique prefix of it)")
ap.add_argument("--python", default="cp314")
ap.add_argument("--torch", required=True, help="torch version prefix, e.g. 2.17.0a0+gitc9373e99")
ap.add_argument("--gfx", required=True, help="GPU family of the device package, e.g. gfx1012, gfx110x, gfx1151")
ap.add_argument("--package", action="append", default=[], help="more packages of the same build (triton, ...)")
a = ap.parse_args()

def links(pkg):
    url = f"{a.index}/{pkg}/"
    with urllib.request.urlopen(url, timeout=60) as r:
        page = r.read().decode()
    return url, [urllib.parse.unquote(html.unescape(h)) for h in re.findall(r'href="([^"]+\.whl)', page)]

def pick(pkg, version_prefix=""):
    url, names = links(pkg)
    ok = [n for n in names if a.build in n and f"-{a.python}-{a.python}-linux_x86_64" in n
          and (not version_prefix or version_prefix in n)]
    if not ok:
        sys.exit(f"{pkg}: no {a.python} linux wheel of build {a.build}" + (f" and version {version_prefix}" if version_prefix else "")
                 + f" in {url}")
    if len(ok) > 1:
        sys.exit(f"{pkg}: {len(ok)} wheels match, be more specific: " + ", ".join(ok))
    return url + urllib.parse.quote(ok[0])

def fetch(url):
    os.makedirs(a.dest, exist_ok=True)
    tmp = os.path.join(a.dest, "download.part")
    print("get ", urllib.parse.unquote(url.rsplit("/", 1)[1]), flush=True)
    urllib.request.urlretrieve(url, tmp)
    with zipfile.ZipFile(tmp) as z:
        meta = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
        lines = z.read(meta).decode().splitlines()
    fields = dict(l.split(": ", 1) for l in lines if ": " in l and not l.startswith(" ") and not l.startswith("Requires-Dist"))
    name = re.sub(r"[-_.]+", "_", fields["Name"]).lower()
    version = re.sub(r"[-_]", ".", fields["Version"])                               # pip's PEP 440 normalising
    tags = urllib.parse.unquote(url.rsplit("/", 1)[1]).rsplit("-", 3)[-3:]          # python, abi, platform
    final = os.path.join(a.dest, f"{name}-{version}-{'-'.join(tags)}")
    os.replace(tmp, final)
    print("  as", os.path.basename(final), flush=True)
    return [l.split(": ", 1)[1] for l in lines if l.startswith("Requires-Dist: ")]

needs = fetch(pick("torch", a.torch))
triton = next((r.split("==", 1)[1].split(";")[0].strip() for r in needs if re.match(r"triton\s*==", r)), "")
if triton: fetch(pick("triton", triton.split(".devrocm")[0]))
fetch(pick(f"amd-torch-device-{a.gfx}", a.torch))
for p in a.package:
    fetch(pick(p))
