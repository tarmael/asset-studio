#!/usr/bin/env python3
"""Print pip requirements for the newest matching set of torch, torchvision and ROCm in AMD's nightly index.

usage: pick-rocm-build.py <index url>/<gpu family>/

Each torch wheel there needs exactly the ROCm build it was made with, and `rocm` is often published for newer builds
than torch is. Asking pip for the newest of each then has no answer: it downloads every torch (700 MB each) looking
for one, until the disk is full. So this picks the newest released torch that has a torchvision and a rocm of the
same build. Released means no 2.12.0a0-style preview.
"""
import html, re, sys, urllib.parse, urllib.request

index = sys.argv[1].rstrip("/")
plat = "win_amd64" if sys.platform == "win32" else r"(?:many)?linux\w*x86_64"
py = f"cp{sys.version_info[0]}{sys.version_info[1]}"

def files(pkg):
    with urllib.request.urlopen(f"{index}/{pkg}/", timeout=60) as r:
        return [urllib.parse.unquote(html.unescape(h)).rsplit("/", 1)[-1].split("#")[0] for h in re.findall(r'href="([^"]+)"', r.read().decode())]

def wheels(pkg):
    """{rocm build: [(version numbers, version)]} for this Python on this system"""
    out = {}
    for f in files(pkg):
        m = re.fullmatch(rf"{pkg}-(\d+)\.(\d+)\.(\d+)\+rocm([^-]+)-{py}-{py}-{plat}\.whl", f)
        if m: out.setdefault(m[4], []).append((tuple(map(int, m.group(1, 2, 3))), f"{m[1]}.{m[2]}.{m[3]}+rocm{m[4]}"))
    return out

torch, vision = wheels("torch"), wheels("torchvision")
rocm = {m[1] for f in files("rocm") if (m := re.fullmatch(r"rocm-(.+)\.tar\.gz", f))}
when = lambda b: [int(x) for x in re.findall(r"\d+", b)]
best = None
for build in torch.keys() & vision.keys() & rocm:
    for tv, t in torch[build]:
        for vv, v in vision[build]:
            if vv[:2] == (0, tv[1] + 15) and (best is None or (tv, when(build)) > best[0]):      # torch 2.N goes with torchvision 0.(N+15)
                best = ((tv, when(build)), t, v, build)
if not best: sys.exit(f"no torch, torchvision and rocm of one build for {py} in {index}")
print(f"torch=={best[1]}\ntorchvision=={best[2]}\nrocm[libraries,devel]=={best[3]}")
