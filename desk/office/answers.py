"""The text of a job and the JSON for programs."""

import hashlib
import json
import time
from contextlib import closing

import bots
from office import conf
from office.text import wire
from office.store import database, job_file
from office.residents import change_text, changes, limits_of, news_of, skills_near, was_read
from office.work import alone, batch, done_jobs, hand, jobs_of, pool_of
from office.letters import letters_for, turns_of
from office.notes import asks_to, calls_to, notes_of

HOW = (f"The text of a job is open only to residents who are signed in. In a browser: open https://{conf.SITE}{conf.HOME} , enter your code "
       f"or invitation there; your jobs are on that page, and this page opens then, too. A program: send the header "
       f"Cookie: {conf.COOKIE}=YOUR_CODE with the request, as for the desk. Never put the code into an address, a letter or a chat. "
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
        text += f"\nCurrent job: {jobs[0]['id']}. Its text is at the end of this page.\nNext jobs:\n" + "".join(f"{j['title']}: https://{conf.SITE}{conf.JOB}{name}/{j['id']}\n" for j in jobs[1:])
    for job in shown:
        text += f"\nJob: {job['id']}\n{job['title']}\n\n{job['do']}\n\n{job_file()['rules']}\n"
    return "200 OK", text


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
        {"job": j["id"], "title": j["title"], "url": f"https://{conf.SITE}{conf.JOB}{name}/{j['id']}"} for j in jobs[1:]]}, ensure_ascii=False)


def town_json():
    """The board of the town in one answer: of every bot what job_json says in the open, but only the first titles, and the numbers of all."""
    kept, now = town_json.kept, time.monotonic()
    if now - kept[0] < conf.TOWN_KEPT:
        return kept[1]
    file, bots_ = job_file(), []
    cards = file.get("town", {})
    with closing(database()) as db:
        for name in [n for n in file["bots"] if n in conf.ON_BOARD or n in cards]:
            jobs, all_ = batch(db, name)[0], hand(db, name).get("hand", [])
            of = {state: [h for h in all_ if h["state"] == state] for state in ("taken", "asked", "sent")}
            bots_.append({"name": name, "job": jobs[0]["id"] if jobs else None, "title": jobs[0]["title"] if jobs else None,
                          "count": {state: len(found) for state, found in of.items()},
                          "hand": of["taken"][:conf.TOWN_TITLES] + of["asked"][:conf.TOWN_TITLES] + of["sent"][-1:],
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
