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

import hashlib
import json
import os
import re
import statistics
import sys
import threading
import time
from contextlib import closing
from urllib.parse import parse_qs

if __name__ == "__main__":
    sys.modules["desk"] = sys.modules[__name__]      # the parts import desk: this module, not a second copy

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


# The other parts of the desk. They read the settings above as desk.NAME, so a test or play.py can still replace one here.
from desk_notes import (  # noqa: E402
    send_note, skills_of, skills_near, got_today, with_skill, has_room, calls_to, call_of, answer_call, ask_term, own_now,
    asks_to, set_limit, limits_of, limits_page, changes, news_of, was_read, change_text,)
from desk_pool import (  # noqa: E402
    taken, put_down, pool, term, expire, renew, holder, closed, left, pool_of, take_one, take, hand, notes_of, write,)
from desk_pages import (  # noqa: E402
    page, door, long, rest_page, listed, list_page, files_of, talk, neighbours, note_items, call_items, mark, pool_html,
    job_items, change_items, letter_items, pool_items, letters_for, desk,)
from desk_web import (  # noqa: E402
    read_form, parts, query_of, parcel_json, keep_part, joined, answered, ranged, same_site, cookie_of, signed_in, cookie, serve,
    HOW,)
from desk_public import closed_job, public_job, done_jobs, job_json, town_json, own_letters, public_letters, application  # noqa: E402
from desk_owner import owner_of, to_bus, code_for, pack, main  # noqa: E402


if __name__ == "__main__":
    main(sys.argv[1:])
