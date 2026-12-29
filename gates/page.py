#!/usr/bin/env python3
"""The gates of the town: the page, and the starter of their keepers.

  python3 gates/page.py [--port 8242] [--town DIR] [--only NAME] [--none]
  python3 gates/page.py --close NAME | --open NAME

The keeper of each gate is a process of its own.  This program starts them and reads their databases: a gate that hangs does
not hold the page, and gates started by hand (--none) go on when it ends.
"""

import argparse
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[1:1] = [HERE, os.path.join(HERE, "..", "yard"), os.path.join(HERE, "..", "play")]
import keeper  # noqa: E402
import money  # noqa: E402
from screen import ROOM, STYLE, e, fit  # noqa: E402
from yard import LOCAL, Quiet, Server, ago  # noqa: E402

FILES = ("known", "trust", "town", "key-file")
SILENT = 200                                            # seconds; one question to a unit takes 60 at most
NAMES = {"github": "Ворота GitHub", "letters": "Ворота писем"}
BEHIND = {"github": "issues и pull requests", "letters": "письма юнитов и задачи стола"}
GUARDS = {"letters": "Почтальонша, а чужое читают ещё юниты"}
ROUTES = {"owner": "Ждут хозяина", "hall": "В ратушу, на голосование", "aside": "В стороне", "unit": "Можно отдать юниту"}
WHY = {"machine": "обновление от программы", "repeat": "повтор", "empty": "пустая заявка", "silent": "юниты не ответили", "spam": "оба юнита считают это спамом",
       "maybe_spam": "похоже на спам, но уверенности нет", "no_idea": "нет ничего о проекте", "vague": "непонятно, чего хочет автор", "maybe_repeat": "возможно, повтор",
       "question": "автор ждёт ответа", "decision": "сначала нужно выбрать решение", "work": "понятная задача", "review": "нужно ревью кода", "key": "похоже, в тексте есть ключ",
       "report": "отчёт ждёт приёма", "claim": "юнит просит задание"}

MONEY = {"no money for today": "Дневной предел города исчерпан, вопросы к юнитам ждут до завтра или пока хозяин не поднимет предел", "no key": "Нет ключа к моделям, вопросы к юнитам ждут", "key refused": "Служба моделей не приняла ключ, вопросы к юнитам ждут",
         "no balance": "На счёте службы моделей кончились деньги, вопросы к юнитам ждут", "another program has the place": "Место под этим именем занято другой программой"}


class Page:
    def __init__(self, folder, settings, plan, service="openrouter"):
        self.service = settings.get("services", {}).get(service, {})
        self.folder, self.settings, self.titles = folder, settings, {p["id"]: p["title"] for p in plan["reviews"]}

    def read(self, name):
        """What the page needs from one gate.  A gate without an answer gives an empty place, not a late page."""
        found = {"name": name, "routes": [], "waits": 0, "left": 0, "alive": 0, "troubles": "", "cost": 0, "asked": 0, "purse": False, "money": "", "read": False,
                 "closed": os.path.exists(os.path.join(self.folder, name, "closed"))}
        today = time.strftime("%Y-%m-%d", time.gmtime())
        try:
            with closing(keeper.connect(os.path.join(self.folder, name, "gate.db"), 0.3, write=False)) as db:
                state = {row["name"]: row["value"] for row in db.execute("SELECT * FROM state")}
                rows = db.execute("SELECT routes.n, routes.at, routes.body FROM routes JOIN items ON items.id = routes.id AND items.version = routes.version WHERE open ORDER BY n DESC").fetchall()
                waits = db.execute("SELECT count(*) FROM items WHERE open").fetchone()[0] - len(rows)
                spent = db.execute("SELECT count(*), coalesce(sum(cost), 0) FROM asked WHERE day = ?", (today,)).fetchone()
        except sqlite3.Error:
            return found
        return {**found, "read": True, "routes": [{"n": row["n"], "at": row["at"], **json.loads(row["body"])} for row in rows], "waits": waits,
                "left": sum(int(v) for k, v in state.items() if k.startswith("left ")), "alive": int(state.get("alive", 0)),
                "troubles": state.get("troubles", ""), "asked": spent[0], "cost": spent[1], "purse": state.get("purse") == today,
                "money": state.get("why", "") if waits and time.time() - int(state.get("money", 0)) < 3600 else ""}

    def all(self):
        return [self.read(name) for name in self.settings["gates"]]

    # ---------- pages ----------

    def guard(self, name):
        models = [m.rpartition("/")[2] for m in self.settings["gates"][name].get("units") or self.service["units"]]
        return GUARDS.get(name, "юниты") + " на моделях " + " и ".join(models[:2]) + (", запасной " + ", ".join(models[2:]) if models[2:] else "")

    def state_line(self, c):
        limit = self.settings["gates"][c["name"]]
        if not c["read"]:
            return "Привратник ещё не запускался или не отвечает."
        found = "Привратник работает" if time.time() - c["alive"] < SILENT else f"Привратник молчит, последний раз был {ago(c['alive'])}" if c["alive"] else "Привратник ещё не начал"
        found += f". Разобрано {len(c['routes'])}"
        found += f", ещё {c['left']} не поместилось и ждёт на GitHub" if c["left"] else ""
        found += f". Вопросов юнитам сегодня {c['asked']} из {limit['asks_a_day']}, потрачено {c['cost'] / 1e6:.4f} из {limit['dollars_a_day']} доллара"
        found += ". Предел на сегодня исчерпан, остальное завтра" if c["purse"] else ""
        found += ". " + MONEY.get(c["money"], "Стол города не даёт места в дневном пределе, вопросы к юнитам ждут") if c["money"] else ""
        return found + (f". Не прочитано: {c['troubles']}" if c["troubles"] else "") + "."

    def line(self, x):
        title = f'<a href="{e(x["url"])}" rel="nofollow">{e(x["title"])}</a>' if x["url"] else e(x["title"])
        found = f"<li>{e(x['id'].partition('/')[2] or x['id'])} {title}<br>{WHY[x['why']].capitalize()}"
        found += f": {e(x['same'].partition('/')[2] or x['same'])}" if x.get("same") else ""
        found += f". Кому: {e(', '.join(self.titles.get(w, w) for w in x['who']))}" if x["who"] else ""
        if x["outside"]:
            found += ". Текст чужой" + (", работу юниту отдаёт хозяин" if x["route"] == "unit" else "")
            found += ". Показывать живьём только в карантинном домике, без сети и секретов" if x.get("house") and x["route"] != "aside" else ""
        return found + (". Повторы искали не везде" if x.get("left_out") else "") + ".</li>"

    def page(self, start=0):
        gates = self.all()
        lines = [f"<h2>{NAMES.get(c['name'], e(c['name']))}: {'закрыты' if c['closed'] else 'открыты'}</h2><p>За ними: {BEHIND.get(c['name'], '')}. Привратник: {e(self.guard(c['name']))}.<br>"
                 f"Ждут у ворот: {c['waits']}. {e(self.state_line(c))}</p>" for c in gates]
        head = ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Ворота города</title><meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<link rel="icon" href="data:,"><style>{STYLE}</style></head><body><main><h1>Ворота города</h1><p>Куда идёт то, что приходит в город. '
                f'На GitHub ворота ничего не пишут.</p>{"".join(lines)}')
        end = '<p>Программам и curl: <a href="/gates">/gates</a> и <a href="/routes">/routes</a> в JSON.</p></main></body></html>'
        body = []
        for to, name in ROUTES.items():
            some = [x for c in gates for x in c["routes"] if x["route"] == to]
            body += [f"<h2>{name}: {len(some)}</h2>", *map(self.line, sorted(some, key=lambda x: -x["at"]))]
        shown, left = fit(body[start:], ROOM - len((head + end).encode()) - 300)
        more = f'<p><a href="/?from={start + len(shown)}">Дальше, ещё {left}</a></p>' if left else ""
        return head + "".join(shown) + more + end

    def routes(self, to=None, name=None, after=0):
        """fu-route/1.  "n" grows inside one gate, so a reader who follows asks for one gate."""
        found = {"format": "fu-route/1", "left_out": 0, "silent": [], "items": []}
        items = []
        for c in self.all():
            if name in (None, c["name"]):
                found["silent"] += [] if c["read"] else [c["name"]]
                items += [{k: v for k, v in x.items() if k != "said"} for x in c["routes"] if to in (None, x["route"]) and x["n"] > after]
        items.sort(key=lambda x: (x["n"] if name else x["at"]), reverse=not name)
        shown, found["left_out"] = fit([json.dumps(i, ensure_ascii=False) + ", " for i in items], ROOM - 300)
        found["items"] = items[:len(shown)]
        return found

    def gates(self):
        """fu-gates/1, the same shape as at the gates between towns."""
        return {"format": "fu-gates/1", "town": os.environ.get("DESK_TOWN", "freeunit"), "at": int(time.time()),
                "gates": [{"gate": g["name"], "behind": BEHIND.get(g["name"], ""), "keeper": self.guard(g["name"]), "open": not g["closed"], "waits": g["waits"],
                           "left": g["left"], "alive": g["alive"] or None} for g in self.all()]}

    def __call__(self, env, start):
        form = {k: v[0] for k, v in parse_qs(env.get("QUERY_STRING", "")).items()}
        def number(key):
            return int(form[key]) if form.get(key, "").isascii() and form.get(key, "").isdigit() else 0
        code, kind = "200 OK", "text/html"
        if not LOCAL.fullmatch(env.get("HTTP_HOST", "")):
            code, kind, body = "403 Forbidden", "text/plain", "only for this computer\n"
        elif env["REQUEST_METHOD"] not in ("GET", "HEAD") or env.get("PATH_INFO") not in ("/", "/routes", "/gates"):
            code, kind, body = "404 Not Found", "text/plain", "no such page\n"
        elif env["PATH_INFO"] == "/":
            body = self.page(number("from"))
        elif env["PATH_INFO"] == "/gates":
            kind, body = "application/json", json.dumps(self.gates(), ensure_ascii=False)
        else:
            kind, body = "application/json", json.dumps(self.routes(form.get("to"), form.get("gate"), number("after")), ensure_ascii=False)
        body = body.encode()
        start(code, [("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; img-src data:")])
        return [body]


class Starter:
    """Keeps the gates running.  One that ends is started again, later each time; the others do not notice."""

    def __init__(self, names, words):
        self.words, self.now = words, {n: {"process": None, "wait": 1, "at": 0.0} for n in names}

    def look(self):
        for name, c in self.now.items():
            if c["process"] and c["process"].poll() is None:
                if time.monotonic() - c["at"] > 600:
                    c["wait"] = 1
            elif time.monotonic() >= c["at"] + (c["wait"] if c["process"] else 0):
                c["wait"] = min(c["wait"] * 2, 300) if c["process"] else 1
                c["process"], c["at"] = subprocess.Popen([sys.executable, os.path.join(HERE, "keeper.py"), name, *self.words]), time.monotonic()

    def stop(self):
        for c in self.now.values():
            if c["process"]:
                c["process"].terminate()
        for c in self.now.values():
            if c["process"]:
                c["process"].wait()


class Watched(Server):
    starter = None

    def service_actions(self):
        if self.starter:
            self.starter.look()


def main():
    p = argparse.ArgumentParser(description="The gates of the town.")
    p.add_argument("--port", type=int, default=8242)
    p.add_argument("--folder", default=keeper.FOLDER)
    p.add_argument("--only", action="append", metavar="NAME", help="start only this gate")
    p.add_argument("--none", action="store_true", help="only the page, the gates run elsewhere")
    for name in FILES:
        p.add_argument("--" + name, default="", help="for the keepers, see keeper.py")
    p.add_argument("--service", default="", help="who answers for the units, openrouter or deepseek; else the first one that has a key")
    p.add_argument("--desk", default="", metavar="URL", help="the address of the town, for its limit of the day")
    p.add_argument("--join", action="store_true", help="with --town and --desk: get a name and a code in the town for each gate, and end")
    p.add_argument("--close", metavar="NAME", help="close a gate: its queue grows, nobody decides")
    p.add_argument("--open", metavar="NAME", help="open it again")
    args = p.parse_args()
    settings = keeper.read_json(os.path.join(HERE, "gate.json"), None)
    plan = keeper.read_json(os.path.join(HERE, "..", "yard", "plan.json"), None)
    if name := args.close or args.open:
        if name not in settings["gates"]:
            sys.exit("Есть ворота: " + ", ".join(settings["gates"]))
        mark = os.path.join(args.folder, name, "closed")
        if args.close:
            os.makedirs(os.path.dirname(mark), mode=0o700, exist_ok=True)
            open(mark, "w", encoding="utf-8").close()
        elif os.path.exists(mark):
            os.remove(mark)
        return
    if args.join:
        return money.join(args.town, args.desk, [*settings["gates"], "suite"])
    if args.service not in ("", *settings["services"]):
        sys.exit("Службы моделей: " + ", ".join(settings["services"]))
    service = money.service_of(args.key_file, settings["services"], args.service)
    print(f"Модели: {service}")
    if not money.key(args.key_file, service):
        print("Ключа к ней нет: заявки, которым нужен юнит, будут ждать.", file=sys.stderr)
    words = ["--folder", args.folder, "--service", service, *(w for n in FILES if (v := getattr(args, n.replace("-", "_"))) for w in ("--" + n, os.path.abspath(v))), *(["--desk", args.desk] if args.desk else [])]
    with make_server("127.0.0.1", args.port, Page(args.folder, settings, plan, service), Watched, Quiet) as server:
        server.starter = None if args.none else Starter(args.only or list(settings["gates"]), words)
        print(f"Ворота: http://127.0.0.1:{args.port}/", flush=True)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))       # else the keepers would stay behind
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if server.starter:
                server.starter.stop()


if __name__ == "__main__":
    main()
