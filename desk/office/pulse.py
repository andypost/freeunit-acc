"""Who is at work and what happened: the pulse, the queues and the events."""

import json
import re
import time
from contextlib import closing
from urllib.parse import parse_qs

import bots
import events
from office import conf
from office.conf import Refused
from office.text import median
from office.store import database, job_file, move_json
from office.work import batch, closed, hand, holder, pool, taken


def queues(db):
    """What piles up and where the time goes, from the letters, the takes and the journal.  Seconds; the last 30 days.

    There is no time of the birth of a job, so how long it waited for a resident is not here.
    """
    now = int(time.time())
    since = now - 30 * bots.DAY
    check = [dict(r) for r in db.execute(
        "SELECT name, count(DISTINCT task) AS jobs, count(*) AS letters, ? - min(coalesce((SELECT max(time) FROM turns WHERE letter = letters.id), "
        "time)) AS oldest FROM letters WHERE state = 'waiting' AND kind IN ('finding', 'fact') GROUP BY name ORDER BY jobs DESC, name", (now,))]
    held = db.execute("SELECT count(*) AS jobs, ? - min(start) AS oldest FROM takes WHERE end IS NULL", (now,)).fetchone()
    work = [r[0] for r in db.execute("SELECT end - start FROM takes WHERE how = 'letter' AND end > ?", (since,))]
    # From the report, or the answer to a question, to the owner's word on it.
    checked_in = [r[0] for r in db.execute(
        "SELECT done.time - (SELECT max(time) FROM moves WHERE letter = done.letter AND what IN ('send', 'add') AND n < done.n) "
        "FROM moves AS done WHERE done.what IN ('ask', 'accept', 'refuse') AND done.time > ?", (since,)) if r[0] is not None]
    back = {r["kind"] or "none": r["n"] for r in db.execute(
        "SELECT kind, count(*) AS n FROM moves WHERE what = 'back' AND time > ? GROUP BY kind", (since,))}
    share = [dict(r) for r in db.execute(
        "SELECT name, sum(state IN ('accepted', 'shown')) AS accepted, count(*) AS read FROM letters "
        "WHERE state IN ('accepted', 'shown', 'refused') AND kind IN ('finding', 'fact') AND time > ? GROUP BY name ORDER BY name", (since,))]
    free = [i for i in pool() if holder(db, i) is None and not closed(db, i)]
    return {"check": check, "held": dict(held), "free": len(free), "work": {"median": median(work), "of": len(work)},
            "checked": {"median": median(checked_in), "of": len(checked_in)}, "back": back, "share": share}


def debug_json(db):
    """Everything the owner's view shows.  Private: the lines of the steps can name what is not published."""
    agents = []
    for name in job_file()["bots"]:
        held = {h["job"]: h for h in hand(db, name).get("hand", [])}
        jobs = [{"id": j["id"], "title": j["title"], "state": held[j["id"]]["state"] if j["id"] in held else "open",
                 **({"since": held[j["id"]]["since"]} if j["id"] in held else {})} for j in batch(db, name)[0]]
        shown = {j["id"] for j in jobs}
        jobs += [{"id": h["job"], "title": h["title"], "state": h["state"], "since": h["since"]} for h in held.values() if h["job"] not in shown]
        last = db.execute("SELECT * FROM moves WHERE name = ? ORDER BY n DESC LIMIT 1", (name,)).fetchone()
        now = db.execute("SELECT * FROM moves WHERE name = ? AND what = 'step' ORDER BY n DESC LIMIT 1", (name,)).fetchone()
        agents.append({"name": name, "seen": bots.stamp(last["time"]) if last else None, "step": move_json(now) if now else None, "jobs": jobs})
    moves = [move_json(r) for r in db.execute("SELECT * FROM (SELECT * FROM moves ORDER BY n DESC LIMIT ?) ORDER BY n", (conf.MOVES_SHOWN,))]
    return json.dumps({"format": "fu-debug/1", "at": bots.stamp(int(time.time())), "agents": agents, "queues": queues(db),
                       "moves": moves}, ensure_ascii=False)


def pulse_of(db, name, usual, now):
    """One resident in the pulse.  Silence is "nodata", never "free": who sends no steps is not known to be idle."""
    signs = ", ".join("?" * len(conf.SIGNS))
    last = db.execute(f"SELECT time FROM moves WHERE name = ? AND what IN ({signs}) AND NOT (what = 'back' AND kind = 'silent') "
                      "ORDER BY n DESC LIMIT 1", (name, *conf.SIGNS)).fetchone()
    said = db.execute("SELECT kind, time, task FROM moves WHERE name = ? AND what = 'step' ORDER BY n DESC LIMIT 1", (name,)).fetchone()
    ago = max(0, now - last["time"]) if last else None
    works = said is not None and now - said["time"] < conf.FRESH and said["kind"] not in ("wait", "done")
    held = {h["job"]: h for h in hand(db, name).get("hand", []) if h["state"] == "taken"}
    takes = taken(db, name)
    job = said["task"] if said and said["task"] in takes else max(takes, key=takes.get, default="")
    if job and said:
        passed = now - takes[job]
        state = "works" if passed < usual else "thinks" if passed < 2 * usual else "long" if ago < conf.LOST else "gone"
    elif said is None or ago >= conf.FRESH:
        state = "nodata"
    else:
        state = "works" if works else "waits" if said["kind"] == "wait" else "free"
    if state in ("gone", "nodata") and db.execute("SELECT count(*) FROM moves WHERE name = ? AND what = 'step' AND time > ?",
                                                  (name, now - bots.DAY)).fetchone()[0] >= conf.STEPS_DAY:
        state = "limit"                             # the desk refuses its steps, and a hook does not say so
    return {"name": name, "state": state, "does": said["kind"] if said and now - said["time"] < conf.FRESH else None,
            "seen": bots.stamp(last["time"]) if last else None, "ago": ago,
            "job": job if job in held else None, "title": held[job]["title"] if job in held else None}


def pulse():
    """All residents with access, in the order of the job list.  Kept for a moment, so that many readers cost one count."""
    kept, now = pulse.kept, time.monotonic()
    if now - kept[0] < conf.PULSE_KEPT:
        return kept[1]
    at = int(time.time())
    with closing(bots.database()) as auth:
        inside = {r["name"] for r in auth.execute("SELECT name FROM contributors WHERE removed IS NULL AND final_end > ?", (at,))}
    with closing(database()) as db:
        work = [r[0] for r in db.execute("SELECT end - start FROM takes WHERE how = 'letter' AND end > ?", (at - 30 * bots.DAY,))]
        usual = median(work) if len(work) >= conf.USUAL_OF else conf.USUAL
        found = {"format": "fu-pulse/1", "town": conf.TOWN_NAME, "at": bots.stamp(at), "usual": usual,
                 "bots": [pulse_of(db, name, usual, at) for name in job_file()["bots"] if name in inside]}
    pulse.kept = (now, found)
    return found


pulse.kept = (float("-inf"), None)


def pulse_for(reader):
    """The pulse that this reader may see: "pulse" of the job list says it for each bot, and "*" for the others.

    "all": everybody, "residents": who is signed in, "owner": nobody here.  Without the field nothing is open.
    A resident always sees itself.
    """
    rule, found = job_file().get("pulse", {}), pulse()
    may = ("all", "residents") if reader else ("all",)
    shown = [b for b in found["bots"] if b["name"] == reader or rule.get(b["name"], rule.get("*", "owner")) in may]
    return {**found, "bots": shown}


def pulse_line(b):
    since = "-" if b["ago"] is None else f"{b['ago']}s" if b["ago"] < 120 else f"{b['ago'] // 60}m" if b["ago"] < 7200 else f"{b['ago'] // 3600}h"
    return f"{b['name']}\t{b['state']}\t{b['does'] or '-'}\t{since}\t{b['title'] or '-'}\n"


def pulse_text(found, as_json=False):
    """The pulse as lines for a person with curl, or as JSON.  What does not fit is counted, not cut."""
    def show(bots_):
        left = len(found["bots"]) - len(bots_)
        if as_json:
            return json.dumps({**found, "bots": bots_, "left_out": left}, ensure_ascii=False) + "\n"
        return (f"# {found['format']} {found['town']} {found['at']}\n# name, state, last step, ago, job\n" + "".join(map(pulse_line, bots_))
                + ("" if bots_ else "# nobody is shown to you\n") + (f"# {left} more\n" if left else ""))
    shown = found["bots"]
    while len(show(shown).encode()) > conf.PULSE_SIZE:
        shown = shown[:-1]
    return show(shown)


def event_for(reader):
    """What this reader may know of an event: of the bots that the pulse shows to it, and never the text of
    another one's step.  A thing, like a site, is only for the owner's own computer."""
    rule = job_file().get("pulse", {})
    may = ("all", "residents") if reader else ("all",)

    def see(event):
        if conf.SEE_ALL or reader and event["who"] == reader:
            return event
        if event["who"] is None or rule.get(event["who"], rule.get("*", "owner")) not in may:
            return None
        return {k: v for k, v in event.items() if k != "text"}
    return see


def units():
    """What the owner wrote about the units into jobs.json, "units", with the kind that the list of contributors has.

    kind: agent, person, script or wasm; runs: browser, computer or cloud; of: whose unit it is; purpose: what for.
    """
    with closing(bots.database()) as auth:
        kinds = {r["name"]: r["kind"] for r in auth.execute("SELECT name, kind FROM contributors")}
    card = job_file().get("units", {})
    return {name: {"kind": kind, "runs": None, "of": None, "purpose": None, **{k: v for k, v in card.get(name, {}).items() if k in conf.UNIT}}
            for name, kind in kinds.items()}


def unit_moves(name, what, why, job=""):
    """A unit was started or stopped.  Whoever does that says so, because a unit that fell cannot."""
    if why not in events.WHY[what]:
        raise Refused(f"The reason of a {what} is one of: " + ", ".join(events.WHY[what]) + ".")
    with closing(database()) as db:
        events.add(db, "units", what, who=name, kind=why, job=job)
        db.execute("COMMIT")


def events_answer(query, reader):
    """The events that the query asks for: since, after, from, new, wait, format.  Refused if it makes no sense."""
    query = {k: v[-1] for k, v in parse_qs(query).items()}
    for key in ("since", "after", "wait"):
        if not re.fullmatch(r"[0-9]{1,15}", query.get(key, "0")):
            raise Refused(f"{key} is a number.")
    since, end = int(query["since"]) if "since" in query else None, time.monotonic() + min(int(query.get("wait", 0)), conf.WAIT_MAX)
    after = int(query["after"]) if "after" in query else None
    ask = {"see": event_for(reader), "source": query.get("from", ""), "new": query.get("new") == "1"}
    as_json = query.get("format") == "json"
    found = events.read(since, after, **ask)
    if since is not None and "wait" in query and not found["events"] and not found["lost"] and conf.waiters.acquire(blocking=False):
        try:
            while not found["events"] and time.monotonic() < end:
                time.sleep(conf.WAIT_LOOK)
                if events.newest() > found["next"]:
                    found = events.read(found["next"], **ask)
        finally:
            conf.waiters.release()
    return events.answer(found, conf.TOWN_NAME, units() if as_json else {}, as_json), as_json
