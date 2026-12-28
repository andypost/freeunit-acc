"""What comes in with a request, whole or in parts, and an answer in ranges."""

import hashlib
import io
import json
import re
import time
from urllib.parse import parse_qs

from office import conf
from office.conf import Refused


def read_form(environ, limit=conf.BODY_MAX):
    """Return the fields of the form and its files, a list of names and bytes."""
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        size = limit + 1
    if size > limit:
        raise Refused("The form is too large.")
    body, kind = environ["wsgi.input"].read(size), environ.get("CONTENT_TYPE", "")
    try:
        if kind.lower().startswith("multipart/form-data"):
            return parts(body, kind)
        form = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=8)
    except ValueError:
        raise Refused("The form cannot be read.") from None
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
    if not re.fullmatch("[0-9A-Za-z-]{8,64}", ident) or not 1 <= n <= of <= conf.PARTS_MAX:
        raise Refused(f"A part has id, 8 to 64 letters, digits and -, and n of 1 to of, at most {conf.PARTS_MAX}.")
    now, size = int(time.time()), environ.get("CONTENT_LENGTH") or ""
    if not re.fullmatch("[0-9]{1,9}", size) or not 1 <= int(size) <= conf.PART:
        raise Refused(f"A part has 1 to {conf.PART} bytes.")
    data = environ["wsgi.input"].read(int(size))
    if len(data) != int(size):
        raise Refused("The part was cut off. Send it again.")
    db.execute("DELETE FROM parcels WHERE time < ?", (now - conf.PARCEL_LIFE,))
    db.execute("DELETE FROM parts WHERE NOT EXISTS (SELECT 1 FROM parcels WHERE parcels.name = parts.name AND parcels.id = parts.id)")
    old = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    if old and old["of"] != of:
        raise Refused(f"This id has {old['of']} parts, not {of}.")
    if old and old["done"]:
        return
    if db.execute("SELECT coalesce(sum(length(data)), 0) FROM parts WHERE name = ? AND NOT (id = ? AND n = ?)",
                  (name, ident, n)).fetchone()[0] + len(data) > conf.FORM_MAX:
        raise Refused("Too many bytes wait in parts already. Finish a form, or wait a day.")
    db.execute("INSERT INTO parcels (name, id, of, time) VALUES (?, ?, ?, ?) ON CONFLICT (name, id) DO UPDATE SET time = excluded.time",
               (name, ident, of, now))
    db.execute("INSERT OR REPLACE INTO parts VALUES (?, ?, ?, ?)", (name, ident, n, data))


def joined(db, name, environ, query):
    """The request with its parts as the body, or the address that answered this parcel before."""
    ident = query["parcel"]
    r = db.execute("SELECT * FROM parcels WHERE name = ? AND id = ?", (name, ident)).fetchone()
    if r is None:
        raise Refused("There are no parts with this id. They wait for one day.")
    if r["done"]:
        return environ, r["done"]
    rows = [p["data"] for p in db.execute("SELECT data FROM parts WHERE name = ? AND id = ? ORDER BY n", (name, ident))]
    if len(rows) != r["of"]:
        raise Refused(f"{r['of'] - len(rows)} parts are missing. GET {conf.HOME}/part?id={ident} says which.")
    body = b"".join(rows)
    if hashlib.sha256(body).hexdigest() != query.get("sha256", "").lower():
        raise Refused("The parts do not give the sha256 of the address. Send them again.")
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
