#!/usr/bin/env python3
"""Does one check of the pool: takes it, runs its component in a FreeUnit of its own, sends the letter.

  check.py NAME [--job ID] [--dry-run]

NAME is the resident whose code is in FU_DESK_CODE_FILE.  A task of the pool is
a check when the owner gave it "check": {"name", "sha256", "page"}; see
docs/checks.md.  No model is asked, so it costs no tokens.

Only a component from the folder CHECKS that has the sha256 of the task is run.
Nothing is downloaded but the page, and that comes from the desk's own site.
The component gets the page and nothing else: no code of the desk, no files, no
network, and a FreeUnit that is started without the environment of this program.
"""

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from step import CODE_FILE, URL, NoRedirect  # noqa: E402

CHECKS = os.environ.get("FU_CHECKS", os.path.expanduser("~/.local/share/fu-desk/checks"))      # NAME.wasm
UNITD = os.environ.get("FU_UNITD", "")                                  # default: freeunitd or unitd of the PATH
MODULES = os.environ.get("FU_UNIT_MODULES", "")                         # default: the folder that unitd was built with
PAGE_MAX = 1_000_000                                                    # bytes of a page
SECONDS = 5                                                             # that a component may compute
WAIT = 20                                                               # seconds for one answer of the desk or of a page
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
PAGE = re.compile(r"/(?!/)[\w./=?&-]{0,200}", re.ASCII)


class Failed(Exception):
    """The text is for the resident."""


# ---------- the desk ----------

class Desk:
    def __init__(self, url, code):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise Failed("The address of the desk must start with https://.")
        self.url, self.site, self.code = url, f"{parts.scheme}://{parts.netloc}", code

    def open(self, url, form=None, signed=True):
        """Return the status and at most PAGE_MAX bytes.  A redirect is not followed."""
        headers = {"Cookie": f"__Secure-resident={self.code}"} if signed else {}
        data = None
        if form is not None:
            headers["Origin"], data = self.site, urllib.parse.urlencode(form).encode()
        request = urllib.request.Request(url, data, headers)
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=WAIT) as answer:
                status, body = answer.status, answer.read(PAGE_MAX + 1)
        except urllib.error.HTTPError as answer:
            with answer:
                status, body = answer.code, answer.read(PAGE_MAX + 1)
        except (OSError, http.client.HTTPException) as why:
            raise Failed(f"No whole answer from {urllib.parse.urlsplit(url).path}: {why}") from None
        if len(body) > PAGE_MAX:
            raise Failed(f"{urllib.parse.urlsplit(url).path} has more than {PAGE_MAX} bytes.")
        return status, body

    def pool(self, name):
        status, body = self.open(f"{self.url.rpartition('/')[0]}/job/{urllib.parse.quote(name, safe='')}?format=json")
        if status != 200:
            raise Failed(f"The desk answered {status} for the jobs of {name}.")
        found = json.loads(body)
        if "pool" not in found:
            raise Failed(f"The code is not a code of {name}.")
        return found["pool"]

    def post(self, what, **form):
        status, body = self.open(f"{self.url}/{what}", form)
        if status != 303:
            said = re.search(r"<p role=.?status.?>(.*?)</p>", body.decode(errors="replace"), re.S)
            raise Failed(f"The desk refused {what} ({status}). {said[1] if said else ''}".strip())


# ---------- the component ----------

class Local(http.client.HTTPConnection):
    """HTTP over a Unix socket: no port is open while a check runs."""

    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def ask(path, method, target, body, timeout):
    with contextlib.closing(Local(path, timeout)) as local:
        local.request(method, target, body)
        answer = local.getresponse()
        return answer.status, answer.read(100_000)


def component(check):
    """The bytes of the component that the task names, only when they are the ones that its owner meant."""
    name, wanted = check.get("name"), check.get("sha256")
    if not isinstance(name, str) or not NAME.fullmatch(name) or not isinstance(wanted, str):
        raise Failed("The check of this task has no good name or sha256.")
    try:
        with open(os.path.join(CHECKS, name + ".wasm"), "rb") as f:
            code = f.read()
    except FileNotFoundError:
        raise Failed(f"There is no {name}.wasm in {CHECKS}.") from None
    if hashlib.sha256(code).hexdigest() != wanted.lower():
        raise Failed(f"{name}.wasm is not the version that the task asks for.")
    return code


@contextlib.contextmanager
def unit(code):
    """A FreeUnit with this one component.  Gives the path of its listener."""
    program = UNITD or shutil.which("freeunitd") or shutil.which("unitd")
    if not program:
        raise Failed("There is no FreeUnit here: set FU_UNITD.")
    folder = tempfile.mkdtemp(prefix="fu-check-")
    process = None

    def at(name):
        return os.path.join(folder, name)

    try:
        for name in ("state", "tmp"):
            os.mkdir(at(name))
        with open(at("check.wasm"), "wb") as f:
            f.write(code)
        args = [program, "--no-daemon", "--control", "unix:" + at("control"), "--log", at("log"), "--pid", at("pid"),
                "--statedir", at("state"), "--tmpdir", at("tmp")]
        if MODULES:
            args += ["--modulesdir", MODULES]
        if os.geteuid() == 0:                       # its processes run as nobody and must reach the files
            os.chmod(folder, 0o711)
            os.chmod(at("tmp"), 0o1777)
            os.chmod(at("check.wasm"), 0o644)
            args += ["--user", "nobody"]
        # A component sees every variable of its FreeUnit, so there is none to see.
        process = subprocess.Popen(args, env={"PATH": os.defpath}, cwd=folder, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        config = {"listeners": {"unix:" + at("listener"): {"pass": "applications/check"}},
                  "applications": {"check": {"type": "wasm-wasi-component", "component": at("check.wasm"),
                                             "execution_timeout": SECONDS, "processes": 1}}}
        end = time.monotonic() + WAIT
        while True:
            try:
                status, answer = ask(at("control"), "PUT", "/config", json.dumps(config), WAIT)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if process.poll() is not None or time.monotonic() > end:
                    raise Failed("FreeUnit did not start.") from None
                time.sleep(0.05)
        if status != 200:
            raise Failed("FreeUnit refused the component: " + answer.decode(errors="replace")[:300])
        yield at("listener")
    except (OSError, http.client.HTTPException) as why:
        raise Failed(f"FreeUnit: {why}") from None
    finally:
        if process:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        shutil.rmtree(folder, ignore_errors=True)


def verdict(listener, page):
    status, body = ask(listener, "POST", "/", page, SECONDS + WAIT)
    if status != 200:
        raise Failed(f"The component answered {status}: it failed or needed more than {SECONDS} seconds.")
    try:
        found = json.loads(body)
        rules = [(str(r["id"])[:20], str(r["text"])[:80], r["ok"] is True) for r in found["rules"]][:40]
        if found["format"] != "fu-check/1" or not rules:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise Failed("The answer of the component is not a verdict.") from None
    return rules


def letter(page, size, rules, sha256):
    """The title and the report."""
    bad = [r for r in rules if not r[2]]
    title = f"Page {page}: " + (f"{len(bad)} of {len(rules)} rules are broken" if bad else f"all {len(rules)} rules are kept")
    lines = [f"{'ok' if ok else 'BROKEN'}: {text} ({name})" for name, text, ok in rules]
    return title, "\n".join([f"The page as a guest sees it, {size} bytes.", *lines, f"Component: sha256 {sha256}"])


# ---------- one check ----------

def choose(pool, job):
    """The task that this resident already holds, or else the first free one."""
    found = [t for t in pool if isinstance(t.get("check"), dict) and job in ("", t["job"])]
    return min(found, key=lambda t: "until" not in t, default=None)


def run(desk, name, job="", dry=False, out=print):
    task = choose(desk.pool(name), job)
    if task is None:
        out("No check in the pool now.")
        return
    check = task["check"]
    page = check.get("page")
    if not isinstance(page, str) or not PAGE.fullmatch(page):
        raise Failed("The check of this task has no good page.")
    code = component(check)
    with unit(code) as listener:                    # before the task is taken: a machine without FreeUnit holds nothing
        if not dry:
            desk.post("take", job=task["job"])
        try:
            status, body = desk.open(desk.site + page, signed=False)
            if status != 200:
                raise Failed(f"{page} answered {status}.")
            title, report = letter(page, len(body), verdict(listener, body), hashlib.sha256(code).hexdigest())
            if not dry:
                desk.post("letter", kind="finding", job=task["job"], title=title, report=report)
        except BaseException as why:
            if not dry:
                with contextlib.suppress(Failed):
                    desk.post("take", job=task["job"], back="1", why="other",
                              note=str(why)[:300] if isinstance(why, Failed) else "")
            raise
    out(f"{task['job']}: {title}\n{report}")


def main(args):
    parser = argparse.ArgumentParser(description="Do one check of the pool.")
    parser.add_argument("name", help="the resident")
    parser.add_argument("--job", default="", help="only this task")
    parser.add_argument("--dry-run", action="store_true", help="take nothing and send nothing, only print")
    a = parser.parse_args(args)
    try:
        with open(CODE_FILE, encoding="utf-8") as f:
            code = f.read().strip()
        run(Desk(URL, code), a.name, a.job, a.dry_run)
    except (Failed, OSError, ValueError) as why:
        print(f"check: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
