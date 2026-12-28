"""The files of the desk and the UUIDs: what moves out of an older bots.db, what stays, the way back.

  python3 -I -m unittest discover -s desk/tests
"""

import io
import json
import os
import sqlite3
import sys
import unittest
import uuid
from contextlib import closing, redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import bots  # noqa: E402
import desk  # noqa: E402
from test_dispatch import Desk  # noqa: E402

MOVED = {t for tables in bots.FILES.values() for t in tables}


def tables(path):
    with closing(sqlite3.connect(path)) as db:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


class Files(Desk):
    def setUp(self):
        super().setUp()
        bots.split.done = None
        self.muse, self.plain = self.resident("muse"), self.resident("plain")

    def fill(self):
        self.assertIsNotNone(self.send(self.muse, "m1"))
        self.assertEqual(self.post(self.muse, "/note", to="plain", report="Hello, neighbour.")[0], 303)
        self.assertEqual(self.take(self.plain, "p2"), 303)

    def post(self, code, path, **form):
        return self.call(desk.HOME + path, code, form=form)

    def own(self, code):
        return json.loads(self.call(desk.HOME, code, query="format=json")[2])

    def old_desk(self):
        """One file and no UUID, as the desk before this change left it."""
        self.owner(bots.main, "unsplit")
        with closing(sqlite3.connect(bots.DB, isolation_level=None)) as db:
            for table in ("letters", "notes", "takes", "moves"):
                db.execute(f"DROP INDEX IF EXISTS {table}_uid")
                db.execute(f"ALTER TABLE {table} DROP COLUMN uid")
            for column in ("about", "sent_to", "sent_at"):
                db.execute(f"ALTER TABLE letters DROP COLUMN {column}")
        bots.split.done = None

    def test_tables_are_in_their_files(self):
        self.fill()
        self.assertFalse(tables(bots.DB) & MOVED)
        self.assertIn("letters", tables(bots.DB))
        for name, moved in bots.FILES.items():
            self.assertEqual(tables(bots.file_of(name)), {"contributors" if t == "bots" else t for t in moved}, name)

    def test_new_files_are_for_their_user_only(self):
        names = [bots.DB, *map(bots.file_of, bots.FILES)]
        self.fill()
        self.old_desk()
        for left in ([bots.DB], []):                     # an update of an older desk, then a new one
            for path in names:
                if path not in left and os.path.exists(path):
                    os.remove(path)
            bots.split.done = None
            before = os.umask(0o022)                     # as a server has it, not the commands of the owner
            try:
                self.call(desk.HOME, self.muse, query="format=json")
            finally:
                os.umask(before)
            self.assertEqual([os.stat(path).st_mode & 0o777 for path in names if path not in left], [0o600] * (len(names) - len(left)))

    def test_older_desk_is_split_and_answers_as_before(self):
        self.fill()
        before = self.own(self.muse)
        self.old_desk()
        self.assertTrue(MOVED <= tables(bots.DB))
        after = self.own(self.muse)                      # the old code still works
        self.assertFalse(tables(bots.DB) & MOVED)
        for found in (before, after):
            for row in found["letters"] + found["notes"]:
                del row["uid"]
        self.assertEqual(before, after)

    def test_old_rows_get_a_uuid_of_their_time_once(self):
        self.fill()
        self.old_desk()
        first = self.own(self.muse)["letters"][0]
        made = uuid.UUID(first["uid"])
        self.assertEqual(made.version, 7)
        with closing(desk.database()) as db:
            at = db.execute("SELECT time FROM letters WHERE id = ?", (first["id"],)).fetchone()[0]
            db.execute("COMMIT")
        self.assertEqual(made.int >> 80, at * 1000)
        self.assertEqual(self.own(self.muse)["letters"][0]["uid"], first["uid"])

    def test_numbers_stay_and_uuids_are_new(self):
        self.fill()
        self.assertIsNotNone(self.send(self.plain, "p1"))
        letters = self.own(self.plain)["letters"] + self.own(self.muse)["letters"]
        self.assertEqual(sorted(r["id"] for r in letters), [1, 2])
        self.assertEqual(len({r["uid"] for r in letters}), 2)

    def test_sign_in_does_not_wait_for_the_desk(self):
        self.fill()
        with closing(desk.database()):                   # holds the write lock of the four files of the desk
            with closing(bots.database()) as auth:
                self.assertEqual(desk.by_code(auth, self.muse)["name"], "muse")
                auth.execute("COMMIT")

    def test_a_letter_is_written_to_all_files_or_to_none(self):
        self.fill()
        counts = lambda db: [db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("letters", "takes", "moves")]
        with closing(desk.database()) as db:
            before = counts(db)
            desk.write(db, "plain", {"kind": "finding", "job": "p1", "title": "T", "report": "R"})
        with closing(desk.database()) as db:             # closed without COMMIT
            self.assertEqual(counts(db), before)

    def test_rows_of_an_older_desk_that_ran_in_between_are_kept(self):
        self.fill()                                      # tasks.db has a take of its own
        with closing(sqlite3.connect(bots.DB, isolation_level=None)) as db:
            db.execute("CREATE TABLE takes (id INTEGER PRIMARY KEY, name TEXT NOT NULL, job TEXT NOT NULL, "
                       "start INTEGER NOT NULL, end INTEGER, how TEXT)")
            db.execute("INSERT INTO takes (name, job, start) VALUES ('plain', 'p3', 1)")
        bots.split.done = None
        with redirect_stderr(io.StringIO()) as said:
            bots.split()
        self.assertIn("takes", said.getvalue())
        self.assertNotIn("takes", tables(bots.DB))
        self.assertEqual(len([t for t in tables(bots.DB) if t.startswith("takes_left_")]), 1)


class Names(Desk):
    """Contributors, tasks, what a letter is about and where it was passed on."""

    def setUp(self):
        super().setUp()
        bots.split.done = None
        self.muse = self.resident("muse")

    def column(self, path, sql):
        with closing(sqlite3.connect(path)) as db:
            return [r[0] for r in db.execute(sql)]

    def fill(self):
        number = self.send(self.muse, "m1")
        self.owner(desk.main, "ask", str(number), "Which build?")
        self.call(desk.HOME + "/letter", self.muse, form={"letter": str(number), "report": "The debug one."})
        self.assertEqual(self.take(self.muse, "m2"), 303)
        return number

    def test_way_back_and_again_renames_both_ways(self):
        self.fill()
        ident = self.column(bots.file_of("auth"), "SELECT uid FROM contributors")
        self.owner(bots.main, "unsplit")
        self.assertEqual(self.column(bots.DB, "SELECT name FROM bots"), ["muse"])
        self.assertEqual(self.column(bots.DB, "SELECT job FROM takes WHERE end IS NULL"), ["m2"])
        self.assertIn("m1", self.column(bots.DB, "SELECT job FROM moves"))
        self.assertEqual(self.column(bots.DB, "SELECT who FROM turns ORDER BY number"), ["owner", "bot"])
        bots.split.done = None
        found = json.loads(self.call(desk.HOME, self.muse, query="format=json")[2])
        self.assertEqual([t["by"] for t in found["letters"][0]["turns"]], ["owner", "bot"])
        self.assertEqual(self.column(bots.file_of("tasks"), "SELECT task FROM takes WHERE end IS NULL"), ["m2"])
        self.assertEqual(self.column(bots.DB, "SELECT who FROM turns ORDER BY number"), ["owner", "contributor"])
        self.assertEqual(self.column(bots.file_of("auth"), "SELECT uid FROM contributors"), ident)
        self.assertEqual(uuid.UUID(ident[0]).version, 7)

    def test_a_removed_name_is_not_given_to_a_newcomer(self):
        self.fill()
        ident = self.column(bots.file_of("auth"), "SELECT uid FROM contributors")
        self.owner(bots.main, "remove", "muse")
        self.assertEqual(self.call(desk.HOME, self.muse, query="format=json")[0], 401)
        with self.assertRaises(SystemExit):
            self.owner(bots.main, "invite", "muse")
        self.owner(bots.main, "return", "muse")
        self.assertEqual(self.column(bots.file_of("auth"), "SELECT uid FROM contributors"), ident)
        self.assertEqual(self.call(desk.HOME, self.muse, query="format=json")[0], 401)       # the former code stays off

    def test_return_after_the_access_ended(self):
        with self.assertRaises(SystemExit):                             # the access still runs
            self.owner(bots.main, "return", "muse")
        with closing(bots.database()) as db:
            db.execute("UPDATE contributors SET final_end = 1")
            db.execute("COMMIT")
        ident = self.column(bots.file_of("auth"), "SELECT uid FROM contributors")
        self.assertTrue(self.owner(bots.main, "return", "muse").startswith("fui_"))
        self.assertEqual(self.column(bots.file_of("auth"), "SELECT uid FROM contributors"), ident)
        self.assertEqual(self.column(bots.file_of("auth"), "SELECT count(*) FROM codes"), [0])

    def test_kind(self):
        self.owner(bots.main, "kind", "muse", "person")
        self.assertEqual(self.column(bots.file_of("auth"), "SELECT kind FROM contributors"), ["person"])
        with self.assertRaises(SystemExit):
            self.owner(bots.main, "kind", "muse", "robot")

    def test_about_and_sent(self):
        form = {"kind": "finding", "job": "m1", "title": "T", "report": "R", "about": "http://x"}
        self.assertEqual(self.call(desk.HOME + "/letter", self.muse, form=form)[0], 422)
        self.assertEqual(self.call(desk.HOME + "/letter", self.muse, form={**form, "about": "pr/1271"})[0], 303)
        with self.assertRaises(SystemExit):                             # it was not accepted yet
            self.owner(desk.main, "sent", "1")
        with closing(desk.database()) as db:
            db.execute("UPDATE letters SET state = 'accepted' WHERE id = 1")
            db.execute("COMMIT")
        self.assertIn("pr/1271", self.said(desk.main, "unsent"))
        self.owner(desk.main, "sent", "1")
        self.assertNotIn("pr/1271", self.said(desk.main, "unsent"))
        with self.assertRaises(SystemExit):                             # never twice
            self.owner(desk.main, "sent", "1", "elsewhere")

    def said(self, main, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            main(list(args))
        return out.getvalue()


del Desk        # its own tests run from test_dispatch

if __name__ == "__main__":
    unittest.main()
