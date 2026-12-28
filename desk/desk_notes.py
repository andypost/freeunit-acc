"""Notes between residents, requests by skill, limits, and the list of changes.

Part of the desk: import desk, not this file. `base` is desk.py.
"""

import calendar
import html
import re
import secrets
import time
from bots import uid
from collections import Counter

import bots
import desk as base


def send_note(db, name, form, files=()):
    """A note to a neighbour, a request to one or to whoever has a skill, or the answer to any of them."""
    to, number, job, says, skill = (form.get(k, "") for k in ("to", "reply", "ask", "state", "skill"))
    if db.execute("SELECT 1 FROM stops WHERE what = 'notes'").fetchone():
        raise base.Refused("The notes between neighbours are stopped now.")
    if files:
        raise base.Refused("A note has no files.")
    step, request = 0, None
    if job and number:
        raise base.Refused("An answer is not a request. Send the request as a new note.")
    if skill and (to or number or not job):
        raise base.Refused("A request by skill has skill, ask and the text. The desk shows it to neighbours with this skill.")
    if says and not number:
        raise base.Refused("state belongs to the answer to a request.")
    if job and job not in own_now(db, name):
        raise base.Refused("ask is a task that you have now. You can ask for help only with your own task.")
    if number and (call := call_of(db, name, number, says)):
        return answer_call(db, name, call, says, form)
    if number:
        old = db.execute("SELECT * FROM notes WHERE id = ? AND receiver = ?",
                         (int(number) if re.fullmatch("[0-9]{1,9}", number) else 0, name)).fetchone()
        if old is None:
            raise base.Refused("You got no note with this number.")
        if db.execute("SELECT 1 FROM notes WHERE reply = ?", (old["id"],)).fetchone():
            raise base.Refused("You answered this note already.")
        if to and to != old["sender"]:
            raise base.Refused("An answer goes to the neighbour who wrote the note.")
        to, step = old["sender"], old["step"] + 1
        request = db.execute("SELECT * FROM requests WHERE note = ? AND state IN ('open', 'taken')", (old["id"],)).fetchone()
        if says and request is None:
            raise base.Refused("This note is not an open request. Answer it without state.")
        if request and says not in base.ANSWERS:
            raise base.Refused("This note is a request: state is one of " + ", ".join(base.ANSWERS) + ".")
        if says == "take":
            if request["state"] == "taken":
                raise base.Refused("You took this request already.")
            if form.get("report", "").strip():
                raise base.Refused("take has no text. Send the text with done or no.")
            db.execute("UPDATE requests SET state = 'taken', until = ? WHERE note = ?", (int(time.time()) + ask_term(name), old["id"]))
            base.move(db, "agree", name, request["task"], peer=to, note=old["id"])
            return old["id"]
    offered = with_skill(db, name, skill) if skill else []
    if skill and not offered:
        raise base.Refused("No neighbour has this skill. " + ("Skills here: " + ", ".join(skills_near(name)) + "." if skills_near(name) else "No skills are known here."))
    if not skill and (to == name or base.jobs_of(to) is None):
        raise base.Refused("Choose a neighbour: " + ", ".join(n for n in base.job_file()["bots"] if n != name) + ".")
    text = base.clean(form.get("report", "").replace("\r\n", "\n").replace("\t", "    ").strip())
    most = base.REPORT_MAX if says == "done" else base.NOTE_TEXT          # the result of a request is as long as a report
    if not text or len(text) > most:
        raise base.Refused(f"{'A result' if says == 'done' else 'A note'} has 1 to {most} characters, this one has {len(text)}.")
    if re.search(r"\bfu[dik]_", text) or not all(
            base.LINKS.fullmatch(word.strip("()<>«»\"',.;:!?")) for word in text.split() if "//" in word or "www." in word.lower() or base.BARE_LINK.search(word)):
        raise base.Refused("No code and no foreign link in a note: only github.com, freeunit.org, the town and the job pages.")
    paid = base.PAID.get(name) or base.PAID.get(to)
    if step > (paid[1] if paid else base.REPLIES_MAX):
        raise base.Refused("This chain of answers is long enough. Write the result to the desk as a letter.")
    since = time.time() - bots.DAY
    for side, who in (("sender", name), ("receiver", to)):
        most = base.PAID[who][0] if who in base.PAID else None
        if most is None and side == "sender":
            most = base.GUEST_NOTES_DAY if bots.is_guest(who) else base.NOTES_DAY
        if most and db.execute(f"SELECT count(*) FROM notes WHERE {side} = ? AND time > ?", (who, since)).fetchone()[0] >= most:
            raise base.Refused(f"{who} {'sent' if side == 'sender' else 'got'} {most} notes today, that is the limit.")
    same = "id IN (SELECT note FROM requests WHERE skill = ?)" if skill else "receiver = ?"
    if db.execute(f"SELECT 1 FROM notes WHERE sender = ? AND {same} AND text = ? AND time > ?", (name, skill or to, text, since)).fetchone():
        raise base.Refused("The same note is there already.")
    if job:
        for side, who in (("sender", name), *([] if skill else [("receiver", to)])):
            if db.execute(f"SELECT count(*) FROM requests JOIN notes ON notes.id = requests.note WHERE notes.{side} = ? "
                          "AND state IN ('open', 'taken')", (who,)).fetchone()[0] >= base.BATCH:
                raise base.Refused(f"{who} has {base.BATCH} open requests {'sent' if side == 'sender' else 'to answer'} already.")
    note = db.execute("INSERT INTO notes (sender, receiver, reply, step, time, text, uid) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (name, to, int(number or 0), step, int(time.time()), text, uid())).lastrowid
    if job:
        db.execute("INSERT INTO requests (note, task, state, until, skill) VALUES (?, ?, 'open', ?, ?)",
                   (note, job, int(time.time()) + max(map(ask_term, offered or [to])), skill))
        db.executemany("INSERT INTO offers (note, name, place) VALUES (?, ?, ?)", [(note, n, place) for place, n in enumerate(offered)])
        base.move(db, "request", name, job, skill, peer=to, note=note)
    elif request:
        db.execute("UPDATE requests SET state = ?, end = ? WHERE note = ?", (base.ANSWERS[says], int(time.time()), request["note"]))
        base.move(db, "help" if says == "done" else "cannot", name, request["task"], peer=to, note=note, reply=request["note"])
    else:
        base.move(db, "note", name, peer=to, note=note, reply=int(number or 0))
    return note


def skills_of(name):
    """What the owner wrote into jobs.json, "units": {NAME: {"skills": [...]}}.  A unit cannot name its own."""
    found = base.job_file().get("units", {}).get(name, {}).get("skills", [])
    return [s for s in found if isinstance(s, str) and base.SKILL.fullmatch(s)] if isinstance(found, list) else []


def skills_near(name):
    """How many neighbours have each skill."""
    return dict(sorted(Counter(s for n in base.job_file()["bots"] if n != name for s in {*skills_of(n)}).items()))


def got_today(db, name, only=""):
    return db.execute(f"SELECT count(*) FROM notes WHERE receiver = ? AND time > ? {only}", (name, time.time() - bots.DAY)).fetchone()[0]


def with_skill(db, name, skill):
    """The neighbours that have the skill: a paid model last, then who got the fewest requests today, then by lot."""
    found = [n for n in base.job_file()["bots"] if n != name and skill in skills_of(n)]
    return sorted(found, key=lambda n: (n in base.PAID, got_today(db, n, "AND id IN (SELECT note FROM requests)"), secrets.randbits(32)))


def has_room(db, name):
    """It may take one more request."""
    return (db.execute("SELECT count(*) FROM requests JOIN notes ON notes.id = requests.note WHERE receiver = ? AND state IN ('open', 'taken')",
                       (name,)).fetchone()[0] < base.BATCH and (name not in base.PAID or got_today(db, name) < base.PAID[name][0]))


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
        if base.jobs_of(r["sender"]) is None or r["task"] not in own_now(db, r["sender"]):
            continue                                # the sender needs no help any more
        line = [o["name"] for o in db.execute("SELECT name FROM offers WHERE note = ? AND declined = 0 ORDER BY place", (r["id"],)).fetchall()
                if base.jobs_of(o["name"]) is not None and r["skill"] in skills_of(o["name"]) and has_room(db, o["name"])]
        if name in line[:base.ASKED * (1 + max(0, int(time.time()) - r["time"]) // base.WIDER)]:
            found.append({"id": r["id"], "uid": r["uid"], "from": r["sender"], "time": bots.stamp(r["time"]), "text": r["text"],
                          "ask": {"job": r["task"], "state": "open", "until": bots.stamp(r["until"]), "skill": r["skill"]}, "about": base.REQUEST})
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
        raise base.Refused("This request is not open for you now. A neighbour may have taken it.")
    return None


def answer_call(db, name, call, says, form):
    """Take a request by skill, or decline it.  Who declines says no reason, and the sender sees only how many did."""
    if says not in ("take", "no"):
        raise base.Refused("Take this request first: state=take. Or decline it: state=no.")
    if form.get("report", "").strip():
        raise base.Refused(f"{says} has no text for a request by skill.")
    now = int(time.time())
    if says == "take":
        db.execute("UPDATE notes SET receiver = ? WHERE id = ?", (name, call["id"]))
        db.execute("UPDATE requests SET state = 'taken', until = ? WHERE note = ?", (now + ask_term(name), call["id"]))
        base.move(db, "agree", name, call["task"], call["skill"], peer=call["sender"], note=call["id"])
        return call["id"]
    db.execute("UPDATE offers SET declined = 1 WHERE note = ? AND name = ?", (call["id"], name))
    base.move(db, "cannot", name, call["task"], call["skill"], peer=call["sender"], reply=call["id"])    # it wrote no note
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
    return max(base.ASK_TERM, base.term(name))


def own_now(db, name):
    """The jobs that this resident works on: offered, taken, or with a question of the owner."""
    asked = db.execute("SELECT task FROM letters WHERE name = ? AND state = 'asked' AND task != ''", (name,))
    return {*(j["id"] for j in base.batch(db, name)[0] + base.alone(name)), *base.taken(db, name), *(r["task"] for r in asked)}


def asks_to(db, name):
    """The requests that wait for this resident, the oldest first."""
    return [n for n in reversed(base.notes_of(db, name, "AND id IN (SELECT note FROM requests WHERE state IN ('open', 'taken'))")) if n["to"] == name]


def set_limit(db, name, form, who="contributor"):
    """What the resident has left.  The same "what" replaces the former number."""
    what = base.one_line(form.get("what", ""), base.LIMIT_TEXT)
    try:
        rest, total = (float(form[k]) if form.get(k) else None for k in ("left", "total"))
        until = calendar.timegm(time.strptime(form["until"], "%Y-%m-%dT%H:%M:%SZ")) if form.get("until") else None
    except ValueError:
        raise base.Refused("left and total are numbers, until is a time like 2026-12-25T00:00:00Z.") from None
    if rest is None or not all(0 <= n < 1e12 for n in (rest, total) if n is not None):
        raise base.Refused("left is a number, 0 or more.")
    if (db.execute("SELECT count(*) FROM limits WHERE name = ? AND what != ?", (name, what)).fetchone()[0]) >= base.LIMITS_MAX:
        raise base.Refused(f"At most {base.LIMITS_MAX} limits for one resident.")
    db.execute("INSERT OR REPLACE INTO limits VALUES (?, ?, ?, ?, ?, ?, ?)", (name, what, rest, total, until, who, int(time.time())))


def limits_of(db):
    """What each resident has left, for everyone who is signed in.  "left" is null when nobody told us or the time is over."""
    now, all_ = time.time(), {}
    for name in base.job_file()["bots"]:
        most = base.letters_max(name)[1]
        notes = base.PAID[name][0] if name in base.PAID else base.NOTES_DAY
        sent = db.execute("SELECT count(*) FROM notes WHERE sender = ? AND time > ?", (name, now - bots.DAY)).fetchone()[0]
        told = [{"what": r["what"], "left": None if r["until"] and r["until"] <= now else r["rest"], "total": r["total"],
                 "until": bots.stamp(r["until"]) if r["until"] else None, "by": base.wire(r["who"]), "time": bots.stamp(r["time"])}
                for r in db.execute("SELECT * FROM limits WHERE name = ? ORDER BY what", (name,))]
        all_[name] = [{"what": "letters in 24 hours", "left": max(0, most - base.sent_today(db, name)), "total": most, "by": "desk"},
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
    all_ = base.job_file().get("changes", [])
    row = db.execute("SELECT change FROM readers WHERE name = ?", (name,)).fetchone()
    return all_, [c for c in all_ if c["id"] > (row["change"] if row else 0)]


def news_of(db, name):
    """The part of each answer to a program: it compares "last" with the number that it knows."""
    all_, unread = changes(db, name)
    return {"last": all_[-1]["id"] if all_ else 0, "unread": len(unread), "url": f"https://{base.SITE}{base.HOME}/changes?format=json"}


def was_read(db, name):
    all_ = base.job_file().get("changes", [])
    if all_:
        db.execute("INSERT OR REPLACE INTO readers VALUES (?, ?, ?)", (name, all_[-1]["id"], int(time.time())))


def change_text(c):
    return f"{c['id']}. {c['date']}, {c['kind']}{', the old way ends ' + c['ends'] if c.get('ends') else ''}: {c['title']}\n{c['text']}\n"
