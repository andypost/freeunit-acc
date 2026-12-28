"""The pool of tasks: who holds what, for how long, and what is left.

Part of the desk: import desk, not this file. `base` is desk.py.
"""

import time
from bots import uid

import bots
import desk as base


def taken(db, name):
    return {r["task"]: r["start"] for r in db.execute("SELECT task, start FROM takes WHERE name = ? AND end IS NULL", (name,))}


def put_down(db, name, job, how, letter=None):
    db.execute("UPDATE takes SET end = ?, how = ?, letter = ? WHERE name = ? AND task = ? AND end IS NULL",
               (int(time.time()), how, letter, name, job))


def pool():
    """The tasks that one resident holds at a time."""
    try:
        return {i: t for i, t in base.tasks().items() if t.get("one")}
    except FileNotFoundError:
        return {}


def term(name):
    return int(base.job_file().get("term", {}).get(name, base.TERM)) * 60


def expire(db):
    """A holder that fell silent has nothing more to say: the desk puts its task back.

    It commits that at once: a reader never commits, and a row of the journal that it saw must not vanish.
    """
    gone = db.execute("SELECT id, name, task FROM takes WHERE end IS NULL AND until <= ?", (int(time.time()),)).fetchall()
    for r in gone:
        db.execute("UPDATE takes SET end = until, how = 'expired', why = 'silent' WHERE id = ?", (r["id"],))
        base.move(db, "back", r["name"], r["task"], "silent")
    late = db.execute("SELECT note, task, sender, receiver FROM requests JOIN notes ON notes.id = requests.note "
                      "WHERE state IN ('open', 'taken') AND until <= ?", (int(time.time()),)).fetchall()
    for r in late:
        db.execute("UPDATE requests SET state = 'expired', end = until WHERE note = ?", (r["note"],))
        if r["receiver"]:
            base.move(db, "late", r["receiver"], r["task"], peer=r["sender"], note=r["note"])
        else:                                       # by skill, and nobody took it
            base.move(db, "lapse", r["sender"], r["task"], note=r["note"])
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
    if len(note) > base.NOTE_TEXT:
        raise base.Refused(f"A note has at most {base.NOTE_TEXT} characters, this one has {len(note)}.")
    if note:
        note = base.clean(note)
    if form.get("back"):
        if not mine:
            raise base.Refused("You do not hold this task.")
        why = form.get("why", "")
        if why not in base.WHY:
            raise base.Refused("why is one of: " + ", ".join(base.WHY) + ".")
        db.execute("UPDATE takes SET end = ?, how = 'back', why = ?, note = coalesce(nullif(?, ''), note) "
                   "WHERE name = ? AND task = ? AND end IS NULL", (int(time.time()), why, note, name, job))
        return base.move(db, "back", name, job, why)
    if not mine:
        if closed(db, job):
            raise base.Refused("A report on this task is in already.")
        if held:
            raise base.Refused(f"{held['name']} holds this task until {bots.stamp(held['until'])}.")
        if db.execute("SELECT count(*) FROM takes WHERE name = ? AND end IS NULL AND until IS NOT NULL", (name,)).fetchone()[0] >= base.BATCH:
            raise base.Refused(f"You hold {base.BATCH} tasks of the pool already.")
        db.execute("INSERT INTO takes (name, task, start, until, uid) VALUES (?, ?, ?, ?, ?)",
                   (name, job, int(time.time()), int(time.time()) + term(name), uid()))
        base.move(db, "take", name, job)
    renew(db, name, job)
    if note:
        db.execute("UPDATE takes SET note = ? WHERE name = ? AND task = ? AND end IS NULL", (note, name, job))
    return None


def take(db, name, form):
    """The resident begins a job, or puts it back.  A job of its own list only gets a mark: no term, and nobody
    is refused because of it.  A task of the pool: see take_one."""
    job = form.get("job", "")
    if bots.is_guest(name) and db.execute("SELECT count(*) FROM takes WHERE name = ? AND start > ?",
                                          (name, int(time.time()) - bots.DAY)).fetchone()[0] >= base.GUEST_TAKES_DAY and not form.get("back"):
        raise base.Refused(f"At most {base.GUEST_TAKES_DAY} takes a day.")
    if job in pool() and job not in {j["id"] for j in base.jobs_of(name) or []}:
        return take_one(db, name, job, form)
    if form.get("back"):
        if job in taken(db, name):
            base.move(db, "back", name, job)
        return put_down(db, name, job, "back")
    if job not in {j["id"] for j in base.batch(db, name)[0]}:
        raise base.Refused("This task is not open for you.")
    if job not in taken(db, name):
        db.execute("INSERT INTO takes (name, task, start, uid) VALUES (?, ?, ?, ?)", (name, job, int(time.time()), uid()))
        base.move(db, "take", name, job)
    return None


def hand(db, name):
    """What everybody sees of the work of today: the title and taken, sent or asked.  A job that was sent back is not here."""
    if name in base.NO_HAND:
        return {}
    titles, now = {**{i: t["title"] for i, t in pool().items()}, **{j["id"]: j["title"] for j in base.jobs_of(name) or []}}, taken(db, name)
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
             **({"about": base.REQUEST if r["id"] in asks else base.NEIGHBOUR} if r["receiver"] == name else {})}
            for r in db.execute(f"SELECT * FROM notes WHERE ? IN (sender, receiver) {only} ORDER BY id DESC LIMIT 50", (name,))]


def write(db, name, form, files=()):
    if form.get("letter"):
        return base.add(db, name, form, files)
    kind, task = form.get("kind", ""), form.get("job", "")
    if kind not in base.KINDS or (task and task not in base.tasks() and task not in {j["id"] for j in base.jobs_of(name) or []}):
        raise base.Refused("Choose a kind and a task from the lists.")
    if kind == "claim" and not task:
        raise base.Refused("Choose the task that you take.")
    text, report = base.one_line(form.get("title", ""), base.TEXT_MAX), base.many_lines(form.get("report", ""))
    rows = db.execute("SELECT state, time, text, report FROM letters WHERE name = ? ", (name,)).fetchall()
    if any(r["state"] == "waiting" and (r["text"], r["report"]) == (text, report) for r in rows):
        raise base.Refused("The same letter waits already.")
    waiting_max, day_max = base.letters_max(name)
    if sum(r["state"] == "waiting" for r in rows) >= waiting_max:
        raise base.Refused(f"{waiting_max} letters wait already. Come back when they are read.")
    if base.sent_today(db, name) >= day_max:
        raise base.Refused(f"At most {day_max} letters a day.")
    # The job list knows what its task is about; a letter without such a task may say it itself.
    listed = next((j for j in base.jobs_of(name) or [] if j["id"] == task), {})
    about = listed.get("about", "") or base.about_of(form.get("about", "").strip())
    # Here the letter goes first: the contributor knows which commit it read, and a branch moves after the task is listed.
    release = base.release_of(form.get("release", "").strip()) or listed.get("release", "")
    rev = base.rev_of(form.get("commit", "").strip().lower()) or listed.get("commit", "")
    did = base.model_of(form, report)
    files = base.checked(files)
    base.guest_files(db, name, files)
    if files:
        base.make_room(db, sum(len(data) for _, data in files))
    letter = db.execute("INSERT INTO letters (name, time, kind, task, text, report, uid, about, release, rev, model, cost, work, way) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (name, int(time.time()), kind, task, text, report, uid(), about, release, rev, *did)).lastrowid
    base.keep_files(db, letter, 0, 1, files)
    base.move(db, "send", name, task, letter=letter)
    if kind in ("finding", "fact"):
        put_down(db, name, task, "letter", letter)
    return letter


# ---------- Pages: no script, so that every browser and every reader can use them ----------
