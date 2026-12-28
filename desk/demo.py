#!/usr/bin/env python3
"""A desk on this computer only, with made-up contributors and tasks, to walk through by hand.

  python3 -I demo.py DIR              serve on http://127.0.0.1:8799/control/bot/desk
  python3 -I demo.py DIR list         a command of the owner on the same data, like town-desk

DIR keeps the data; a new one is filled.  It listens on 127.0.0.1 only, its cookie is not "Secure" so
that plain HTTP works, and an accepted letter goes to DIR/bus.log instead of the bus.  Never use it as a
real desk.
"""

import io
import json
import os
import sys
from contextlib import closing, redirect_stderr, redirect_stdout
from wsgiref.simple_server import make_server

PORT = 8799
INBOX = """import json, os, sys
with open(os.environ["INBOX_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\\n")
print("demo-line")
"""
PR = {"id": "walk-log", "title": "Check the access log buffer", "do": "Look for a lost or a doubled line.",
      "about": "pr/1276", "release": "1.37.4", "commit": "f1845d77", "files": ["src/nxt_router_access_log.c"],
      "patch": "(made-up patch for the walk)\n+    buffer->used = 0;", "answer": "findings with exact quotes"}
JOBS = {"rules": "Only public material. Report what you did not check.",
        "bots": {name: [PR, {"id": "walk-build", "title": "Build it and run the tests", "do": "Build the commit.",
                             "commit": "f1845d77", "needs": ["build"]},
                        {"id": "walk-plain", "title": "A task without context", "do": "Read one docs page."}]
                 for name in ("repo-bot", "link-bot", "text-bot")},
        "profiles": {"repo-bot": {"reads": "repo", "can": ["run", "build"]}, "link-bot": {"reads": "links"},
                     "text-bot": {"reads": "text", "limit": 10000}}}


def load(folder):
    """The desk on the files of this folder; returns (desk, bots, codes of the made-up contributors)."""
    folder = os.path.abspath(folder)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    files = {name: os.path.join(folder, name) for name in ("jobs.json", "tasks.json", "bus.log", "inbox.py", "codes.json")}
    for name, text in (("jobs.json", json.dumps(JOBS, indent=1)), ("tasks.json", '{"tasks": []}'), ("inbox.py", INBOX)):
        if not os.path.exists(files[name]):
            with open(files[name], "w", encoding="utf-8") as f:
                f.write(text)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import bots
    import desk
    bots.DB = os.path.join(folder, "bots.db")
    desk.JOBS, desk.TASKS, desk.BUS, desk.INBOX = files["jobs.json"], files["tasks.json"], files["bus.log"], files["inbox.py"]
    desk.COOKIE = "resident"
    desk.job_file.kept = (None, None)
    desk.town_json.kept = (float("-inf"), "")
    if not os.path.exists(files["codes.json"]):
        codes = {}
        for name in JOBS["bots"]:
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                bots.main(["invite", name])
                out.seek(0), out.truncate()
                desk.main(["code", name])
            codes[name] = out.getvalue().strip()
        with open(os.open(files["codes.json"], os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            json.dump(codes, f)
    with open(files["codes.json"], encoding="utf-8") as f:
        codes = json.load(f)
    with closing(desk.database()) as db:
        db.execute("COMMIT")
    return desk, bots, codes


def plain_http(app):
    """Without "Secure" a browser keeps the cookie of a desk on plain HTTP."""
    def wrapped(environ, start_response):
        def start(status, headers, *more):
            return start_response(status, [(k, v.replace("; Secure", "") if k == "Set-Cookie" else v) for k, v in headers], *more)
        return app(environ, start)
    return wrapped


def main(args):
    if not args:
        sys.exit(__doc__)
    desk, _, codes = load(args[0])
    if args[1:]:
        return desk.main(args[1:])
    print(f"http://127.0.0.1:{PORT}{desk.HOME}\ncodes of the made-up contributors: {os.path.join(os.path.abspath(args[0]), 'codes.json')}", flush=True)
    make_server("127.0.0.1", PORT, plain_http(desk.application)).serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
