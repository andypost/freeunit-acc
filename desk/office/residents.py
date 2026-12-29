"""What a resident may do and has left: letters, files, limits, skills, and the news of the desk."""

import calendar
import sys
import time
from collections import Counter

import bots
from office import conf
from office.conf import Refused
from office.text import one_line, wire
from office.store import job_file


def letters_max(name):
    """Letters that may wait, and letters and additions a day."""
    return (bots.GUEST_WAITING, bots.GUEST_DAY) if bots.is_guest(name) else conf.MORE.get(name, (conf.WAITING_MAX, conf.DAY_MAX))


def too_fast(name):
    """Whether this guest bot asked too often in the last minute.  The count is per process."""
    if not bots.is_guest(name):
        return False
    now = time.monotonic()
    recent = [t for t in conf.calls.get(name, ()) if now - t < 60]
    conf.calls[name] = recent = recent[-conf.GUEST_A_MINUTE:] + [now]
    if len(recent) <= conf.GUEST_A_MINUTE:
        return False
    print(f"desk: guest {name} asked more than {conf.GUEST_A_MINUTE} times in a minute, refused", file=sys.stderr)
    return True


def guest_files(db, name, files):
    """The smaller share of files of a guest bot, and of all guests together."""
    if not files or not bots.is_guest(name):
        return
    if len(files) > conf.GUEST_FILES or len(files[0][1]) > conf.GUEST_FILE_SIZE:
        raise Refused(f"At most {conf.GUEST_FILES} file of {conf.GUEST_FILE_SIZE // 1000} KB fits into your letter.")
    used = sum(r["size"] for r in db.execute("SELECT letters.name AS name, size FROM files JOIN letters ON id = letter WHERE data IS NOT NULL")
               if bots.is_guest(r["name"]))
    if used + len(files[0][1]) > conf.GUEST_STORE:
        raise Refused("There is no room for files of guests now. Send the letter without them.")


def sent_today(db, name):
    since = time.time() - bots.DAY
    return db.execute("SELECT (SELECT count(*) FROM letters WHERE name = ? AND time > ?) + (SELECT count(*) FROM turns "
                      "JOIN letters ON id = letter WHERE name = ? AND who = 'contributor' AND turns.time > ?)",
                      (name, since, name, since)).fetchone()[0]


def skills_of(name):
    """What the owner wrote into jobs.json, "units": {NAME: {"skills": [...]}}.  A unit cannot name its own."""
    found = job_file().get("units", {}).get(name, {}).get("skills", [])
    return [s for s in found if isinstance(s, str) and conf.SKILL.fullmatch(s)] if isinstance(found, list) else []


def skills_near(name):
    """How many neighbours have each skill."""
    return dict(sorted(Counter(s for n in job_file()["bots"] if n != name for s in {*skills_of(n)}).items()))


def got_today(db, name, only=""):
    return db.execute(f"SELECT count(*) FROM notes WHERE receiver = ? AND time > ? {only}", (name, time.time() - bots.DAY)).fetchone()[0]


def set_limit(db, name, form, who="contributor"):
    """What the resident has left.  The same "what" replaces the former number."""
    what = one_line(form.get("what", ""), conf.LIMIT_TEXT)
    try:
        rest, total = (float(form[k]) if form.get(k) else None for k in ("left", "total"))
        until = calendar.timegm(time.strptime(form["until"], "%Y-%m-%dT%H:%M:%SZ")) if form.get("until") else None
    except ValueError:
        raise Refused("left and total are numbers, until is a time like 2026-12-25T00:00:00Z.") from None
    if rest is None or not all(0 <= n < 1e12 for n in (rest, total) if n is not None):
        raise Refused("left is a number, 0 or more.")
    if (db.execute("SELECT count(*) FROM limits WHERE name = ? AND what != ?", (name, what)).fetchone()[0]) >= conf.LIMITS_MAX:
        raise Refused(f"At most {conf.LIMITS_MAX} limits for one resident.")
    db.execute("INSERT OR REPLACE INTO limits VALUES (?, ?, ?, ?, ?, ?, ?)", (name, what, rest, total, until, who, int(time.time())))


def limits_of(db):
    """What each resident has left, for everyone who is signed in.  "left" is null when nobody told us or the time is over."""
    now, all_ = time.time(), {}
    for name in job_file()["bots"]:
        most = letters_max(name)[1]
        notes = conf.PAID[name][0] if name in conf.PAID else conf.NOTES_DAY
        sent = db.execute("SELECT count(*) FROM notes WHERE sender = ? AND time > ?", (name, now - bots.DAY)).fetchone()[0]
        told = [{"what": r["what"], "left": None if r["until"] and r["until"] <= now else r["rest"], "total": r["total"],
                 "until": bots.stamp(r["until"]) if r["until"] else None, "by": wire(r["who"]), "time": bots.stamp(r["time"])}
                for r in db.execute("SELECT * FROM limits WHERE name = ? ORDER BY what", (name,))]
        all_[name] = [{"what": "letters in 24 hours", "left": max(0, most - sent_today(db, name)), "total": most, "by": "desk"},
                      {"what": "notes in 24 hours", "left": max(0, notes - sent), "total": notes, "by": "desk"},
                      *(told or [{"what": "model", "left": None, "total": None, "by": "nobody"}])]
    return all_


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
    return {"last": all_[-1]["id"] if all_ else 0, "unread": len(unread), "url": f"https://{conf.SITE}{conf.HOME}/changes?format=json"}


def was_read(db, name):
    all_ = job_file().get("changes", [])
    if all_:
        db.execute("INSERT OR REPLACE INTO readers VALUES (?, ?, ?)", (name, all_[-1]["id"], int(time.time())))


def change_text(c):
    return f"{c['id']}. {c['date']}, {c['kind']}{', the old way ends ' + c['ends'] if c.get('ends') else ''}: {c['title']}\n{c['text']}\n"
