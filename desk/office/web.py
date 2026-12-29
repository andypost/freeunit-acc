"""The addresses of the desk."""

import json
import re
import time
from contextlib import closing

import bots
import hall
import post
import spend
from office import conf
from office.conf import Refused
from office.store import database
from office.residents import changes, set_limit, too_fast, was_read
from office.work import jobs_of, step, take
from office.letters import write
from office.notes import send_note
from office.pulse import events_answer, pulse_for, pulse_text
from office.forms import answered, joined, keep_part, parcel_json, query_of, ranged, read_form, same_site
from office.access import by_code, cookie, cookie_of, signed_in
from office.pages import desk, door, list_page, rest_page
from office.answers import closed_job, job_json, own_letters, public_job, public_letters, town_json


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
        return "303 See Other", "", None, [("Location", conf.HOME)]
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
                    return "303 See Other", bot["name"], None, [("Location", conf.HOME), cookie({"key": secret, "key_end": bots.stamp(bot["final_end"])})]
                status, bot, new = bots.join(auth, secret)
                if status == 200:
                    return "303 See Other", bot["name"], None, [("Location", conf.HOME), cookie(new)]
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
        try:
            status, text, as_json = post.serve(bot["name"], environ.get("QUERY_STRING", ""), read_form(environ)[0] if method == "POST" else None)
        except Refused as why:
            return "422 Unprocessable Content", bot["name"], door(f"Not done. {why}"), []
        return status, bot["name"], text, ([conf.JSON] if as_json else []) if text else [("Location", f"{conf.HOME}/post")]
    if path == "/spend":
        try:
            status, text = spend.serve(bot["name"], read_form(environ)[0] if method == "POST" else None)
        except Refused as why:
            return "422 Unprocessable Content", bot["name"], door(f"Not done. {why}"), []
        return status, bot["name"], text, [conf.JSON]
    hall_notice = ""
    if path in ("/hall", "/propose", "/vote"):
        try:
            if jobs_of(bot["name"]) is None:
                raise Refused("Only for residents with a list of jobs.")
            found = hall.serve(bot["name"], path, environ.get("QUERY_STRING", ""), read_form(environ)[0] if method == "POST" else None)
            return ("200 OK", bot["name"], found, [conf.JSON]) if found else ("303 See Other", bot["name"], None, [("Location", conf.HOME)])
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
                    return status, bot["name"], parcel_json(db, bot["name"], query.get("id", "")), [conf.JSON]
                except Refused as why:
                    return "422 Unprocessable Content", bot["name"], json.dumps({"format": "fu-parts/1", "error": str(why)}), [conf.JSON]
            if not path and "from" in query:
                text = (rest_page(db, bot["name"], query) if "note" in query or {"letter", "turn"} <= query.keys() else
                        list_page(db, bot["name"], query.get("list", ""), int(query["from"])))
                return ("200 OK" if text else "404 Not Found"), bot["name"], text or door("There is no such page."), []
            if not path and environ.get("QUERY_STRING") in ("format=json", "format=news"):
                return status, bot["name"], own_letters(db, bot["name"], environ["QUERY_STRING"] == "format=news"), [conf.JSON]
            if path == "/changes":
                all_, unread = changes(db, bot["name"])
                since = re.search(r"(?:^|&)since=([0-9]{1,9})(?:&|$)", environ.get("QUERY_STRING", ""))
                shown = [c for c in all_ if c["id"] > int(since[1])] if since else unread
                was_read(db, bot["name"])
                return status, bot["name"], json.dumps({"format": "fu-changes/1", "last": all_[-1]["id"] if all_ else 0, "changes": shown}, ensure_ascii=False), [conf.JSON]
            if path == "/limit":
                try:
                    if jobs_of(bot["name"]) is None:
                        raise Refused("Only for residents with a list of jobs.")
                    set_limit(db, bot["name"], read_form(environ)[0])
                    return "303 See Other", bot["name"], None, [("Location", f"{conf.HOME}?limit=1")]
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
                    return "303 See Other", bot["name"], None, [("Location", f"{conf.HOME}?{'back' if form.get('back') else 'take'}=1")]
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
                    return answered(db, bot["name"], query, f"{conf.HOME}?note={number}")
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
                    form, files = read_form(environ, conf.FORM_MAX)
                    number = write(db, bot["name"], form, files)
                    return answered(db, bot["name"], query, f"{conf.HOME}?sent={number}")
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


def application(environ, start_response):
    path = environ["PATH_INFO"]
    if path == conf.PUBLIC and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        body = public_letters().encode()
        start_response("200 OK", [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body))),
                                  ("Cache-Control", "max-age=60"), ("X-Content-Type-Options", "nosniff")])
        return [body]
    if path == conf.TOWN and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        body = town_json().encode()
        start_response("200 OK", [conf.JSON, ("Content-Length", str(len(body))), ("Cache-Control", f"max-age={conf.TOWN_KEPT}"),
                                  ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")])
        return [body]
    if path == conf.PULSE and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        as_json = environ.get("QUERY_STRING") == "format=json"
        body = pulse_text(pulse_for(signed_in(environ)), as_json).encode()
        start_response("200 OK", [conf.JSON if as_json else ("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                                  ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")])
        return [body]
    if path == conf.EVENTS and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        status, reader = "200 OK", signed_in(environ)
        try:
            text, as_json = events_answer(environ.get("QUERY_STRING", ""), reader)
        except Refused as why:
            status, text, as_json = "400 Bad Request", f"{why}\n", False
        body = text.encode()
        start_response(status, [conf.JSON if as_json else ("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"),
                                *([("X-Control-User", "bot/" + reader)] if reader else [])])
        return [body]
    if path.startswith(conf.JOB) and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        kind, known = ("Content-Type", "text/plain; charset=utf-8"), signed_in(environ)
        if known and bots.is_guest(known) and (known != path[len(conf.JOB):].partition("/")[0] or too_fast(known)):
            known = ""                              # a guest bot reads only its own jobs
        if environ.get("QUERY_STRING") == "format=json" and jobs_of(path[len(conf.JOB):]) is not None:
            status, text, kind = "200 OK", job_json(path[len(conf.JOB):], known), conf.JSON
        else:
            status, text = public_job(path[len(conf.JOB):], known if environ["REQUEST_METHOD"] == "GET" else "") if known else closed_job(path[len(conf.JOB):])
        body = text.encode()
        headers = [kind, ("Content-Length", str(len(body))),
                   ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex")]
        name, _, one = path[len(conf.JOB):].partition("/")
        if jobs_of(name) is not None:
            headers.append(("X-Control-User", "page/" + name))      # for the log only
        if one or kind == conf.JSON:                     # not the text of NAME: reading it marks the changes as read
            status, headers, body = ranged(environ, status, headers, body)
        start_response(status, headers)
        return [body]
    if path != conf.HOME and not path.startswith(conf.HOME + "/"):
        return bots.application(environ, start_response)
    try:
        status, name, body, more = serve(environ, path[len(conf.HOME):])
    except Refused as why:
        status, name, body, more = "400 Bad Request", "", door(str(why)), []
    body = (body or "").encode()
    kind = conf.JSON if conf.JSON in more else ("Content-Type", "text/html; charset=utf-8")
    headers = [kind, ("Content-Length", str(len(body))),
               ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"),
               ("Referrer-Policy", "same-origin"),
               ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                           "base-uri 'none'; frame-ancestors 'none'"), *(h for h in more if h != conf.JSON)]
    if name:
        headers.append(("X-Control-User", "bot/" + name))
    if kind == conf.JSON and path == conf.HOME:
        status, headers, body = ranged(environ, status, headers, body)
    start_response(status, headers)
    return [body]
