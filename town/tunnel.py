"""The tunnel of one site that its owner opened to the internet, held by an application of FreeUnit.

`town share NAME` (share.py) makes the application share-NAME, one process.  When it
starts, it takes the consent of the owner, a file that works once, and runs this file
again as the holder.  The holder runs ngrok or localtunnel, reads its numbers every few
seconds and writes them for the town (board.py).

It ends at its time, when the tunnel ends, and when its standard input closes.  Only the
application holds the other end, so the tunnel goes with it, however it stops.  A
restarted application finds no consent and opens nothing.
"""

import contextlib
import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
import urllib.request

LOOK = 5                                # seconds between two looks at the numbers
PATIENCE = 30                           # seconds that a tunnel may take to open


def stamp(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


# ---------- the programs: how to start one, and what its lines and its numbers say ----------

class Ngrok:
    program = "ngrok"

    def __init__(self):
        self.url, self.web, self.requests, self.seen, self.code = None, None, None, None, ""

    def command(self, port):
        return [self.program, "http", f"127.0.0.1:{port}", "--log", "stdout", "--log-format", "json"]

    def line(self, text):
        # Of a complaint only its number goes on: the text can have the token of the owner.
        if found := re.search(r"ERR_NGROK_[0-9]+", text):
            self.code = found[0]
        try:
            said = json.loads(text)
        except ValueError:
            return
        if not isinstance(said, dict):
            return
        if said.get("msg") == "starting web service":
            self.web = said.get("addr")
        if said.get("msg") == "started tunnel":
            self.url, self.seen = said.get("url"), time.time()

    def look(self):
        """The agent of ngrok counts in its own page on this computer."""
        if not self.web or not self.web.startswith(("127.0.0.1:", "localhost:")):
            return
        no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with no_proxy.open(f"http://{self.web}/api/tunnels", timeout=3) as answer:
                tunnels = json.load(answer)["tunnels"]
            self.requests = sum(t["metrics"]["http"]["count"] for t in tunnels)
            self.seen = time.time()
        except (OSError, ValueError, KeyError, TypeError):
            self.requests = None        # unknown, which is not 0


class Localtunnel:
    program = "lt"

    def __init__(self):
        self.url, self.requests, self.seen, self.code = None, 0, None, ""

    def command(self, port):
        return [self.program, "--port", str(port), "--print-requests"]

    def line(self, text):
        if found := re.match(r"your url is: (\S+)", text):
            self.url = found[1]
        elif re.search(r" (GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) /", text):
            self.requests += 1
        else:
            return
        self.seen = time.time()

    def look(self):
        """Its requests are lines, counted above."""


KINDS = {"ngrok": Ngrok, "localtunnel": Localtunnel}


# ---------- the holder ----------

def hold(share, path):
    """Run the tunnel of `share` until its end and keep its state in the file."""
    tunnel, now = KINDS[share["tunnel"]](), time.time()

    def write(state, why=""):
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump({**share, "state": state, "url": tunnel.url if state == "open" else None, "requests": tunnel.requests,
                       "seen": tunnel.seen and stamp(tunnel.seen), "beat": time.time(), "why": why}, f)
        os.replace(path + ".new", path)

    def failed(what):
        return f"{tunnel.program} {what}" + (f", its error is {tunnel.code}" if tunnel.code else "")

    write("opening")
    if share["end"] <= now:
        return write("closed", "its time was over")
    try:
        run = subprocess.Popen(tunnel.command(share["port"]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    except OSError as why:
        return write("failed", f"{tunnel.program}: {why.strerror}")

    def read():
        for text in run.stdout:
            tunnel.line(text.rstrip())
    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    looked, state, why = 0, "", ""
    while not state:
        if select.select([sys.stdin], [], [], 0.2)[0]:
            state, why = "closed", "the owner or the town closed it"
        elif run.poll() is not None:
            reader.join(2)
            state, why = "failed", failed(f"ended with {run.returncode}")
        elif time.time() >= share["end"]:
            state, why = "closed", "its time was over"
        elif not tunnel.url and time.time() > now + PATIENCE:
            state, why = "failed", failed(f"gave no address in {PATIENCE} seconds")
        elif tunnel.url and time.time() > looked + LOOK:
            looked = time.time()
            tunnel.look()
            write("open")
    # The whole group: the program can be a script that started the real one.
    for number, patience in ((signal.SIGTERM, 3), (signal.SIGKILL, 2)):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(run.pid, number)
        with contextlib.suppress(subprocess.TimeoutExpired):
            run.wait(patience)
    write(state, why)


# ---------- the application of FreeUnit ----------

def start():
    consent = os.environ["SHARE_CONSENT"]
    taken = f"{consent}.{os.getpid()}"
    try:
        os.rename(consent, taken)       # only one process can take it, and only once
    except FileNotFoundError:
        return None
    with open(taken, encoding="utf-8") as f:
        share = f.read()
    os.unlink(taken)
    holder = subprocess.Popen([os.environ["SHARE_PYTHON"], os.path.abspath(__file__), os.environ["SHARE_STATE"], share],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, start_new_session=True)
    return holder                       # its stdin stays open as long as this process lives


def application(environ, start_response):
    """Nothing leads here: the application is there to hold the tunnel."""
    start_response("404 Not Found", [("Content-Length", "0")])
    return [b""]


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    os.umask(0o077)
    hold(json.loads(sys.argv[2]), sys.argv[1])
elif "SHARE_CONSENT" in os.environ:
    HOLDER = start()
