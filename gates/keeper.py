#!/usr/bin/env python3
"""The keeper of one gate.  Each gate is a program of its own, with its own queue, rules, units, purse and database.

  python3 gates/keeper.py github              issues and pull requests
  python3 gates/keeper.py letters --town DIR  letters and tasks of the town in this folder

Gates never wait for each other.  To find repeats a gate looks into the databases of its neighbours; one that does
not answer at once is left out, and the route says so.
"""

import argparse
import contextlib
import importlib
import json
import os
import sqlite3
import sys
import threading
import time
from contextlib import closing

try:
    import fcntl
except ImportError:                                     # Windows, where this was not tried
    fcntl = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[1:1] = [HERE, os.path.join(HERE, "..", "yard"), os.path.join(HERE, "..", "play")]
import hub  # noqa: E402
import money  # noqa: E402
import route as r  # noqa: E402
import unit  # noqa: E402

FOLDER = os.environ.get("FU_GATE_DIR") or os.path.expanduser("~/.local/share/fu-gate")
LOOK, LOOK_BARE = 60, 900                               # seconds between two looks at GitHub, with a login and without
VISIT, STILL = 10, 240                                  # seconds between two visits to the desk of the town; after so long at one item the gate stands still
MUTE = 300                                              # seconds without questions after a key that is no good
PAUSE, TRIES = 60, 3                                    # after "busy"; so many times, then the item goes on without a unit
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, version TEXT, made TEXT, title TEXT, words TEXT, open INTEGER, body TEXT, tries INTEGER DEFAULT 0, after INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS routes (n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT, version TEXT, at INTEGER, body TEXT, UNIQUE (id, version));
CREATE TABLE IF NOT EXISTS asked (day TEXT, id TEXT, model TEXT, cost INTEGER, good INTEGER);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT);
"""


def connect(path, wait=10.0, write=True):
    db = sqlite3.connect(path if write else f"file:{path}?mode=ro", uri=not write, timeout=wait, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def read_json(path, otherwise):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return otherwise


class Gate:
    connect = staticmethod(connect)

    def __init__(self, name, folder=FOLDER, plan=None, settings=None, fetch=None, ask=unit.ask, known="", trust="", town="", desk=None, service="openrouter"):
        self.name, self.folder, self.rules = name, folder, importlib.import_module("sources." + name)
        self.plan = plan or read_json(os.path.join(HERE, "..", "yard", "plan.json"), None)
        whole = settings or read_json(os.path.join(HERE, "gate.json"), None)
        self.settings = {**{k: v for k, v in whole.items() if k not in ("gates", "services")}, **whole.get("services", {}).get(service, {}), **whole["gates"][name]}
        self.neighbours = [n for n in whole["gates"] if n != name]
        self.ask, self.known, self.trust_file, self.town = ask, known, trust, town
        self.beat = time.monotonic()
        self.desk = desk                                # of the town, for the limit of the day; None: only the own purse
        self.mute, self.told = (0, ""), True            # until when no unit is asked, and why; whether the page may still show an old reason
        os.makedirs(os.path.join(folder, name), mode=0o700, exist_ok=True)
        self.db = connect(self.file(name))
        self.db.executescript("PRAGMA journal_mode = WAL;" + SCHEMA)
        self.purse = unit.Purse(self.db, self.settings["asks_a_day"], self.settings["dollars_a_day"])
        self.github = hub.Hub(os.path.join(folder, name), self.plan, fetch)     # with its own copy of the answers

    def file(self, name):
        return os.path.join(self.folder, name, "gate.db")

    def say(self, **state):
        self.db.executemany("INSERT OR REPLACE INTO state VALUES (?, ?)", [(k, str(v)) for k, v in state.items()])

    # ---------- what comes in ----------

    def collect(self):
        """Look at every source.  One that fails keeps its place and does not hold the others."""
        troubles = []
        for name, read in self.rules.sources(self).items():
            try:
                self.keep(name, read())
            except (hub.Limit, OSError, sqlite3.Error, ValueError, KeyError, TypeError) as why:
                print(f"gate {self.name}: {name}: {type(why).__name__}", file=sys.stderr, flush=True)
                troubles.append(name)
        self.say(looked=int(time.time()), troubles=", ".join(troubles))

    def keep(self, source, items):
        """Put them into the queue.  What is over its limit stays at the source and is taken later; its number is shown."""
        mark = source + "#"
        have = {row["id"]: row["version"] for row in self.db.execute("SELECT id, version FROM items WHERE substr(id, 1, ?) = ?", (len(mark), mark))}
        waiting, left_out = len(self.queue()), 0
        for i in sorted(items, key=lambda i: i["made"], reverse=True):              # the newest first
            open_, version = i["state"] == "open", r.version(i)
            if i["id"] in have and have.pop(i["id"]) == version:
                self.db.execute("UPDATE items SET open = ? WHERE id = ?", (open_, i["id"]))
                continue
            if open_ and waiting >= self.settings["queue"]:
                left_out += 1
                continue
            waiting += open_
            if r.has_key(i):                                                        # neither kept nor asked about
                i = {**i, "title": "(название скрыто)" if r.KEYS.search(i["title"]) else i["title"], "text": "", "key": True}
            self.db.execute("INSERT OR REPLACE INTO items (id, version, made, title, words, open, body) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (i["id"], version, i["made"], i["title"], " ".join(sorted(r.words(i))), open_, json.dumps(i, ensure_ascii=False)))
        self.db.executemany("DELETE FROM items WHERE id = ?", [(id_,) for id_ in have])
        self.say(**{"left " + source: left_out})

    def queue(self):
        return self.db.execute("SELECT * FROM items WHERE open AND NOT EXISTS (SELECT 1 FROM routes WHERE routes.id = items.id AND routes.version = items.version) "
                               "ORDER BY json_extract(body, '$.born') = 'own' DESC, made DESC").fetchall()

    # ---------- the common points, each of which may be missing ----------

    def others(self):
        """Everything that is known, for repeats, and the names of the places that did not answer."""
        found, silent = [dict(row) for row in self.db.execute("SELECT id, title, made, words, open FROM items")], []
        for name in self.neighbours:
            try:
                with closing(connect(self.file(name), 0.3, write=False)) as db:
                    found += [dict(row) for row in db.execute("SELECT id, title, made, words, open FROM items")]
            except sqlite3.Error:
                silent.append(name)
        if self.known:                                                              # decisions of the past, one JSON in a line
            try:
                with open(self.known, encoding="utf-8") as f:
                    for line in filter(str.strip, f):
                        one = json.loads(line)
                        found.append({"id": "known:" + str(one["id"]), "title": str(one["title"]), "made": "", "open": 0, "words": r.words({"title": str(one["title"]), "text": ""})})
            except (OSError, ValueError, KeyError, TypeError):
                silent.append("known")
        return found, silent

    def trust(self, item):
        """2: ours, 1: works of this source were accepted, 0: unknown.  It shortens the questions and opens no door:
        keys are looked for, code is reviewed, and nothing is merged or published for it."""
        if item["born"] == "own":
            return 2
        works = (read_json(self.trust_file, {}).get("sources") or {}).get(item["source"]) or {}
        accepted = works.get("accepted")
        return int(isinstance(accepted, int) and accepted >= r.KNOWN)

    # ---------- one item ----------

    def closed(self):
        """A closed gate goes on collecting its queue and decides about nothing."""
        return os.path.exists(os.path.join(self.folder, self.name, "closed"))

    def step(self):
        """Decide about one item.  False if there is nothing that can be done now."""
        now = int(time.time())
        row = next((row for row in self.queue() if row["after"] <= now), None)
        if row is None:
            return False
        item = json.loads(row["body"])
        desk = Desk(self, item, row["tries"])
        try:
            found = desk.route("owner", "key") if item.get("key") else self.rules.decide(item, desk)
        except unit.Busy as why:
            print(f"gate {self.name}: {item['id']}: {why}", file=sys.stderr, flush=True)
            self.db.execute("UPDATE items SET tries = tries + 1, after = ? WHERE id = ?", (now + PAUSE * (row["tries"] + 1), item["id"]))
            return True
        except (money.Wait, unit.NoKey) as why:                                     # only the owner can help, and may do so at any time
            self.db.execute("UPDATE items SET after = ? WHERE id = ?", (max(now + PAUSE, min(getattr(why, "until", None) or 0, now + 900)), item["id"]))
            self.say(money=now, why=why)
            self.told = True
            return True
        except Empty:                                                               # the purse; tomorrow it is full again
            self.db.execute("UPDATE items SET after = ? WHERE id = ?", (now - now % 86400 + 86400, item["id"]))
            self.say(purse=time.strftime("%Y-%m-%d", time.gmtime()))
            return True
        if desk.said and self.told:                                                 # a unit answered, so the old reason is gone
            self.say(money=0, why="")
            self.told = False
        self.db.execute("INSERT OR IGNORE INTO routes (id, version, at, body) VALUES (?, ?, ?, ?)", (item["id"], row["version"], now, json.dumps(found, ensure_ascii=False)))
        return True

    def alone(self):
        """One keeper for one gate.  The lock goes with the process, however it ends."""
        self.lock = open(os.path.join(self.folder, self.name, "lock"), "w", encoding="utf-8")
        with contextlib.suppress(BlockingIOError):
            if fcntl:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        return False

    def greet(self):
        """Come to the desk now and then, so that the page of the town shows this unit at work.  The gate never waits for it,
        and when the gate stands still, the visits end."""
        said = False
        while True:
            if time.monotonic() - self.beat < STILL:
                with contextlib.suppress(Exception, SystemExit):        # no desk, no code: money.py speaks of that
                    if not said:
                        self.desk.post("step", kind="read", text="Стою у ворот, смотрю новые заявки")
                        said = True
                    self.desk.look()
            time.sleep(VISIT)

    def work(self):
        if not self.alone():
            sys.exit(f"gate {self.name}: another keeper is here already")
        if self.desk:
            threading.Thread(target=self.greet, daemon=True).start()
        while True:
            self.beat = time.monotonic()
            self.collect()
            end = time.monotonic() + (LOOK if self.github.token else LOOK_BARE)
            while time.monotonic() < end:
                self.beat = time.monotonic()
                self.say(alive=int(time.time()))
                if self.closed() or not self.step():
                    time.sleep(2)


class Empty(Exception):
    """Nothing is left in the purse for today."""


class Desk:
    """What the rules of a gate may use for one item."""

    def __init__(self, gate, item, tries):
        self.gate, self.item, self.tries, self.settings = gate, item, tries, gate.settings
        self.trust, self.cost, self.said = gate.trust(item), 0, []
        others, self.silent = gate.others()
        self.older = r.alike(item, others)

    def seats(self):
        """The kinds of review that the files need, as the yard counts them."""
        return [p["id"] for p in self.gate.github.needed(self.item["files"])]

    def units(self, asks, count):
        """The answers of `count` different units, or None when they stay silent.  A busy unit is replaced by the next one
        of the list; an answer given before a pause is asked again."""
        if self.tries >= TRIES:
            return None
        self.said, busy = [], None
        for model in self.settings["units"]:
            for _ in range(2):                                                      # once more, if it was no answer
                if not self.gate.purse.left():
                    raise Empty
                try:
                    said, cost = self.question(model, asks)
                except unit.Busy as why:
                    busy = why
                    break
                self.gate.purse.note(self.item["id"], model, cost, said is not None)
                self.cost += cost
                if said:
                    self.said.append({"unit": model, **said})
                    break
            if len(self.said) == count:
                return self.said
        if busy:
            raise busy
        return None

    def question(self, model, asks):
        """One question to one unit.  Without a good key nobody is asked for some minutes, and no place is taken."""
        gate = self.gate
        if time.time() < gate.mute[0]:
            raise unit.NoKey(gate.mute[1])
        try:
            return self.paid(model, asks)
        except unit.NoKey as why:
            gate.mute = (time.time() + MUTE, str(why))
            raise

    def paid(self, model, asks):
        words = (model, self.item, asks, self.older, self.gate.plan["reviews"], self.settings["prices"])
        if self.gate.desk is None:
            return self.gate.ask(*words)
        with money.Place(self.gate.desk, model) as place:
            try:
                said, cost = self.gate.ask(*words)
            except unit.Busy as why:
                place.asked = why.maybe_paid
                raise
            place.asked, place.cost = True, cost / 1e6
            return said, cost

    def route(self, to, why, who=(), **more):
        extra = {"left_out": self.silent} if self.silent else {}
        return r.route(self.item, self.gate.name, to, why, who, trust=self.trust, fork=self.item["fork"], said=self.said, cost=self.cost, **extra, **more)


def main():
    with open(os.path.join(HERE, "gate.json"), encoding="utf-8") as f:
        whole = json.load(f)
    names, services = list(whole["gates"]), whole["services"]
    p = argparse.ArgumentParser(description="The keeper of one gate of the town.")
    p.add_argument("name", choices=names)
    p.add_argument("--folder", default=FOLDER)
    p.add_argument("--known", default="", help="decisions of the past, one JSON with id and title in each line")
    p.add_argument("--trust", default="", help="fu-trust/1: how many works of a source were accepted")
    p.add_argument("--town", default="", help="the folder of the town on this computer, for its letters and tasks")
    p.add_argument("--desk", default="", metavar="URL", help="the address of this town; its limit of the day then holds for the units of the gate")
    p.add_argument("--key-file", default="", help="where the key is, when it is not in the environment; the auth.json of pi will do")
    p.add_argument("--service", default="", choices=["", *services], help="who answers for the units; else the first one that has a key")
    args = p.parse_args()
    service, desk = money.service_of(args.key_file, services, args.service), None
    if args.desk and (desk := money.desk_of(args.town, args.desk, args.name)) is None:
        sys.exit(f"gate {args.name}: no code for the desk; run page.py --join")

    def ask(*words):                                    # the key is read each time, so a new one works at once
        return unit.ask(*words, key=money.key(args.key_file, service), service=service)
    try:
        Gate(args.name, args.folder, ask=ask, service=service, known=args.known, trust=args.trust, town=args.town, desk=desk).work()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
