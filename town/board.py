"""What the town knows about its sites that are open to the internet, format fu-share/1.

  curl http://127.0.0.1:8216/shares
  curl 'http://127.0.0.1:8216/shares?format=json'

An application of FreeUnit, only for this computer.  It reads the files that the holders of
the tunnels write (tunnel.py).  Silence is `nodata`, never `open`.
"""

import calendar
import json
import os
import re
import time

FIELDS = ("name", "type", "state", "tunnel", "url", "since", "until", "requests", "seen", "ago", "why")
STALE = 20                              # seconds without a word of the holder, who writes every 5
SIZE = 15_000                           # some networks cut an answer over 16 KB


def seconds(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


def read(folder):
    """All shares, open or not, by name."""
    found = []
    for file in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not file.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, file), encoding="utf-8") as f:
                kept = json.load(f)
        except (OSError, ValueError):
            continue                    # taken away while we looked
        share = {field: kept.get(field) for field in FIELDS}
        share["ago"] = max(0, int(time.time() - seconds(share["seen"]))) if share["seen"] else None
        if share["state"] in ("opening", "open") and time.time() - kept["beat"] > STALE:
            share.update(state="nodata", why="the program that holds the tunnel is silent, so it is not known if it is open")
        found.append(share)
    return found


def answer(folder, town, as_json):
    now, found, left = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), read(folder), 0
    while True:
        if as_json:
            text = json.dumps({"format": "fu-share/1", "town": town, "at": now, "shares": found, "left_out": left}, ensure_ascii=False) + "\n"
        else:
            lines = [f"# fu-share/1 {town} {now}", "# name, type, state, tunnel, requests, until, ago, url"]
            lines += ["\t".join("-" if s[f] is None else str(s[f]) for f in ("name", "type", "state", "tunnel", "requests", "until", "ago", "url")) for s in found]
            text = "\n".join(lines + ([f"# {left} more"] if left else [])) + "\n"
        if len(text.encode()) <= SIZE or not found:
            return text
        found, left = found[:-1], left + 1


def application(environ, start_response):
    # Another name that leads here is a page of the internet that tries to reach this computer.
    known = re.fullmatch(r"(127\.0\.0\.1|localhost)(:[0-9]+)?", environ.get("HTTP_HOST", ""))
    status, as_json = "200 OK", environ.get("QUERY_STRING") == "format=json"
    if not known:
        status, text = "403 Forbidden", "Only for this computer.\n"
    elif environ["PATH_INFO"] != "/shares" or environ["REQUEST_METHOD"] not in ("GET", "HEAD"):
        status, text = "404 Not Found", "GET /shares\n"
    else:
        text = answer(os.environ["SHARES"], os.environ.get("DESK_TOWN", "freeunit"), as_json)
    body = text.encode()
    start_response(status, [("Content-Type", ("application/json" if as_json and status == "200 OK" else "text/plain") + "; charset=utf-8"),
                            ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")])
    return [body]
