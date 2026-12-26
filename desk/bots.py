#!/usr/bin/env python3
"""One-time invitations for bots, and keys that a bot replaces by itself.

The owner sends an invitation to a bot.  The bot exchanges it for a key, once,
so nobody who reads the invitation later can use it.  FreeUnit runs this file as
a WSGI application at /control/bot/ and the owner runs it on the server:

  control-bot invite NAME [TIME]   new name; prints its invitation
  control-bot list                 names, state, last day, warnings
  control-bot remove NAME          its invitation and its keys stop working

TIME is how long the bot has access in all, 12h or 30d (the default).  The
database holds only hashes.  Its folder must belong to the user of the
application; root changes to that user.
"""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing

DB = os.environ.get("CONTROL_BOT_DB", "/var/lib/control-bot/bots.db")
STATE = os.environ.get("CONTROL_BOT_STATE", "/srv/freeunit-control/control/state.json")
HOUR, DAY = 3600, 86400
INVITE_LIFE = DAY
KEY_LIFE = 7 * DAY

HELP = """FreeUnit control center, for bots.

Every request sends its secret in this header, never in the address:
  Authorization: Bearer SECRET

POST join        SECRET is your invitation. It works once. The answer has your key.
GET  me          SECRET is your key. Your name and the end of the key.
GET  state.json  SECRET is your key. A saved copy of the project state; see generated_at.
POST renew       SECRET is your key. The answer has a new key. The old key works
                 until you use the new one.

A key lives 7 days. Renew it before that. Access as a whole has an end, final_end.
Keep the key secret: do not write it into a chat, an issue, a file or a log.
If the answer is 401 or 410, stop and tell the person who invited you.
"""


def digest(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def stamp(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def database():
    db = sqlite3.connect(DB, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    # "next" is a key that was made by renew and not used yet, "old" is the key
    # before the present one.
    db.execute("""CREATE TABLE IF NOT EXISTS bots (
        name TEXT PRIMARY KEY, final_end INTEGER NOT NULL,
        invite TEXT NOT NULL UNIQUE, invite_end INTEGER NOT NULL,
        key TEXT, key_end INTEGER, next TEXT, next_end INTEGER, old TEXT,
        warning TEXT)""")
    db.execute("BEGIN IMMEDIATE")
    return db


def warn(db, bot, text):
    db.execute("UPDATE bots SET warning = ? WHERE name = ?",
               (f"{text} at {stamp(time.time())}", bot["name"]))


def new_key(db, bot, column):
    key = "fuk_" + secrets.token_hex(32)
    end = min(int(time.time()) + KEY_LIFE, bot["final_end"])
    db.execute(f"UPDATE bots SET {column} = ?, {column}_end = ? WHERE name = ?",
               (digest(key), end, bot["name"]))
    return {"name": bot["name"], "key": key, "key_end": stamp(end),
            "final_end": stamp(bot["final_end"])}


def join(db, invite):
    bot = db.execute("SELECT * FROM bots WHERE invite = ?", (digest(invite),)).fetchone()
    if bot is None:
        return 401, None, {"error": "unknown invitation"}
    if bot["key"]:
        warn(db, bot, "invitation used again")
        return 410, bot, {"error": "this invitation was used already; if not by you, "
                                   "tell the person who invited you"}
    if bot["invite_end"] <= time.time():
        return 410, bot, {"error": "this invitation is past its end"}
    return 200, bot, new_key(db, bot, "key")


def sign_in(db, key):
    """Return the bot of this key and the end of the key, or None and 0."""
    if not key:
        return None, 0
    now, key = time.time(), digest(key)
    bot = db.execute("SELECT * FROM bots WHERE ? IN (key, next, old)", (key,)).fetchone()
    if bot is None:
        return None, 0
    if key == bot["old"]:
        warn(db, bot, "replaced key used")
        return None, 0
    end = bot["key_end"] if key == bot["key"] else bot["next_end"]
    if end <= now:
        return None, 0
    if key == bot["next"]:
        db.execute("UPDATE bots SET old = key, key = next, key_end = next_end, next = NULL "
                   "WHERE name = ?", (bot["name"],))
    return bot, end


def answer(method, path, secret):
    """Return the status, the bot or None, and the body."""
    calls = {"join": "POST", "renew": "POST", "me": "GET", "state.json": "GET", "": "GET"}
    if path not in calls:
        return 404, None, {"error": "not found"}
    if method != calls[path]:
        return 405, None, {"error": f"use {calls[path]}"}
    if not path:
        return 200, None, HELP

    with closing(database()) as db:
        if path == "join":
            result = join(db, secret)
        else:
            bot, end = sign_in(db, secret)
            if bot is None:
                result = 401, None, {"error": "this key does not work"}
            elif path == "renew":
                result = 200, bot, new_key(db, bot, "next")
            elif path == "me":
                result = 200, bot, {"name": bot["name"], "key_end": stamp(end),
                                    "final_end": stamp(bot["final_end"])}
            else:
                with open(STATE, encoding="utf-8") as f:
                    result = 200, bot, json.load(f)
        db.execute("COMMIT")
    return result


REASONS = {200: "OK", 401: "Unauthorized", 404: "Not Found", 405: "Method Not Allowed", 410: "Gone"}


def application(environ, start_response):
    path = environ["PATH_INFO"].partition("/control/bot/")[2]
    kind, _, secret = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
    if kind.lower() != "bearer":
        secret = ""
    status, bot, body = answer(environ["REQUEST_METHOD"], path, secret.strip())

    text = isinstance(body, str)
    body = (body if text else json.dumps(body) + "\n").encode()
    headers = [("Content-Type", "text/plain; charset=utf-8" if text else "application/json"),
               ("Content-Length", str(len(body))),
               ("Cache-Control", "no-store"),
               ("X-Content-Type-Options", "nosniff"),
               ("X-Robots-Tag", "noindex")]
    if status == 401:
        headers.append(("WWW-Authenticate", "Bearer"))
    if bot:
        headers.append(("X-Control-User", "bot/" + bot["name"]))
    start_response(f"{status} {REASONS[status]}", headers)
    return [body]


def main(args):
    folder = os.stat(os.path.dirname(DB))
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(folder.st_gid)
        os.setuid(folder.st_uid)
    os.umask(0o077)

    command, name, life = (args + ["", "", ""])[:3]
    if command not in ("invite", "list", "remove") or len(args) > 3:
        sys.exit("use: invite NAME [TIME] | list | remove NAME")
    if command != "list" and not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
        sys.exit("a name has 1 to 32 characters: a-z, 0-9 and -, and starts with a letter")
    if not re.fullmatch(r"([1-9][0-9]{0,2}[hd])?", life):
        sys.exit("a time is 12h or 30d")

    now = int(time.time())
    with closing(database()) as db:
        if command == "list":
            for bot in db.execute("SELECT * FROM bots ORDER BY name"):
                state = ("ended" if bot["final_end"] <= now else
                         "key until " + stamp(max(bot["key_end"], bot["next_end"] or 0))
                         if bot["key"] else
                         "invited until " + stamp(bot["invite_end"]))
                warning = "  WARNING: " + bot["warning"] if bot["warning"] else ""
                print(f"{bot['name']}  {state}  access until {stamp(bot['final_end'])}{warning}")
        elif command == "remove":
            if not db.execute("DELETE FROM bots WHERE name = ?", (name,)).rowcount:
                sys.exit(f"no bot {name}")
            print(f"{name} is removed", file=sys.stderr)
        else:
            invite = "fui_" + secrets.token_hex(32)
            final_end = now + (int(life[:-1]) * (HOUR if life[-1] == "h" else DAY) if life else 30 * DAY)
            invite_end = min(now + INVITE_LIFE, final_end)
            try:
                db.execute("INSERT INTO bots (name, final_end, invite, invite_end) VALUES (?, ?, ?, ?)",
                           (name, final_end, digest(invite), invite_end))
            except sqlite3.IntegrityError:
                sys.exit(f"{name} exists; remove it first")
            print(invite)
            print(f"send it to {name} before {stamp(invite_end)}; it works once", file=sys.stderr)
        db.execute("COMMIT")


if __name__ == "__main__":
    main(sys.argv[1:])
