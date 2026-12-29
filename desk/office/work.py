"""Jobs and tasks of the pool: who gets, takes, holds and puts back which one."""

import html
import re
import time

import bots
from bots import uid
from office import conf
from office.conf import Refused
from office.text import clean
from office.store import job_file, move, tasks
from office.residents import letters_max


def step(db, name, form):
    """What the resident does now inside its work: a kind and one short line.  Only the owner reads the line."""
    kind, job = form.get("kind", ""), form.get("job", "")
    if kind not in conf.STEP_KINDS:
        raise Refused("kind is one of: " + ", ".join(conf.STEP_KINDS) + ".")
    if job and job not in tasks() and job not in {j["id"] for j in jobs_of(name) or []}:
        raise Refused("Choose a task from your list, or none.")
    text = " ".join(form.get("text", "").split())
    if len(text) > conf.STEP_TEXT:
        raise Refused(f"A step has at most {conf.STEP_TEXT} characters, this one has {len(text)}.")
    text = clean(text)
    now = int(time.time())
    renew(db, name, job)
    last = db.execute("SELECT * FROM moves WHERE name = ? AND what = 'step' ORDER BY n DESC LIMIT 1", (name,)).fetchone()
    if last and (last["kind"], last["text"], last["task"]) == (kind, text, job) and now - last["time"] < conf.STEP_SAME:
        return
    most = conf.GUEST_STEPS_DAY if bots.is_guest(name) else conf.STEPS_DAY
    if db.execute("SELECT count(*) FROM moves WHERE name = ? AND what = 'step' AND time > ?", (name, now - bots.DAY)).fetchone()[0] >= most:
        raise Refused(f"At most {most} steps a day.")
    move(db, "step", name, job, kind, text)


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
    jobs = [j for j in mine if states.get(j["id"], set()) <= {"refused"}][:max(0, min(conf.BATCH, room - waits))]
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
    return int(job_file().get("term", {}).get(name, conf.TERM)) * 60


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
    if len(note) > conf.NOTE_TEXT:
        raise Refused(f"A note has at most {conf.NOTE_TEXT} characters, this one has {len(note)}.")
    if note:
        note = clean(note)
    if form.get("back"):
        if not mine:
            raise Refused("You do not hold this task.")
        why = form.get("why", "")
        if why not in conf.WHY:
            raise Refused("why is one of: " + ", ".join(conf.WHY) + ".")
        db.execute("UPDATE takes SET end = ?, how = 'back', why = ?, note = coalesce(nullif(?, ''), note) "
                   "WHERE name = ? AND task = ? AND end IS NULL", (int(time.time()), why, note, name, job))
        return move(db, "back", name, job, why)
    if not mine:
        if closed(db, job):
            raise Refused("A report on this task is in already.")
        if held:
            raise Refused(f"{held['name']} holds this task until {bots.stamp(held['until'])}.")
        if db.execute("SELECT count(*) FROM takes WHERE name = ? AND end IS NULL AND until IS NOT NULL", (name,)).fetchone()[0] >= conf.BATCH:
            raise Refused(f"You hold {conf.BATCH} tasks of the pool already.")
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
                                          (name, int(time.time()) - bots.DAY)).fetchone()[0] >= conf.GUEST_TAKES_DAY and not form.get("back"):
        raise Refused(f"At most {conf.GUEST_TAKES_DAY} takes a day.")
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
    if name in conf.NO_HAND:
        return {}
    titles, now = {**{i: t["title"] for i, t in pool().items()}, **{j["id"]: j["title"] for j in jobs_of(name) or []}}, taken(db, name)
    found = {job: ("taken", start) for job, start in now.items()}
    for r in db.execute("SELECT task, state, time, (SELECT max(time) FROM turns WHERE letter = letters.id) AS turn FROM letters "
                        "WHERE name = ? AND kind IN ('finding', 'fact') AND state IN ('waiting', 'asked') ORDER BY id", (name,)):
        found[r["task"]] = ("asked" if r["state"] == "asked" else "sent", r["turn"] or r["time"])
    return {"hand": [{"job": job, "title": titles[job], "state": state, "since": bots.stamp(since)}
                     for job, (state, since) in sorted(found.items(), key=lambda x: x[1][1]) if job in titles]}


def mark(db, name, job):
    since = taken(db, name).get(job)
    return (f'<form method="post" action="{conf.HOME}/take"><input type="hidden" name="job" value="{html.escape(job)}">'
            + (f'<p>You took it at {bots.stamp(since)}.</p><input type="hidden" name="back" value="1"><button>I put it back</button>' if since else
               "<button>I begin this task</button>") + "</form>")


def done_jobs(db, name):
    """How the last jobs ended, the newest first: only the title and accepted or refused, nothing of the letter."""
    if name not in conf.DONE:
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
                     for job, state in ended.items() if job in titles][:conf.DONE_MAX]}
