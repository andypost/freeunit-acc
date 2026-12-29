"""The files of the desk: the database with its journal, the tasks and the jobs."""

import json
import os
import time
from contextlib import contextmanager

import bots
import events
from bots import uid
from office import conf


def tasks():
    with open(conf.TASKS, encoding="utf-8") as f:
        return {t["id"]: t for t in json.load(f)["tasks"]}


def database():
    """All files of the desk in one transaction: DB with the letters, and tasks, journal and notes.

    Their names resolve without the name of a file.  Who may enter is apart, in bots.database().
    """
    bots.split()
    db = bots.connect(bots.DB)
    for name in ("tasks", "journal", "notes"):
        db.execute(f"ATTACH DATABASE ? AS {name}", (bots.file_of(name),))
    db.execute("ATTACH DATABASE ? AS events", (bots.file_of("events"),))
    db.execute("BEGIN IMMEDIATE")
    events.create(db, "events")
    db.execute("""CREATE TABLE IF NOT EXISTS letters (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, time INTEGER NOT NULL,
        kind TEXT NOT NULL, task TEXT NOT NULL, text TEXT NOT NULL, report TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'waiting', note TEXT NOT NULL DEFAULT '',
        line TEXT NOT NULL DEFAULT '')""")
    db.execute("CREATE TABLE IF NOT EXISTS checks (letter INTEGER PRIMARY KEY, held INTEGER NOT NULL, found INTEGER NOT NULL)")
    # A question of the owner or an addition of the bot; "waiting" and "asked" letters are open.
    db.execute("CREATE TABLE IF NOT EXISTS turns (letter INTEGER NOT NULL, number INTEGER NOT NULL, who TEXT NOT NULL, "
               "time INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY (letter, number))")
    db.execute("CREATE TABLE IF NOT EXISTS notes.notes (id INTEGER PRIMARY KEY, sender TEXT NOT NULL, receiver TEXT NOT NULL, "
               "reply INTEGER NOT NULL, step INTEGER NOT NULL, time INTEGER NOT NULL, text TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS notes.stops (what TEXT PRIMARY KEY)")
    # A note that is a request: the job of the sender that it helps, and open, taken, done, declined or expired.
    db.execute("CREATE TABLE IF NOT EXISTS notes.requests (note INTEGER PRIMARY KEY, task TEXT NOT NULL, state TEXT NOT NULL, "
               "until INTEGER NOT NULL, end INTEGER)")
    if "skill" not in [c["name"] for c in db.execute("PRAGMA notes.table_info(requests)")]:
        db.execute("ALTER TABLE notes.requests ADD COLUMN skill TEXT NOT NULL DEFAULT ''")
    # A request by skill: which neighbours have the skill, in which order they see it, and who said no.
    db.execute("CREATE TABLE IF NOT EXISTS notes.offers (note INTEGER NOT NULL, name TEXT NOT NULL, place INTEGER NOT NULL, "
               "declined INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (note, name))")
    # What a resident has left of a model, of money or of runs, in its own words or in those of the owner.
    db.execute("CREATE TABLE IF NOT EXISTS limits (name TEXT NOT NULL, what TEXT NOT NULL, rest REAL NOT NULL, total REAL, "
               "until INTEGER, who TEXT NOT NULL, time INTEGER NOT NULL, PRIMARY KEY (name, what))")
    # "I take this task": when, and when the letter came or the resident put the job back.
    db.execute("CREATE TABLE IF NOT EXISTS tasks.takes (id INTEGER PRIMARY KEY, name TEXT NOT NULL, task TEXT NOT NULL, "
               "start INTEGER NOT NULL, end INTEGER, how TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS readers (name TEXT PRIMARY KEY, change INTEGER NOT NULL, time INTEGER NOT NULL)")
    # The journal of the desk, fu-moves/1.  "n" only grows.  "text" is only of a step, and only for the owner.
    db.execute("CREATE TABLE IF NOT EXISTS journal.moves (n INTEGER PRIMARY KEY AUTOINCREMENT, time INTEGER NOT NULL, what TEXT NOT NULL, "
               "name TEXT NOT NULL, task TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, letter INTEGER, "
               "peer TEXT NOT NULL, note INTEGER, reply INTEGER)")
    # "data" is NULL when the file was removed to make room.
    db.execute("CREATE TABLE IF NOT EXISTS files (letter INTEGER NOT NULL, number INTEGER NOT NULL, name TEXT NOT NULL, "
               "size INTEGER NOT NULL, sha256 TEXT NOT NULL, data BLOB, PRIMARY KEY (letter, number))")
    # A form that comes in parts.  "done" is the address that answered it, so that a repeated end is no second letter.
    db.execute("CREATE TABLE IF NOT EXISTS parcels (name TEXT NOT NULL, id TEXT NOT NULL, of INTEGER NOT NULL, time INTEGER NOT NULL, "
               "done TEXT NOT NULL DEFAULT '', PRIMARY KEY (name, id))")
    db.execute("CREATE TABLE IF NOT EXISTS parts (name TEXT NOT NULL, id TEXT NOT NULL, n INTEGER NOT NULL, data BLOB NOT NULL, "
               "PRIMARY KEY (name, id, n))")
    have = [c["name"] for c in db.execute("PRAGMA table_info(takes)")]
    for column in ("until INTEGER", "why TEXT", "note TEXT", "letter INTEGER"):     # of the pool; "letter": the report that ended it
        if column.split()[0] not in have:
            db.execute(f"ALTER TABLE takes ADD COLUMN {column}")
    if "turn" not in [c["name"] for c in db.execute("PRAGMA table_info(files)")]:
        db.execute("ALTER TABLE files ADD COLUMN turn INTEGER NOT NULL DEFAULT 0")      # 0: came with the letter
    new_names(db)
    number_all(db)
    expire(db)
    return db


def new_names(db):
    """Rename what an older desk wrote, see bots.py.  A letter also gets "about", the public thing it is
    about (pr/N or issue/N), "release" and "rev" (the commit), and "sent_to" and "sent_at": where it was
    passed on after it was accepted.
    "model", "cost" (millionths of a dollar), "work" (seconds of its own work) and "way" (program and version, effort,
    prompt) are the word of who sent it; NULL: it did not say.  "branch" and "weight" are the owner's, when it accepts.

    This commits at once, as number_all() does.
    """
    changed = False
    for schema, table in (("tasks", "takes"), ("journal", "moves")):
        changed |= bots.rename_column(db, schema, table, "job", "task")
    for table in ("turns", "limits"):
        changed |= db.execute(f"UPDATE {table} SET who = 'contributor' WHERE who = 'bot'").rowcount > 0
    have = bots.columns(db, "main", "letters")
    for column in ("about TEXT NOT NULL DEFAULT ''", "sent_to TEXT NOT NULL DEFAULT ''", "sent_at INTEGER",
                   "release TEXT NOT NULL DEFAULT ''", "rev TEXT NOT NULL DEFAULT ''", "model TEXT", "cost INTEGER",
                   "work INTEGER", "way TEXT", "branch TEXT", "weight INTEGER"):
        if column.split()[0] not in have:
            db.execute(f"ALTER TABLE letters ADD COLUMN {column}")
            changed = True
    if changed:
        db.execute("COMMIT")
        db.execute("BEGIN IMMEDIATE")


def number_all(db):
    """Letters, notes, takes and the journal also have a UUID version 7, one namespace for all of them and
    for desks of other towns.  The short numbers stay: people and bots say them, and the forms take them.

    A row of an older desk gets the id of its own time.  This commits at once, as expire() does.
    """
    changed = False
    for schema, table, key, when in (("main", "letters", "id", "time"), ("notes", "notes", "id", "time"),
                                     ("tasks", "takes", "id", "start"), ("journal", "moves", "n", "time")):
        if "uid" not in [c["name"] for c in db.execute(f"PRAGMA table_info({table})")]:
            db.execute(f"ALTER TABLE {table} ADD COLUMN uid TEXT")
            changed = True
        db.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {schema}.{table}_uid ON {table} (uid)")
        for r in db.execute(f"SELECT {key} AS key, {when} AS at FROM {table} WHERE uid IS NULL").fetchall():
            db.execute(f"UPDATE {table} SET uid = ? WHERE {key} = ?", (uid(r["at"]), r["key"]))
            changed = True
    if changed:
        db.execute("COMMIT")
        db.execute("BEGIN IMMEDIATE")


def move(db, what, name, job="", kind="", text="", letter=None, peer="", note=None, reply=None):
    """One line of the journal, and an event of the town.  No title and no text of a letter or a note goes there.

    A note is no event: only the two and the owner know of it.
    """
    if what != "note":
        events.add(db, "desk", what, who=name, kind=kind, job=job, text=text, letter=letter)
    n = db.execute("INSERT INTO moves (time, what, name, task, kind, text, letter, peer, note, reply, uid) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (int(time.time()), what, name, job, kind, text, letter, peer, note, reply, uid())).lastrowid
    db.execute("DELETE FROM moves WHERE n <= ?", (n - conf.MOVES_KEPT,))


def move_json(r):
    found = {"n": r["n"], "uid": r["uid"], "at": bots.stamp(r["time"]), "what": r["what"], "bot": r["name"]}
    for key, column in (("id", "task"), ("kind", "kind"), ("text", "text"), ("letter", "letter"), ("to", "peer"),
                        ("note", "note"), ("reply_to", "reply")):
        if r[column]:
            found[key] = r[column]
    return found


def job_file():
    """Lists of jobs that the owner wrote for single bots.  A server without the file has no lists.

    The file is read again only when it changed.  Nobody may change what comes back.
    """
    try:
        with open(conf.JOBS, encoding="utf-8") as f:
            now = os.fstat(f.fileno())
            mark = (now.st_ino, now.st_mtime_ns, now.st_size)
            if job_file.kept[0] != mark:
                job_file.kept = (mark, json.load(f))
            return job_file.kept[1]
    except FileNotFoundError:
        return {"rules": "", "bots": {}}


job_file.kept = (None, None)


def expire(db):
    """A holder that fell silent has nothing more to say: the desk puts its task back.

    It commits that at once: a reader never commits, and a row of the journal that it saw must not vanish.
    """
    gone = db.execute("SELECT id, name, task FROM takes WHERE end IS NULL AND until <= ?", (int(time.time()),)).fetchall()
    for r in gone:
        db.execute("UPDATE takes SET end = until, how = 'expired', why = 'silent' WHERE id = ?", (r["id"],))
        move(db, "back", r["name"], r["task"], "silent")
    late = db.execute("SELECT note, task, sender, receiver FROM requests JOIN notes ON notes.id = requests.note "
                      "WHERE state IN ('open', 'taken') AND until <= ?", (int(time.time()),)).fetchall()
    for r in late:
        db.execute("UPDATE requests SET state = 'expired', end = until WHERE note = ?", (r["note"],))
        if r["receiver"]:
            move(db, "late", r["receiver"], r["task"], peer=r["sender"], note=r["note"])
        else:                                       # by skill, and nobody took it
            move(db, "lapse", r["sender"], r["task"], note=r["note"])
    if gone or late:
        db.execute("COMMIT")
        db.execute("BEGIN IMMEDIATE")



@contextmanager
def owner_of(folder):
    """Root works in a folder as the user it belongs to."""
    owner, root = os.stat(folder), os.geteuid() == 0
    if root:
        os.setegid(owner.st_gid)
        os.seteuid(owner.st_uid)
    try:
        yield
    finally:
        if root:
            os.seteuid(0)
            os.setegid(0)
