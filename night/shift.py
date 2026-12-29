#!/usr/bin/env python3
"""The night shift: walks the way of a new player in a clean home, and puts a report on the board.

  shift.py run [--no-post]      build the town from its drafts, walk, write the report, post it
  shift.py post [FILE]          post a report that could not be posted, by default the newest one

The way: `unitctl town`, the download, the screen in a real browser without a window, the first "привет, мир".
No model is asked anywhere, so a run costs no tokens.  The report is plain Russian text, sent to the
desk as an ordinary letter of the resident NIGHT.

Everything is in $FU_NIGHT_DIR or ~/.local/share/fu-night.  The town under test has a home of its own there,
which is made new each time, so the town of whoever uses this computer is not touched.
See README.md for what has to be installed.
"""

import argparse
import contextlib
import glob
import importlib.util
import json
import os
import pty
import re
import resource
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.environ.get("FU_NIGHT_DIR") or os.path.expanduser("~/.local/share/fu-night")
GITHUB = "https://github.com/"
TOWN, UNITCTL = "andypost/freeunit-acc", "freeunitorg/unitctl"
# The drafts under test.  A branch that is gone from GitHub was merged, so it is left out.
DRAFTS = ("claude/project-thread-8yme0h", "claude/project-thread-5vp5w1")       # PR 35 on top of 34, PR 37
UNITCTL_DRAFT = "claude/project-thread-8yme0h"                                  # PR 12 of unitctl
CHECKS_DRAFT = "claude/project-thread-hlic11"                                   # PR 40: the page check
BOARD = os.environ.get("FU_DESK_URL", "")           # else the town that is open on one of these ports
BOARD_PORTS = (8214, *range(8230, 8240))            # of a town in FreeUnit, and of play.py alone
CODE_FILE = os.environ.get("FU_DESK_CODE_FILE", "")
NIGHT = "night"                                     # the resident that sends the report
PLAYER, GUEST = "nova", "lena"                      # the bot of the player, and one that comes by the command line
DESK_PORT = 8214                                    # of a town in FreeUnit
SIZE_MAX = 16 * 1024
REPORT_MAX, TITLE_MAX = 7900, 200                   # characters that the desk takes
WAIT = 30
STEPS = {
    "town": "Собрать город из черновиков",
    "install": "Команда unitctl town: вопрос и загрузка",
    "screen": "Экран игрока запустился и открыл браузер",
    "open": "Первая страница видна в браузере",
    "album": "Альбом из примера: новое название сохранилось само, прежнее вернулось",
    "streets": "Прогулка с запросом по пустым улицам, пять шагов",
    "whole": "Кнопка «Показать весь город»",
    "examples": "Кнопка «Позвать трёх ботов»: три бота сказали «Привет, мир!»",
    "hello": "Свой бот запущен со страницы и сказал «Привет, мир!»",
    "close": "Ctrl+C закрыл город и не оставил процессов",
}
AFTER = "Город переехал в FreeUnit (unitctl town up), боты игрока и терминала на одном экране"
PAGES = {"open": "первая страница", "album": "альбом", "streets": "пустые улицы", "whole": "весь город", "examples": "три бота", "hello": "свой бот"}
ROLES = "button|link|textbox|combobox|checkbox"


class Failed(Exception):
    """The text is for the report."""


# ---------- the town under test ----------

def tool(*words, cwd=None, env=None, most=900):
    """Run a tool and return what it prints."""
    try:
        done = subprocess.run(words, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=most)
    except (OSError, subprocess.TimeoutExpired) as why:
        raise Failed(f"{words[0]}: {why}") from None
    if done.returncode:
        raise Failed(f"{shlex.join(words[:3])}: {' '.join(done.stdout.split())[-300:]}")
    return done.stdout.strip()


class Source:
    """A clone of a repository in our folder."""

    def __init__(self, repository, folder, github=GITHUB):
        self.folder = folder
        if not os.path.isdir(folder):
            tool("git", "clone", "-q", "--no-checkout", github + repository, folder)
        self.git("fetch", "-q", "--prune", "origin")

    def git(self, *words):
        return tool("git", "-c", "user.name=night", "-c", "user.email=night@localhost", "-c", "commit.gpgsign=false", *words, cwd=self.folder)

    def has(self, branch):
        return bool(self.git("branch", "-r", "--list", f"origin/{branch}"))

    def tree(self, name, base, drafts=()):
        """A folder with the base and the drafts merged into it, and one line that says what it is."""
        place = f"{self.folder}-{name}"
        if not os.path.isdir(place):
            self.git("worktree", "add", "-q", "--detach", "--force", place, f"origin/{base}")
        git = lambda *words: tool("git", "-c", "user.name=night", "-c", "user.email=night@localhost", "-c", "commit.gpgsign=false", *words, cwd=place)  # noqa: E731
        git("checkout", "-q", "--force", "--detach", f"origin/{base}")
        made = [f"{base} {git('rev-parse', '--short', 'HEAD')}"]
        for draft in drafts:
            if not self.has(draft):
                made.append(f"{draft}: ветки нет, считаю влитой")
                continue
            try:
                git("merge", "-q", "--no-edit", f"origin/{draft}")
            except Failed:
                both = git("diff", "--name-only", "--diff-filter=U").split("\n")
                # Every draft adds its tests to the same place of the CI file, which is no part of the town.
                if not all(name.startswith(".github/") for name in both):
                    raise Failed(f"черновик {draft} не сливается с остальными: {', '.join(both)}") from None
                git("checkout", "--theirs", "--", *both)
                git("add", "--", *both)
                git("commit", "-q", "--no-edit")
            made.append(f"{draft} {git('rev-parse', '--short', f'origin/{draft}')}")
        return place, made


def build(folder):
    """The town, the tree with the page check, and unitctl, from their drafts."""
    town, unitctl = Source(TOWN, os.path.join(folder, "town")), Source(UNITCTL, os.path.join(folder, "unitctl"))
    place, made = town.tree("deploy", "deploy", DRAFTS)
    tool("git", "branch", "-f", "deploy", "HEAD", cwd=place)          # what the player's git clone asks for
    checks, _ = town.tree("checks", CHECKS_DRAFT if town.has(CHECKS_DRAFT) else "main")
    code, from_ = unitctl.tree("draft", UNITCTL_DRAFT if unitctl.has(UNITCTL_DRAFT) else "main")
    tool("cargo", "build", "-q", "--release", "--locked", "--bin", "unitctl", cwd=code)
    try:
        town.git("cat-file", "-e", "origin/deploy:town/unitctl-town")
        ready = True
    except Failed:
        ready = False
    return {"town": place, "checks": checks, "unitctl": os.path.join(code, "target", "release", "unitctl"),
            "made": [*made, "unitctl " + from_[0]], "ready": ready}


# ---------- the player at the terminal ----------

def free(port):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def fetch(url, form=None, headers=None):
    """(status, text) of an address on this computer or of the board."""
    parts = urllib.parse.urlsplit(url)
    headers = {"Origin": f"{parts.scheme}://{parts.netloc}", **(headers or {})}
    data = None if form is None else urllib.parse.urlencode(form).encode()
    local = [urllib.request.ProxyHandler({})] if parts.hostname in ("127.0.0.1", "localhost") else []

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        with urllib.request.build_opener(NoRedirect, *local).open(urllib.request.Request(url, data, headers), timeout=15) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as answer:
        with answer:
            return answer.code, answer.read().decode(errors="replace")


def until(what, ready, seconds=WAIT):
    """Wait for the first true value of ready()."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        with contextlib.suppress(OSError):
            if found := ready():
                return found
        time.sleep(0.1)
    raise Failed(f"не дождался за {seconds} с: {what}")


def new_home(folder, built):
    """The home of somebody who has only unitctl, git and Python.  Return its environment."""
    home = os.path.join(folder, "home")
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(os.path.join(home, "bin"))
    os.symlink(built["unitctl"], os.path.join(home, "bin", "unitctl"))
    browser = os.path.join(home, "bin", "browser")
    with open(browser, "w", encoding="utf-8") as f:
        f.write('#!/bin/sh\nprintf %s "$1" > "$HOME/opened"\n')
    os.chmod(browser, 0o755)
    # The drafts are not on GitHub as one branch: git takes them from our folder, the command stays the same.
    with open(os.path.join(home, ".gitconfig"), "w", encoding="utf-8") as f:
        f.write(f'[url "file://{built["town"]}"]\n\tinsteadOf = {GITHUB}{TOWN}\n')
    return {"HOME": home, "PATH": os.pathsep.join([os.path.join(home, "bin"), "/usr/local/bin", "/usr/bin", "/bin"]),
            "BROWSER": browser, "LANG": "C.UTF-8", "TERM": "dumb"}


class Terminal:
    """A program that believes that a person sits before it."""

    def __init__(self, words, env):
        self.text = ""
        self.pid, self.end = pty.fork()
        if not self.pid:
            os.chdir(env["HOME"])
            os.execvpe(words[0], words, env)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        with contextlib.suppress(OSError):          # the other side is closed
            while more := os.read(self.end, 4096):
                self.text += more.decode(errors="replace").replace("\r", "")

    def write(self, text):
        os.write(self.end, text.encode())

    def ended(self):
        with contextlib.suppress(ChildProcessError):
            return os.waitpid(self.pid, os.WNOHANG)[0] != 0
        return True

    def last(self):
        return " ".join(self.text.split())[-300:]

    def stop(self):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            if not self.ended():
                os.killpg(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)


def processes(home):
    """What still runs with this home."""
    found = []
    for path in glob.glob("/proc/[0-9]*/environ"):
        with contextlib.suppress(OSError), open(path, "rb") as f:
            if f"HOME={home}".encode() in f.read().split(b"\0"):
                found.append(int(path.split("/")[2]))
    return found


# ---------- the walk ----------

class Walk:
    """The steps in their order.  After the first one that fails, the others are not tried."""

    def __init__(self):
        self.steps, self.pages, self.sizes, self.errors = {}, [], {}, []
        self.wrong = []                             # what does not work beside the way
        self.after = None

    @contextlib.contextmanager
    def step(self, name):
        start = time.monotonic()
        why = ""
        try:
            yield
        except Failed as failed:
            why = str(failed)
            raise
        finally:
            self.steps[name] = (not why, time.monotonic() - start, why)

    def failed(self):
        return next((name for name in STEPS if name in self.steps and not self.steps[name][0]), None)


def walk(night, folder, built):
    env = new_home(folder, built)
    home = env["HOME"]
    terminal = Terminal(["unitctl", "town"], env)
    try:
        with night.step("install"):
            until("вопрос о загрузке", lambda: "Download it?" in terminal.text or terminal.ended())
            if "Download it?" not in terminal.text:
                raise Failed(f"команда кончилась без вопроса: {terminal.last()}")
            terminal.write("\n")
            until("загруженный город", lambda: os.path.isdir(os.path.join(home, ".local/share/fu-town-code")) or terminal.ended())
            if terminal.ended():
                raise Failed(f"команда кончилась: {terminal.last()}")
        with night.step("screen"):
            def opened():
                if terminal.ended():
                    raise Failed(f"команда кончилась: {terminal.last()}")
                with open(os.path.join(home, "opened"), encoding="utf-8") as f:
                    return f.read()

            url = until("браузер", opened)
            until(f"ответ {url}now", lambda: fetch(url + "now")[0] == 200)
        browse(night, folder, url)
        with night.step("close"):
            terminal.write("\x03")
            until("конец команды", terminal.ended)
            until("конец всех процессов города", lambda: not processes(home), 10)
        in_freeunit(night, env)
    finally:
        terminal.stop()
        for pid in processes(home):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def browse(night, folder, url):
    """The steps in the browser, which walk.js does."""
    pages = os.path.join(folder, "pages")
    shutil.rmtree(pages, ignore_errors=True)
    os.makedirs(pages)
    try:
        tool("node", os.path.join(HERE, "walk.js"), url, pages, PLAYER, most=300)
        with open(os.path.join(pages, "result.json"), encoding="utf-8") as f:
            found = json.load(f)
    except (Failed, OSError) as why:
        night.steps["open"] = (False, 0, f"браузер не прошёл путь: {why}")
        raise Failed("browser") from None
    night.pages, night.sizes, night.errors = found["pages"], found["sizes"], found["errors"]
    for one in found["steps"]:
        night.steps[one["name"]] = (one["ok"], one["seconds"], one.get("why", ""))
    if night.failed():
        raise Failed("browser")


def in_freeunit(night, env):
    """Not on the way to the first hello: the same town in FreeUnit, with the bot of the player and a new one."""
    unitd = os.environ.get("FU_UNITD") or shutil.which("freeunitd") or shutil.which("unitd")
    if not unitd:
        night.after = (None, "нет FreeUnit с модулем Python")
        return
    port = next(p for p in range(DESK_PORT, 65534) if free(p) and free(p + 1))
    # subprocess looks for the program in our PATH, not in the one of the player.
    program = os.path.join(env["HOME"], "bin", "unitctl")
    town = lambda *words: tool(program, "town", *words, env=env, most=60)  # noqa: E731
    try:
        town("up", "--port", str(port), "--unitd", unitd)
    except Failed as why:
        night.after = (None, f"unitctl town up не запустился: {why}")
        return
    try:
        town("bot", "invite", GUEST)
        said = ""
        try:                                        # --once ends when it has no task; without an answer it goes on for ever
            said = subprocess.run([program, "town", "worker", GUEST, "--once"], env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8).stdout.decode()
        except subprocess.TimeoutExpired as late:
            said = (late.stdout or b"").decode()
        if "стол не отвечает" in said:
            night.wrong.append("Бот после unitctl town bot invite и unitctl town worker не получает заданий: "
                               + said[said.index("стол не отвечает"):].split("\n")[0] + ".")
        status, state = fetch(f"http://127.0.0.1:{port}/state")
        there = {b["name"] for b in json.loads(state)["bots"]} if status == 200 else set()
        lost = [name for name in (PLAYER, GUEST) if name not in there]
        why = f"экран на 127.0.0.1:{port} отвечает {status}" if status != 200 else f"на экране нет: {', '.join(lost)}"
        night.after = (not lost, why if lost else "")
    except (Failed, OSError, ValueError) as why:
        night.after = (False, str(why))
    finally:
        with contextlib.suppress(Failed):
            town("down")


# ---------- the pages ----------

def rules(checks, pages, folder):
    """{page: broken rules} from the component of PR 40, in a FreeUnit of its own."""
    code = os.path.join(checks, "checks", "page")
    tool("cargo", "build", "-q", "--release", "--locked", "--target", "wasm32-wasip2", cwd=code)
    sys.path.insert(0, os.path.join(checks, "desk"))        # check.py takes step.py from there
    spec = importlib.util.spec_from_file_location("check", os.path.join(checks, "desk", "check.py"))
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    found = {}
    try:
        with open(os.path.join(code, "target", "wasm32-wasip2", "release", "page_check.wasm"), "rb") as f, check.unit(f.read()) as listener:
            for page in pages:
                with open(os.path.join(folder, "pages", page["name"] + ".html"), "rb") as sent:
                    found[page["name"]] = [text for _, text, ok in check.verdict(listener, sent.read()) if not ok]
    except check.Failed as why:
        raise Failed(str(why)) from None
    return found


def heard_problems(page):
    """What is wrong for a screen reader, from the tree that the browser gives to it."""
    wrong = []
    if nameless := re.findall(rf"^\s*- ({ROLES})(?=:|\s*$| \[)", page["heard"], re.M):
        wrong.append(f"без имени: {', '.join(sorted(set(nameless)))}, всего {len(nameless)}")
    levels = [int(n) for n in re.findall(r"^\s*- heading .*?\[level=(\d)\]", page["heard"], re.M)]
    if levels[:1] != [1] or any(b > a + 1 for a, b in zip(levels, levels[1:])):
        wrong.append(f"уровни заголовков идут не по порядку: {levels}")
    names = re.findall(r'^\s*- button "(.*?)"', page["heard"], re.M)
    if twice := sorted({n for n in names if names.count(n) > 1}):
        wrong.append(f"одинаковые кнопки: {', '.join(twice)}")
    if page["reached"] < page["controls"]:
        wrong.append(f"клавиша Tab доходит до {page['reached']} из {page['controls']} полей, кнопок и ссылок")
    return wrong


# ---------- the report ----------

def report(night, about):
    """(title, text).  Plain lines, headings in capitals, no tables: it is read aloud and with curl."""
    failed = night.failed()
    names = list(STEPS)
    wrong = []
    for page in night.pages:
        name = PAGES.get(page["name"], page["name"])
        wrong += [f"Страница «{name}», для диктора: {text}." for text in heard_problems(page)]
        wrong += [f"Страница «{name}», правило не выполнено: {text}." for text in (about["rules"] or {}).get(page["name"], [])]
    wrong += [f"Ответ {path} больше 16 КБ: {size} байт." for path, size in sorted(night.sizes.items()) if size > SIZE_MAX]
    wrong += [f"Ошибка в браузере: {text[:200]}" for text in dict.fromkeys(night.errors)]
    if night.after and night.after[0] is False:
        wrong.append(f"{AFTER}: не проходит. {night.after[1]}.")
    wrong += night.wrong
    if failed:
        title = f"Ночная смена: упал шаг {names.index(failed) + 1} из {len(names)}, {STEPS[failed]}"
    else:
        title = f"Ночная смена: путь игрока пройден, шагов {len(names)}, замечаний {len(wrong)}"

    lines = [title, "", about["when"], "", "ШАГИ"]
    for number, name in enumerate(names, 1):
        if name not in night.steps:
            state = "не дошли"
        else:
            ok, seconds, why = night.steps[name]
            state = f"прошёл, {seconds:.1f} с".replace(".", ",") if ok else f"УПАЛ. {why}"
        lines.append(f"{number}. {STEPS[name]}: {state}")
    if night.after:
        lines.append(f"Дальше по пути. {AFTER}: " + {True: "да", False: "НЕТ", None: f"не проверено, {night.after[1]}"}[night.after[0]])

    lines += ["", "ЗАМЕЧАНИЯ", *(wrong or ["Нет."])]
    if night.sizes:
        lines += ["", "ВЛЕЗАЕТ ЛИ В 16 КБ (16384 байта, без заголовков)",
                  *(f"{path}: {'да' if size <= SIZE_MAX else 'НЕТ'}, {size} байт" for path, size in sorted(night.sizes.items()))]
    if night.pages:
        lines += ["", "ЧИТАЕТСЯ ЛИ ЭКРАННЫМ ДИКТОРОМ",
                  "Смотрел дерево доступности браузера и клавишу Tab. Живой диктор не запускался."]
        for page in night.pages:
            bad = heard_problems(page)
            lines.append(f"{PAGES.get(page['name'], page['name'])}: {'НЕТ, см. замечания' if bad else 'да'}, "
                         f"Tab доходит до {page['reached']} из {page['controls']}")
        if about["rules"] is None:
            lines.append(f"Проверка страниц на Wasm не запускалась: {about['no_rules']}")
        else:
            broken = sum(map(len, about["rules"].values()))
            lines.append(f"Проверка страниц на Wasm (PR 40), страниц {len(about['rules'])}: " + ("все правила выполнены" if not broken else f"нарушений {broken}"))
    lines += ["", "ЧТО СОБРАНО", *about["made"]]
    if about["ready"] is False:
        lines.append("У настоящего игрока unitctl town сегодня не сработает: в ветке deploy ещё нет town/unitctl-town.")
    lines += ["", "РАСХОД", about["cost"]]
    if night.pages:
        page = night.pages[-1]
        lines += ["", f"ЧТО ВИДНО НА СТРАНИЦЕ «{PAGES.get(page['name'], page['name'])}»",
                  *(line.strip() for line in page["text"].split("\n") if line.strip())]
    text = "\n".join(lines)
    if len(text) > REPORT_MAX:
        text = text[:REPORT_MAX - 40].rpartition("\n")[0] + "\nДальше не поместилось."
    return title[:TITLE_MAX], text


# ---------- the board ----------

def board():
    """(address of the desk, file with the code of NIGHT there)."""
    if BOARD:
        return BOARD, CODE_FILE
    for port in BOARD_PORTS:
        with contextlib.suppress(OSError):
            site = f"http://127.0.0.1:{port}"
            folder = re.search(r"^Папка: (.+)$", fetch(site + "/now")[1], re.M)
            if folder:
                path = os.path.join(folder[1], "codes", NIGHT)
                if not os.path.exists(path):        # the screen makes the resident and its code
                    fetch(site + "/bots", {"name": NIGHT, "how": "terminal"})
                return site + "/control/bot/desk", path
    raise Failed("на этом компьютере не открыт ни один город")


def post(text):
    """Send the report as a letter to the desk and return its address.  Failed when there is no desk or it says no."""
    url, path = board()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost"):
        raise Failed("код жителя уходит только по https или на этот компьютер")
    try:
        with open(path, encoding="utf-8") as f:
            cookie = f"__Secure-resident={f.read().strip()}"
        status, page = fetch(url + "/letter", {"kind": "finding", "title": text.split("\n", 1)[0][:TITLE_MAX], "report": text}, {"Cookie": cookie})
    except OSError as why:
        raise Failed(f"доска {url} не отвечает или нет кода: {why}") from None
    if status != 303:
        said = re.search(r"<strong>(.*?)</strong>", page, re.S)
        raise Failed(f"доска ответила {status}: {said[1] if said else ''}")
    return url


# ---------- commands ----------

def used():
    """Seconds of the processor that our programs took."""
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return children.ru_utime + children.ru_stime


def run(folder):
    """The whole shift.  Return the walk, the title and the text."""
    os.makedirs(folder, exist_ok=True)
    night, started, start = Walk(), time.strftime("%d.%m.%Y %H:%M"), time.monotonic()
    about = {"rules": None, "no_rules": "до страниц не дошли", "made": ["Собрать не вышло."], "ready": None}
    built = None
    with contextlib.suppress(Failed):               # the step has kept the reason
        with night.step("town"):
            built = build(folder)
        about.update(made=built["made"], ready=built["ready"])
        walk(night, folder, built)
    if night.pages:
        try:
            about["rules"] = rules(built["checks"], night.pages, folder)
        except (Failed, OSError) as why:
            about["no_rules"] = str(why)
    system = tool("uname", "-sm")
    about["when"] = f"Начало {started}, {system}, {'root' if os.geteuid() == 0 else 'обычный пользователь'}, новый пустой дом."
    about["cost"] = f"Всего {time.monotonic() - start:.0f} с, процессор {used():.0f} с, модель не вызывалась, токенов 0."
    return night, *report(night, about)


def main(args):
    parser = argparse.ArgumentParser(description="The way of a new player, walked every night.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run").add_argument("--no-post", action="store_true", help="only write the report")
    commands.add_parser("post").add_argument("file", nargs="?")
    a = parser.parse_args(args)
    reports = os.path.join(FOLDER, "reports")
    if a.command == "post":
        path = a.file or max(glob.glob(os.path.join(reports, "*.txt")), default=None)
        if not path:
            sys.exit("night: there is no report yet")
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
        good = True
    else:
        night, _, text = run(FOLDER)
        good = not night.failed()
        os.makedirs(reports, exist_ok=True)
        path = os.path.join(reports, time.strftime("%Y-%m-%d-%H%M%S.txt"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(text)
        print(f"\nОтчёт: {path}\nСнимки страниц: {os.path.join(FOLDER, 'pages')}")
        if a.no_post:
            return 0 if good else 1
    try:
        print(f"Отчёт на доске: {post(text)}")
    except Failed as why:
        print(f"night: отчёт не на доске, {why}. Позже: shift.py post", file=sys.stderr)
        return 2
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
