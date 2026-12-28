"""The gate of letters: what the units of the town wrote to the desk, and the tasks of its owner.

The desk of the town on this computer has checked the code of each unit, so the name of the sender is sure.  A unit
that the owner put into jobs.json is ours; another contributor is a stranger.  The files are only read.
"""

import json
import os
from contextlib import closing

import route as r
import rules

GUARD = "Почтальонша"                                   # as in the 3D town; for our own letters she needs no model
WAY = {"finding": ("owner", "report"), "fact": ("owner", "report"), "request": ("owner", "question"), "claim": ("owner", "claim")}


def sources(gate):
    return {"letter": lambda: letters(gate), "task": lambda: tasks(gate)} if gate.town else {}


def born(gate, text, foreign):
    return "outside" if foreign or r.retells(text, "", set(), gate.plan["repos"]) else "own"


def letters(gate):
    rows = []
    for path in (os.path.join(gate.town, "data", "bots.db"), os.path.join(gate.town, "bots.db")):   # a town on FreeUnit, a town of play.py
        if not os.path.exists(path):
            continue
        with closing(gate.connect(path, 2, write=False)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'letters'").fetchone():
                rows = db.execute("SELECT id, name, time, kind, text, report, state FROM letters ORDER BY id DESC LIMIT 500").fetchall()
                break
    if not rows:                                        # a young town, where nobody has written yet
        return []
    with open(os.path.join(gate.town, "jobs.json"), encoding="utf-8") as f:
        ours = json.load(f)["bots"]
    return [{"id": f"letter#{x['id']}", "kind": "letter", "sort": x["kind"], "title": x["text"], "text": r.plain(x["report"]), "url": None, "made": r.stamp(x["time"]),
             "state": "open" if x["state"] in ("waiting", "asked") else "closed", "files": [], "fork": False, "head": None, "source": "unit:" + x["name"],
             "born": born(gate, x["report"], x["name"] not in ours)} for x in rows]


def tasks(gate):
    """Only the program of the owner writes this file.  A task with "from" was brought from there and stays foreign."""
    path = os.path.join(gate.town, "tasks.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        found = json.load(f)["tasks"]
    return [{"id": "task#" + t["id"], "kind": "task", "title": t["title"], "text": r.plain(t.get("do")), "url": None, "made": "", "state": "open", "files": [],
             "fork": False, "head": None, "source": str(t.get("from") or "owner"), "born": born(gate, t.get("do") or "", bool(t.get("from")))}
            for t in found if not t["id"].startswith("play-")]


def decide(item, at):
    if item["born"] == "outside":
        return rules.full(item, at)
    return at.route(*WAY[item["sort"]]) if item["kind"] == "letter" else rules.short(item, at)
