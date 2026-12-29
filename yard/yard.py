#!/usr/bin/env python3
"""The yard of the town: which pull requests belong to which issue, which bots work on them, which reviews are missing.

  python3 yard/yard.py [--port 8241] [--hook] [--forward OWNER/REPO]

Without a flag it asks GitHub for the news by itself.  --hook takes them from a webhook, at /hook.
--forward starts "gh webhook forward", which makes a real webhook in that repository while it runs.
"""

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, quote
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[1:1] = [HERE, os.path.join(HERE, "..", "play"), os.path.join(HERE, "..", "houses")]
import houses  # noqa: E402
import hub  # noqa: E402
import merge  # noqa: E402
import pulse  # noqa: E402
import receipt  # noqa: E402
from screen import OPS_STATES, ROOM, STYLE, e, fit  # noqa: E402

BODY_MAX = 5_000_000                                # of an event
# The names of this computer.  A page of the internet can give a name of its own the address 127.0.0.1 and read us under it.
LOCAL = re.compile(r"(127\.0\.0\.1|localhost)(:[0-9]+)?")
BUSY = ("taken", "asked", "sent", "works", "thinks", "long", "gone")
NONE = "none"                                       # the address of the place for pull requests without an issue
STATES = {"starts": "черновик", "works": "открыт", "trouble": "есть препятствие", "nodata": "ещё не прочитан"}
CI = {"red": "проверки красные", "green": "проверки зелёные", "wait": "проверки идут", "none": "проверок нет"}
ROLES = {"made": "писал", "read": "читал", "comment": "комментировал"}
ANSWERS = {"YES": "можно сливать, решает Andy", "NO": "сливать нельзя", "WAITING": "ждём", None: "ответа скрипта нет"}
WHYS = {"moved": "после проверки пришёл новый код, ревью нужны снова", "unclear": "скрипт ответил «да», но не все проверки чистые", "late": "скрипт ответил «да», но это было давно, нужно спросить снова", "github": "скрипт ответил «да», но на GitHub проверки не зелёные или есть конфликт"}
CLEAN = {"clean": "чисто", "open": "есть замечания", "waiting": "ждём", "old": "устарело"}
CHECKS = {"ci": "CI", "astra": "Astra", "dsh": "dsh", "codex": "Codex", "pr": "Сам PR"}
LEVELS = {"blocker": "блокирует", "important": "важных", "minor": "мелких"}
HOUSES = {"plot": "участок пуст, PR ещё нет", "frame": "каркас, PR лежит черновиком", "walls": "стены, PR открыт", "roof": "под крышей, можно сливать",
          "light": "свет в окнах, PR влит", "gone": "дома нет, PR закрыт без слияния"}
FILES = {"added": ("made", "новый"), "removed": ("removed", "удалён")}
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
# Drawings of the houses, each once in a page.  They only repeat the words beside them.
_BOX, _TOP, _HOLES = '<path d="M4 23V11h16v12z"/>', '<path d="M2 11 12 3l10 8z" fill="currentColor"/>', '<path d="M7 14h4v4H7zM14 23v-8h4v8"{}/>'
DRAWINGS = {"plot": '<path d="M2 23h20" stroke-dasharray="2 2"/><path d="M12 23v-9M7 9h10v6H7z"/>',
            "frame": '<path d="M4 23V11l8-7 8 7v12M9 23V7M15 23V7M4 17h16" stroke-dasharray="2 1.5"/>',
            "walls": _BOX + '<path d="M4 11l8-7 8 7" stroke-dasharray="2 1.5"/>' + _HOLES.format(""),
            "roof": _BOX + _TOP + _HOLES.format(""), "light": _BOX + _TOP + _HOLES.format(' fill="#ffb300"'), "gone": '<path d="M2 23h20M8 11l8 8M16 11l-8 8"/>'}
PLACES = {"empty": "нужно", "done": "есть", "old": "устарело, нужно ещё раз", "trouble": "просит правок"}
NEWS = {"issues": "задача", "issue_comment": "комментарий", "pull_request": "PR", "pull_request_review": "ревью", "pull_request_review_comment": "замечание к коду"}
ACTIONS = {"opened": "новое", "created": "новое", "submitted": "новое", "started": "новое", "closed": "закрыто", "merged": "влито",
           "reopened": "открыто снова", "edited": "изменено", "updated": "изменено", "synchronize": "новый код", "ready_for_review": "готов к ревью", "converted_to_draft": "снова черновик"}


def short(key):
    return key.partition("/")[2]


def link(url, text):
    return f'<a href="{e(url)}">{e(text)}</a>'


def day(date):
    year, month, number = map(int, date.split("-"))
    return f"{number} {MONTHS[month - 1]} {year}"


def stage(pr, house):
    """How far the house of a pull request is built.  Only merge-ready can put the roof on, and a new head takes it off."""
    if pr["native"] in ("merged", "closed"):
        return "light" if pr["native"] == "merged" else "gone"
    if (house or pr)["native"] == "draft":
        return "frame"
    return "roof" if house and house["way"]["answer"] == "YES" else "walls"


def drawing(kind):
    return f'<svg aria-hidden="true" width="32" height="32"><use href="#{kind}"/></svg> '


def ago(at):
    minutes = max(0, int(time.time()) - at) // 60
    return f"{minutes} мин назад" if minutes < 90 else f"{minutes // 60} ч назад" if minutes < 2880 else f"{minutes // 1440} дн назад"


class Yard:
    def __init__(self, folder, plan, desk="", hook=False, fetch=None, answers=None, tool=None, clone=None):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        self.hub = hub.Hub(folder, plan, fetch)
        self.merge = merge.Answers(answers or os.path.join(folder, "merge"), tool, clone)
        self.hub.after = self.ask
        self.pulse, self.desk_repo = pulse.Pulse(desk), plan.get("desk_repo", "")
        self.hook, self.forwards = hook, []
        self.passing = secrets.token_hex(32)        # for the forwards of this run: gh takes a secret only in its command line, which others can see
        self.secret_file = os.path.join(folder, "hook.secret")

    def secret(self):
        """The secret of the webhook, made at the first use.  Only the owner of the folder can read it."""
        if not os.path.exists(self.secret_file):
            with open(os.open(self.secret_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                f.write(secrets.token_hex(32))
        with open(self.secret_file, encoding="utf-8") as f:
            return f.read().strip()

    def hooked(self):
        """Do webhooks bring the news?  A forward that has ended does not, and then the yard asks by itself."""
        return self.hook or bool(self.forwards) and all(f.poll() is None for f in self.forwards)

    def forward(self, repo, port):
        self.forwards.append(subprocess.Popen(["gh", "webhook", "forward", "--repo", repo, "--events", ",".join(hub.EVENTS),
                                               "--url", f"http://127.0.0.1:{port}/hook", "--secret", self.passing], stdin=subprocess.DEVNULL))

    # ---------- what there is to show ----------

    def ask(self):
        """Ask merge-ready about the pull requests that have a verdict of a review: these are on their way."""
        self.merge.ask([h["id"] for h in self.hub.picture["houses"] if h.get("gate") and h["id"].partition("#")[0] in self.hub.plan.get("merge", [])])

    def now_on(self):
        """{item: [(bot, state)]} from the desk.  A bare number means the repository that the desk works for."""
        found = {}
        for b in (self.pulse.now() or {"bots": []})["bots"]:
            if b["state"] not in BUSY:
                continue
            for repo, n, bare in hub.re.findall(r"([\w.-]+/[\w.-]+)#(\d+)|\b(?:PR|issue|задача)\s*#?(\d+)", b["task"], hub.re.I):
                found.setdefault(f"{repo}#{n}" if repo else f"{self.desk_repo}#{bare}", []).append((b["name"], b["state"]))
        return found

    def look(self):
        """The picture with the bots in it: houses that know their residents, by village."""
        picture, workers, now, answers = self.hub.picture, self.hub.workers(), self.now_on(), self.merge.read()[0]
        waits = {}
        for r in picture["roads"]:
            waits.setdefault(r["from"], []).append(r["to"])

        def people(key):
            return [{"name": n, **w} for n, w in workers.get(key, {}).items()], [{"name": n, "state": s} for n, s in now.get(key, [])]

        live = {h["pr"]: h["url"] for h in houses.open_houses().values()}
        villages = []
        for v in picture["villages"]:
            did, does = people(v["id"])
            villages.append({**v, "bots": did, "busy": does, "houses": []})
        villages.append({"id": NONE, "kind": "none", "name": "PR без задачи", "state": "works", "native": None, "url": None, "bots": [], "busy": [], "houses": []})
        by_id = {v["id"]: v for v in villages}
        for h in picture["houses"]:
            did, does = people(h["id"])
            whole = {**h, "bots": did, "busy": does, "after": waits.get(h["id"], []), "live": live.get(h["id"]), "way": merge.way(h, answers.get(h["id"]))}
            homes = [x for x in h.get("homes", []) if x["in"] in by_id] or [{"in": NONE, "why": None}]
            for x in homes:
                by_id[x["in"]]["houses"].append({**whole, "why": x["why"], "also": [y["in"] for y in homes if y != x]})
        return villages

    # ---------- pages ----------

    def page(self, title, body):
        at = self.hub.picture["at"]
        fresh = f"GitHub прочитан {ago(at)}." if at else "GitHub ещё не прочитан, это займёт около минуты."
        troubles = "".join(f"<br>{e(short(r))}: {e(t)}." for r, t in self.hub.troubles.items())
        return (f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{e(title)}</title><meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<link rel="icon" href="data:,"><style>{STYLE}</style></head><body><main><h1>{e(title)}</h1><p>{fresh}{troubles}</p>{body}</main></body></html>')

    def fitted(self, title, before, lines, after, more, start=0):
        """A page with as many lines as fit from line `start`, and a link to the next ones."""
        lines = list(lines)[start:]
        room = ROOM - len(self.page(title, before + after).encode()) - 300
        shown, left = fit(lines, room)
        if left and not shown:                      # one line alone is too long
            shown, left = [lines[0].encode()[:room].decode(errors="ignore")], len(lines) - 1
        end = f'<p><a href="{e(more + str(start + len(shown)))}">Дальше, ещё {left}</a></p>' if left else ""
        return self.page(title, before + "".join(shown) + end + after)

    def home(self, start=0):
        villages = self.look()
        def village(v):
            missing = list(dict.fromkeys(p["for"] for h in v["houses"] for p in h["places"] or [] if p["state"] != "done"))
            houses = "".join(f"<li>{link(h['url'], short(h['id']))} {e(h['name'][:70])}: {native(h)}{after(h)}{live(h)}</li>" for h in v["houses"])
            return (f"<h2>{link('/at?id=' + quote(v['id']), v['name'])}</h2><p>{belongs(v)}"
                    + (f"<br>Не хватает ревью: {e(', '.join(missing))}." if missing else "") + f"</p><ul>{houses}</ul>")
        roads = "".join(f"<h2>{link('/road?id=' + quote(m['id']), 'Дорога к вехе ' + m['name'])}</h2><p>{self.sum(m)}</p>" for m in self.hub.picture.get("milestones", []))
        lone = sum(v["kind"] == "issue" and v["native"] == "open" and not v["houses"] for v in villages)
        asked, drafts = self.ways()
        known = [h["way"]["answer"] for h in asked if h["way"]["answer"]]
        ready = known.count("YES")
        news = "".join(map(self.news_line, self.hub.news(5))) or "<li>Новостей ещё нет.</li>"
        return self.fitted("Верфь: задачи и PR", roads + f'<h2><a href="/path">Путь к слиянию</a></h2><p>Можно сливать: {ready}, ещё в пути: {len(known) - ready}, без ответа скрипта: {len(asked) - len(known) + drafts}.</p><h2>Новое на GitHub</h2><ul>{news}</ul><p><a href="/news">Все новости</a></p>',
                           [village(v) for v in villages if v["houses"]],
                           f'<h2>Остальное</h2><p><a href="/open">Задачи, для которых ещё нет PR: {lone}</a></p>'
                           '<p>Программам и curl: <a href="/now">/now</a> и <a href="/merge">/merge</a> и <a href="/milestone">/milestone</a> строками, <a href="/map">/map</a> в JSON.</p>', "/?from=", start)

    def village(self, id_, start=0):
        villages = self.look()
        v, names = next((v for v in villages if v["id"] == id_), None), {v["id"]: v["name"] for v in villages}
        if v is None:
            return None
        def house(h):
            also = f"<br>Относится и к: {', '.join(link('/at?id=' + quote(k), names[k]) for k in h['also'])}." if h["also"] else ""
            places = "".join(f"<li>{e(p['for'])}: {PLACES[p['state']]}{', ' + e(p['who']) if p['who'] else ''}</li>" for p in h["places"] or [])
            return (f"<h2>{link(h['url'], short(h['id']))} {e(h['name'])}</h2><p>{native(h).capitalize()}{after(h)}{live(h)}.{busy(h)}<br>{worked(h)}{also}</p>" + (way(h) if h["way"]["answer"] else "")
                    + (f"<h3>Какие ревью нужны для {e(short(h['id']))}</h3><ul>{places}</ul>" if places else ""))
        return self.fitted(v["name"], f'<p><a href="/">Вся верфь</a></p><p>{belongs(v)}{busy(v)}{"<br>" + worked(v) if v["bots"] else ""}</p>',
                           map(house, v["houses"]), "", f"/at?id={quote(id_)}&from=", start)

    def houses(self):
        """Each pull request once, also when it belongs to several issues."""
        return {h["id"]: h for v in self.look() for h in v["houses"]}

    def milestone(self, id_):
        """The milestone with this id, without one the first."""
        return next((m for m in self.hub.picture.get("milestones", []) if id_ in (None, m["id"])), None)

    def sum(self, m):
        """Where the milestone stands, counted as GitHub does."""
        def count(items, *native):
            return sum(i["native"] in native and i.get("counted", True) for i in items)
        due = f"Срок {day(m['due'])}{', он прошёл' if m['native'] == 'open' and m['due'] < time.strftime('%Y-%m-%d', time.gmtime()) else ''}." if m["due"] else "Срока нет."
        state = "" if m["native"] == "open" else " Веха закрыта."
        thrown = count(m["prs"], "closed")
        return (f"{due}{state} Осталось: задач {count(m['issues'], 'open')}, PR {count(m['prs'], 'open', 'draft')}. "
                f"Сделано: задач {count(m['issues'], 'closed', 'dropped')}, PR {count(m['prs'], 'merged')}" + (f", ещё {thrown} закрыто без слияния" if thrown else "") + ".")

    def road(self, id_, start=0, rest=False):
        """The road to a milestone: its issues are yards beside it, their pull requests are houses.  What is not done comes first.

        A pull request that joins several issues stands in each of their yards.  `rest` shows what was closed and has no yard."""
        m = self.milestone(id_)
        if m is None:
            return None
        houses, yards, here = self.houses(), {i["id"]: [] for i in m["issues"]}, f"/road?id={quote(m['id'])}"
        lone = [p for p in m["prs"] if not any(k in yards for k in p["issues"])]
        for p in m["prs"]:
            for k in p["issues"]:
                if k in yards:
                    yards[k].append(p)
        def house(p, yard=None):
            h, also = houses.get(p["id"]), [short(k) for k in p["issues"] if k in yards and k != yard]
            said = HOUSES[stage(p, h)] + (", " + native(h).partition(", ")[2] if h and p["native"] in ("open", "draft") else "") + (after(h) + live(h) if h else "")
            others = [short(k) for k in p["issues"] if k not in yards]
            return (f"<li>{drawing(stage(p, h))}{link(p['url'], short(p['id']))} {e(p['name'])}: {said}."
                    + (f" Тот же дом стоит и во дворе {e(', '.join(also))}." if also else "") + (f" Относится к {e(', '.join(others))}, эта задача не в вехе." if others else "")
                    + (f" {link('/receipt?id=' + quote(p['id']), 'Квитанция ' + short(p['id']))}." if p["native"] == "merged" else "")
                    + ("" if p["counted"] else " Сам PR к вехе не приписан.") + (busy(h) if h else "") + "</li>")
        def yard(i):
            mine = yards[i["id"]]
            state = {"open": "Задача открыта", "closed": "Задача закрыта", "dropped": "Задача закрыта без работы"}[i["native"]]
            if i["native"] == "open" and mine and all(p["native"] == "merged" for p in mine):
                state += ", хотя все её PR уже влиты"
            empty = f"<li>{drawing('plot')}{HOUSES['plot']}.</li>" if i["native"] == "open" else "<li>PR, который называет эту задачу, в вехе нет.</li>"
            return f"<h2>{link(i['url'], short(i['id']))} {e(i['name'])}</h2><p>{state}.</p><ul>{''.join(house(p, i['id']) for p in mine) or empty}</ul>"
        done = [p for p in lone if p["native"] in ("merged", "closed")]
        going = [p for p in lone if p not in done]
        drawings = '<svg width="0" height="0" style="position:absolute" aria-hidden="true">' + "".join(
            f'<symbol id="{k}" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.5">{d}</g></symbol>' for k, d in DRAWINGS.items()) + "</svg>"
        if rest:
            return self.fitted(f"Веха {m['name']}: готовое без задачи", f'{drawings}<p><a href="{e(here)}">Дорога к вехе</a></p><ul>', map(house, done), "</ul>", here + "&rest=1&from=", start)
        blocks = [yard(i) for i in sorted(m["issues"], key=lambda i: i["native"] != "open")]
        if going:
            blocks.insert(sum(i["native"] == "open" for i in m["issues"]), f"<h2>В работе без задачи</h2><p>Эти PR в вехе есть, но задачу из неё не называют.</p><ul>{''.join(map(house, going))}</ul>")
        return self.fitted(f"Дорога к вехе {m['name']}", f'{drawings}<p><a href="/">Вся верфь</a>, {link(m["url"], "веха на GitHub")}</p><p>{self.sum(m)}</p>'
                           "<p>Двор у дороги это задача, дом в нём это PR. Крыша появляется, когда merge-ready разрешил слияние, и новый код её снимает.</p>", blocks,
                           f'<h2>Готовое без задачи</h2><p><a href="{e(here)}&amp;rest=1">Ещё {len(done)} закрытых PR, которые не называют задачу из вехи</a></p>' if done else "", here + "&from=", start)

    def receipt(self, id_):
        """The receipt of a merged pull request of a milestone.  None: there is no such one; "" in its place: nobody signed it."""
        p = next((p for m in self.hub.picture.get("milestones", []) for p in m["prs"] if p["id"] == id_ and p["native"] == "merged"), None)
        if p is None:
            return None
        whole, files, units = self.hub.finished(id_)
        if not units:
            return p, ""
        changed = []
        for f in files:
            how, word = FILES.get(f["status"], ("changed", "изменён"))
            changed.append((f["filename"], how, f"{word} {f['filename']} (+{f['additions']}, -{f['deletions']})"))
        (who, kind, model), *others = units
        return p, receipt.make(who, kind, whole["title"], hub.seconds(whole["merged_at"]), changed, max(0, whole["changed_files"] - len(changed)), model=model,
                               told_by="github", version=whole["head"]["sha"], url=p["url"], others=others)

    def receipt_page(self, id_, as_json=False):
        """The receipt as a page or as fu-receipt/1.  The code of the answer, its type and its text."""
        try:
            found = self.receipt(id_)
        except (hub.Limit, OSError, ValueError, KeyError) as why:
            print(f"yard: receipt of {id_}: {why!r}", file=sys.stderr)
            return 503, "text/plain", "GitHub сейчас не отвечает, попробуйте позже.\n"
        if found is None or as_json and not found[1]:
            return 404, "text/plain", None
        p, r = found
        if as_json:
            return 200, "application/json", json.dumps(r, ensure_ascii=False)
        said = "".join(f"<li><strong>{e(title)}:</strong> {e(text)}</li>" for title, text in receipt.lines(r)) if r else ""
        more = f"<ul>{said}</ul><p>Влит {day(time.strftime('%Y-%m-%d', time.gmtime(r['at'])))}, версия {r['version'][:8]}.</p>" if r else "<p>Кто сделал, неизвестно: ни один юнит не подписал коммиты.</p>"
        return 200, "text/html", self.page(f"Квитанция {short(id_)}", f'<p><a href="/road">Дорога к вехе</a>, {link(p["url"], "PR на GitHub")}</p>{more}')

    def ways(self):
        """The pull requests of the repositories with the rule, the nearest to the merge first, and how many drafts nobody asked about."""
        houses = [h for h in self.houses().values() if h["id"].partition("#")[0] in self.hub.plan.get("merge", [])]
        asked = [h for h in houses if h["way"]["answer"] or h["native"] != "draft"]
        asked.sort(key=lambda h: (("YES", "WAITING", "NO", None).index(h["way"]["answer"]), -sum(c["state"] == "clean" for c in h["way"]["checks"]), -int(h["id"].partition("#")[2])))
        return asked, len(houses) - len(asked)

    def path(self, start=0):
        asked, drafts = self.ways()
        def house(h):
            asked = f" Скрипт отвечал {ago(h['way']['at'])}." if h["way"]["at"] else ""
            return f"<h2>{link(h['url'], short(h['id']))} {e(h['name'])}</h2><p>{native(h).capitalize()}. Версия {h['head'][:8]}.{asked}</p>{way(h)}"
        answers, bad = self.merge.read()
        said = "Ответов merge-ready ещё нет." if not answers and not bad else "" if not bad else f"Файлов с ответами, которые не читаются: {bad}."
        return self.fitted("Путь к слиянию", '<p><a href="/">Вся верфь</a></p><p>PR готов, когда CI, Astra и dsh чистые на одной и той же версии. Новый код обесценивает прежние ревью. '
                           f"Ответ даёт скрипт merge-ready, сливает Andy. {said}</p>", map(house, asked),
                           f"<p>Черновиков без ответа скрипта: {drafts}.</p>", "/path?from=", start)

    def open(self, start=0):
        lines = [f"<li>{link(v['url'], short(v['id']))} {e(v['name'])}. {worked(v)}{busy(v)}</li>"
                 for v in self.look() if v["kind"] == "issue" and v["native"] == "open" and not v["houses"]]
        return self.fitted("Задачи без PR", '<p><a href="/">Вся верфь</a></p><ul>', lines, "</ul>", "/open?from=", start)

    def news_line(self, n):
        title = n["title"] or next((h["name"] for h in self.hub.picture["houses"] if h["id"] == n["item"]), "")
        return (f"<li>{ago(n['at'])}: {link('https://github.com/' + n['item'].replace('#', '/issues/'), short(n['item']))} {e(title)}: "
                f"{NEWS[n['kind']]}, {e(ACTIONS.get(n['action'], n['action']))}{e(', ' + n['bot'] if n['bot'] else '')}</li>")

    def news(self, start=0):
        return self.fitted("Новости верфи", '<p><a href="/">Вся верфь</a></p><ul>', map(self.news_line, self.hub.news(hub.NEWS_KEPT)), "</ul>", "/news?from=", start)

    # ---------- for programs ----------

    def text(self):
        """One line for each pull request, tabs between the fields."""
        villages, houses = self.look(), {}
        for v in villages:
            for h in v["houses"]:
                houses.setdefault(h["id"], (h, []))[1].append(v["name"])
        lines = [f"{h['id']}\t{h['native']}\t{h['ci'] or '-'}\t{'; '.join(names)}\t"
                 f"{','.join(p['id'] for p in h['places'] or [] if p['state'] != 'done') or '-'}\t{','.join(b['name'] for b in h['busy']) or '-'}\t{h['name']}\n"
                 for h, names in houses.values()]
        shown, left = fit(lines, ROOM - 300)
        return "# pr, state, checks, issues or directions, missing reviews, at work now, title\n" + "".join(shown) + (f"# left out: {left}\n" if left else "")

    def road_text(self, id_):
        """One line for each pull request of a milestone and for each issue without one, the open ones first."""
        m = self.milestone(id_)
        if m is None:
            return None
        houses, taken = self.houses(), {k for p in m["prs"] for k in p["issues"]}
        rows = [(stage(p, houses.get(p["id"])), p["id"], ",".join(p["issues"]) or "-", p["name"]) for p in m["prs"]]
        rows += [("plot" if i["native"] == "open" else i["native"], "-", i["id"], i["name"]) for i in m["issues"] if i["id"] not in taken]
        rows.sort(key=lambda r: r[0] in ("light", "gone", "closed", "dropped"))
        shown, left = fit(["\t".join(r) + "\n" for r in rows], ROOM - 600)
        return (f"# milestone {m['name']}, {m['native']}, due {m['due'] or '-'}, {m['id']}\n# open issues: {' '.join(i['id'] for i in m['issues'] if i['native'] == 'open')[:300] or '-'}\n"
                "# state, pr, issues, title\n" + "".join(shown) + (f"# left out: {left}\n" if left else ""))

    def path_text(self):
        """One line for each pull request on its way."""
        asked, drafts = self.ways()
        lines = []
        for h in asked:
            checks = {c["id"]: c["state"] for c in h["way"]["checks"]}
            left = sum(sum((c["open"] or {}).values()) for c in h["way"]["checks"])
            lines.append("\t".join([h["id"], h["way"]["answer"] or "-", h["way"]["why"], *(checks.get(c, "-") for c in CHECKS),
                                    str(left), str(sum(c["waived"] for c in h["way"]["checks"])), h["head"][:8], h["name"]]) + "\n")
        shown, left = fit(lines, ROOM - 300)
        return (f"# pr, answer, why, {', '.join(CHECKS)}, findings, of them waived, head, title\n"
                + "".join(shown) + (f"# left out: {left}\n" if left else "") + f"# drafts without an answer: {drafts}\n")

    def map(self, only=None):
        """The words of the engine of the town.  Without `only` just the villages, with it all of one village."""
        villages = self.look()
        found = {"format": "fu-map/1", "town": os.environ.get("DESK_TOWN", "freeunit"), "source": "github", "at": self.hub.picture["at"], "left_out": 0}
        if only is None:
            items = [{**{k: v[k] for k in ("id", "kind", "name", "state", "native", "url")}, "houses": len(v["houses"])} for v in villages]
            shown, found["left_out"] = fit([json.dumps(i, ensure_ascii=False) + ", " for i in items], ROOM - 300)
            return {**found, "villages": items[:len(shown)]}
        v = next((v for v in villages if v["id"] == only), None)
        if v is None:
            return None
        found["villages"] = [{k: v[k] for k in ("id", "kind", "name", "state", "native", "url")}]
        houses = [{**{k: h[k] for k in ("id", "kind", "name", "state", "native", "url", "ci", "conflict", "why", "also", "places", "live", "way")}, "in": v["id"]} for h in v["houses"]]
        homes = [(h["id"], h) for h in v["houses"]] + [(v["id"], v)]
        bots = [{"id": f"{b['name']}@{at}", "in": at, "kind": "bot", "name": b["name"], "state": "off", "native": ",".join(b["roles"]), "url": None} for at, h in homes for b in h["bots"]]
        bots += [{"id": f"{b['name']}@{at}", "in": at, "kind": "bot", "name": b["name"], "state": "works", "native": b["state"], "url": None} for at, h in homes for b in h["busy"]]
        roads = [{"from": h["id"], "to": to} for h in v["houses"] for to in h["after"]]
        for name, items in (("houses", houses), ("residents", bots), ("roads", roads)):
            room = ROOM - 200 - len(json.dumps(found, ensure_ascii=False).encode())
            shown, left = fit([json.dumps(i, ensure_ascii=False) + ", " for i in items], room)
            found[name], found["left_out"] = items[:len(shown)], found["left_out"] + left
        return found

    # ---------- the server ----------

    def take(self, env):
        """An event of a webhook.  Nothing in it is read before the signature is checked."""
        if not (self.hook or self.forwards):
            return 404, "no webhook here\n"
        try:
            size = int(env.get("CONTENT_LENGTH") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= BODY_MAX:
            return 413, "too large or empty\n"
        body = env["wsgi.input"].read(size)
        good = ([self.secret()] if self.hook else []) + ([self.passing] if any(f.poll() is None for f in self.forwards) else [])
        if not any(hub.signed(s, body, env.get("HTTP_X_HUB_SIGNATURE_256", "")) for s in good):
            return 403, "wrong signature\n"
        kind, key = env.get("HTTP_X_GITHUB_EVENT", ""), env.get("HTTP_X_GITHUB_DELIVERY", "")
        try:
            new = bool(key) and self.hub.event(kind, key, json.loads(body))
        except (ValueError, KeyError, TypeError, AttributeError):
            return 400, "not an event in JSON\n"
        if new:
            self.hub.wake.set()
        return 202, "new\n" if new else "nothing new\n"

    def __call__(self, env, start):
        path, form = env.get("PATH_INFO", "/"), {k: v[0] for k, v in parse_qs(env.get("QUERY_STRING", "")).items()}
        first = int(form["from"]) if form.get("from", "").isascii() and form.get("from", "").isdigit() else 0
        code, kind, found = 200, "text/html", None
        if env["REQUEST_METHOD"] == "POST":     # a webhook comes under the name of its tunnel, and its signature is checked
            code, found = self.take(env) if path == "/hook" else (404, "no such page\n")
            kind = "text/plain"
        elif not LOCAL.fullmatch(env.get("HTTP_HOST", "")):
            code, kind, found = 403, "text/plain", "only for this computer\n"
        elif path == "/":
            found = self.home(first)
        elif path == "/at":
            found = self.village(form.get("id", ""), first)
        elif path == "/road":
            found = self.road(form.get("id"), first, "rest" in form)
        elif path == "/receipt":
            code, kind, found = self.receipt_page(form.get("id", ""), form.get("format") == "json")
        elif path == "/milestone":
            kind, found = "text/plain", self.road_text(form.get("id"))
        elif path == "/open":
            found = self.open(first)
        elif path == "/news":
            found = self.news(first)
        elif path == "/path":
            found = self.path(first)
        elif path == "/merge":
            kind, found = "text/plain", self.path_text()
        elif path == "/now":
            kind, found = "text/plain", self.text()
        elif path == "/map":
            kind, found = "application/json", self.map(form.get("in"))
            found = found and json.dumps(found, ensure_ascii=False)
        if found is None:
            code, kind, found = 404, "text/plain", "no such page\n"
        body = found.encode()
        names = {200: "OK", 202: "Accepted", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 413: "Content Too Large", 503: "Service Unavailable"}
        start(f"{code} {names[code]}", [("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                                        ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; img-src data:")])
        return [body]


def native(h):
    found = [STATES["starts" if h["native"] == "draft" else "works"]]
    if h["state"] == "nodata":
        found.append("подробности ещё не прочитаны")
    else:
        found += [CI[h["ci"]]] + ["конфликт с основной веткой"] * h["conflict"]
    return ", ".join(found)


def live(h):
    return f", {link(h['live'], 'домик ' + short(h['id']) + ' открыт')}" if h["live"] else ""


def after(h):
    return f", ждёт {', '.join(map(short, h['after']))}" if h["after"] else ""


def way(h):
    """The checks of the rule in their order, then what the owner waived.  Words and not colours, for everybody who reads."""
    w = h["way"]
    def check(c):
        said = CLEAN[c["state"]]
        if c["open"] and any(c["open"].values()):
            said += ": " + ", ".join(f"{LEVELS[k]} {n}" for k, n in c["open"].items() if n) + (f", из них снято {c['waived']}" if c["waived"] else "")
        elif c["open"] is None and c["text"]:
            said += f" ({c['text']})"
        said += f", проверяли {c['head'][:8]}" if c["state"] == "old" else f", перенесено с {c['head'][:8]}, код не менялся" if c["carried"] else ""
        return f"<li>{e(CHECKS.get(c['id'], c['id']))}: {e(said)}</li>"
    waivers = "".join(f"<li>{e(CHECKS.get(x['from'], x['from']))}, {x['count']}: {e(x['why'])} ({e(x['by'])})</li>" for x in w["waivers"])
    return (f"<p><strong>{ANSWERS[w['answer']].capitalize()}</strong>{': ' + WHYS[w['why']] if w['why'] in WHYS else ''}.</p>"
            + (f"<ol>{''.join(map(check, w['checks']))}</ol>" if w["checks"] else "")
            + (f"<h3>Снятые замечания в {e(short(h['id']))}</h3><ul>{waivers}</ul>" if waivers else ""))


def belongs(v):
    if v["kind"] == "issue":
        return f"Задача на GitHub: {link(v['url'], short(v['id']))}, {'открыта' if v['native'] == 'open' else 'закрыта'}."
    return "Общей задачи на GitHub пока нет, PR собраны по плану." if v["kind"] == "direction" else "Ни текст PR, ни план не говорят, к чему они относятся."


def worked(v):
    if not v["bots"]:
        return "Подписей юнитов нет."
    return "Работали: " + ", ".join(f"{e(b['name'])} ({', '.join(ROLES[r] for r in b['roles'])}{', последнюю версию' if b['now'] else ''})" for b in v["bots"]) + "."


def busy(v):
    return "".join(f" {e(b['name'])} сейчас: {OPS_STATES[b['state']]}." for b in v["busy"])


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def main():
    p = argparse.ArgumentParser(description="Issues, pull requests and the bots on them.")
    p.add_argument("--port", type=int, default=8241)
    p.add_argument("--folder", default=os.path.expanduser("~/.local/share/fu-yard"))
    p.add_argument("--plan", default=os.path.join(HERE, "plan.json"))
    p.add_argument("--desk", default="https://freeunit.andypost.dev/control/bot/town.json", help="where to read what the bots do now")
    p.add_argument("--answers", metavar="DIR", help="answers of merge-ready, a file for each, else merge/ in the folder")
    p.add_argument("--merge-ready", metavar="PROGRAM", help="tools/merge-ready of freeunit-harness: ask it after each round")
    p.add_argument("--merge-git", metavar="CLONE", help="a clone of the repository for merge-ready --git; it fetches into it")
    p.add_argument("--hook", action="store_true", help="take events of a webhook at /hook")
    p.add_argument("--forward", action="append", default=[], metavar="OWNER/REPO", help="get the events of a repository through gh")
    args = p.parse_args()
    with open(args.plan, encoding="utf-8") as f:
        plan = json.load(f)
    if args.forward and set(args.forward) != set(plan["repos"]):
        print("Из остальных репозиториев плана новости придут раз в 10 минут.", file=sys.stderr)
    if args.forward and shutil.which("gh") is None:
        sys.exit("Нужна программа gh с расширением: gh extension install cli/gh-webhook")
    yard = Yard(args.folder, plan, args.desk, args.hook, answers=args.answers, tool=args.merge_ready, clone=args.merge_git)
    with make_server("127.0.0.1", args.port, yard, Server, Quiet) as server:
        if args.hook:
            print(f"Секрет веб-хука лежит в файле {yard.secret_file}")
            yard.secret()
        for repo in args.forward:
            yard.forward(repo, args.port)
        threading.Thread(target=yard.hub.watch, args=(yard.hooked,), daemon=True).start()
        print(f"Верфь: http://127.0.0.1:{args.port}/")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            for f in yard.forwards:
                f.terminate()                       # GitHub removes the webhook of a forward that is gone


if __name__ == "__main__":
    main()
