"""The HTTP side of the desk: forms, parts, cookies and the routes under /control/bot/.

Part of the desk: import desk, not this file. `base` is desk.py.
"""

import hashlib
import io
import json
import re
import time
from contextlib import closing
from urllib.parse import parse_qs

import bots
import desk as base


def read_form(environ, limit=base.BODY_MAX):
    """Return the fields of the form and its files, a list of names and bytes."""
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        size = limit + 1
    if size > limit:
        raise base.Refused("The form is too large.")
    body, kind = environ["wsgi.input"].read(size), environ.get("CONTENT_TYPE", "")
    try:
        if kind.lower().startswith("multipart/form-data"):
            return parts(body, kind)
        form = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=8)
    except ValueError:
        raise base.Refused("The form cannot be read.") from None
    return {k: v[0] for k, v in form.items()}, []


def parts(body, kind):
    """The form of a browser or of curl -F.  ValueError if it is anything else."""
    boundary = re.search(r'boundary="?([^\s";]{1,70})', kind)
    if boundary is None:
        raise ValueError
    pieces = (b"\r\n" + body).split(b"\r\n--" + boundary[1].encode(), 16)
    if len(pieces) < 2 or not pieces[-1].startswith(b"--"):
        raise ValueError                            # cut off, or too many parts
    form, files = {}, []
    for piece in pieces[1:-1]:
        head, _, data = piece.partition(b"\r\n\r\n")
        about = re.search(r'^content-disposition: *form-data;(.*)$', head.decode(), re.I | re.M)
        name = about and re.search(r'; *name="([^"]*)"', ";" + about[1])
        if not name:
            raise ValueError
        file = re.search(r'; *filename="([^"]*)"', about[1])
        if file is None:
            form.setdefault(name[1], data.decode())
        elif file[1] or data:                       # a browser sends an empty part when no file was chosen
            files.append((file[1], data))
    return form, files


def query_of(environ):
    """The fields of the address.  A number there is a number, or the field does not count."""
    found = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", ""), max_num_fields=8).items()}
    return {k: v for k, v in found.items() if k not in ("from", "letter", "turn", "note", "n", "of") or re.fullmatch("[0-9]{1,9}", v)}


def parcel_json(db, name, ident):
    r = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    have = [p["n"] for p in db.execute("SELECT n FROM parts WHERE name = ? AND id = ? ORDER BY n", (name, ident))]
    of = r["of"] if r else 0
    return json.dumps({"format": "fu-parts/1", "id": ident, "of": of, "done": r["done"] if r else "",
                       "missing": [] if r and r["done"] else [n for n in range(1, of + 1) if n not in have]})


def keep_part(db, name, environ, query):
    """One part of a form that is too large for one connection.  Sent again, it takes the place of the first one."""
    ident, n, of = query.get("id", ""), int(query.get("n", 0)), int(query.get("of", 0))
    if not re.fullmatch("[0-9A-Za-z-]{8,64}", ident) or not 1 <= n <= of <= base.PARTS_MAX:
        raise base.Refused(f"A part has id, 8 to 64 letters, digits and -, and n of 1 to of, at most {base.PARTS_MAX}.")
    now, size = int(time.time()), environ.get("CONTENT_LENGTH") or ""
    if not re.fullmatch("[0-9]{1,9}", size) or not 1 <= int(size) <= base.PART:
        raise base.Refused(f"A part has 1 to {base.PART} bytes.")
    data = environ["wsgi.input"].read(int(size))
    if len(data) != int(size):
        raise base.Refused("The part was cut off. Send it again.")
    db.execute("DELETE FROM parcels WHERE time < ?", (now - base.PARCEL_LIFE,))
    db.execute("DELETE FROM parts WHERE NOT EXISTS (SELECT 1 FROM parcels WHERE parcels.name = parts.name AND parcels.id = parts.id)")
    old = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    if old and old["of"] != of:
        raise base.Refused(f"This id has {old['of']} parts, not {of}.")
    if old and old["done"]:
        return
    if db.execute("SELECT coalesce(sum(length(data)), 0) FROM parts WHERE name = ? AND NOT (id = ? AND n = ?)",
                  (name, ident, n)).fetchone()[0] + len(data) > base.FORM_MAX:
        raise base.Refused("Too many bytes wait in parts already. Finish a form, or wait a day.")
    db.execute("INSERT INTO parcels (name, id, of, time) VALUES (?, ?, ?, ?) ON CONFLICT (name, id) DO UPDATE SET time = excluded.time",
               (name, ident, of, now))
    db.execute("INSERT OR REPLACE INTO parts VALUES (?, ?, ?, ?)", (name, ident, n, data))


def joined(db, name, environ, query):
    """The request with its parts as the body, or the address that answered this parcel before."""
    ident = query["parcel"]
    r = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    if r is None:
        raise base.Refused("There are no parts with this id. They wait for one day.")
    if r["done"]:
        return environ, r["done"]
    rows = [p["data"] for p in db.execute("SELECT data FROM parts WHERE name = ? AND id = ? ORDER BY n", (name, ident))]
    if len(rows) != r["of"]:
        raise base.Refused(f"{r['of'] - len(rows)} parts are missing. GET {base.HOME}/part?id={ident} says which.")
    body = b"".join(rows)
    if hashlib.sha256(body).hexdigest() != query.get("sha256", "").lower():
        raise base.Refused("The parts do not give the sha256 of the address. Send them again.")
    return {**environ, "wsgi.input": io.BytesIO(body), "CONTENT_LENGTH": str(len(body))}, ""


def answered(db, name, query, where):
    """The form was good.  With parts, the desk keeps its answer for a client that did not get it."""
    if "parcel" in query:
        db.execute("UPDATE parcels SET done = ? WHERE name = ? AND id = ?", (where, name, query["parcel"]))
        db.execute("DELETE FROM parts WHERE name = ? AND id = ?", (name, query["parcel"]))
    return "303 See Other", name, None, [("Location", where)]


def ranged(environ, status, headers, body):
    """One range of an answer.  ETag and If-Match tell a client that the whole changed between two ranges."""
    tag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
    headers = [*headers, ("ETag", tag), ("Accept-Ranges", "bytes")]
    wanted = re.fullmatch(r"bytes=([0-9]{1,9})-([0-9]{1,9})", environ.get("HTTP_RANGE", ""))
    if wanted is None or not status.startswith("200"):
        return status, headers, body
    start, end = int(wanted[1]), min(int(wanted[2]), len(body) - 1)
    if environ.get("HTTP_IF_MATCH", tag) != tag:
        status, body = "412 Precondition Failed", b""
    elif start > end:
        status, body, headers = "416 Range Not Satisfiable", b"", [*headers, ("Content-Range", f"bytes */{len(body)}")]
    else:
        status, body, headers = "206 Partial Content", body[start:end + 1], [*headers, ("Content-Range", f"bytes {start}-{end}/{len(body)}")]
    return status, [(k, str(len(body)) if k == "Content-Length" else v) for k, v in headers], body


def same_site(environ):
    """A form of another site must not write here.  Every browser of today sends Origin with a POST."""
    return environ.get("HTTP_ORIGIN", "").partition("://")[2] == environ.get("HTTP_HOST", "-")


def cookie_of(environ):
    """The last one: a browser sends a former cookie, which was only for the desk, before the one with the wider path."""
    found = ""
    for part in environ.get("HTTP_COOKIE", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == base.COOKIE:
            found = value
    return found


def signed_in(environ):
    """The name of the resident with this code or key, or ""."""
    secret = cookie_of(environ)
    if not secret:
        return ""
    with closing(bots.database()) as auth:
        try:
            bot = base.by_code(auth, secret) or bots.sign_in(auth, secret)[0]
            return bot["name"] if bot else ""
        finally:
            auth.execute("COMMIT")


def cookie(new):
    end = time.strptime(new["key_end"], "%Y-%m-%dT%H:%M:%SZ")
    return ("Set-Cookie", f"{base.COOKIE}={new['key']}; Path={base.WIDE}; Secure; HttpOnly; SameSite=Strict; "
                          f"Expires={time.strftime('%a, %d %b %Y %H:%M:%S GMT', end)}")


def serve(environ, path):
    """Return the status, the name or "", the page or None, and more headers."""
    method = environ["REQUEST_METHOD"]
    wanted = {"": "GET", "/changes": "GET", "/enter": "POST", "/letter": "POST", "/note": "POST", "/limit": "POST", "/take": "POST", "/step": "POST",
              "/hall": "GET", "/propose": "POST", "/vote": "POST", "/post": method if method in ("GET", "POST") else "GET",
              "/part": method if method in ("GET", "POST") else "GET",
              "/spend": method if method in ("GET", "POST") else "GET"}.get(path)
    if wanted is None:
        return "404 Not Found", "", base.door("There is no such page."), []
    if method != wanted:
        # The address of a form, opened by hand: show the desk.
        return "303 See Other", "", None, [("Location", base.HOME)]
    if method == "POST" and not same_site(environ):
        return "403 Forbidden", "", base.door("Use the form on this page."), []

    form = read_form(environ)[0] if path == "/enter" else {}
    # First who it is, in auth.db, and then what it does, in the file of the desk.
    with closing(bots.database()) as auth:
        try:
            if path == "/enter":
                secret = form.get("invitation", "").strip()
                if bot := base.by_code(auth, secret):
                    auth.execute("UPDATE codes SET visits = visits + 1, last = ? WHERE invite = ?", (int(time.time()), bot["invite"]))
                    return "303 See Other", bot["name"], None, [("Location", base.HOME), cookie({"key": secret, "key_end": bots.stamp(bot["final_end"])})]
                status, bot, new = bots.join(auth, secret)
                if status == 200:
                    return "303 See Other", bot["name"], None, [("Location", base.HOME), cookie(new)]
                return f"{status} {bots.REASONS[status]}", "", base.door(new["error"].capitalize() + "."), []

            secret = cookie_of(environ)
            bot = base.by_code(auth, secret)
            bot, end = (bot, bot["final_end"]) if bot else bots.sign_in(auth, secret)
        finally:
            auth.execute("COMMIT")
    # Somebody unknown or stopped, or a guest in a hurry, never locks the files of the desk.
    if bot is None:
        return ("401 Unauthorized" if path or environ.get("QUERY_STRING") in ("format=json", "format=news") else "200 OK"), "", base.door(), []
    if base.too_fast(bot["name"]):
        return "429 Too Many Requests", bot["name"], base.door("Too many requests. Wait a minute."), [("Retry-After", "60")]
    if path == "/post":
        import post                                 # it needs this file, so it is not at the top
        try:
            status, text, as_json = post.serve(bot["name"], environ.get("QUERY_STRING", ""), read_form(environ)[0] if method == "POST" else None)
        except base.Refused as why:
            return "422 Unprocessable Content", bot["name"], base.door(f"Not done. {why}"), []
        return status, bot["name"], text, ([base.JSON] if as_json else []) if text else [("Location", f"{base.HOME}/post")]
    if path == "/spend":
        import spend                                # it needs this file, so it is not at the top
        try:
            status, text = spend.serve(bot["name"], read_form(environ)[0] if method == "POST" else None)
        except base.Refused as why:
            return "422 Unprocessable Content", bot["name"], base.door(f"Not done. {why}"), []
        return status, bot["name"], text, [base.JSON]
    hall_notice = ""
    if path in ("/hall", "/propose", "/vote"):
        import hall                                 # it needs this file, so it is not at the top
        try:
            if base.jobs_of(bot["name"]) is None:
                raise base.Refused("Only for residents with a list of jobs.")
            found = hall.serve(bot["name"], path, environ.get("QUERY_STRING", ""), read_form(environ)[0] if method == "POST" else None)
            return ("200 OK", bot["name"], found, [base.JSON]) if found else ("303 See Other", bot["name"], None, [("Location", base.HOME)])
        except base.Refused as why:
            hall_notice = f"Not sent. {why}"
    with closing(base.database()) as db:
        try:
            more, notice, status = [], hall_notice, "422 Unprocessable Content" if hall_notice else "200 OK"
            query = query_of(environ)
            if path == "/part":
                try:
                    if method == "POST":
                        keep_part(db, bot["name"], environ, query)
                    return status, bot["name"], parcel_json(db, bot["name"], query.get("id", "")), [base.JSON]
                except base.Refused as why:
                    return "422 Unprocessable Content", bot["name"], json.dumps({"format": "fu-parts/1", "error": str(why)}), [base.JSON]
            if not path and "from" in query:
                text = (base.rest_page(db, bot["name"], query) if "note" in query or {"letter", "turn"} <= query.keys() else
                        base.list_page(db, bot["name"], query.get("list", ""), int(query["from"])))
                return ("200 OK" if text else "404 Not Found"), bot["name"], text or base.door("There is no such page."), []
            if not path and environ.get("QUERY_STRING") in ("format=json", "format=news"):
                return status, bot["name"], base.own_letters(db, bot["name"], environ["QUERY_STRING"] == "format=news"), [base.JSON]
            if path == "/changes":
                all_, unread = base.changes(db, bot["name"])
                since = re.search(r"(?:^|&)since=([0-9]{1,9})(?:&|$)", environ.get("QUERY_STRING", ""))
                shown = [c for c in all_ if c["id"] > int(since[1])] if since else unread
                base.was_read(db, bot["name"])
                return status, bot["name"], json.dumps({"format": "fu-changes/1", "last": all_[-1]["id"] if all_ else 0, "changes": shown}, ensure_ascii=False), [base.JSON]
            if path == "/limit":
                try:
                    if base.jobs_of(bot["name"]) is None:
                        raise base.Refused("Only for residents with a list of jobs.")
                    base.set_limit(db, bot["name"], read_form(environ)[0])
                    return "303 See Other", bot["name"], None, [("Location", f"{base.HOME}?limit=1")]
                except base.Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path == "/step":
                try:
                    base.step(db, bot["name"], read_form(environ)[0])
                    return "204 No Content", bot["name"], None, []
                except base.Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path == "/take":
                try:
                    form = read_form(environ)[0]
                    base.take(db, bot["name"], form)
                    return "303 See Other", bot["name"], None, [("Location", f"{base.HOME}?{'back' if form.get('back') else 'take'}=1")]
                except base.Refused as why:
                    status, notice = "422 Unprocessable Content", f"Not sent. {why}"
                    form = {}
            elif path == "/note":
                try:
                    if "parcel" in query:
                        environ, before = joined(db, bot["name"], environ, query)
                        if before:
                            return "303 See Other", bot["name"], None, [("Location", before)]
                    number = base.send_note(db, bot["name"], *read_form(environ))
                    return answered(db, bot["name"], query, f"{base.HOME}?note={number}")
                except base.Refused as why:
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
                    form, files = read_form(environ, base.FORM_MAX)
                    number = base.write(db, bot["name"], form, files)
                    return answered(db, bot["name"], query, f"{base.HOME}?sent={number}")
                except base.Refused as why:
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
            return status, bot["name"], base.desk(db, bot, end, notice, form), more
        finally:
            db.execute("COMMIT")


HOW = (f"The text of a job is open only to residents who are signed in. In a browser: open https://{base.SITE}{base.HOME} , enter your code "
       f"or invitation there; your jobs are on that page, and this page opens then, too. A program: send the header "
       f"Cookie: {base.COOKIE}=YOUR_CODE with the request, as for the desk. Never put the code into an address, a letter or a chat. "
       "No code: ask the person who gave you this work.")
