"""The pulse of the town (fu-pulse/1): who is at work, and who may see it.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk  # noqa: E402
import bots  # noqa: E402
import desk  # noqa: E402


class Pulse(Desk):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, desk, "PULSE_KEPT", desk.PULSE_KEPT)
        desk.PULSE_KEPT = 0
        self.muse, self.dot = self.resident("muse"), self.resident("dot")
        self.rule({"*": "all"})

    def rule(self, rule, **more):
        with open(self.jobs + ".new", "w") as f:
            json.dump({"rules": "", "bots": self.LISTS, "pulse": rule, **more}, f)
        os.replace(self.jobs + ".new", self.jobs)

    def step(self, kind, text="", job="", secret=None):
        self.assertEqual(self.call(desk.HOME + "/step", secret or self.muse, {"kind": kind, "text": text, "job": job})[0], 204)

    def pulse(self, secret=""):
        status, _, text = self.call(desk.PULSE, secret, query="format=json")
        self.assertEqual(status, 200)
        return json.loads(text)

    def bot(self, name="muse", secret=""):
        return next((b for b in self.pulse(secret)["bots"] if b["name"] == name), None)

    def later(self, seconds):
        """As if everything so far was so many seconds earlier."""
        with closing(desk.database()) as db:
            db.execute("UPDATE moves SET time = time - ?", (seconds,))
            db.execute("UPDATE takes SET start = start - ?", (seconds,))
            db.execute("COMMIT")

    def take(self, job="m1"):
        self.assertEqual(self.call(desk.HOME + "/take", self.muse, {"job": job})[0], 303)

    def test_silence_is_no_data_and_not_free(self):
        self.assertEqual((self.bot()["state"], self.bot()["seen"], self.bot()["ago"]), ("nodata", None, None))
        self.step("done")
        self.assertEqual(self.bot()["state"], "free")
        self.later(desk.FRESH)
        self.assertEqual((self.bot()["state"], self.bot()["does"]), ("nodata", None))

    def test_a_step_says_what_the_bot_does(self):
        self.step("search")
        self.assertEqual((self.bot()["state"], self.bot()["does"]), ("works", "search"))
        self.step("wait")
        self.assertEqual(self.bot()["state"], "waits")

    def test_a_job_that_takes_longer(self):
        self.take()
        self.step("read", job="m1")
        self.assertEqual((self.bot()["state"], self.bot()["job"], self.bot()["title"]), ("works", "m1", "Title of m1"))
        self.later(desk.USUAL)
        self.assertEqual(self.bot()["state"], "thinks")
        self.later(desk.USUAL)
        self.assertEqual(self.bot()["state"], "gone")
        self.step("run", job="m1")
        self.assertEqual(self.bot()["state"], "long")

    def test_a_job_without_any_step_raises_no_alarm(self):
        self.take()
        self.later(10 * desk.USUAL)
        self.assertEqual(self.bot()["state"], "nodata")

    def test_a_word_of_the_owner_is_no_sign_of_life(self):
        letter = self.send(self.muse, "m1")
        self.later(5000)
        self.settle("refuse", letter)
        self.assertGreaterEqual(self.bot()["ago"], 5000)

    def test_the_limit_of_steps_is_not_silence(self):
        self.addCleanup(setattr, desk, "STEPS_DAY", desk.STEPS_DAY)
        desk.STEPS_DAY = 1
        self.step("read")
        self.later(desk.FRESH)
        self.assertEqual(self.bot()["state"], "limit")

    def test_nothing_is_open_until_the_owner_says_so(self):
        self.lists(self.LISTS)
        self.step("read")
        self.assertEqual(self.pulse()["bots"], [])
        self.assertEqual([b["name"] for b in self.pulse(self.muse)["bots"]], ["muse"])
        self.assertIn("muse\tworks", self.owner(desk.main, "pulse"))

    def test_each_bot_has_its_own_readers(self):
        self.rule({"*": "residents", "muse": "owner"})
        self.assertEqual(self.pulse()["bots"], [])
        self.assertEqual([b["name"] for b in self.pulse(self.dot)["bots"]], ["dot"])
        self.rule({"*": "owner", "dot": "all"})
        self.assertEqual([b["name"] for b in self.pulse()["bots"]], ["dot"])
        self.rule({"*": "ALL"})                     # a mistake closes
        self.assertEqual(self.pulse()["bots"], [])

    def test_who_lost_access_sees_nothing_and_is_not_seen(self):
        self.rule({"*": "residents"})
        self.owner(bots.main, "remove", "muse")
        self.assertEqual(self.pulse(self.muse)["bots"], [])
        self.assertIsNone(self.bot("muse", self.dot))

    def test_the_text_of_a_step_stays_with_the_owner(self):
        self.step("read", text="only-for-the-owner")
        for query in ("", "format=json"):
            self.assertNotIn("only-for-the-owner", self.call(desk.PULSE, self.muse, query=query)[2])

    def test_plain_lines_for_curl(self):
        self.take()
        self.step("run", job="m1")
        status, headers, text = self.call(desk.PULSE)
        self.assertEqual((status, headers["Content-Type"]), (200, "text/plain; charset=utf-8"))
        self.assertIn("muse\tworks\trun\t0s\tTitle of m1\n", text)
        self.assertIn("dot\tnodata\t-\t-\t-\n", text)

    def test_an_answer_fits_into_16_kb(self):
        found = {"format": "fu-pulse/1", "town": "t", "at": "", "bots": [
            {"name": f"b{n}", "state": "works", "does": "run", "seen": "", "ago": 1, "job": "j", "title": "я" * 200} for n in range(100)]}
        for as_json in (False, True):
            self.assertLessEqual(len(desk.pulse_text(found, as_json).encode()), desk.PULSE_SIZE)
        answer = json.loads(desk.pulse_text(found, True))
        self.assertEqual(len(answer["bots"]) + answer["left_out"], 100)


if __name__ == "__main__":
    unittest.main()
