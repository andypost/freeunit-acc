"""The morning news of the town: what broke in the night and what was done, one phrase and a list with sources.

Nothing is stored and no model writes it.  The phrase is counted anew from the journal of the desk, so a report
that was accepted since, or a task that somebody did after all, is told as it is now.  Only the end of the night
is remembered, in memory: the moment when somebody first opened the page in the morning.

What counts as broken is a closed list, see `facts`.  A free text of a unit is never read as an alarm.
"""

import os
import re
import sys
import time

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "town"))
try:
    import weather
except ImportError:                                 # a town without the counter of weather
    weather = None

EVENING, MORNING, NOON = 20, 5, 12                  # hours here: the night begins, news of a new day, the latest end of a night
NIGHT, CHECK = "night", "Ночная смена: "            # the resident of the nightly check (night/shift.py) and the start of its title
ALARM, CALM = "Тревога: ", "Тревога снята: "        # a step of an observer; the same words after both
FAILED = "не вышло: "                               # a step of bot.py that could not do its task
NOW = 600                                           # seconds: the weather is known only for now, so only for a night that ended just now
NAMED, TITLE = 2, 80                                # things that the phrase names, the rest is counted; characters of one name
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
GAVE_BACK = {"silent": "{} больше не отвечает, задание {} вернулось на доску", "limit": "у {} кончился лимит, задание {} вернулось на доску",
             "access": "у {} нет доступа для задания {}"}


def hour_of(day, hour, before=0):
    return int(time.mktime((day.tm_year, day.tm_mon, day.tm_mday - before, hour, 0, 0, 0, 0, -1)))


def night(now, asked=None):
    """(name of the day, start, latest end) of the news that are shown at this moment.

    asked: the moment of the command "gather now", which also works before the morning."""
    day = time.localtime(now if asked else now - MORNING * 3600)
    return time.strftime("%Y-%m-%d", day), hour_of(day, EVENING, before=1), asked or min(int(now), hour_of(day, NOON))


def clock(at):
    return time.strftime("%H:%M", time.localtime(at))


def short(text):
    text = " ".join(text.split())
    return text if len(text) <= TITLE else text[:TITLE - 1].rstrip() + "…"


def many(n, one, few, more):
    return f"{n} " + (one if n % 10 == 1 and n % 100 != 11 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else more)


# ---------- the facts ----------

def facts(db, titles, start, end):
    """What the journal of the desk says about the night, as {"broken", "fixed", "done", "check", "seen", "from"}.

    This is the only place that reads the journal: another source of events replaces this function.
    A line after the end only says that something was repaired.  "from": where the journal begins, if that is later.
    """
    rows = db.execute("SELECT moves.*, letters.text AS title, letters.state, letters.name AS author FROM moves LEFT JOIN letters ON letters.id = moves.letter "
                      "WHERE moves.time >= ? ORDER BY n", (start,)).fetchall()
    first = db.execute("SELECT n, time FROM moves ORDER BY n LIMIT 1").fetchone()
    found = {"broken": [], "fixed": [], "done": [], "check": None, "seen": [],
             "from": first["time"] if first and first["n"] > 1 and first["time"] > start else None}
    trouble, reports = {}, {}
    for r in rows:
        inside, who, text = r["time"] <= end, r["name"], r["text"]
        task = f"«{short(titles.get(r['task'], r['task']))}»"

        def broke(key, said, source, r=r, who=who):
            old = trouble.get(key, {"times": 0})
            trouble[key] = {"at": r["time"], "who": who, "text": said, "source": source, "letter": r["letter"], "times": old["times"] + 1, "fixed": False}

        if inside and who not in found["seen"] and who != NIGHT and r["what"] not in ("accept", "refuse") and not (r["what"] == "back" and r["kind"] == "silent"):
            found["seen"].append(who)
        if r["what"] == "send" and who == NIGHT and r["title"] and r["title"].startswith(CHECK):
            said = short(r["title"][len(CHECK):])
            if inside or found["check"]:            # the newest one counts, also when it came later
                found["check"] = {"at": r["time"], "who": who, "text": "Ночная проверка: " + said, "source": f"отчёт {r['letter']}",
                                  "letter": r["letter"], "broken": said.startswith("упал"), "times": 1}
        elif r["what"] in ("send", "accept", "refuse"):
            if r["what"] == "send" and r["task"] and r["state"] != "refused":
                for (kind, what), item in trouble.items():
                    item["fixed"] = item["fixed"] or (kind == "task" and what == r["task"])
            if inside and r["title"] is not None and r["author"] != NIGHT:
                old = reports.get(r["letter"], {"sent": False})
                reports[r["letter"]] = {"at": r["time"], "who": r["author"], "title": short(titles.get(r["task"], "") or r["title"]), "letter": r["letter"],
                                        "state": r["state"], "sent": old["sent"] or r["what"] == "send", "source": f"отчёт {r['letter']}"}
        elif inside and r["what"] == "back" and r["kind"] in GAVE_BACK:
            broke(("task", r["task"]), GAVE_BACK[r["kind"]].format(who, task), f"доска, запись {r['n']}")
        elif inside and r["what"] == "step" and r["task"] and text.startswith(FAILED):
            broke(("task", r["task"]), f"у {who} не вышло задание {task}", f"доска, запись {r['n']}")
        elif inside and r["what"] == "step" and text.startswith(ALARM):
            broke((who, text[len(ALARM):]), f"тревога от {who}: {short(text[len(ALARM):])}", f"доска, запись {r['n']}")
        elif r["what"] == "step" and text.startswith(CALM) and (who, text[len(CALM):]) in trouble:
            trouble[who, text[len(CALM):]]["fixed"] = True
    found["done"] = list(reports.values())
    for item in trouble.values():
        found["fixed" if item.pop("fixed") else "broken"].append(item)
    return found


# ---------- the words ----------

def named(items):
    """The first ones by name, and how many more."""
    return items[:NAMED], (f" и ещё {len(items) - NAMED}" if len(items) > NAMED else "")


def gather(db, titles, now, start, end, sky=None):
    """The news of one night.  sky: a report of the weather (fu-weather/1) or None."""
    found = facts(db, titles, start, end)
    broken, done, check = found["broken"], found["done"], found["check"]
    if check and check["broken"]:
        broken.insert(0, check)
    fresh = now - end < NOW
    words = sky["weather"] if sky and fresh else []
    if "storm" in words or "rain" in words:
        broken.append({"at": int(now), "who": "", "text": short(sky["text"]).rstrip("."), "source": "погода сайтов", "letter": None, "times": 1})

    day = time.localtime(end)
    head = f"Утренние новости, {day.tm_mday} {MONTHS[day.tm_mon - 1]}."
    span = f"с {clock(start)} до {clock(end)}"
    good = check and not check["broken"]
    if not (broken or found["fixed"] or done or good or found["seen"]):
        text = f"{head} Нет данных: {span} на доске нет ни одной записи."
    else:
        first, more = named(broken)
        said = [f"Сломалось: {'; '.join(b['text'][0].lower() + b['text'][1:] for b in first)}{more}." if broken else "Поломок не видно."]
        if found["fixed"]:
            said.append(f"Сломалось и уже исправлено: {len(found['fixed'])}.")
        if good:
            said.append(check["text"] + ".")
        if done:
            first, more = named(sorted(done, key=lambda d: d["state"] != "accepted"))
            count = {state: sum(d["state"] == state for d in done) for state in ("accepted", "refused", "waiting")}
            said.append(f"Сделано: {many(len(done), 'отчёт', 'отчёта', 'отчётов')}, " + ", ".join(f"«{d['title']}»" for d in first) + more + "".join(
                f"; {word} {count[state]}" for state, word in (("accepted", "принято"), ("refused", "возвращено"), ("waiting", "ждут вашего ответа")) if count[state]) + ".")
        else:
            said.append("Отчётов нет" + (f", на связи были: {', '.join(found['seen'][:5])}" if found["seen"] else "") + ".")
        text = " ".join([head, *said])

    desk = f"записи доски {span}" + (f", но старые уже удалены, журнал начинается в {clock(found['from'])}" if found["from"] else "")
    if weather is None or fresh and sky is None:
        air = "нет данных: в городе нет сайтов или счётчика погоды"
    elif not fresh:
        air = "нет данных: погода видна только сейчас, за ту ночь она не сохранилась"
    else:
        air = sky["text"]
    return {"format": "fu-news/1", "since": start, "until": end, "text": text, "broken": broken, "fixed": found["fixed"],
            "done": sorted(done, key=lambda d: -d["at"]),
            "sources": [{"name": "Доска", "text": desk + "."},
                        {"name": "Ночная проверка", "text": f"{check['source']}, {clock(check['at'])}." if check else "нет данных: за ночь её отчёт не пришёл."},
                        {"name": "Погода сайтов", "text": air.rstrip(".") + "."},
                        {"name": "Тревоги", "text": f"шаги юнитов со словом «{ALARM.strip()}»."}]}


class News:
    """Remembers when the night ended: at the first look of a person in the morning, or by the command."""

    def __init__(self):
        self.end = ("", None)                       # day, moment

    def now(self, db, titles, folder, opened=False, asked=False):
        now = time.time()
        day, start, end = night(now, int(now) if asked else None)
        # What was gathered by command before the morning lasts until the morning.
        kept = self.end[0] > day or self.end[0] == day and self.end[1] >= hour_of(time.localtime(now - MORNING * 3600), MORNING)
        if asked or opened and not kept:
            self.end, kept = (day, end), True
        if kept:
            _, start, end = night(now, self.end[1])
        return gather(db, titles, now, start, end, weather.look(folder) if weather and now - end < NOW else None)
