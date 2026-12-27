"""A small town of DDEV projects.

A project is a village, and its services (web, database, mail) are houses.
FreeUnit runs this app on the host, and the app calls the ddev command.
GET /              all villages, for people and screen readers
GET /town.json     the same data, for bots and curl
GET /p/NAME        one village with its houses; /p/NAME.json for bots
POST /do           name=NAME&action=start|stop|restart
POST /new          name=NAME&kind=drupal|wordpress
POST /delete       name=NAME&confirm=NAME, only for a site that this page built
GET /map           the villages in the words of the town, format fu-map/1;
                   /map?in=ID adds the houses and roads of one village
Local use only: whoever reaches this page controls the projects.
"""
import fcntl
import html
import json
import os
import re
import subprocess
import time
from urllib.parse import parse_qs

DDEV = os.environ.get("DDEV_BIN", "ddev")
# A town is one folder.  Without it the page keeps its own two.
TOWN = os.environ.get("FU_TOWN_DIR")
JOBS = os.path.expanduser(os.environ.get("TOWN_JOBS") or (f"{TOWN}/ddev/state" if TOWN else "~/.ddev-town"))
SITES = os.path.expanduser(os.environ.get("TOWN_SITES") or (f"{TOWN}/ddev/sites" if TOWN else "~/ddev-town"))
HOSTS = os.environ.get("TOWN_HOSTS", "127.0.0.1:8240 localhost:8240").split()
ACTIONS = {"start": ["start", "-y"], "stop": ["stop"], "restart": ["restart", "-y"]}
KINDS = {"drupal": "Drupal", "wordpress": "WordPress"}
NAME = re.compile(r"[a-z]([a-z0-9-]{0,29}[a-z0-9])?")
HOUSES = {"web": "Website", "db": "Database"}
HERE = os.path.dirname(os.path.abspath(__file__))
BUILDER, REMOVER = f"{HERE}/new-site.sh", f"{HERE}/delete-site.sh"
ROOM = 8000  # bytes of one answer of /map; some networks cut at 16 KB
STATES = {"running": "works", "starting": "starts", "stopped": "off", "paused": "off"}
ENV = {**os.environ, "DDEV_NONINTERACTIVE": "true", "DDEV_NO_TUI": "true"}


def ddev(*args):
    """Run a ddev command that reads, and return its data."""
    out = subprocess.run([DDEV, *args, "-j"], env=ENV, capture_output=True,
                         text=True, timeout=60, stdin=subprocess.DEVNULL)
    for line in out.stdout.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if data.get("raw") is not None:
            return data["raw"]
    if out.returncode:
        raise RuntimeError((out.stderr or out.stdout).strip()[-500:])
    return None


def docker(cache={}):
    """What runs the containers.  DDEV and the docker command use the same one."""
    if time.time() - cache.get("at", 0) > 60:
        found = {"engine": "unknown", "rootless": None}
        try:
            def ask(what, form):
                out = subprocess.run(["docker", what, "--format", form], env=ENV, text=True,
                                     capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
                return json.loads(out.stdout) if out.returncode == 0 else None
            options = ask("info", "{{json .SecurityOptions}}")
            parts = ask("version", "{{json .Server.Components}}")
            if options is not None and parts is not None:
                podman = any(c["Name"].startswith("Podman") for c in parts)
                found = {"engine": "podman" if podman else "docker",
                         "rootless": "name=rootless" in options}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        cache.update(at=time.time(), found=found)
    return cache["found"]


def job(name, output=False):
    """The last action on a project, or None. A held lock means it runs."""
    try:
        with open(f"{JOBS}/{name}.lock") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                running = False
            except BlockingIOError:
                running = True
            with open(f"{JOBS}/{name}.json") as f:
                last = json.load(f)
        last["state"] = "in progress"
        if not running:
            last["state"] = "failed"
            if os.path.exists(f"{JOBS}/{name}.code"):
                with open(f"{JOBS}/{name}.code") as f:
                    if f.read().strip() == "0":
                        last["state"] = "done"
        if output:
            with open(f"{JOBS}/{name}.log", errors="replace") as f:
                last["output"] = re.sub(r"\x1b\[[0-9;]*m", "", f.read())[-3000:]
        return last
    except (OSError, ValueError):
        return None


def run(name, action, command, **more):
    """Start a command and return; False if the project is busy."""
    os.makedirs(JOBS, mode=0o700, exist_ok=True)
    lock = open(f"{JOBS}/{name}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return False
    code = f"{JOBS}/{name}.code"
    if os.path.exists(code):
        os.remove(code)
    with open(f"{JOBS}/{name}.json", "w") as f:
        json.dump({"action": action, "started": int(time.time()), **more}, f)
    with open(f"{JOBS}/{name}.log", "w") as log:
        # The child inherits the lock, so the lock lasts as long as the work
        # does, also when FreeUnit replaces this worker.
        subprocess.Popen(["sh", "-c", 'out=$1; shift; "$@"; echo $? > "$out"', "sh", code, *command],
                         env=ENV, stdout=log, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, pass_fds=[lock.fileno()],
                         start_new_session=True)
    lock.close()
    return True


def forget(known):
    """Drop the records of sites that this page deleted. The empty lock stays."""
    for file in os.listdir(JOBS) if os.path.isdir(JOBS) else []:
        name, end = os.path.splitext(file)
        if end != ".json" or name in known or os.path.lexists(f"{SITES}/{name}"):
            continue
        with open(f"{JOBS}/{name}.lock", "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            with open(f"{JOBS}/{file}") as f:
                action = json.load(f).get("action")
            # A build makes its folder a moment after its record, so only "delete".
            if action == "delete":
                for old in (".log", ".code", ".json"):
                    if os.path.exists(f"{JOBS}/{name}{old}"):
                        os.remove(f"{JOBS}/{name}{old}")


def town():
    found = [{"name": p["name"], "status": p.get("status"), "type": p.get("type"),
              "url": p.get("primary_url") or None, "last": job(p["name"]),
              "ours": p.get("approot") == f"{SITES}/{p['name']}"}
             for p in ddev("list") or []]
    # A new site that DDEV does not know yet, or that failed before that.
    known = {p["name"] for p in found}
    forget(known)
    for name in sorted(os.listdir(SITES)) if os.path.isdir(SITES) else []:
        last = job(name) if NAME.fullmatch(name) and name not in known else None
        if last and last["action"] in ("build", "delete") and last["state"] != "done":
            found.append({"name": name, "status": "not ready", "type": last.get("kind"),
                          "url": None, "last": last, "ours": True})
    return {"docker": docker(), "projects": found}


def village(name):
    """One project with its houses, or None."""
    data = next((p for p in town()["projects"] if p["name"] == name), None)
    if data is None:
        return None
    data["last"] = job(name, output=True)
    data["houses"] = []
    if data["status"] == "not ready":
        return data
    raw = ddev("describe", name) or {}
    for key, s in sorted((raw.get("services") or {}).items(), key=lambda i: (i[0] != "web", i[0])):
        if key == "xhgui" and s.get("status") != "running":
            continue  # a profiler that DDEV lists in every project
        data["houses"].append({"name": key, "title": HOUSES.get(key, key),
                               "status": s.get("status"),
                               "url": s.get("http_url") or None})
    if raw.get("mailpit_url") and data["status"] == "running":
        data["houses"].append({"name": "mail", "title": "Test mail",
                               "status": "running", "url": raw["mailpit_url"]})
    return data


def state(status, last=None):
    """The state in the words of the town."""
    if last and last["state"] == "in progress":
        return "starts" if last["action"] != "stop" else "works"
    if last and last["state"] == "failed":
        return "trouble"
    return STATES.get(status, "trouble")


def town_map(only=None):
    """The villages, or all of one village, in the format of the town."""
    found = {"format": "fu-map/1", "town": os.environ.get("DESK_TOWN", "freeunit"),
             "source": "ddev", "at": int(time.time()), "left_out": 0}

    def fit(key, items):
        room = ROOM - 200 - len(json.dumps(found, ensure_ascii=False).encode())
        kept = []
        for item in items:
            room -= len(json.dumps(item, ensure_ascii=False).encode()) + 2
            if room < 0:
                break
            kept.append(item)
        found[key] = kept
        found["left_out"] += len(items) - len(kept)

    def shape(p):
        return {"id": f"ddev:{p['name']}", "kind": str(p["type"]), "name": p["name"],
                "state": state(p["status"], p["last"]), "native": p["status"], "url": p["url"]}

    if only is None:
        fit("villages", [shape(p) for p in town()["projects"]])
        return found
    p = village(only.removeprefix("ddev:")) if only.startswith("ddev:") else None
    if p is None:
        return None
    fit("villages", [shape(p)])
    fit("houses", [{"id": f"{only}/{h['name']}", "in": only, "kind": h["name"], "name": h["title"],
                    "state": state(h["status"]), "native": h["status"], "url": h["url"]}
                   for h in p["houses"]])
    names = {h["name"] for h in p["houses"]}
    fit("roads", [{"from": f"{only}/web", "to": f"{only}/{to}"}
                  for to in ("db", "mail") if {"web", to} <= names])
    return found


e = html.escape


def docker_line(d):
    if d["engine"] == "unknown":
        return "Docker did not say how it runs."
    name = d["engine"].capitalize()
    if d["rootless"]:
        return (f"{name} runs without administrator rights (rootless). "
                "What reaches this page has the rights of your user, not of the administrator.")
    return (f"{name} runs in the ordinary way, with administrator rights. "
            "What reaches this page is close to having administrator rights on this computer.")


def layout(title, body):
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            f'<title>{e(title)}</title><meta name="viewport" content="width=device-width">'
            '<style>body{font:1.1em sans-serif;max-width:40em;margin:1em auto;padding:0 1em}'
            'pre{white-space:pre-wrap;overflow-wrap:anywhere}button,input,select{font:inherit}</style>'
            f'<h1>{e(title)}</h1>{body}</html>')


def summary(p):
    last = p["last"]
    note = f' Last action: {last["action"]}, {last["state"]}.' if last else ""
    return e(f'{p["type"]}, {p["status"]}.{note}')


def button(p):
    if p["status"] == "not ready" or (p["last"] and p["last"]["state"] == "in progress"):
        return ""
    action = "stop" if p["status"] == "running" else "start"
    return (f'<form method="post" action="/do"><input type="hidden" name="name" value="{e(p["name"])}">'
            f'<button name="action" value="{action}">{action} {e(p["name"])}</button></form>')


def town_page(data):
    rows = "".join(f'<li><h2><a href="/p/{e(p["name"])}">{e(p["name"])}</a></h2>'
                   f'<p>{summary(p)}</p>{button(p)}</li>' for p in data["projects"])
    kinds = "".join(f'<option value="{k}">{v}</option>' for k, v in KINDS.items())
    return layout("DDEV town", (f"<ul>{rows}</ul>" if rows else "<p>No villages yet.</p>") +
                  '<h2>Build a new village</h2><form method="post" action="/new">'
                  '<p><label>Name: <input name="name" required maxlength="31" '
                  'pattern="[a-z]([a-z0-9\\-]*[a-z0-9])?" aria-describedby="rule"></label><br>'
                  '<small id="rule">Small Latin letters, digits and hyphens, for example my-blog.</small></p>'
                  f'<p><label>What runs in it: <select name="kind">{kinds}</select></label></p>'
                  '<p><button>Build</button> This takes several minutes and downloads files.</p></form>'
                  f'<h2>Docker</h2><p>{e(docker_line(data["docker"]))}</p>'
                  '<p><a href="/">Refresh</a>. <a href="/town.json">Same data as JSON</a></p>')


def village_page(p):
    rows = ""
    for h in p["houses"]:
        title = e(h["title"])
        if h["url"] and h["status"] == "running":
            title = f'<a href="{e(h["url"])}">{title}</a>'
        rows += f'<li>{title}: {e(str(h["status"]))}</li>'
    body = f'<p><a href="/">All villages</a></p><p>{summary(p)}</p>{button(p)}'
    body += f"<h2>Houses</h2><ul>{rows}</ul>" if rows else ""
    if p["last"]:
        opened = " open" if p["last"]["state"] == "failed" else ""
        body += (f'<details{opened}><summary>What the last action printed</summary>'
                 f'<pre>{e(p["last"].get("output", ""))}</pre></details>')
    if p["ours"] and not (p["last"] and p["last"]["state"] == "in progress"):
        body += (f'<details><summary>Delete {e(p["name"])}</summary><form method="post" action="/delete">'
                 '<p>This removes the site, its files, its database and its containers. There is no way back.</p>'
                 f'<input type="hidden" name="name" value="{e(p["name"])}">'
                 f'<p><label>Type {e(p["name"])} to confirm: <input name="confirm" required autocomplete="off"></label></p>'
                 '<button>Delete for good</button></form></details>')
    here = "/p/" + e(p["name"])
    return layout(p["name"], body + f'<p><a href="{here}">Refresh</a>. <a href="{here}.json">Same data as JSON</a></p>')


def application(environ, start_response):
    def reply(status, text, kind="text/plain", *headers):
        raw = text.encode()
        start_response(status, [("Content-Type", kind + "; charset=utf-8"),
                                ("Content-Length", str(len(raw))),
                                ("X-Frame-Options", "DENY"),
                                ("Cache-Control", "no-store"), *headers])
        return [raw]

    def as_json(data):
        return reply("200 OK", json.dumps(data, indent=1) + "\n", "application/json")

    # Another web site must not steer the projects through the browser.
    host = environ.get("HTTP_HOST", "")
    if host not in HOSTS:
        return reply("403 Forbidden", "Unexpected host\n")
    origin = environ.get("HTTP_ORIGIN")
    if origin is not None and origin != "http://" + host:
        return reply("403 Forbidden", "Unexpected origin\n")
    method, path = environ["REQUEST_METHOD"], environ["PATH_INFO"]
    try:
        if method == "GET":
            if path == "/town.json":
                return as_json(town())
            if path == "/":
                return reply("200 OK", town_page(town()), "text/html")
            if path == "/map":
                only = parse_qs(environ.get("QUERY_STRING", "")).get("in", [None])[0]
                data = town_map(only)
                if data:
                    return as_json(data)
            if path.startswith("/p/"):
                name = path[3:].removesuffix(".json")
                data = village(name)
                if data and path.endswith(".json"):
                    return as_json(data)
                if data:
                    return reply("200 OK", village_page(data), "text/html")
        if method == "POST" and path in ("/do", "/new", "/delete"):
            size = min(int(environ.get("CONTENT_LENGTH") or 0), 4096)
            form = parse_qs(environ["wsgi.input"].read(size).decode("utf-8", "replace"))
            name = form.get("name", [""])[0]
            known = {p["name"] for p in ddev("list") or []}
            if path == "/delete":
                site = next((p for p in town()["projects"] if p["name"] == name and p["ours"]), None)
                if site is None:
                    return reply("400 Bad Request", "This page deletes only the sites that it built\n")
                if form.get("confirm", [""])[0] != name:
                    return reply("400 Bad Request", "Type the name of the site to confirm\n")
                started = run(name, "delete", ["sh", REMOVER, name, f"{SITES}/{name}", f"{JOBS}/{name}.login"],
                              kind=site["type"])
                if not started:
                    return reply("409 Conflict", "This project is busy\n")
                return reply("303 See Other", "Started\n", "text/plain", ("Location", "/"))
            if path == "/do":
                action = form.get("action", [""])[0]
                if action not in ACTIONS or name not in known:
                    return reply("400 Bad Request", "Unknown project or action\n")
                started = run(name, action, [DDEV, *ACTIONS[action], name])
            else:
                kind, folder = form.get("kind", [""])[0], f"{SITES}/{name}"
                if kind not in KINDS or not NAME.fullmatch(name):
                    return reply("400 Bad Request", "Use small Latin letters, digits and hyphens "
                                 "in the name, and drupal or wordpress as the kind\n")
                if name in known or os.path.exists(folder):
                    return reply("409 Conflict", "This name is taken\n")
                started = run(name, "build", ["sh", BUILDER, kind, folder, f"{JOBS}/{name}.login"], kind=kind)
            if not started:
                return reply("409 Conflict", "This project is busy\n")
            return reply("303 See Other", "Started\n", "text/plain", ("Location", "/"))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as err:
        return reply("503 Service Unavailable", f"DDEV did not answer: {err}\n")
    return reply("404 Not Found", "Not found\n")
