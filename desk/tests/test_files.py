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
from contextlib import closing, redirect_stderr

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
        bots.split.done = None

    def test_tables_are_in_their_files(self):
        self.fill()
        self.assertFalse(tables(bots.DB) & MOVED)
        self.assertIn("letters", tables(bots.DB))
        for name, moved in bots.FILES.items():
            self.assertEqual(tables(bots.file_of(name)), set(moved), name)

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


del Desk        # its own tests run from test_dispatch

if __name__ == "__main__":
    unittest.main()
