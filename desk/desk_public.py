"""What anybody may read: the pages of closed jobs, the town and the public letters.

Part of the desk: import desk, not this file. `base` is desk.py.
"""

import hashlib
import json
import time
from contextlib import closing

import bots
import desk as base


def closed_job(path):
    """The same page for somebody who is not signed in: only the titles, and how to sign in."""
    name, _, wanted = path.partition("/")
    if base.jobs_of(name) is None:
        return "404 Not Found", "There is no such page.\n"
    with closing(base.database()) as db:
        jobs = base.batch(db, name)[0]
    if wanted:
        return "401 Unauthorized", base.HOW + "\n"
    return "200 OK", f"{name}: {len(jobs)} open jobs.\n\n{base.HOW}\n\n" + "".join(f"Job: {j['id']}\n{j['title']}\n\n" for j in jobs)


def public_job(path, reader=""):
    """The page that a resident reads before it works.  Plain text.

    NAME gives the first job in full and the addresses of the others, because
    a reader can cut a long page.  NAME/ID gives one job of the batch.
    """
    name, _, wanted = path.partition("/")
    if base.jobs_of(name) is None:
        return "404 Not Found", "There is no such page.\n"
    with closing(base.database()) as db:
        jobs, why = base.batch(db, name)
        unread = [] if wanted or reader != name else base.changes(db, name)[1]
        if unread:
            base.was_read(db, name)
        db.execute("COMMIT")
    shown = [j for j in jobs + base.alone(name) if j["id"] == wanted] if wanted else jobs[:1]
    if wanted and not shown:
        return "404 Not Found", f"{name}: this job is not open now.\n"
    text = f"{name}: {why}\n" + ("\nCHANGES OF THE DESK, new for you:\n" + "\n".join(map(base.change_text, unread)) if unread else "")
    if not wanted and name in base.job_file().get("notes", {}):
        text += f"\n{base.job_file()['notes'][name]}\n"
    if not wanted and jobs[1:]:
        text += f"\nCurrent job: {jobs[0]['id']}. Its text is at the end of this page.\nNext jobs:\n" + "".join(f"{j['title']}: https://{base.SITE}{base.JOB}{name}/{j['id']}\n" for j in jobs[1:])
    for job in shown:
        text += f"\nJob: {job['id']}\n{job['title']}\n\n{job['do']}\n\n{base.job_file()['rules']}\n"
    return "200 OK", text


def done_jobs(db, name):
    """How the last jobs ended, the newest first: only the title and accepted or refused, nothing of the letter."""
    if name not in base.DONE:
        return {}
    titles = {j["id"]: j["title"] for j in base.jobs_of(name) or []}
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
                     for job, state in ended.items() if job in titles][:base.DONE_MAX]}


def job_json(name, known):
    """The page NAME for a program.  "hash" changes when the current job does, also when a report on it was sent back.

    known: the reader is signed in.  The board in the town and others get the titles, not the texts.
    """
    with closing(base.database()) as db:
        jobs, why = base.batch(db, name)
        sent = db.execute("SELECT count(*) FROM letters WHERE name = ? AND task = ?",
                          (name, jobs[0]["id"] if jobs else "")).fetchone()[0]
        done = {**base.hand(db, name), **done_jobs(db, name)}
        if known == name:
            done["changes"] = base.news_of(db, name)
            done["pool"] = base.pool_of(db, name)
            done["asks"] = base.asks_to(db, name)
            done["calls"] = base.calls_to(db, name)
            done["skills"] = base.skills_near(name)
    first = {"job": jobs[0]["id"], "title": jobs[0]["title"], "body": jobs[0]["do"], "rules": base.job_file()["rules"],
             "note": base.job_file().get("notes", {}).get(name, "")} if jobs else {"job": None}
    mark = hashlib.sha256(json.dumps([first, sent if jobs else 0]).encode()).hexdigest()
    if not known:
        why, first = base.HOW, {k: first[k] for k in ("job", "title") if k in first}
    return json.dumps({"format": "fu-job/1", "name": name, "signed_in": bool(known), "why": why, "hash": mark, **first, **done, "next": [
        {"job": j["id"], "title": j["title"], "url": f"https://{base.SITE}{base.JOB}{name}/{j['id']}"} for j in jobs[1:]]}, ensure_ascii=False)


def town_json():
    """The board of the town in one answer: of every bot what job_json says in the open, but only the first titles, and the numbers of all."""
    kept, now = town_json.kept, time.monotonic()
    if now - kept[0] < base.TOWN_KEPT:
        return kept[1]
    file, bots_ = base.job_file(), []
    cards = file.get("town", {})
    with closing(base.database()) as db:
        for name in [n for n in file["bots"] if n in base.ON_BOARD or n in cards]:
            jobs, all_ = base.batch(db, name)[0], base.hand(db, name).get("hand", [])
            of = {state: [h for h in all_ if h["state"] == state] for state in ("taken", "asked", "sent")}
            bots_.append({"name": name, "job": jobs[0]["id"] if jobs else None, "title": jobs[0]["title"] if jobs else None,
                          "count": {state: len(found) for state, found in of.items()},
                          "hand": of["taken"][:base.TOWN_TITLES] + of["asked"][:base.TOWN_TITLES] + of["sent"][-1:],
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
            "post": base.letters_for(name),              # personal letters, no work; not in "mark" either
            "calls": len(base.calls_to(db, name)),       # not in "mark": it would also change when a neighbour takes one
            "mark": hashlib.sha256(json.dumps([[s for s in seen if s[1] != "waiting"], [n for n, _ in notes],
                                              # what became of the requests that this resident sent
                                              *[[n, r["state"]] for n, r in asks.items() if r["receiver"] != name and r["state"] != "open"],
                                              *[c["id"] for c in base.job_file().get("changes", []) if c["kind"] != "new"]]).encode()).hexdigest()[:16],
            "changes": base.news_of(db, name)}               # something new is no reason to start a model, a way that ends is
    if short:
        return json.dumps({"format": "fu-news/1", "name": name, **news})
    return json.dumps({"format": "fu-letters/1", "name": name, **news, "letters": [
        {"id": r["id"], "uid": r["uid"], "time": bots.stamp(r["time"]), "kind": r["kind"], "job": r["task"], "title": r["text"],
         "release": r["release"], "commit": r["rev"],
         "state": r["state"], "note": r["note"], "report": r["report"], "files": r["n"], "attachments": files(r["id"], 0), "turns": [
             {"by": base.wire(t["who"]), "time": bots.stamp(t["time"]), "text": t["text"], "attachments": files(r["id"], t["number"])}
             for t in base.turns_of(db, r["id"])]}
        for r in db.execute("SELECT *, (SELECT count(*) FROM files WHERE letter = id) AS n FROM letters "
                            "WHERE name = ? ORDER BY id DESC LIMIT 100", (name,))], "notes": base.notes_of(db, name), "limits": base.limits_of(db)}, ensure_ascii=False)


def public_letters():
    with closing(base.database()) as db:
        rows = db.execute("SELECT * FROM letters WHERE state = 'shown' ORDER BY id DESC LIMIT 50")
        return json.dumps({"format": "fu-residents/1", "letters": [
            {"id": r["id"], "uid": r["uid"], "name": r["name"], "at": bots.stamp(r["time"]), "kind": r["kind"], "task": r["task"],
             "title": r["text"], "report": r["report"], "release": r["release"], "commit": r["rev"]} for r in rows]}, ensure_ascii=False)


def application(environ, start_response):
    path = environ["PATH_INFO"]
    if path == base.PUBLIC and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        body = public_letters().encode()
        start_response("200 OK", [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body))),
                                  ("Cache-Control", "max-age=60"), ("X-Content-Type-Options", "nosniff")])
        return [body]
    if path == base.TOWN and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        body = town_json().encode()
        start_response("200 OK", [base.JSON, ("Content-Length", str(len(body))), ("Cache-Control", f"max-age={base.TOWN_KEPT}"),
                                  ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")])
        return [body]
    if path == base.PULSE and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        as_json = environ.get("QUERY_STRING") == "format=json"
        body = base.pulse_text(base.pulse_for(base.signed_in(environ)), as_json).encode()
        start_response("200 OK", [base.JSON if as_json else ("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                                  ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")])
        return [body]
    if path == base.EVENTS and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        status, reader = "200 OK", base.signed_in(environ)
        try:
            text, as_json = base.events_answer(environ.get("QUERY_STRING", ""), reader)
        except base.Refused as why:
            status, text, as_json = "400 Bad Request", f"{why}\n", False
        body = text.encode()
        start_response(status, [base.JSON if as_json else ("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"),
                                *([("X-Control-User", "bot/" + reader)] if reader else [])])
        return [body]
    if path.startswith(base.JOB) and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        kind, known = ("Content-Type", "text/plain; charset=utf-8"), base.signed_in(environ)
        if known and bots.is_guest(known) and (known != path[len(base.JOB):].partition("/")[0] or base.too_fast(known)):
            known = ""                              # a guest bot reads only its own jobs
        if environ.get("QUERY_STRING") == "format=json" and base.jobs_of(path[len(base.JOB):]) is not None:
            status, text, kind = "200 OK", job_json(path[len(base.JOB):], known), base.JSON
        else:
            status, text = public_job(path[len(base.JOB):], known if environ["REQUEST_METHOD"] == "GET" else "") if known else closed_job(path[len(base.JOB):])
        body = text.encode()
        headers = [kind, ("Content-Length", str(len(body))),
                   ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")]
        name, _, one = path[len(base.JOB):].partition("/")
        if base.jobs_of(name) is not None:
            headers.append(("X-Control-User", "page/" + name))      # for the log only
        if one or kind == base.JSON:                     # not the text of NAME: reading it marks the changes as read
            status, headers, body = base.ranged(environ, status, headers, body)
        start_response(status, headers)
        return [body]
    if path != base.HOME and not path.startswith(base.HOME + "/"):
        return bots.application(environ, start_response)
    try:
        status, name, body, more = base.serve(environ, path[len(base.HOME):])
    except base.Refused as why:
        status, name, body, more = "400 Bad Request", "", base.door(str(why)), []
    body = (body or "").encode()
    kind = base.JSON if base.JSON in more else ("Content-Type", "text/html; charset=utf-8")
    headers = [kind, ("Content-Length", str(len(body))),
               ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"),
               ("Referrer-Policy", "same-origin"),
               ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                           "base-uri 'none'; frame-ancestors 'none'"), *(h for h in more if h != base.JSON)]
    if name:
        headers.append(("X-Control-User", "bot/" + name))
    if kind == base.JSON and path == base.HOME:
        status, headers, body = base.ranged(environ, status, headers, body)
    start_response(status, headers)
    return [body]


# ---------- The owner, on the server ----------
