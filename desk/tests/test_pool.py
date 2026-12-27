"""The pool: one resident holds a task at a time, for a term; see docs/dispatch.md.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, desk, job  # noqa: E402


def task(name, **more):
    return {"id": name, "title": f"Title of {name}", "do": f"Text of {name}", "minutes": 5, "done_when": "Done.", **more}


class Pool(Desk):
    def setUp(self):
        super().setUp()
        with open(desk.TASKS, "w") as f:
            json.dump({"tasks": [task("one", one=True), task("open")]}, f)
        self.muse, self.dot = self.resident("muse"), self.resident("dot")

    def post(self, secret, job="one", **form):
        status, _, text = self.call(desk.HOME + "/take", secret, {"job": job, **form})
        return status, text

    def pool(self, name, secret):
        return {t["job"]: t for t in self.view(name, secret)[0]["pool"]}

    def pass_minutes(self, minutes):
        with closing(desk.database()) as db:
            db.execute("UPDATE takes SET start = start - ?, until = until - ?", (minutes * 60, minutes * 60))
            db.execute("COMMIT")

    def test_only_one_resident_holds_a_task(self):
        self.assertEqual(self.post(self.muse)[0], 303)
        status, text = self.post(self.dot)
        self.assertEqual(status, 422)
        self.assertIn("muse holds this task", text)
        self.assertEqual(self.pool("dot", self.dot), {})
        self.assertIn("until", self.pool("muse", self.muse)["one"])

    def test_a_task_without_the_field_is_not_in_the_pool(self):
        self.assertNotIn("open", self.pool("muse", self.muse))
        self.assertEqual(self.post(self.muse, "open")[0], 422)

    def test_who_puts_it_back_says_why_and_the_next_one_reads_the_note(self):
        self.post(self.muse)
        self.post(self.muse, note="Read half.\r\nThe rest is in the parser.")
        self.assertEqual(self.post(self.muse, back="1")[0], 422, "no reason")
        self.assertEqual(self.post(self.muse, back="1", why="limit")[0], 303)
        found = self.pool("dot", self.dot)["one"]
        self.assertEqual((found["why"], found["back_from"], found["note_from"]), ("limit", "muse", "muse"))
        self.assertEqual(found["note"], "Read half.\nThe rest is in the parser.")
        self.assertEqual(self.post(self.dot)[0], 303)
        self.assertIn("Read half.", self.call(desk.HOME, self.dot)[2])

    def test_a_silent_holder_loses_the_task(self):
        self.post(self.muse)
        self.pass_minutes(desk.TERM + 1)
        self.assertEqual(self.pool("dot", self.dot)["one"]["why"], "silent")
        self.assertEqual(self.post(self.dot)[0], 303)

    def test_the_journal_keeps_an_end_that_only_a_reader_saw(self):
        self.post(self.muse)
        self.pass_minutes(desk.TERM + 1)
        desk.town_json()                        # a reader, it commits nothing of its own
        with closing(desk.database()) as db:
            db.execute("ROLLBACK")
            found = [r["kind"] for r in db.execute("SELECT kind FROM moves WHERE what = 'back'")]
        self.assertEqual(found, ["silent"])

    def test_a_step_renews_the_term(self):
        self.post(self.muse)
        for _ in range(3):
            self.pass_minutes(desk.TERM - 1)
            self.assertEqual(self.call(desk.HOME + "/step", self.muse, {"kind": "read", "text": "Read", "job": ""})[0], 204)
        self.assertEqual(self.post(self.dot)[0], 422)

    def test_a_step_of_another_job_does_not_renew(self):
        self.post(self.muse)
        self.pass_minutes(desk.TERM - 1)
        self.call(desk.HOME + "/step", self.muse, {"kind": "read", "job": "m1"})
        self.pass_minutes(2)
        self.assertEqual(self.post(self.dot)[0], 303)

    def test_the_owner_gives_a_longer_term(self):
        with open(self.jobs, "w") as f:
            json.dump({"rules": "", "bots": self.LISTS, "term": {"muse": 120}}, f)
        desk.job_file.kept = (None, None)
        self.post(self.muse)
        self.pass_minutes(119)
        self.assertEqual(self.post(self.dot)[0], 422)

    def test_the_report_of_the_holder_closes_the_task_until_it_is_refused(self):
        self.post(self.muse)
        letter = self.send(self.muse, "one")
        self.assertEqual(self.pool("dot", self.dot), {})
        self.assertEqual(self.post(self.dot)[0], 422)
        self.settle("refuse", letter)
        self.assertEqual(self.post(self.dot)[0], 303)

    def test_the_report_of_an_old_holder_does_not_close_the_task(self):
        self.post(self.muse)
        self.pass_minutes(desk.TERM + 1)
        self.post(self.dot)
        self.assertIsNotNone(self.send(self.muse, "one"))
        self.assertIn("one", self.pool("dot", self.dot))

    def test_a_resident_holds_at_most_a_batch(self):
        with open(desk.TASKS, "w") as f:
            json.dump({"tasks": [task(f"t{n}", one=True) for n in range(desk.BATCH + 1)]}, f)
        taken = [self.post(self.muse, f"t{n}")[0] for n in range(desk.BATCH + 1)]
        self.assertEqual(taken, [303] * desk.BATCH + [422])

    def test_a_job_of_an_own_list_with_the_same_id_is_apart_from_the_pool(self):
        self.lists({"muse": [job("one")], "dot": []})
        self.assertEqual(self.post(self.muse)[0], 303)
        self.assertNotIn("until", self.pool("dot", self.dot)["one"])
        self.assertEqual(self.post(self.dot)[0], 303)
        self.assertEqual(self.post(self.muse, back="1")[0], 303)
        self.assertIn("until", self.pool("dot", self.dot)["one"], "the mark of muse is gone, the task of dot stays")
        self.assertEqual(self.post(self.dot, back="1", why="limit")[0], 303)

        self.post(self.muse)
        self.assertIsNotNone(self.send(self.muse, "one"))
        self.assertEqual(self.pool("dot", self.dot)["one"]["back_from"], "dot", "not muse, who had no task of the pool")
        self.assertEqual(self.post(self.dot)[0], 303)
        self.assertIsNotNone(self.send(self.dot, "one"))
        self.assertEqual(self.pool("dot", self.dot), {})

    def test_a_guest_reads_neither_the_pool_nor_the_note(self):
        self.post(self.muse)
        self.post(self.muse, note="Not for the street.")
        guest = self.view("muse")[0]
        self.assertNotIn("pool", guest)
        self.assertNotIn("Not for the street.", json.dumps(guest) + desk.town_json())


if __name__ == "__main__":
    unittest.main()
