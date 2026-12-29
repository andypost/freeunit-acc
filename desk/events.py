"""What happens in the town, as one list with growing numbers, format fu-events/1: docs/events.md.

Every source writes here through the desk: the moves of the bots (desk.py) and the sites (play/watch.py).
Every reader, a screen, a bot or curl, asks for what is newer than the last number it has seen.

A step that says the same as the event before it, of the same unit, is no new row.  The
row gets a new number, the time of now and a higher count, so a thousand repeats take the room of one.
"""

import json
import sqlite3
import time
from contextlib import closing

import bots

KEPT = 5000                                         # rows; a repeated step takes none
SIZE = 15_000                                       # bytes of an answer: some networks cut at 16 KB
LATEST, SCAN = 20, 500                              # rows for a reader without a number; rows of one look
SAME = ("source", "who", "thing", "what", "kind", "job", "text", "letter")
BROKEN = ("trouble", "off")                         # of the states that a thing can have, see fu-map/1: works, starts, trouble, off, nodata
WHY = {"start": ("task", "schedule", "owner", "event"), "stop": ("done", "owner", "limit", "failed", "silent")}


def create(db, schema="main"):
    # "born" is the number that the row had at first.  An event has "who", a unit, or "thing", like a site; the other one is "".
    db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.events (n INTEGER PRIMARY KEY AUTOINCREMENT, born INTEGER NOT NULL, "
               "first INTEGER NOT NULL, time INTEGER NOT NULL, times INTEGER NOT NULL, source TEXT NOT NULL, who TEXT NOT NULL, "
               "thing TEXT NOT NULL, what TEXT NOT NULL, kind TEXT NOT NULL, job TEXT NOT NULL, text TEXT NOT NULL, letter INTEGER)")
    db.execute(f"CREATE INDEX IF NOT EXISTS {schema}.events_who ON events (source, who, thing, n)")
    db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.cut (n INTEGER NOT NULL)")     # the newest number that was thrown away


def last(db, source, who="", thing=""):
    return db.execute("SELECT * FROM events WHERE source = ? AND who = ? AND thing = ? ORDER BY n DESC LIMIT 1", (source, who, thing)).fetchone()


def add(db, source, what, who="", thing="", kind="", job="", text="", letter=None):
    """Write one event inside the transaction of the caller.  Return its number."""
    now, before = int(time.time()), last(db, source, who, thing)
    row = (source, who, thing, what, kind, job, text, letter)
    again = what == "step" and before is not None and tuple(before[k] for k in SAME) == row
    if again:
        db.execute("DELETE FROM events WHERE n = ?", (before["n"],))
    n = db.execute("INSERT INTO events (born, first, time, times, source, who, thing, what, kind, job, text, letter) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (before["born"] if again else 0, before["first"] if again else now, now, before["times"] + 1 if again else 1, *row)).lastrowid
    if not again:
        db.execute("UPDATE events SET born = n WHERE n = ?", (n,))
        old = db.execute("SELECT n FROM events ORDER BY n DESC LIMIT 1 OFFSET ?", (KEPT,)).fetchone()
        if old:
            db.execute("DELETE FROM events WHERE n <= ?", (old["n"],))
            db.execute("DELETE FROM cut")
            db.execute("INSERT INTO cut VALUES (?)", (old["n"],))
    return n


def database():
    """The file of the events alone, in a transaction.  Its folder is there already: the desk is in it."""
    db = bots.connect(bots.file_of("events"))
    db.execute("BEGIN IMMEDIATE")
    create(db)
    return db


def states(source, now):
    """`now` is {thing: (state, kind)} of everything that this source sees.  Only a change is an event.

    A thing that works after it was broken gets the kind "again".
    """
    with closing(database()) as db:
        for thing, (state, kind) in now.items():
            before = last(db, source, thing=thing)
            if before is None:
                add(db, source, state, thing=thing, kind=kind)
            elif state != before["what"] or state != "works" and kind != before["kind"]:
                add(db, source, state, thing=thing, kind="again" if state == "works" and broken(before) else kind)
        for r in db.execute("SELECT DISTINCT thing FROM events WHERE source = ?", (source,)).fetchall():
            if r["thing"] not in now and last(db, source, thing=r["thing"])["kind"] != "removed":
                add(db, source, "off", thing=r["thing"], kind="removed")
        db.execute("COMMIT")


def newest():
    """The last number, without a wait for a writer to end."""
    try:
        with closing(bots.connect(bots.file_of("events"))) as db:
            return db.execute("SELECT max(n) FROM events").fetchone()[0] or 0
    except sqlite3.OperationalError:                # no event yet, so no table; or busy, and the next look tells
        return 0


def broken(r):
    """Whether this row says that something is broken: a thing, or a unit that ended without its owner's wish."""
    if r["thing"]:
        return r["what"] in BROKEN and r["kind"] != "removed"
    return r["what"] in ("stop", "back") and r["kind"] in ("failed", "silent")


def as_event(r):
    found = {"n": r["n"], "at": r["time"], "from": r["source"], "who": r["who"] or None, "what": r["what"]}
    if r["thing"]:
        found["thing"] = r["thing"]
    if r["kind"]:
        found["why" if r["what"] in ("start", "stop", "back") else "kind"] = r["kind"]
    found |= {k: r[k] for k in ("job", "text", "letter") if r[k]}
    if broken(r):
        found["bad"] = True
    return found | ({"times": r["times"], "first": r["first"]} if r["times"] > 1 else {})


def read(since=None, after=None, see=lambda event: event, source="", new=False, size=SIZE):
    """The events after the number `since`, or from the time `after` on, oldest first; without both the latest ones.

    see(event) returns what this reader may know of it, or None.  new: no repeats of what the reader has had.
    "next" is the number to ask with the next time, "more" says that more is here already, and "lost" that
    something was thrown away before this reader came for it, or that its number is of another list.
    """
    with closing(database()) as db:
        end = db.execute("SELECT max(n) FROM events").fetchone()[0] or 0
        cut = (db.execute("SELECT n FROM cut").fetchone() or {"n": 0})["n"]
        if since is None and after is not None:
            # A repeat has a new number, so the numbers grow with the time.
            since = db.execute("SELECT coalesce(max(n), 0) FROM events WHERE time < ?", (after,)).fetchone()[0]
        lost = since is not None and (since > end or 0 < since < cut)
        start = 0 if since is None or since > end else since
        only, args = ("AND source = ? ", [source]) if source else ("", [])
        if since is None:
            rows = db.execute(f"SELECT * FROM events WHERE n > ? {only}ORDER BY n DESC LIMIT ?", (start, *args, SCAN)).fetchall()
        else:
            rows = db.execute(f"SELECT * FROM events WHERE n > ? {only}ORDER BY n LIMIT ?", (start, *args, SCAN + 1)).fetchall()
        db.execute("COMMIT")
    found, room, more = [], size, False
    for i, r in enumerate(rows):
        if since is not None and i == SCAN:
            more = True
            break
        event = None if new and since is not None and r["born"] <= start else see(as_event(r))
        if event is None:
            continue
        room -= len(json.dumps(event, ensure_ascii=False).encode()) + 2
        if found and (room < 0 or since is None and len(found) == LATEST):
            more = since is not None
            break
        found.append(event)
    if since is None:
        found.reverse()
    following = end if not more else rows[i - 1]["n"]
    return {"events": found, "next": following, "more": more, "lost": lost}


def line(e):
    about = " ".join(str(x) for x in (e.get("kind") or e.get("why"), e.get("job"), f"letter {e['letter']}" if "letter" in e else "", "BAD" if "bad" in e else "") if x)
    return "\t".join((str(e["n"]), bots.stamp(e["at"]), str(e.get("times", 1)), e["from"], e["who"] or e.get("thing", "-"), e["what"], about or "-",
                      e.get("text") or "-")) + "\n"


def answer(found, town, units, as_json):
    """units: what is known of the units in it, by name."""
    if as_json:
        units = {e["who"]: units[e["who"]] for e in found["events"] if e["who"] in units}
        return json.dumps({"format": "fu-events/1", "town": town, "at": int(time.time()), **found, "units": units}, ensure_ascii=False) + "\n"
    notes = "".join(f"# {text}\n" for on, text in ((found["lost"], "older events were thrown away before you came"), (found["more"], "more is here")) if on)
    return (f"# fu-events/1 {town} {bots.stamp(time.time())}\n# number, last time, times, from, who, what, about, text\n"
            + "".join(map(line, found["events"])) + f"{notes}# next: since={found['next']}\n")
