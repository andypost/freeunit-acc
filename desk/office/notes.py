"""Short notes between residents, and requests for help."""

import re
import secrets
import time

import bots
from bots import uid
from office import conf
from office.conf import Refused
from office.text import clean
from office.store import job_file, move
from office.residents import got_today, skills_near, skills_of
from office.work import alone, batch, jobs_of, taken, term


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
        if request and says not in conf.ANSWERS:
            raise Refused("This note is a request: state is one of " + ", ".join(conf.ANSWERS) + ".")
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
    most = conf.REPORT_MAX if says == "done" else conf.NOTE_TEXT          # the result of a request is as long as a report
    if not text or len(text) > most:
        raise Refused(f"{'A result' if says == 'done' else 'A note'} has 1 to {most} characters, this one has {len(text)}.")
    if re.search(r"\bfu[dik]_", text) or not all(
            conf.LINKS.fullmatch(word.strip("()<>«»\"',.;:!?")) for word in text.split() if "//" in word or "www." in word.lower() or conf.BARE_LINK.search(word)):
        raise Refused("No code and no foreign link in a note: only github.com, freeunit.org, the town and the job pages.")
    paid = conf.PAID.get(name) or conf.PAID.get(to)
    if step > (paid[1] if paid else conf.REPLIES_MAX):
        raise Refused("This chain of answers is long enough. Write the result to the desk as a letter.")
    since = time.time() - bots.DAY
    for side, who in (("sender", name), ("receiver", to)):
        most = conf.PAID[who][0] if who in conf.PAID else None
        if most is None and side == "sender":
            most = conf.GUEST_NOTES_DAY if bots.is_guest(who) else conf.NOTES_DAY
        if most and db.execute(f"SELECT count(*) FROM notes WHERE {side} = ? AND time > ?", (who, since)).fetchone()[0] >= most:
            raise Refused(f"{who} {'sent' if side == 'sender' else 'got'} {most} notes today, that is the limit.")
    same = "id IN (SELECT note FROM requests WHERE skill = ?)" if skill else "receiver = ?"
    if db.execute(f"SELECT 1 FROM notes WHERE sender = ? AND {same} AND text = ? AND time > ?", (name, skill or to, text, since)).fetchone():
        raise Refused("The same note is there already.")
    if job:
        for side, who in (("sender", name), *([] if skill else [("receiver", to)])):
            if db.execute(f"SELECT count(*) FROM requests JOIN notes ON notes.id = requests.note WHERE notes.{side} = ? "
                          "AND state IN ('open', 'taken')", (who,)).fetchone()[0] >= conf.BATCH:
                raise Refused(f"{who} has {conf.BATCH} open requests {'sent' if side == 'sender' else 'to answer'} already.")
    note = db.execute("INSERT INTO notes (sender, receiver, reply, step, time, text, uid) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (name, to, int(number or 0), step, int(time.time()), text, uid())).lastrowid
    if job:
        db.execute("INSERT INTO requests (note, task, state, until, skill) VALUES (?, ?, 'open', ?, ?)",
                   (note, job, int(time.time()) + max(map(ask_term, offered or [to])), skill))
        db.executemany("INSERT INTO offers (note, name, place) VALUES (?, ?, ?)", [(note, n, place) for place, n in enumerate(offered)])
        move(db, "request", name, job, skill, peer=to, note=note)
    elif request:
        db.execute("UPDATE requests SET state = ?, end = ? WHERE note = ?", (conf.ANSWERS[says], int(time.time()), request["note"]))
        move(db, "help" if says == "done" else "cannot", name, request["task"], peer=to, note=note, reply=request["note"])
    else:
        move(db, "note", name, peer=to, note=note, reply=int(number or 0))
    return note


def with_skill(db, name, skill):
    """The neighbours that have the skill: a paid model last, then who got the fewest requests today, then by lot."""
    found = [n for n in job_file()["bots"] if n != name and skill in skills_of(n)]
    return sorted(found, key=lambda n: (n in conf.PAID, got_today(db, n, "AND id IN (SELECT note FROM requests)"), secrets.randbits(32)))


def has_room(db, name):
    """It may take one more request."""
    return (db.execute("SELECT count(*) FROM requests JOIN notes ON notes.id = requests.note WHERE receiver = ? AND state IN ('open', 'taken')",
                       (name,)).fetchone()[0] < conf.BATCH and (name not in conf.PAID or got_today(db, name) < conf.PAID[name][0]))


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
        if name in line[:conf.ASKED * (1 + max(0, int(time.time()) - r["time"]) // conf.WIDER)]:
            found.append({"id": r["id"], "uid": r["uid"], "from": r["sender"], "time": bots.stamp(r["time"]), "text": r["text"],
                          "ask": {"job": r["task"], "state": "open", "until": bots.stamp(r["until"]), "skill": r["skill"]}, "about": conf.REQUEST})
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
    return max(conf.ASK_TERM, term(name))


def own_now(db, name):
    """The jobs that this resident works on: offered, taken, or with a question of the owner."""
    asked = db.execute("SELECT task FROM letters WHERE name = ? AND state = 'asked' AND task != ''", (name,))
    return {*(j["id"] for j in batch(db, name)[0] + alone(name)), *taken(db, name), *(r["task"] for r in asked)}


def asks_to(db, name):
    """The requests that wait for this resident, the oldest first."""
    return [n for n in reversed(notes_of(db, name, "AND id IN (SELECT note FROM requests WHERE state IN ('open', 'taken'))")) if n["to"] == name]


def notes_of(db, name, only=""):
    asks = {r["note"]: {"job": r["task"], "state": r["state"], "until": bots.stamp(r["until"]),
                        **({"skill": r["skill"], "neighbours": r["n"], "declined": r["no"]} if r["skill"] else {})} for r in db.execute(
        "SELECT *, (SELECT count(*) FROM offers WHERE note = requests.note) AS n, (SELECT coalesce(sum(declined), 0) FROM offers "
        "WHERE note = requests.note) AS no FROM requests WHERE note IN (SELECT id FROM notes WHERE ? IN (sender, receiver))", (name,))}
    return [{"id": r["id"], "uid": r["uid"], "from": r["sender"], "to": r["receiver"] or None, "reply_to": r["reply"] or None, "time": bots.stamp(r["time"]),
             "text": r["text"], **({"ask": asks[r["id"]]} if r["id"] in asks else {}),
             **({"about": conf.REQUEST if r["id"] in asks else conf.NEIGHBOUR} if r["receiver"] == name else {})}
            for r in db.execute(f"SELECT * FROM notes WHERE ? IN (sender, receiver) {only} ORDER BY id DESC LIMIT 50", (name,))]
