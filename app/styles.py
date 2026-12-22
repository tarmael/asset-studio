"""Style presets (one look for a whole set of assets) and batches (many prompts in one go).

config.json -> styles.profiles.<name> = {"description": ..., "prompt": "text with {prompt} where yours goes", "negative": ...}
"""
from fastapi import HTTPException
from pydantic import BaseModel

S = None                       # server.py
MOST = 100
PROP = " Single object, centred, whole object in view, three-quarter view, plain white background, soft even lighting, no text."
DEFAULT = {"profiles": {
    "hand-painted": {"description": "Stylised fantasy, painted textures", "prompt": "{prompt} Stylised hand-painted game asset, chunky readable shapes, visible brush strokes, warm saturated colours." + PROP},
    "low-poly": {"description": "Flat colours, simple facets", "prompt": "{prompt} Low-poly game asset, simple faceted geometry, flat solid colours, clean silhouette." + PROP},
    "realistic": {"description": "Photographic, physically plausible materials", "prompt": "{prompt} Realistic game asset, physically plausible materials, fine surface detail, neutral colours." + PROP},
    "toon": {"description": "Cartoon, bold and clean", "prompt": "{prompt} Cartoon game asset, rounded exaggerated shapes, bold clean colours, smooth surfaces, soft shading." + PROP},
    "sci-fi": {"description": "Hard-surface panels and decals", "prompt": "{prompt} Hard-surface science-fiction game asset, panel lines, painted metal and composite, small worn edges, restrained accent colour." + PROP}}}

def cfg(): return (S.config().get("styles") or DEFAULT).get("profiles") or {}

def apply(name, prompt):
    """The params a style changes, for a prompt."""
    if not name: return {"prompt": prompt}
    s = cfg().get(name)
    if not s: raise ValueError(f"no style named {name} (have: {', '.join(cfg()) or 'none'})")
    t = s.get("prompt") or "{prompt}"; p = prompt.strip(); p += "" if p[-1:] in ".!?" else "."
    return {"prompt": " ".join((t.replace("{prompt}", p) if "{prompt}" in t else f"{p} {t}").split()), "style": name} | ({"negative": s["negative"]} if s.get("negative") else {})

def problems(c):
    """Mistakes in config.json's styles section, for check_config."""
    if c is None: return []
    if not isinstance(c, dict) or not isinstance(c.get("profiles", {}), dict): return ["styles.profiles must be an object"]
    return [f"styles.{n}: needs a text in prompt" for n, s in (c.get("profiles") or {}).items() if not isinstance(s, dict) or not isinstance(s.get("prompt"), str) or not isinstance(s.get("negative", ""), str)]

class One(BaseModel):
    prompt: str
    name: str = ""
    seed: int | None = None
    style: str | None = None

def mount(app, server):
    global S; S = server

    class BatchReq(S.T2IReq):
        prompt: str = ""
        prompts: list[One | str]             # one job each; everything else is shared

    @app.post("/api/batch")
    def batch(r: BatchReq):
        """Text to image for a list of prompts: one job per prompt, all with the same settings."""
        items = [One(prompt=x) if isinstance(x, str) else x for x in r.prompts]; items = [x for x in items if x.prompt.strip()]
        if not items: raise HTTPException(400, "no prompts")
        if len(items) > MOST: raise HTTPException(400, f"at most {MOST} prompts at a time")
        for n in {x.style for x in items if x.style}: 
            if n not in cfg(): raise HTTPException(400, f"no style named {n} (have: {', '.join(cfg()) or 'none'})")
        shared = r.model_dump(exclude={"prompts", "prompt", "name"})
        def make(x): return S.api_t2i(S.T2IReq(**shared | {"prompt": x.prompt, "name": x.name} | ({"seed": x.seed} if x.seed is not None else {}) | ({"style": x.style} if x.style is not None else {})))
        # a mistake in the shared settings stops at the first one, before anything is queued. "front" puts each job on top: last one first
        jobs = [make(x) for x in (reversed(items) if r.front else items)]
        return {"jobs": jobs[::-1] if r.front else jobs}
