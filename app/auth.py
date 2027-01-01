"""Accounts for Asset Studio: users with roles, browser sessions, LAN auto-login and per-user API keys.

Stored in DATA/auth.json (asset-studio/system/auth.json), never in config.json. Passwords are scrypt
hashes; session tokens and API keys are kept only as SHA-256 hashes, so the file alone can't be used
to sign in.

Roles are dotted names; a role grants itself and everything under it, so 'gen.3d' covers every
current and future image, 3D and texture model, and 'admin' covers everything:

    admin                           everything, including roles added later
    users                           user administrator: accounts, auto-login, allow list
    system                          system administrator: config.json, fan, folder texturing
    queue                           queue manager: reorder, put first, cancel/retry/delete anyone's jobs
    gen                             every generator
      gen.3d                        images, 3D models, textures and materials
        gen.3d.t2i[.<profile>]      text -> image
        gen.3d.i2m[.<profile>]      image -> 3D
        gen.3d.m2t[.<profile>]      texturing
        gen.3d.material             tiling materials (from a prompt: also needs the image model it uses)
        gen.3d.rig                  bones and animation for characters
        gen.3d.mesh                 upload models, clean topology
        gen.3d.rip                  asset ripping boards (Clean up also needs the image model it uses)
      gen.audio[.<profile>]         audio

Recovery (run on the host):  docker compose -f compose.<gpu>.yaml exec studio python3 /opt/asset-studio/app/auth.py reset studio
                               without a container:  start.bat --reset-password studio   or   ./start.sh --reset-password studio
"""
import contextvars, fnmatch, hashlib, hmac, ipaddress, json, os, re, secrets, sys, threading, time

DATA = os.environ.get("DATA", "/data")
PATH = os.path.join(DATA, "auth.json")
SESSION_DAYS = 30
COOKIE = "as_session"
NOAUTO = "as_noauto"           # set by "Sign out": this browser isn't auto-logged-in again until it signs in
KEY_PREFIX = "as_"
DEFAULT_ALLOW = "127.0.0.1, ::1, 10.*, 172.16.0.0/12, 192.168.*"   # this computer and private (home) networks
USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")

INTERNAL = secrets.token_hex(32)    # per process: marks the built-in MCP server's in-process API calls
lock = threading.RLock()
current = contextvars.ContextVar("as_user", default=None)   # the signed-in user's name for this request
request_info = contextvars.ContextVar("as_req", default={})   # {"ip", "how", "host"} for this request

ROLE_INFO = {
    "admin": "Admin: everything, including roles added later",
    "users": "User administrator: accounts, auto-login and allow list",
    "system": "System administrator: model settings (config.json), fan, folder texturing",
    "queue": "Queue manager: pause the queue, reorder, put first, cancel, retry and delete anyone's jobs and files",
}

def _now(): return int(time.time())

# ---------------------------------------------------------------- store
_store = None

def _default():
    return {"users": {"studio": {"roles": ["admin"], "password": "", "disabled": False,
                                 "api": {"enabled": False, "key": "", "hint": ""}, "created": _now()}},
            "auto_login": {"enabled": True, "user": "studio", "allow": DEFAULT_ALLOW, "hosts": ""},
            "trusted_proxies": "",
            "sessions": {}}

def store():
    global _store
    with lock:
        if _store is None:
            if os.path.exists(PATH):
                _store = json.load(open(PATH))
                for k, v in _default().items(): _store.setdefault(k, v)
            else:
                _store = _default(); save()
        return _store

def save():
    with lock:
        tmp = PATH + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f: json.dump(_store, f, indent=1)
        os.replace(tmp, PATH)

# ---------------------------------------------------------------- secrets
def hash_password(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"

def check_password(pw, stored):
    if not stored or not pw: return False
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
        return hmac.compare_digest(got.hex(), h)
    except Exception:
        return False

def sha(s): return hashlib.sha256(s.encode()).hexdigest()

# ---------------------------------------------------------------- roles
def roles_of(name):
    u = store()["users"].get(name or "")
    return [] if not u or u.get("disabled") else u.get("roles", [])

def has(name, perm):
    """True if user `name` holds `perm` or a role above it ('gen.3d' covers 'gen.3d.t2i.klein')."""
    for r in roles_of(name):
        if r == "admin" or r == perm or perm.startswith(r + "."): return True
    return False

def can(perm): return has(current.get(), perm)

def role_tree(cfg):
    """The roles to show as tick boxes, built from the profiles in config.json right now."""
    def prof(sec):
        try: return list(cfg[sec]["profiles"])
        except Exception: return []
    def leaves(prefix, names): return [{"id": f"{prefix}.{n}", "label": n} for n in names]
    return [{"id": k, "label": v} for k, v in ROLE_INFO.items()] + [
        {"id": "gen", "label": "Generation: every model, now and future", "children": [
            {"id": "gen.3d", "label": "3D models: images, 3D, textures and materials, now and future", "children": [
                {"id": "gen.3d.t2i", "label": "Text → image (all)", "children": leaves("gen.3d.t2i", prof("t2i"))},
                {"id": "gen.3d.i2m", "label": "Image → 3D (all)", "children": leaves("gen.3d.i2m", prof("i2m"))},
                {"id": "gen.3d.m2t", "label": "Texturing (all)", "children": leaves("gen.3d.m2t", prof("m2t"))},
                {"id": "gen.3d.material", "label": "Materials (from a prompt it also needs the image model it uses)"},
                {"id": "gen.3d.rig", "label": "Bones and animation for characters"},
                {"id": "gen.3d.mesh", "label": "Uploading models and clean topology"},
                {"id": "gen.3d.rip", "label": "Asset ripping (Clean up also needs the image model it uses)"}]},
            {"id": "gen.audio", "label": "Audio (all)", "children": leaves("gen.audio", prof("audio"))}]}]

# ---------------------------------------------------------------- addresses
def _ip(s):
    try:
        a = ipaddress.ip_address(s.split("%")[0])
        return a.ipv4_mapped if getattr(a, "ipv4_mapped", None) else a
    except ValueError:
        return None

def address_matches(addr, spec):
    """spec: comma-separated entries, each one of
         192.168.1.20         one address (IPv4 or IPv6)
         192.168.1.0/24       a network (CIDR)
         192.168.1.*  10.*    a wildcard (* and ? on the dotted form)
         192.168.1.10-40      a range (or 192.168.1.10-192.168.1.40)
         *                    anywhere"""
    a = _ip(addr or "")
    if a is None: return False
    for e in (x.strip() for x in (spec or "").replace(";", ",").replace("\n", ",").split(",")):
        if not e: continue
        try:
            if e == "*": return True
            if "/" in e:
                if a in ipaddress.ip_network(e, strict=False): return True
            elif "*" in e or "?" in e:
                if fnmatch.fnmatchcase(str(a), e): return True
            elif "-" in e:
                lo, hi = (x.strip() for x in e.split("-", 1))
                if "." in lo and "." not in hi:           # 192.168.1.10-40
                    hi = lo.rsplit(".", 1)[0] + "." + hi
                lo_a, hi_a = _ip(lo), _ip(hi)
                if lo_a and hi_a and lo_a.version == a.version and lo_a <= a <= hi_a: return True
            elif _ip(e) == a:
                return True
        except ValueError:
            continue
    return False

def check_spec(spec):
    """Entries in an allow list that can't be understood; an empty list means it's fine."""
    bad = []
    for e in (x.strip() for x in (spec or "").replace(";", ",").replace("\n", ",").split(",")):
        if not e or e == "*" or "*" in e or "?" in e: continue
        try:
            if "/" in e: ipaddress.ip_network(e, strict=False)
            elif "-" in e:
                lo, hi = (x.strip() for x in e.split("-", 1))
                if "." in lo and "." not in hi: hi = lo.rsplit(".", 1)[0] + "." + hi
                ipaddress.ip_address(lo); ipaddress.ip_address(hi)
            else: ipaddress.ip_address(e)
        except ValueError:
            bad.append(e)
    return bad

def client_ip(peer, headers):
    """The caller's address. X-Forwarded-For is only believed from a listed reverse proxy."""
    if peer and address_matches(peer, store().get("trusted_proxies", "")):
        fwd = [x.strip() for x in headers.get("x-forwarded-for", "").split(",") if x.strip()]
        for hop in reversed(fwd):                       # the last hop not itself a trusted proxy
            if not address_matches(hop, store()["trusted_proxies"]): return hop
    return peer or ""

LAN_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".localhost")

def lan_host(host):
    """Auto-login only answers to addresses and LAN names, so a web page on another site can't reach it
    through DNS rebinding. Extra names (e.g. studio.example.com behind your own DNS) go in auto_login.hosts."""
    h = (host or "").strip().lower()
    h = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    if not h: return False
    if _ip(h) or h == "localhost" or "." not in h or h.endswith(LAN_SUFFIXES): return True
    extra = [x.strip().lower() for x in store()["auto_login"].get("hosts", "").split(",") if x.strip()]
    return any(fnmatch.fnmatchcase(h, x) for x in extra)

def auto_user(ip, host):
    """The auto-login user for this caller, or None."""
    al = store()["auto_login"]
    if not al.get("enabled") or not address_matches(ip, al.get("allow", "")) or not lan_host(host): return None
    u = store()["users"].get(al.get("user") or "")
    return al["user"] if u and not u.get("disabled") else None

# ---------------------------------------------------------------- sessions and keys
def new_session(name, ip):
    tok = secrets.token_urlsafe(32)
    with lock:
        s = store()["sessions"]
        now = _now()
        for k in [k for k, v in s.items() if v["expires"] < now]: del s[k]
        s[sha(tok)] = {"user": name, "created": now, "expires": now + SESSION_DAYS * 86400, "ip": ip}
        save()
    return tok

def session_user(tok):
    if not tok: return None
    with lock:
        s = store()["sessions"].get(sha(tok))
        if not s or s["expires"] < _now(): return None
        u = store()["users"].get(s["user"])
        if not u or u.get("disabled"): return None
        if s["expires"] - _now() < (SESSION_DAYS - 1) * 86400:     # sliding: renew at most once a day
            s["expires"] = _now() + SESSION_DAYS * 86400; save()
        return s["user"]

def end_session(tok):
    with lock:
        if store()["sessions"].pop(sha(tok or ""), None): save()

def end_sessions(name, keep=None):
    with lock:
        s = store()["sessions"]
        for k in [k for k, v in s.items() if v["user"] == name and k != (sha(keep) if keep else None)]: del s[k]
        save()

def key_user(key):
    """The user an API key belongs to, if their API access is on."""
    if not key: return None
    h = sha(key)
    for name, u in store()["users"].items():
        api = u.get("api", {})
        if api.get("key") and hmac.compare_digest(api["key"], h):
            return name if api.get("enabled") and not u.get("disabled") else None
    return None

def keyless_user(name, ip, host):
    """API calls with only a user name (X-User header): allowed for users whose API access is on with no key
    set, and only from addresses on the auto-login allow list."""
    u = store()["users"].get(name or "")
    if not u or u.get("disabled"): return None
    api = u.get("api", {})
    if not api.get("enabled") or api.get("key"): return None
    al = store()["auto_login"]
    return name if address_matches(ip, al.get("allow", "")) else None

def new_key(name):
    k = KEY_PREFIX + secrets.token_urlsafe(30)
    with lock:
        u = store()["users"][name]
        u.setdefault("api", {}).update(key=sha(k), hint=k[:7] + "…" + k[-4:], created=_now())
        save()
    return k

# ---------------------------------------------------------------- login throttling
_fails = {}

def throttled(ip):
    n, t = _fails.get(ip, (0, 0))
    return n >= 5 and time.time() - t < min(300, 15 * 2 ** (n - 5))

def failed(ip):
    n, _ = _fails.get(ip, (0, 0)); _fails[ip] = (n + 1, time.time())

def succeeded(ip): _fails.pop(ip, None)

def login(name, pw, ip):
    u = store()["users"].get(name or "")
    if u and not u.get("disabled") and check_password(pw, u.get("password", "")):
        succeeded(ip); return True
    if not u: check_password(pw, "scrypt$16384$8$1$00$00")   # about the same time whether or not the user exists
    failed(ip); return False

# ---------------------------------------------------------------- admin edits
def public_user(name, u):
    api = u.get("api", {})
    return {"name": name, "roles": u.get("roles", []), "disabled": bool(u.get("disabled")),
            "has_password": bool(u.get("password")), "api_enabled": bool(api.get("enabled")),
            "has_key": bool(api.get("key")), "key_hint": api.get("hint", "")}

def lockout_check(users):
    """Refuse a change that would leave nobody able to manage accounts."""
    admins = [n for n, u in users.items() if not u.get("disabled") and
              any(r in ("admin", "users") for r in u.get("roles", []))]
    if not admins: raise ValueError("at least one enabled user must keep Admin or User administrator")

def password_manager():
    """Is there someone who can sign in with a password and manage accounts?"""
    return any(u.get("password") and not u.get("disabled") and any(r in ("admin", "users") for r in u.get("roles", [])) for u in store()["users"].values())

def main(argv):
    if len(argv) >= 3 and argv[1] == "reset":
        import getpass
        name = argv[2]
        s = store()
        pw = getpass.getpass(f"New password for {name} (blank = no password): ")
        u = s["users"].setdefault(name, {"roles": [], "api": {"enabled": False, "key": "", "hint": ""}, "created": _now()})
        u.update(password=hash_password(pw) if pw else "", disabled=False)
        if "admin" not in u["roles"]: u["roles"].append("admin")
        end_sessions(name); save()
        print(f"{name}: password {'set' if pw else 'cleared'}, enabled, Admin. Signed out everywhere.")
    else:
        print("usage: python3 auth.py reset <user>     set a password, enable the user and give it Admin")

if __name__ == "__main__":
    main(sys.argv)
