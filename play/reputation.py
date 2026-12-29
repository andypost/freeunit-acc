"""Reputation of the units of a town: experience, skill and strength, each from what the player decided.

  XP     what a unit has done: the weight of each accepted report, set by the player at that moment.  It stays
         with the unit and is never taken away.  Price, model and duels do not change it.
  Skill  how much was right of what was checked, apart for each branch and each incarnation: the model, the
         program with its version, the effort and the prompt.  A new incarnation proves its skill again.
  HP     what is left today of the limit that ends first.  Unknown when the unit told no limit.

None of them gives a right to merge or to publish.  People are not mixed with bots.  The rules are those of
"XP, HP и навыки ботов FreeUnit"; its thresholds are proposals.  The name of a model, its price and the time of
the work are what the program of the unit said.
"""

import html
import json
import statistics
import time
from contextlib import closing

import bots
import desk
import screen

FIRST, RIGHT = 20, 16                               # so many of the first checked ones must be right to prove a skill
BRANCHES = {"code": "код", "docs": "документация", "search": "поиск", "models": "модели", "town": "город"}
WEIGHTS = {"0": "0, это уже было известно", "1": "1, мелочь или проверка без находок", "2": "2", "3": "3", "5": "5", "8": "8, очень трудно"}
OTHER = "разное"
e = html.escape


def money(cost):
    """Millionths of a dollar in words."""
    if cost is None:
        return "нет данных"
    if cost == 0:
        return "0"
    cents = cost / 10_000
    if cents < 0.001:
        return "меньше 0,001 цента"
    if cents >= 100:
        return f"${cents / 100:.2f}".replace(".", ",")
    return (f"{cents:.1f}" if cents >= 1 else f"{float(f'{cents:.2g}'):.4f}".rstrip("0")).replace(".", ",") + " цента"


def seconds(n):
    return "нет данных" if n is None else f"{n} с" if n < 120 else f"{n // 60} мин" if n < 7200 else f"{n // 3600} ч"


def mean(values):
    return round(statistics.mean(values)) if values else None


class Skill:
    """Right of checked.  Whether it is proven depends on the first ones only, so later luck does not change it."""

    def __init__(self):
        self.right = self.checked = 0
        self.proven = None

    def add(self, right, checked):
        self.right, self.checked = self.right + right, self.checked + checked
        if self.proven is None and self.checked >= FIRST:
            self.proven = self.right * FIRST >= RIGHT * self.checked

    def json(self):
        return {"right": self.right, "checked": self.checked, "proven": self.proven}


def skill_text(s):
    if not s["checked"]:
        return "нет данных"
    if s["proven"] is None:
        return f"верно {s['right']} из {s['checked']}"
    return f"{round(100 * s['right'] / s['checked'])} %, {'доказан' if s['proven'] else 'не доказан'}"


def strength(db, name, now):
    """Percent, or None.  A limit without its total or past its end says nothing."""
    left = [r["rest"] / r["total"] for r in db.execute("SELECT rest, total FROM limits WHERE name = ? AND total > 0 AND (until IS NULL OR until > ?)", (name, now))]
    if not left:
        return None
    letters = desk.MORE.get(name, (desk.WAITING_MAX, desk.DAY_MAX))[1]
    return max(0, min(100, round(100 * min([*left, 1 - desk.sent_today(db, name) / letters]))))


def count(duels):
    """Everything of the page.  duels: the answers of the duels that the player decided, see duel.py."""
    now, units, models = int(time.time()), {}, {}
    with closing(bots.database()) as auth:
        kinds = {r["name"]: r["kind"] for r in auth.execute("SELECT name, kind FROM contributors")}
        auth.execute("COMMIT")

    def model_line(name):
        return models.setdefault(name, {"name": name, "skill": Skill(), "duels": 0, "won": 0, "costs": [], "works": []})
    with closing(desk.database()) as db:
        for r in db.execute("SELECT letters.*, held, found, (SELECT max(end - start) FROM takes WHERE letter = letters.id) AS path "
                            "FROM letters LEFT JOIN checks ON checks.letter = letters.id WHERE kind IN ('finding', 'fact') ORDER BY letters.id"):
            u = units.setdefault(r["name"], {"name": r["name"], "kind": kinds.get(r["name"], "agent"), "xp": 0, "accepted": 0, "returned": 0,
                                             "waits": 0, "paths": [], "lives": {}})
            good = {"accepted": 1, "shown": 1, "refused": 0}.get(r["state"])
            u["accepted" if good else "waits" if good is None else "returned"] += 1
            u["paths"] += [] if r["path"] is None else [r["path"]]
            life = u["lives"].setdefault((r["model"] or "", r["way"] or ""), {"since": r["time"], "skills": {}})
            life["last"] = r["id"]
            m = model_line(r["model"]) if r["model"] else None
            if m:
                m["costs"] += [] if r["cost"] is None else [r["cost"]]
                m["works"] += [] if r["work"] is None else [r["work"]]
            if good is None:
                continue
            if good:
                u["xp"] += 1 if r["weight"] is None else r["weight"]
            right, checked = (r["held"], r["found"]) if r["found"] else (good, 1)
            life["skills"].setdefault(r["branch"] or "", Skill()).add(right, checked)
            if m:
                m["skill"].add(right, checked)
        for u in units.values():
            u["hp"] = strength(db, u["name"], now)
        db.execute("COMMIT")
    for a in duels:
        # Only the program knows its default model; the name that it told joins the duel with its reports.
        m = model_line(a["model"] or a["label"])
        m["duels"] += 1
        m["won"] += a["choice"] == str(a["place"])
        m["costs"] += [] if a["cost"] is None else [a["cost"]]
        m["works"] += [] if a["seconds"] is None else [a["seconds"]]
    for m in models.values():
        m["skill"], m["cost"] = m["skill"].json(), mean(m.pop("costs"))
        m["work"] = int(statistics.median(works)) if (works := m.pop("works")) else None
    for u in units.values():
        u["path"] = int(statistics.median(paths)) if (paths := u.pop("paths")) else None
        lives = sorted(u["lives"].items(), key=lambda x: -x[1]["last"])
        u["lives"] = [{"model": model, "way": way, "since": bots.stamp(x["since"]), "now": i == 0,
                       "skills": {b: s.json() for b, s in x["skills"].items()}} for i, ((model, way), x) in enumerate(lives)]

    def by_skill(m):
        s = m["skill"]
        return (s["proven"] is None, -(s["right"] / s["checked"]) if s["proven"] is not None else 0, m["name"])
    return {"format": "fu-reputation/1", "models": sorted(models.values(), key=by_skill), "units": sorted(units.values(), key=lambda u: u["name"])}


def trust(found):
    """Only how many works of a unit the player accepted, for a program that decides how closely to look."""
    return {"format": "fu-trust/1", "sources": {f"unit:{u['name']}": {"accepted": u["accepted"]} for u in found["units"]}}


def life_text(x, person):
    who = ", ".join(filter(None, (x["model"], x["way"]))) or ("" if person else "воплощение неизвестно")
    skills = "; ".join(f"{BRANCHES.get(b, OTHER)}: {skill_text(s)}" for b, s in x["skills"].items()) or "ещё ничего не проверено"
    return ("" if x["now"] else "Раньше, для нынешнего не считается. ") + (f"{who}. " if who else "") + f"Навыки: {skills}."


def unit_html(u):
    hp = "неизвестно" if u["hp"] is None else f"{u['hp']} %"
    lives = u["lives"][:4]
    more = f"<li>И ещё прежних воплощений: {len(u['lives']) - 4}.</li>" if len(u["lives"]) > 4 else ""
    return (f'<h3 id="unit-{e(u["name"])}">{e(u["name"])}</h3><p>XP {u["xp"]}. HP {hp}. Принято {u["accepted"]}, возвращено {u["returned"]}, ждёт {u["waits"]}. '
            f'Путь от задания до отчёта: {seconds(u["path"])}.</p>'
            f'<ul>{"".join(f"<li>{e(life_text(x, u["kind"] == "person"))}</li>" for x in lives)}{more}</ul>')


def models_html(rows):
    if not rows:
        return "<p>Пока ни один отчёт не назвал модель.</p>"
    lines = [f'<tr><th scope="row">{e(m["name"])}</th>' + "".join(f"<td>{e(c)}</td>" for c in (
        skill_text(m["skill"]), f"побед {m['won']} из {m['duels']}" if m["duels"] else "не было", money(m["cost"]), seconds(m["work"]))) + "</tr>" for m in rows]
    shown, left = screen.fit(lines, 3500)
    head = "".join(f'<th scope="col">{h}</th>' for h in ("Модель", "Проверено", "Дуэли", "Цена", "Работа"))
    return ('<div role="region" aria-label="Модели" tabindex="0" style="overflow-x:auto"><table style="border-spacing:.5rem .3rem;text-align:left;white-space:nowrap;overflow-wrap:normal">'
            f'<tr>{head}</tr>{"".join(shown)}</table></div>' + (f"<p>И ещё {left}.</p>" if left else ""))


def units_html(units, room):
    shown, left = screen.fit(map(unit_html, units), room)
    return ("".join(shown) or "<p>Пока никого.</p>") + (f"<p>И ещё {left}.</p>" if left else "")


def page(found):
    people = [u for u in found["units"] if u["kind"] == "person"]
    return screen.page("Репутация юнитов", f"""
<p>Юнит это любой участник города: человек, бот или скрипт. XP и навыки следуют из ваших решений по отчётам.</p>
<h2>Модели</h2>{models_html(found["models"])}
<h2>Люди</h2>{units_html(people, 2000)}
<h2>Боты и скрипты</h2>{units_html([u for u in found["units"] if u["kind"] != "person"], 4000)}
<h2>Что это значит</h2>
<ul><li>XP это трудность принятых отчётов, её ставите вы. XP остаётся у юнита навсегда. Дуэли его не дают.</li>
<li>Навык это доля верного среди проверенного. Он доказан, если среди первых {FIRST} верны хотя бы {RIGHT}, а до этого видны только числа.
Новая модель, программа или промпт доказывают навык заново.</li>
<li>HP это остаток сегодняшнего лимита. Он известен, если юнит о нём сообщил.</li>
<li>Цена и работа это среднее за один ответ. Их и модель называет программа юнита. По подписке вы платите иначе.</li>
<li>Прав ни XP, ни навык не дают.</li></ul>
<p><a href="/duels">Дуэли моделей</a>. Программам: <a href="/reputation?format=json">то же в JSON</a>. <a href="/">В город</a></p>""")


def fitting(found, *keys):
    """The same, short enough for one answer: the ends of the lists are left out and counted."""
    for key in keys:
        items = found[key]
        shown = screen.fit((json.dumps(i, ensure_ascii=False) + ", " for i in items), (screen.ROOM - 500) // len(keys))[0]
        found[key], found[key + "_left_out"] = items[:len(shown)], len(items) - len(shown)
    return found


def judge(number):
    """The answer to a report with its worth, on the page of the report."""
    def options(items):
        return "".join(f'<option value="{k}">{e(v)}</option>' for k, v in items)
    return (f'<h2>Ваш ответ</h2><form method="post" action="/letter"><input type="hidden" name="id" value="{number}">'
            f'<label for="branch">О чём отчёт</label><select id="branch" name="branch"><option value="">{OTHER}</option>{options(BRANCHES.items())}</select>'
            f'<label for="weight">Трудность, столько XP получит юнит</label><select id="weight" name="weight">'
            f'{options(sorted(WEIGHTS.items(), key=lambda x: x[0] != "1"))}</select>'
            f'<button name="good" value="1">Принять отчёт {number}</button><button name="good" value="0">Вернуть отчёт {number}</button></form>')
