#!/usr/bin/env python3
"""The first screen of a player: a desk of the town on this computer, and a page to watch the bots.

  python3 play/play.py [--port 8230] [--folder ~/.local/share/fu-play]

It serves the real desk (desk/desk.py) with a database and tasks of its own, only on 127.0.0.1, so whoever
uses this computer is the owner here.  Of the town on the internet it only reads the open board (pulse.py).
bot.py is the resident.

FreeUnit can run it too, as a Python application, module "play", one process with a few threads: then
"application" below is the town of FU_PLAY_FOLDER at http://127.0.0.1:FU_PLAY_PORT/, and CONTROL_BOT_DB,
DESK_JOBS and DESK_TASKS name its files as for the desk.  It takes the place of the desk, not a place beside it.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import closing, contextmanager
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[1:1] = [HERE, os.path.join(HERE, "..", "desk"), os.path.join(HERE, "..", "town")]
import album  # noqa: E402
import album_page  # noqa: E402
import bot  # noqa: E402
import bots  # noqa: E402
import desk  # noqa: E402
import duel  # noqa: E402
import hall  # noqa: E402
import hall_page  # noqa: E402
import meter  # noqa: E402
import meter_page  # noqa: E402
import post  # noqa: E402
import post_page  # noqa: E402
import money_page  # noqa: E402
import news  # noqa: E402
import pulse  # noqa: E402
import reputation  # noqa: E402
import screen  # noqa: E402
import series  # noqa: E402
import weather  # noqa: E402
import spend  # noqa: E402
import streets  # noqa: E402
import think  # noqa: E402
import watch  # noqa: E402

PORT = 8230
PULSE = "https://freeunit.andypost.dev/control/bot/town.json"
BOT = os.path.join(HERE, "bot.py")
# Inside FreeUnit sys.executable can be unitd.
PYTHON = sys.executable if os.path.basename(sys.executable or "").startswith("python") else shutil.which("python3") or "python3"
SHOWN = 15                                          # moves that are read for one page; fewer may fit
# The same step of a bot again and again is one line: the last one, how often and since when.  Only another event
# of the same bot ends such a run.  Letters, answers and tasks are never put together, and no row is changed.
RUNS = """WITH marked AS (
    SELECT n, name, time, what = 'step' AND (what, kind, text, task) IS
        (lag(what) OVER own, lag(kind) OVER own, lag(text) OVER own, lag(task) OVER own) AS again
    FROM moves WINDOW own AS (PARTITION BY name ORDER BY n)),
numbered AS (SELECT n, name, time, sum(NOT again) OVER (PARTITION BY name ORDER BY n) AS run FROM marked),
runs AS (SELECT max(n) AS last, min(n) AS first, min(time) AS since, count(*) AS times FROM numbered GROUP BY name, run)
"""
ONLINE, BUSY = 20, 400                              # seconds without a word: a free bot is away, one with a task is lost
BODY_MAX = 100_000
WAITERS = 2                                         # readers of the events that may wait, of the 4 threads under FreeUnit
EXAMPLES = ("ada", "bob", "eva")                    # the bots of the button "three bots"
# None of them may run a command or read a file: a task is a stranger's text, and the codes of all bots are files here.
BRAINS = {"claude": 'claude -p --tools "" --strict-mcp-config',
          "codex": "codex exec --skip-git-repo-check --ephemeral --ignore-user-config --sandbox read-only --disable shell_tool -",
          "pi": "pi -p --no-session --no-tools"}
PURPOSE = "берёт задания с доски"
# A free model with the key of the player.  think.py reads the key itself, so it is on no command line.
BRAINS.update({name: shlex.join([PYTHON, os.path.join(HERE, "think.py"), name]) for name in think.SERVICES})
FIRST = ("Объясни проще одно сообщение", "Перепиши для человека без опыта, двумя или тремя короткими предложениями: "
         "«Порт 8230 уже занят другой программой. Укажите другой порт ключом --port.»")
RULES = "Не пиши в отчёт ключи и личные данные."
STARTER = {
    "hello": ("Передай привет миру", "Поздоровайся с миром от своего имени."),
    "clock": ("Узнай, который час", "Скажи, сколько времени на твоих часах."),
    "machine": ("Осмотрись", "Скажи, на какой системе ты работаешь."),
    "dice": ("Брось кубик", "Назови случайное число от 1 до 6."),
    "letters": ("Посчитай буквы", "Сколько букв в слове FreeUnit?"),
    "mirror": ("Прочитай наоборот", "Напиши слово FreeUnit задом наперёд."),
}


class Refused(Exception):
    """The text is for the player."""


def save(path, value):
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(path + ".new", path)


class Game:
    def __init__(self, folder, port, source="", files=None):
        """files: DB, JOBS and TASKS of a town that has them elsewhere; else they are in the folder."""
        self.pulse, self.paper = pulse.Pulse(source), news.News()
        self.folder, self.port = os.path.abspath(folder), port
        self.codes = os.path.join(self.folder, "codes")
        os.makedirs(self.codes, mode=0o700, exist_ok=True)
        files = files or {}
        bots.DB = files.get("DB") or os.path.join(self.folder, "bots.db")
        desk.JOBS = files.get("JOBS") or os.path.join(self.folder, "jobs.json")
        desk.TASKS = files.get("TASKS") or os.path.join(self.folder, "tasks.json")
        desk.SITE = f"127.0.0.1:{port}"
        desk.SEE_ALL, desk.waiters = True, threading.Semaphore(WAITERS)
        self.lock = threading.RLock()               # of the two files and of self.running; before the database, never after it
        self.contact = {}                           # name: when it last asked the desk for anything
        self.told = {}                              # service: what the last check of its key said
        self.running = {}                           # name: the process of a bot that this server started
        if not os.path.exists(desk.JOBS):
            save(desk.JOBS, {"rules": RULES, "bots": {}})
        if not os.path.exists(desk.TASKS):
            save(desk.TASKS, {"tasks": []})
        if not desk.tasks():
            self.new_round()
        self.duels = duel.Duels(self.folder, BRAINS, save, Refused)
        self.meter = meter.Meter(self.folder)
        self.album = album.Album(self.folder)

    # ---------- what the player does ----------

    def brain_here(self, name):
        """Whether the program is on this computer, or the key of a free model."""
        return bool(think.key_of(name)) if name in think.SERVICES else shutil.which(name) is not None

    def new_key(self, service, form):
        """Try the key and keep it, or remove it.  It never goes into a message, a page or the folder of the town."""
        if form.get("drop") == "1":
            think.forget(service)
            self.told[service] = "Ключ убран с этого компьютера. Чтобы он совсем перестал работать, удалите его и на сайте сервиса."
            return
        key = form.get("key", "").strip()
        try:
            self.told[service] = think.check(service, key)
            think.keep(service, key)
        except think.Refused as why:
            raise Refused(str(why)) from None

    def first(self, service, name):
        """Start a unit with a free model, and a small task for it."""
        if not self.brain_here(service):
            raise Refused("Сначала вставьте ключ.")
        self.start(name, service)
        free = {t["title"] for t in self.state()["tasks"] if t["state"] == "free"}
        if FIRST[0] not in free:
            self.new_task(*FIRST)

    def add_tasks(self, make):
        with self.lock:
            with open(desk.TASKS, encoding="utf-8") as f:
                file = json.load(f)
            tasks = file["tasks"]
            number = 1 + max([int(n[1]) for t in tasks if (n := re.fullmatch(r"(?:play-[a-z]+|own)-([0-9]+)", t["id"]))], default=0)
            tasks += [{"id": id_, "title": title, "do": do, "minutes": 5, "done_when": "Отчёт отправлен.", "one": True}
                      for id_, title, do in make(number)]
            save(desk.TASKS, file)

    def new_round(self):
        self.add_tasks(lambda n: [(f"play-{kind}-{n}", *text) for kind, text in STARTER.items()])

    def fit_task(self, title, do):
        title, do = " ".join(title.split()), do.strip()
        if not title or len(title) > desk.TEXT_MAX or len(do) > desk.REPORT_MAX:
            raise Refused("Нужно короткое название задания, до 200 знаков.")
        return title, do or title

    def new_task(self, title, do):
        title, do = self.fit_task(title, do)
        self.add_tasks(lambda n: [(f"own-{n}", title, do)])

    @contextmanager
    def open_hall(self):
        """The town hall for the owner: its tables and whose each unit is.  What the desk refuses, the page says."""
        with self.lock:
            who = hall.people()
            with closing(desk.database()) as db:
                hall.tables(db)
                try:
                    yield db, who
                except desk.Refused as why:
                    raise Refused(f"Стол не принял: {why}") from None
                db.execute("COMMIT")

    def in_hall(self, what, form):
        """What the owner does in the hall.  Return the address to go to, or None."""
        with self.open_hall() as (db, who):
            if what == "propose":
                return "/hall/" + hall.propose(db, who, hall.OWNER, form)[5:]
            if what == "vote":
                hall.vote(db, hall.OWNER, {k: form[k] for k in ("id", "back", "why") if k in form})
                return "/hall#list"
            if what == "ask":
                hall.ask(db, form.get("what", ""))
                return "/hall"
            row = hall.one(db, hall.number_of(form.get("id")))
            if what == "decline":
                hall.close(db, row, "declined", "decline", form.get("answer", ""))
                return "/hall"
            if what == "choose":                    # the text of the form, which the owner had before the eyes
                title, do = self.fit_task(form.get("title", ""), form.get("do", ""))
                hall.close(db, row, "chosen", "choose")
                self.add_tasks(lambda n: [(f"hall-{row['id']}", title, do)])
                return "/#todo"
        return None

    def letters(self, start=0, notice="", form=None):
        """All personal letters of the town.  Those to the owner count as read once they were on the page."""
        who, kinds = post.people(), {name: u["kind"] for name, u in desk.units().items()}
        with post.database() as db:
            rows, following = post.everything(db, start)
            text = post_page.letters(who, kinds, rows, following, post.stopped(db), post.blocked_by(db, post.OWNER), start, notice, form)
        return text

    def write(self, form):
        """What the owner does with personal letters."""
        try:
            with post.database() as db:
                if form.get("stop") in ("0", "1"):
                    post.stop(db, form["stop"] == "1")
                else:
                    post.act(db, post.people(), post.OWNER, form)
        except desk.Refused as why:
            raise Refused(f"Письмо не принято: {why}") from None
        return "/post"

    def new_bot(self, name, **card):
        """The bot and its code; card is what is known of the unit, see desk.units().  A bot that is here already keeps its code."""
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
            raise Refused("Имя юнита: латинские буквы a-z, цифры и дефис, первая буква. Например, muse.")
        with self.lock:
            path = os.path.join(self.codes, name)
            if not os.path.exists(path):
                # The owner may have invited it already.  A new code would shut out who uses the present one.
                with closing(bots.database()) as db:
                    there = db.execute("SELECT codes.code FROM contributors LEFT JOIN codes USING (invite) WHERE name = ?", (name,)).fetchone()
                    db.execute("COMMIT")
                if there and there["code"]:
                    raise Refused(f"Юнит {name} уже есть в этом городе, и его код хранится не здесь. Выберите другое имя.")
                if not there:
                    self.owner("bots.py", "invite", name, "999d")
                code = self.owner("desk.py", "code", name)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(code)
            with open(desk.JOBS, encoding="utf-8") as f:
                jobs = json.load(f)
            before = json.dumps(jobs)
            jobs["bots"].setdefault(name, [])       # no list of its own: it lives from the pool
            if card:                                # what the owner wrote there stays, like the purpose
                unit = jobs.setdefault("units", {}).setdefault(name, {})
                unit.update({"purpose": PURPOSE, **unit, **card})
            if json.dumps(jobs) != before:
                save(desk.JOBS, jobs)

    def owner(self, program, *args):
        """A command of the owner of the desk, as on the server.  Return what it prints."""
        env = {**os.environ, "CONTROL_BOT_DB": bots.DB, "DESK_JOBS": desk.JOBS, "DESK_TASKS": desk.TASKS}
        run = subprocess.run([PYTHON, os.path.join(HERE, "..", "desk", program), *args], env=env, capture_output=True, text=True)
        if run.returncode:
            raise Refused(f"Стол не принял имя {args[1]}: {run.stderr.strip()}")
        return run.stdout

    def command(self, name, python="python3"):
        args = [python, BOT, name]
        if self.port != PORT:
            args += ["--url", f"http://127.0.0.1:{self.port}/control/bot/desk"]
        if self.folder != bot.FOLDER:
            args += ["--code-file", os.path.join(self.codes, name)]
        return args

    def start(self, name, brain=""):
        """Run the bot here, so that nobody needs a terminal.  Only the commands of BRAINS, never one from the page."""
        if brain and (brain not in BRAINS or not self.brain_here(brain)):
            if brain in think.SERVICES:
                raise Refused(f"Для {think.SERVICES[brain]['title']} ещё нет ключа. Вставьте его на странице «Бесплатная модель».")
            raise Refused("Программы для этой модели на компьютере нет. Поставьте её или выберите «Никто».")
        self.new_bot(name, kind="agent" if brain else "script", runs="computer")
        self.reap()
        with self.lock:
            if name in self.running and self.running[name].poll() is None:
                raise Refused(f"{name} уже работает. Сначала остановите его.")
            self.running[name] = subprocess.Popen(self.command(name, PYTHON) + ["--with", str(os.getpid())] + (["--run", BRAINS[brain]] if brain else []),
                                                  stdin=subprocess.DEVNULL)
        desk.unit_moves(name, "start", "owner")

    def reap(self):
        """Tell the town of bots that ended by themselves."""
        with self.lock:
            gone = {name: run.returncode for name, run in self.running.items() if run.poll() is not None}
            for name in gone:
                del self.running[name]
        for name, status in gone.items():
            desk.unit_moves(name, "stop", "failed" if status else "done")

    def look(self):
        """What the town sees now and then without being asked: its bots and its sites."""
        self.reap()
        took = {}
        desk.events.states("sites", watch.sites(self.folder, took))
        self.meter.took = took

    def keep(self):
        """Look and measure from now on, beside the server."""
        watch.keep(self.look)
        watch.keep(self.meter.look, meter.EVERY)

    def stop(self, names):
        """Stop bots that run here.  A bot gives its task back; the rest is for one that could not."""
        self.reap()
        with self.lock:
            gone = {name: self.running.pop(name) for name in names if name in self.running}
        for run in gone.values():
            run.terminate()
        for run in gone.values():
            try:
                run.wait(10)
            except subprocess.TimeoutExpired:
                run.kill()
                run.wait()
        with closing(desk.database()) as db:
            for name in gone:
                for task in desk.taken(db, name):
                    desk.take_one(db, name, task, {"back": "1", "why": "other"})
                self.contact.pop(name, None)
            db.execute("COMMIT")
        for name in gone:
            desk.unit_moves(name, "stop", "owner")

    def runs(self, name):
        return name in self.running and self.running[name].poll() is None

    def settle(self, number, good, branch=None, weight=None):
        """The player reads a report.  Accepted: it stays closed.  Sent back: the task is free again.

        branch and weight: what it is about and how hard it was, for the reputation of the unit."""
        with closing(desk.database()) as db:
            letter = db.execute("UPDATE letters SET state = ?, branch = ?, weight = ? WHERE id = ? AND state = 'waiting' RETURNING *",
                                ("accepted" if good else "refused", branch, weight if good else None, number)).fetchone()
            if letter is None:
                raise Refused("На этот отчёт уже ответили.")
            desk.move(db, "accept" if good else "refuse", letter["name"], letter["task"], letter=number)
            db.execute("COMMIT")

    def on_page(self, form):
        """What the owner does with the own page.  Every button also brings the words of the page along."""
        what, _, name = form.get("do", "save").partition(" ")
        if what == "all":
            self.album.mark(all=True)
            return "/"
        if what in ("example", "about", "new"):
            self.album.start(what)
            return "/page" + ("?said=new" if what == "new" else "")
        if what not in ("save", "auto", "drop", "back", "forward", "later", "forget"):
            return None
        self.album.edit(form)
        if what == "drop":
            self.album.drop(name)
        elif what in ("back", "forward"):
            self.album.move(-1 if what == "back" else 1)
        elif what == "forget":
            self.album.forget()
        elif what == "later":
            self.album.mark(later=True)
            return "/"
        start = form.get("from", "0")
        return "/page?" + urlencode({"from": start if start.isdigit() else 0, **({"said": what} if what in album_page.SAID else {})})

    def simple(self):
        """Whether the first page is only the house: nobody but Ada was here, there are no sites, and the owner did not ask for more."""
        if self.album.whole_town() or desk.job_file()["bots"] or watch.there(self.folder):
            return False
        with closing(desk.database()) as db:
            busy = db.execute("SELECT 1 FROM moves LIMIT 1").fetchone()
            db.execute("COMMIT")
        return busy is None

    def own_page(self, start=0, notice="", form=None):
        found = self.album.now()
        return album_page.edit(found, start, notice, form, self.simple()) if found else album_page.start(notice, self.simple())

    # ---------- what the player sees ----------

    def news(self, opened=False, asked=False):
        """The morning news.  opened: a person opened the page; asked: gather them now."""
        titles = {**{i: t["title"] for i, t in desk.tasks().items()}, **{j["id"]: j["title"] for jobs in desk.job_file()["bots"].values() for j in jobs}}
        return self.paper.now(titles, self.folder, opened, asked)

    def state(self, before=0, opened=False):
        """Everything of the page.  before: only moves with a smaller number."""
        file, now = desk.job_file(), time.time()
        pool = desk.pool()
        titles = {**{i: t["title"] for i, t in desk.tasks().items()}, **{j["id"]: j["title"] for jobs in file["bots"].values() for j in jobs}}
        with closing(desk.database()) as db:
            hall.tables(db)
            titles = {**hall.titles(db), **titles}
            proposals = db.execute("SELECT count(*) FROM proposals WHERE state = 'open'").fetchone()[0]
            held = db.execute("SELECT task, name FROM takes WHERE end IS NULL ORDER BY id DESC").fetchall()
            closed = {r["task"]: r["name"] for r in db.execute(
                "SELECT takes.task, takes.name FROM takes JOIN letters ON letters.id = letter WHERE state != 'refused'")}
            sent = {r["name"]: r["n"] for r in db.execute("SELECT name, count(*) AS n FROM letters WHERE state != 'refused' GROUP BY name")}
            moves = [{"n": r["n"], "at": int(r["time"]), "what": r["what"], "bot": r["name"], "kind": r["kind"], "to": r["peer"],
                      "task": titles.get(r["task"], r["task"]), "text": r["said"] or r["text"], "letter": r["letter"],
                      "times": r["times"], "since": int(r["since"]), "first": r["first"],
                      "long": (r["report"] or "") not in ("", r["said"], bot.signed(r["said"] or "", r["task"])), "waits": r["what"] == "send" and r["state"] == "waiting"}
                     for r in db.execute(RUNS + "SELECT moves.*, times, first, since, report, state, coalesce(letters.text, notes.text) AS said "
                                         "FROM runs JOIN moves ON moves.n = last LEFT JOIN letters ON letters.id = moves.letter LEFT JOIN notes ON notes.id = moves.note "
                                         "WHERE ? = 0 OR last < ? ORDER BY last DESC LIMIT ?", (before, before, SHOWN + 1))]
            # A unit that put its task back because of its limit or its key, and then said what it waits for.
            waits = {r["name"]: r["text"] for r in db.execute(
                "SELECT name, text FROM (SELECT name, what, kind, text, lag(what) OVER own AS last, lag(kind) OVER own AS why, "
                "row_number() OVER (PARTITION BY name ORDER BY n DESC) AS place FROM moves WHERE what NOT IN ('accept', 'refuse', 'note') "
                "WINDOW own AS (PARTITION BY name ORDER BY n)) WHERE place = 1 AND what = 'step' AND kind = 'wait' AND last = 'back' AND why IN ('limit', 'access')")}
            spoke = {r["name"] for r in db.execute("SELECT DISTINCT name FROM moves WHERE what NOT IN ('accept', 'refuse', 'note')")}
            db.execute("COMMIT")
        holders = {r["task"]: r["name"] for r in held}
        tasks = [{"title": t["title"], "state": "done" if i in closed else "taken" if i in holders else "free",
                  "bot": closed.get(i) or holders.get(i, ""), "starter": bool(bot.STARTER.fullmatch(i))} for i, t in pool.items()]
        holding = {r["name"]: titles.get(r["task"], r["task"]) for r in held}
        found = []
        for name in file["bots"]:
            task, seen = holding.get(name, ""), self.contact.get(name)
            here = seen is not None and now - seen < (BUSY if task else ONLINE)
            wait = waits.get(name, "") if here and not task else ""
            found.append({"name": name, "state": "waits" if wait else ("works" if here else "lost") if task else "ready" if here else "new" if seen is None and name not in sent and name not in spoke else "away",
                          "task": task, "waits_for": wait, "sent": sent.get(name, 0), "runs": self.runs(name), "command": shlex.join(self.command(name))})
        found.sort(key=lambda b: ("works", "waits", "ready", "lost", "new", "away").index(b["state"]))
        return {"folder": self.folder, "proposals": proposals, "post": post.waiting(post.OWNER), "over": money_page.over(spend.known()), "bots": found, "tasks": [t for t in tasks if t["state"] != "done"] + [t for t in reversed(tasks) if t["state"] == "done"],
                "duels": self.duels.waiting(), "ops": self.pulse.now(), "weather": weather.look(self.folder), "sites": desk.events.read(source="sites")["events"][::-1], "moves": moves[:SHOWN], "more": len(moves) > SHOWN, "examples": any(map(self.runs, EXAMPLES)),
                "local": {b["name"] for b in found if os.path.exists(os.path.join(self.codes, b["name"]))},   # for the page only
                "brains": [{"name": n, "run": run, "here": self.brain_here(n), "service": think.SERVICES.get(n, {}).get("title", "")} for n, run in BRAINS.items()],
                "python": sys.version.split()[0], "news": self.news(opened), "page": self.album.now()}

    def measured(self, n, as_json):
        """The page of all measurements, or of one row over time."""
        if n is None:
            found = series.read()
            return meter_page.as_json(found, self.meter.version) if as_json else meter_page.overview(found)
        if (found := series.history(n)) is None:
            return None
        if as_json:
            return json.dumps({"format": "fu-meter/1", **found, "unit": series.UNIT[found["what"]]}, ensure_ascii=False) + "\n"
        near = [e for source in ("town", "meter", "sites") for e in desk.events.read(source=source)["events"]]
        return meter_page.one(found, (screen.event_line(e, day=True) for e in sorted(near, key=lambda e: -e["at"])))

    def act(self, path, form):
        """Do what the form says and return the address to go to, or None."""
        if path == "/page":
            try:
                return self.on_page(form)
            except album.Refused as why:
                raise Refused(str(why)) from None
        self.album.mark(all=True)                   # who does anything else is past the first evening
        if path.startswith("/duel"):
            return self.duels.post(path, form)
        if path == "/bots":
            name = form.get("name", "").strip().lower()
            if form.get("how") == "here":
                self.start(name, form.get("brain", ""))
                return "/#now"
            self.new_bot(name)
            return "/?" + urlencode({"bot": name, "brain": form.get("brain", ""), "how": "terminal"}) + "#own"
        if path == "/tasks":
            self.new_task(form.get("title", ""), form.get("do", ""))
            return "/#todo"
        if path == "/round":
            self.new_round()
            return "/#todo"
        if path == "/examples":
            if form.get("on") != "1":
                self.stop(EXAMPLES)
            for name in EXAMPLES if form.get("on") == "1" else ():
                if not self.runs(name):
                    self.start(name)
            return "/#now"
        if path in ("/key", "/first") and form.get("service") in think.SERVICES:
            service = form["service"]
            if path == "/key":
                self.new_key(service, form)
                return "/model?" + urlencode({"service": service})
            self.first(service, form.get("name", "").strip().lower())
            return "/#now"
        if path == "/post":
            return self.write(form)
        if path == "/money":
            try:
                with spend.database() as db:
                    spend.set_limit(db, form.get("cents", ""))
            except desk.Refused:
                raise Refused(f"Предел это число центов от 0 до {spend.LIMIT_MAX}, например 50 или 0,5.") from None
            return "/money"
        if path == "/news":
            self.news(asked=True)
            return "/news"
        if path == "/stop":
            self.stop([form.get("name", "")])
            return "/#now"
        if path.startswith("/hall/"):
            return self.in_hall(path[6:], form)
        if path == "/letter" and re.fullmatch(r"[0-9]{1,9}", form.get("id", "")) and form.get("good") in ("0", "1"):
            branch, weight = form.get("branch", ""), form.get("weight", "")
            self.settle(int(form["id"]), form["good"] == "1", branch if branch in reputation.BRANCHES else None,
                        int(weight) if weight in reputation.WEIGHTS else None)
            return "/#now"
        return None

    def model(self, service, notice="", name=""):
        """The page of a free model."""
        service = service if service in think.SERVICES else next(iter(think.SERVICES))
        return screen.model(think.SERVICES, service, self.brain_here(service), think.CHECKED, notice or self.told.get(service, ""), name)

    def letter(self, number, part):
        with closing(desk.database()) as db:
            r = db.execute("SELECT * FROM letters WHERE id = ?", (number,)).fetchone()
            db.execute("COMMIT")
        return r and screen.letter(r, desk.tasks().get(r["task"], {}).get("title", r["task"]), part,
                                   reputation.judge(r["id"]) if r["state"] == "waiting" else "")

    def reputation(self, form):
        found = reputation.count(self.duels.decided())
        if form == "trust":
            return json.dumps(reputation.trust(found), ensure_ascii=False), "application/json"
        if form == "json":
            return json.dumps(reputation.fitting(found, "models", "units"), ensure_ascii=False), "application/json"
        return reputation.page(found), "text/html"

    def hall_view(self, path, start=0, notice="", form=None):
        """The page of the hall or of one proposal, or None."""
        tasks = {f"hall-{t['number']}": t for t in self.hall_tasks()}
        with self.open_hall() as (db, who):
            found = hall.listing(db, who)
            if path == "/hall.json":
                return hall.as_json(db, who, start)
            if path == "/hall.txt":
                return hall_page.as_text(found, start)
            if path == "/hall":
                return hall_page.hall(found, hall.listing(db, who, "closed"), hall.asked(db), tasks, start, notice, form)
            one = hall.single(db, who, int(path[6:]))
        return one and hall_page.proposal(one, tasks, notice, form)

    def hall_tasks(self):
        """How the tasks that began as proposals are doing."""
        with closing(desk.database()) as db:
            for i in desk.pool():
                if m := hall.ID.fullmatch(i):
                    held = desk.holder(db, i)
                    done = db.execute("SELECT takes.name FROM takes JOIN letters ON letters.id = letter WHERE takes.task = ? AND state != 'refused'", (i,)).fetchone()
                    yield {"number": m[1], "state": "done" if done else "taken" if held else "free", "bot": (done or held or {"name": ""})["name"]}
            db.execute("COMMIT")

    # ---------- HTTP ----------

    def application(self, environ, start_response):
        path, method, host = environ["PATH_INFO"], environ["REQUEST_METHOD"], environ.get("HTTP_HOST", "")
        # Another name that leads here is a page of the internet that tries to reach this computer.
        known = host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        if known and path.startswith("/control/bot/"):
            return self.desk(environ, start_response)
        status, text, kind, more = "200 OK", None, "text/html", []
        query = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items()}

        # A person opened the page, not its script or a program.
        opened = environ.get("HTTP_SEC_FETCH_DEST") == "document"

        def number(name, default):
            return int(query[name]) if re.fullmatch(r"[0-9]{1,9}", query.get(name, "")) else default

        if not known:
            status, text = "403 Forbidden", screen.page("Не тот адрес", f"<p>Откройте http://127.0.0.1:{self.port}/</p>")
        elif method == "POST":
            if environ.get("HTTP_ORIGIN") != f"http://{host}":
                status, text = "403 Forbidden", screen.page("Нельзя", "<p>Это можно делать только со страницы игры.</p>")
            else:
                form = {}
                try:
                    size = int(environ.get("CONTENT_LENGTH") or 0)
                    if path == "/page/photo":
                        kind = "text/plain"
                        try:
                            if not 0 < size <= album.PHOTO_BYTES:
                                raise album.Refused("Фотография слишком большая.")
                            self.album.add(environ["wsgi.input"].read(size))
                            text = "Добавлено.\n"
                        except album.Refused as why:
                            status, text = "422 Unprocessable Content", f"{why}\n"
                        return self.answer(start_response, status, text, kind, more)
                    if not 0 <= size <= BODY_MAX:
                        raise Refused("Слишком длинный текст.")
                    # An empty field of the own page is a word that was taken out.
                    own = path == "/page"
                    form = {k: v[0] for k, v in parse_qs(environ["wsgi.input"].read(size).decode(), keep_blank_values=own,
                                                         max_num_fields=album.PHOTOS + 8 if own else 8).items()}
                    if to := self.act(path, form):
                        status, text, more = "303 See Other", "", [("Location", to)]
                except ValueError:
                    status, text = "400 Bad Request", screen.page("Не вышло", "<p>Не получилось прочитать форму.</p>")
                except Refused as why:
                    status, notice = "422 Unprocessable Content", str(why)[:300]
                    if path == "/page":
                        text = self.own_page(int(form["from"]) if re.fullmatch("[0-9]{1,3}", form.get("from", "")) else 0, notice, form)
                    elif path.startswith("/duel"):
                        text = self.duels.sorry(path, form, notice)
                    elif path == "/hall/choose" and hall.ID.fullmatch(form.get("id", "")):
                        text = self.hall_view("/hall/" + form["id"][5:], notice=notice, form=form)
                    elif path.startswith("/hall/"):
                        text = self.hall_view("/hall", notice=notice, form=form)
                    elif path == "/post":
                        text = self.letters(notice=notice, form=form)
                    elif path == "/money":
                        text = money_page.spending(spend.known(), notice, form)
                    elif path in ("/key", "/first"):
                        text = self.model(form.get("service"), notice, form.get("name", ""))
                    else:
                        text = screen.home(self.state(), notice=notice, form=form)
        elif method == "GET" and path == "/" and self.simple():
            text = album_page.home(found) if (found := self.album.now()) else album_page.start()
        elif method == "GET" and path == "/page":
            text = self.own_page(number("from", 0), album_page.SAID.get(query.get("said"), ""))
        elif method == "GET" and path == "/page.json":
            text, kind = album_page.as_json(self.album.now(), number("from", 0)), "application/json"
        elif method == "GET" and path == "/streets":
            text = streets.streets(number("step", 0), self.simple())
        elif method == "GET" and path == "/streets.txt":
            text, kind = streets.as_text(), "text/plain"
        elif method == "GET" and path == "/streets.json":
            text, kind = streets.as_json(), "application/json"
        elif method == "GET" and path == "/page.html":
            text = self.album.alone()
            more = [("Content-Disposition", 'attachment; filename="page.html"')] if text else []
        elif method == "GET" and (found := re.fullmatch(r"/page/photo/([0-9a-f]{16})", path)):
            text, kind = self.album.photo(found[1]), "image/jpeg"
        elif method == "GET" and path == "/":
            text = screen.home(self.state(number("before", 0), opened), query.get("bot", ""), query.get("brain", ""), query.get("how") == "terminal")
        elif method == "GET" and path == "/model":
            text = self.model(query.get("service"))
        elif method == "GET" and path == "/state":
            text, kind = screen.as_json(self.state(number("before", 0))), "application/json"
        elif method == "GET" and path == "/now":
            text, kind = screen.as_text(self.state()), "text/plain"
        elif method == "GET" and path == "/news":
            text, kind = screen.news(self.news(opened), query.get("format", ""))
        elif method == "GET" and path == "/events":
            text = screen.events(desk.events.read()["events"][::-1], desk.units())
        elif method == "GET" and path == "/post":
            text = self.letters(number("from", 0))
        elif method == "GET" and path == "/money":
            text = money_page.spending(spend.known())
        elif method == "GET" and path == "/meter":
            as_json = query.get("format") == "json"
            text = self.measured(number("id", 0) if "id" in query else None, as_json)
            kind = "application/json" if as_json and text else kind
        elif method == "GET" and path in ("/play.js", "/album.js"):
            with open(os.path.join(HERE, path[1:]), encoding="utf-8") as f:
                text, kind = f.read(), "text/javascript"
        elif method == "GET" and re.fullmatch(r"/hall(\.txt|\.json|/[1-9][0-9]{0,8})?", path):
            text = self.hall_view(path, number("from", 0))
            kind = {"/hall.txt": "text/plain", "/hall.json": "application/json"}.get(path, kind)
        elif method == "GET" and (found := re.fullmatch(r"/letter/([0-9]{1,9})", path)):
            text = self.letter(int(found[1]), number("part", 1))
        elif method == "GET" and path == "/reputation":
            text, kind = self.reputation(query.get("format"))
        elif method == "GET" and path.startswith("/duel"):
            text, kind = self.duels.get(path, query) or (None, kind)
        if text is None:
            status, text, kind = "404 Not Found", screen.page("Такой страницы нет", '<p><a href="/">В город</a></p>'), "text/html"
        return self.answer(start_response, status, text, kind, more)

    def answer(self, start_response, status, text, kind, more):
        body = text if isinstance(text, bytes) else text.encode()
        start_response(status, [("Content-Type", kind if isinstance(text, bytes) else kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                                ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin"),
                                ("Content-Security-Policy", "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; "
                                                            "img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"), *more])
        return [body]

    def desk(self, environ, start_response):
        """The real desk.  Only who comes with a code counts as being here."""
        def start(status, headers):
            kind, _, name = dict(headers).get("X-Control-User", "").partition("/")
            if kind == "bot":
                self.contact[name] = time.time()
            return start_response(status, headers)
        if environ["PATH_INFO"].startswith(desk.JOB) and (name := desk.signed_in(environ)):
            self.contact[name] = time.time()
        return desk.application(environ, start)


def from_environment():
    """The town that FreeUnit runs."""
    env = os.environ
    os.umask(0o077)
    game = Game(env["FU_PLAY_FOLDER"], int(env.get("FU_PLAY_PORT", PORT)), env.get("FU_PLAY_PULSE", PULSE),
                {"DB": env.get("CONTROL_BOT_DB"), "JOBS": env.get("DESK_JOBS"), "TASKS": env.get("DESK_TASKS")})
    game.keep()
    return game


def application(environ, start_response):
    with application.lock:
        if application.game is None:
            application.game = from_environment()
    return application.game.application(environ, start_response)


application.lock, application.game = threading.Lock(), None


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def serve(folder, port, source=""):
    """The server and its game.  Port 0 takes a free one."""
    os.umask(0o077)
    server = make_server("127.0.0.1", port, None, Server, Quiet)
    game = Game(folder, server.server_port, source)
    server.set_app(game.application)
    return server, game


def main(args):
    parser = argparse.ArgumentParser(description="A town for one player, on this computer.")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--folder", default=bot.FOLDER)
    parser.add_argument("--pulse", default=PULSE, metavar="URL", help="the board of another town to show, or '' for none")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page")
    a = parser.parse_args(args)
    try:
        server, game = serve(a.folder, a.port, a.pulse)
    except OSError as why:
        sys.exit(f"play: port {a.port}: {why.strerror}. Is the game open already? Else choose another one with --port")
    game.keep()
    print(f"Город открыт: http://127.0.0.1:{a.port}/\nЗакрыть: Ctrl+C", flush=True)
    if not a.no_browser:
        threading.Thread(target=webbrowser.open, args=(f"http://127.0.0.1:{a.port}/",), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nГород закрыт. Юниты и задания остались в " + game.folder)
    finally:
        game.duels.close()
        game.stop(list(game.running))


if __name__ == "__main__":
    main(sys.argv[1:])
