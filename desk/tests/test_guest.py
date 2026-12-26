"""A bot of somebody else: smaller shares, so that one that runs wild cannot fill or block the desk.

  python3 -I -m unittest discover -s desk/tests
"""

import os
import sys
import unittest
from contextlib import closing

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import bots  # noqa: E402
import desk  # noqa: E402
from test_dispatch import Desk  # noqa: E402


class Guest(Desk):
    def setUp(self):
        super().setUp()
        desk.calls.clear()
        self.own, self.guest = self.resident("muse"), self.resident("plain")
        self.change("UPDATE contributors SET guest = 1 WHERE name = 'plain'")

    def change(self, sql):
        with closing(bots.database()) as db:
            db.execute(sql)
            db.execute("COMMIT")

    def test_five_letters_wait(self):
        sent = [self.send(self.guest, f"p{i}", report=f"Report {i}.") for i in range(1, 7)]
        self.assertEqual([s is None for s in sent], [False] * 5 + [True])
        for i in range(1, 6):
            self.assertIsNotNone(self.send(self.own, f"m{i}", report=f"Report {i}."))

    def test_stopped_before_the_desk_is_touched(self):
        self.change("UPDATE contributors SET paused = 1 WHERE name = 'plain'")
        self.assertIsNone(self.send(self.guest, "p1"))
        self.assertEqual(self.call(desk.HOME, self.guest, query="format=json")[0], 401)
        self.assertIsNotNone(self.send(self.own, "m1"))

    def test_thirty_requests_a_minute(self):
        got = [self.call(desk.HOME, self.guest, query="format=json")[0] for _ in range(31)]
        self.assertEqual(got, [200] * 30 + [429])
        self.assertEqual(self.call(desk.HOME, self.own, query="format=json")[0], 200)

    def test_reads_only_its_own_jobs(self):
        self.assertIn("The rules.", self.call(desk.JOB + "plain", self.guest)[2])
        self.assertNotIn("The rules.", self.call(desk.JOB + "muse", self.guest)[2])    # only the titles, as anybody
        self.assertIn("The rules.", self.call(desk.JOB + "plain", self.own)[2])


if __name__ == "__main__":
    unittest.main()
