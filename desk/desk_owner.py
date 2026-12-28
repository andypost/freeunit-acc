"""The owner's side: the town-desk command.

Part of the desk: import desk, not this file. `base` is desk.py.
"""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from contextlib import closing, contextmanager

import bots
import desk as base
import events


@contextmanager
def owner_of(folder):
    """Root works in a folder as the user it belongs to."""
    owner, root = os.stat(folder), os.geteuid() == 0
    if root:
        os.setegid(owner.st_gid)
        os.seteuid(owner.st_uid)
    try:
        yield
    finally:
        if root:
            os.seteuid(0)
            os.setegid(0)


def to_bus(letter, count, turns, worth=None):
    """Append the letter with tools/inbox, as the user that owns the bus."""
    tail = {"x-fu-from": "bot", "x-fu-letter": letter["id"], "x-fu-uid": letter["uid"]}
    if letter["task"]:
        tail["x-fu-task"] = letter["task"]
    if letter["about"]:
        tail["x-fu-about"] = letter["about"]
    if letter["release"]:
        tail["x-fu-release"] = letter["release"]
    if letter["rev"]:
        tail["x-fu-commit"] = letter["rev"]
    if count:
        tail["x-fu-files"] = count
    if worth:
        tail |= {"x-fu-right": int(worth[1]), "x-fu-of": int(worth[2])}
    if letter["model"]:
        tail["x-fu-model"] = letter["model"]        # the resident named it itself
    owner = os.stat(os.path.dirname(base.BUS))
    report = "\n\n".join([letter["report"], *(f"[{'question' if t['who'] == 'owner' else 'addition'}, {bots.stamp(t['time'])}]\n{t['text']}"
                                              for t in turns)]).strip()
    if report:                                      # a line of the bus is short, so the report is a file beside it
        folder = os.path.join(os.path.dirname(base.BUS), "letters")
        with owner_of(os.path.dirname(base.BUS)):
            os.makedirs(folder, mode=0o700, exist_ok=True)
            with open(os.path.join(folder, f"{letter['id']}.txt"), "w", encoding="utf-8") as f:
                f.write(report + "\n")
        tail["path"] = f"letters/{letter['id']}.txt"
    who = {"user": owner.st_uid, "group": owner.st_gid, "extra_groups": []} if os.geteuid() == 0 else {}
    # The line of the bus gets a UUID too.  A bus tool from before harness#90 ignores INBOX_ID.
    env = {"PATH": os.environ["PATH"], "INBOX_LOG": base.BUS, "INBOX_SENDER": "resident@" + letter["name"],
           "INBOX_ID": os.environ.get("INBOX_ID", "uuid7")}
    run = subprocess.run([sys.executable, "-I", base.INBOX, "send", letter["kind"], letter["text"], "--json", json.dumps(tail)],
                         env=env, capture_output=True, text=True, cwd="/", **who)
    if run.returncode:
        sys.exit(f"the bus did not take it: {run.stderr.strip()}")
    return run.stdout.strip()


def code_for(name, off):
    os.umask(0o077)
    with owner_of(os.path.dirname(bots.DB)), closing(bots.database()) as db:
        code, had = bots.new_code(db, name, off)
        if code is None:
            sys.exit(f"no bot {name} has access")
        end = db.execute("SELECT final_end FROM contributors WHERE name = ?", (name,)).fetchone()["final_end"]
        db.execute("COMMIT")
    if off:
        print(f"the code of {name} is off" if had else f"{name} had no code")
        return
    print(code)
    print(f"for the desk of {name} only, until {bots.stamp(end)}{'; the former code is off' if had else ''}", file=sys.stderr)


def pack(db, number):
    """The files of a letter as a tar archive.  Nothing is written on the server."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for r in db.execute("SELECT * FROM files WHERE letter = ? AND data IS NOT NULL ORDER BY number", (number,)):
            entry = tarfile.TarInfo(f"letter-{number}/{r['name']}")
            entry.size = r["size"]
            tar.addfile(entry, io.BytesIO(r["data"]))
        if not tar.getmembers():
            sys.exit(f"letter {number} has no files here")
    return out.getvalue()


def main(args):
    command, number, note = (args + ["", ""])[0] if args else "", (args + ["", ""])[1], " ".join(args[2:])
    if command == "notes" and args[1:] in ([], ["off"], ["on"]):
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            if number:
                db.execute("INSERT OR IGNORE INTO stops VALUES ('notes')" if number == "off" else "DELETE FROM stops WHERE what = 'notes'")
            for r in db.execute("SELECT * FROM (SELECT * FROM notes ORDER BY id DESC LIMIT 30) ORDER BY id"):
                ask = db.execute("SELECT * FROM requests WHERE note = ?", (r["id"],)).fetchone()
                print(f"note {r['id']}  {bots.stamp(r['time'])}  {r['sender']} to {r['receiver'] or 'whoever has the skill ' + ask['skill']}{'  answer to ' + str(r['reply']) if r['reply'] else ''}"
                      + (f"  request for {ask['task']}, {ask['state']}" if ask else "") + "\n    | "
                      + r["text"].replace("\n", "\n    | "))
            print("the notes are " + ("stopped" if db.execute("SELECT 1 FROM stops WHERE what = 'notes'").fetchone() else "open"))
            db.execute("COMMIT")
        return None
    if command == "unit" and len(args) in (4, 5) and args[2] in events.WHY:
        try:
            with owner_of(os.path.dirname(bots.DB)):
                base.unit_moves(*args[1:])
        except base.Refused as why:
            sys.exit(str(why))
        return None
    if command == "changes":
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            for c in base.job_file().get("changes", []):
                print(f"{c['id']}  {c['date']}  {c['kind']}{'  ends ' + c['ends'] if c.get('ends') else ''}  {c['title']}")
            read = {r["name"]: r for r in db.execute("SELECT * FROM readers")}
            for name in base.job_file()["bots"]:
                print(f"{name}  " + (f"read up to {read[name]['change']} at {bots.stamp(read[name]['time'])}" if name in read else "has read nothing yet")
                      + f", {len(base.changes(db, name)[1])} new")
            db.execute("COMMIT")
        return None
    if command == "hand":
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            for r in db.execute("SELECT * FROM (SELECT * FROM takes ORDER BY id DESC LIMIT 60) ORDER BY id"):
                print(f"{r['name']}  {r['task']}  {bots.stamp(r['start'])}  " + (f"{r['how']} after {r['end'] - r['start']} s" if r["end"] else "taken")
                      + f"  {r['uid']}")
            db.execute("COMMIT")
        return None
    if command == "pulse" and len(args) == 1:
        with owner_of(os.path.dirname(bots.DB)):
            print(base.pulse_text(base.pulse()), end="")
        return None
    if command == "debug" and len(args) == 1:
        os.umask(0o077)
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            text = base.debug_json(db)
            db.execute("COMMIT")
        print(text)
        return None
    if command == "limit":
        if len(args) not in (4, 5, 6) or base.jobs_of(number) is None:
            sys.exit("use: limit NAME WHAT LEFT [TOTAL or ''] [UNTIL, like 2026-12-25T00:00:00Z]")
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            try:
                base.set_limit(db, number, dict(zip(("what", "left", "total", "until"), args[2:])), "owner")
            except base.Refused as why:
                sys.exit(f"the limit: {why}")
            db.execute("COMMIT")
        return None
    if command == "unsent":
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            for r in db.execute("SELECT * FROM letters WHERE state IN ('accepted', 'shown') AND sent_to = '' ORDER BY about, id"):
                print(f"{r['id']}  {r['about'] or '-'}  {r['name']}  {r['task'] or '-'}  {base.version_of(r)}".rstrip() + f"\n    {r['text']}")
            db.execute("COMMIT")
        return None
    if command == "sent":
        if len(args) not in (2, 3) or not number.isdigit():
            sys.exit("use: sent ID [WHERE]")
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            letter = db.execute("SELECT * FROM letters WHERE id = ? AND state IN ('accepted', 'shown')", (int(number),)).fetchone()
            if letter is None:
                sys.exit(f"letter {number} is not accepted")
            if letter["sent_to"]:
                sys.exit(f"letter {number} was sent to {letter['sent_to']} at {bots.stamp(letter['sent_at'])} already")
            to = " ".join(note.split()) or letter["about"]
            if not to or len(to) > base.TEXT_MAX:
                sys.exit("say where the letter went: sent ID WHERE")
            db.execute("UPDATE letters SET sent_to = ?, sent_at = ? WHERE id = ?", (to, int(time.time()), letter["id"]))
            db.execute("COMMIT")
        print(f"letter {number} is marked as sent to {to}")
        return None
    if command == "tag":
        if len(args) not in (3, 4) or not number.isdigit():
            sys.exit("use: tag ID RELEASE [COMMIT], with - for none")
        try:
            release, rev = base.release_of(args[2].strip("-")), base.rev_of((args[3:] or ["-"])[0].strip("-").lower())
        except base.Refused as why:
            sys.exit(f"the tag: {why}")
        with owner_of(os.path.dirname(bots.DB)), closing(base.database()) as db:
            if not db.execute("UPDATE letters SET release = ?, rev = ? WHERE id = ?", (release, rev, int(number))).rowcount:
                sys.exit(f"no letter {number}")
            db.execute("COMMIT")
        print(f"letter {number}: release {release or '-'}, commit {rev or '-'}")
        return None
    if command == "code":
        if len(args) not in (2, 3) or args[2:] not in ([], ["off"]):
            sys.exit("use: code NAME [off]")
        return code_for(number, bool(note))
    if command not in ("list", "jobs", "files", "accept", "ask", "refuse", "show", "hide") or (command not in ("list", "jobs")) != number.isdigit():
        sys.exit("use: list | unsent | sent ID [WHERE] | tag ID RELEASE [COMMIT] | changes | hand | debug | jobs | notes [off | on] | files ID | accept ID [N/M] [NOTE] | ask ID QUESTION | refuse ID [NOTE] | show ID | hide ID | limit NAME WHAT LEFT [TOTAL] [UNTIL] | code NAME [off]")
    worth = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})(?: (.*))?", note, re.S) if command == "accept" else None
    if worth:
        note = worth[3] or ""
    try:
        note = base.note_text(note)
    except base.Refused as why:
        sys.exit(f"the note: {why}")
    if command == "ask" and not note:
        sys.exit("write the question")
    if command == "files" and sys.stdout.isatty():
        sys.exit("this prints an archive: send it to a file or to tar -t")
    os.umask(0o077)
    data = os.path.dirname(bots.DB)                 # files beside the database belong to its user
    with owner_of(data), closing(base.database()) as db:
        if command == "list":
            for r in db.execute("SELECT * FROM letters WHERE state = 'waiting' ORDER BY id"):
                print(f"{r['id']}  {bots.stamp(r['time'])}  {r['name']}  {r['kind']}  {r['task'] or '-'}  {base.version_of(r)}".rstrip()
                      + f"\n    {r['text']}")
                if r["report"]:
                    print("    | " + r["report"].replace("\n", "\n    | "))
                for a in db.execute("SELECT note, receiver, state, skill FROM requests JOIN notes ON notes.id = requests.note WHERE sender = ? AND task = ? "
                                    "ORDER BY note", (r["name"], r["task"])):
                    print(f"    request {a['note']} to {a['receiver'] or 'whoever has the skill ' + a['skill']}: {a['state']}")
                for t in base.turns_of(db, r["id"]):
                    print(f"    {'question' if t['who'] == 'owner' else 'addition'} {t['number']}, {bots.stamp(t['time'])}\n    | "
                          + t["text"].replace("\n", "\n    | "))
                for f in db.execute("SELECT * FROM files WHERE letter = ? ORDER BY number", (r["id"],)):
                    print(f"    file: {f['name']}, {f['size']} bytes, sha256 {f['sha256']}" + (f", addition {f['turn']}" if f["turn"] else ""))
        elif command == "files":
            sys.stdout.buffer.write(pack(db, int(number)))
        elif command == "jobs":
            for name in base.job_file()["bots"]:
                jobs, why = base.batch(db, name)
                print(f"{name}: {', '.join(j['id'] for j in jobs) or why}")
                for j in base.jobs_of(name) or []:
                    if reason := base.served(j, name)[1]:
                        print(f"    not offered: {j['id']}, {reason}")
                with closing(bots.database()) as auth:
                    for r in auth.execute("SELECT visits, last FROM codes JOIN contributors USING (invite) WHERE name = ?", (name,)):
                        print(f"    code: {r['visits']} visits" + (f", the last {bots.stamp(r['last'])}" if r["last"] else ""))
                for r in db.execute("SELECT task, count(*) AS n, sum(held) AS held, sum(found) AS found FROM letters "
                                    "LEFT JOIN checks ON letter = id WHERE name = ? AND state NOT IN ('waiting', 'asked') AND task != '' "
                                    "GROUP BY task ORDER BY min(id)", (name,)):
                    print(f"    {r['task']}: {r['n']} read" + (f", {r['held']} of {r['found']} findings held" if r["found"] is not None else ""))
        elif command in ("show", "hide"):
            old, new = ("accepted", "shown") if command == "show" else ("shown", "accepted")
            if not db.execute("UPDATE letters SET state = ? WHERE id = ? AND state = ?", (new, int(number), old)).rowcount:
                sys.exit(f"letter {number} is not {old}")
            print(f"letter {number} is {new}")
        else:
            # The state is written first: a letter never goes to the bus twice.
            letter = db.execute("UPDATE letters SET state = ?, note = ? WHERE id = ? AND state = 'waiting' RETURNING *",
                                ({"accept": "accepted", "ask": "asked"}.get(command, "refused"), note, int(number))).fetchone()
            if letter is None:
                sys.exit(f"no letter {number} waits")
            if worth:
                db.execute("INSERT INTO checks VALUES (?, ?, ?)", (letter["id"], int(worth[1]), int(worth[2])))
            if command == "ask":
                base.turn_of(db, letter["id"], "owner", note)
            if command != "accept":                 # "accept" is written below, once the bus has the letter
                base.move(db, command, letter["name"], letter["task"], letter=letter["id"])
            count = db.execute("SELECT count(*) FROM files WHERE letter = ?", (letter["id"],)).fetchone()[0]
            turns = base.turns_of(db, letter["id"])
        db.execute("COMMIT")
    if command == "refuse":
        print(f"letter {number} is refused")
    elif command == "ask":
        print(f"letter {number} is open, {letter['name']} sees the question")
    elif command == "accept":
        try:
            line = base.to_bus(letter, count, turns, worth)
        except BaseException:
            # The bus did not take it: the letter waits again, so that "accept" can be run once more.
            with owner_of(data), closing(base.database()) as db:
                db.execute("UPDATE letters SET state = 'waiting', note = '' WHERE id = ?", (letter["id"],))
                db.execute("DELETE FROM checks WHERE letter = ?", (letter["id"],))
                db.execute("COMMIT")
            raise
        with owner_of(data), closing(base.database()) as db:
            db.execute("UPDATE letters SET line = ? WHERE id = ?", (line, letter["id"]))
            base.move(db, "accept", letter["name"], letter["task"], letter=letter["id"])
            db.execute("COMMIT")
        print(f"letter {number} is on the bus as {line}")
