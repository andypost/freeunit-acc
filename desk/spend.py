#!/usr/bin/env python3
"""What the paid models of all units together may cost in a day.

The desk keeps the count, because every unit comes here, also one from a terminal.  Before a program asks a model
it takes a place: the most that the answer will likely cost.  No room in the day, no place, and the model is not asked.
Afterwards the program says what it cost, and only that counts.  A unit has one place at a time, so two programs
under one name never think about the same thing.

  GET  desk/spend                          fu-spend/1: the limit, what was spent today, and my own part
  POST desk/spend  [model=NAME] [most=DOLLARS] [minutes=N]     a place; most=0 says that the model is free
  POST desk/spend  place=N [minutes=N]     I still think: the place stays
  POST desk/spend  place=N end=1 [cost=DOLLARS]                the answer is there; without cost it cost the most
  POST desk/spend  place=N end=1 unused=1  the model was not asked after all: as if there was no place

A place is 200 with {"place": N, "most": DOLLARS, "until": TIME}.  409 is no place, with "why":
"day", nothing more fits into this day, or "busy", another program with this name has the place, until "until".
A place that nobody renews ends by itself and counts with its "most".

  python3 desk/spend.py [CENTS]            for the owner: today, and another limit; 0 leaves only free models

All of it is the word of the programs: the desk cannot stop one that does not ask.  A hard limit is one of the key,
at the service of the model.  The duels of play/ have a limit of their own.
"""

import json
import os
import re
import sys
import time
from contextlib import closing, contextmanager

import bots
from office import conf
from office.conf import Refused
from office.store import owner_of

LIMIT, LIMIT_MAX = 50, 10_000                       # cents a day, until the owner sets another number
FIRST = 10_000                                      # millionths of a dollar: what an answer may cost when nobody knows better
LAST = 10                                           # so many former answers tell what the next one can cost
MINUTES, MINUTES_MAX = 5, 60                        # how long a place lives without a word
KEPT = 90 * bots.DAY
DOLLARS = re.compile(r"[0-9]{1,4}(\.[0-9]{1,12})?")
COUNTED = "coalesce(cost, most)"                    # an open place, one that was left, and an answer without a price


@contextmanager
def database():
    """spend.db in one transaction.  A refusal of the desk changes nothing."""
    path = bots.file_of("spend")
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    with closing(bots.connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        # "most" and "cost" are millionths of a dollar.  "end" is NULL while the program thinks, or when it vanished.
        db.execute("CREATE TABLE IF NOT EXISTS places (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, model TEXT NOT NULL, "
                   "time INTEGER NOT NULL, until INTEGER NOT NULL, most INTEGER NOT NULL, cost INTEGER, end INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS refusals (name TEXT PRIMARY KEY, time INTEGER NOT NULL)")     # the last one for want of room
        db.execute("CREATE TABLE IF NOT EXISTS limits (cents REAL NOT NULL)")
        db.execute("DELETE FROM places WHERE time <= ?", (int(time.time()) - KEPT,))
        yield db
        db.execute("COMMIT")


def day(ahead=0):
    """When this day began by the clock of this computer, or when the next one does."""
    year, month, date = time.localtime()[:3]
    return int(time.mktime((year, month, date + ahead, 0, 0, 0, 0, 0, -1)))


def limit(db):
    """Cents a day."""
    row = db.execute("SELECT cents FROM limits").fetchone()
    return row["cents"] if row else LIMIT


def set_limit(db, text):
    text = text.strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,5}(\.[0-9])?", text) or float(text) > LIMIT_MAX:
        raise Refused(f"The limit is a number of cents from 0 to {LIMIT_MAX}.")
    db.execute("DELETE FROM limits")
    db.execute("INSERT INTO limits VALUES (?)", (float(text),))
    db.execute("DELETE FROM refusals")              # the units ask again


def today(db):
    """The day in millionths of a dollar.  "held" is the part of "spent" that units think about now."""
    now, start = int(time.time()), day()
    names = {r["name"]: {"spent": r["spent"], "answers": r["n"], "unknown": r["unknown"]} for r in db.execute(
        f"SELECT name, sum({COUNTED}) AS spent, count(*) AS n, sum(cost IS NULL AND (end IS NOT NULL OR until <= ?)) AS unknown "
        "FROM places WHERE time >= ? GROUP BY name ORDER BY spent DESC, name", (now, start))}
    held = db.execute("SELECT coalesce(sum(most), 0) FROM places WHERE time >= ? AND end IS NULL AND until > ?", (start, now)).fetchone()[0]
    return {"limit": round(limit(db) * 10_000), "spent": sum(n["spent"] for n in names.values()), "held": held, "units": names,
            "refused": [r["name"] for r in db.execute("SELECT name FROM refusals WHERE time >= ? ORDER BY name", (start,))]}


def known():
    """today() without making the file."""
    if not os.path.exists(bots.file_of("spend")):
        return {"limit": LIMIT * 10_000, "spent": 0, "held": 0, "units": {}, "refused": []}
    with database() as db:
        return today(db)


def likely(db, name, model, most):
    """The most that the next answer will likely cost: like the dearest of the last ones, or what the program says if that is more."""
    for who, value in (("model = ? AND name = ?", (model, name)), ("model = ?", (model,))):
        past = [r["cost"] for r in db.execute(f"SELECT cost FROM places WHERE {who} AND end IS NOT NULL AND cost IS NOT NULL ORDER BY id DESC LIMIT {LAST}", value)]
        if past:
            return max(*past, most or 0)
    return FIRST if most is None else most


def dollars(text, what):
    """Millionths of a dollar, or None when the form does not say it."""
    if not text:
        return None
    if not DOLLARS.fullmatch(text) or float(text) > conf.COST_MAX:
        raise Refused(f"{what} is a number of dollars from 0 to {conf.COST_MAX}, like 0.0004.")
    return round(float(text) * 1_000_000)


def act(db, name, form):
    """What a form asks for.  Return whether it is granted, and the answer."""
    now, minutes = int(time.time()), form.get("minutes") or str(MINUTES)
    if not re.fullmatch("[0-9]{1,2}", minutes) or not 1 <= int(minutes) <= MINUTES_MAX:
        raise Refused(f"minutes is a number from 1 to {MINUTES_MAX}.")
    until = now + int(minutes) * 60
    other = db.execute("SELECT * FROM places WHERE name = ? AND end IS NULL AND until > ? ORDER BY id DESC LIMIT 1", (name, now)).fetchone()
    if form.get("place"):
        number = int(form["place"]) if re.fullmatch("[0-9]{1,15}", form["place"]) else 0
        mine = db.execute("SELECT * FROM places WHERE id = ? AND name = ? AND end IS NULL", (number, name)).fetchone()
        if mine is None:
            raise Refused("You have no open place with this number.")
        if form.get("end"):                         # also after its time: what it did cost is better than a guess
            if form.get("unused"):
                db.execute("DELETE FROM places WHERE id = ?", (number,))
                return True, {"place": number, "ended": True}
            db.execute("UPDATE places SET end = ?, cost = ? WHERE id = ?", (now, dollars(form.get("cost"), "cost"), number))
            return True, {"place": number, "ended": True}
        if mine["until"] <= now and other:          # this computer slept, and another program goes on already
            return False, {"why": "busy", "until": other["until"]}
        db.execute("UPDATE places SET until = ? WHERE id = ?", (until, number))
        return True, {"place": number, "most": mine["most"] / 1e6, "until": until}
    if other:
        return False, {"why": "busy", "until": other["until"]}
    model = " ".join(form.get("model", "").split())[:60]
    most, found = likely(db, name, model, dollars(form.get("most"), "most")), today(db)
    if most and found["spent"] + most > found["limit"]:
        db.execute("INSERT OR REPLACE INTO refusals VALUES (?, ?)", (name, now))
        return False, {"why": "day", "until": day(1), "most": most / 1e6, "left": max(0, found["limit"] - found["spent"]) / 1e6}
    db.execute("DELETE FROM refusals WHERE name = ?", (name,))
    number = db.execute("INSERT INTO places (name, model, time, until, most) VALUES (?, ?, ?, ?, ?)", (name, model, now, until, most)).lastrowid
    return True, {"place": number, "most": most / 1e6, "until": until}


def serve(name, form=None):
    """The status and the JSON."""
    with database() as db:
        if form is not None:
            good, answer = act(db, name, form)
            return "200 OK" if good else "409 Conflict", json.dumps(answer)
        found = today(db)
    mine = found["units"].get(name, {"spent": 0, "answers": 0, "unknown": 0})
    return "200 OK", json.dumps({"format": "fu-spend/1", "limit": found["limit"] / 1e6, "spent": found["spent"] / 1e6, "held": found["held"] / 1e6,
                                 "until": day(1), "you": {**mine, "spent": mine["spent"] / 1e6}})


def main(args):
    if len(args) > 1:
        sys.exit("use: spend.py [CENTS]")
    os.umask(0o077)
    with owner_of(os.path.dirname(bots.DB)):
        try:
            with database() as db:
                if args:
                    set_limit(db, args[0])
                found = today(db)
        except Refused as why:
            sys.exit(str(why))
    print(f"today {found['spent'] / 1e6:.4f} of {found['limit'] / 1e6:.4f} USD, {found['held'] / 1e6:.4f} of it for answers that are not there yet")
    for name, n in found["units"].items():
        print(f"{name}  {n['spent'] / 1e6:.4f} USD, {n['answers']} answers" + (f", {n['unknown']} without a price" if n["unknown"] else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
