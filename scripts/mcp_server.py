#!/usr/bin/env python3
"""MCP server for Asset Studio: lets an agent (Claude Code, Claude Desktop, any MCP client) queue images,
3D models, textures, materials and audio, wait for them and fetch the results, as the user its API key
belongs to. Accounts and permissions stay on the studio.

Two ways to use it:

- Remote (easiest): the studio serves these same tools at http://<studio>:29995/mcp. Point the agent's
  MCP client at that URL with the header  Authorization: Bearer as_...  and nothing is installed.
- Local (this file over stdio), for clients that only run local MCP servers:

    pip install mcp                     # 1.x or 2.x both work
    ASSET_STUDIO_URL=http://studio.lan:29995 ASSET_STUDIO_KEY=as_... python3 mcp_server.py

Without a key, set ASSET_STUDIO_USER instead (sent as X-User): accepted only from the auto-login allow list,
for a user whose API access is on with no key set. See docs/CONNECT-AGENTS.md.
"""
import base64, json, os, time
try:
    import httpx2 as httpx                                  # what mcp 2.x installs
except ImportError:
    import httpx                                            # what mcp 1.x installs

try:                                                        # mcp 2.x
    from mcp.server.mcpserver import MCPServer as Server, Image, Context
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:                                         # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server, Image, Context
    from mcp.server.fastmcp.exceptions import ToolError

URL = os.environ.get("ASSET_STUDIO_URL", "http://localhost:29995").rstrip("/")
KEY = os.environ.get("ASSET_STUDIO_KEY", "")
USER = os.environ.get("ASSET_STUDIO_USER", "")
DOWNLOADS = os.path.expanduser(os.environ.get("ASSET_STUDIO_DOWNLOADS", "~/asset-studio-downloads"))
HEADERS = {"Authorization": f"Bearer {KEY}"} if KEY else {"X-User": USER} if USER else {}

# Set by the studio when it serves these tools itself (server.py): calls go straight into its own app as the
# user who made the MCP request, and files are on the studio, not on the agent's computer.
EMBEDDED = None      # {"transport": an httpx ASGI transport, "headers": fn(request) -> headers, "url": fn(request) -> public URL}

INSTRUCTIONS = """Asset Studio is a single-GPU job queue for game assets.
Jobs run one at a time and are slow: an image takes about a minute, a 3D model 5-25 minutes, texturing 1-35+ minutes.
Typical flow: list_models -> generate_image (optionally then_3d with texture methods for the whole pipeline)
-> wait_for_job (follow_pipeline=true) -> view_image / download_output. edit_image changes a picture that exists. Paths in results are paths on the
studio; pass them back to image_to_3d, texture_model, view_image and download_output as they are.
Only use models list_models returns: the others are not allowed for this user."""

mcp = Server("asset-studio", instructions=INSTRUCTIONS)


class StudioError(ToolError):
    """Shown to the agent as is (the studio's own message: which model or role is missing, and so on)."""


def _request(ctx):
    try: return ctx.request_context.request
    except (AttributeError, ValueError): return None


async def call(ctx, method, path, **kw):
    if EMBEDDED:
        req = _request(ctx)
        client = httpx.AsyncClient(transport=EMBEDDED["transport"], base_url="http://studio",
                                   headers=EMBEDDED["headers"](req), timeout=httpx.Timeout(330, connect=10))
    else:
        client = httpx.AsyncClient(base_url=URL, headers=HEADERS, timeout=httpx.Timeout(330, connect=10))
    async with client as c:
        try:
            r = await c.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise StudioError(f"can't reach Asset Studio at {URL}: {e}")
    if r.status_code >= 400:
        try: detail = r.json().get("detail", r.text)
        except ValueError: detail = r.text
        hint = {401: " (check the API key, and that API access is on for that user)",
                403: " (this user's roles don't allow it)"}.get(r.status_code, "")
        raise StudioError(f"{r.status_code}: {detail}{hint}")
    return r


async def get(ctx, path, **params): return (await call(ctx, "GET", path, params=params)).json()
async def post(ctx, path, body=None): return (await call(ctx, "POST", path, json=body or {})).json()


def summary(j, log_lines=0):
    """The parts of a job an agent needs."""
    out = {k: j.get(k) for k in ("id", "kind", "name", "status", "stage", "overall", "error", "user",
                                 "parent", "source", "created", "started", "finished", "retries") if j.get(k) not in (None, "")}
    out["outputs"] = [{k: o[k] for k in ("type", "path", "model", "method", "seed", "seconds", "rigged", "preview", "clips", "notes", "assets", "licence", "left_out") if o.get(k) is not None}
                      for o in j.get("outputs", [])]
    if log_lines and j.get("log"): out["log_tail"] = j["log"][-log_lines:]
    return out


@mcp.tool()
async def whoami(ctx: Context) -> dict:
    """The studio user this server acts as: name, roles, what it may do (queue, system, users...)."""
    return await get(ctx, "/api/me")


@mcp.tool()
async def list_models(ctx: Context) -> dict:
    """The models this user may use, with descriptions and defaults: text-to-image models, single-image
    and view-set 3D shape models, texture methods (repaint ones can repaint areas), audio profiles,
    style presets, models that aren't downloaded, and the studio's GPU and queue length."""
    s = await get(ctx, "/api/state")
    return {"text_to_image": s["profiles"], "default_text_to_image": s["default_models"],
            "image_editing": s["edit_models"], "saved_characters": s.get("characters", {}).get("models", []), "consistency_lora": s.get("characters", {}).get("lora", []), "image_to_3d": s["shapes"], "default_image_to_3d": s["default_shapes"],
            "texture_methods": s["tex_methods"], "repaint_methods": s["repaint_methods"],
            "audio": s["audio"], "styles": s.get("styles", {}), "not_downloaded": s.get("not_downloaded", {}), "finishing_defaults": s.get("finish"), "gpu": (s.get("gpu") or {}).get("name"),
            "queued_or_running": sum(j["status"] in ("queued", "running") for j in s["jobs"]),
            "config_error": s.get("config_error")}


@mcp.tool()
async def list_settings(ctx: Context, section: str = "") -> dict:
    """Every setting a job's `tune` can change, with its range and its value now. section: t2i, turnaround, i2m, m2t,
    finish, material, audio or gpu (empty = all). Pass only what you want to change, in the same layout without the
    lists: tune = {"i2m": {"hy21": {"steps": 20}}, "m2t": {"project": {"size": 4096}}, "finish": {"roughness": 0.5}}."""
    t = await get(ctx, "/api/tuning")
    if section and section not in t: raise StudioError(f"no section {section} (have: {', '.join(t)})")
    return {section: t[section]} if section else t


@mcp.tool()
async def generate_image(ctx: Context, prompt: str, models: list[str] | None = None, count: int = 1, seed: int = -1,
                         width: int = 1024, height: int = 1024, steps: int | None = None, name: str = "",
                         then_3d: bool = False, shapes: list[str] | None = None, steps_3d: int | None = None,
                         texture: list[str] | None = None, texture_prompt: str = "", turnaround: bool = False, views_only: bool = False,
                         faces: int | None = None, height_m: float | None = None,
                         tune: dict | None = None, style: str = "", folder: str = "", character: str = "", consistency: bool = False) -> dict:
    """Queue text -> image, one image per model per count. models: names from list_models (empty = defaults).
    then_3d: also turn every image into a 3D model (shapes: single-image 3D models; texture: texture methods,
    e.g. ["project"]). turnaround: draw front, side and back views of one character and build one view-set
    model from them; with views_only, stop after the three pictures (then model_from_turnaround). faces: reduce models to this many faces (0 = keep all); height_m: scale to metres.
    tune: any other setting, see list_settings. style: a preset from list_models, for one look across assets.
    folder: the id of a library folder for the results (list_folders). character: a saved character (list_characters) to
    draw again, FLUX.2 klein 4B and 9B only; the prompt then says the new pose or scene. consistency: with a character or
    turnaround, add the consistency LoRA (klein 9B, if list_models has it under consistency_lora).
    Returns the job; use wait_for_job with follow_pipeline=true to wait for the 3D/texture follow-ups too."""
    body = {"prompt": prompt, "models": models or [], "count": count, "seed": seed, "width": width,
            "height": height, "name": name, "then3d": then_3d, "turnaround": turnaround, "views_only": views_only, "shape": shapes or [],
            "texture": texture or [], "tex_prompt": texture_prompt,
            "faces3d": "" if faces is None else str(faces), "height3d": "" if height_m is None else str(height_m), "tune": tune or {}, "style": style, "folder": folder,
            "character": character, "consistency": consistency}
    if steps: body["steps"] = steps
    if steps_3d: body["steps3d"] = steps_3d
    return summary(await post(ctx, "/api/t2i", body))


@mcp.tool()
async def turnaround_from_image(ctx: Context, image: str, notes: str = "", models: list[str] | None = None, name: str = "", then_3d: bool = False,
                                shapes: list[str] | None = None, texture: list[str] | None = None, folder: str = "", building: bool = False, keep_front: bool = False,
                                sign: str = "", sign_words: str = "", front_notes: str = "") -> dict:
    """Queue the side and back views of a picture that is in the studio (a studio path), keeping that picture as the front.
    Works best when the whole subject faces the viewer. notes: what the picture doesn't show, e.g. "a braid down the back".
    models: image_editing models from list_models. then_3d: also build one model from the three views (shapes: view-set 3D models).
    Without it, look at the pictures first, then use model_from_turnaround. building: for houses, shops and towers; the front is then drawn
    again straight on, whole and on a flat base, unless keep_front. Look at the picture and say what is on its front, or lettering is made
    up: sign none (the default), picture (a banner or symbol without words) or words, with the exact words in sign_words.
    front_notes: what glows on the front and in which colour, e.g. "a purple panel in the middle"; without it coloured windows often turn yellow."""
    return summary(await post(ctx, "/api/turnaround", {"path": image, "prompt": notes, "models": models or [], "name": name, "then3d": then_3d, "subject": "building" if building else "", "keep_front": keep_front, "sign": sign, "sign_words": sign_words, "front_notes": front_notes,
                                                       "shape": shapes or [], "texture": texture or [], "folder": folder}))

@mcp.tool()
async def extend_image(ctx: Context, image: str, left: float = 0, right: float = 0, top: float = 0, bottom: float = 0, notes: str = "",
                       count: int = 1, seed: int = -1, name: str = "", folder: str = "") -> dict:
    """Queue a bigger version of a picture that is in the studio (a studio path): what is past its edges is drawn to match, the picture
    itself is kept (outpainting). left, right, top, bottom: how much to add there, as a share of its width or height (0.25 = a quarter, at
    most 1.2; the whole result at most 3.2 times the picture). notes: what the new part shows (optional). Needs FLUX.2 klein 4B and its outpainting LoRA."""
    return summary(await post(ctx, "/api/extend", {"path": image, "left": left, "right": right, "top": top, "bottom": bottom, "note": notes,
                                                   "count": count, "seed": seed, "name": name, "folder": folder}))

@mcp.tool()
async def model_from_turnaround(ctx: Context, image: str, shapes: list[str] | None = None, texture: list[str] | None = None) -> dict:
    """Queue a 3D model from a finished turnaround. image: the studio path of any one of its pictures; the others are found by themselves."""
    return summary(await post(ctx, "/api/turnaround/3d", {"path": image, "shape": shapes or [], "texture": texture or []}))

@mcp.tool()
async def generate_batch(ctx: Context, prompts: list[str], names: list[str] | None = None, style: str = "",
                         models: list[str] | None = None, count: int = 1, seed: int = -1, width: int = 1024, height: int = 1024,
                         then_3d: bool = False, shapes: list[str] | None = None, texture: list[str] | None = None,
                         faces: int | None = None, height_m: float | None = None, folder: str = "", character: str = "",
                         consistency: bool = False) -> list[dict]:
    """Queue up to 100 prompts at once, one job each, all with the same settings and style: for a set of matching assets.
    names: one per prompt, in the same order (optional). The other settings are those of generate_image. Returns the jobs."""
    if names and len(names) != len(prompts): raise StudioError("names needs one entry per prompt")
    body = {"prompts": [{"prompt": p, "name": (names or [""] * len(prompts))[i]} for i, p in enumerate(prompts)], "style": style, "models": models or [],
            "count": count, "seed": seed, "width": width, "height": height, "then3d": then_3d, "shape": shapes or [], "texture": texture or [],
            "faces3d": "" if faces is None else str(faces), "height3d": "" if height_m is None else str(height_m), "folder": folder,
            "character": character, "consistency": consistency}
    return [summary(j) for j in (await post(ctx, "/api/batch", body))["jobs"]]


@mcp.tool()
async def list_folders(ctx: Context) -> list[dict]:
    """The projects and folders of the library: id, name and path. "unsorted" stands for what is in no folder."""
    return [{k: f.get(k) for k in ("id", "name", "path")} for f in await get(ctx, "/api/folders")]


@mcp.tool()
async def rig_model(ctx: Context, model_path: str, joints: dict[str, list[float]] | None = None) -> dict:
    """Queue bones and basic animation (idle, walk, run, wave) for one character standing on two legs, facing +Z, arms
    away from the body. Texture it first. The result is a new .glb; look at its preview with view_image: joints that are
    in the wrong place can be corrected by rigging the result again with joints={"LeftLowerArm": [x, y, z]}."""
    return summary(await post(ctx, "/api/rig", {"path": model_path, "joints": joints or {}}))


@mcp.tool()
async def export_pack(ctx: Context, name: str = "", folder: str = "", paths: list[str] | None = None, lods: int = 2,
                      collision: int = 1, engine: str = "", fbx: bool = True, textures: bool = True, sellable_only: bool = False, check_only: bool = False) -> dict:
    """Queue an asset pack: one .zip with named models (.glb, .fbx, levels of detail, collision shapes), pictures, material
    maps, audio, thumbnails, manifest.json and LICENCES.txt. Give a folder (id from list_folders, everything in it) or paths.
    engine: unity, unreal, godot, fbx or stl (3D printing) for only what that engine takes in; empty = everything.
    lods: 0-4 extra levels, collision: 0-16 shapes per model. sellable_only: leave out what may not be sold.
    check_only: don't make it, only tell what would be in it and what its licences allow. Get the .zip with download_output."""
    body = {"name": name, "folder": folder, "paths": paths or [], "lods": lods, "collision": collision, "engine": engine, "fbx": fbx, "textures": textures, "sellable_only": sellable_only}
    return await post(ctx, "/api/export/check", body) if check_only else summary(await post(ctx, "/api/export", body))


@mcp.tool()
async def export_model(ctx: Context, model_path: str, to: str = "", lods: int | None = None, collision: int | None = None) -> dict:
    """One finished model, ready for an engine or a 3D printer: a .zip, or one .glb or .stl. to: glb, fbx, unity, unreal, godot or stl; empty = this user's
    default. lods: 0-4 extra levels of detail, collision: 0-16 shapes (Unity, Unreal; collision also Godot). Returns url (relative to the
    studio, same sign-in), name, notes and whether it may be sold."""
    return await post(ctx, "/api/export/model", {"path": model_path, "to": to, "lods": lods, "collision": collision})


@mcp.tool()
async def clean_topology(ctx: Context, model_path: str, quads: int = 10000) -> dict:
    """Queue clean topology: the model laid again as an even grid of quads, with its texture carried over, as a new model. Do it
    before rig_model, and look at the result: thin cloth and fingers can come out rough. It bends better than generated triangles. quads: 200-50000. A 409 means the install needs rebuilding: tell the user."""
    return summary(await post(ctx, "/api/remesh", {"path": model_path, "quads": quads}))


@mcp.tool()
async def upload_model(ctx: Context, file: str = "", file_base64: str = "", filename: str = "model.glb", views_base64: dict[str, str] | None = None,
                       name: str = "", up: str = "y", front: str = "+z", height_m: float | None = None, folder: str = "") -> dict:
    """Bring your own 3D model into the studio: .glb, .gltf, .obj, .stl, .ply, .off, .3mf, or a .zip with one and its textures. Give file (local
    server only: a file on this computer) or file_base64 with filename (for its type). views_base64: pictures of it {"front": ..., "back"?,
    "left"?, "right"?}, needed to texture it. up: y or z; front: +z, -z, +x or -x (which way it faces now). height_m: scale it to that."""
    if file_base64: data = (os.path.basename(filename), _decode("file_base64", file_base64))
    elif EMBEDDED: raise StudioError("the studio can't read files on your computer: send it as file_base64 with filename")
    elif not os.path.isfile(file): raise StudioError(f"no such local file: {file}")
    else:
        with open(file, "rb") as f: data = (os.path.basename(file), f.read())
    files = [("file", data)] + [("refs", (f"{v}.png", _decode(v, d))) for v, d in (views_base64 or {}).items()]
    form = {"views": ",".join(views_base64 or {}), "name": name, "up": up, "front": front, "height": "" if height_m is None else str(height_m), "folder": folder}
    return summary((await call(ctx, "POST", "/api/import", data=form, files=files)).json())


@mcp.tool()
async def edit_image(ctx: Context, prompt: str, images: list[str] | None = None, images_base64: list[str] | None = None,
                     models: list[str] | None = None, count: int = 1, seed: int = -1, size: str = "", name: str = "",
                     tune: dict | None = None, consistency: bool = False) -> dict:
    """Queue an edit of an existing picture: the prompt says what to change, and what must stay the same. The original is
    kept. Up to 4 pictures: the first is the one that is changed, the others are references ("the hat from image 2").
    Say what to take from each reference and what to leave ("not its pose, clothes or background"): one that isn't mentioned tends to be copied whole.
    images: studio paths (from a job's outputs) or, local server only, files on this computer. images_base64: pictures of
    your own as base64, added after images. models: image_editing names from list_models. size: "1024x1024", empty = the
    shape of the first picture. consistency: add the consistency LoRA (klein 9B, if downloaded). FLUX 3 models work best with a description of the whole finished picture."""
    paths, files = _pictures(images, images_base64)
    data = {"prompt": prompt, "paths": json.dumps(paths), "models": ",".join(models or []), "count": str(count), "seed": str(seed),
            "size": size, "name": name, "tune": json.dumps(tune or {}), "consistency": "1" if consistency else ""}
    return summary((await call(ctx, "POST", "/api/edit", data=data, files=[("files", f) for f in files])).json())


def _pictures(images, images_base64):
    """(paths, files) as /api/edit and /api/characters take them."""
    paths, files = [], []
    for p in images or []:
        if not EMBEDDED and os.path.isfile(p):
            with open(p, "rb") as f: files.append((os.path.basename(p), f.read()))
            paths.append("")
        else: paths.append(p)
    for i, b in enumerate(images_base64 or []):
        files.append((f"image{i + 1}.png", _decode("images_base64", b))); paths.append("")
    return paths, files


@mcp.tool()
async def list_characters(ctx: Context) -> list[dict]:
    """The saved characters: name, what must stay the same, and their pictures (view_image shows them)."""
    return await get(ctx, "/api/characters")


@mcp.tool()
async def save_character(ctx: Context, name: str, notes: str = "", images: list[str] | None = None, images_base64: list[str] | None = None) -> dict:
    """Save a character from 1 to 4 pictures of it, to draw it again with generate_image(character=name). notes: what must
    stay the same, in a few words ("silver hair, blue ribbon, scar on the left cheek"). Pictures as in edit_image. One clear
    full-body picture on a plain background works; a side view or a close-up of the face adds detail but needs more memory."""
    paths, files = _pictures(images, images_base64)
    return (await call(ctx, "POST", "/api/characters", data={"name": name, "notes": notes, "paths": json.dumps(paths)}, files=[("files", f) for f in files])).json()


def _decode(name, data):
    try: return base64.b64decode(data.split(",", 1)[-1] if data.startswith("data:") else data, validate=False)
    except (ValueError, TypeError): raise StudioError(f"{name}: not valid base64")


@mcp.tool()
async def image_to_3d(ctx: Context, image: str = "", image_base64: str = "", views: dict[str, str] | None = None,
                      views_base64: dict[str, str] | None = None, shapes: list[str] | None = None,
                      steps: int | None = None, texture: list[str] | None = None, texture_prompt: str = "",
                      name: str = "", seed: int | None = None, faces: int | None = None,
                      height_m: float | None = None, tune: dict | None = None) -> dict:
    """Queue image -> 3D. Give one of:
    image: a generated image's studio path (from a job's outputs), or (local server only) a file on this computer;
    image_base64: an image's bytes as base64 (PNG/JPG/WebP), to send your own picture;
    views / views_base64: a view set {"front": ..., "back": ..., "left"?, "right"?} of local files / base64 images
    (front and back required).
    shapes: 3D models from list_models (single or views to match). texture: texture methods to apply afterwards,
    e.g. ["project", "hunyuan"]. name: the project name (also used for base64 images). tune: any other setting, see list_settings."""
    fin = {"faces": "" if faces is None else str(faces), "height": "" if height_m is None else str(height_m)}
    local_ok = not EMBEDDED
    if image and not image_base64 and not views and not views_base64 and not (local_ok and os.path.isfile(image)):
        body = {"path": image, "shape": shapes or [], "texture": texture or [], "tex_prompt": texture_prompt, "tune": tune or {}, **fin}
        if steps: body["steps"] = steps
        return summary(await post(ctx, "/api/send3d", body))
    base = name or "image"
    if views_base64:
        files = [(v, (f"{base}_{v}.png", _decode(v, d))) for v, d in views_base64.items()]
    elif image_base64:
        files = [("", (f"{base}.png", _decode("image_base64", image_base64)))]
    elif not local_ok:
        raise StudioError("the studio can't read files on your computer: send them as image_base64 / views_base64")
    else:
        pairs = list(views.items()) if views else [("", image)]
        for v, p in pairs:
            if not os.path.isfile(p): raise StudioError(f"no such local file: {p}")
        files = []
        for v, p in pairs:
            with open(p, "rb") as f: files.append((v, (os.path.basename(p), f.read())))
    is_set = bool(views or views_base64)
    data = {"views": ",".join(v for v, _ in files) if is_set else "", "name": name, "shape": ",".join(shapes or []),
            "texture": ",".join(texture or []), "tex_prompt": texture_prompt, "steps": str(steps or ""),
            "seed": "" if seed is None else str(seed), "tune": json.dumps(tune or {}), **fin}
    return summary((await call(ctx, "POST", "/api/3d", data=data, files=[("files", f) for _, f in files])).json())


@mcp.tool()
async def texture_model(ctx: Context, model_path: str, methods: list[str], prompt: str = "",
                        height_m: float | None = None, tune: dict | None = None) -> dict:
    """Texture (or re-texture) a generated model with the reference images of the job that made it.
    model_path: a .glb path from a job's outputs. methods: texture methods from list_models; each makes its
    own textured copy. prompt: extra guidance for the repaint methods. tune: any other setting, see list_settings."""
    body = {"path": model_path, "texture": methods, "tex_prompt": prompt, "tune": tune or {}}
    if height_m is not None: body["height"] = str(height_m)
    return summary(await post(ctx, "/api/texture", body))


AREA_HELP = """Say where with picks, points or both (neither = the whole model).
picks (easiest): [[view, x, y, radius], ...] - a spot in one of the preview image's panels (view = front,
right, back, left or top; x, y from 0 to 1 across that panel, 0, 0 = its top left under the label; ticks
mark every 0.1). Like a click with the brush: the brush sphere goes where a ray from that view first meets
the model. Several picks along a line make a stroke; space them about one radius apart.
points: brush spheres [[x, y, z, radius], ...] in the model file's own coordinates (metres; Y up, front = +Z).
radius is in metres: the model's size is in the preview's bounds. A texel is repainted when it is within
about 0.8 x radius of a sphere's centre. Start with preview_repaint_area and no picks to see the model."""


async def preview_repaint_area(ctx: Context, model_path: str, picks: list[list] | None = None,
                               points: list[list[float]] | None = None) -> list:
    """Dry run of repaint_area: shows which part of a textured model would be repainted, tinted red, from
    front/right/back/left/top, plus the share of the surface and the model's bounds. Queues nothing and needs
    no GPU."""
    j = await post(ctx, "/api/repaint-area/preview", {"path": model_path, "points": points or [], "picks": picks or []})
    r = await call(ctx, "GET", "/file", params={"path": j["views"]})
    info = {k: j[k] for k in ("points", "bounds", "texels", "fraction", "too_small", "picks_missed", "points_used")}
    return [Image(data=r.content, format="png"), str(info)]
preview_repaint_area.__doc__ += "\n" + AREA_HELP
mcp.tool()(preview_repaint_area)                                  # after the help is added: it becomes the description


async def repaint_area(ctx: Context, model_path: str, picks: list[list] | None = None,
                       points: list[list[float]] | None = None, prompt: str = "",
                       strength: float = 0.6, method: str = "") -> dict:
    """Repaint part of a textured model (or, with no points, refine all of it) with a repaint method
    (list_models -> repaint_methods), guided by the reference images of the job that made it; a new file.
    strength: 1 repaints freely, lower keeps more of the current texture. Check the area with
    preview_repaint_area first."""
    return summary(await post(ctx, "/api/repaint-area", {"path": model_path, "points": points or [],
                                                          "picks": picks or [], "prompt": prompt, "strength": strength, "method": method}))
repaint_area.__doc__ += "\n" + AREA_HELP
mcp.tool()(repaint_area)                                  # after the help is added: it becomes the description


@mcp.tool()
async def generate_material(ctx: Context, prompt: str, models: list[str] | None = None, seed: int = -1,
                            width: int | None = None, height: int | None = None, name: str = "",
                            tune: dict | None = None) -> dict:
    """Queue a seamless tiling material: colour texture plus height, normal, roughness and AO maps. tune: see list_settings."""
    return summary(await post(ctx, "/api/material", {"prompt": prompt, "models": models or [], "seed": seed,
                                                     "width": width, "height": height, "name": name, "tune": tune or {}}))


@mcp.tool()
async def material_from_photo(ctx: Context, image: str = "", image_base64: str = "", area: list[float] | None = None, size: int = 0,
                              tile: bool = True, even_light: bool = True, name: str = "", folder: str = "", tune: dict | None = None) -> dict:
    """Queue a seamless material from a photo's own pixels, with height, normal, roughness and AO maps. No image model is used.
    image: a picture's studio path, or (local server only) a file on this computer; image_base64: a picture of your own.
    area: the square to use, [x, y, width, height] as shares of the picture from 0 to 1 (empty = the largest square in the middle);
    choose a flat part seen straight on. size: 512, 1024 or 2048 (0 = what suits it). tile: false when it already tiles.
    even_light: take out shading across the photo. Check the _tiled.png result for a visible join."""
    form = {"area": ",".join(str(v) for v in area or []), "size": str(size), "tile": "1" if tile else "0", "even": "1" if even_light else "0",
            "name": name, "folder": folder, "tune": json.dumps(tune or {})}
    files = None
    if image_base64: files = [("file", (f"{name or 'photo'}.png", _decode("image_base64", image_base64)))]
    elif not EMBEDDED and os.path.isfile(image):
        with open(image, "rb") as f: files = [("file", (os.path.basename(image), f.read()))]
    elif image: form["path"] = image
    else: raise StudioError("give image or image_base64")
    return summary((await call(ctx, "POST", "/api/material/photo", data=form, files=files)).json())


@mcp.tool()
async def generate_audio(ctx: Context, profile: str, prompt: str, lyrics: str = "", seconds: float | None = None,
                         voice: str = "", count: int = 1, seed: int = -1, name: str = "",
                         tune: dict | None = None) -> dict:
    """Queue audio with a profile from list_models: music (prompt = style, optional lyrics), sfx
    (prompt = the sound) or speech (prompt = the text; voice from the profile's voices). tune: see list_settings."""
    return summary(await post(ctx, "/api/audio", {"profile": profile, "prompt": prompt, "lyrics": lyrics,
                                                  "seconds": seconds, "voice": voice, "count": count, "seed": seed,
                                                  "name": name, "tune": tune or {}}))


@mcp.tool()
async def list_tagged(ctx: Context, tag: str = "", folder: str = "") -> dict:
    """The tags in use, with how many things have each. With tag: also every file, board and ripped piece that has it, in any folder.
    folder: an id from list_folders, to look only in the project that folder is in."""
    return await get(ctx, "/api/tags", tag=tag, folder=folder)


@mcp.tool()
async def tag_assets(ctx: Context, paths: list[str], add: list[str] | None = None, remove: list[str] | None = None) -> dict:
    """Put tags on finished files (paths from a job's outputs) or ripped pieces (their picture's path), or take them off.
    A tag is a few words of up to 40 characters; capitals make no difference."""
    return await post(ctx, "/api/assets/tag", {"items": [{"path": p} for p in paths], "add": add or [], "remove": remove or []})


@mcp.tool()
async def list_jobs(ctx: Context, status: str = "", kind: str = "", mine: bool = False, limit: int = 30) -> list[dict]:
    """Jobs in the queue and history. status: comma-separated queued,running,done,failed,cancelled.
    kind: t2i,3d,3dmv,texture,material,audio,rip,update. mine: only this user's jobs."""
    return [summary(j) for j in await get(ctx, "/api/jobs", status=status, kind=kind, user="me" if mine else "", limit=limit)]


@mcp.tool()
async def get_job(ctx: Context, job_id: str, log_lines: int = 15) -> dict:
    """One job: status, current stage, overall progress %, error, outputs (studio paths), last log lines."""
    return summary(await get(ctx, f"/api/jobs/{job_id}"), log_lines)


@mcp.tool()
async def wait_for_job(ctx: Context, job_id: str, timeout_seconds: int = 600, follow_pipeline: bool = True) -> dict:
    """Wait until a job finishes (done, failed or cancelled), up to timeout_seconds. With follow_pipeline,
    also wait for the jobs it spawned (3D models from its images, their textures) and return them all.
    If it times out, the result says so and the jobs keep running: call again to keep waiting. Keep
    timeout_seconds within your client's tool time limit (10 minutes is safe for most)."""
    end = time.time() + max(1, timeout_seconds)
    done = {}
    pending = [job_id]
    while pending:
        jid = pending.pop(0)
        while True:
            left = end - time.time()
            j = await get(ctx, f"/api/jobs/{jid}/wait", timeout=max(1, min(left, 300)))
            if j["status"] not in ("queued", "running") or time.time() >= end: break
        done[jid] = j
        if j["status"] in ("queued", "running"):
            return {"timed_out": True, "jobs": [summary(x, 5) for x in done.values()]} | await get(ctx, "/api/queue/pause")
        if follow_pipeline:
            kids = [k for k in await get(ctx, "/api/jobs", limit=1000)
                    if k["id"] not in done and k["id"] not in pending and
                    (k.get("parent") in done or k.get("source") in {f"pipeline:{d}" for d in done})]
            pending += [k["id"] for k in kids]
    jobs = [summary(x, 0 if x["status"] == "done" else 10) for x in done.values()]
    return {"timed_out": False, "all_done": all(x["status"] == "done" for x in done.values()), "jobs": jobs}


@mcp.tool()
async def cancel_job(ctx: Context, job_id: str) -> dict:
    """Cancel a queued job or stop a running one (your own, or anyone's with Queue manager)."""
    return await post(ctx, f"/api/jobs/{job_id}/cancel")


@mcp.tool()
async def pause_queue(ctx: Context, top: bool = True, minutes: int | None = None, cancel_current: bool = False) -> dict:
    """Pause the studio's queue for everyone (needs Queue manager). Only when your user asked for it.
    top: true pauses before the next job, false first finishes the jobs that are waiting now.
    minutes: how long (1 to 10080), counted from when the queue has really stopped; leave it out for no end.
    cancel_current: also stop the job that is running now. Calling it again replaces the pause."""
    return await post(ctx, "/api/queue/pause", {"top": top, "minutes": minutes, "cancel_current": cancel_current})


@mcp.tool()
async def resume_queue(ctx: Context) -> dict:
    """End a pause, or call off one that hasn't started yet (needs Queue manager)."""
    return await post(ctx, "/api/queue/resume")


@mcp.tool()
async def queue_pause(ctx: Context) -> dict:
    """Is the queue paused? pause is null when it isn't. Otherwise: paused (false = it starts after `after` more jobs),
    left (seconds, null = no end), and who paused it."""
    return await get(ctx, "/api/queue/pause")


@mcp.tool()
async def studio_version(ctx: Context) -> dict:
    """Which version the studio runs, which channel it follows, and whether a newer one is known (needs System administrator)."""
    return await get(ctx, "/api/update")


@mcp.tool()
async def update_studio(ctx: Context, check_only: bool = False) -> dict:
    """Update the studio to the newest version of the channel it follows (needs System administrator). Only when your user asked for it.
    It waits its turn in the queue, then the studio restarts: calls fail for a minute or so, and waiting jobs stay in the queue.
    Afterwards compare studio_version. check_only: just look whether there is a newer version."""
    return await post(ctx, "/api/update/" + ("check" if check_only else "now"))


@mcp.tool()
async def view_image(ctx: Context, path: str) -> Image:
    """Look at a generated image (a studio path from a job's outputs: .png/.jpg/.webp)."""
    r = await call(ctx, "GET", "/file", params={"path": path})
    fmt = os.path.splitext(path)[1].lstrip(".").lower().replace("jpg", "jpeg") or "png"
    return Image(data=r.content, format=fmt)


@mcp.tool()
async def download_output(ctx: Context, path: str, dest_dir: str = "") -> dict:
    """Get a finished file (image, .glb model, map, audio, .zip pack) from the studio.
    Local server: saves it on this computer (dest_dir, default ASSET_STUDIO_DOWNLOADS or ~/asset-studio-downloads)
    and returns local_path. Remote (/mcp) server: returns a url that works for an hour without signing in
    (e.g. curl -o file "<url>")."""
    if EMBEDDED:
        l = await post(ctx, "/api/link", {"path": path})                 # (only if this user may read it)
        return {"url": EMBEDDED["url"](_request(ctx)) + l["url"], "filename": os.path.basename(path), "valid_seconds": l["seconds"]}
    r = await call(ctx, "GET", "/file", params={"path": path})
    d = os.path.expanduser(dest_dir or DOWNLOADS); os.makedirs(d, exist_ok=True)
    local = os.path.join(d, os.path.basename(path))
    with open(local, "wb") as f: f.write(r.content)
    return {"local_path": local, "bytes": len(r.content)}


if __name__ == "__main__":
    mcp.run()
