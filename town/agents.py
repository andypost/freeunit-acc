"""Several residents in containers: `unitctl town agents`.  Optional, a town needs no Docker.

  agents check         is there Docker with Compose, and which one; changes nothing
  agents up [--count N] [--simple] [--model MODEL] [--budget USD]
                       start N residents (2) and show what they say; Ctrl+C stops them and takes the containers away
  agents down [--image]
                       take away what an interrupted `up` left, and with --image also the images

They take tasks of the pool of the desk, as `worker` does.  A model answers through the Claude Agent SDK and
ANTHROPIC_API_KEY pays; --simple has built-in answers, only for the starter tasks of play/.

A container has no network, no folder of this computer but one with a socket, and no secret.  Behind the socket is the
door, a part of this program: it lets through only what a resident needs and adds the code of the bot and the key.
"""

import argparse
import fcntl
import hashlib
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, UnixStreamServer

REPOSITORY = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
COUNT_MAX = 8
MEMORY = {"simple": 64, "claude": 512}              # MiB for one resident
BODY_MAX = 1 << 20
MODEL = "claude-haiku-5-5"
UPSTREAM = "https://api.anthropic.com"
LOCAL = ("127.0.0.1", "localhost", "::1")
DROP = {"host", "connection", "content-length", "transfer-encoding", "accept-encoding", "x-api-key", "authorization", "cookie", "proxy-authorization"}


class Failed(Exception):
    """The text is for the owner."""


# ---------- which Docker ----------

def ask_docker(*args):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise Failed("there is no docker here. The town works without it: 'unitctl town worker NAME'") from None
    except subprocess.TimeoutExpired:
        raise Failed("docker does not answer") from None


def look():
    """What `docker info` says, as far as it matters here."""
    said = ask_docker("info", "--format", "{{json .}}")
    try:
        info = json.loads(said.stdout)
    except ValueError:
        info = {}
    if said.returncode or not info.get("ServerVersion"):
        why = " ".join(info.get("ServerErrors") or []) or said.stderr.strip()
        raise Failed(f"docker is installed, but its service does not answer this user: {why}")
    compose = ask_docker("compose", "version", "--short")
    if compose.returncode:
        raise Failed("docker has no Compose plugin ('docker compose'): install docker-compose-plugin")
    options = {part for option in info.get("SecurityOptions") or [] for part in option.split(",")}
    return {"version": info["ServerVersion"], "compose": compose.stdout.strip(), "rootless": "name=rootless" in options,
            "remapped": "name=userns" in options, "desktop": info.get("OperatingSystem") == "Docker Desktop",
            "memory": bool(info.get("MemoryLimit")), "cpu": bool(info.get("CpuCfsQuota")),
            "pids": bool(info.get("PidsLimit"))}


def show(found):
    print(f"docker   {found['version']}, {'rootless' if found['rootless'] else 'ordinary'}")
    print(f"compose  {found['compose']}")
    if missing := [name for name in ("memory", "cpu", "pids") if not found[name]]:
        print(f"limits   this Docker cannot limit: {', '.join(missing)}. Rootless Docker needs cgroup v2 and systemd for that")
    else:
        print("limits   work")


def usable(found):
    if found["desktop"]:
        raise Failed("Docker Desktop keeps containers in a virtual machine, where the door does not lead. Not supported yet")
    if found["remapped"]:
        raise Failed("this Docker gives containers other user numbers (userns-remap), so they cannot open the door. Not supported yet")
    if not found["rootless"] and os.geteuid() == 0:
        raise Failed("start the agents as an ordinary user, not as root")


# ---------- the containers ----------

def project(town):
    return "fu-town-" + hashlib.sha256(town.folder.encode()).hexdigest()[:8]


def compose_file(town, names, found, model, budget):
    kind = "claude" if model else "simple"
    # In rootless Docker root of the container is this user outside.  In the ordinary one it would be the real root.
    user = "0:0" if found["rootless"] else f"{os.getuid()}:{os.getgid()}"
    services = {}
    for name in names:
        services[name] = {
            "image": f"fu-town-agent:{kind}", "pull_policy": "never", "command": [name, *([model, str(budget)] if model else [])],
            "user": user, "network_mode": "none", "read_only": True, "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
            "init": True, "restart": "no", "stop_grace_period": "15s", "tmpfs": ["/tmp:size=64m,mode=1777"],
            "logging": {"driver": "json-file", "options": {"max-size": "1m", "max-file": "2"}},
            "volumes": [{"type": "bind", "source": town.path("agents", name), "target": "/door", "read_only": True}]}
        if found["memory"]:
            services[name].update(mem_limit=f"{MEMORY[kind]}m", memswap_limit=f"{MEMORY[kind]}m")
        if found["cpu"]:                            # Docker refuses a limit that it cannot hold
            services[name]["cpus"] = 0.5
        if found["pids"]:
            services[name]["pids_limit"] = 100
    services[names[0]]["build"] = {"context": REPOSITORY, "dockerfile": "town/agent/Dockerfile", "target": kind}
    return {"name": project(town), "services": services}


# ---------- the door ----------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):              # another address must not get the key
        return None


class Model:
    """The API of the model and its key, from the environment of the owner."""

    def __init__(self, environ):
        self.url = environ.get("ANTHROPIC_BASE_URL", UPSTREAM).rstrip("/")
        parts = urllib.parse.urlsplit(self.url)
        if parts.scheme != "https" and parts.hostname not in LOCAL:
            raise Failed("ANTHROPIC_BASE_URL must be https: the key goes there")
        if key := environ.get("ANTHROPIC_API_KEY"):
            self.key = {"X-Api-Key": key}
        elif token := environ.get("ANTHROPIC_AUTH_TOKEN"):
            self.key = {"Authorization": f"Bearer {token}"}
        else:
            raise Failed("the model needs a key: set ANTHROPIC_API_KEY, or take --simple, which has no model and costs nothing")
        self.opener = urllib.request.build_opener(NoRedirect, *([urllib.request.ProxyHandler({})] if parts.hostname in LOCAL else []))

    def open(self, path, headers, body):
        return self.opener.open(urllib.request.Request(self.url + path, body, {**headers, **self.key}), timeout=300)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.go()

    do_POST = do_GET

    def go(self):
        door = self.server
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= BODY_MAX or self.headers.get("Transfer-Encoding"):
            return self.say(413)
        body = self.rfile.read(size) if self.command == "POST" else None
        to_desk = (self.command, self.path) == ("GET", f"/control/bot/job/{door.name}?format=json") \
            or self.command == "POST" and re.fullmatch(r"/control/bot/desk/(step|take|letter)", self.path)
        to_model = door.model and self.command == "POST" and re.fullmatch(r"/v1/messages(/count_tokens)?(\?beta=true)?", self.path)
        try:
            if to_desk:
                self.desk(door, body)
            elif to_model:
                self.ask(door, body)
            else:
                self.say(403)
        except (OSError, http.client.HTTPException) as why:
            print(f"door of {door.name}: {why}", file=sys.stderr, flush=True)
            self.close_connection = True

    def desk(self, door, body):
        host = f"127.0.0.1:{door.port}"
        headers = {"Host": host, "Origin": f"http://{host}", "Cookie": f"__Secure-resident={door.code}"}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        connection = http.client.HTTPConnection(host, timeout=30)
        try:
            connection.request(self.command, self.path, body, headers)
            answer = connection.getresponse()
            self.say(answer.status, answer.getheader("Content-Type", "text/plain"), answer)
        finally:
            connection.close()

    def ask(self, door, body):
        headers = {k: v for k, v in self.headers.items() if k.lower() not in DROP}
        try:
            answer = door.model.open(self.path, headers, body)
        except urllib.error.HTTPError as refused:
            answer = refused
        except OSError as why:
            print(f"door of {door.name}: the model does not answer: {why}", file=sys.stderr, flush=True)
            return self.say(502)
        with answer:
            self.say(answer.status, answer.headers.get("Content-Type", "application/json"), answer)

    def say(self, status, kind="text/plain", answer=None):
        """HTTP/1.0: the end of the connection is the end of the answer."""
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.end_headers()
        while answer and (part := answer.read1(65536)):
            self.wfile.write(part)
            self.wfile.flush()


class Door(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True

    def __init__(self, path, name, port, code, model):
        self.name, self.port, self.code, self.model = name, port, code, model
        super().__init__(path, Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, *args):                  # a container that stopped in the middle
        pass


# ---------- commands ----------

def lock(town):
    """Held as long as `up` runs, also when it is killed: the system lets it go."""
    os.makedirs(town.path("agents"), mode=0o700, exist_ok=True)
    held = open(town.path("agents", "lock"), "w", encoding="utf-8")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        held.close()
        raise Failed("the agents of this town run already, stop them with Ctrl+C where they were started") from None
    return held


def settle(town, name):
    """A bot of the desk that may take tasks of the pool.  What the owner wrote about it stays."""
    if not os.path.exists(town.path("codes", name)):
        subprocess.run([sys.executable, os.path.join(REPOSITORY, "desk", "bots.py"), "invite", name, "999d"],
                       env={**os.environ, **town.environment()}, capture_output=True)      # it may be there already
    with open(town.path("jobs.json"), encoding="utf-8") as f:
        jobs = json.load(f)
    if name not in jobs.setdefault("bots", {}):
        jobs["bots"][name] = []
        with open(town.path("jobs.json.new"), "w", encoding="utf-8") as f:
            json.dump(jobs, f, ensure_ascii=False, indent=1)
        os.replace(town.path("jobs.json.new"), town.path("jobs.json"))


def compose(town, *args):
    return ["docker", "compose", "-p", project(town), "-f", town.path("agents", "compose.json"), *args]


def up(town, control, a):
    if town.settings.get("user"):
        raise Failed("the agents need a town of an ordinary user")
    if not 1 <= a.count <= COUNT_MAX:
        raise Failed(f"--count is 1 to {COUNT_MAX}")
    if not a.simple and (not re.fullmatch(r"[A-Za-z0-9][\w./:@-]*", a.model) or not 0 < a.budget <= 100):
        raise Failed("--model is the name of a model, --budget is dollars for one task")
    if not os.path.exists(os.path.join(REPOSITORY, "play", "bot.py")):
        raise Failed("this repository has no play/bot.py")
    model = None if a.simple else Model(os.environ)
    found = look()
    usable(found)
    port, names = town.settings["port"], [f"agent-{n}" for n in range(1, a.count + 1)]
    if control.page(port, "/control/bot/desk") != 200:
        raise Failed("the desk does not answer, run 'unitctl town up' first")
    show(found)
    with lock(town):
        doors = []
        try:
            for name in names:
                settle(town, name)
                with open(control.code_file(town, name), encoding="utf-8") as f:
                    code = f.read().strip()
                os.makedirs(town.path("agents", name), mode=0o700, exist_ok=True)
                path = town.path("agents", name, "door.sock")
                if len(os.fsencode(path)) > control.SOCKET_MAX:
                    raise Failed(f"{path} is too long for a socket, choose a shorter --dir")
                if os.path.exists(path):
                    os.unlink(path)
                doors.append(Door(path, name, port, code, model))
            with open(town.path("agents", "compose.json"), "w", encoding="utf-8") as f:
                json.dump(compose_file(town, names, found, None if a.simple else a.model, a.budget), f, indent=1)
            return run(town, names)
        finally:
            for door in doors:
                door.shutdown()
                door.server_close()
                os.unlink(door.server_address)


def run(town, names):
    if subprocess.run(compose(town, "build", names[0])).returncode:
        raise Failed("the image was not built, see above")
    before = signal.signal(signal.SIGTERM, signal.default_int_handler)
    # A session of its own: Ctrl+C comes only here, and the doors stay open until every bot gave its task back.
    running = subprocess.Popen(compose(town, "up", "--no-build", "--remove-orphans"), stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        return running.wait()
    except KeyboardInterrupt:
        print("\nstopping the agents", flush=True)
        return 0
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if running.poll() is None:
            running.send_signal(signal.SIGINT)
            running.wait()
        subprocess.run(compose(town, "down", "--remove-orphans"), capture_output=True)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, before)


def down(town, image):
    look()
    with lock(town):
        if os.path.exists(town.path("agents", "compose.json")):
            if subprocess.run(compose(town, "down", "--remove-orphans")).returncode:
                raise Failed("docker did not take the containers away, see above")
    if image:
        for kind in MEMORY:
            if not ask_docker("image", "inspect", f"fu-town-agent:{kind}").returncode:
                gone = ask_docker("image", "rm", f"fu-town-agent:{kind}")
                print(f"image fu-town-agent:{kind} " + ("removed" if not gone.returncode else f"stays: {gone.stderr.strip()}"))
    print("no agents of this town are left")
    return 0


def main(town, control, args):
    parser = argparse.ArgumentParser(prog="unitctl town agents", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser("check")
    one = commands.add_parser("up")
    one.add_argument("--count", type=int, default=2, help=f"1 to {COUNT_MAX}")
    one.add_argument("--simple", action="store_true", help="built-in answers, no model")
    one.add_argument("--model", default=MODEL)
    one.add_argument("--budget", type=float, default=0.05, help="the most dollars for one task")
    commands.add_parser("down").add_argument("--image", action="store_true")
    a = parser.parse_args(args)
    if a.command == "check":
        found = look()
        show(found)
        usable(found)
        return 0
    town.made()
    return up(town, control, a) if a.command == "up" else down(town, a.image)
