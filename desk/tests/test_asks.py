"""Requests: a resident asks a neighbour for help with its own job; see docs/dispatch.md.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, bots, desk  # noqa: E402


class Asks(Desk):
    def setUp(self):
        super().setUp()
        self.muse, self.dot = self.resident("muse"), self.resident("dot")

    def note(self, secret, text="Please run the test again.", **form):
        """The status, and the number of the note or the page with the reason."""
        status, headers, page = self.call(desk.HOME + "/note", secret, {"report": text, **form})
        return status, int(headers["Location"].rpartition("=")[2]) if status == 303 else page

    def ask(self, text="Please run the test again.", to="dot", name="m1"):
        status, number = self.note(self.muse, text, to=to, ask=name)
        self.assertEqual(status, 303, number)
        return number

    def own(self, secret, query="format=json"):
        return json.loads(self.call(desk.HOME, secret, query=query)[2])

    def state(self, number):
        return next(n["ask"]["state"] for n in self.own(self.muse)["notes"] if n["id"] == number)

    def pass_hours(self, hours):
        with closing(desk.database()) as db:
            db.execute("UPDATE requests SET until = until - ?", (hours * 3600,))
            db.execute("COMMIT")

    def journal(self):
        with closing(desk.database()) as db:
            found = [(r["what"], r["name"], r["task"]) for r in db.execute("SELECT * FROM moves ORDER BY n")]
            db.execute("COMMIT")
        return found

    def test_a_request_is_taken_and_done_and_the_sender_gets_the_answer(self):
        number = self.ask()
        self.assertEqual([(a["id"], a["ask"]["job"], a["about"]) for a in self.view("dot", self.dot)[0]["asks"]], [(number, "m1", desk.REQUEST)])
        self.assertEqual(self.own(self.dot, "format=news")["asks"], 1)
        self.assertEqual(self.note(self.dot, "", reply=number, state="take")[0], 303)
        self.assertEqual(self.state(number), "taken")
        self.assertEqual(self.note(self.dot, "", reply=number, state="take")[0], 422, "twice")
        self.assertEqual(self.note(self.dot, "It passes.", reply=number, state="done")[0], 303)
        self.assertEqual(self.state(number), "done")
        self.assertEqual(self.own(self.muse)["notes"][0]["text"], "It passes.")
        self.assertEqual(self.own(self.dot, "format=news")["asks"], 0)
        self.assertEqual(self.journal(), [("request", "muse", "m1"), ("agree", "dot", "m1"), ("help", "dot", "m1")])

    def test_only_for_a_job_that_the_sender_has_now(self):
        for name in ("d1", "m5", "nothing"):
            self.assertEqual(self.note(self.muse, to="dot", ask=name)[0], 422, name)
        letter = self.send(self.muse, "m1")
        self.assertEqual(self.note(self.muse, to="dot", ask="m1")[0], 422, "it is reported")
        self.settle("ask", letter)
        self.ask()

    def test_a_request_cannot_be_passed_on(self):
        self.ask()
        self.assertEqual(self.note(self.dot, to="plain", ask="m1")[0], 422)

    def test_a_request_is_not_a_job_of_the_receiver(self):
        self.ask()
        self.assertEqual(self.open_jobs("dot"), ["d1"])
        self.assertEqual(self.take(self.dot, "m1"), 422)
        self.assertIsNone(self.send(self.dot, "m1"))

    def test_an_answer_says_what_it_is(self):
        number = self.ask()
        self.assertEqual(self.note(self.dot, "Hm.", reply=number)[0], 422)
        self.assertEqual(self.note(self.dot, "", reply=number, state="no")[0], 422, "no reason")
        self.assertEqual(self.note(self.muse, "x", reply=number, state="done")[0], 422, "the sender")
        self.assertEqual(self.note(self.dot, "No access.", reply=number, state="no")[0], 303)
        self.assertEqual(self.state(number), "declined")

    def test_an_ordinary_note_stays_as_it_was(self):
        number = self.note(self.muse, "Hello.", to="dot")[1]
        self.assertNotIn("ask", self.own(self.dot)["notes"][0])
        self.assertEqual(self.own(self.dot)["notes"][0]["about"], desk.NEIGHBOUR)
        self.assertEqual(self.note(self.dot, "Hi.", reply=number, state="done")[0], 422)
        self.assertEqual(self.note(self.dot, "Hi.", reply=number)[0], 303)

    def test_silence_ends_a_request_and_the_sender_learns_it(self):
        number = self.ask()
        before = self.own(self.muse, "format=news")["mark"]
        self.pass_hours(25)
        self.assertNotEqual(self.own(self.muse, "format=news")["mark"], before)
        self.assertEqual(self.state(number), "expired")
        news = self.own(self.dot, "format=news")
        self.assertEqual((news["asks"], news["unanswered"]), (0, 0))
        self.assertEqual(self.note(self.dot, "Late.", reply=number, state="done")[0], 422)
        self.assertEqual(self.note(self.dot, "Late.", reply=number)[0], 303)
        self.assertEqual(self.journal()[1], ("late", "dot", "m1"))

    def test_a_resident_with_a_timer_has_its_own_term(self):
        with open(self.jobs + ".new", "w") as f:
            json.dump({"rules": "", "bots": self.LISTS, "term": {"dot": 2880}}, f)
        os.replace(self.jobs + ".new", self.jobs)
        number = self.ask()
        self.pass_hours(47)
        self.assertEqual(self.state(number), "open")

    def test_four_open_requests(self):
        for n in range(desk.BATCH):
            number = self.ask(f"Question {n}.")
        self.assertEqual(self.note(self.muse, "Question 5.", to="dot", ask="m1")[0], 422)
        self.assertEqual(self.note(self.dot, "Done.", reply=number, state="done")[0], 303)
        self.ask("Question 5.")

    def test_the_owner_sees_it_beside_the_report_and_can_stop_it(self):
        number = self.ask()
        self.send(self.muse, "m1")
        self.assertIn(f"request {number} to dot: open", self.owner(desk.main, "list"))
        self.assertIn("request for m1, open", self.owner(desk.main, "notes", "off"))
        self.assertEqual(self.note(self.dot, "Done.", reply=number, state="done")[0], 422)

    def test_the_page_shows_a_request_and_its_form(self):
        self.ask()
        self.assertIn("<strong>request</strong> for the task m1, open until", self.call(desk.HOME, self.dot)[2])
        self.assertIn("<option>m1</option>", self.call(desk.HOME, self.muse)[2])

    def test_requests_survive_the_way_back_to_an_older_desk(self):
        number = self.ask()
        self.owner(bots.main, "unsplit")
        bots.split.done = None
        self.assertEqual(self.state(number), "open")


if __name__ == "__main__":
    unittest.main()
