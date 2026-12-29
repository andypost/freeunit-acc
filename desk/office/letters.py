"""Letters of the residents, with their files, questions and additions."""

import hashlib
import re
import time

import post
from bots import uid
from office import conf
from office.conf import Refused
from office.text import about_of, checked, many_lines, model_of, one_line, release_of, rev_of
from office.store import move, tasks
from office.residents import guest_files, letters_max, sent_today
from office.work import jobs_of, put_down


def make_room(db, size):
    """Remove files of letters that were read, the oldest first, until `size` more bytes fit."""
    used = db.execute("SELECT coalesce(sum(size), 0) FROM files WHERE data IS NOT NULL").fetchone()[0]
    gone = []
    for old in db.execute("SELECT letter, sum(size) AS size FROM files JOIN letters ON id = letter WHERE data IS NOT NULL "
                          "AND state NOT IN ('waiting', 'asked') GROUP BY letter ORDER BY letter").fetchall():
        if used + size <= conf.STORE_MAX:
            break
        gone.append((old["letter"],))
        used -= old["size"]
    if used + size > conf.STORE_MAX:
        # Nothing was removed yet: a refused upload must not cost an older letter its files.
        raise Refused("There is no room for files now. Send the letter without them, or come back later.")
    db.executemany("UPDATE files SET data = NULL WHERE letter = ?", gone)


def keep_files(db, letter, turn, first, files):
    db.executemany("INSERT INTO files (letter, number, name, size, sha256, data, turn) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   [(letter, number, title, len(data), hashlib.sha256(data).hexdigest(), data, turn)
                    for number, (title, data) in enumerate(files, first)])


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
    if sum(t["who"] == "contributor" for t in turns) >= conf.TURNS_MAX:
        raise Refused(f"At most {conf.TURNS_MAX} additions fit under one letter. Write a new one.")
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


def write(db, name, form, files=()):
    if form.get("letter"):
        return add(db, name, form, files)
    kind, task = form.get("kind", ""), form.get("job", "")
    if kind not in conf.KINDS or (task and task not in tasks() and task not in {j["id"] for j in jobs_of(name) or []}):
        raise Refused("Choose a kind and a task from the lists.")
    if kind == "claim" and not task:
        raise Refused("Choose the task that you take.")
    text, report = one_line(form.get("title", ""), conf.TEXT_MAX), many_lines(form.get("report", ""))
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


def letters_for(name):
    """Personal letters that wait; they are in a file of their own."""
    return post.waiting(name)
