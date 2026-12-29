"""The events of the town (fu-events/1): repeats, numbers, who may see what, and a reader that waits.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk  # noqa: E402
import bots  # noqa: E402
import desk  # noqa: E402
import events  # noqa: E402


def add(*args, **more):
    with closing(events.database()) as db:
        n = events.add(db, *args, **more)
        db.execute("COMMIT")
    return n


class Events(Desk):
    def setUp(self):
        super().setUp()
        self.muse, self.dot = self.resident("muse"), self.resident("dot")
        self.rule({"*": "owner"})

    def rule(self, rule, **more):
        with open(self.jobs + ".new", "w") as f:
            json.dump({"rules": "", "bots": self.LISTS, "pulse": rule, **more}, f)
        os.replace(self.jobs + ".new", self.jobs)

    def step(self, kind, text="", secret=None):
        self.assertEqual(self.call(desk.HOME + "/step", secret or self.muse, {"kind": kind, "text": text, "job": ""})[0], 204)

    def get(self, query="", secret=""):
        status, _, text = self.call(desk.EVENTS, secret, query="format=json&" + query)
        self.assertEqual(status, 200, text)
        self.assertLess(len(text.encode()), 16_000)
        return json.loads(text)

    def test_a_repeat_is_one_row_with_a_count_and_a_new_number(self):
        with mock.patch.object(desk, "STEP_SAME", 0):
            self.step("write", "unitd is alive")
            self.step("run", secret=self.dot)       # another one in between does not end the row
            self.step("write", "unitd is alive")
        dot, muse = events.read()["events"]
        self.assertEqual((dot["who"], muse["who"], muse["times"], muse["text"]), ("dot", "muse", 2, "unitd is alive"))
        self.assertNotIn("times", dot)
        self.assertGreater(muse["n"], dot["n"])
        self.step("write", "unitd is gone")
        with mock.patch.object(desk, "STEP_SAME", 0):
            self.step("write", "unitd is alive")
        self.assertEqual([e.get("times", 1) for e in events.read()["events"]], [1, 2, 1, 1])

    def test_a_reader_goes_on_from_its_number(self):
        first = add("desk", "step", who="muse", kind="run")
        self.assertEqual([e["n"] for e in events.read(0)["events"]], [first])
        add("desk", "step", who="muse", kind="run")
        self.assertEqual(events.read(first)["events"][0]["times"], 2)
        found = events.read(first, new=True)
        self.assertEqual((found["events"], found["next"]), ([], first + 1))
        self.assertEqual(len(events.read(0, new=True)["events"]), 1)        # who never had it gets it, repeated or not
        self.assertEqual(events.read(found["next"])["events"], [])

    def test_a_long_list_comes_in_answers_under_16_kb(self):
        for i in range(700):
            add("desk", "step", who=f"unit-{i % 7}", kind="write", text=f"{i} " + "ж" * 60)
        seen, since, more = [], 0, True
        while more:
            found = events.read(since)
            self.assertLess(len(events.answer(found, "t", {}, True).encode()), 16_000)
            self.assertLess(len(events.answer(found, "t", {}, False).encode()), 16_000)
            seen, since, more = seen + [e["n"] for e in found["events"]], found["next"], found["more"]
        self.assertEqual(seen, list(range(1, 701)))
        self.assertEqual([e["n"] for e in events.read()["events"]], list(range(681, 701)))

    def test_events_that_were_thrown_away_are_not_missed_in_silence(self):
        with mock.patch.object(events, "KEPT", 3):
            for i in range(6):
                add("desk", "step", who="muse", text=str(i))
        self.assertTrue(events.read(2)["lost"])
        self.assertFalse(events.read(3)["lost"])
        self.assertEqual([e["n"] for e in events.read(2)["events"]], [4, 5, 6])
        found = events.read(99)                     # the number of another list
        self.assertTrue(found["lost"])
        self.assertEqual(found["next"], 6)

    def test_a_window_of_time(self):
        add("desk", "step", who="muse", text="old")
        with closing(events.database()) as db:
            db.execute("UPDATE events SET time = time - 100")
            db.execute("COMMIT")
        add("desk", "step", who="muse", text="new")
        self.assertEqual([e["text"] for e in events.read(after=int(time.time()) - 50)["events"]], ["new"])
        self.assertEqual(len(events.read(after=0)["events"]), 2)

    def test_only_a_change_of_a_thing_is_an_event(self):
        for state in (("works", ""), ("works", ""), ("off", ""), ("off", ""), ("works", ""), ("works", "")):
            events.states("sites", {"shop": state})
        events.states("sites", {})
        events.states("sites", {})
        found = events.read()["events"]
        self.assertEqual([(e["thing"], e["who"], e["what"], e.get("kind"), e.get("bad", False)) for e in found],
                         [("shop", None, "works", None, False), ("shop", None, "off", None, True),
                          ("shop", None, "works", "again", False), ("shop", None, "off", "removed", False)])

    def test_who_may_see_what(self):
        self.step("write", "a private line")
        events.states("sites", {"shop": ("off", "")})
        self.assertEqual(self.get()["events"], [])
        self.assertEqual(self.get(secret=self.dot)["events"], [])
        mine = self.get(secret=self.muse)["events"]
        self.assertEqual([e["text"] for e in mine], ["a private line"])
        self.rule({"*": "residents"}, units={"muse": {"purpose": "watches", "runs": "computer", "secret": "x"}})
        found = self.get(secret=self.dot)
        self.assertEqual([(e["who"], "text" in e) for e in found["events"]], [("muse", False)])
        self.assertEqual(found["units"], {"muse": {"kind": "agent", "runs": "computer", "of": None, "purpose": "watches"}})
        self.assertEqual(self.get()["events"], [])
        with mock.patch.object(desk, "SEE_ALL", True):
            self.assertEqual([e.get("thing") or e["text"] for e in self.get()["events"]], ["a private line", "shop"])

    def test_a_note_is_no_event(self):
        self.assertEqual(self.call(desk.HOME + "/note", self.muse, {"to": "dot", "report": "between us"})[0], 303)
        self.assertEqual(events.read()["events"], [])

    def test_start_and_stop(self):
        desk.unit_moves("muse", "start", "task", "m1")
        desk.unit_moves("muse", "stop", "failed")
        start, stop = events.read()["events"]
        self.assertEqual((start["why"], start["job"], stop["why"], stop["bad"]), ("task", "m1", "failed", True))
        with self.assertRaises(desk.Refused):
            desk.unit_moves("muse", "start", "boredom")

    def test_a_reader_waits_only_where_there_is_room(self):
        began = time.monotonic()
        self.get("since=0&wait=5")
        self.assertLess(time.monotonic() - began, 1)
        with mock.patch.object(desk, "waiters", threading.Semaphore(1)), mock.patch.object(desk, "SEE_ALL", True):
            late = threading.Timer(0.6, add, ("sites", "off"), {"thing": "shop"})
            late.start()
            found = self.get("since=0&wait=10")
            late.join()
            self.assertEqual(found["events"][0]["thing"], "shop")
            self.assertLess(time.monotonic() - began, 5)
            self.assertEqual(self.get(f"since={found['next']}&wait=1")["events"], [])
            self.assertTrue(desk.waiters.acquire(blocking=False))           # the place is free again

    def test_a_number_that_is_none(self):
        self.assertEqual(self.call(desk.EVENTS, query="since=x")[0], 400)

    def test_the_owner_says_that_a_unit_started(self):
        env = {**os.environ, "CONTROL_BOT_DB": bots.DB, "DESK_JOBS": desk.JOBS, "DESK_TASKS": desk.TASKS}
        program = os.path.join(os.path.dirname(desk.__file__), "desk.py")
        for why, good in (("schedule", True), ("boredom", False)):
            run = subprocess.run([sys.executable, program, "unit", "muse", "start", why], env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode == 0, good, run.stderr)
        self.assertEqual([e["why"] for e in events.read()["events"]], ["schedule"])


if __name__ == "__main__":
    unittest.main()
