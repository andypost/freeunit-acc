"""Duels: which of two models does a task better, and what it costs.

A duel gives one task to two models at the same time.  The player reads "Ответ 1" and "Ответ 2", in an order that
chance decided, and chooses; only then the names, prices and times are shown.  Until then no answer of this
server tells them.  The answers are texts for the player: no task of the desk is closed by them.  A victory is
shown in the reputation of the model (reputation.py) and gives no experience to a unit.

The duels of one day, by the clock of this computer, have a limit of their own: a duel whose expected price does not
fit into it is not started.  An unknown price fits only when the player agreed to it before the start.

The duels are in duels.db beside the other files of the desk, the models of the page in models.json of the town.
"""

import html
import json
import os
import re
import secrets
import shlex
import shutil
import threading
import time
from contextlib import closing

import bot
import bots
import desk
import screen
from reputation import fitting, mean, money, seconds

MINUTES = 10                                        # the longest time for an answer
MODELS_MAX, SHOWN = 12, 20                          # models to choose from; duels in the list
ANSWER_ROOM = 5000                                  # bytes of each answer on the page of the duel, the rest is behind a link
LIMIT, LIMIT_MAX = 20, 1000                         # cents a day for all duels, until the player sets another number
TOKENS = 1000                                       # of an answer, to guess the price of a model that did not answer here yet
PI = "pi -p --no-session --no-tools"
# Prices of openrouter.ai on 2026-12-27, dollars for a million tokens: only a first guess, then our own answers count.
CHEAP = (("deepseek/deepseek-v4.1-flash", 0.05, 0.24), ("qwen/qwen4-35b-a3b", 0.02, 0.15),
         ("mistralai/mistral-5-flash", 0.105, 0.30), ("openai/gpt-oss-120b", 0.09, 0.36))
CHOICES = {"1": "Лучше ответ 1", "2": "Лучше ответ 2", "both": "Оба хороши", "none": "Оба плохи"}
STATES = {"running": "юниты думают", "ready": "ждёт вашего выбора", "done": "выбор сделан", "failed": "не состоялась"}
e = html.escape


def cents(n):
    """A number of cents in words: 20 центов, 0,5 цента."""
    if n != int(n):
        return f"{n:g} цента".replace(".", ",")
    return f"{n:g} " + ("центов" if n % 10 in (0, 5, 6, 7, 8, 9) or n % 100 in (11, 12, 13, 14) else "цент" if n % 10 == 1 else "цента")


def database():
    db = bots.connect(bots.file_of("duels"))
    db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS duels (id INTEGER PRIMARY KEY, time INTEGER NOT NULL, title TEXT NOT NULL, do TEXT NOT NULL, "
               "state TEXT NOT NULL DEFAULT 'running', choice TEXT NOT NULL DEFAULT '', decided INTEGER)")
    # "place" is the number of the answer.  "label" is what the player chose, "model" what the program said.
    db.execute("CREATE TABLE IF NOT EXISTS answers (duel INTEGER NOT NULL, place INTEGER NOT NULL, label TEXT NOT NULL, run TEXT NOT NULL, "
               "model TEXT NOT NULL DEFAULT '', report TEXT NOT NULL DEFAULT '', cost INTEGER, seconds INTEGER, why TEXT NOT NULL DEFAULT '', "
               "PRIMARY KEY (duel, place))")
    return db


def pi_has_openrouter():
    """Pi of this player is signed in there.  Only names are read, never a key."""
    folder = os.path.expanduser(os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent")
    for name, found in (("settings.json", lambda f: f.get("defaultProvider") == "openrouter"), ("auth.json", lambda f: "openrouter" in f)):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                if found(json.load(f)):
                    return True
        except (OSError, ValueError, AttributeError):
            pass
    return "OPENROUTER_API_KEY" in os.environ


class Duels:
    def __init__(self, folder, brains, save, refused):
        """brains: programs with their own default model.  save, refused: of play.py."""
        self.brains, self.save, self.refused = brains, save, refused
        self.file = os.path.join(folder, "models.json")
        self.lock, self.closing = threading.Lock(), threading.Event()
        self.threads = []
        with closing(database()) as db:             # nobody runs them any more
            db.execute("UPDATE duels SET state = 'failed' WHERE state = 'running'")
            db.execute("UPDATE answers SET why = 'город закрылся раньше ответа' WHERE why = '' AND report = ''")
            db.execute("COMMIT")

    # ---------- models ----------

    def kept(self):
        """What the player set: "pi", names of models for Pi, and "cents_a_day"."""
        try:
            with open(self.file, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}

    def own(self):
        """The models that the player added, names for Pi."""
        return [m for m in self.kept().get("pi", []) if isinstance(m, str)]

    def models(self):
        """What can fight here: label: (command, price of a token in, out), or (command, None, None)."""
        found = {}
        if shutil.which("pi") and pi_has_openrouter():      # the cheap ones first, so that the form offers them
            found = {name: (f"{PI} --model openrouter/{name}", in_, out) for name, in_, out in CHEAP}
        found |= {f"{name}, обычная модель": (run, None, None) for name, run in self.brains.items() if shutil.which(name)}
        if shutil.which("pi"):
            found |= {name: (f"{PI} --model {shlex.quote(name)}", None, None) for name in self.own()}
        return found

    def add_model(self, name):
        name = name.strip()
        if not re.fullmatch(r"[a-z0-9][\w-]*(/[\w~@][\w.:-]*){1,3}", name) or len(name) > 60:
            raise self.refused("Имя модели для Pi пишется так: openrouter/qwen/qwen4-35b-a3b. Список покажет команда pi --list-models.")
        with self.lock:
            own = self.own()
            if name in own:
                return
            if len(self.models()) >= MODELS_MAX:
                raise self.refused(f"Больше {MODELS_MAX} моделей в списке не поместится. Лишние можно убрать в файле {self.file}.")
            self.save(self.file, self.kept() | {"pi": [*own, name]})

    def guess(self, db, label, in_, out):
        """The price of one answer: the mean of the last ones, else from the price list, else None.  A failure can cost less, so it does not count."""
        past = [r["cost"] for r in db.execute("SELECT cost FROM answers WHERE label = ? AND cost IS NOT NULL AND report != '' ORDER BY duel DESC LIMIT 10", (label,))]
        return mean(past) if past else None if out is None else round(TOKENS * (in_ + out))

    # ---------- money ----------

    def limit(self):
        """Cents a day."""
        n = self.kept().get("cents_a_day")
        return n if type(n) in (int, float) and 0 <= n <= LIMIT_MAX else LIMIT

    def set_limit(self, text):
        text = text.strip().replace(",", ".")
        if not re.fullmatch(r"[0-9]{1,4}(\.[0-9])?", text) or float(text) > LIMIT_MAX:
            raise self.refused(f"Предел это число центов от 0 до {LIMIT_MAX}, например 20 или 0,5.")
        with self.lock:
            self.save(self.file, self.kept() | {"cents_a_day": float(text) if "." in text else int(text)})

    def today(self, db):
        """What the duels started today cost so far, also the failed ones, and how many answers did not tell their price."""
        midnight = int(time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1)))
        spent, unknown = db.execute("SELECT COALESCE(SUM(cost), 0), COALESCE(SUM(cost IS NULL AND state != 'running'), 0) "
                                    "FROM answers JOIN duels ON duels.id = duel WHERE time >= ?", (midnight,)).fetchone()
        return {"spent": spent, "unknown": unknown, "limit": round(self.limit() * 10_000)}

    def afford(self, db, labels, models, agreed):
        """Refuse a duel that does not fit into the limit, or whose price is unknown while the player did not agree to that."""
        now, prices = self.today(db), {label: self.guess(db, label, *models[label][1:]) for label in labels}
        known, unknown = sum(p for p in prices.values() if p is not None), sorted(label for label, p in prices.items() if p is None)
        if now["spent"] + known > now["limit"] or (unknown and now["spent"] >= now["limit"]):
            raise self.refused(f"Дуэль не началась: она не помещается в дневной предел. Предел {cents(self.limit())}, сегодня потрачено: {money(now['spent'])}, "
                               f"эта дуэль: {'цена неизвестна' if unknown else 'примерно ' + money(known)}. Подождите до завтра или поменяйте предел ниже.")
        if unknown and not agreed:
            raise self.refused(f"Дуэль не началась: неизвестно, сколько стоит ответ {' и '.join(unknown)}. Такая дуэль может превысить предел. "
                               "Если это подходит, отметьте согласие над кнопкой и начните ещё раз.")

    # ---------- a duel ----------

    def start(self, title, do, labels, agreed=False):
        """agreed: the player was told that a price is unknown and starts all the same."""
        title, do = " ".join(title.split()), do.strip()
        if not title or len(title) > desk.TEXT_MAX or len(do) > desk.REPORT_MAX:
            raise self.refused("Нужно короткое название задания, до 200 знаков.")
        models = self.models()
        if len(set(labels)) != 2 or not set(labels) <= set(models):
            raise self.refused("Выберите две разные модели из списка.")
        secrets.SystemRandom().shuffle(labels)
        with self.lock, closing(database()) as db:
            if db.execute("SELECT 1 FROM duels WHERE state = 'running'").fetchone():
                raise self.refused("Одна дуэль уже идёт. Дождитесь её конца.")
            self.afford(db, labels, models, agreed)
            number = db.execute("INSERT INTO duels (time, title, do) VALUES (?, ?, ?)", (int(time.time()), title, do)).lastrowid
            for place, label in enumerate(labels, 1):
                db.execute("INSERT INTO answers (duel, place, label, run) VALUES (?, ?, ?, ?)", (number, place, label, models[label][0]))
            db.execute("COMMIT")
            thread = threading.Thread(target=self.fight, args=(number, title, do, [models[label][0] for label in labels]), daemon=True)
            self.threads = [thread]
        thread.start()
        return number

    def fight(self, number, title, do, runs):
        text = ("Сделай одно задание и напиши только ответ: первая строка это итог одним предложением, дальше подробности, если они нужны. "
                f"Не говори, кто ты и какая ты модель: ответ читают вслепую.\n\n{title}\n\n{do}\n")
        both = [threading.Thread(target=self.answer, args=(number, place, run, text), daemon=True) for place, run in enumerate(runs, 1)]
        for t in both:
            t.start()
        for t in both:
            t.join()
        with closing(database()) as db:
            bad = db.execute("SELECT 1 FROM answers WHERE duel = ? AND report = ''", (number,)).fetchone()
            db.execute("UPDATE duels SET state = ? WHERE id = ?", ("failed" if bad else "ready", number))
            db.execute("COMMIT")
        self.tell()

    def answer(self, number, place, run, text):
        start, model, report, cost, why = time.monotonic(), "", "", None, ""

        def wait():
            if self.closing.is_set():
                raise bot.Refused("город закрылся раньше ответа")
        try:
            report, model, cost, *_ = bot.ask(shlex.split(run), text, MINUTES, os.environ.get("FU_BOT_ENV", "").split(), wait)
            report = desk.no_key(report)
        except (bot.Refused, desk.Refused) as said:
            report, why, cost = "", str(said), getattr(said, "cost", cost)
        except Exception as said:                   # whatever it is, the duel must end
            report, why = "", f"ошибка: {type(said).__name__}"
        with closing(database()) as db:
            db.execute("UPDATE answers SET model = ?, report = ?, cost = ?, seconds = ?, why = ? WHERE duel = ? AND place = ?",
                       (model, report, None if cost is None else round(cost * 1_000_000), round(time.monotonic() - start), why[:300], number, place))
            db.execute("COMMIT")

    def choose(self, number, choice):
        with closing(database()) as db:
            done = db.execute("UPDATE duels SET state = 'done', choice = ?, decided = ? WHERE id = ? AND state = 'ready'",
                              (choice, int(time.time()), number)).rowcount
            db.execute("COMMIT")
        if not done:
            raise self.refused("В этой дуэли выбор уже сделан или ответов ещё нет.")
        self.tell()

    def close(self):
        """The town ends: no model goes on alone."""
        self.closing.set()
        for t in self.threads:
            t.join(10)

    def tell(self):
        """The events of the town, where the desk has them.  Names of models never go there: they are hidden until the choice."""
        if events := getattr(desk, "events", None):
            with closing(database()) as db:
                now = {f"duel-{d['id']}": ({"ready": "waits", "done": "chosen"}.get(d["state"], d["state"]), "") for d in db.execute("SELECT id, state FROM duels")}
                db.execute("COMMIT")
            events.states("duels", now)

    # ---------- what is known ----------

    def open(self, d, rows):
        """One duel for a reader.  The names, prices and times only when it is over: they would tell who is who."""
        found = {"id": d["id"], "at": d["time"], "title": d["title"], "state": d["state"]}
        if d["state"] in ("done", "failed"):
            found["models"] = [{"answer": a["place"], "model": a["label"], "says": a["model"], "cost": a["cost"], "seconds": a["seconds"],
                                **({"why": a["why"]} if a["why"] else {})} for a in rows]
        if d["state"] == "done":
            found["choice"], found["decided"] = d["choice"], d["decided"]
        return found

    def last(self, number=0):
        """The last duels, the newest first, or only this one."""
        with closing(database()) as db:
            found = [self.open(d, db.execute("SELECT * FROM answers WHERE duel = ? ORDER BY place", (d["id"],)).fetchall())
                     for d in db.execute("SELECT * FROM duels WHERE ? IN (0, id) ORDER BY id DESC LIMIT ?", (number, SHOWN))]
            db.execute("COMMIT")
        return found

    def waiting(self):
        """The duels that wait for the player's choice."""
        return [d["id"] for d in self.last() if d["state"] == "ready"]

    def decided(self):
        """The answers of the duels with a choice, for the reputation of their models."""
        with closing(database()) as db:
            found = db.execute("SELECT answers.*, choice FROM answers JOIN duels ON duels.id = duel WHERE state = 'done'").fetchall()
            db.execute("COMMIT")
        return found

    # ---------- pages ----------

    def result(self, d):
        """Who won, once it is known."""
        if d["state"] != "done":
            return STATES[d["state"]]
        names = {str(m["answer"]): m["model"] for m in d["models"]}
        return (f"победа: {names[d['choice']]}, против {names['2' if d['choice'] == '1' else '1']}" if d["choice"] in names
                else f"{CHOICES[d['choice']].lower()}: {names['1']} и {names['2']}")

    def list_page(self, notice="", form=None):
        form, models = form or {}, self.models()
        with closing(database()) as db:
            prices = {label: self.guess(db, label, in_, out) for label, (_, in_, out) in models.items()}
            now = self.today(db)
            db.execute("COMMIT")

        def options(chosen):
            return "".join(f'<option value="{e(m)}"{" selected" if m == chosen else ""}>{e(m)}: '
                           f'{"цена пока неизвестна" if p is None else "примерно " + money(p)}</option>' for m, p in prices.items())
        names = list(models)
        spent = (f'<p id="today">Сегодня дуэли потратили: {money(now["spent"])}. Их дневной предел: {cents(self.limit())}.'
                 + (f' Ответов, цену которых программа не назвала: {now["unknown"]}, в сумму они не вошли.' if now["unknown"] else "") + "</p>")
        agree = (f"""<p><label><input type="checkbox" name="unknown" value="1"{" checked" if form.get("unknown") else ""}> Начать, даже если цена модели неизвестна.</label>
Такая дуэль может превысить дневной предел.</p>""" if None in prices.values() else "")
        if len(names) > 1:
            fight = f"""<form method="post" action="/duels">
<label for="title">Задание для обеих моделей</label><input id="title" name="title" required maxlength="200" autocomplete="off" value="{e(form.get('title', '')[:200])}">
<label for="do">Подробности, если нужны</label><textarea id="do" name="do" rows="3" maxlength="2000">{e(form.get('do', '')[:2000])}</textarea>
<label for="first">Первая модель и цена её ответа</label><select id="first" name="first">{options(form.get("first", names[0]))}</select>
<label for="second">Вторая модель и цена её ответа</label><select id="second" name="second">{options(form.get("second", names[1]))}</select>
<p>Дуэль стоит столько, сколько обе цены вместе. Длинный ответ стоит дороже.</p>{agree}<button>Начать дуэль</button></form>"""
        else:
            fight = "<p>Для дуэли нужны две модели, а в списке их меньше. Поставьте claude, codex или pi и войдите в них, или добавьте модель для Pi.</p>"
        add = """<form method="post" action="/duels/models"><label for="model">Добавить модель для Pi, например openrouter/qwen/qwen4-35b-a3b</label>
<input id="model" name="model" required maxlength="60" autocomplete="off" autocapitalize="none" spellcheck="false"><button>Добавить модель</button></form>""" if shutil.which("pi") else ""
        limit = f"""<form method="post" action="/duels/limit"><label for="cents">Дневной предел дуэлей, в центах</label>
<input id="cents" name="cents" required maxlength="6" inputmode="decimal" autocomplete="off" value="{e(form.get("cents", f"{self.limit():g}".replace(".", ","))[:6])}"><button>Поменять предел</button></form>"""
        lines = [f'<li><a href="/duel/{d["id"]}">Дуэль {d["id"]}, «{e(d["title"][:80])}»</a>: {e(self.result(d))}</li>' for d in self.last()]
        return screen.page("Дуэли моделей", f"""
<p>Две модели решают одно задание. Вы читаете ответы без имён и выбираете лучший, потом имена открываются.</p>
{spent}{fight}<h2>Прошлые дуэли</h2>{screen.listed("duels", lines, 3500, "Дуэлей ещё не было.")}
{limit}{add}<p><a href="/reputation">Репутация</a>. Программам: <a href="/duels?format=json">дуэли в JSON</a>. <a href="/">В город</a></p>""", notice)

    def page(self, number, answer=0, part=1, notice=""):
        """One duel, or one answer of it in full."""
        with closing(database()) as db:
            d = db.execute("SELECT * FROM duels WHERE id = ?", (number,)).fetchone()
            rows = db.execute("SELECT * FROM answers WHERE duel = ? ORDER BY place", (number,)).fetchall()
            db.execute("COMMIT")
        if d is None or (answer and (answer > len(rows) or d["state"] not in ("ready", "done"))):
            return None
        back = f'<p><a href="/duel/{number}">К дуэли {number}</a></p>'
        if answer:
            parts = screen.parts_of(rows[answer - 1]["report"])
            if not 1 <= part <= len(parts):
                return None
            more = f'<p><a href="/duel/{number}?answer={answer}&amp;part={part + 1}">Часть {part + 1}</a></p>' if part < len(parts) else ""
            return screen.page(f"Дуэль {number}, ответ {answer}", (f"<p>Часть {part} из {len(parts)}.</p>" if len(parts) > 1 else "")
                               + f"<pre>{e(parts[part - 1])}</pre>{more}{back}")
        shown = self.open(d, rows)
        body = f"<p>Задание: {e(d['title'])}</p>" + (f"<pre>{e(d['do'][:600])}{'…' if len(d['do']) > 600 else ''}</pre>" if d["do"] else "")
        if d["state"] == "running":
            body += (f'<p id="wait">Юниты думают. Ответы появятся вместе, самое позднее через {MINUTES} минут.</p>'
                     f'<p><a href="/duel/{number}">Обновить</a></p>')
        if d["state"] == "failed":
            body += "<p>Дуэль не состоялась и на репутацию не влияет.</p><ul>" + "".join(
                f"<li>{e(m['model'])}: {e(m.get('why') or 'ответ был')}</li>" for m in shown["models"]) + "</ul>"
        if d["state"] == "done":
            body += f"<p><strong>{e((lambda t: t[0].upper() + t[1:])(self.result(shown)))}.</strong></p><ul>" + "".join(
                f"<li>Ответ {m['answer']}: {e(m['model'])}{e(', программа назвала модель ' + m['says']) if m['says'] and m['says'] != m['model'] else ''}. "
                f"Цена {money(m['cost'])}, время {seconds(m['seconds'])}.</li>" for m in shown["models"]) + "</ul>"
        if d["state"] in ("ready", "done"):
            for a in rows:
                text, room = [], ANSWER_ROOM
                for c in a["report"]:
                    room -= len(e(c).encode())
                    if room < 0:
                        break
                    text.append(c)
                cut = len(text) < len(a["report"])
                body += (f"<h2>Ответ {a['place']}</h2><pre>{e(''.join(text))}{'…' if cut else ''}</pre>"
                         + (f'<p><a href="/duel/{number}?answer={a["place"]}">Весь ответ {a["place"]}</a></p>' if cut else ""))
        if d["state"] == "ready":
            body += ("<h2>Какой ответ лучше?</h2><p>После выбора откроются имена, изменить его нельзя.</p>"
                     + "".join(screen.button(f"/duel/{number}", text, choice=c) for c, text in CHOICES.items()))
        return screen.page(f"Дуэль {number}", body + '<p><a href="/duels">Все дуэли</a>. <a href="/reputation">Репутация</a>. <a href="/">В город</a></p>', notice)

    # ---------- for play.py ----------

    def get(self, path, query):
        """The answer and its kind, or None."""
        as_json = query.get("format") == "json"
        if path == "/duels":
            with closing(database()) as db:
                now = self.today(db)
                db.execute("COMMIT")
            return ((json.dumps(fitting({"format": "fu-duels/1", "today": now, "duels": self.last()}, "duels"), ensure_ascii=False), "application/json") if as_json
                    else (self.list_page(), "text/html"))
        if found := re.fullmatch(r"/duel/([0-9]{1,9})", path):
            numbers = [int(query[k]) if re.fullmatch(r"[0-9]{1,3}", query.get(k, "")) else default for k, default in (("answer", 0), ("part", 1))]
            text = self.page(int(found[1]), *numbers)
            return text and (text, "text/html")
        return None

    def post(self, path, form):
        """Do what the form says: the address to go to, or None."""
        if path == "/duels":
            return f"/duel/{self.start(form.get('title', ''), form.get('do', ''), [form.get('first', ''), form.get('second', '')], form.get('unknown') == '1')}"
        if path == "/duels/models":
            self.add_model(form.get("model", ""))
            return "/duels"
        if path == "/duels/limit":
            self.set_limit(form.get("cents", ""))
            return "/duels"
        if (found := re.fullmatch(r"/duel/([0-9]{1,9})", path)) and form.get("choice") in CHOICES:
            self.choose(int(found[1]), form["choice"])
            return f"/duel/{found[1]}"
        return None

    def sorry(self, path, form, why):
        """The page of the form again, with the reason."""
        found = re.fullmatch(r"/duel/([0-9]{1,9})", path)
        return (self.page(int(found[1]), notice=why) if found else None) or self.list_page(why, form)
