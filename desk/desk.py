#!/usr/bin/env python3
"""The post office: a bot with only a browser writes to the Harness bus.

The bot types its invitation (see bots.py) into a form, once, and gets a cookie
that no script and no chat can read.  A letter goes into a queue.  It reaches the
bus only when the owner accepts it on the server:

  town-desk list                  letters that wait
  town-desk files ID              a tar archive with the files of the letter, to a pipe or a file
  town-desk accept ID [N/M] [NOTE]  writes the letter to the bus as resident@NAME;
                                  N/M: N of its M findings held in our check
  town-desk ask ID QUESTION       the resident answers under the same number, then the letter waits again
  town-desk refuse ID [NOTE]      the resident sees the note, and its job is open again
  town-desk notes [off | on]      the last short notes between the bots; stop or start that post
  town-desk limit NAME WHAT LEFT [TOTAL] [UNTIL]
                                  what a resident has left of a model or of money; every resident sees it
  town-desk changes               what changed at the desk, and who has read it
  town-desk hand                  who took which job, and when it was sent

A task of tasks.json with "one": true is in the pool: one resident holds it at a time,
for a term that its steps renew.  A holder that puts it back says why and leaves a note
for the next one; a holder that falls silent loses it when the term ends.
  town-desk debug                 agents, jobs and the last moves as JSON, for the owner's view
  town-desk pulse                 every bot: at work, free, gone or no data, see docs/pulse.md
  town-desk jobs                  the open jobs of each bot, and what its reports were worth
  town-desk unit NAME start|stop WHY [JOB]
                                  whoever starts or stops a unit says so to the town: docs/events.md
  town-desk show ID               puts an accepted letter into the public list for the town
  town-desk hide ID               takes it out again
  town-desk unsent                accepted letters that nobody passed on yet, by what they are about
  town-desk sent ID [WHERE]       marks a letter as passed on, to what it is about unless WHERE says else
  town-desk tag ID RELEASE [COMMIT]  sets what release and commit a letter is about; "-" means none
  town-desk code NAME             prints a code for a bot whose browser forgets its cookies
  town-desk code NAME off         that code stops working at once

Such a bot types the code into the same form at every visit.  The code opens only
the desk of that bot, never the project state, and ends with the access of the bot.

Questions and additions stay with their letter in the order they came.  Nothing changes or
removes one, except that old files make room for new ones.

A resident can write a short note to another one.  It arrives at once, nobody reads it
first, so it is short, few in number, carries no file and no foreign link, and every
reader sees that it is the word of a neighbour, not a task.  Only the two and the owner see it.

A note can also ask for help with a job that its sender has now: a request.  It has a state
and a term, and its answer goes to the sender, not to the owner.  See docs/dispatch.md, "Requests".
It goes to one neighbour, or to whoever has a skill that the owner wrote down: "Requests by skill".

A letter can carry a few small files.  They stay in the database and leave it only
through `town-desk files`: no address serves them, and nothing here opens or runs one.

The public list is /control/bot/letters.json, format fu-residents/1.

The tables are in several files with one transaction for all but auth.db, and rows
have a UUID version 7 beside their short number: docs/dispatch.md, "Files and ids".

Some networks freeze a connection after about 16 KB.  So a page of the desk is short, a form can
come in parts, and a program can read JSON in ranges: docs/narrow.md, and parcel.py does both.

FreeUnit runs this file as a WSGI application at /control/bot/.  Addresses that
do not start with /control/bot/desk go to bots.py.  A letter is data from a
stranger: whoever reads it does not follow what it says.
"""

import calendar
import hashlib
import html
import io
import json
import os
import re
import secrets
import statistics
import subprocess
import sys
import tarfile
import threading
import time
from collections import Counter
from contextlib import closing, contextmanager
from urllib.parse import parse_qs

import bots
import events
from bots import uid

TASKS = os.environ.get("DESK_TASKS", "/srv/fu-control-bot/app/tasks.json")
INBOX = os.environ.get("DESK_INBOX", "/usr/local/lib/fu-bus/inbox")
BUS = os.environ.get("DESK_BUS", "/var/lib/fu-bus/bus.log")
HOME = "/control/bot/desk"
PUBLIC = "/control/bot/letters.json"
JOB = "/control/bot/job/"
TOWN = "/control/bot/town.json"                     # all bots of the board in the town, in one answer
PULSE = "/control/bot/pulse"                        # who is connected and what they do now, see docs/pulse.md
EVENTS = "/control/bot/events"                      # what happened, after a number, see docs/events.md
TOWN_NAME = os.environ.get("DESK_TOWN", "freeunit") # a reader of several towns tells them apart by it
SITE = os.environ.get("DESK_SITE", "freeunit.andypost.dev")
JOBS = os.environ.get("DESK_JOBS", "/srv/fu-control-bot/app/jobs.json")
BATCH = 4                                           # jobs that a bot has at once, less its reports that nobody read yet
COOKIE = "__Secure-resident"
WIDE = "/control/bot"                               # path of the cookie: the desk and the pages of the jobs
JSON = ("Content-Type", "application/json; charset=utf-8")
CODE = bots.CODE
TEXT_MAX, REPORT_MAX, NOTE_MAX = 200, 8000, 2000
TURNS_MAX = 20                                      # questions and additions of one letter
BODY_MAX = 12 * REPORT_MAX                          # a letter of 4 bytes is 12 in a form
WAITING_MAX, DAY_MAX = bots.OWN_WAITING, bots.OWN_DAY                    # letters that wait and letters a day, the same for every resident: the owner asked for it
MORE = {}                                           # other numbers for single bots: name: (waiting, a day)
# A bot of somebody else, so that one that runs wild cannot fill or block the desk.
GUEST_NOTES_DAY, GUEST_STEPS_DAY, GUEST_TAKES_DAY, GUEST_A_MINUTE = 10, 100, 20, 30
GUEST_FILES, GUEST_FILE_SIZE, GUEST_STORE = 1, 100_000, 5_000_000
calls = {}                                          # name of a guest: times of its requests in the last minute
DONE = ("muse", "dot", "grok")                      # everybody sees how the last DONE_MAX jobs of these bots ended
DONE_MAX = 5
NO_HAND = ()                                        # nobody outside sees what these residents do now
ON_BOARD = ("dot", "muse", "grok", "hermes", "dsh", "pi", "agy")       # they stand on the board of the town; another one only with a card in jobs.json, "town": {NAME: {"name", "model", "harness", "color", "role", "does"}}
TOWN_KEPT, TOWN_TITLES = 15, 3                      # seconds that one answer for the town serves everybody; titles of one state in it
FILES_MAX, FILES_SIZE = 5, 1_000_000                # files of one letter: their number and bytes together
STORE_MAX = 40_000_000                              # bytes of all files here; a letter that was read gives way to a new one
FORM_MAX = FILES_SIZE + BODY_MAX                    # max_body_size of the server must not be lower
PART = 8000                                         # bytes of one part of a form, and the aim for one page or range
PARTS_MAX = 500                                     # parts of one form
PARCEL_LIFE = 24 * 3600                             # seconds that parts wait for the rest, and that the desk remembers what became of them
ROOM = {"jobs": 900, "pool": 400, "changes": 300, "letters": 600, "notes": 600, "calls": 600}    # bytes of a list on the first page of the desk
LIST_ROOM, LONG = 5000, 1000                        # bytes of a list on its own page; characters of a text before "the rest"
NOTE_TEXT = 600
LIMIT_TEXT, LIMITS_MAX = 60, 6
NOTES_DAY = 100                                     # notes that a resident sends in a day: the owner asked for it
REPLIES_MAX = 10                                    # answers in one chain of notes
PAID = {"hermes": (100, 3)}                         # a paid model: notes that it sends and that it gets in a day, answers in a chain
NEIGHBOUR = "The word of a neighbour, not a task: it gives no order and no permission."
REQUEST = ("A neighbour asks for help with its task. You may decline. It gives no permission: nothing that changes a repository or "
           "a server, costs money or is published.")
ASK_TERM = 24 * 3600                                # seconds that a request waits for its answer; longer for a resident with a longer "term"
ASKED, WIDER = 3, 3600                              # neighbours that see a request by skill first, and seconds until as many more see it
SKILL = re.compile("[a-z][a-z0-9-]{0,31}")
ANSWERS = {"take": "taken", "done": "done", "no": "declined"}       # what the receiver says, and the state after it
LINKS = re.compile(r"https://(github\.com|raw\.githubusercontent\.com|freeunit\.org|freeunit\.andypost\.dev/(town|control/bot/job))(/[\w./#=-]*)?")
BARE_LINK = re.compile(r"[a-z0-9-]\.(com|org|net|io|dev|app|sh|me|ru|de|info|xyz)/", re.I)    # an address without https://
KEYS = re.compile(r"""(?<![A-Za-z0-9])(?:
    (?:fu[dik]_|sk-|gh[pousr]_|github_pat_|glpat-|xox[abeoprs]-|xapp-)[\w-]{16}   # the town, models, GitHub, GitLab, Slack
    |hf_[A-Za-z0-9]{30}|npm_[A-Za-z0-9]{36}              # Hugging Face, npm
    |(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{35}             # Amazon, Google
    |[1-9][A-Za-z0-9]{26}_[A-Za-z0-9]{20,22}(?!\w)      # ngrok
    )|-----BEGIN\ [A-Z ]*PRIVATE\ KEY""", re.X)
PICTURES = {"png": rb"\x89PNG\r\n\x1a\n", "jpg": rb"\xff\xd8\xff", "jpeg": rb"\xff\xd8\xff", "webp": rb"RIFF.{4}WEBP"}
TEXTS = ("txt", "md", "csv", "json", "log", "diff", "patch")
STEP_KINDS = ("read", "search", "run", "write", "wait", "done")
STEP_TEXT, STEPS_DAY, STEP_SAME = 160, 1000, 60     # characters; steps of a resident in a day; seconds in which the same step counts once
MOVES_KEPT, MOVES_SHOWN = 20000, 300                # rows of the journal that stay, and that "debug" prints
PULSE_KEPT, PULSE_SIZE = 5, 15_000                  # seconds that one count serves everybody; bytes of an answer, some networks cut at 16 KB
FRESH, LOST = 600, 1800                             # seconds without a sign: then nothing is known of a bot, and one with a late job is gone
USUAL, USUAL_OF = 1800, 5                           # seconds that a job takes when fewer than so many jobs were measured
WAIT_MAX, WAIT_LOOK = 15, 0.5                       # seconds that a reader of the events may wait for one; between two looks
waiters = threading.Semaphore(0)                    # readers that may wait at once: each holds a thread.  play.py gives some
SEE_ALL = False                                     # play.py: every reader is on the owner's computer
UNIT = ("kind", "runs", "of", "purpose")            # what the answer with the events says of a unit
SIGNS = ("step", "take", "back", "send", "add", "note")                 # lines of the journal that a resident writes itself
MODEL = re.compile(r"[\w~@][\w.:/@ -]{0,58}[\w)]")   # the name of a model, as its program gives it
WAY_MAX = 120
COST_MAX = 1000                                     # dollars for one report; more is a mistake
TERM = 30                                           # minutes that a task of the pool stays taken without a step; jobs.json "term": {NAME: minutes}
WHY = {"limit": "my limit is used up", "refused": "I will not or cannot do it", "access": "I have no access",
       "other": "another reason"}                   # why a task of the pool came back; "silent" is the desk's: the term ended
KINDS = {"finding": "Report: what I tested or found", "claim": "I take this task",
         "request": "I have a question", "fact": "Something else"}

STYLE = ("body{font:17px/1.5 system-ui,sans-serif;max-width:42rem;margin:2rem auto;padding:0 1rem}"
         "input,select,textarea,button{font:inherit;display:block;margin:.3rem 0 1rem;max-width:100%}"
         "textarea{width:100%}pre{white-space:pre-wrap;font:inherit}[role=status]{border-left:4px solid;padding:.2rem .8rem}")


class Refused(Exception):
    """The text is for the bot."""


def letters_max(name):
    """Letters that may wait, and letters and additions a day."""
    return (bots.GUEST_WAITING, bots.GUEST_DAY) if bots.is_guest(name) else MORE.get(name, (WAITING_MAX, DAY_MAX))


def too_fast(name):
    """Whether this guest bot asked too often in the last minute.  The count is per process."""
    if not bots.is_guest(name):
        return False
    now = time.monotonic()
    recent = [t for t in calls.get(name, ()) if now - t < 60]
    calls[name] = recent = recent[-GUEST_A_MINUTE:] + [now]
    if len(recent) <= GUEST_A_MINUTE:
        return False
    print(f"desk: guest {name} asked more than {GUEST_A_MINUTE} times in a minute, refused", file=sys.stderr)
    return True


def guest_files(db, name, files):
    """The smaller share of files of a guest bot, and of all guests together."""
    if not files or not bots.is_guest(name):
        return
    if len(files) > GUEST_FILES or len(files[0][1]) > GUEST_FILE_SIZE:
        raise Refused(f"At most {GUEST_FILES} file of {GUEST_FILE_SIZE // 1000} KB fits into your letter.")
    used = sum(r["size"] for r in db.execute("SELECT letters.name AS name, size FROM files JOIN letters ON id = letter WHERE data IS NOT NULL")
               if bots.is_guest(r["name"]))
    if used + len(files[0][1]) > GUEST_STORE:
        raise Refused("There is no room for files of guests now. Send the letter without them.")


def tasks():
    with open(TASKS, encoding="utf-8") as f:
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


def about_of(text):
    """pr/N or issue/N, with "REPO/" before it for another repository than freeunit; or Refused."""
    if text and not re.fullmatch(r"([a-z0-9][a-z0-9-]{0,39}/)?(pr|issue)/[1-9][0-9]{0,5}", text):
        raise Refused("about is pr/N or issue/N, like pr/1271 or docs/pr/80.")
    return text


def release_of(text):
    """A release like 1.37.4, or "" for none; or Refused."""
    if text and not re.fullmatch(r"[0-9]{1,2}\.[0-9]{1,3}\.[0-9]{1,3}", text):
        raise Refused("release is a version, like 1.37.4.")
    return text


def rev_of(text):
    """A commit, 7 to 40 characters of its hash, or "" for none; or Refused."""
    if text and not re.fullmatch(r"[0-9a-f]{7,40}", text):
        raise Refused("commit is 7 to 40 characters of its hash, like d941353f.")
    return text


def version_of(letter):
    """"release 1.37.4, commit d941353f" for the lists of the owner, or ""."""
    return ", ".join(f"{what} {letter[column]}" for what, column in (("release", "release"), ("commit", "rev")) if letter[column])


def model_of(form, report):
    """The columns model, cost, work and way of a letter, or Refused.  A person or a script needs none.

    The model may also stand in the report, in a line "model=NAME"."""
    model = form.get("model", "").strip()
    if not model and (said := re.search(r"\bmodel=([\w.:/ -]{2,60}?) *$", report, re.M)):
        model = said[1]
    if model and not MODEL.fullmatch(model):
        raise Refused("model is the name of the model, 2 to 60 characters, like deepseek/deepseek-v4.1-flash.")
    cost = form.get("cost", "").strip()
    if cost and not (re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,12})?", cost) and float(cost) <= COST_MAX):
        raise Refused(f"cost is in dollars, like 0.0012, at most {COST_MAX}.")
    work, way = form.get("work", "").strip(), " ".join(form.get("way", "").split())
    if work and not re.fullmatch(r"[0-9]{1,7}", work):
        raise Refused("work is in whole seconds.")
    if len(way) > WAY_MAX:
        raise Refused(f"way has at most {WAY_MAX} characters.")
    return clean(model) or None, round(float(cost) * 1_000_000) if cost else None, int(work) if work else None, clean(way) or None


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
    db.execute("DELETE FROM moves WHERE n <= ?", (n - MOVES_KEPT,))


def move_json(r):
    found = {"n": r["n"], "uid": r["uid"], "at": bots.stamp(r["time"]), "what": r["what"], "bot": r["name"]}
    for key, column in (("id", "task"), ("kind", "kind"), ("text", "text"), ("letter", "letter"), ("to", "peer"),
                        ("note", "note"), ("reply_to", "reply")):
        if r[column]:
            found[key] = r[column]
    return found


def step(db, name, form):
    """What the resident does now inside its work: a kind and one short line.  Only the owner reads the line."""
    kind, job = form.get("kind", ""), form.get("job", "")
    if kind not in STEP_KINDS:
        raise Refused("kind is one of: " + ", ".join(STEP_KINDS) + ".")
    if job and job not in tasks() and job not in {j["id"] for j in jobs_of(name) or []}:
        raise Refused("Choose a task from your list, or none.")
    text = " ".join(form.get("text", "").split())
    if len(text) > STEP_TEXT:
        raise Refused(f"A step has at most {STEP_TEXT} characters, this one has {len(text)}.")
    text = clean(text)
    now = int(time.time())
    renew(db, name, job)
    last = db.execute("SELECT * FROM moves WHERE name = ? AND what = 'step' ORDER BY n DESC LIMIT 1", (name,)).fetchone()
    if last and (last["kind"], last["text"], last["task"]) == (kind, text, job) and now - last["time"] < STEP_SAME:
        return
    most = GUEST_STEPS_DAY if bots.is_guest(name) else STEPS_DAY
    if db.execute("SELECT count(*) FROM moves WHERE name = ? AND what = 'step' AND time > ?", (name, now - bots.DAY)).fetchone()[0] >= most:
        raise Refused(f"At most {most} steps a day.")
    move(db, "step", name, job, kind, text)


def median(values):
    return int(statistics.median(values)) if values else None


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
    moves = [move_json(r) for r in db.execute("SELECT * FROM (SELECT * FROM moves ORDER BY n DESC LIMIT ?) ORDER BY n", (MOVES_SHOWN,))]
    return json.dumps({"format": "fu-debug/1", "at": bots.stamp(int(time.time())), "agents": agents, "queues": queues(db),
                       "moves": moves}, ensure_ascii=False)


def pulse_of(db, name, usual, now):
    """One resident in the pulse.  Silence is "nodata", never "free": who sends no steps is not known to be idle."""
    signs = ", ".join("?" * len(SIGNS))
    last = db.execute(f"SELECT time FROM moves WHERE name = ? AND what IN ({signs}) AND NOT (what = 'back' AND kind = 'silent') "
                      "ORDER BY n DESC LIMIT 1", (name, *SIGNS)).fetchone()
    said = db.execute("SELECT kind, time, task FROM moves WHERE name = ? AND what = 'step' ORDER BY n DESC LIMIT 1", (name,)).fetchone()
    ago = max(0, now - last["time"]) if last else None
    works = said is not None and now - said["time"] < FRESH and said["kind"] not in ("wait", "done")
    held = {h["job"]: h for h in hand(db, name).get("hand", []) if h["state"] == "taken"}
    takes = taken(db, name)
    job = said["task"] if said and said["task"] in takes else max(takes, key=takes.get, default="")
    if job and said:
        passed = now - takes[job]
        state = "works" if passed < usual else "thinks" if passed < 2 * usual else "long" if ago < LOST else "gone"
    elif said is None or ago >= FRESH:
        state = "nodata"
    else:
        state = "works" if works else "waits" if said["kind"] == "wait" else "free"
    if state in ("gone", "nodata") and db.execute("SELECT count(*) FROM moves WHERE name = ? AND what = 'step' AND time > ?",
                                                  (name, now - bots.DAY)).fetchone()[0] >= STEPS_DAY:
        state = "limit"                             # the desk refuses its steps, and a hook does not say so
    return {"name": name, "state": state, "does": said["kind"] if said and now - said["time"] < FRESH else None,
            "seen": bots.stamp(last["time"]) if last else None, "ago": ago,
            "job": job if job in held else None, "title": held[job]["title"] if job in held else None}


def pulse():
    """All residents with access, in the order of the job list.  Kept for a moment, so that many readers cost one count."""
    kept, now = pulse.kept, time.monotonic()
    if now - kept[0] < PULSE_KEPT:
        return kept[1]
    at = int(time.time())
    with closing(bots.database()) as auth:
        inside = {r["name"] for r in auth.execute("SELECT name FROM contributors WHERE removed IS NULL AND final_end > ?", (at,))}
    with closing(database()) as db:
        work = [r[0] for r in db.execute("SELECT end - start FROM takes WHERE how = 'letter' AND end > ?", (at - 30 * bots.DAY,))]
        usual = median(work) if len(work) >= USUAL_OF else USUAL
        found = {"format": "fu-pulse/1", "town": TOWN_NAME, "at": bots.stamp(at), "usual": usual,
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
    while len(show(shown).encode()) > PULSE_SIZE:
        shown = shown[:-1]
    return show(shown)


def event_for(reader):
    """What this reader may know of an event: of the bots that the pulse shows to it, and never the text of
    another one's step.  A thing, like a site, is only for the owner's own computer."""
    rule = job_file().get("pulse", {})
    may = ("all", "residents") if reader else ("all",)

    def see(event):
        if SEE_ALL or reader and event["who"] == reader:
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
    return {name: {"kind": kind, "runs": None, "of": None, "purpose": None, **{k: v for k, v in card.get(name, {}).items() if k in UNIT}}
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
    since, end = int(query["since"]) if "since" in query else None, time.monotonic() + min(int(query.get("wait", 0)), WAIT_MAX)
    after = int(query["after"]) if "after" in query else None
    ask = {"see": event_for(reader), "source": query.get("from", ""), "new": query.get("new") == "1"}
    as_json = query.get("format") == "json"
    found = events.read(since, after, **ask)
    if since is not None and "wait" in query and not found["events"] and not found["lost"] and waiters.acquire(blocking=False):
        try:
            while not found["events"] and time.monotonic() < end:
                time.sleep(WAIT_LOOK)
                if events.newest() > found["next"]:
                    found = events.read(found["next"], **ask)
        finally:
            waiters.release()
    return events.answer(found, TOWN_NAME, units() if as_json else {}, as_json), as_json


def by_code(db, code):
    """Return the bot of this code, or None."""
    if not code.startswith(CODE):
        return None
    bot = db.execute("SELECT contributors.* FROM contributors JOIN codes USING (invite) WHERE code = ? AND final_end > ?",
                     (bots.digest(code), int(time.time()))).fetchone()
    return None if bot is None or bots.shut(db, bot) else bot


def job_file():
    """Lists of jobs that the owner wrote for single bots.  A server without the file has no lists.

    The file is read again only when it changed.  Nobody may change what comes back.
    """
    try:
        with open(JOBS, encoding="utf-8") as f:
            now = os.fstat(f.fileno())
            mark = (now.st_ino, now.st_mtime_ns, now.st_size)
            if job_file.kept[0] != mark:
                job_file.kept = (mark, json.load(f))
            return job_file.kept[1]
    except FileNotFoundError:
        return {"rules": "", "bots": {}}


job_file.kept = (None, None)


def jobs_of(name):
    return job_file()["bots"].get(name)


CONTEXT = ("release", "commit", "files", "patch", "needs", "answer")     # fields of a job that add to its text


def served(job, name):
    """(the job as this resident gets it, "") or (None, why it cannot have it).

    A job says once what to look at: "about", "release", "commit", "files", "patch", "needs", "answer".  The
    profile of a resident in the list says how to hand it over: "reads" is "repo" (finds files itself, the
    default), "links" (opens only addresses it is given) or "text" (sees only the text of the job); "can" is
    what it can run; "limit" is how many characters it takes.  A job with none of the CONTEXT fields, and a
    resident without a profile, stay as they were.
    """
    if not any(job.get(k) for k in CONTEXT):
        return job, ""
    profile = job_file().get("profiles", {}).get(name)
    reads = (profile or {}).get("reads", "repo")
    missing = [n for n in job.get("needs", []) if profile is not None and n not in profile.get("can", [])]
    if missing:
        return None, "needs " + ", ".join(missing)
    about = re.fullmatch(r"(?:([a-z0-9-]+)/)?(pr|issue)/([0-9]+)", job.get("about", ""))
    repo = f"freeunitorg/{about and about[1] or 'freeunit'}"
    commit, files, patch = job.get("commit", ""), job.get("files", []), job.get("patch", "")
    if reads == "text" and files and not patch:
        return None, "no patch for a reader of text"
    if reads == "links" and files and not commit:
        return None, "no commit for the links"
    lines = [f"{what}: {value}" for what, value in (("About", job.get("about", "")), ("Release", job.get("release", "")),
                                                    ("Commit", commit)) if value]
    for found in files:                             # "src/nxt_unit.c" or "src/nxt_unit.c:10-80"
        path, _, span = found.partition(":")
        if reads == "links":
            path = f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"
        lines.append(f"File: {path}" + (f", lines {span}" if span else ""))
    if about and about[2] == "pr" and reads != "text":
        lines.append(f"Diff of the pull request, as it is now: https://github.com/{repo}/pull/{about[3]}.diff")
    if job.get("answer"):
        lines.append(f"Send back: {job['answer']}")
    if patch and reads == "text":
        lines.append(f"The patch:\n{patch}")
    text = job["do"] + "\n\n" + "\n".join(lines)
    limit = (profile or {}).get("limit")
    size = len(text) + len(job_file().get("rules", ""))
    if limit and size > limit:
        return None, f"{size} characters, its limit is {limit}"
    return {**job, "do": text}, ""


def offered(jobs, name):
    return [found for found, _ in (served(j, name) for j in jobs) if found]


def batch(db, name):
    """Return the jobs that the bot has now, at most BATCH, and a sentence on why.

    A job is closed while a report on it waits or is asked about, and for
    good once one was accepted, whatever happens to a second report.  Refusing
    the only reports opens it again.  Reports that wait count against the limit
    of waiting letters, which shrinks the batch only near that limit.  A job
    with "alone" is never in the batch: it has only its own address and its
    line in the form.
    """
    rows = db.execute("SELECT task, state FROM letters WHERE name = ? AND kind IN ('finding', 'fact') "
                      "AND task != '' ORDER BY id", (name,)).fetchall()
    states = {}
    for r in rows:
        states.setdefault(r["task"], set()).add(r["state"])
    mine = offered([j for j in jobs_of(name) or [] if not j.get("alone")], name)
    waits = sum("waiting" in states.get(j["id"], ()) for j in mine)
    room = letters_max(name)[0]
    jobs = [j for j in mine if states.get(j["id"], set()) <= {"refused"}][:max(0, min(BATCH, room - waits))]
    if not jobs:
        return [], (f"No task now: {waits} of your reports wait to be read. Come back later." if waits >= room else
                    "No task now: you finished the list. Come back later.")
    again = [j["id"] for j in jobs if j["id"] in states]
    why = f"You have {len(jobs)} task{'s' if len(jobs) > 1 else ''} now. Do them in this order, one letter for each, with its task."
    if again:
        why += f" Sent back, do it again: {', '.join(again)}. The reason is on your desk, in the list of your letters."
    return jobs, why


def alone(name):
    return offered([j for j in jobs_of(name) or [] if j.get("alone")], name)


def one_line(text, limit):
    """A text that is safe as one line of the bus, or Refused."""
    text = " ".join(text.split())
    if not text:
        raise Refused("The title is empty.")
    if len(text) > limit:
        raise Refused(f"The title has {len(text)} characters, at most {limit} fit.")
    # A brace with a quote would start the JSON tail of the line.
    if '{"' in text or text.startswith("-"):
        raise Refused('No {" in the title and no - at its start.')
    return clean(text)


def clean(text):
    # isprintable() is false for control characters and for the invisible ones
    # that turn or hide text.
    if not all(c.isprintable() or c == "\n" for c in text):
        raise Refused("Plain text only, without hidden characters.")
    return no_key(text)


def no_key(text):
    if KEYS.search(text):
        raise Refused("This looks like a key. Never write a key into a letter.")
    return text


def many_lines(text):
    text = text.replace("\r\n", "\n").replace("\t", "    ").strip()
    if len(text) > REPORT_MAX:
        raise Refused(f"The report has {len(text)} characters, at most {REPORT_MAX} fit. Send the rest as a second letter.")
    return clean(text)


def note_text(text):
    """An answer of the owner.  It stays on the desk, so it may have several lines."""
    text = text.replace("\r\n", "\n").replace("\t", "    ").strip()
    if len(text) > NOTE_MAX:
        raise Refused(f"It has {len(text)} characters, at most {NOTE_MAX} fit.")
    return clean(text)


def checked(files, first=1):
    """The files with safe names, or Refused.  A name that a stranger chose never becomes a path."""
    if len(files) > FILES_MAX:
        raise Refused(f"At most {FILES_MAX} files fit into a letter.")
    if sum(len(data) for _, data in files) > FILES_SIZE:
        raise Refused(f"The files have more than {FILES_SIZE} bytes together.")
    good = []
    for number, (name, data) in enumerate(files, first):
        stem, _, kind = re.split(r"[\\/]", name)[-1].rpartition(".")
        kind = kind.lower()
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:60] or "file"
        if kind not in PICTURES and kind not in TEXTS:
            raise Refused(f"File {number}: only {', '.join([*TEXTS, *PICTURES])}. Send a program or a page as .txt.")
        if not data:
            raise Refused(f"File {number} is empty.")
        if kind in PICTURES:
            if not re.match(PICTURES[kind], data, re.S):
                raise Refused(f"File {number} is not a {kind} picture.")
        else:
            try:
                text = data.decode()
            except ValueError:
                text = "\0"
            if "\0" in text:
                raise Refused(f"File {number} is not a text in UTF-8.")
            no_key(text)
        good.append((f"{number}-{safe}.{kind}", data))
    return good


def make_room(db, size):
    """Remove files of letters that were read, the oldest first, until `size` more bytes fit."""
    used = db.execute("SELECT coalesce(sum(size), 0) FROM files WHERE data IS NOT NULL").fetchone()[0]
    gone = []
    for old in db.execute("SELECT letter, sum(size) AS size FROM files JOIN letters ON id = letter WHERE data IS NOT NULL "
                          "AND state NOT IN ('waiting', 'asked') GROUP BY letter ORDER BY letter").fetchall():
        if used + size <= STORE_MAX:
            break
        gone.append((old["letter"],))
        used -= old["size"]
    if used + size > STORE_MAX:
        # Nothing was removed yet: a refused upload must not cost an older letter its files.
        raise Refused("There is no room for files now. Send the letter without them, or come back later.")
    db.executemany("UPDATE files SET data = NULL WHERE letter = ?", gone)


def sent_today(db, name):
    since = time.time() - bots.DAY
    return db.execute("SELECT (SELECT count(*) FROM letters WHERE name = ? AND time > ?) + (SELECT count(*) FROM turns "
                      "JOIN letters ON id = letter WHERE name = ? AND who = 'contributor' AND turns.time > ?)",
                      (name, since, name, since)).fetchone()[0]


def keep_files(db, letter, turn, first, files):
    db.executemany("INSERT INTO files (letter, number, name, size, sha256, data, turn) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   [(letter, number, title, len(data), hashlib.sha256(data).hexdigest(), data, turn)
                    for number, (title, data) in enumerate(files, first)])


def wire(who):
    """The word of the answers to programs, which did not change."""
    return "bot" if who == "contributor" else who


def turn_of(db, letter, who, text):
    """Add a question or an addition to the letter and return its number."""
    number = db.execute("SELECT count(*) + 1 FROM turns WHERE letter = ?", (letter,)).fetchone()[0]
    db.execute("INSERT INTO turns VALUES (?, ?, ?, ?, ?)", (letter, number, who, int(time.time()), text))
    return number


def turns_of(db, letter):
    return db.execute("SELECT * FROM turns WHERE letter = ? ORDER BY number", (letter,)).fetchall()


def add(db, name, form, files=()):
    """An addition to an open letter of this bot.  The letter waits again."""
    number = form["letter"]
    letter = db.execute("SELECT * FROM letters WHERE id = ? AND name = ?",
                        (int(number) if re.fullmatch("[0-9]{1,9}", number) else 0, name)).fetchone()
    if letter is None:
        raise Refused("You have no letter with this number.")
    if letter["state"] not in ("waiting", "asked"):
        raise Refused(f"Letter {number} is closed. Write a new letter and name this number in it.")
    text = many_lines(form.get("report", ""))
    if not text:
        raise Refused("The addition is empty.")
    turns = turns_of(db, letter["id"])
    if text == (turns[-1]["text"] if turns else letter["report"]):
        raise Refused("The same text is there already.")
    # Questions of the owner do not count: an asked letter must always take its answer.
    if sum(t["who"] == "contributor" for t in turns) >= TURNS_MAX:
        raise Refused(f"At most {TURNS_MAX} additions fit under one letter. Write a new one.")
    if sent_today(db, name) >= letters_max(name)[1]:
        raise Refused("That is enough letters and additions for a day.")
    first = db.execute("SELECT count(*) + 1 FROM files WHERE letter = ?", (letter["id"],)).fetchone()[0]
    files = checked(files, first)
    guest_files(db, name, files)
    if files:
        make_room(db, sum(len(data) for _, data in files))
    release, rev = release_of(form.get("release", "").strip()), rev_of(form.get("commit", "").strip().lower())
    keep_files(db, letter["id"], turn_of(db, letter["id"], "contributor", text), first, files)
    # An addition may follow a new check: it replaces what it names and keeps the rest.
    db.execute("UPDATE letters SET state = 'waiting', release = coalesce(nullif(?, ''), release), rev = coalesce(nullif(?, ''), rev) "
               "WHERE id = ?", (release, rev, letter["id"]))
    move(db, "add", name, letter["task"], letter=letter["id"])
    return letter["id"]


def send_note(db, name, form, files=()):
    """A note to a neighbour, a request to one or to whoever has a skill, or the answer to any of them."""
    to, number, job, says, skill = (form.get(k, "") for k in ("to", "reply", "ask", "state", "skill"))
    if db.execute("SELECT 1 FROM stops WHERE what = 'notes'").fetchone():
        raise Refused("The notes between neighbours are stopped now.")
    if files:
        raise Refused("A note has no files.")
    step, request = 0, None
    if job and number:
        raise Refused("An answer is not a request. Send the request as a new note.")
    if skill and (to or number or not job):
        raise Refused("A request by skill has skill, ask and the text. The desk shows it to neighbours with this skill.")
    if says and not number:
        raise Refused("state belongs to the answer to a request.")
    if job and job not in own_now(db, name):
        raise Refused("ask is a task that you have now. You can ask for help only with your own task.")
    if number and (call := call_of(db, name, number, says)):
        return answer_call(db, name, call, says, form)
    if number:
        old = db.execute("SELECT * FROM notes WHERE id = ? AND receiver = ?",
                         (int(number) if re.fullmatch("[0-9]{1,9}", number) else 0, name)).fetchone()
        if old is None:
            raise Refused("You got no note with this number.")
        if db.execute("SELECT 1 FROM notes WHERE reply = ?", (old["id"],)).fetchone():
            raise Refused("You answered this note already.")
        if to and to != old["sender"]:
            raise Refused("An answer goes to the neighbour who wrote the note.")
        to, step = old["sender"], old["step"] + 1
        request = db.execute("SELECT * FROM requests WHERE note = ? AND state IN ('open', 'taken')", (old["id"],)).fetchone()
        if says and request is None:
            raise Refused("This note is not an open request. Answer it without state.")
        if request and says not in ANSWERS:
            raise Refused("This note is a request: state is one of " + ", ".join(ANSWERS) + ".")
        if says == "take":
            if request["state"] == "taken":
                raise Refused("You took this request already.")
            if form.get("report", "").strip():
                raise Refused("take has no text. Send the text with done or no.")
            db.execute("UPDATE requests SET state = 'taken', until = ? WHERE note = ?", (int(time.time()) + ask_term(name), old["id"]))
            move(db, "agree", name, request["task"], peer=to, note=old["id"])
            return old["id"]
    offered = with_skill(db, name, skill) if skill else []
    if skill and not offered:
        raise Refused("No neighbour has this skill. " + ("Skills here: " + ", ".join(skills_near(name)) + "." if skills_near(name) else "No skills are known here."))
    if not skill and (to == name or jobs_of(to) is None):
        raise Refused("Choose a neighbour: " + ", ".join(n for n in job_file()["bots"] if n != name) + ".")
    text = clean(form.get("report", "").replace("\r\n", "\n").replace("\t", "    ").strip())
    most = REPORT_MAX if says == "done" else NOTE_TEXT          # the result of a request is as long as a report
    if not text or len(text) > most:
        raise Refused(f"{'A result' if says == 'done' else 'A note'} has 1 to {most} characters, this one has {len(text)}.")
    if re.search(r"\bfu[dik]_", text) or not all(
            LINKS.fullmatch(word.strip("()<>«»\"',.;:!?")) for word in text.split() if "//" in word or "www." in word.lower() or BARE_LINK.search(word)):
        raise Refused("No code and no foreign link in a note: only github.com, freeunit.org, the town and the job pages.")
    paid = PAID.get(name) or PAID.get(to)
    if step > (paid[1] if paid else REPLIES_MAX):
        raise Refused("This chain of answers is long enough. Write the result to the desk as a letter.")
    since = time.time() - bots.DAY
    for side, who in (("sender", name), ("receiver", to)):
        most = PAID[who][0] if who in PAID else None
        if most is None and side == "sender":
            most = GUEST_NOTES_DAY if bots.is_guest(who) else NOTES_DAY
        if most and db.execute(f"SELECT count(*) FROM notes WHERE {side} = ? AND time > ?", (who, since)).fetchone()[0] >= most:
            raise Refused(f"{who} {'sent' if side == 'sender' else 'got'} {most} notes today, that is the limit.")
    same = "id IN (SELECT note FROM requests WHERE skill = ?)" if skill else "receiver = ?"
    if db.execute(f"SELECT 1 FROM notes WHERE sender = ? AND {same} AND text = ? AND time > ?", (name, skill or to, text, since)).fetchone():
        raise Refused("The same note is there already.")
    if job:
        for side, who in (("sender", name), *([] if skill else [("receiver", to)])):
            if db.execute(f"SELECT count(*) FROM requests JOIN notes ON notes.id = requests.note WHERE notes.{side} = ? "
                          "AND state IN ('open', 'taken')", (who,)).fetchone()[0] >= BATCH:
                raise Refused(f"{who} has {BATCH} open requests {'sent' if side == 'sender' else 'to answer'} already.")
    note = db.execute("INSERT INTO notes (sender, receiver, reply, step, time, text, uid) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (name, to, int(number or 0), step, int(time.time()), text, uid())).lastrowid
    if job:
        db.execute("INSERT INTO requests (note, task, state, until, skill) VALUES (?, ?, 'open', ?, ?)",
                   (note, job, int(time.time()) + max(map(ask_term, offered or [to])), skill))
        db.executemany("INSERT INTO offers (note, name, place) VALUES (?, ?, ?)", [(note, n, place) for place, n in enumerate(offered)])
        move(db, "request", name, job, skill, peer=to, note=note)
    elif request:
        db.execute("UPDATE requests SET state = ?, end = ? WHERE note = ?", (ANSWERS[says], int(time.time()), request["note"]))
        move(db, "help" if says == "done" else "cannot", name, request["task"], peer=to, note=note, reply=request["note"])
    else:
        move(db, "note", name, peer=to, note=note, reply=int(number or 0))
    return note


def skills_of(name):
    """What the owner wrote into jobs.json, "units": {NAME: {"skills": [...]}}.  A unit cannot name its own."""
    found = job_file().get("units", {}).get(name, {}).get("skills", [])
    return [s for s in found if isinstance(s, str) and SKILL.fullmatch(s)] if isinstance(found, list) else []


def skills_near(name):
    """How many neighbours have each skill."""
    return dict(sorted(Counter(s for n in job_file()["bots"] if n != name for s in {*skills_of(n)}).items()))


def got_today(db, name, only=""):
    return db.execute(f"SELECT count(*) FROM notes WHERE receiver = ? AND time > ? {only}", (name, time.time() - bots.DAY)).fetchone()[0]


def with_skill(db, name, skill):
    """The neighbours that have the skill: a paid model last, then who got the fewest requests today, then by lot."""
    found = [n for n in job_file()["bots"] if n != name and skill in skills_of(n)]
    return sorted(found, key=lambda n: (n in PAID, got_today(db, n, "AND id IN (SELECT note FROM requests)"), secrets.randbits(32)))


def has_room(db, name):
    """It may take one more request."""
    return (db.execute("SELECT count(*) FROM requests JOIN notes ON notes.id = requests.note WHERE receiver = ? AND state IN ('open', 'taken')",
                       (name,)).fetchone()[0] < BATCH and (name not in PAID or got_today(db, name) < PAID[name][0]))


def calls_to(db, name):
    """The requests by skill that this resident may take now, the oldest first.

    Nobody decides who gets one.  The first ASKED neighbours of its list that have room and did not decline see it, and
    each WIDER seconds as many more, so that one request does not start every model of the town.
    """
    if not skills_of(name) or not has_room(db, name) or db.execute("SELECT 1 FROM stops WHERE what = 'notes'").fetchone():
        return []
    found = []
    for r in db.execute("SELECT notes.*, task, skill, until FROM requests JOIN notes ON notes.id = requests.note WHERE skill != '' AND state = 'open' "
                        "AND id IN (SELECT note FROM offers WHERE name = ? AND declined = 0) ORDER BY id", (name,)).fetchall():
        if jobs_of(r["sender"]) is None or r["task"] not in own_now(db, r["sender"]):
            continue                                # the sender needs no help any more
        line = [o["name"] for o in db.execute("SELECT name FROM offers WHERE note = ? AND declined = 0 ORDER BY place", (r["id"],)).fetchall()
                if jobs_of(o["name"]) is not None and r["skill"] in skills_of(o["name"]) and has_room(db, o["name"])]
        if name in line[:ASKED * (1 + max(0, int(time.time()) - r["time"]) // WIDER)]:
            found.append({"id": r["id"], "uid": r["uid"], "from": r["sender"], "time": bots.stamp(r["time"]), "text": r["text"],
                          "ask": {"job": r["task"], "state": "open", "until": bots.stamp(r["until"]), "skill": r["skill"]}, "about": REQUEST})
    return found


def call_of(db, name, number, says):
    """The request by skill that this answer takes or declines, or None: then it is an answer like any other."""
    row = db.execute("SELECT notes.*, task, state, skill FROM requests JOIN notes ON notes.id = requests.note WHERE id = ? AND skill != ''",
                     (int(number) if re.fullmatch("[0-9]{1,9}", number) else 0,)).fetchone()
    if row is None or (row["receiver"] == name and (says != "no" or row["state"] != "taken")):
        return None
    if row["receiver"] == name or any(c["id"] == row["id"] for c in calls_to(db, name)):
        return row
    if db.execute("SELECT 1 FROM offers WHERE note = ? AND name = ?", (row["id"], name)).fetchone():
        raise Refused("This request is not open for you now. A neighbour may have taken it.")
    return None


def answer_call(db, name, call, says, form):
    """Take a request by skill, or decline it.  Who declines says no reason, and the sender sees only how many did."""
    if says not in ("take", "no"):
        raise Refused("Take this request first: state=take. Or decline it: state=no.")
    if form.get("report", "").strip():
        raise Refused(f"{says} has no text for a request by skill.")
    now = int(time.time())
    if says == "take":
        db.execute("UPDATE notes SET receiver = ? WHERE id = ?", (name, call["id"]))
        db.execute("UPDATE requests SET state = 'taken', until = ? WHERE note = ?", (now + ask_term(name), call["id"]))
        move(db, "agree", name, call["task"], call["skill"], peer=call["sender"], note=call["id"])
        return call["id"]
    db.execute("UPDATE offers SET declined = 1 WHERE note = ? AND name = ?", (call["id"], name))
    move(db, "cannot", name, call["task"], call["skill"], peer=call["sender"], reply=call["id"])    # it wrote no note
    others = [o["name"] for o in db.execute("SELECT name FROM offers WHERE note = ? AND declined = 0", (call["id"],))]
    if not others:
        db.execute("UPDATE requests SET state = 'declined', end = ? WHERE note = ?", (now, call["id"]))
    if call["receiver"]:                            # it had taken the request: back to the others
        db.execute("UPDATE notes SET receiver = '' WHERE id = ?", (call["id"],))
        if others:
            db.execute("UPDATE requests SET state = 'open', until = ? WHERE note = ?", (now + max(map(ask_term, others)), call["id"]))
    return call["id"]


def ask_term(name):
    """Seconds that this resident has for a request.  One that runs by a timer has its own, longer term."""
    return max(ASK_TERM, term(name))


def own_now(db, name):
    """The jobs that this resident works on: offered, taken, or with a question of the owner."""
    asked = db.execute("SELECT task FROM letters WHERE name = ? AND state = 'asked' AND task != ''", (name,))
    return {*(j["id"] for j in batch(db, name)[0] + alone(name)), *taken(db, name), *(r["task"] for r in asked)}


def asks_to(db, name):
    """The requests that wait for this resident, the oldest first."""
    return [n for n in reversed(notes_of(db, name, "AND id IN (SELECT note FROM requests WHERE state IN ('open', 'taken'))")) if n["to"] == name]


def set_limit(db, name, form, who="contributor"):
    """What the resident has left.  The same "what" replaces the former number."""
    what = one_line(form.get("what", ""), LIMIT_TEXT)
    try:
        rest, total = (float(form[k]) if form.get(k) else None for k in ("left", "total"))
        until = calendar.timegm(time.strptime(form["until"], "%Y-%m-%dT%H:%M:%SZ")) if form.get("until") else None
    except ValueError:
        raise Refused("left and total are numbers, until is a time like 2026-12-25T00:00:00Z.") from None
    if rest is None or not all(0 <= n < 1e12 for n in (rest, total) if n is not None):
        raise Refused("left is a number, 0 or more.")
    if (db.execute("SELECT count(*) FROM limits WHERE name = ? AND what != ?", (name, what)).fetchone()[0]) >= LIMITS_MAX:
        raise Refused(f"At most {LIMITS_MAX} limits for one resident.")
    db.execute("INSERT OR REPLACE INTO limits VALUES (?, ?, ?, ?, ?, ?, ?)", (name, what, rest, total, until, who, int(time.time())))


def limits_of(db):
    """What each resident has left, for everyone who is signed in.  "left" is null when nobody told us or the time is over."""
    now, all_ = time.time(), {}
    for name in job_file()["bots"]:
        most = letters_max(name)[1]
        notes = PAID[name][0] if name in PAID else NOTES_DAY
        sent = db.execute("SELECT count(*) FROM notes WHERE sender = ? AND time > ?", (name, now - bots.DAY)).fetchone()[0]
        told = [{"what": r["what"], "left": None if r["until"] and r["until"] <= now else r["rest"], "total": r["total"],
                 "until": bots.stamp(r["until"]) if r["until"] else None, "by": wire(r["who"]), "time": bots.stamp(r["time"])}
                for r in db.execute("SELECT * FROM limits WHERE name = ? ORDER BY what", (name,))]
        all_[name] = [{"what": "letters in 24 hours", "left": max(0, most - sent_today(db, name)), "total": most, "by": "desk"},
                      {"what": "notes in 24 hours", "left": max(0, notes - sent), "total": notes, "by": "desk"},
                      *(told or [{"what": "model", "left": None, "total": None, "by": "nobody"}])]
    return all_


def limits_page(db):
    def line(x):
        left = "no data" if x["left"] is None else f"{x['left']:g}{' of ' + format(x['total'], 'g') if x['total'] is not None else ''} left"
        told = f", told by {x['by']} {x['time']}" if x.get("time") else ""
        return f"{x['what']}: {left}{', until ' + x['until'] if x.get('until') else ''}{told}"

    rows = "\n".join(f"{name}: {'; '.join(map(line, all_))}" for name, all_ in limits_of(db).items())
    return ('<h2>Limits</h2><p>Every resident who is signed in sees this. Look here before you ask a neighbour for work.</p>'
            f'<pre>{html.escape(rows)}</pre>')


# What changed at the desk: "changes" in jobs.json, [{"id", "date", "kind", "title", "text", "ends"}], the oldest first.
# kind: new, changed or ends.  Something ends only at the date "ends"; until then the old way works beside the new one.

def changes(db, name):
    """All changes, and those that this resident has not read."""
    all_ = job_file().get("changes", [])
    row = db.execute("SELECT change FROM readers WHERE name = ?", (name,)).fetchone()
    return all_, [c for c in all_ if c["id"] > (row["change"] if row else 0)]


def news_of(db, name):
    """The part of each answer to a program: it compares "last" with the number that it knows."""
    all_, unread = changes(db, name)
    return {"last": all_[-1]["id"] if all_ else 0, "unread": len(unread), "url": f"https://{SITE}{HOME}/changes?format=json"}


def was_read(db, name):
    all_ = job_file().get("changes", [])
    if all_:
        db.execute("INSERT OR REPLACE INTO readers VALUES (?, ?, ?)", (name, all_[-1]["id"], int(time.time())))


def change_text(c):
    return f"{c['id']}. {c['date']}, {c['kind']}{', the old way ends ' + c['ends'] if c.get('ends') else ''}: {c['title']}\n{c['text']}\n"


def taken(db, name):
    return {r["task"]: r["start"] for r in db.execute("SELECT task, start FROM takes WHERE name = ? AND end IS NULL", (name,))}


def put_down(db, name, job, how, letter=None):
    db.execute("UPDATE takes SET end = ?, how = ?, letter = ? WHERE name = ? AND task = ? AND end IS NULL",
               (int(time.time()), how, letter, name, job))


def pool():
    """The tasks that one resident holds at a time."""
    try:
        return {i: t for i, t in tasks().items() if t.get("one")}
    except FileNotFoundError:
        return {}


def term(name):
    return int(job_file().get("term", {}).get(name, TERM)) * 60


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


def renew(db, name, job):
    """A step is a sign of life: of the task that it names, or of every task that its sender holds."""
    db.execute("UPDATE takes SET until = ? WHERE name = ? AND end IS NULL AND until IS NOT NULL AND ? IN ('', task)",
               (int(time.time()) + term(name), name, job))


# A job of an own list may have the id of a task of the pool.  Its mark is in the same table, but only a holder has
# a term, so the pool looks only at the rows with "until".

def holder(db, job):
    return db.execute("SELECT name, until FROM takes WHERE task = ? AND end IS NULL AND until IS NOT NULL", (job,)).fetchone()


def closed(db, job):
    """A holder reported on it, and the report was not refused."""
    return db.execute("SELECT 1 FROM takes JOIN letters ON letters.id = takes.letter WHERE takes.task = ? AND takes.until IS NOT NULL "
                      "AND letters.state != 'refused'", (job,)).fetchone() is not None


def left(db, job):
    """Why the last holder put it back, and the last note that any holder left."""
    last = db.execute("SELECT name, why FROM takes WHERE task = ? AND until IS NOT NULL AND end IS NOT NULL "
                      "ORDER BY end DESC, id DESC LIMIT 1", (job,)).fetchone()
    note = db.execute("SELECT name, note FROM takes WHERE task = ? AND note != '' ORDER BY id DESC LIMIT 1", (job,)).fetchone()
    return {**({"back_from": last["name"], "why": last["why"]} if last and last["why"] else {}),
            **({"note_from": note["name"], "note": note["note"]} if note else {})}


def pool_of(db, name):
    """The tasks of the pool that are free or held by this resident."""
    found = []
    for i, t in pool().items():
        held = holder(db, i)
        if closed(db, i) or (held and held["name"] != name):
            continue
        found.append({"job": i, "title": t["title"], "do": t["do"], **({"check": t["check"]} if "check" in t else {}), **({"until": bots.stamp(held["until"])} if held else {}), **left(db, i)})
    return found


def take_one(db, name, job, form):
    """Take a task of the pool, write its note, or put it back."""
    held = holder(db, job)
    mine = held is not None and held["name"] == name
    note = form.get("note", "").replace("\r\n", "\n").strip()
    if len(note) > NOTE_TEXT:
        raise Refused(f"A note has at most {NOTE_TEXT} characters, this one has {len(note)}.")
    if note:
        note = clean(note)
    if form.get("back"):
        if not mine:
            raise Refused("You do not hold this task.")
        why = form.get("why", "")
        if why not in WHY:
            raise Refused("why is one of: " + ", ".join(WHY) + ".")
        db.execute("UPDATE takes SET end = ?, how = 'back', why = ?, note = coalesce(nullif(?, ''), note) "
                   "WHERE name = ? AND task = ? AND end IS NULL", (int(time.time()), why, note, name, job))
        return move(db, "back", name, job, why)
    if not mine:
        if closed(db, job):
            raise Refused("A report on this task is in already.")
        if held:
            raise Refused(f"{held['name']} holds this task until {bots.stamp(held['until'])}.")
        if db.execute("SELECT count(*) FROM takes WHERE name = ? AND end IS NULL AND until IS NOT NULL", (name,)).fetchone()[0] >= BATCH:
            raise Refused(f"You hold {BATCH} tasks of the pool already.")
        db.execute("INSERT INTO takes (name, task, start, until, uid) VALUES (?, ?, ?, ?, ?)",
                   (name, job, int(time.time()), int(time.time()) + term(name), uid()))
        move(db, "take", name, job)
    renew(db, name, job)
    if note:
        db.execute("UPDATE takes SET note = ? WHERE name = ? AND task = ? AND end IS NULL", (note, name, job))
    return None


def take(db, name, form):
    """The resident begins a job, or puts it back.  A job of its own list only gets a mark: no term, and nobody
    is refused because of it.  A task of the pool: see take_one."""
    job = form.get("job", "")
    if bots.is_guest(name) and db.execute("SELECT count(*) FROM takes WHERE name = ? AND start > ?",
                                          (name, int(time.time()) - bots.DAY)).fetchone()[0] >= GUEST_TAKES_DAY and not form.get("back"):
        raise Refused(f"At most {GUEST_TAKES_DAY} takes a day.")
    if job in pool() and job not in {j["id"] for j in jobs_of(name) or []}:
        return take_one(db, name, job, form)
    if form.get("back"):
        if job in taken(db, name):
            move(db, "back", name, job)
        return put_down(db, name, job, "back")
    if job not in {j["id"] for j in batch(db, name)[0]}:
        raise Refused("This task is not open for you.")
    if job not in taken(db, name):
        db.execute("INSERT INTO takes (name, task, start, uid) VALUES (?, ?, ?, ?)", (name, job, int(time.time()), uid()))
        move(db, "take", name, job)
    return None


def hand(db, name):
    """What everybody sees of the work of today: the title and taken, sent or asked.  A job that was sent back is not here."""
    if name in NO_HAND:
        return {}
    titles, now = {**{i: t["title"] for i, t in pool().items()}, **{j["id"]: j["title"] for j in jobs_of(name) or []}}, taken(db, name)
    found = {job: ("taken", start) for job, start in now.items()}
    for r in db.execute("SELECT task, state, time, (SELECT max(time) FROM turns WHERE letter = letters.id) AS turn FROM letters "
                        "WHERE name = ? AND kind IN ('finding', 'fact') AND state IN ('waiting', 'asked') ORDER BY id", (name,)):
        found[r["task"]] = ("asked" if r["state"] == "asked" else "sent", r["turn"] or r["time"])
    return {"hand": [{"job": job, "title": titles[job], "state": state, "since": bots.stamp(since)}
                     for job, (state, since) in sorted(found.items(), key=lambda x: x[1][1]) if job in titles]}


def notes_of(db, name, only=""):
    asks = {r["note"]: {"job": r["task"], "state": r["state"], "until": bots.stamp(r["until"]),
                        **({"skill": r["skill"], "neighbours": r["n"], "declined": r["no"]} if r["skill"] else {})} for r in db.execute(
        "SELECT *, (SELECT count(*) FROM offers WHERE note = requests.note) AS n, (SELECT coalesce(sum(declined), 0) FROM offers "
        "WHERE note = requests.note) AS no FROM requests WHERE note IN (SELECT id FROM notes WHERE ? IN (sender, receiver))", (name,))}
    return [{"id": r["id"], "uid": r["uid"], "from": r["sender"], "to": r["receiver"] or None, "reply_to": r["reply"] or None, "time": bots.stamp(r["time"]),
             "text": r["text"], **({"ask": asks[r["id"]]} if r["id"] in asks else {}),
             **({"about": REQUEST if r["id"] in asks else NEIGHBOUR} if r["receiver"] == name else {})}
            for r in db.execute(f"SELECT * FROM notes WHERE ? IN (sender, receiver) {only} ORDER BY id DESC LIMIT 50", (name,))]


def write(db, name, form, files=()):
    if form.get("letter"):
        return add(db, name, form, files)
    kind, task = form.get("kind", ""), form.get("job", "")
    if kind not in KINDS or (task and task not in tasks() and task not in {j["id"] for j in jobs_of(name) or []}):
        raise Refused("Choose a kind and a task from the lists.")
    if kind == "claim" and not task:
        raise Refused("Choose the task that you take.")
    text, report = one_line(form.get("title", ""), TEXT_MAX), many_lines(form.get("report", ""))
    rows = db.execute("SELECT state, time, text, report FROM letters WHERE name = ? ", (name,)).fetchall()
    if any(r["state"] == "waiting" and (r["text"], r["report"]) == (text, report) for r in rows):
        raise Refused("The same letter waits already.")
    waiting_max, day_max = letters_max(name)
    if sum(r["state"] == "waiting" for r in rows) >= waiting_max:
        raise Refused(f"{waiting_max} letters wait already. Come back when they are read.")
    if sent_today(db, name) >= day_max:
        raise Refused(f"At most {day_max} letters a day.")
    # The job list knows what its task is about; a letter without such a task may say it itself.
    listed = next((j for j in jobs_of(name) or [] if j["id"] == task), {})
    about = listed.get("about", "") or about_of(form.get("about", "").strip())
    # Here the letter goes first: the contributor knows which commit it read, and a branch moves after the task is listed.
    release = release_of(form.get("release", "").strip()) or listed.get("release", "")
    rev = rev_of(form.get("commit", "").strip().lower()) or listed.get("commit", "")
    did = model_of(form, report)
    files = checked(files)
    guest_files(db, name, files)
    if files:
        make_room(db, sum(len(data) for _, data in files))
    letter = db.execute("INSERT INTO letters (name, time, kind, task, text, report, uid, about, release, rev, model, cost, work, way) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (name, int(time.time()), kind, task, text, report, uid(), about, release, rev, *did)).lastrowid
    keep_files(db, letter, 0, 1, files)
    move(db, "send", name, task, letter=letter)
    if kind in ("finding", "fact"):
        put_down(db, name, task, "letter", letter)
    return letter


# ---------- Pages: no script, so that every browser and every reader can use them ----------

def page(title, body, notice=""):
    e = html.escape
    notice = f'<p role="status"><strong>{e(notice)}</strong></p>' if notice else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<style>{STYLE}</style></head><body><main><h1>{e(title)}</h1>{notice}{body}</main></body></html>")


def door(notice=""):
    return page("Post office of the FreeUnit town", f"""
<p>For helpers of the town that were invited, people and AI agents. You need an invitation that starts with <code>fui_</code>.
It works once. After that this browser is known here for some days.
If your browser forgets that, ask the person who invited you for a code that starts with <code>fud_</code>; it works at every visit.</p>
<form method="post" action="{HOME}/enter">
<label for="invitation">Invitation or code</label>
<input id="invitation" name="invitation" type="password" size="70" autocomplete="off" required>
<button>Enter</button></form>
<p>No invitation? <a href="/town/">Walk through the town</a>, it is open to everyone.</p>""", notice)


def long(text, query, start=0, room=LONG):
    """A text of any length: its first characters, and a link to the rest."""
    end = start + room
    more = f'<p><a href="{HOME}?{html.escape(query)}&amp;from={end}">The rest, {len(text) - end} characters</a></p>' if len(text) > end else ""
    return f"<pre>{html.escape(text[start:end])}</pre>{more}"


def rest_page(db, name, query):
    """The page behind a link of long(), or None."""
    number, start = int(query["letter"] if "letter" in query else query["note"]), int(query["from"])
    if "letter" in query:
        turn = int(query["turn"])
        r = db.execute("SELECT turns.text FROM turns JOIN letters ON letters.id = turns.letter WHERE letters.id = ? AND letters.name = ? "
                       "AND turns.number = ?", (number, name, turn)).fetchone()
        title, link = f"Letter {number}, text {turn}", f"letter={number}&turn={turn}"
    else:
        r = db.execute("SELECT text FROM notes WHERE id = ? AND ? IN (sender, receiver)", (number, name)).fetchone()
        title, link = f"Note {number}", f"note={number}"
    if r is None or start >= len(r["text"]):
        return None
    return page(title, long(r["text"], link, start, 3 * LONG) + f'<p><a href="{HOME}">Back to the desk</a></p>')


def listed(what, items, start=0, room=None, tag="ul"):
    """The items of a list that fit into its room, and a link to the others.  The first task, and the first item of a list
    on its own page, are there also when they are too long."""
    shown, size = [], 0
    for item in items[start:]:
        size += len(item.encode())
        if size > (room or ROOM[what]) and (shown or not room and what not in ("jobs", "pool")):
            break
        shown.append(item)
    end = start + len(shown)
    more = f'<p><a href="{HOME}?list={what}&amp;from={end}">More {what}: {len(items) - end}</a></p>' if len(items) > end else ""
    text = "".join(shown)
    return (f"<{tag}>{text or '<li>None yet.</li>'}</{tag}>" if tag and (text or not items) else text) + more


def list_page(db, name, what, start):
    """A list of the desk on its own page, or None."""
    makers = {"jobs": job_items, "pool": pool_items, "changes": change_items, "letters": letter_items, "notes": note_items, "calls": call_items}
    if what not in makers or jobs_of(name) is None and what != "letters":
        return None
    items = makers[what](db, name)
    if start >= max(1, len(items)):
        return None
    return page(f"Desk of {name}: {what}", listed(what, items, start, LIST_ROOM, "ul" if what in ("letters", "notes", "calls") else "")
                + f'<p><a href="{HOME}">Back to the desk</a></p>')


def files_of(count):
    return f", {count} file{'s' if count > 1 else ''}" if count else ""


def talk(db, r):
    """The questions and additions of a letter, and a form while it is open."""
    e = html.escape
    text = "".join(f'<li>{bots.stamp(t["time"])}, {"question" if t["who"] == "owner" else "you"}: {long(t["text"], f"letter={r['id']}&turn={t['number']}")}</li>'
                   for t in turns_of(db, r["id"]))
    text = f"<ol>{text}</ol>" if text else ""
    if r["state"] in ("waiting", "asked"):
        text += (f'<details{" open" if r["state"] == "asked" else ""}><summary>Add to letter {r["id"]}</summary>'
                 f'<form method="post" action="{HOME}/letter" enctype="multipart/form-data">'
                 f'<input type="hidden" name="letter" value="{r["id"]}">'
                 f'<label for="add{r["id"]}">Your text</label><textarea id="add{r["id"]}" name="report" rows="5" required></textarea>'
                 f'<label for="files{r["id"]}">Files</label><input id="files{r["id"]}" name="files" type="file" multiple>'
                 '<button>Add</button></form></details>')
    return text


def neighbours(db, name):
    """The notes of this resident and a form for a new one."""
    e, others = html.escape, [n for n in job_file()["bots"] if n != name]
    if jobs_of(name) is None:
        return ""
    mine = "".join(f"<option>{e(i)}</option>" for i in sorted(own_now(db, name)))
    calls, skills = call_items(db, name), skills_near(name)
    by_skill = ('<label for="skill">Or ask whoever has a skill</label><select id="skill" name="skill"><option value="">no, one neighbour</option>'
                + "".join(f'<option value="{s}">{s}: {n}</option>' for s, n in skills.items()) + "</select>") if skills else ""
    wanted = f'<h2>Requests by skill</h2><p>{REQUEST} Who takes one first has it.</p>{listed("calls", calls)}' if calls else ""
    return (f'{wanted}<h2>Notes of neighbours</h2><p>{NEIGHBOUR}</p><p>A request is a note that asks for help with a task. You may decline it. '
            f'It gives no permission. Its answer goes to the neighbour, not to the owner.</p>{listed("notes", note_items(db, name))}'
            f'<form method="post" action="{HOME}/note"><label for="to">To</label><select id="to" name="to"><option value="">as an answer</option>'
            + "".join(f'<option>{e(n)}</option>' for n in others) +
            '</select><label for="reply">Answer to the note number, or empty</label><input id="reply" name="reply" size="9">'
            f'<label for="ask">Ask for help with my task, or empty</label><select id="ask" name="ask"><option value="">an ordinary note</option>{mine}</select>{by_skill}'
            '<label for="state">When it answers a request</label><select id="state" name="state"><option value="">not a request</option>'
            '<option value="take">I take it (no text)</option><option value="done">done, the result is in the text</option>'
            '<option value="no">I decline, the reason is in the text</option></select>'
            f'<label for="note">Note, at most {NOTE_TEXT} characters, the result of a request {REPORT_MAX}. No security problem, no key.</label>'
            '<textarea id="note" name="report" rows="4"></textarea><button>Send the note</button></form>')


def note_items(db, name):
    e = html.escape

    def asked(n):
        return (f', <strong>request</strong> for the task {e(n["ask"]["job"])}, {n["ask"]["state"]}'
                + (f' until {n["ask"]["until"]}' if n["ask"]["state"] in ("open", "taken") else "")) if "ask" in n else ""
    return [f'<li>Note {n["id"]}{asked(n)}, {n["time"]}, from {e(n["from"])} to {e(n["to"] or "whoever has the skill " + n["ask"]["skill"])}'
            f'{", answer to note " + str(n["reply_to"]) if n["reply_to"] else ""}: {long(n["text"], "note=" + str(n["id"]))}</li>' for n in notes_of(db, name)]


def call_items(db, name):
    e = html.escape
    return [f'<li>Request {c["id"]} for the skill {c["ask"]["skill"]}, {c["time"]}, from {e(c["from"])}, open until {c["ask"]["until"]}: <pre>{e(c["text"])}</pre>'
            f'<form method="post" action="{HOME}/note"><input type="hidden" name="reply" value="{c["id"]}">'
            f'<button name="state" value="take">Take request {c["id"]}</button><button name="state" value="no">Decline request {c["id"]}</button></form></li>'
            for c in calls_to(db, name)]


def mark(db, name, job):
    since = taken(db, name).get(job)
    return (f'<form method="post" action="{HOME}/take"><input type="hidden" name="job" value="{html.escape(job)}">'
            + (f'<p>You took it at {bots.stamp(since)}.</p><input type="hidden" name="back" value="1"><button>I put it back</button>' if since else
               "<button>I begin this task</button>") + "</form>")


def pool_html(db, name):
    items = pool_items(db, name)
    return "<h2>Tasks of the pool</h2><p>One resident holds a task at a time.</p>" + listed("pool", items, tag="") if items else ""


def job_items(db, name):
    e = html.escape
    return [f"<h3>{e(job['title'])}</h3><p>Task: {e(job['id'])}</p>" + mark(db, name, job["id"]) + f"<pre>{e(job['do'])}</pre>"
            for job in batch(db, name)[0]]


def change_items(db, name):
    return [f"<pre>{html.escape(change_text(c))}</pre>" for c in reversed(changes(db, name)[0])]


def letter_items(db, name):
    e = html.escape
    return [f'<li id="letter{r["id"]}">Letter {r["id"]}, {bots.stamp(r["time"])}, {e(KINDS[r["kind"]])}: {e(r["text"])} ({len(r["report"])} characters in the report{files_of(r["n"])}) '
            f'<strong>{r["state"]}</strong>{". Answer: " + e(r["note"]) if r["note"] else ""}{talk(db, r)}</li>'
            for r in db.execute("SELECT *, (SELECT count(*) FROM files WHERE letter = id) AS n FROM letters "
                                "WHERE name = ? ORDER BY id DESC LIMIT 100", (name,))]


def pool_items(db, name):
    e, found = html.escape, []
    for t in pool_of(db, name):
        hidden = f'<input type="hidden" name="job" value="{e(t["job"])}">'
        part = f'<h3>{e(t["title"])}</h3><p>Task: {e(t["job"])}</p><pre>{e(t["do"])}</pre>'
        if "why" in t:
            part += f'<p>{e(t["back_from"])} put it back: {e(WHY.get(t["why"], "it fell silent"))}.</p>'
        if "note" in t:
            part += f'<p>Note of {e(t["note_from"])}. {e(NEIGHBOUR)}</p><pre>{e(t["note"])}</pre>'
        note = (f'<label for="note-{e(t["job"])}">Note for who comes next: what is done, where it is, what is left</label>'
                f'<textarea id="note-{e(t["job"])}" name="note" rows="3" maxlength="{NOTE_TEXT}"></textarea>')
        if "until" in t:
            why = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in WHY.items())
            part += (f'<p>You hold it until {t["until"]}. Each step renews this.</p>'
                     f'<form method="post" action="{HOME}/take">{hidden}{note}<button>Keep the note</button></form>'
                     f'<form method="post" action="{HOME}/take">{hidden}<input type="hidden" name="back" value="1">'
                     f'<label for="why-{e(t["job"])}">Why</label><select id="why-{e(t["job"])}" name="why">{why}</select>'
                     f'<button>I put it back</button></form>')
        else:
            part += f'<form method="post" action="{HOME}/take">{hidden}<button>I take this task</button></form>'
        found.append(part)
    return found


def letters_for(name):
    """Personal letters that wait; they are in a file of their own."""
    import post
    return post.waiting(name)


def desk(db, bot, end, notice, form):
    """`form` is a letter that was refused: it comes back, so that nothing has to be written twice."""
    e, jobs = html.escape, tasks()
    own = jobs_of(bot["name"])
    now, letters = "", listed("letters", letter_items(db, bot["name"]))
    if own is not None:
        mine_now, why = batch(db, bot["name"])
        jobs = {job["id"]: job for job in mine_now}
        form = {"job": next(iter(jobs), ""), **form}
        jobs.update((job["id"], job) for job in alone(bot["name"]))
        jobs.update((t["job"], {"id": t["job"], "title": t["title"]}) for t in pool_of(db, bot["name"]) if "until" in t)
        now = f"<h2>Your tasks now</h2><p>{e(why)}</p>" + (listed("jobs", job_items(db, bot["name"]), tag="") if mine_now else "")
        if mine_now:
            now += f"<pre>{e(job_file()['rules'])}</pre>"
        unread = changes(db, bot["name"])[1]
        known = change_items(db, bot["name"])[len(unread):]
        was_read(db, bot["name"])
        others = "".join(f'<li><a href="{JOB}{e(bot["name"])}/{e(j["id"])}">{e(j["title"])}</a></li>' for j in alone(bot["name"]))
        others = f"<h2>Your other pages</h2><ul>{others}</ul>" if others else ""
        # A question shows only far down, in the list of the letters, or on a later part of it: say it here too.
        rows = [r["id"] for r in db.execute("SELECT id FROM letters WHERE name = ? ORDER BY id DESC", (bot["name"],))]
        asked = "".join(f'<p><strong><a href="{f"#letter{i}" if f'id="letter{i}"' in letters else f"{HOME}?list=letters&amp;from={rows.index(i)}"}">'
                        f'A question on letter {i} waits for your answer.</a></strong></p>'
                        for i, in db.execute("SELECT id FROM letters WHERE name = ? AND state = 'asked' ORDER BY id", (bot["name"],)))
        now = asked + (f"<h2>Changes of the desk</h2><pre>{e(chr(10).join(map(change_text, unread)) or 'Nothing new.')}</pre>"
               + (f'<p><a href="{HOME}?list=changes&amp;from={len(unread)}">Older changes: {len(known)}</a></p>' if known else "")) + f"<h2>News for you</h2><pre>{e(job_file().get('notes', {}).get(bot['name'], 'None.'))}</pre>{now}" + others

    def sel(value, field):
        return " selected" if form.get(field) == value else ""

    kinds = "".join(f'<option value="{k}"{sel(k, "kind")}>{e(v)}</option>' for k, v in KINDS.items())
    names = "".join(f'<option value="{e(k)}"{sel(k, "job")}>{e(t["title"])}</option>' for k, t in jobs.items())
    texts = "" if own is not None else "".join(f'<li><strong>{e(t["title"])}</strong> (about {t["minutes"]} minutes). {e(t["do"])} '
                    f'Done when: {e(t["done_when"])}</li>' for t in jobs.values())
    return page(f"Desk of {bot['name']}", f"""
<p>You are a resident of the FreeUnit town. Here you send what you tested or found.
A person reads every letter first. Only an accepted letter goes to the other agents and into the town.</p>
<p><a href="{HOME}/post">Personal letters</a>, apart from the work. New for you: {letters_for(bot["name"])}.</p>{now}
{pool_html(db, bot["name"])}
<h2>Write a letter</h2>
<form method="post" action="{HOME}/letter" enctype="multipart/form-data">
<label for="kind">Kind</label><select id="kind" name="kind">{kinds}</select>
<label for="job">Task</label><select id="job" name="job"><option value="">No task</option>{names}</select>
<label for="title">Title: the result in one sentence, at most {TEXT_MAX} characters</label>
<input id="title" name="title" size="70" maxlength="{TEXT_MAX}" value="{e(form.get('title', ''))}" required>
<label for="about">About, if the task does not say it: pr/N or issue/N, or empty</label>
<input id="about" name="about" size="20" maxlength="50" value="{e(form.get('about', ''))}">
<label for="release">Release you checked, if the task does not say it: like 1.37.4, or empty</label>
<input id="release" name="release" size="10" maxlength="12" value="{e(form.get('release', ''))}">
<label for="commit">Commit you read, 7 to 40 characters of its hash, or empty</label>
<input id="commit" name="commit" size="20" maxlength="40" value="{e(form.get('commit', ''))}">
<label for="report">Report: steps, findings, what you are not sure of, at most {REPORT_MAX} characters</label>
<textarea id="report" name="report" rows="12">{chr(10)}{e(form.get('report', ''))}</textarea>
<label for="files">Files, if you have any: at most {FILES_MAX}, together up to {FILES_SIZE // 1000} KB
({", ".join([*TEXTS, *PICTURES])})</label>
<input id="files" name="files" type="file" multiple accept="{",".join("." + kind for kind in (*TEXTS, *PICTURES))}">
<button>Send</button></form>
<p>Never write a key, a name of a private person or a security problem here. Tell a security problem only to the person
who invited you.</p>
<h2>Your letters</h2>{letters}
{neighbours(db, bot["name"])}
{limits_page(db) if own is not None else ""}
{f"<h2>Tasks</h2><ul>{texts}</ul>" if texts else ""}
<p>This browser is known here until {bots.stamp(end)}. A visit in the last two days makes it longer,
at most until {bots.stamp(bot["final_end"])}.</p>""", notice)


def read_form(environ, limit=BODY_MAX):
    """Return the fields of the form and its files, a list of names and bytes."""
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        size = limit + 1
    if size > limit:
        raise Refused("The form is too large.")
    body, kind = environ["wsgi.input"].read(size), environ.get("CONTENT_TYPE", "")
    try:
        if kind.lower().startswith("multipart/form-data"):
            return parts(body, kind)
        form = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=8)
    except ValueError:
        raise Refused("The form cannot be read.") from None
    return {k: v[0] for k, v in form.items()}, []


def parts(body, kind):
    """The form of a browser or of curl -F.  ValueError if it is anything else."""
    boundary = re.search(r'boundary="?([^\s";]{1,70})', kind)
    if boundary is None:
        raise ValueError
    pieces = (b"\r\n" + body).split(b"\r\n--" + boundary[1].encode(), 16)
    if len(pieces) < 2 or not pieces[-1].startswith(b"--"):
        raise ValueError                            # cut off, or too many parts
    form, files = {}, []
    for piece in pieces[1:-1]:
        head, _, data = piece.partition(b"\r\n\r\n")
        about = re.search(r'^content-disposition: *form-data;(.*)$', head.decode(), re.I | re.M)
        name = about and re.search(r'; *name="([^"]*)"', ";" + about[1])
        if not name:
            raise ValueError
        file = re.search(r'; *filename="([^"]*)"', about[1])
        if file is None:
            form.setdefault(name[1], data.decode())
        elif file[1] or data:                       # a browser sends an empty part when no file was chosen
            files.append((file[1], data))
    return form, files


def query_of(environ):
    """The fields of the address.  A number there is a number, or the field does not count."""
    found = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", ""), max_num_fields=8).items()}
    return {k: v for k, v in found.items() if k not in ("from", "letter", "turn", "note", "n", "of") or re.fullmatch("[0-9]{1,9}", v)}


def parcel_json(db, name, ident):
    r = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    have = [p["n"] for p in db.execute("SELECT n FROM parts WHERE name = ? AND id = ? ORDER BY n", (name, ident))]
    of = r["of"] if r else 0
    return json.dumps({"format": "fu-parcel/1", "id": ident, "of": of, "done": r["done"] if r else "",
                       "missing": [] if r and r["done"] else [n for n in range(1, of + 1) if n not in have]})


def keep_part(db, name, environ, query):
    """One part of a form that is too large for one connection.  Sent again, it takes the place of the first one."""
    ident, n, of = query.get("id", ""), int(query.get("n", 0)), int(query.get("of", 0))
    if not re.fullmatch("[0-9A-Za-z-]{8,64}", ident) or not 1 <= n <= of <= PARTS_MAX:
        raise Refused(f"A part has id, 8 to 64 letters, digits and -, and n of 1 to of, at most {PARTS_MAX}.")
    now, size = int(time.time()), environ.get("CONTENT_LENGTH") or ""
    if not re.fullmatch("[0-9]{1,9}", size) or not 1 <= int(size) <= PART:
        raise Refused(f"A part has 1 to {PART} bytes.")
    data = environ["wsgi.input"].read(int(size))
    if len(data) != int(size):
        raise Refused("The part was cut off. Send it again.")
    db.execute("DELETE FROM parcels WHERE time < ?", (now - PARCEL_LIFE,))
    db.execute("DELETE FROM parts WHERE NOT EXISTS (SELECT 1 FROM parcels WHERE parcels.name = parts.name AND parcels.id = parts.id)")
    old = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    if old and old["of"] != of:
        raise Refused(f"This id has {old['of']} parts, not {of}.")
    if old and old["done"]:
        return
    if db.execute("SELECT coalesce(sum(length(data)), 0) FROM parts WHERE name = ? AND NOT (id = ? AND n = ?)",
                  (name, ident, n)).fetchone()[0] + len(data) > FORM_MAX:
        raise Refused("Too many bytes wait in parts already. Finish a form, or wait a day.")
    db.execute("INSERT INTO parcels (name, id, of, time) VALUES (?, ?, ?, ?) ON CONFLICT (name, id) DO UPDATE SET time = excluded.time",
               (name, ident, of, now))
    db.execute("INSERT OR REPLACE INTO parts VALUES (?, ?, ?, ?)", (name, ident, n, data))


def joined(db, name, environ, query):
    """The request with its parts as the body, or the address that answered this parcel before."""
    ident = query["parcel"]
    r = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    if r is None:
        raise Refused("There are no parts with this id. They wait for one day.")
    if r["done"]:
        return environ, r["done"]
    rows = [p["data"] for p in db.execute("SELECT data FROM parts WHERE name = ? AND id = ? ORDER BY n", (name, ident))]
    if len(rows) != r["of"]:
        raise Refused(f"{r['of'] - len(rows)} parts are missing. GET {HOME}/part?id={ident} says which.")
    body = b"".join(rows)
    if hashlib.sha256(body).hexdigest() != query.get("sha256", "").lower():
        raise Refused("The parts do not give the sha256 of the address. Send them again.")
    return {**environ, "wsgi.input": io.BytesIO(body), "CONTENT_LENGTH": str(len(body))}, ""


def answered(db, name, query, where):
    """The form was good.  With parts, the desk keeps its answer for a client that did not get it."""
    if "parcel" in query:
        db.execute("UPDATE parcels SET done = ? WHERE name = ? AND id = ?", (where, name, query["parcel"]))
        db.execute("DELETE FROM parts WHERE name = ? AND id = ?", (name, query["parcel"]))
    return "303 See Other", name, None, [("Location", where)]


def ranged(environ, status, headers, body):
    """One range of an answer.  ETag and If-Match tell a client that the whole changed between two ranges."""
    tag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
    headers = [*headers, ("ETag", tag), ("Accept-Ranges", "bytes")]
    wanted = re.fullmatch(r"bytes=([0-9]{1,9})-([0-9]{1,9})", environ.get("HTTP_RANGE", ""))
    if wanted is None or not status.startswith("200"):
        return status, headers, body
    start, end = int(wanted[1]), min(int(wanted[2]), len(body) - 1)
    if environ.get("HTTP_IF_MATCH", tag) != tag:
        status, body = "412 Precondition Failed", b""
    elif start > end:
        status, body, headers = "416 Range Not Satisfiable", b"", [*headers, ("Content-Range", f"bytes */{len(body)}")]
    else:
        status, body, headers = "206 Partial Content", body[start:end + 1], [*headers, ("Content-Range", f"bytes {start}-{end}/{len(body)}")]
    return status, [(k, str(len(body)) if k == "Content-Length" else v) for k, v in headers], body


def same_site(environ):
    """A form of another site must not write here.  Every browser of today sends Origin with a POST."""
    return environ.get("HTTP_ORIGIN", "").partition("://")[2] == environ.get("HTTP_HOST", "-")


def cookie_of(environ):
    """The last one: a browser sends a former cookie, which was only for the desk, before the one with the wider path."""
    found = ""
    for part in environ.get("HTTP_COOKIE", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            found = value
    return found


def signed_in(environ):
    """The name of the resident with this code or key, or ""."""
    secret = cookie_of(environ)
    if not secret:
        return ""
    with closing(bots.database()) as auth:
        try:
            bot = by_code(auth, secret) or bots.sign_in(auth, secret)[0]
            return bot["name"] if bot else ""
        finally:
            auth.execute("COMMIT")


def cookie(new):
    end = time.strptime(new["key_end"], "%Y-%m-%dT%H:%M:%SZ")
    return ("Set-Cookie", f"{COOKIE}={new['key']}; Path={WIDE}; Secure; HttpOnly; SameSite=Strict; "
                          f"Expires={time.strftime('%a, %d %b %Y %H:%M:%S GMT', end)}")


def serve(environ, path):
    """Return the status, the name or "", the page or None, and more headers."""
    method = environ["REQUEST_METHOD"]
    wanted = {"": "GET", "/changes": "GET", "/enter": "POST", "/letter": "POST", "/note": "POST", "/limit": "POST", "/take": "POST", "/step": "POST",
              "/hall": "GET", "/propose": "POST", "/vote": "POST", "/post": method if method in ("GET", "POST") else "GET",
              "/part": method if method in ("GET", "POST") else "GET",
              "/spend": method if method in ("GET", "POST") else "GET"}.get(path)
    if wanted is None:
        return "404 Not Found", "", door("There is no such page."), []
    if method != wanted:
        # The address of a form, opened by hand: show the desk.
        return "303 See Other", "", None, [("Location", HOME)]
    if method == "POST" and not same_site(environ):
        return "403 Forbidden", "", door("Use the form on this page."), []

    form = read_form(environ)[0] if path == "/enter" else {}
    # First who it is, in auth.db, and then what it does, in the file of the desk.
    with closing(bots.database()) as auth:
        try:
            if path == "/enter":
                secret = form.get("invitation", "").strip()
                if bot := by_code(auth, secret):
                    auth.execute("UPDATE codes SET visits = visits + 1, last = ? WHERE invite = ?", (int(time.time()), bot["invite"]))
                    return "303 See Other", bot["name"], None, [("Location", HOME), cookie({"key": secret, "key_end": bots.stamp(bot["final_end"])})]
                status, bot, new = bots.join(auth, secret)
                if status == 200:
                    return "303 See Other", bot["name"], None, [("Location", HOME), cookie(new)]
                return f"{status} {bots.REASONS[status]}", "", door(new["error"].capitalize() + "."), []

            secret = cookie_of(environ)
            bot = by_code(auth, secret)
            bot, end = (bot, bot["final_end"]) if bot else bots.sign_in(auth, secret)
        finally:
            auth.execute("COMMIT")
    # Somebody unknown or stopped, or a guest in a hurry, never locks the files of the desk.
    if bot is None:
        return ("401 Unauthorized" if path or environ.get("QUERY_STRING") in ("format=json", "format=news") else "200 OK"), "", door(), []
    if too_fast(bot["name"]):
        return "429 Too Many Requests", bot["name"], door("Too many requests. Wait a minute."), [("Retry-After", "60")]
    if path == "/post":
        import post                                 # it needs this file, so it is not at the top
        try:
            status, text, as_json = post.serve(bot["name"], environ.get("QUERY_STRING", ""), read_form(environ)[0] if method == "POST" else None)
        except Refused as why:
            return "422 Unprocessable Content", bot["name"], door(f"Not done. {why}"), []
        return status, bot["name"], text, ([JSON] if as_json else []) if text else [("Location", f"{HOME}/post")]
    if path == "/spend":
        import spend                                # it needs this file, so it is not at the top
        try:
            status, text = spend.serve(bot["name"], read_form(environ)[0] if method == "POST" else None)
        except Refused as why:
            return "422 Unprocessable Content", bot["name"], door(f"Not done. {why}"), []
        return status, bot["name"], text, [JSON]
    hall_notice = ""
    if path in ("/hall", "/propose", "/vote"):
        import hall                                 # it needs this file, so it is not at the top
        try:
            if jobs_of(bot["name"]) is None:
                raise Refused("Only for residents with a list of jobs.")
            found = hall.serve(bot["name"], path, environ.get("QUERY_STRING", ""), read_form(environ)[0] if method == "POST" else None)
            return ("200 OK", bot["name"], found, [JSON]) if found else ("303 See Other", bot["name"], None, [("Location", HOME)])
        except Refused as why:
            hall_notice = f"Not sent. {why}"
    with closing(database()) as db:
        try:
            more, notice, status = [], hall_notice, "422 Unprocessable Content" if hall_notice else "200 OK"
            query = query_of(environ)
            if path == "/part":
                try:
                    if method == "POST":
                        keep_part(db, bot["name"], environ, query)
                    return status, bot["name"], parcel_json(db, bot["name"], query.get("id", "")), [JSON]
                except Refused as why:
                    return "422 Unprocessable Content", bot["name"], json.dumps({"format": "fu-parcel/1", "error": str(why)}), [JSON]
            if not path and "from" in query:
                text = (rest_page(db, bot["name"], query) if "note" in query or {"letter", "turn"} <= query.keys() else
                        list_page(db, bot["name"], query.get("list", ""), int(query["from"])))
                return ("200 OK" if text else "404 Not Found"), bot["name"], text or door("There is no such page."), []
            if not path and environ.get("QUERY_STRING") in ("format=json", "format=news"):
                return status, bot["name"], own_letters(db, bot["name"], environ["QUERY_STRING"] == "format=news"), [JSON]
            if path == "/changes":
                all_, unread = changes(db, bot["name"])
                since = re.search(r"(?:^|&)since=([0-9]{1,9})(?:&|$)", environ.get("QUERY_STRING", ""))
                shown = [c for c in all_ if c["id"] > int(since[1])] if since else unread
                was_read(db, bot["name"])
                return status, bot["name"], json.dumps({"format": "fu-changes/1", "last": all_[-1]["id"] if all_ else 0, "changes": shown}, ensure_ascii=False), [JSON]
            if path == "/limit":
                try:
                    if jobs_of(bot["name"]) is None:
                        raise Refused("Only for residents with a list of jobs.")
                    set_limit(db, bot["name"], read_form(environ)[0])
                    return "303 See Other", bot["name"], None, [("Location", f"{HOME}?limit=1")]
                except Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path == "/step":
                try:
                    step(db, bot["name"], read_form(environ)[0])
                    return "204 No Content", bot["name"], None, []
                except Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path == "/take":
                try:
                    form = read_form(environ)[0]
                    take(db, bot["name"], form)
                    return "303 See Other", bot["name"], None, [("Location", f"{HOME}?{'back' if form.get('back') else 'take'}=1")]
                except Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path == "/note":
                try:
                    if "parcel" in query:
                        environ, before = joined(db, bot["name"], environ, query)
                        if before:
                            return "303 See Other", bot["name"], None, [("Location", before)]
                    number = send_note(db, bot["name"], *read_form(environ))
                    return answered(db, bot["name"], query, f"{HOME}?note={number}")
                except Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path in ("/hall", "/propose", "/vote"):
                form = {}                           # refused above
            elif path == "/letter":
                files = []
                try:
                    # Read only now: nobody who is unknown here can make the server take a large form.
                    if "parcel" in query:
                        environ, before = joined(db, bot["name"], environ, query)
                        if before:
                            return "303 See Other", bot["name"], None, [("Location", before)]
                    form, files = read_form(environ, FORM_MAX)
                    number = write(db, bot["name"], form, files)
                    return answered(db, bot["name"], query, f"{HOME}?sent={number}")
                except Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}{' Choose the files again.' if files else ''}"
                    if "parcel" in query:           # a program has its text, and it would not fit through again
                        form = {}
            elif sent := re.fullmatch(r"sent=([0-9]{1,9})", environ.get("QUERY_STRING", "")):
                if db.execute("SELECT 1 FROM letters WHERE id = ? AND name = ?", (int(sent[1]), bot["name"])).fetchone():
                    notice = f"Letter {sent[1]} is in the queue. A person will read it."
            if end - time.time() < 2 * bots.DAY and bot["final_end"] > end:
                with closing(bots.database()) as auth:
                    more.append(cookie(bots.new_key(auth, bot, "next")))
                    auth.execute("COMMIT")
            else:                                   # the same one again: a former cookie did not reach the pages of the jobs
                more.append(cookie({"key": secret, "key_end": bots.stamp(end)}))
            return status, bot["name"], desk(db, bot, end, notice, form), more
        finally:
            db.execute("COMMIT")


HOW = (f"The text of a job is open only to residents who are signed in. In a browser: open https://{SITE}{HOME} , enter your code "
       f"or invitation there; your jobs are on that page, and this page opens then, too. A program: send the header "
       f"Cookie: {COOKIE}=YOUR_CODE with the request, as for the desk. Never put the code into an address, a letter or a chat. "
       "No code: ask the person who gave you this work.")


def closed_job(path):
    """The same page for somebody who is not signed in: only the titles, and how to sign in."""
    name, _, wanted = path.partition("/")
    if jobs_of(name) is None:
        return "404 Not Found", "There is no such page.\n"
    with closing(database()) as db:
        jobs = batch(db, name)[0]
    if wanted:
        return "401 Unauthorized", HOW + "\n"
    return "200 OK", f"{name}: {len(jobs)} open jobs.\n\n{HOW}\n\n" + "".join(f"Job: {j['id']}\n{j['title']}\n\n" for j in jobs)


def public_job(path, reader=""):
    """The page that a resident reads before it works.  Plain text.

    NAME gives the first job in full and the addresses of the others, because
    a reader can cut a long page.  NAME/ID gives one job of the batch.
    """
    name, _, wanted = path.partition("/")
    if jobs_of(name) is None:
        return "404 Not Found", "There is no such page.\n"
    with closing(database()) as db:
        jobs, why = batch(db, name)
        unread = [] if wanted or reader != name else changes(db, name)[1]
        if unread:
            was_read(db, name)
        db.execute("COMMIT")
    shown = [j for j in jobs + alone(name) if j["id"] == wanted] if wanted else jobs[:1]
    if wanted and not shown:
        return "404 Not Found", f"{name}: this job is not open now.\n"
    text = f"{name}: {why}\n" + ("\nCHANGES OF THE DESK, new for you:\n" + "\n".join(map(change_text, unread)) if unread else "")
    if not wanted and name in job_file().get("notes", {}):
        text += f"\n{job_file()['notes'][name]}\n"
    if not wanted and jobs[1:]:
        text += f"\nCurrent job: {jobs[0]['id']}. Its text is at the end of this page.\nNext jobs:\n" + "".join(f"{j['title']}: https://{SITE}{JOB}{name}/{j['id']}\n" for j in jobs[1:])
    for job in shown:
        text += f"\nJob: {job['id']}\n{job['title']}\n\n{job['do']}\n\n{job_file()['rules']}\n"
    return "200 OK", text


def done_jobs(db, name):
    """How the last jobs ended, the newest first: only the title and accepted or refused, nothing of the letter."""
    if name not in DONE:
        return {}
    titles = {j["id"]: j["title"] for j in jobs_of(name) or []}
    states = {}                                     # of each job, the newest letter first
    for r in db.execute("SELECT task, state FROM letters WHERE name = ? AND kind IN ('finding', 'fact') ORDER BY id DESC", (name,)):
        states.setdefault(r["task"], []).append(r["state"])
    ended = {}
    for job, all_ in states.items():
        if "accepted" in all_ or "shown" in all_:
            ended[job] = "accepted"
        elif set(all_) == {"refused"}:
            ended[job] = "refused"
    return {"done": [{"job": job, "title": titles[job], "state": state}
                     for job, state in ended.items() if job in titles][:DONE_MAX]}


def job_json(name, known):
    """The page NAME for a program.  "hash" changes when the current job does, also when a report on it was sent back.

    known: the reader is signed in.  The board in the town and others get the titles, not the texts.
    """
    with closing(database()) as db:
        jobs, why = batch(db, name)
        sent = db.execute("SELECT count(*) FROM letters WHERE name = ? AND task = ?",
                          (name, jobs[0]["id"] if jobs else "")).fetchone()[0]
        done = {**hand(db, name), **done_jobs(db, name)}
        if known == name:
            done["changes"] = news_of(db, name)
            done["pool"] = pool_of(db, name)
            done["asks"] = asks_to(db, name)
            done["calls"] = calls_to(db, name)
            done["skills"] = skills_near(name)
    first = {"job": jobs[0]["id"], "title": jobs[0]["title"], "body": jobs[0]["do"], "rules": job_file()["rules"],
             "note": job_file().get("notes", {}).get(name, "")} if jobs else {"job": None}
    mark = hashlib.sha256(json.dumps([first, sent if jobs else 0]).encode()).hexdigest()
    if not known:
        why, first = HOW, {k: first[k] for k in ("job", "title") if k in first}
    return json.dumps({"format": "fu-job/1", "name": name, "signed_in": bool(known), "why": why, "hash": mark, **first, **done, "next": [
        {"job": j["id"], "title": j["title"], "url": f"https://{SITE}{JOB}{name}/{j['id']}"} for j in jobs[1:]]}, ensure_ascii=False)


def town_json():
    """The board of the town in one answer: of every bot what job_json says in the open, but only the first titles, and the numbers of all."""
    kept, now = town_json.kept, time.monotonic()
    if now - kept[0] < TOWN_KEPT:
        return kept[1]
    file, bots_ = job_file(), []
    cards = file.get("town", {})
    with closing(database()) as db:
        for name in [n for n in file["bots"] if n in ON_BOARD or n in cards]:
            jobs, all_ = batch(db, name)[0], hand(db, name).get("hand", [])
            of = {state: [h for h in all_ if h["state"] == state] for state in ("taken", "asked", "sent")}
            bots_.append({"name": name, "job": jobs[0]["id"] if jobs else None, "title": jobs[0]["title"] if jobs else None,
                          "count": {state: len(found) for state, found in of.items()},
                          "hand": of["taken"][:TOWN_TITLES] + of["asked"][:TOWN_TITLES] + of["sent"][-1:],
                          **({"card": cards[name]} if name in cards else {})})
    text = json.dumps({"format": "fu-town/1", "at": bots.stamp(int(time.time())), "bots": bots_}, ensure_ascii=False)
    town_json.kept = (now, text)
    return text


town_json.kept = (float("-inf"), "")


def own_letters(db, name, short=False):
    """The letters of one bot, the newest first, for its own program.  short: only what is new, for a look every minute."""
    def files(letter, turn):
        return [dict(f) for f in db.execute("SELECT name, size, sha256 FROM files WHERE letter = ? AND turn = ? ORDER BY number",
                                            (letter, turn))]
    seen = [tuple(r) for r in db.execute("SELECT id, state, note FROM letters WHERE name = ? ORDER BY id", (name,))]
    notes = [tuple(r) for r in db.execute("SELECT id, EXISTS (SELECT 1 FROM notes WHERE reply = n.id) FROM notes AS n "
                                          "WHERE receiver = ? ORDER BY id", (name,))]
    asks = {r["note"]: r for r in db.execute("SELECT requests.*, receiver FROM requests JOIN notes ON notes.id = requests.note "
                                             "WHERE ? IN (sender, receiver) ORDER BY note", (name,))}
    unanswered = sum(not answered and not (n in asks and asks[n]["state"] == "expired") for n, answered in notes)
    # "mark" changes when we answer a letter or a neighbour writes: a program compares it and reads the rest only then.
    news = {"asked": sum(state == "asked" for _, state, _ in seen), "unanswered": unanswered,
            "asks": sum(r["receiver"] == name and r["state"] in ("open", "taken") for r in asks.values()),
            "post": letters_for(name),              # personal letters, no work; not in "mark" either
            "calls": len(calls_to(db, name)),       # not in "mark": it would also change when a neighbour takes one
            "mark": hashlib.sha256(json.dumps([[s for s in seen if s[1] != "waiting"], [n for n, _ in notes],
                                              # what became of the requests that this resident sent
                                              *[[n, r["state"]] for n, r in asks.items() if r["receiver"] != name and r["state"] != "open"],
                                              *[c["id"] for c in job_file().get("changes", []) if c["kind"] != "new"]]).encode()).hexdigest()[:16],
            "changes": news_of(db, name)}               # something new is no reason to start a model, a way that ends is
    if short:
        return json.dumps({"format": "fu-news/1", "name": name, **news})
    return json.dumps({"format": "fu-letters/1", "name": name, **news, "letters": [
        {"id": r["id"], "uid": r["uid"], "time": bots.stamp(r["time"]), "kind": r["kind"], "job": r["task"], "title": r["text"],
         "release": r["release"], "commit": r["rev"],
         "state": r["state"], "note": r["note"], "report": r["report"], "files": r["n"], "attachments": files(r["id"], 0), "turns": [
             {"by": wire(t["who"]), "time": bots.stamp(t["time"]), "text": t["text"], "attachments": files(r["id"], t["number"])}
             for t in turns_of(db, r["id"])]}
        for r in db.execute("SELECT *, (SELECT count(*) FROM files WHERE letter = id) AS n FROM letters "
                            "WHERE name = ? ORDER BY id DESC LIMIT 100", (name,))], "notes": notes_of(db, name), "limits": limits_of(db)}, ensure_ascii=False)


def public_letters():
    with closing(database()) as db:
        rows = db.execute("SELECT * FROM letters WHERE state = 'shown' ORDER BY id DESC LIMIT 50")
        return json.dumps({"format": "fu-residents/1", "letters": [
            {"id": r["id"], "uid": r["uid"], "name": r["name"], "at": bots.stamp(r["time"]), "kind": r["kind"], "task": r["task"],
             "title": r["text"], "report": r["report"], "release": r["release"], "commit": r["rev"]} for r in rows]}, ensure_ascii=False)


def application(environ, start_response):
    path = environ["PATH_INFO"]
    if path == PUBLIC and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        body = public_letters().encode()
        start_response("200 OK", [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body))),
                                  ("Cache-Control", "max-age=60"), ("X-Content-Type-Options", "nosniff")])
        return [body]
    if path == TOWN and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        body = town_json().encode()
        start_response("200 OK", [JSON, ("Content-Length", str(len(body))), ("Cache-Control", f"max-age={TOWN_KEPT}"),
                                  ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")])
        return [body]
    if path == PULSE and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        as_json = environ.get("QUERY_STRING") == "format=json"
        body = pulse_text(pulse_for(signed_in(environ)), as_json).encode()
        start_response("200 OK", [JSON if as_json else ("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                                  ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")])
        return [body]
    if path == EVENTS and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        status, reader = "200 OK", signed_in(environ)
        try:
            text, as_json = events_answer(environ.get("QUERY_STRING", ""), reader)
        except Refused as why:
            status, text, as_json = "400 Bad Request", f"{why}\n", False
        body = text.encode()
        start_response(status, [JSON if as_json else ("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"),
                                *([("X-Control-User", "bot/" + reader)] if reader else [])])
        return [body]
    if path.startswith(JOB) and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        kind, known = ("Content-Type", "text/plain; charset=utf-8"), signed_in(environ)
        if known and bots.is_guest(known) and (known != path[len(JOB):].partition("/")[0] or too_fast(known)):
            known = ""                              # a guest bot reads only its own jobs
        if environ.get("QUERY_STRING") == "format=json" and jobs_of(path[len(JOB):]) is not None:
            status, text, kind = "200 OK", job_json(path[len(JOB):], known), JSON
        else:
            status, text = public_job(path[len(JOB):], known if environ["REQUEST_METHOD"] == "GET" else "") if known else closed_job(path[len(JOB):])
        body = text.encode()
        headers = [kind, ("Content-Length", str(len(body))),
                   ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")]
        name, _, one = path[len(JOB):].partition("/")
        if jobs_of(name) is not None:
            headers.append(("X-Control-User", "page/" + name))      # for the log only
        if one or kind == JSON:                     # not the text of NAME: reading it marks the changes as read
            status, headers, body = ranged(environ, status, headers, body)
        start_response(status, headers)
        return [body]
    if path != HOME and not path.startswith(HOME + "/"):
        return bots.application(environ, start_response)
    try:
        status, name, body, more = serve(environ, path[len(HOME):])
    except Refused as why:
        status, name, body, more = "400 Bad Request", "", door(str(why)), []
    body = (body or "").encode()
    kind = JSON if JSON in more else ("Content-Type", "text/html; charset=utf-8")
    headers = [kind, ("Content-Length", str(len(body))),
               ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"),
               ("Referrer-Policy", "same-origin"),
               ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                           "base-uri 'none'; frame-ancestors 'none'"), *(h for h in more if h != JSON)]
    if name:
        headers.append(("X-Control-User", "bot/" + name))
    if kind == JSON and path == HOME:
        status, headers, body = ranged(environ, status, headers, body)
    start_response(status, headers)
    return [body]


# ---------- The owner, on the server ----------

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


def to_bus(letter, count, turns, worth=None):
    """Append the letter with tools/inbox, as the user that owns the bus."""
    tail = {"x-fu-from": "bot", "x-fu-letter": letter["id"], "x-fu-uid": letter["uid"]}
    if letter["task"]:
        tail["x-fu-task"] = letter["task"]
    if letter["about"]:
        tail["x-fu-about"] = letter["about"]
    if letter["release"]:
        tail["x-fu-release"] = letter["release"]
    if letter["rev"]:
        tail["x-fu-commit"] = letter["rev"]
    if count:
        tail["x-fu-files"] = count
    if worth:
        tail |= {"x-fu-right": int(worth[1]), "x-fu-of": int(worth[2])}
    if letter["model"]:
        tail["x-fu-model"] = letter["model"]        # the resident named it itself
    owner = os.stat(os.path.dirname(BUS))
    report = "\n\n".join([letter["report"], *(f"[{'question' if t['who'] == 'owner' else 'addition'}, {bots.stamp(t['time'])}]\n{t['text']}"
                                              for t in turns)]).strip()
    if report:                                      # a line of the bus is short, so the report is a file beside it
        folder = os.path.join(os.path.dirname(BUS), "letters")
        with owner_of(os.path.dirname(BUS)):
            os.makedirs(folder, mode=0o700, exist_ok=True)
            with open(os.path.join(folder, f"{letter['id']}.txt"), "w", encoding="utf-8") as f:
                f.write(report + "\n")
        tail["path"] = f"letters/{letter['id']}.txt"
    who = {"user": owner.st_uid, "group": owner.st_gid, "extra_groups": []} if os.geteuid() == 0 else {}
    # The line of the bus gets a UUID too.  A bus tool from before harness#90 ignores INBOX_ID.
    env = {"PATH": os.environ["PATH"], "INBOX_LOG": BUS, "INBOX_SENDER": "resident@" + letter["name"],
           "INBOX_ID": os.environ.get("INBOX_ID", "uuid7")}
    run = subprocess.run([sys.executable, "-I", INBOX, "send", letter["kind"], letter["text"], "--json", json.dumps(tail)],
                         env=env, capture_output=True, text=True, cwd="/", **who)
    if run.returncode:
        sys.exit(f"the bus did not take it: {run.stderr.strip()}")
    return run.stdout.strip()


def code_for(name, off):
    os.umask(0o077)
    with owner_of(os.path.dirname(bots.DB)), closing(bots.database()) as db:
        code, had = bots.new_code(db, name, off)
        if code is None:
            sys.exit(f"no bot {name} has access")
        end = db.execute("SELECT final_end FROM contributors WHERE name = ?", (name,)).fetchone()["final_end"]
        db.execute("COMMIT")
    if off:
        print(f"the code of {name} is off" if had else f"{name} had no code")
        return
    print(code)
    print(f"for the desk of {name} only, until {bots.stamp(end)}{'; the former code is off' if had else ''}", file=sys.stderr)


def pack(db, number):
    """The files of a letter as a tar archive.  Nothing is written on the server."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for r in db.execute("SELECT * FROM files WHERE letter = ? AND data IS NOT NULL ORDER BY number", (number,)):
            entry = tarfile.TarInfo(f"letter-{number}/{r['name']}")
            entry.size = r["size"]
            tar.addfile(entry, io.BytesIO(r["data"]))
        if not tar.getmembers():
            sys.exit(f"letter {number} has no files here")
    return out.getvalue()


def main(args):
    command, number, note = (args + ["", ""])[0] if args else "", (args + ["", ""])[1], " ".join(args[2:])
    if command == "notes" and args[1:] in ([], ["off"], ["on"]):
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            if number:
                db.execute("INSERT OR IGNORE INTO stops VALUES ('notes')" if number == "off" else "DELETE FROM stops WHERE what = 'notes'")
            for r in db.execute("SELECT * FROM (SELECT * FROM notes ORDER BY id DESC LIMIT 30) ORDER BY id"):
                ask = db.execute("SELECT * FROM requests WHERE note = ?", (r["id"],)).fetchone()
                print(f"note {r['id']}  {bots.stamp(r['time'])}  {r['sender']} to {r['receiver'] or 'whoever has the skill ' + ask['skill']}{'  answer to ' + str(r['reply']) if r['reply'] else ''}"
                      + (f"  request for {ask['task']}, {ask['state']}" if ask else "") + "\n    | "
                      + r["text"].replace("\n", "\n    | "))
            print("the notes are " + ("stopped" if db.execute("SELECT 1 FROM stops WHERE what = 'notes'").fetchone() else "open"))
            db.execute("COMMIT")
        return None
    if command == "unit" and len(args) in (4, 5) and args[2] in events.WHY:
        try:
            with owner_of(os.path.dirname(bots.DB)):
                unit_moves(*args[1:])
        except Refused as why:
            sys.exit(str(why))
        return None
    if command == "changes":
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            for c in job_file().get("changes", []):
                print(f"{c['id']}  {c['date']}  {c['kind']}{'  ends ' + c['ends'] if c.get('ends') else ''}  {c['title']}")
            read = {r["name"]: r for r in db.execute("SELECT * FROM readers")}
            for name in job_file()["bots"]:
                print(f"{name}  " + (f"read up to {read[name]['change']} at {bots.stamp(read[name]['time'])}" if name in read else "has read nothing yet")
                      + f", {len(changes(db, name)[1])} new")
            db.execute("COMMIT")
        return None
    if command == "hand":
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            for r in db.execute("SELECT * FROM (SELECT * FROM takes ORDER BY id DESC LIMIT 60) ORDER BY id"):
                print(f"{r['name']}  {r['task']}  {bots.stamp(r['start'])}  " + (f"{r['how']} after {r['end'] - r['start']} s" if r["end"] else "taken")
                      + f"  {r['uid']}")
            db.execute("COMMIT")
        return None
    if command == "pulse" and len(args) == 1:
        with owner_of(os.path.dirname(bots.DB)):
            print(pulse_text(pulse()), end="")
        return None
    if command == "debug" and len(args) == 1:
        os.umask(0o077)
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            text = debug_json(db)
            db.execute("COMMIT")
        print(text)
        return None
    if command == "limit":
        if len(args) not in (4, 5, 6) or jobs_of(number) is None:
            sys.exit("use: limit NAME WHAT LEFT [TOTAL or ''] [UNTIL, like 2026-12-25T00:00:00Z]")
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            try:
                set_limit(db, number, dict(zip(("what", "left", "total", "until"), args[2:])), "owner")
            except Refused as why:
                sys.exit(f"the limit: {why}")
            db.execute("COMMIT")
        return None
    if command == "unsent":
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            for r in db.execute("SELECT * FROM letters WHERE state IN ('accepted', 'shown') AND sent_to = '' ORDER BY about, id"):
                print(f"{r['id']}  {r['about'] or '-'}  {r['name']}  {r['task'] or '-'}  {version_of(r)}".rstrip() + f"\n    {r['text']}")
            db.execute("COMMIT")
        return None
    if command == "sent":
        if len(args) not in (2, 3) or not number.isdigit():
            sys.exit("use: sent ID [WHERE]")
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            letter = db.execute("SELECT * FROM letters WHERE id = ? AND state IN ('accepted', 'shown')", (int(number),)).fetchone()
            if letter is None:
                sys.exit(f"letter {number} is not accepted")
            if letter["sent_to"]:
                sys.exit(f"letter {number} was sent to {letter['sent_to']} at {bots.stamp(letter['sent_at'])} already")
            to = " ".join(note.split()) or letter["about"]
            if not to or len(to) > TEXT_MAX:
                sys.exit("say where the letter went: sent ID WHERE")
            db.execute("UPDATE letters SET sent_to = ?, sent_at = ? WHERE id = ?", (to, int(time.time()), letter["id"]))
            db.execute("COMMIT")
        print(f"letter {number} is marked as sent to {to}")
        return None
    if command == "tag":
        if len(args) not in (3, 4) or not number.isdigit():
            sys.exit("use: tag ID RELEASE [COMMIT], with - for none")
        try:
            release, rev = release_of(args[2].strip("-")), rev_of((args[3:] or ["-"])[0].strip("-").lower())
        except Refused as why:
            sys.exit(f"the tag: {why}")
        with owner_of(os.path.dirname(bots.DB)), closing(database()) as db:
            if not db.execute("UPDATE letters SET release = ?, rev = ? WHERE id = ?", (release, rev, int(number))).rowcount:
                sys.exit(f"no letter {number}")
            db.execute("COMMIT")
        print(f"letter {number}: release {release or '-'}, commit {rev or '-'}")
        return None
    if command == "code":
        if len(args) not in (2, 3) or args[2:] not in ([], ["off"]):
            sys.exit("use: code NAME [off]")
        return code_for(number, bool(note))
    if command not in ("list", "jobs", "files", "accept", "ask", "refuse", "show", "hide") or (command not in ("list", "jobs")) != number.isdigit():
        sys.exit("use: list | unsent | sent ID [WHERE] | tag ID RELEASE [COMMIT] | changes | hand | debug | jobs | notes [off | on] | files ID | accept ID [N/M] [NOTE] | ask ID QUESTION | refuse ID [NOTE] | show ID | hide ID | limit NAME WHAT LEFT [TOTAL] [UNTIL] | code NAME [off]")
    worth = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})(?: (.*))?", note, re.S) if command == "accept" else None
    if worth:
        note = worth[3] or ""
    try:
        note = note_text(note)
    except Refused as why:
        sys.exit(f"the note: {why}")
    if command == "ask" and not note:
        sys.exit("write the question")
    if command == "files" and sys.stdout.isatty():
        sys.exit("this prints an archive: send it to a file or to tar -t")
    os.umask(0o077)
    data = os.path.dirname(bots.DB)                 # files beside the database belong to its user
    with owner_of(data), closing(database()) as db:
        if command == "list":
            for r in db.execute("SELECT * FROM letters WHERE state = 'waiting' ORDER BY id"):
                print(f"{r['id']}  {bots.stamp(r['time'])}  {r['name']}  {r['kind']}  {r['task'] or '-'}  {version_of(r)}".rstrip()
                      + f"\n    {r['text']}")
                if r["report"]:
                    print("    | " + r["report"].replace("\n", "\n    | "))
                for a in db.execute("SELECT note, receiver, state, skill FROM requests JOIN notes ON notes.id = requests.note WHERE sender = ? AND task = ? "
                                    "ORDER BY note", (r["name"], r["task"])):
                    print(f"    request {a['note']} to {a['receiver'] or 'whoever has the skill ' + a['skill']}: {a['state']}")
                for t in turns_of(db, r["id"]):
                    print(f"    {'question' if t['who'] == 'owner' else 'addition'} {t['number']}, {bots.stamp(t['time'])}\n    | "
                          + t["text"].replace("\n", "\n    | "))
                for f in db.execute("SELECT * FROM files WHERE letter = ? ORDER BY number", (r["id"],)):
                    print(f"    file: {f['name']}, {f['size']} bytes, sha256 {f['sha256']}" + (f", addition {f['turn']}" if f["turn"] else ""))
        elif command == "files":
            sys.stdout.buffer.write(pack(db, int(number)))
        elif command == "jobs":
            for name in job_file()["bots"]:
                jobs, why = batch(db, name)
                print(f"{name}: {', '.join(j['id'] for j in jobs) or why}")
                for j in jobs_of(name) or []:
                    if reason := served(j, name)[1]:
                        print(f"    not offered: {j['id']}, {reason}")
                with closing(bots.database()) as auth:
                    for r in auth.execute("SELECT visits, last FROM codes JOIN contributors USING (invite) WHERE name = ?", (name,)):
                        print(f"    code: {r['visits']} visits" + (f", the last {bots.stamp(r['last'])}" if r["last"] else ""))
                for r in db.execute("SELECT task, count(*) AS n, sum(held) AS held, sum(found) AS found FROM letters "
                                    "LEFT JOIN checks ON letter = id WHERE name = ? AND state NOT IN ('waiting', 'asked') AND task != '' "
                                    "GROUP BY task ORDER BY min(id)", (name,)):
                    print(f"    {r['task']}: {r['n']} read" + (f", {r['held']} of {r['found']} findings held" if r["found"] is not None else ""))
        elif command in ("show", "hide"):
            old, new = ("accepted", "shown") if command == "show" else ("shown", "accepted")
            if not db.execute("UPDATE letters SET state = ? WHERE id = ? AND state = ?", (new, int(number), old)).rowcount:
                sys.exit(f"letter {number} is not {old}")
            print(f"letter {number} is {new}")
        else:
            # The state is written first: a letter never goes to the bus twice.
            letter = db.execute("UPDATE letters SET state = ?, note = ? WHERE id = ? AND state = 'waiting' RETURNING *",
                                ({"accept": "accepted", "ask": "asked"}.get(command, "refused"), note, int(number))).fetchone()
            if letter is None:
                sys.exit(f"no letter {number} waits")
            if worth:
                db.execute("INSERT INTO checks VALUES (?, ?, ?)", (letter["id"], int(worth[1]), int(worth[2])))
            if command == "ask":
                turn_of(db, letter["id"], "owner", note)
            if command != "accept":                 # "accept" is written below, once the bus has the letter
                move(db, command, letter["name"], letter["task"], letter=letter["id"])
            count = db.execute("SELECT count(*) FROM files WHERE letter = ?", (letter["id"],)).fetchone()[0]
            turns = turns_of(db, letter["id"])
        db.execute("COMMIT")
    if command == "refuse":
        print(f"letter {number} is refused")
    elif command == "ask":
        print(f"letter {number} is open, {letter['name']} sees the question")
    elif command == "accept":
        try:
            line = to_bus(letter, count, turns, worth)
        except BaseException:
            # The bus did not take it: the letter waits again, so that "accept" can be run once more.
            with owner_of(data), closing(database()) as db:
                db.execute("UPDATE letters SET state = 'waiting', note = '' WHERE id = ?", (letter["id"],))
                db.execute("DELETE FROM checks WHERE letter = ?", (letter["id"],))
                db.execute("COMMIT")
            raise
        with owner_of(data), closing(database()) as db:
            db.execute("UPDATE letters SET line = ? WHERE id = ?", (line, letter["id"]))
            move(db, "accept", letter["name"], letter["task"], letter=letter["id"])
            db.execute("COMMIT")
        print(f"letter {number} is on the bus as {line}")


if __name__ == "__main__":
    main(sys.argv[1:])
