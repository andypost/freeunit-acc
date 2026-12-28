"""The morning news of the town: what broke in the night and what was done, one phrase and a list with sources.

Nothing is stored and no model writes it.  The phrase is counted anew from the events of the town (docs/events.md), so a report
that was accepted since, or a task that somebody did after all, is told as it is now.  Only the end of the night
is remembered, in memory: the moment when somebody first opened the page in the morning.

What counts as broken is a closed list, see `facts`.  A free text of a unit is never read as an alarm.
"""

import os
import re
import sys
import time
from contextlib import closing

import desk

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
PAGE = 1_000_000                                    # bytes of events that are read at once
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
GAVE_BACK = {"silent": "{} больше не отвечает, задание {} вернулось на доску", "limit": "у {} кончился лимит, задание {} вернулось на доску",
             "access": "у {} нет доступа для задания {}"}
STOPPED = {"failed": "работа {} прервалась", "silent": "{} больше не отвечает", "limit": "у {} кончился лимит"}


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

def listed(**which):
    """All events that fit, oldest first: desk/events.py gives them page by page."""
    found = desk.events.read(size=PAGE, **which)
    rows = found["events"]
    while found["more"]:
        found = desk.events.read(since=found["next"], size=PAGE, source=which.get("source", ""))
        rows += found["events"]
    return rows


def letters_of(numbers):
    with closing(desk.database()) as db:
        found = {n: db.execute("SELECT id, name, text, state FROM letters WHERE id = ?", (n,)).fetchone() for n in numbers}
        db.execute("COMMIT")
    return {n: r for n, r in found.items() if r}


def journal(start, end):
    """The moves of the desk before the list of events began, in the shape of events.  Their numbers are of another list."""
    with closing(desk.database()) as db:
        moves = db.execute("SELECT * FROM moves WHERE time >= ? AND time < ? AND what != 'note' ORDER BY n", (start, end)).fetchall()
        db.execute("COMMIT")
    return [{"n": None, "move": r["n"], "at": r["time"], "from": "desk", "who": r["name"], "what": r["what"], "why": r["kind"], "job": r["task"],
             "text": r["text"], **({"letter": r["letter"]} if r["letter"] else {})} for r in moves]


def site_trouble(event):
    if event["what"] == "off":
        return f"сайт {event['thing']} не отвечает"
    kind = event.get("kind", "")
    return f"сайт {event['thing']} " + ("отвечает слишком долго" if kind == "timeout" else f"отвечает ошибкой {kind}".rstrip())


def facts(titles, start, end):
    """What the events of the town (docs/events.md) say about the night: {"broken", "fixed", "done", "check", "seen", "from"}.

    An event after the end only says that something was repaired.  "from": where the list begins, if that is later than the night.
    A site that fell before the night and is still down is broken too, so of the sites all events are read.
    """
    letters_of([])                                  # the desk first writes down who fell silent
    first = desk.events.read(since=0, size=1)["events"]
    began = first[0].get("first", first[0]["at"]) if first else int(time.time()) + 1
    rows = [e for e in listed(source="sites", after=0) if e["at"] < start] + (journal(start, began) if began > start else []) + listed(after=start)
    letters = letters_of({e["letter"] for e in rows if "letter" in e})
    found = {"broken": [], "fixed": [], "done": [], "check": None, "seen": [],
             "from": began if first and began > start else None}
    trouble, reports = {}, {}
    for r in rows:
        inside, who, what, text = r.get("first", r["at"]) <= end, r["who"] or "", r["what"], r.get("text", "")
        job, why, letter = r.get("job", ""), r.get("why", ""), letters.get(r.get("letter"))
        task = f"«{short(titles.get(job, job))}»"

        def broke(key, said, r=r, who=who):
            old = trouble.get(key, {"times": 0})
            trouble[key] = {"at": r["at"], "who": who, "text": said, "source": f"событие {r['n']}" if r["n"] else f"доска, запись {r['move']}",
                            "event": r["n"], "letter": None,
                            "times": old["times"] + r.get("times", 1), "fixed": False}

        def repaired(key):
            if key in trouble:
                trouble[key]["fixed"] = True

        if r["from"] == "sites":
            key = ("site", r["thing"])
            if "bad" in r:
                if inside:
                    broke(key, site_trouble(r))
            elif r.get("kind") == "removed":        # nobody repaired it, and nobody misses it
                trouble.pop(key, None)
            elif what == "works":
                if r["at"] < start:
                    trouble.pop(key, None)          # over before the night
                repaired(key)
            continue
        if r["from"] == "units":
            if what == "start":
                repaired(("unit", who))
            elif what == "stop" and why in STOPPED and inside:
                broke(("task", job) if job else ("unit", who), STOPPED[why].format(who))
        elif r["from"] != "desk":
            continue
        elif what == "send" and who == NIGHT and letter and letter["text"].startswith(CHECK):
            said = short(letter["text"][len(CHECK):])
            if inside or found["check"]:            # the newest one counts, also when it came later
                found["check"] = {"at": r["at"], "who": who, "text": "Ночная проверка: " + said, "source": f"отчёт {letter['id']}",
                                  "letter": letter["id"], "broken": said.startswith("упал"), "times": 1}
        elif what in ("send", "accept", "refuse"):
            if what == "send" and job and letter and letter["state"] != "refused":
                repaired(("task", job))
            if inside and letter and letter["name"] != NIGHT:
                reports[letter["id"]] = {"at": r["at"], "who": letter["name"], "title": short(titles.get(job, "") or letter["text"]),
                                         "letter": letter["id"], "state": letter["state"], "source": f"отчёт {letter['id']}"}
        elif inside and what == "back" and why in GAVE_BACK:
            broke(("task", job), GAVE_BACK[why].format(who, task))
        elif inside and what == "step" and job and text.startswith(FAILED):
            broke(("task", job), f"у {who} не вышло задание {task}")
        elif inside and what == "step" and text.startswith(ALARM):
            broke((who, text[len(ALARM):]), f"тревога от {who}: {short(text[len(ALARM):])}")
        elif what == "step" and text.startswith(CALM):
            repaired((who, text[len(CALM):]))
        if inside and who not in ("", NIGHT, *found["seen"]) and what not in ("accept", "refuse", "stop") and why != "silent":
            found["seen"].append(who)
    found["done"] = list(reports.values())
    for item in trouble.values():
        found["fixed" if item.pop("fixed") else "broken"].append(item)
    return found


# ---------- the words ----------

def named(items):
    """The first ones by name, and how many more."""
    return items[:NAMED], (f" и ещё {len(items) - NAMED}" if len(items) > NAMED else "")


def gather(titles, now, start, end, sky=None):
    """The news of one night.  sky: a report of the weather (fu-weather/1) or None."""
    found = facts(titles, start, end)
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
        text = f"{head} Нет данных: {span} в городе нет ни одного события."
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

    began = found["from"]
    seen = f"только доска {span}" if began and began > end else f"доска, юниты и сайты {span}" + (f", но до {clock(began)} только доска" if began else "")
    if weather is None or fresh and sky is None:
        air = "нет данных: в городе нет сайтов или счётчика погоды"
    elif not fresh:
        air = "нет данных: погода видна только сейчас, за ту ночь она не сохранилась"
    else:
        air = sky["text"]
    return {"format": "fu-news/1", "since": start, "until": end, "text": text, "broken": broken, "fixed": found["fixed"],
            "done": sorted(done, key=lambda d: -d["at"]),
            "sources": [{"name": "События города", "text": seen + "."},
                        {"name": "Ночная проверка", "text": f"{check['source']}, {clock(check['at'])}." if check else "нет данных: за ночь её отчёт не пришёл."},
                        {"name": "Погода сайтов", "text": air.rstrip(".") + "."},
                        {"name": "Тревоги", "text": f"шаги юнитов со словом «{ALARM.strip()}»."}]}


class News:
    """Remembers when the night ended: at the first look of a person in the morning, or by the command."""

    def __init__(self):
        self.end = ("", None)                       # day, moment

    def now(self, titles, folder, opened=False, asked=False):
        now = time.time()
        day, start, end = night(now, int(now) if asked else None)
        # What was gathered by command before the morning lasts until the morning.
        kept = self.end[0] > day or self.end[0] == day and self.end[1] >= hour_of(time.localtime(now - MORNING * 3600), MORNING)
        if asked or opened and not kept:
            self.end, kept = (day, end), True
        if kept:
            _, start, end = night(now, self.end[1])
        return gather(titles, now, start, end, weather.look(folder) if weather and now - end < NOW else None)
