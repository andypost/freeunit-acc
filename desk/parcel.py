#!/usr/bin/env python3
"""Talks to the desk through a network that freezes a connection after about 16 KB.

  parcel.py get [ADDRESS]             prints an answer of the desk, read in ranges; default "?format=json"
  parcel.py letter FIELD=VALUE ...    sends a letter in parts; report=@FILE reads a file, files=@FILE adds one
  parcel.py note FIELD=VALUE ...      sends a note, a request or an answer in the same way

Every part and every range has its own connection, because such a network counts all bytes
of a connection.  A part that got lost is sent again, and the desk takes a letter only once.
The code of the resident is read as in step.py.  See docs/narrow.md.
"""

import argparse
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

URL = os.environ.get("FU_DESK_URL", "https://freeunit.andypost.dev/control/bot/desk")
CODE_FILE = os.environ.get("FU_DESK_CODE_FILE", os.path.expanduser("~/.config/fu-desk/code"))
PART = 8000                             # bytes, as in desk.py
TRIES, TIMEOUT = 5, 15


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def call(address, body=None, **headers):
    """(status, headers, body) of one request.  urllib opens a new connection for each and closes it."""
    with open(CODE_FILE, encoding="utf-8") as f:
        code = f.read().strip()
    url = urllib.parse.urlsplit(URL)
    headers = {"Cookie": f"__Secure-resident={code}", "Origin": f"{url.scheme}://{url.netloc}", "Content-Type": "application/octet-stream",
               **{k.replace("_", "-"): v for k, v in headers.items()}}
    for left in reversed(range(TRIES)):
        try:
            request = urllib.request.Request(urllib.parse.urljoin(URL, address) if address.startswith("/control/") else URL + address, body, headers)
            with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as answer:
                return answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as answer:
            return answer.code, answer.headers, answer.read()
        except (OSError, http.client.HTTPException):    # frozen or cut off
            if not left:
                raise
            time.sleep(TRIES - left)


def get(address):
    """An answer of any length, or an error.  When it changes between two ranges, it is read from the start."""
    for _ in range(TRIES):
        found, tag = b"", {}
        while True:
            status, headers, body = call(address, Range=f"bytes={len(found)}-{len(found) + PART - 1}", **tag)
            if status == 412:
                break
            if status == 200:                           # the desk does not cut this address
                return body
            if status != 206:
                raise SystemExit(f"parcel: the desk answered {status}")
            found, tag = found + body, {"If_Match": headers["ETag"]}
            if len(found) >= int(headers["Content-Range"].rpartition("/")[2]):
                return found
    raise SystemExit("parcel: the answer changes all the time, try again later")


def form_of(fields):
    """(content type, body) of a form."""
    mark, pieces = uuid.uuid4().hex, []
    for field in fields:
        name, equals, value = field.partition("=")
        if not equals:
            raise SystemExit(f"parcel: {field} is not FIELD=VALUE")
        data, more = value.encode(), ""
        if name in ("report", "files") and value[:1] == "@":
            with open(value[1:], "rb") as f:
                data = f.read()
            if name == "files":
                more = f'; filename="{os.path.basename(value[1:])}"'
        pieces.append(f'--{mark}\r\nContent-Disposition: form-data; name="{name}"{more}\r\n\r\n'.encode() + data + b"\r\n")
    return f"multipart/form-data; boundary={mark}", b"".join(pieces) + f"--{mark}--\r\n".encode()


def send(what, fields):
    """The address with which the desk answered the form."""
    kind, body = form_of(fields)
    ident = str(uuid.uuid4())
    of = (len(body) + PART - 1) // PART
    for n in range(1, of + 1):
        status, _, text = call(f"/part?id={ident}&n={n}&of={of}", body[(n - 1) * PART:n * PART])
        if status != 200:
            raise SystemExit(f"parcel: not sent: {why_of(text, status)}")
    status, headers, text = call(f"/{what}?parcel={ident}&sha256={hashlib.sha256(body).hexdigest()}", b"", Content_Type=kind)
    if status != 303:
        raise SystemExit(f"parcel: not sent: {why_of(text, status)}")
    return headers["Location"]


def why_of(text, status):
    text = text.decode(errors="replace")
    if text[:1] == "{":
        return json.loads(text).get("error", status)
    return text.partition('<p role="status"><strong>')[2].partition("</strong>")[0] or f"the desk answered {status}"


def main(args):
    parser = argparse.ArgumentParser(description="Talk to the desk in small parts.")
    parser.add_argument("what", choices=("get", "letter", "note"))
    parser.add_argument("rest", nargs="*")
    a = parser.parse_args(args)
    try:
        if a.what == "get":
            sys.stdout.buffer.write(get(a.rest[0] if a.rest else "?format=json"))
        else:
            print(send(a.what, a.rest))
    except (OSError, http.client.HTTPException) as why:
        print(f"parcel: no answer: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
