"""Requests by skill: a resident asks whoever can, and nobody decides who; see docs/dispatch.md.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, bots, desk, job  # noqa: E402

HANDS = ("ada", "bob", "cid", "dan", "eve")


class Skills(Desk):
    def setUp(self):
        super().setUp()
        self.units({n: ["docs"] for n in HANDS})
        self.muse = self.resident("muse")
        self.codes = {n: self.resident(n) for n in HANDS}

    def units(self, skills, **more):
        with open(self.jobs + ".new", "w") as f:
            json.dump({"rules": "", "bots": {"muse": [job(f"m{n}") for n in range(1, 6)], "plain": [], **{n: [] for n in HANDS}},
                       "units": {n: {"kind": "agent", "skills": s} for n, s in skills.items()}, **more}, f)
        os.replace(self.jobs + ".new", self.jobs)

    def note(self, secret, text="", **form):
        status, headers, page = self.call(desk.HOME + "/note", secret, {"report": text, **form})
        return status, int(headers["Location"].rpartition("=")[2]) if status == 303 else page

    def ask(self, text="Read this page.", **form):
        status, number = self.note(self.muse, text, **{"skill": "docs", "ask": "m1", **form})
        self.assertEqual(status, 303, number)
        return number

    def answer(self, name, number, state, text=""):
        return self.note(self.codes[name], text, reply=number, state=state)[0]

    def see(self, number):
        """Who may take the request now."""
        return [n for n in HANDS if number in [c["id"] for c in self.view(n, self.codes[n])[0]["calls"]]]

    def news(self, secret):
        return json.loads(self.call(desk.HOME, secret, query="format=news")[2])

    def sent(self, number):
        found = json.loads(self.call(desk.HOME, self.muse, query="format=json")[2])["notes"]
        return next(n for n in found if n["id"] == number)

    def pass_hours(self, hours):
        with closing(desk.database()) as db:
            db.execute("UPDATE requests SET until = until - ?", (hours * 3600,))
            db.execute("UPDATE notes SET time = time - ?", (hours * 3600,))
            db.execute("COMMIT")

    def journal(self):
        with closing(desk.database()) as db:
            found = [(r["what"], r["name"]) for r in db.execute("SELECT * FROM moves ORDER BY n")]
            db.execute("COMMIT")
        return found

    def test_the_first_who_takes_it_has_it_and_the_result_goes_to_the_sender(self):
        number = self.ask()
        first, second, _ = self.see(number)
        self.assertEqual(self.news(self.codes[first])["calls"], 1)
        self.assertEqual(self.answer(first, number, "take"), 303)
        self.assertEqual(self.answer(second, number, "take"), 422)
        self.assertEqual(self.see(number), [])
        self.assertEqual((self.sent(number)["to"], self.sent(number)["ask"]["state"]), (first, "taken"))
        self.assertEqual(self.answer(first, number, "done", "It is clear."), 303)
        self.assertEqual(self.sent(number)["ask"]["state"], "done")
        self.assertEqual(self.sent(number + 1)["text"], "It is clear.")
        self.assertEqual(self.journal(), [("request", "muse"), ("agree", first), ("help", first)])

    def test_three_see_it_at_first_and_more_with_every_hour(self):
        number = self.ask()
        self.assertEqual(len(self.see(number)), desk.ASKED)
        self.pass_hours(1)
        self.assertEqual(self.see(number), list(HANDS))

    def test_who_does_not_see_it_cannot_take_it_or_read_it(self):
        number = self.ask("A text of its own.")
        hidden = next(n for n in HANDS if n not in self.see(number))
        self.assertEqual(self.answer(hidden, number, "take"), 422)
        for query in ("", "format=json", f"note={number}"):
            self.assertNotIn("A text of its own.", self.call(desk.HOME, self.codes[hidden], query=query)[2])
        plain = self.resident("plain")
        self.assertEqual(self.note(plain, reply=number, state="take")[0], 422)
        self.assertEqual(self.view("plain", plain)[0]["calls"], [])
        self.assertNotIn("calls", self.view("ada", plain)[0])

    def test_a_neighbour_declines_without_a_reason_and_the_next_one_sees_it(self):
        number = self.ask()
        first = self.see(number)[0]
        self.assertEqual(self.answer(first, number, "no", "Busy."), 422)
        self.assertEqual(self.answer(first, number, "no"), 303)
        self.assertEqual(len(self.see(number)), desk.ASKED)
        self.assertNotIn(first, self.see(number))
        self.assertEqual(self.answer(first, number, "take"), 422)
        told = self.sent(number)
        self.assertEqual((told["to"], told["ask"]["neighbours"], told["ask"]["declined"]), (None, 5, 1))
        self.assertNotIn(first, json.dumps(told))

    def test_when_all_declined_the_sender_learns_it(self):
        number, before = self.ask(), self.news(self.muse)["mark"]
        for _ in HANDS:
            self.assertEqual(self.answer(self.see(number)[0], number, "no"), 303)
        self.assertEqual(self.sent(number)["ask"]["state"], "declined")
        self.assertNotEqual(self.news(self.muse)["mark"], before)

    def test_who_took_it_can_give_it_back_to_the_others(self):
        number = self.ask()
        first = self.see(number)[0]
        self.answer(first, number, "take")
        self.assertEqual(self.answer(first, number, "no"), 303)
        self.assertEqual(self.sent(number)["ask"]["state"], "open")
        second = self.see(number)[0]
        self.assertNotEqual(first, second)
        self.answer(second, number, "take")
        self.assertEqual(self.answer(second, number, "done", "Read."), 303)

    def test_nobody_took_it_in_time(self):
        number = self.ask()
        self.pass_hours(25)
        self.assertEqual(self.sent(number)["ask"]["state"], "expired")
        self.assertEqual(self.see(number), [])
        self.assertEqual(self.journal()[-1], ("lapse", "muse"))

    def test_only_for_an_own_job_and_only_while_the_sender_has_it(self):
        self.assertEqual(self.note(self.muse, "Read.", skill="docs")[0], 422)
        self.assertEqual(self.note(self.muse, "Read.", skill="docs", ask="m5")[0], 422)
        self.assertEqual(self.note(self.muse, "Read.", skill="docs", ask="m1", to="ada")[0], 422)
        number = self.ask()
        self.assertEqual(self.note(self.codes[self.see(number)[0]], "Read.", skill="docs", ask="m1")[0], 422, "not passed on")
        self.send(self.muse, "m1")
        self.assertEqual(self.see(number), [])

    def test_the_owner_writes_the_skills(self):
        self.assertEqual(self.view("muse", self.muse)[0]["skills"], {"docs": 5})
        status, page = self.note(self.muse, "Read.", skill="search", ask="m1")
        self.assertEqual(status, 422)
        self.assertIn("Skills here: docs.", page)
        number = self.ask()
        self.units({"ada": ["code"]})
        self.assertEqual(self.see(number), [])

    def test_the_sender_is_not_asked(self):
        self.units({"muse": ["docs"], "ada": ["docs"]})
        self.assertEqual(self.see(self.ask()), ["ada"])
        self.assertEqual(self.view("muse", self.muse)[0]["calls"], [])

    def test_limits_of_the_sender_and_of_who_helps(self):
        self.units({"ada": ["docs"]})
        numbers = [self.ask(f"Page {n}.") for n in range(desk.BATCH)]
        self.assertEqual(self.note(self.muse, "Page 5.", skill="docs", ask="m1")[0], 422)
        for number in numbers:
            self.assertEqual(self.answer("ada", number, "take"), 303)
        with closing(desk.database()) as db:
            self.assertFalse(desk.has_room(db, "ada"))
            db.execute("COMMIT")
        self.answer("ada", numbers[0], "done", "Read.")
        self.assertEqual(self.note(self.muse, "Page 1.", skill="docs", ask="m1")[0], 422, "the same text again")
        self.assertEqual(self.see(self.ask("Page 5.")), ["ada"])

    def test_a_paid_model_comes_last(self):
        self.addCleanup(setattr, desk, "PAID", desk.PAID)
        desk.PAID = {"ada": (100, 3), "bob": (100, 3)}
        self.assertEqual(self.see(self.ask()), ["cid", "dan", "eve"])

    def test_the_owner_sees_it_and_can_stop_it(self):
        number = self.ask()
        self.assertIn("muse to whoever has the skill docs", self.owner(desk.main, "notes"))
        self.send(self.muse, "m2")
        first = self.see(number)[0]
        self.owner(desk.main, "notes", "off")
        self.assertEqual(self.see(number), [])
        self.assertEqual(self.answer(first, number, "take"), 422)

    def test_the_page_has_buttons_and_the_form_has_the_skills(self):
        number = self.ask()
        self.assertIn('<option value="docs">docs: 5</option>', self.call(desk.HOME, self.muse)[2])
        self.assertIn("whoever has the skill docs", self.call(desk.HOME, self.muse)[2])
        page = self.call(desk.HOME, self.codes[self.see(number)[0]])[2]
        self.assertIn(f"Take request {number}", page)
        self.assertLess(len(page.encode()), 12000)

    def test_it_survives_the_way_back_to_an_older_desk(self):
        number = self.ask()
        before = self.see(number)
        self.owner(bots.main, "unsplit")
        bots.split.done = None
        self.assertEqual(self.see(number), before)


if __name__ == "__main__":
    unittest.main()
