#!/usr/bin/env python3
"""One-time invitations for bots, and keys that a bot replaces by itself.

The owner sends an invitation to a bot.  The bot exchanges it for a key, once,
so nobody who reads the invitation later can use it.  FreeUnit runs this file as
a WSGI application at /control/bot/ and the owner runs it on the server:

  control-bot invite NAME [TIME]   new name; prints its invitation
  control-bot list                 names, state, last day, warnings
  control-bot kind NAME KIND       agent (the default) or person
  control-bot remove NAME          its invitation and its keys stop working; the name stays taken
  control-bot return NAME [TIME]   a new invitation for a contributor who was removed or whose access
                                   ended, the same id and history
  control-bot unsplit              before going back to an older desk: all tables into
                                   one file again; stop the service first

TIME is how long the bot has access in all, 12h or 30d (the default).  The
database holds only hashes.  Its folder must belong to the user of the
application; root changes to that user.

The tables grow in their own ways, so they are in files beside each other, see
FILES.  An older desk had one file; the first request or command moves them out.

Who may enter is a contributor, a person or an agent.  It has a lasting id (uid), and its
name is never given to another one: letters and notes are kept under the name.
"""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
import uuid
from contextlib import closing

DB = os.environ.get("CONTROL_BOT_DB", "/var/lib/control-bot/bots.db")      # letters and what goes with them
# What is not in DB: NAME.db beside it, and its tables.  auth.db is who may enter; no
# transaction spans it and another file.  desk.py attaches the other three to DB, and events.db.
FILES = {"auth": ("bots", "codes", "halts"), "tasks": ("takes",), "journal": ("moves",), "notes": ("notes", "stops", "requests", "offers")}
KINDS_OF_CONTRIBUTOR = ("agent", "person")
STATE = os.environ.get("CONTROL_BOT_STATE", "/srv/freeunit-control/control/state.json")
HOUR, DAY = 3600, 86400
INVITE_LIFE = DAY
KEY_LIFE = 7 * DAY
CODE = "fud_"
EXTEND = 30 * DAY
# Letters that wait and letters a day: the owner's bots, and the bots of somebody else.
OWN_WAITING, OWN_DAY = 200, 500
GUEST_WAITING, GUEST_DAY = 5, 20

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


def file_of(name):
    return os.path.join(os.path.dirname(DB), name + ".db")


def private_files():
    """Make the missing files for their user only.  SQLite would follow the umask of the server and let everybody read them."""
    for path in (DB, *map(file_of, FILES)):
        os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))


def connect(path):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def uid(at=None):
    """A UUID version 7 (RFC 9562): 48 bits of Unix milliseconds, then random.  Python has uuid7 from 3.14 only."""
    b = bytearray(int((time.time() if at is None else at) * 1000).to_bytes(6, "big") + os.urandom(10))
    b[6] = 0x70 | (b[6] & 0x0F)
    b[8] = 0x80 | (b[8] & 0x3F)
    return str(uuid.UUID(bytes=bytes(b)))


def columns(db, schema, table):
    return [c["name"] for c in db.execute(f"PRAGMA {schema}.table_info({table})")]


def rename_column(db, schema, table, old, new):
    """Return True if the column had the old name."""
    if old not in columns(db, schema, table):
        return False
    db.execute(f"ALTER TABLE {schema}.{table} RENAME COLUMN {old} TO {new}")
    return True


def table_sql(db, schema, table):
    found = db.execute(f"SELECT sql FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    return found["sql"] if found else None


def has_rows(db, schema, table):
    return table_sql(db, schema, table) is not None and db.execute(f"SELECT 1 FROM {schema}.{table} LIMIT 1").fetchone() is not None


def set_aside(db, table):
    """Free the name of a table of DB.  Rows are never thrown away: they stay under another name."""
    if table_sql(db, "main", table) is None:
        return
    if not has_rows(db, "main", table):
        db.execute(f"DROP TABLE main.{table}")
        return
    left = f"{table}_left_{time.time_ns()}"
    db.execute(f"DROP INDEX IF EXISTS main.{table}_uid")
    db.execute(f"ALTER TABLE main.{table} RENAME TO {left}")
    print(f"desk: rows that an older desk wrote into {table} are kept in the table {left} of {DB}", file=sys.stderr)


def carry(db, source, target, table):
    sql = table_sql(db, source, table)
    # A table that was renamed has its name in quotes.
    db.execute(re.sub(f'CREATE TABLE "?{table}"?', f"CREATE TABLE {target}.{table}", sql, count=1))
    db.execute(f"INSERT INTO {target}.{table} SELECT * FROM {source}.{table}")
    db.execute(f"DROP TABLE {source}.{table}")


def transfer(back=False):
    """Move the tables of FILES out of DB, or back into it, in one transaction of all files.

    SQLite commits several files as one only without a write-ahead log, so none is set here.
    """
    private_files()
    with closing(connect(DB)) as db:
        if not back and not any(table_sql(db, "main", t) for tables in FILES.values() for t in tables):
            return
        db.execute("PRAGMA main.journal_mode = DELETE")
        for name in FILES:
            db.execute(f"ATTACH DATABASE ? AS {name}", (file_of(name),))
            db.execute(f"PRAGMA {name}.journal_mode = DELETE")
        db.execute("BEGIN EXCLUSIVE")
        if back:
            old_names(db)
        for name, tables in FILES.items():
            for table in tables:
                if back:
                    if table_sql(db, name, table):
                        set_aside(db, table)
                        carry(db, name, "main", table)
                elif table_sql(db, "main", table):
                    if has_rows(db, name, table):           # an older desk ran in between
                        set_aside(db, table)
                    else:
                        db.execute(f"DROP TABLE IF EXISTS {name}.{table}")
                        carry(db, "main", name, table)
        db.execute("COMMIT")


def old_names(db):
    """Give tables, columns and values the names that an older desk reads.  All files are attached."""
    if table_sql(db, "auth", "contributors"):
        db.execute("DROP TABLE IF EXISTS auth.bots")
        db.execute("ALTER TABLE auth.contributors RENAME TO bots")
    for schema, table in (("tasks", "takes"), ("journal", "moves")):
        if table_sql(db, schema, table):
            rename_column(db, schema, table, "task", "job")
    for table in ("turns", "limits"):
        if table_sql(db, "main", table):
            db.execute(f"UPDATE main.{table} SET who = 'bot' WHERE who = 'contributor'")


def split():
    """Once in a process: what an older desk left in DB goes to its own file."""
    if split.done != DB:
        transfer()
        split.done = DB


split.done = None


def contributors(db):
    """The table "bots" of an older desk gets its new name.

    Also renamed, by desk.py: the column "job" of takes and moves to "task", and the word "bot" for who wrote
    a turn or a limit to "contributor".  old_names() is the way back.
    """
    if table_sql(db, "main", "bots") is None:
        return
    if table_sql(db, "main", "contributors") is None:
        db.execute("ALTER TABLE bots RENAME TO contributors")
    else:                                       # an older desk ran in between
        set_aside(db, "bots")


def database():
    """The file of who may enter, in a transaction of its own."""
    split()
    db = connect(file_of("auth"))
    db.execute("BEGIN IMMEDIATE")
    contributors(db)
    # "next" is a key that was made by renew and not used yet, "old" is the key
    # before the present one.
    db.execute("""CREATE TABLE IF NOT EXISTS contributors (
        name TEXT PRIMARY KEY, final_end INTEGER NOT NULL,
        invite TEXT NOT NULL UNIQUE, invite_end INTEGER NOT NULL,
        key TEXT, key_end INTEGER, next TEXT, next_end INTEGER, old TEXT,
        warning TEXT, uid TEXT, kind TEXT NOT NULL DEFAULT 'agent', removed INTEGER)""")
    have = columns(db, "main", "contributors")
    for column in ("uid TEXT", "kind TEXT NOT NULL DEFAULT 'agent'", "removed INTEGER"):
        if column.split()[0] not in have:
            db.execute(f"ALTER TABLE contributors ADD COLUMN {column}")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS contributors_uid ON contributors (uid)")
    for r in db.execute("SELECT name FROM contributors WHERE uid IS NULL").fetchall():
        db.execute("UPDATE contributors SET uid = ? WHERE name = ?", (uid(), r["name"]))
    # A code of the desk.  The invitation ties it to one admission: a bot that was
    # removed and invited again does not get its old code back.
    db.execute("CREATE TABLE IF NOT EXISTS codes (invite TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, "
               "visits INTEGER NOT NULL DEFAULT 0, last INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS halts (what TEXT PRIMARY KEY)")
    # "host" is the number of the person at /friends/ whose bot it is, NULL: the owner.
    have = columns(db, "main", "contributors")
    for column in ("host INTEGER", "guest INTEGER NOT NULL DEFAULT 0", "paused INTEGER NOT NULL DEFAULT 0"):
        if column.split()[0] not in have:
            db.execute(f"ALTER TABLE contributors ADD COLUMN {column}")
    db.execute("COMMIT")                        # a reader never commits, and the ids must stay
    db.execute("BEGIN IMMEDIATE")
    return db


def shut(db, bot):
    """Whether the owner stopped this bot, or all the guest bots.  It says so in the log."""
    if bot["paused"] or bot["guest"] and db.execute("SELECT 1 FROM halts WHERE what = 'guests'").fetchone():
        print(f"desk: {bot['name']} is stopped by the owner, refused", file=sys.stderr)
        return True
    return False


def is_guest(name):
    """Read without a transaction: the desk asks while it holds its own files."""
    with closing(connect(file_of("auth"))) as db:
        try:
            found = db.execute("SELECT guest FROM contributors WHERE name = ?", (name,)).fetchone()
        except sqlite3.OperationalError:
            return False
    return bool(found and found["guest"])


def invite(db, name, life=30 * DAY, host=None, guest=False):
    """Make a new bot and return its invitation, or None if the name is taken."""
    secret, now = "fui_" + secrets.token_hex(32), int(time.time())
    try:
        db.execute("INSERT INTO contributors (name, final_end, invite, invite_end, host, guest, uid) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (name, now + life, digest(secret), min(now + INVITE_LIFE, now + life), host, int(guest), uid()))
    except sqlite3.IntegrityError:
        return None
    return secret


def extend(db, name):
    """Thirty more days, counted from the end or from today."""
    bot = db.execute("SELECT * FROM contributors WHERE name = ? AND removed IS NULL", (name,)).fetchone()
    if bot is None:
        return False
    now = int(time.time())
    end = max(bot["final_end"], now) + EXTEND
    db.execute("UPDATE contributors SET final_end = ? WHERE name = ?", (end, name))
    # A key that was cut short by the old end, and still works, gets its week back.
    db.execute("UPDATE contributors SET key_end = ? WHERE name = ? AND key_end = ? AND key_end > ?",
               (min(now + KEY_LIFE, end), name, bot["final_end"], now))
    return True


def new_code(db, name, off=False):
    """A lasting code for the desk; the former one stops.  None if the name has no access,
    else the code, or "" when it was only taken away."""
    bot = db.execute("SELECT * FROM contributors WHERE name = ? AND final_end > ?", (name, int(time.time()))).fetchone()
    if bot is None:
        return None, False
    had = db.execute("DELETE FROM codes WHERE invite = ?", (bot["invite"],)).rowcount
    code = "" if off else CODE + secrets.token_hex(32)
    if code:
        db.execute("INSERT INTO codes (invite, code) VALUES (?, ?)", (bot["invite"], digest(code)))
    return code, bool(had)


def remove(db, name):
    """The access ends.  The row stays: the name and the id are not for somebody else."""
    bot = db.execute("SELECT invite FROM contributors WHERE name = ? AND removed IS NULL", (name,)).fetchone()
    if bot is None:
        return False
    db.execute("DELETE FROM codes WHERE invite = ?", (bot["invite"],))
    db.execute("UPDATE contributors SET removed = ?, final_end = 0, invite = ?, invite_end = 0, key = NULL, "
               "key_end = NULL, next = NULL, next_end = NULL, old = NULL, warning = NULL WHERE name = ?",
               (int(time.time()), digest(secrets.token_hex(32)), name))
    return True


def give_back(db, name, life=30 * DAY):
    """A new invitation for a contributor that was removed or whose access ended, else None."""
    now, secret = int(time.time()), "fui_" + secrets.token_hex(32)
    bot = db.execute("SELECT * FROM contributors WHERE name = ?", (name,)).fetchone()
    if bot is None or not (bot["removed"] or bot["final_end"] <= now):
        return None
    db.execute("DELETE FROM codes WHERE invite = ?", (bot["invite"],))
    db.execute("UPDATE contributors SET removed = NULL, final_end = ?, invite = ?, invite_end = ?, key = NULL, "
               "key_end = NULL, next = NULL, next_end = NULL, old = NULL, warning = NULL WHERE name = ?",
               (now + life, digest(secret), min(now + INVITE_LIFE, now + life), name))
    return secret


def warn(db, bot, text):
    db.execute("UPDATE contributors SET warning = ? WHERE name = ?",
               (f"{text} at {stamp(time.time())}", bot["name"]))


def new_key(db, bot, column):
    key = "fuk_" + secrets.token_hex(32)
    end = min(int(time.time()) + KEY_LIFE, bot["final_end"])
    db.execute(f"UPDATE contributors SET {column} = ?, {column}_end = ? WHERE name = ?",
               (digest(key), end, bot["name"]))
    return {"name": bot["name"], "key": key, "key_end": stamp(end),
            "final_end": stamp(bot["final_end"])}


def join(db, invite):
    bot = db.execute("SELECT * FROM contributors WHERE invite = ?", (digest(invite),)).fetchone()
    if bot is None:
        return 401, None, {"error": "unknown invitation"}
    if shut(db, bot):
        return 403, bot, {"error": "this access is stopped; tell the person who invited you"}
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
    bot = db.execute("SELECT * FROM contributors WHERE ? IN (key, next, old)", (key,)).fetchone()
    if bot is None or shut(db, bot):
        return None, 0
    if key == bot["old"]:
        warn(db, bot, "replaced key used")
        return None, 0
    end = bot["key_end"] if key == bot["key"] else bot["next_end"]
    if end <= now:
        return None, 0
    if key == bot["next"]:
        db.execute("UPDATE contributors SET old = key, key = next, key_end = next_end, next = NULL "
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


REASONS = {200: "OK", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 410: "Gone"}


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
    if command == "unsplit" and len(args) == 1:
        transfer(back=True)
        print("all tables are in one file again")
        return
    if command not in ("invite", "return", "list", "remove", "kind") or len(args) > 3:
        sys.exit("use: invite NAME [TIME] | return NAME [TIME] | list | remove NAME | kind NAME agent|person | unsplit")
    kind = ""
    if command == "kind":
        kind, life = life, ""
        if kind not in KINDS_OF_CONTRIBUTOR:
            sys.exit("a kind is " + " or ".join(KINDS_OF_CONTRIBUTOR))
    if command != "list" and not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
        sys.exit("a name has 1 to 32 characters: a-z, 0-9 and -, and starts with a letter")
    if not re.fullmatch(r"([1-9][0-9]{0,2}[hd])?", life):
        sys.exit("a time is 12h or 30d")

    now = int(time.time())
    with closing(database()) as db:
        if command == "list":
            for bot in db.execute("SELECT * FROM contributors ORDER BY name"):
                state = ("removed" if bot["removed"] else
                         "ended" if bot["final_end"] <= now else
                         "key until " + stamp(max(bot["key_end"], bot["next_end"] or 0))
                         if bot["key"] else
                         "invited until " + stamp(bot["invite_end"]))
                warning = "  WARNING: " + bot["warning"] if bot["warning"] else ""
                print(f"{bot['name']}  {bot['kind']}  {state}  access until {stamp(bot['final_end'])}  {bot['uid']}{warning}")
        elif command == "kind":
            if not db.execute("UPDATE contributors SET kind = ? WHERE name = ?", (kind, name)).rowcount:
                sys.exit(f"no contributor {name}")
            print(f"{name} is {'a person' if kind == 'person' else 'an agent'}", file=sys.stderr)
        elif command == "remove":
            if not remove(db, name):
                sys.exit(f"no contributor {name}")
            print(f"{name} is removed; 'return {name}' lets the same one in again", file=sys.stderr)
        else:
            life_s = int(life[:-1]) * (HOUR if life[-1] == "h" else DAY) if life else 30 * DAY
            bot = db.execute("SELECT * FROM contributors WHERE name = ?", (name,)).fetchone()
            if command == "return":
                secret = give_back(db, name, life_s)
                if secret is None:
                    sys.exit(f"no removed or ended contributor {name}")
            elif bot is None:
                secret = invite(db, name, life_s)
            elif bot["removed"]:
                sys.exit(f"{name} was here before: 'return {name}' for the same one, another name for a new one")
            else:
                sys.exit(f"{name} exists; 'return {name}' when its access ended, or remove it first")
            print(secret)
            print(f"send it to {name} before {stamp(now + min(INVITE_LIFE, life_s))}; it works once", file=sys.stderr)
        db.execute("COMMIT")


if __name__ == "__main__":
    main(sys.argv[1:])
