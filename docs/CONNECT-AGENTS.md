# Connecting an AI agent to Asset Studio

For an agent (or the person setting one up) that wants to *use* a running Asset Studio: queue images,
3D models, textures and audio, wait for them and fetch the results. Building the studio itself is
[AGENTS.md](../AGENTS.md).

There are three ways in, easiest first:

- **Remote MCP** (recommended): the studio serves its tools at `http://<studio>:29995/mcp`. The agent's
  client needs only that URL and an `Authorization: Bearer as_...` header. Nothing to install.
- **Local MCP**: `scripts/mcp_server.py` runs on the agent's computer over stdio, for clients that can't
  connect to a URL with a header (Claude Desktop, claude.ai).
- **HTTP**: any agent that can make web requests can use the API directly. See [Without MCP](#without-mcp).

Either way the agent acts as **one studio user** and gets exactly that user's roles. The tools are
`whoami`, `list_models`, `list_settings`, `generate_image`, `turnaround_from_image`, `extend_image`, `model_from_turnaround`, `image_to_3d`, `texture_model`, `generate_material`, `material_from_photo`,
`generate_audio`, `list_tagged`, `tag_assets`, `list_jobs`, `get_job`, `wait_for_job`, `cancel_job`, `pause_queue`, `resume_queue`, `queue_pause`, `studio_version`, `update_studio`, `view_image` and `download_output`.

## 1. The person: make the agent an account

An agent can't do this for itself; it needs someone with User administrator. In the studio:

1. **Settings → Users → + New user**, e.g. `agent-claude`. Leave the password blank (an agent never
   signs in through the browser).
2. Tick only what it needs, usually **Generation → 3D models** (and **Audio** if wanted). Don't give an
   agent Admin, User administrator or System administrator. Add **Queue manager** only if it should be
   able to reorder or cancel other people's jobs.
3. Tick **API access on**, **Save**, then **Generate key**. The key (`as_…`) is shown once: put it straight
   into the agent's config below, not into a chat.

One user per agent keeps their jobs apart in the queue and logs, and lets you switch one off without the
others.

## 2. Remote MCP: add the URL to the harness

Check the studio can be reached from the agent's computer first:

```bash
curl -s http://studio.lan:29995/api/health        # {"ok":true}
```

Use the studio computer's LAN address or name, not `localhost`, unless the agent runs on that same computer
(an agent inside a Docker container reaches a studio on its host as `host.docker.internal`).

Then give the client the URL `http://studio.lan:29995/mcp` (streamable HTTP) and the header
`Authorization: Bearer as_...`. Prefer each client's **user-level** config: a project-level file
(`.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`) holding the key ends up in git sooner or later.
The file locations and field names below are what each client documents as of this writing; if one has
changed, the client's own MCP documentation wins. Restart the client (or reload its MCP servers) afterwards.

**Claude Code**

```bash
claude mcp add --transport http --scope user asset-studio http://studio.lan:29995/mcp \
  --header "Authorization: Bearer as_..."
```

**Cursor** (`~/.cursor/mcp.json`)

```json
{"mcpServers": {"asset-studio": {"url": "http://studio.lan:29995/mcp",
                                 "headers": {"Authorization": "Bearer as_..."}}}}
```

**VS Code** (agent mode; user-level `mcp.json`: command palette, *MCP: Open User Configuration*). It can
prompt for the key instead of storing it:

```json
{
  "inputs": [{"id": "studio-key", "type": "promptString", "description": "Asset Studio API key", "password": true}],
  "servers": {"asset-studio": {"type": "http", "url": "http://studio.lan:29995/mcp",
                               "headers": {"Authorization": "Bearer ${input:studio-key}"}}}
}
```

**Gemini CLI** (`~/.gemini/settings.json`)

```json
{"mcpServers": {"asset-studio": {"httpUrl": "http://studio.lan:29995/mcp",
                                 "headers": {"Authorization": "Bearer as_..."}}}}
```

**Windsurf** (`~/.codeium/windsurf/mcp_config.json`)

```json
{"mcpServers": {"asset-studio": {"serverUrl": "http://studio.lan:29995/mcp",
                                 "headers": {"Authorization": "Bearer as_..."}}}}
```

**Codex CLI** (`~/.codex/config.toml`; reads the key from an environment variable)

```toml
[mcp_servers.asset-studio]
url = "http://studio.lan:29995/mcp"
bearer_token_env_var = "ASSET_STUDIO_KEY"
```

**Anything else**: any client that supports streamable-HTTP MCP servers with a custom header.

**Claude Desktop and claude.ai** connect to remote servers from Anthropic's cloud, which can't reach a
studio on your LAN (and their remote connectors expect OAuth, not a key), so use the local server below.
The same goes for any client that only runs local (stdio) servers.

Over remote MCP the studio can't see files on the agent's computer: `image_to_3d` takes your own pictures
as `image_base64` / `views_base64`, and `download_output` returns a URL that works for an hour without a key
(`view_image` shows an image directly). Treat that URL like the file itself: anyone who has it and can reach the studio can fetch it.

## 3. Local MCP: run the server on the agent's computer

Only if remote MCP doesn't fit the client. Needs Python 3.10+ (3.11+ for the current `mcp` 2.x).

```bash
# a private environment: system pip refuses installs on many Linux distributions ("externally managed")
python3 -m venv ~/.asset-studio-mcp
~/.asset-studio-mcp/bin/pip install mcp

# the server file: from a clone of this repository, or just the one file
curl -fsSLo ~/.asset-studio-mcp/mcp_server.py \
  https://raw.githubusercontent.com/tarmael/asset-studio/main/scripts/mcp_server.py
```

Read the file before running it: it is short, and it only talks to the studio URL you give it. On Windows
use `py -m venv %USERPROFILE%\.asset-studio-mcp`, `…\Scripts\pip install mcp`, and `…\Scripts\python.exe`
wherever the examples say `~/.asset-studio-mcp/bin/python`.

The client runs the venv's Python with the file's full path, with these environment variables:

| Variable | |
|---|---|
| `ASSET_STUDIO_URL` | e.g. `http://studio.lan:29995` |
| `ASSET_STUDIO_KEY` | the `as_…` key from step 1 |
| `ASSET_STUDIO_DOWNLOADS` | optional: where `download_output` saves files (default `~/asset-studio-downloads`) |

Use absolute paths (`/home/you/...`, not `~`) in JSON and TOML files: most clients don't expand `~`.

**Claude Desktop**: `claude_desktop_config.json` (Settings → Developer → Edit Config; macOS
`~/Library/Application Support/Claude/`, Windows `%APPDATA%\Claude\`). Cursor, Windsurf and Gemini CLI
take the same shape in the files listed above:

```json
{
  "mcpServers": {
    "asset-studio": {
      "command": "/home/you/.asset-studio-mcp/bin/python",
      "args": ["/home/you/.asset-studio-mcp/mcp_server.py"],
      "env": {"ASSET_STUDIO_URL": "http://studio.lan:29995", "ASSET_STUDIO_KEY": "as_..."}
    }
  }
}
```

**Claude Code**

```bash
claude mcp add asset-studio --scope user \
  -e ASSET_STUDIO_URL=http://studio.lan:29995 -e ASSET_STUDIO_KEY=as_... \
  -- /home/you/.asset-studio-mcp/bin/python /home/you/.asset-studio-mcp/mcp_server.py
```

**VS Code** uses `servers` with `"type": "stdio"` and the same `command`/`args`/`env`; **Codex CLI** uses
`command`, `args` and `env = { ... }` under `[mcp_servers.asset-studio]`.

## 4. Check it works

Ask the agent to call, in order:

1. `whoami`: its user name, roles, and `"how": "api key"`.
2. `list_models`: only the models its roles allow. Empty lists mean the roles are missing (step 1).
3. A small real job: `generate_image` with one model and `count` 1, then `wait_for_job`, then
   `view_image` on the output path. About a minute when the queue is empty.

Jobs are slow and run one at a time on one GPU (an image about a minute, a 3D model 5–25 minutes,
texturing up to half an hour or more), so an agent should queue work, then `wait_for_job`, rather than
poll. `wait_for_job` waits up to 10 minutes by default (most clients stop a tool call after about that) and
returns `timed_out: true` while jobs keep running; calling it again keeps waiting.

A set of matching assets, start to finish: `generate_batch` (a list of prompts, one `style`, a `folder` from `list_folders`, `then_3d`) →
`wait_for_job` on each → `export_pack` with `check_only` to see what the licences allow, then without it → `wait_for_job` → `download_output`.
`upload_model` and `clean_topology` need the role *Uploading models and clean topology*. `export_model` needs none.

`rig_model` gives a character bones; it needs the role *Bones and animation for characters*. A 409 naming a command means the model isn't downloaded: pass it on to the user.

## Without MCP

Every MCP tool is a thin wrapper over the HTTP API, which any agent can call directly:

- Send `Authorization: Bearer as_...` with every request.
- The full API is described at `http://studio.lan:29995/openapi.json` (human-readable at `/docs`). Many
  agent frameworks can turn an OpenAPI description into tools directly.
- To change an existing picture: `edit_image` over MCP, or `POST /api/edit` as a form with `prompt` and `files`.
- The flow: `GET /api/state` (the models you may use) → `POST /api/t2i` (returns the job, with its `id`)
  → `GET /api/jobs/{id}/wait?timeout=300` (returns when it finishes; call again until the status is
  `done`, `failed` or `cancelled`) → `GET /file?path=<an output path>`.

```bash
KEY=as_...; S=http://studio.lan:29995
JOB=$(curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"prompt":"a wooden treasure chest, game asset, plain white background","models":["klein"]}' \
  $S/api/t2i | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl -s -H "Authorization: Bearer $KEY" "$S/api/jobs/$JOB/wait?timeout=300" | python3 -m json.tool
```

The other endpoints are listed in [ACCOUNTS.md](ACCOUNTS.md#api).

## Troubleshooting

| Symptom | Cause |
|---|---|
| `401: API key not valid, or API access is off` | wrong key, the key was replaced, or API access is unticked for that user |
| `401: send your API key` from `/mcp` | the client isn't sending the `Authorization` header: check the config's header field |
| The client wants to "authenticate" / opens a browser | it tried OAuth because no header was sent; add the header (or use the local server) |
| `404` on `/mcp` | a studio built before the MCP endpoint: rebuild the image; the log says `MCP endpoint on at /mcp` at start |
| `403: not allowed for <user>: t2i.qwen` | the user's roles don't include that model: Settings → Users |
| `can't reach Asset Studio at …` | wrong address, a firewall on the studio computer, or `localhost` from another computer |
| The tools don't appear (local server) | a relative path or `~` in the config, the wrong Python, or the client wasn't restarted; run the command from the config by hand: it should sit waiting with no error |
| `error: externally-managed-environment` | system pip: use the venv from step 2 |
| `ModuleNotFoundError: mcp` | the config's command isn't the venv's Python |
