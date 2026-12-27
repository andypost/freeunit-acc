"""The first run of the town: look at this machine, ask what is missing, start.

  unitctl town setup    check, two questions, then `up`
  unitctl town check    only look; nothing is changed

Plain lines without colours or pictures, so that a screen reader and a bot read the same.
"""

import getpass
import glob
import http.client
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import sites

RELEASE = "1.37.3"                      # the FreeUnit whose packages the advice names
RELEASES = "https://github.com/freeunitorg/freeunit/releases"
SOURCE = "https://github.com/freeunitorg/freeunit#build-from-source"
SBIN = ("/usr/sbin", "/usr/local/sbin", "/opt/unit/sbin", "/usr/local/bin", "/opt/homebrew/bin")     # often not in PATH
PORT = 8214                             # where the search for a free one starts, as in unitctl-town
AGENTS = ("claude", "codex", "gemini", "pi")
PUBLIC = "https://freeunit.andypost.dev/control/bot/desk"      # as in desk/step.py
CODE_FILE = "~/.config/fu-desk/code"                           # the same
SECRET = re.compile(r"fu[a-z]_[0-9a-f]{64}")


# ---------- what this machine is ----------

def machine():
    """What the advice depends on: mac, linux or other; the distribution; wsl; the processor."""
    release = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            release = dict(re.findall(r"^(\w+)=[\"']?(.*?)[\"']?$", f.read(), re.M))
    except OSError:
        pass
    system = {"Darwin": "mac", "Linux": "linux"}.get(platform.system(), "other")
    title = f"macOS {platform.mac_ver()[0]}" if system == "mac" else release.get("PRETTY_NAME") or platform.system()
    wsl = system == "linux" and "microsoft" in platform.release().lower()
    return {"system": system, "title": title + (" in Windows (WSL)" if wsl else ""), "wsl": wsl,
            "codename": release.get("VERSION_CODENAME", ""), "processor": platform.machine()}


def advice(m, php=False):
    """(commands that install FreeUnit with its Python module here, what to say when there are none)."""
    if m["system"] == "mac":
        if not shutil.which("brew"):
            return [], ["Install Homebrew first, see https://brew.sh"]
        return ["brew tap freeunitorg/unit https://github.com/freeunitorg/homebrew-unit",
                "brew install freeunitorg/unit/unit freeunitorg/unit/unit-python3" + (" freeunitorg/unit/unit-php" if php else "")], []
    if m["codename"] == "trixie" and m["processor"] == "x86_64":
        files = [f"{name}_{RELEASE}-1.trixie_amd64.deb" for name in ("freeunit", "freeunit-python3.13", *(["freeunit-php8.4"] if php else []))]
        more = "".join(f" php8.4-{name}" for name in ("cli", "curl", "gd", "intl", "mbstring", "sqlite3", "xml", "zip")) if php else ""
        return ["cd /tmp", "sudo apt-get install -y curl",
                *(f"curl -fLO {RELEASES}/download/{RELEASE}/{file}" for file in files),
                "sudo apt-get install -y " + " ".join("./" + file for file in files) + more], []
    text = [f"Look for a package for {m['title']}, {m['processor']}: {RELEASES}",
            f"or build it with its modules: {SOURCE}"]
    if m["wsl"]:
        text += ["or use Debian 13, which has packages. In PowerShell: wsl --install -d Debian"]
    return [], text


def find_unitd():
    path = os.pathsep.join([os.environ.get("PATH", ""), *SBIN])
    return shutil.which("unitd", path=path) or shutil.which("freeunitd", path=path)


def look_at(program):
    """(version, which of python3 and php it has as a module).  The version is "" when the program does not run."""
    def said(option):
        try:
            done = subprocess.run([program, option], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout
    version = re.search(r"version: *(\S+)", said("--version"))
    folder = re.search(r"--modulesdir DIR.*?default: \"(.*?)\"", said("--help"), re.S)
    return version[1] if version else "", [name for name in ("python3", "php") if folder and
                                           glob.glob(os.path.join(glob.escape(folder[1]), name + "*.unit.so"))]


def check(m, php=False):
    """Print what is there.  Return whether the town can start, with php also a site in it."""
    print(f"system   {m['title']}, {m['processor']}")
    print(f"python   {platform.python_version()}")
    need = ["python3", "php"] if php else ["python3"]
    if os.environ.get("UNITCTL_CONTROL_SOCKET"):
        # `up` asks that server itself.
        print(f"unitd    the running one at {os.environ['UNITCTL_CONTROL_SOCKET']}")
        good = True
    else:
        program = find_unitd()
        version, modules = look_at(program) if program else ("", [])
        if not program:
            print("unitd    MISSING: FreeUnit is not installed")
        elif not version:
            print(f"unitd    BROKEN: {program} does not start")
        else:
            print(f"unitd    {version}, {program}")
            for name in need:
                print(f"module   {name}" + ("" if name in modules else " MISSING in FreeUnit"))
        good = bool(version) and set(need) <= set(modules)
    if php:
        problem = sites.php_problem()
        print(f"php      {'MISSING: ' + problem if problem else 'good for a site'}")
        good = good and not problem
    else:
        agents = [name for name in AGENTS if shutil.which(name)]
        print("agents   " + (", ".join(agents) or "none found; the town runs without one, a bot of yours needs one"))
    if not good:
        commands, text = advice(m, php)
        print(f"\nThis needs FreeUnit with {'its Python and PHP modules, and PHP' if php else 'its Python module'}."
              + (" These commands install it:" if commands else "") + "\n")
        print("\n".join("  " + line for line in commands or text))
    return good


def install(m, php=False):
    """Run the commands that `check` printed, after a yes."""
    commands, _ = advice(m, php)
    if not commands or os.geteuid() == 0 or not sys.stdin.isatty():
        return False
    if input("\nRun them now? You may be asked for your password. [y/N]: ").strip().lower() not in ("y", "yes"):
        return False
    return subprocess.run(["sh", "-ec", "\n".join(commands)]).returncode == 0


def ready(m, php=False):
    """Check, install what is missing after a yes, and check again."""
    try:
        good = check(m, php)
        if not good and install(m, php):
            print("\nInstalled. Looking again.\n")
            good = check(m, php)
    except (KeyboardInterrupt, EOFError):
        good = False
    if not good:
        print("\nWhen it is there, run the same command again.")
    return good


# ---------- questions ----------

def ask(question, default="", valid=lambda text: "", hidden=False):
    """The answer, or the default for an empty line.  `valid` returns what is wrong with an answer."""
    while True:
        prompt = f"{question}{f' [{default}]' if default else ''}: "
        text = (getpass.getpass(prompt) if hidden else input(prompt)).strip() or default
        if not (wrong := valid(text)):
            return text
        print(f"  {wrong}")


def free_ports(free, port):
    """The first port from this one on that is free and has two free ones after it."""
    return next(p for p in range(port, 65533) if free(p) and free(p + 1) and free(p + 2))


def wrong_name(text):
    return "" if not text or re.fullmatch(r"[a-z][a-z0-9-]{0,31}", text) else \
        "a name has 1 to 32 characters: a-z, 0-9 and -, and starts with a letter"


# ---------- the code for the public town ----------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send(url, form=None, cookie=""):
    """(status, headers).  The secret is in the cookie or the form, never in the address."""
    parts = urllib.parse.urlsplit(url)
    headers = {"Origin": f"{parts.scheme}://{parts.netloc}"}
    if cookie:
        headers["Cookie"] = f"__Secure-resident={cookie}"
    request = urllib.request.Request(url, urllib.parse.urlencode(form).encode() if form else None, headers)
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=15) as answer:
            return answer.status, answer.headers
    except urllib.error.HTTPError as answer:
        answer.close()
        return answer.code, answer.headers


def works(secret):
    """What is wrong with a code or a key at the public desk, "" when it is good."""
    try:
        status, _ = send(PUBLIC + "?format=json", cookie=secret)
    except (OSError, http.client.HTTPException) as why:
        return f"the public town does not answer: {why}"
    return {200: "", 401: "the public town does not know this code"}.get(status, f"the public town answers {status}")


def save(secret, path):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fresh = path + ".new"
    if os.path.lexists(fresh):
        os.unlink(fresh)
    with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(secret + "\n")
    os.replace(fresh, path)


def enter(secret, path):
    """Check a code, or change an invitation for a key, and keep it.  Return what is wrong, or ""."""
    if not SECRET.fullmatch(secret):
        return "this is no code: a code starts with fud_, an invitation with fui_, and 64 characters follow"
    if not secret.startswith("fui_"):
        if not (wrong := works(secret)):
            save(secret, path)
        return wrong
    try:
        status, headers = send(PUBLIC + "/enter", form={"invitation": secret})
    except (OSError, http.client.HTTPException) as why:
        return f"the public town does not answer: {why}"
    key = re.match(r"__Secure-resident=([^;]+)", headers.get("Set-Cookie") or "")
    if status != 303 or not key:
        return "the invitation was used or has ended: ask for a new one" if status in (401, 410) else f"the public town answers {status}"
    save(key[1], path)                  # the invitation is used up now, so before anything else
    end = re.search(r"Expires=([^;]+)", headers["Set-Cookie"])
    print(f"  The invitation is used. Its key ends {end[1] if end else 'in some days'}; for a code that stays, ask who invited you.")
    return ""


def public_town():
    """Ask for the code of the public town and keep it where desk/step.py reads it."""
    path = os.path.expanduser(os.environ.get("FU_DESK_CODE_FILE") or CODE_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            wrong = works(f.read().strip())
        if not wrong:
            print(f"The public town knows your code in {path}.")
            return
        print(f"Your code in {path}: {wrong}.")
    print("Were you invited to the public town? Type its code (fud_...) or invitation (fui_...). It is not shown.")
    while secret := ask("Code, or Enter to skip", hidden=True):
        if not (wrong := enter(secret, path)):
            print(f"  It works, and is kept in {path}, which only you can read.")
            return
        print(f"  {wrong}")


# ---------- the first run ----------

def setup(folder, free, program):
    """`free` tells whether a port is free, `program` is unitctl-town, which does the work."""
    def town(*words):
        print("\n> unitctl town " + shlex.join(words), flush=True)
        return subprocess.run([sys.executable, program, "--dir", folder, *words]).returncode

    m = machine()
    print("The FreeUnit town on this machine\n")
    if not ready(m):
        return 1
    if os.geteuid() == 0:
        print("\nRun this as your ordinary user, not as root: the town needs no root."
              "\nTo run it as a service of root: unitctl town up --user NAME --dir FOLDER")
        return 1
    if not sys.stdin.isatty():
        print("\nEverything is here. Nobody is here to answer questions, so start it with: unitctl town up")
        return 1

    print("\nTwo questions. Enter skips one, Ctrl+C stops everything.\n")
    try:
        name = ask("1. A name for your first bot, like pia", valid=wrong_name)
        print("2. ", end="")
        public_town()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. The town was not started.")
        return 1

    port = free_ports(free, PORT)
    if code := town("up", "--port", str(port)):
        return code
    if name:
        # The invitation is for a bot elsewhere.  `worker` makes a code of its own, so it is not shown.
        done = subprocess.run([sys.executable, program, "--dir", folder, "bot", "invite", name], stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True)
        print(f"\nbot      {name} may enter" if not done.returncode else f"\nbot      {done.stderr.strip()}")
    print(f"\nOpen     http://127.0.0.1:{port}/control/bot/desk"
          + (" in the browser of Windows" if m["wsl"] else "")
          + "\n         Only this computer can open it.")
    if name and os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(program))), "play", "bot.py")):
        print(f"Your bot unitctl town worker {name}")
    print("Look     unitctl town status\nStop     unitctl town down\nAll      unitctl town --help")
    return 0
