# Accounts, auto-login and the API

Everything is under **Settings**: *My account* for everyone, *Users* and *Auto-login* for a User administrator.
Accounts are stored in `asset-studio/system/auth.json` (not `config.json`). Passwords are scrypt hashes and
session tokens and API keys are stored only as hashes, so a copy of the file can't be used to sign in.

## Out of the box

There is one user, `studio`, with **Admin** and no password, and auto-login is on for this computer and
private network ranges (`127.0.0.1, ::1, 10.*, 172.16.0.0/12, 192.168.*`). So on a home network it works
like before: open the page and you're in. To lock it down:

1. *My account*: give `studio` a password.
2. *Auto-login*: choose **Only this computer** or **Always ask for a password**, or write your own allow list. A password alone locks
   nothing: a computer on the list is still signed in without it.
3. *Users*: add an account for each other person, with only the roles they need.

## Roles

A ticked heading covers everything under it, including models added to `config.json` later. Admin covers
everything, including roles added in later versions.

| Role | Allows |
|---|---|
| Admin | everything |
| User administrator | accounts, passwords, API keys, auto-login, allow list (only an Admin can give or change Admin) |
| System administrator | the model settings (`config.json`), fan control, folder texturing |
| Queue manager | pause the queue, reorder, put first, cancel, retry, remove and delete anyone's jobs and files |
| Generation → 3D models → Text → image / Image → 3D / Texturing / Materials | each model by name, or all of a kind |
| Generation → 3D models → Uploading models and clean topology | bring in models of your own, and lay a model again in quads |
| Generation → 3D models → Asset ripping | make boards and rip pieces out of photos; Clean up also needs its image model |
| Generation → Audio | each audio model by name, or all |

Without Queue manager a user can still cancel, retry and remove **their own** jobs, delete their own files and change their own asset ripping boards and folders. Everyone signed in can see every project, make their own, and send
their jobs to any folder.
Everyone signed in can see the whole queue and every output. Jobs record who queued them; pipeline follow-ups
belong to whoever queued the first job; jobs from the drop folders belong to no one.

At least one enabled user must keep Admin or User administrator: the server refuses a change that would
leave nobody able to manage accounts.

## Auto-login

Browsers on the allow list are signed in as the chosen user. The allow list takes, comma-separated:
`192.168.1.20`, `192.168.1.0/24`, `192.168.1.*`, `10.*`, `192.168.1.10-40`, `192.168.1.10-192.168.1.40`,
`*` (anywhere), and IPv6 addresses and networks.

- **Sign out** stops auto-login in that browser until someone signs in there.
- Auto-login only answers when the address bar shows an IP, `localhost`, a one-word name or a
  `.local` / `.lan` / `.home.arpa` / `.internal` name, so another website can't reach it through DNS
  rebinding. Add other names you use under *Extra host names*.
- **Docker and addresses.** With Docker's normal port publishing the container sees each computer's real
  address, and requests from the host itself come from the Docker gateway (e.g. `172.17.0.1`). Some setups
  (rootless Docker, the userland proxy) show *every* caller as the gateway; then an allow list can't tell
  computers apart. *Auto-login → Check* shows the address the server sees: open it from two computers.
- The studio refuses a change that would lock you out: one that ends auto-login for your own browser while nobody who can manage accounts has a password.
- Installed without a container, the studio only answers its own computer unless it is started with `--lan`, whatever this list says.
- Behind a reverse proxy, list the proxy under *Trusted proxies* so its `X-Forwarded-For` is believed.

## API

Each user can turn **API access** on in *My account* (or an admin can in *Users*):

- **With a key**: `Authorization: Bearer as_...` (or `X-API-Key: as_...`), from any address that can reach
  the studio. The key is shown once; generating a new one replaces it.
- **Without a key**: send `X-User: <name>`. Accepted only from addresses on the auto-login allow list.

API calls have the same roles as the user. Browser pages are protected against other websites posting to
the studio (Origin and `Sec-Fetch-Site` checks); API calls with a key or `X-User` can't be sent by another
website without the studio's consent, so they aren't checked.

Useful endpoints for scripts and agents (the full list is at `/docs`, machine-readable at `/openapi.json`):

| | |
|---|---|
| `GET /api/me` | who you are, your roles, how you were signed in |
| `GET /api/state` | the queue plus the models *you* may use |
| `GET /api/jobs?status=queued,running&kind=t2i&user=me` | filtered job list |
| `GET /api/jobs/{id}` | one job |
| `GET /api/jobs/{id}/wait?timeout=120` | returns when the job finishes (or after the timeout): no polling loop |
| `POST /api/t2i`, `/api/edit` (form: `prompt`, `files` and/or `paths`), `/api/3d`, `/api/texture`, `/api/audio`, `/api/material`, `/api/material/photo` (form: `file` or `path`, `area`, `size`, `tile`, `even`) | queue work |
| `GET`/`POST /api/folders`, `POST /api/assets/place` | projects and folders; move, share or duplicate assets (`app/library.py`). The endpoints that queue work take a `folder` id; without one, results go to Unsorted or to the folder of the asset they are made from |
| `POST /api/assets/delete` (`items`), `GET /api/bin`, `POST /api/bin/restore`, `/api/bin/delete` (`ids`, or `all`) | delete assets, boards or pieces into the bin; what is in it; put things back; delete them for good |
| `POST /api/assets/zip` (`paths`) | several files as one .zip: the answer's `url` is the download |
| `POST /api/boards/{id}/items/{piece}/remake` | redraw, regenerate, focus or upscale (`factor` 2 or 4): a new take of a ripped piece |
| `GET /api/boards`, `GET`/`POST /api/boards/{id}`, `POST /api/boards/{id}/rip` | asset ripping boards (`app/boards.py`) |
| `POST /api/batch` | like `/api/t2i`, with `prompts`: a list, one job each |
| `POST /api/export`, `/api/export/check` | an asset pack of a `folder` or `paths`; what would be in it and what its licences allow |
| `POST /api/import` | your own model, as a form: `file`, and optional `refs` with `views`, `name`, `up`, `front`, `height`, `folder` |
| `POST /api/import/refs` | pictures to texture an uploaded model from (`path`, `refs`, `views`) |
| `POST /api/remesh` | clean topology (`path`, `quads`) |
| `POST /api/export/model` | one model for an engine (`path`, `to`, `lods`, `collision`); the answer's `url` is the download |
| `PUT /api/me/prefs` | your default `export` type, `lods` and `collision` |
| `POST /api/rig` | bones and animation for a character (`path`, optional `joints`) |
| `GET /file?path=...` | download an output |
| `POST /api/link` | a download address for one file (`path`) that works for an hour without signing in |
| `POST /api/models/{name}/download` (`size` for image models), `/api/models/{name}/stop` | download a model and set it up, or change its size; progress is under `downloads` in `GET /api/models` (System administrator) |
| `GET /api/models`, `GET /api/storage`, `POST /api/storage/clean` | what is downloaded, and the sizes there are; what takes up the disk; delete leftover working folders (System administrator for the last two) |
| `GET /api/health` | no sign-in needed. 503 when the queue has stopped for good; `warnings` are problems it can get over |

```bash
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"prompt":"a wooden treasure chest, game asset, white background","models":["klein"]}' \
  http://studio.lan:29995/api/t2i
```

## Agents (MCP)

`scripts/mcp_server.py` gives an agent the studio as tools: `whoami`, `list_models`, `list_settings`, `generate_image`
(optionally the whole image → 3D → texture pipeline), `image_to_3d` (a generated image, or local files to
upload, single or a view set), `texture_model`, `generate_material`, `generate_audio`, `generate_batch`, `upload_model`, `clean_topology`, `rig_model`, `export_model`, `export_pack`, `list_folders`, `list_tagged`, `tag_assets`, `list_jobs`,
`get_job`, `wait_for_job` (also waits for the 3D and texture jobs a job spawns), `cancel_job`, `pause_queue`, `resume_queue`, `queue_pause`, `studio_version`, `update_studio`, `view_image`
(the agent sees the picture) and `download_output`. The studio serves them itself at `/mcp` (an agent's
client needs only the URL and an `Authorization: Bearer` key), and the same file also runs on the agent's
computer over stdio for clients that can't use a URL. Either way the agent gets exactly the roles of the
user whose key it has. Give each agent its own user.

Setting it up for each harness (Claude Code, Claude Desktop, Cursor, VS Code, Codex, Gemini CLI…), and
using the API without MCP: [CONNECT-AGENTS.md](CONNECT-AGENTS.md). Without a key, set `ASSET_STUDIO_USER`
instead of `ASSET_STUDIO_KEY` (the keyless rules above apply).

## Logs

Every project folder (`<stage>/processing|done|failed/<project>/`) has a `job.log` of the whole job,
in headed sections: `JOB QUEUED` (who, from where, the settings, the input files), `FILE TRANSFER` for
every file copied or moved (what, from where, to where, why), `STAGE n/N`, `MODEL RUN START` / `END`
(with the path of that run's own log), `ERROR` with the full traceback, and `JOB DONE` / `FAILED` with
the outputs.

Each model run's own `.log` starts with what it was handed (`HANDED TO THE MODEL`: every argument, input
files with size and date; `JOB SETTINGS`; `JOB INPUT FILES`; the GPU-related `ENVIRONMENT`; the
`FULL COMMAND` to re-run it by hand), then `MODEL OUTPUT` with a `---- stage ----` line at each step,
then `RESULT`: exit code, time taken and every file it wrote.

## Locked out

On the computer running Asset Studio:

```bash
docker compose -f compose.nvidia.yaml exec studio python3 /opt/asset-studio/app/auth.py reset studio
```

Without a container: `./start.sh --reset-password studio`, or on Windows, in a command prompt in the studio's folder, `start.bat --reset-password studio`.

It asks for a new password (blank = none), enables the user, gives it Admin and signs it out everywhere.

## What this protects against, and what it doesn't

It's meant to keep other people on your network (a housemate, a guest) out, or to give people in a shared
studio only the models they should use. It is not meant for exposing the studio to the internet:

- It's plain HTTP: on a shared network a password can be sniffed. For anything beyond a home LAN, put it
  behind a reverse proxy with HTTPS (Caddy does this in two lines), or reach it over Tailscale/WireGuard.
- The drop folders (`asset-studio/inbox/`) bypass accounts: anyone who can write there can queue jobs.
- Anyone with shell access to the host can reset passwords (by design: that's the recovery path).
