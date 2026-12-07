#!/usr/bin/env python3
"""Korrektur: read, edit and comment on LaTeX papers in the browser.

usage: python3 korrektur.py [paper.tex ...] [--port 8765] [--lan] [--no-open]
       python3 korrektur.py service install|uninstall|status|restart|log
       python3 korrektur.py service set [--lan on|off] [--keep-awake on|off] [--root DIR] [--new-key]

One local server serves every paper: the home page lists recent files and
lets you browse for others. Edits and comments stay in the page until you
click "Save to .tex"; then they are written into the .tex as \\added /
\\deleted / \\replaced / \\highlight / \\comment marks (the commands of the
LaTeX `changes` package). A paper's page rebuilds whenever its .tex changes.

--lan also serves the pages to other devices on your network (iPhone, iPad,
another computer). They need the link with the access key, printed at start;
files and computing stay on this computer.

`service install` runs the server in the background (a launchd agent that
starts at login), so other devices can use Korrektur without the app being open.
Its settings live in ~/Library/Application Support/Korrektur/settings.json.
"""
import argparse
import hashlib
import html
import http.cookies
import json
import os
import pathlib
import plistlib
import shutil
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402
import marks as M  # noqa: E402

HOME = pathlib.Path.home()
ROOT = HOME  # papers can be opened and browsed only inside this folder (--root)
SUPPORT = HOME / "Library" / "Application Support" / "Korrektur"
CACHE = pathlib.Path(os.environ.get("XDG_CACHE_HOME", HOME / "Library" / "Caches")) / "Korrektur"
VERBOSE = bool(os.environ.get("KORREKTUR_VERBOSE"))


def _take_over_old_name():
    """Korrektur used to be called TEdit: move its settings (author, recent papers, access key,
    sharing) and its cache (with the .tex backups) to the new folders, once."""
    for new, old in ((SUPPORT, SUPPORT.parent / "tedit"), (CACHE, CACHE.parent / "tedit")):
        try:
            if old.is_dir() and not new.exists():
                os.rename(old, new)
        except OSError:
            pass


_take_over_old_name()
SERVICE = False      # running as the background service (launchd)
KEEP_AWAKE = False   # caffeinate is keeping this Mac awake while on power
LABEL = "local.korrektur.server"
OLD_LABEL = "local.tedit.server"   # the background server under the app's earlier name
AGENT = HOME / "Library" / "LaunchAgents" / (LABEL + ".plist")
LOGFILE = HOME / "Library" / "Logs" / "Korrektur.log"
DEFAULTS = {"lan": False, "root": "~", "port": 8765, "keepAwake": True}


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- settings files
def read_json(name, default):
    try:
        return json.loads((SUPPORT / name).read_text())
    except (OSError, ValueError):
        return default


def write_json(name, v):
    SUPPORT.mkdir(parents=True, exist_ok=True)
    tmp = SUPPORT / (name + ".tmp")
    tmp.write_text(json.dumps(v, indent=1))
    os.replace(tmp, SUPPORT / name)


def settings():
    """Shared by the background service and the Mac app (settings.json)."""
    s = dict(DEFAULTS)
    v = read_json("settings.json", {})
    if isinstance(v, dict):
        s.update({k: v[k] for k in DEFAULTS if k in v})
    return s


def get_author():
    return read_json("author.json", {"id": "", "name": ""})


def set_author(a):
    write_json("author.json", {"id": str(a.get("id", ""))[:20], "name": str(a.get("name", ""))[:80]})
    return get_author()


def access_key(new=False):
    """The secret other devices need. Kept in a file readable only by you."""
    f = SUPPORT / "access-key"
    if not new:
        try:
            k = f.read_text().strip()
            if len(k) >= 16:
                return k
        except OSError:
            pass
    SUPPORT.mkdir(parents=True, exist_ok=True)
    k = secrets.token_urlsafe(18)
    f.write_text(k)
    os.chmod(f, 0o600)
    return k


def recent():
    return [p for p in read_json("recent.json", []) if isinstance(p, str)]


def add_recent(path):
    r = [str(path)] + [p for p in recent() if p != str(path)]
    write_json("recent.json", r[:30])


def recent_folders():
    return [p for p in read_json("recent-folders.json", []) if isinstance(p, str)]


def add_recent_folder(d):
    r = [str(d)] + [p for p in recent_folders() if p != str(d)]
    write_json("recent-folders.json", r[:15])


def allowed_dir(d):
    """A folder inside ROOT (or ROOT itself), resolved, or None."""
    try:
        p = pathlib.Path(d).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if not p.is_dir() or (p != ROOT and ROOT not in p.parents):
        return None
    return p


SKIP_DIRS = {"Library", "Applications", "node_modules", "__pycache__", "Pictures", "Music", "Movies"}


def list_dir(d):
    """Folders and .tex files in d, for the explorer."""
    items = []
    try:
        entries = sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except OSError:
        entries = []
    for x in entries:
        if x.name.startswith(".") or x.name in SKIP_DIRS:
            continue
        try:
            if x.is_dir():
                items.append({"name": x.name, "path": str(x), "type": "dir"})
            elif x.suffix.lower() == ".tex":
                items.append({"name": x.name, "path": str(x), "type": "tex", "open": doc_id(x) in docs})
        except OSError:
            continue
    return {"dir": str(d), "items": items}


def doc_id(path):
    return hashlib.sha1(str(path).encode()).hexdigest()[:10]


# ---------------------------------------------------------------- one paper
class Doc:
    def __init__(self, tex):
        self.tex = tex
        self.id = doc_id(tex)
        self.out = CACHE / ("%s-%s" % (tex.stem, hashlib.sha1(str(tex).encode()).hexdigest()[:8]))
        self.lock = threading.RLock()
        self.state = {"built": 0, "warnings": [], "error": None}
        self.started = False
        self.seen_mtime = None   # mtime of the .tex the last build used; the watcher skips it

    def ensure(self):
        with self.lock:
            if self.started:
                return
            self.started = True
            self.rebuild()
            threading.Thread(target=self.watch, daemon=True).start()

    def rebuild(self):
        with self.lock:
            try:
                self.seen_mtime = self.tex.stat().st_mtime
                info = B.build(self.tex, self.out)
                self.state.update(built=info["built"], warnings=info["warnings"], error=None)
                for w in info["warnings"]:
                    log("  warning (%s): %s" % (self.tex.name, w))
                log("built %s (%d marks)" % (self.tex.name, info["marks"]))
            except Exception as e:
                try:
                    m = int(self.tex.stat().st_mtime * 1000)
                except OSError:
                    m = 0
                self.state.update(built=m, error=str(e))
                log("build failed (%s): %s" % (self.tex.name, e))
                traceback.print_exc()

    def watch(self):
        while True:
            time.sleep(0.7)
            try:
                m = self.tex.stat().st_mtime
            except OSError:
                continue
            if m != self.seen_mtime:   # changed outside Korrektur (a save from Korrektur rebuilds itself)
                time.sleep(0.2)  # let the editor finish writing
                with self.lock:
                    if self.tex.stat().st_mtime != self.seen_mtime:
                        self.rebuild()

    def save(self, req):
        author = (req.get("author") or "").strip()
        name = (req.get("name") or "").strip()
        with self.lock:
            cur = self.tex.read_text()
            reps, ok, failed, shim = [], [], [], False
            marks_now = None
            for it in req.get("items", []):
                try:
                    kind = it["kind"]
                    if kind in ("resolve", "markedit"):
                        if marks_now is None:
                            marks_now = M.find_marks(cur)
                        k, want = it["k"], it["text"]
                        mk = marks_now[k] if k < len(marks_now) and M.mark_text(cur, marks_now[k]) == want else None
                        if mk is None:
                            same = [x for x in marks_now if M.mark_text(cur, x) == want]
                            if len(same) != 1:
                                raise M.PlaceError("this change is no longer in the .tex")
                            mk = same[0]
                        if kind == "resolve":
                            r = [(mk["start"], mk["end"], M.resolution(cur, mk, it["action"]))]
                        else:
                            if it.get("accept"):
                                if not M.balanced(it["new"]):
                                    raise M.PlaceError("the new text has unbalanced braces")
                                r = [(mk["start"], mk["end"], it["new"])]
                            else:
                                r = [M.mark_edit(cur, mk, it["new"])]
                    else:
                        off = block_offset(cur, it)
                        if kind == "text":
                            track = bool(it.get("track", True))
                            r = M.text_edit(it["src"], it["before"], it["after"], author, track)
                            shim = shim or track
                        elif kind == "comment":
                            r = M.comment_edit(it["src"], it["tokens"], it.get("range"), it["text"], author)
                            shim = True
                        elif kind == "math":
                            r = [M.math_edit(it["src"], it["toks"], it["k"], it["new"])]
                        elif kind == "source":
                            new = it["new"]
                            if M.find_marks(new, start=0):
                                shim = True
                            r = [(0, len(it["src"]), new)]
                        else:
                            raise M.PlaceError("unknown item " + kind)
                        r = [(a + off, b + off, t) for a, b, t in r]
                    taken = [(a, b) for a, b, _ in reps]
                    if any(M.overlaps(x, taken) for x in r):
                        raise M.PlaceError("overlaps another change in this save; save it on its own")
                    reps += r
                    ok.append(it["id"])
                except M.PlaceError as e:
                    failed.append({"id": it.get("id"), "reason": str(e)})
                except Exception as e:  # a bug, not the user's fault: report it, keep the item
                    traceback.print_exc()
                    failed.append({"id": it.get("id"), "reason": "internal error: %s" % e})
            if not ok:
                return {"ok": [], "failed": failed, "built": self.state["built"]}
            new = M.apply_replacements(cur, reps)
            if shim:
                new = M.ensure_shim(new, author or None, name or None)
            bk = self.out / "backups"
            bk.mkdir(parents=True, exist_ok=True)
            (bk / time.strftime("%Y%m%d-%H%M%S.tex")).write_text(cur)
            for old in sorted(bk.glob("*.tex"))[:-30]:
                old.unlink()
            tmp = self.tex.with_name("." + self.tex.name + ".korrektur-tmp")
            tmp.write_text(new)
            os.replace(tmp, self.tex)
            self.rebuild()
            return {"ok": ok, "failed": failed, "built": self.state["built"]}


def block_offset(cur, item):
    """Offset of the block's build-time source in the current file."""
    src = item["src"]
    lines = cur.split("\n")
    a, b = item["line"] - 1, item["end"]
    col, cut = item.get("col") or 0, item.get("cut")   # a block can start or end mid-line (run-in headings)
    if "\n".join(lines[a:b])[col:cut] == src:
        return sum(len(x) + 1 for x in lines[:a]) + col
    n = cur.count(src)
    if n == 1:
        return cur.index(src)
    raise M.PlaceError("this paragraph changed in the .tex since the page was built; reload and redo the edit")


def check(req):
    """Which blocks' words cannot be found in their source (those are edited as LaTeX only)."""
    bad = []
    for b in req.get("blocks", []):
        try:
            if M.locate(b["src"], b["toks"]) is None:
                bad.append(b["id"])
        except Exception:
            bad.append(b["id"])
    return {"bad": bad}


# ---------------------------------------------------------------- the registry of papers
docs, docs_lock = {}, threading.Lock()


def allowed_tex(p):
    """Only .tex files inside ROOT (your home folder) can be opened."""
    try:
        p = pathlib.Path(p).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if p.suffix.lower() != ".tex" or not p.is_file():
        return None
    if ROOT not in p.parents:
        return None
    return p


def open_doc(path):
    p = allowed_tex(path)
    if p is None:
        return None
    with docs_lock:
        d = docs.get(doc_id(p))
        if d is None:
            d = docs[doc_id(p)] = Doc(p)
    add_recent(p)
    d.ensure()
    return d


def find_doc(i):
    d = docs.get(i)
    if d:
        return d
    for p in recent():  # bookmarks keep working after a restart
        if doc_id(pathlib.Path(p)) == i:
            return open_doc(p)
    return None


# ---------------------------------------------------------------- home page and folder browser
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>%(title)s</title>
<style>
:root{--bg:#fbfaf7;--fg:#1f1d1a;--muted:#7a756c;--rule:#e4e0d8;--accent:#2d5b8a;--hover:#f1eee7;--card:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#1b1a18;--fg:#e7e3db;--muted:#9a948a;--rule:#34312c;--accent:#8db8e8;--hover:#23211e;--card:#211f1c}}
*{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 Inter,-apple-system,system-ui,sans-serif}
main{max-width:46rem;margin:0 auto;padding:1.4rem 1rem 4rem}
h1{font-size:1.35rem;margin:.2rem 0 1rem} h2{font-size:.78rem;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:1.6rem 0 .5rem}
a{color:var(--accent);text-decoration:none} .list{background:var(--card);border:1px solid var(--rule);border-radius:10px;overflow:hidden}
.row{display:flex;gap:.7rem;align-items:center;padding:.7rem .9rem;border-top:1px solid var(--rule);color:var(--fg)}
.row:first-child{border-top:0} .row:hover{background:var(--hover)} .ic{width:1.3rem;text-align:center;flex:none}
.nm{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap} .sub{color:var(--muted);font-size:.82rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tx{min-width:0;flex:1} .crumbs{color:var(--muted);font-size:.9rem;margin-bottom:.6rem;word-break:break-all} .empty{padding:.8rem .9rem;color:var(--muted)}
.dot{display:inline-block;width:.5rem;height:.5rem;border-radius:50%%;background:#1f7a3d;margin-left:.4rem;vertical-align:.1rem}
</style></head><body><main>%(body)s</main></body></html>"""


def row(href, icon, name, sub, live=False):
    return '<a class="row" href="%s"><span class="ic">%s</span><span class="tx"><div class="nm">%s%s</div><div class="sub">%s</div></span></a>' % (
        html.escape(href, True), icon, html.escape(name), '<span class="dot" title="open"></span>' if live else "", html.escape(sub))


def short(p):
    s = str(p)
    return "~" + s[len(str(HOME)):] if s.startswith(str(HOME)) else s


def landing_page(q):
    """The explorer-style start page (home.html with its data filled in)."""
    want = allowed_dir(q.get("folder", [""])[0]) if q.get("folder") else None
    if want:
        add_recent_folder(want)
    folder = want
    if folder is None:
        for p in recent_folders():
            folder = allowed_dir(p)
            if folder:
                break
    if folder is None:
        for p in recent():
            if allowed_tex(p):
                folder = pathlib.Path(p).parent
                break
    folder = folder or ROOT
    rec = []
    for p in recent():
        pp = allowed_tex(p)
        if pp:
            try:
                when = time.strftime("%-d %b %Y", time.localtime(pp.stat().st_mtime))
            except OSError:
                when = ""
            rec.append({"path": str(pp), "name": pp.name, "dir": str(pp.parent), "when": when, "open": doc_id(pp) in docs})
    data = {"folder": str(folder), "parent": str(folder.parent) if folder != ROOT else "",
            "home": str(HOME), "root": str(ROOT), "recent": rec[:12],
            "folders": [p for p in recent_folders() if allowed_dir(p)][:8]}
    page = (HERE / "home.html").read_text()
    return page.replace("/*DATA*/null", json.dumps(data).replace("</", "<\\/"))


def home_page():
    rows = []
    for p in recent():
        pp = pathlib.Path(p)
        if allowed_tex(pp):
            rows.append(row("open?path=" + urllib.parse.quote(p), "📄", pp.name, short(pp.parent), doc_id(pp) in docs))
    folders = []
    seen = set()
    for p in recent():
        d = str(pathlib.Path(p).parent)
        if d not in seen and allowed_tex(p):
            seen.add(d)
            folders.append(row("browse?dir=" + urllib.parse.quote(d), "📁", pathlib.Path(d).name, short(d)))
    folders.append(row("browse?dir=" + urllib.parse.quote(str(ROOT)), "🏠", ROOT.name if ROOT != HOME else "Home", short(ROOT)))
    body = "<h1>Korrektur</h1><h2>Recent papers</h2><div class=list>%s</div><h2>Browse</h2><div class=list>%s</div>" % (
        "".join(rows) or '<div class="empty">No papers yet. Browse to a .tex file below.</div>', "".join(folders[:8]))
    return PAGE % {"title": "Korrektur", "body": body}


def browse_page(d):
    try:
        d = pathlib.Path(d).expanduser().resolve()
    except (OSError, RuntimeError):
        d = ROOT
    if d != ROOT and ROOT not in d.parents:
        d = ROOT
    rows = []
    if d != ROOT:
        rows.append(row("browse?dir=" + urllib.parse.quote(str(d.parent)), "↩︎", "..", short(d.parent)))
    try:
        items = sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except OSError:
        items = []
    skip = {"Library", "Applications", "node_modules", "__pycache__"}
    for x in items:
        if x.name.startswith(".") or x.name in skip:
            continue
        try:
            if x.is_dir():
                rows.append(row("browse?dir=" + urllib.parse.quote(str(x)), "📁", x.name, ""))
            elif x.suffix.lower() == ".tex":
                t = time.strftime("%-d %b %Y, %H:%M", time.localtime(x.stat().st_mtime))
                rows.append(row("open?path=" + urllib.parse.quote(str(x)), "📄", x.name, t, doc_id(x) in docs))
        except OSError:
            continue
    body = '<h1><a href="./">Korrektur</a></h1><div class="crumbs">%s</div><div class=list>%s</div>' % (
        html.escape(short(d)), "".join(rows) or '<div class="empty">No folders or .tex files here.</div>')
    return PAGE % {"title": d.name or "Browse", "body": body}


# ---------------------------------------------------------------- HTTP
def share_info(port):
    """What a page needs to show the link for other devices (only when sharing is on)."""
    if not Handler.key:
        return {"lan": False}
    return {"lan": True, "hosts": lan_addresses(), "port": port, "key": Handler.key}


def hub_info(port):
    """For the Mac app (local only): how this server runs."""
    return {"korrektur": 1, "service": SERVICE, "pid": os.getpid(), "port": port, "root": str(ROOT),
            "lan": bool(Handler.key), "keepAwake": KEEP_AWAKE,
            "links": ["http://%s:%d/?k=%s" % (h, port, Handler.key) for h in lan_addresses()] if Handler.key else []}


# iPhone/iPad "Add to Home Screen": a name, an icon, full screen
ICONS = {"/apple-touch-icon.png": "apple-touch-icon.png", "/apple-touch-icon-precomposed.png": "apple-touch-icon.png",
         "/icon-192.png": "icon-192.png", "/icon-512.png": "icon-512.png", "/favicon.ico": "icon-192.png"}


def head_tags(key):
    """Put into every page's <head>. The manifest link carries the key so the
    home-screen app (which has its own cookies on iOS) can sign itself in."""
    m = "/manifest.webmanifest" + ("?k=" + key if key else "")
    return ('<link rel="manifest" href="%s"><link rel="apple-touch-icon" href="/apple-touch-icon.png">'
            '<link rel="icon" type="image/png" href="/icon-192.png">'
            '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
            '<meta name="apple-mobile-web-app-title" content="Korrektur"><meta name="apple-mobile-web-app-status-bar-style" content="default">'
            '<meta name="theme-color" content="#fbfaf7" media="(prefers-color-scheme: light)">'
            '<meta name="theme-color" content="#1b1a18" media="(prefers-color-scheme: dark)">' % html.escape(m, True))


def manifest(key):
    start = "/?k=" + key if key else "/"
    return {"name": "Korrektur", "short_name": "Korrektur", "start_url": start, "scope": "/", "id": "/",
            "display": "standalone", "background_color": "#fbfaf7", "theme_color": "#fbfaf7",
            "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
                      {"src": "/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}]}


def with_head(page, key):
    if isinstance(page, bytes):
        return page.replace(b"</head>", head_tags(key).encode() + b"</head>", 1)
    return page.replace("</head>", head_tags(key) + "</head>", 1)


def is_local(addr):
    return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


class Handler(BaseHTTPRequestHandler):
    server_version = "korrektur"
    key = None  # set when sharing on the network

    def log_message(self, fmt, *a):
        if VERBOSE:
            with open(CACHE / "requests.log", "a") as f:
                f.write("%s %s %s\n" % (time.strftime("%H:%M:%S"), self.client_address[0], fmt % a))

    def send(self, code, body, ctype="application/json", headers=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, loc, headers=()):
        self.send_response(303)
        self.send_header("Location", loc)
        self.send_header("Content-Length", "0")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()

    # -- access: this computer always; other devices need the key once, then a cookie
    def allowed(self, q):
        if is_local(self.client_address[0]):
            return True
        if not Handler.key:
            return False
        c = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        for name in ("korrektur_k", "tedit_k"):   # tedit_k: set under the app's earlier name
            if name in c and secrets.compare_digest(c[name].value, Handler.key):
                return True
        return False

    def gate(self, path, q):
        if self.allowed(q):
            return True
        k = q.get("k", [""])[0]
        if Handler.key and k and secrets.compare_digest(k, Handler.key) and self.command == "GET":
            rest = {a: b for a, b in q.items() if a != "k"}
            loc = path + ("?" + urllib.parse.urlencode(rest, doseq=True) if rest else "")
            self.redirect(loc, [("Set-Cookie", "korrektur_k=%s; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax" % Handler.key)])
            return False
        msg = ("Open the link shown in Korrektur on the Mac (File › Show Link for Other Devices), or scan its QR code."
               if Handler.key else "This Korrektur is not shared on the network.")
        self.send(401, PAGE % {"title": "Korrektur", "body": "<h1>Korrektur</h1><p>%s</p>" % msg}, "text/html; charset=utf-8")
        return False

    def same_origin(self):
        o = self.headers.get("Origin")
        return o is None or o == "http://" + (self.headers.get("Host") or "")

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        path, q = u.path, urllib.parse.parse_qs(u.query)
        # icons and the manifest need no key (the manifest names the key only for a device that has it)
        if path in ICONS:
            f = HERE / "icons" / ICONS[path]
            if f.is_file():
                return self.send(200, f.read_bytes(), "image/png")
            return self.send(404, {"error": "not found"})
        if path == "/manifest.webmanifest":
            k = q.get("k", [""])[0]
            ok = self.allowed(q) or (Handler.key and k and secrets.compare_digest(k, Handler.key))
            return self.send(200, manifest(Handler.key if ok and not is_local(self.client_address[0]) else None),
                             "application/manifest+json")
        if path == "/api/hub":
            if not is_local(self.client_address[0]):
                return self.send(404, {"error": "not found"})
            return self.send(200, hub_info(self.server.server_port))
        if not self.gate(path, q):
            return
        key = None if is_local(self.client_address[0]) else Handler.key
        if path == "/":
            return self.send(200, with_head(landing_page(q), key), "text/html; charset=utf-8")
        if path == "/browse":   # old links
            return self.redirect("./?folder=" + urllib.parse.quote(q.get("dir", [str(ROOT)])[0]))
        if path == "/api/list":
            d = allowed_dir(q.get("dir", [str(ROOT)])[0])
            if not d:
                return self.send(404, {"error": "not allowed"})
            return self.send(200, list_dir(d))
        if path == "/open":
            d = open_doc(q.get("path", [""])[0])
            if not d:
                return self.send(404, PAGE % {"title": "Korrektur", "body": "<h1>Not found</h1><p>Only .tex files inside the shared folder can be opened.</p><p><a href='./'>Back</a></p>"}, "text/html; charset=utf-8")
            extra = "?app=1" if q.get("app") else ""
            return self.redirect("d/%s/%s" % (d.id, extra))
        if path in ("/api/author",):
            return self.send(200, get_author())
        if path.startswith("/d/"):
            parts = path.split("/")  # ['', 'd', id, ...]
            d = find_doc(parts[2]) if len(parts) > 2 else None
            if not d:
                return self.send(404, PAGE % {"title": "Korrektur", "body": "<h1>Not found</h1><p><a href='/'>All papers</a></p>"}, "text/html; charset=utf-8")
            sub = "/".join(parts[3:])
            if len(parts) == 3:
                return self.redirect("%s/%s" % (d.id, "?" + u.query if u.query else ""))
            if sub in ("", "index.html"):
                if d.state["error"]:
                    return self.send(500, "<pre>Build failed:\n%s</pre>" % html.escape(d.state["error"]), "text/html; charset=utf-8")
                return self.send(200, with_head((d.out / "index.html").read_bytes(), key), "text/html; charset=utf-8")
            if sub == "api/state":
                return self.send(200, d.state)
            if sub == "api/author":
                return self.send(200, get_author())
            if sub == "api/share":
                return self.send(200, share_info(self.server.server_port))
            if sub.startswith("figs/"):
                f = d.out / "figs" / pathlib.PurePosixPath(sub[5:]).name
                if f.is_file():
                    ct = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(f.suffix, "application/octet-stream")
                    return self.send(200, f.read_bytes(), ct)
        self.send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        path, q = u.path, urllib.parse.parse_qs(u.query)
        if not self.allowed(q):
            return self.send(401, {"error": "not allowed"})
        if not self.same_origin():
            return self.send(403, {"error": "bad origin"})
        n = int(self.headers.get("Content-Length", 0))
        if n > 20_000_000:
            return self.send(413, {"error": "too large"})
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad json"})
        if path == "/api/author" or (path.startswith("/d/") and path.endswith("/api/author")):
            return self.send(200, set_author(req))
        if path.startswith("/d/"):
            parts = path.split("/")
            d = find_doc(parts[2]) if len(parts) > 2 else None
            sub = "/".join(parts[3:])
            if d and sub == "api/check":
                return self.send(200, check(req))
            if d and sub == "api/mathsrc":
                try:
                    s, e, pre, body, suf = M.math_source(req["src"], req["toks"], int(req["k"]))
                    return self.send(200, {"pre": pre, "body": body.strip(), "suf": suf})
                except (M.PlaceError, KeyError, ValueError) as ex:
                    return self.send(200, {"error": str(ex)})
            if d and sub == "api/save":
                return self.send(200, d.save(req))
        self.send(404, {"error": "not found"})


# ---------------------------------------------------------------- addresses for other devices
def lan_addresses():
    out = []
    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2).stdout.strip()
        if name:
            out.append(name + ".local")
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # no packet is sent; this only picks the outgoing interface
        out.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return out


def keep_awake():
    """While sharing: stop this Mac from sleeping, but only on power (caffeinate -s);
    the display can still turn off. Ends with this process."""
    global KEEP_AWAKE
    try:
        subprocess.Popen(["/usr/bin/caffeinate", "-s", "-w", str(os.getpid())],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        KEEP_AWAKE = True
    except OSError as e:
        log("cannot keep awake: %s" % e)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "service":
        return service(sys.argv[2:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tex", nargs="*", help="papers to open now")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--lan", action="store_true", help="also serve to other devices on the network (needs the access key)")
    ap.add_argument("--new-key", action="store_true", help="make a new access key; old links stop working")
    ap.add_argument("--root", default=str(HOME), help="only papers inside this folder can be opened (default: your home folder)")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--watch-stdin", action="store_true", help="exit when stdin closes (used by the Mac app)")
    ap.add_argument("--use-settings", action="store_true", help="take sharing, folder and keep-awake from settings.json (used by the Mac app)")
    ap.add_argument("--service", action="store_true", help="run as the background service (see: korrektur.py service install)")
    a = ap.parse_args()
    global ROOT, SERVICE
    SERVICE = a.service
    awake = False
    if a.service or a.use_settings:
        st = settings()
        a.lan, a.root, awake = bool(st["lan"]), st["root"] or "~", bool(st["keepAwake"])
        if a.service:
            a.port, a.no_open = int(st["port"]), True
    ROOT = pathlib.Path(a.root).expanduser().resolve()
    if not ROOT.is_dir():
        log("folder %s not found, using your home folder" % ROOT)
        ROOT = HOME
    if a.watch_stdin:
        def wait_eof():
            try:
                while sys.stdin.read(1):
                    pass
            finally:
                os._exit(0)
        threading.Thread(target=wait_eof, daemon=True).start()
    if a.lan:
        Handler.key = access_key(new=a.new_key)
    host = "0.0.0.0" if a.lan else "127.0.0.1"
    # the service keeps one fixed address (the phone's home-screen icon points to it)
    for port in ([a.port] if a.service else range(a.port, a.port + 20)):
        try:
            srv = ThreadingHTTPServer((host, port), Handler)
            break
        except OSError:
            continue
    else:
        if a.service:
            log("%s port %d is in use (is Korrektur.app running its own server?); retrying" % (time.strftime("%c"), a.port))
            time.sleep(5)
        sys.exit("no free port")
    srv.daemon_threads = True
    if a.lan and awake:
        keep_awake()
    base = "http://127.0.0.1:%d/" % port
    if a.service:
        log("%s Korrektur service started, pid %d, %s, folder %s%s" % (
            time.strftime("%c"), os.getpid(), "shared on the network" if a.lan else "this Mac only", ROOT,
            ", keeping the Mac awake on power" if KEEP_AWAKE else ""))
    log("KORREKTUR_URL " + base)
    if a.lan:
        for h in lan_addresses():
            log("KORREKTUR_LAN http://%s:%d/?k=%s" % (h, port, Handler.key))
    first = None
    for t in a.tex:
        d = open_doc(t)
        if d is None:
            log("cannot open %s (only .tex files inside %s)" % (t, ROOT))
            continue
        log("KORREKTUR_DOC %s %s" % (d.id, d.tex))
        first = first or d
    if not a.service:
        log("korrektur: %s  (Ctrl+C to stop)" % (base + ("d/%s/" % first.id if first else "")))
    if not a.no_open:
        webbrowser.open(base + ("d/%s/" % first.id if first else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------- background service (launchd)
def _launchctl(*args):
    r = subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _hub(port, timeout=1.0):
    """What the server on this port says about itself, or None."""
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/hub" % port, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _wait(port, up, old_pid=None, secs=15):
    end = time.time() + secs
    while time.time() < end:
        h = _hub(port, 0.5)
        if up and h and h.get("service") and h.get("pid") != old_pid:
            return h
        if not up and not h:
            return True
        time.sleep(0.25)
    return None


def _python():
    """A python3 path that survives Homebrew upgrades (not the versioned Cellar path)."""
    for p in ("/opt/homebrew/bin/python3", "/usr/local/bin/python3"):
        if os.access(p, os.X_OK):
            return p
    return shutil.which("python3") or sys.executable


def _path():
    extra = ["/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin",
             str(HOME / "Library/TinyTeX/bin/universal-darwin"), "/Library/TeX/texbin",
             "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    out = []
    for d in extra + os.environ.get("PATH", "").split(":"):
        if d and d not in out:
            out.append(d)
    return ":".join(out)


def _rotate_log():
    try:
        if LOGFILE.stat().st_size > 2_000_000:
            os.replace(LOGFILE, LOGFILE.with_suffix(".old.log"))
    except OSError:
        pass


def _onoff(v):
    if v.lower() in ("on", "yes", "true", "1"):
        return True
    if v.lower() in ("off", "no", "false", "0"):
        return False
    raise SystemExit("expected on or off, got %r" % v)


def service(argv):
    ap = argparse.ArgumentParser(prog="korrektur.py service", description="Korrektur's background server (starts at login, no app needed)")
    ap.add_argument("cmd", choices=["install", "uninstall", "status", "restart", "set", "log"])
    ap.add_argument("--lan", type=_onoff, help="set: share on the local network (on/off)")
    ap.add_argument("--keep-awake", type=_onoff, help="set: keep the Mac awake on power while sharing (on/off)")
    ap.add_argument("--root", help="set: only papers inside this folder (default: your home folder)")
    ap.add_argument("--new-key", action="store_true", help="set: make a new access key; old links stop working")
    ap.add_argument("--json", action="store_true", help="status: print JSON")
    a = ap.parse_args(argv)
    dom = "gui/%d" % os.getuid()
    tgt = dom + "/" + LABEL
    st = settings()
    port = int(st["port"])

    if a.cmd == "set":
        cur = read_json("settings.json", {})
        cur = cur if isinstance(cur, dict) else {}
        if a.lan is not None:
            cur["lan"] = a.lan
        if a.keep_awake is not None:
            cur["keepAwake"] = a.keep_awake
        if a.root is not None:
            cur["root"] = a.root
        write_json("settings.json", cur)
        if a.new_key:
            access_key(new=True)
        if AGENT.exists():
            old = (_hub(port) or {}).get("pid")
            _launchctl("kickstart", "-k", tgt)
            if not _wait(port, True, old):
                print("the service did not come back; see %s" % LOGFILE)
                return 1
        print(json.dumps(settings()))
        return 0

    if a.cmd == "install":
        old_agent = AGENT.parent / (OLD_LABEL + ".plist")
        if old_agent.exists():   # replace the earlier name's background server
            _launchctl("bootout", dom + "/" + OLD_LABEL)
            old_agent.unlink()
            _wait(port, False, secs=5)
        h = _hub(port)
        if h and not h.get("service"):
            print("port %d is used by another Korrektur (the app or a command line); quit it first" % port)
            return 1
        LOGFILE.parent.mkdir(parents=True, exist_ok=True)
        _rotate_log()
        plist = {
            "Label": LABEL,
            "ProgramArguments": [_python(), "-u", str(HERE / "korrektur.py"), "--service"],
            "EnvironmentVariables": {"PATH": _path(), "PYTHONDONTWRITEBYTECODE": "1", "LANG": "en_US.UTF-8"},
            "WorkingDirectory": str(HOME),
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": 5,
            "ProcessType": "Interactive",
            "StandardOutPath": str(LOGFILE),
            "StandardErrorPath": str(LOGFILE),
        }
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        with open(AGENT, "wb") as f:
            plistlib.dump(plist, f)
        _launchctl("bootout", tgt)
        _wait(port, False, secs=5)
        for _ in range(10):  # bootstrap right after bootout can fail for a moment
            rc, out = _launchctl("bootstrap", dom, str(AGENT))
            if rc == 0:
                break
            time.sleep(0.4)
        else:
            print("launchctl bootstrap failed: %s" % out)
            return 1
        h = _wait(port, True)
        if not h:
            print("installed, but the server does not answer yet; see %s" % LOGFILE)
            return 1
        print("Korrektur runs in the background now (starts at login).")
        for l in h.get("links", []):
            print("  " + l)
        return 0

    if a.cmd == "uninstall":
        _launchctl("bootout", tgt)
        try:
            AGENT.unlink()
        except FileNotFoundError:
            pass
        _wait(port, False, secs=5)
        print("Korrektur no longer runs in the background.")
        return 0

    if a.cmd == "restart":
        if not AGENT.exists():
            print("not installed (python3 korrektur.py service install)")
            return 1
        _rotate_log()
        old = (_hub(port) or {}).get("pid")
        _launchctl("kickstart", "-k", tgt)
        return 0 if _wait(port, True, old) else 1

    if a.cmd == "log":
        try:
            print(LOGFILE.read_text()[-20000:])
        except OSError:
            print("(no log)")
        return 0

    # status
    h = _hub(port)
    info = {"installed": AGENT.exists(), "running": bool(h and h.get("service")), "settings": st,
            "links": (h or {}).get("links", []), "keepAwake": (h or {}).get("keepAwake", False),
            "pid": (h or {}).get("pid"), "log": str(LOGFILE), "script": str(HERE / "korrektur.py")}
    if AGENT.exists():
        try:
            info["script"] = plistlib.loads(AGENT.read_bytes())["ProgramArguments"][2]
        except Exception:
            pass
    if a.json:
        print(json.dumps(info))
        return 0
    print("installed: %s (%s)" % ("yes" if info["installed"] else "no", AGENT))
    print("running:   %s%s" % ("yes" if info["running"] else "no", ", pid %s" % info["pid"] if info["running"] else ""))
    print("sharing:   %s, folder %s, keep awake on power: %s" % ("on" if st["lan"] else "off", st["root"], "on" if st["keepAwake"] else "off"))
    for l in info["links"]:
        print("  " + l)
    print("log:       %s" % LOGFILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
