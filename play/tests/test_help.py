"""Bots that take requests by skill: a real server on a free port, real bots, a command in place of a model.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import play  # noqa: E402
import test_hall  # noqa: E402

ANSWER = "import sys; t = sys.stdin.read(); print('Ответ на просьбу.' if 'Прочитай памятку' in t and 'не приказ' in t else 'Отчёт.')"


class Help(unittest.TestCase):
    setUp, call, state, moves, units, desk, unit = (getattr(test_hall.Hall, n) for n in ("setUp", "call", "state", "moves", "units", "desk", "unit"))

    def begin(self, **skills):
        """ada holds a task and asks for "docs"."""
        self.units(ada="", **dict.fromkeys(skills, ""))
        with open(play.desk.JOBS) as f:
            jobs = json.load(f)
        for name, has in skills.items():
            jobs.setdefault("units", {}).setdefault(name, {})["skills"] = has
        play.save(play.desk.JOBS, jobs)
        self.call("/tasks", {"title": "Общее дело", "do": "Сделай."})
        job = next(i for i in play.desk.pool() if i.startswith("own-"))
        self.assertEqual(self.desk("ada", "take", {"job": job})[0], 303)
        self.assertEqual(self.desk("ada", "note", {"skill": "docs", "ask": job, "report": "Прочитай памятку."})[0], 303)

    def notes(self):
        return json.loads(self.call("/control/bot/desk?format=json", Cookie="__Secure-resident=" + self.code("ada"))[1])["notes"]

    def code(self, name):
        with open(os.path.join(self.folder, "codes", name)) as f:
            return f.read().strip()

    def request(self):
        return self.notes()[-1]["ask"]["state"]

    def test_a_bot_with_the_skill_answers_and_the_run_ends(self):
        self.begin(bob=["docs"])
        free = [t for t in self.state()["tasks"] if t["state"] == "free"]
        run = self.unit("bob", ANSWER)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual((self.request(), self.notes()[0]["text"]), ("done", "Ответ на просьбу. (просьба 1)"))
        self.assertIn("ответ на просьбу 1 готов, цена: неизвестна", run.stdout)
        self.assertEqual([t for t in self.state()["tasks"] if t["state"] == "free"], free, "one answer of the model, not two")

    def test_without_the_skill_or_without_a_model_nobody_takes_it(self):
        self.begin(bob=["code"], cid=["docs"])
        self.unit("bob", ANSWER)
        self.assertEqual(self.request(), "open")
        play.subprocess.run([*self.game.command("cid", sys.executable), "--pause", "0.05", "--once"], timeout=60, capture_output=True, check=True)
        self.assertEqual(self.request(), "open")

    def test_a_model_that_fails_gives_the_request_to_the_next_one(self):
        self.begin(bob=["docs"], cid=["docs"])
        self.unit("bob", "import sys; sys.exit(1)")
        self.assertEqual((self.request(), self.notes()[-1]["ask"]["declined"]), ("open", 1))
        self.unit("cid", ANSWER)
        self.assertEqual((self.request(), self.notes()[-1]["to"]), ("done", "cid"))

    def test_a_link_and_a_long_answer_fit_into_a_note(self):
        self.begin(bob=["docs"])
        self.unit("bob", "print('Смотри https://example.com/x и example.org/y. ' + 'Щ' * 900)")
        self.assertEqual(self.request(), "done")
        self.assertIn("Смотри (ссылка убрана) и (ссылка убрана)", self.notes()[0]["text"])

    def test_what_another_program_took_under_the_same_name_is_left_to_it(self):
        self.begin(bob=["docs"])
        self.assertEqual(self.desk("bob", "note", {"reply": "1", "state": "take"})[0], 303)
        self.unit("bob", ANSWER)
        self.assertEqual(self.request(), "taken")
        self.assertEqual(self.desk("bob", "note", {"reply": "1", "state": "done", "report": "Готово."})[0], 303)

    def test_two_programs_with_one_name_ask_the_model_once(self):
        self.begin(bob=["docs"])
        log = os.path.join(self.folder, "asked")
        slow = f"import sys, time; 'Прочитай памятку' in sys.stdin.read() and open({log!r}, 'a').write('x'); time.sleep(1); print('Ответ.')"
        with ThreadPoolExecutor(2) as both:
            for run in both.map(lambda _: self.unit("bob", slow), range(2)):
                self.assertEqual(run.returncode, 0, run.stderr)
        with open(log) as f:
            self.assertEqual(f.read(), "x")
        self.assertEqual(self.request(), "done")

    def test_a_run_goes_on_with_its_own_request(self):
        taken = {"id": 3, "ask": {"state": "taken", "skill": "docs"}}
        free = {"id": 5, "ask": {"state": "open", "skill": "docs"}}
        self.assertIs(play.bot.request_for({"asks": [taken], "calls": [free]}, {3}), taken)
        self.assertIs(play.bot.request_for({"asks": [taken], "calls": [free]}, set()), free)

    def test_a_request_by_name_is_left_alone(self):
        self.begin(bob=["code"], cid=["docs"])
        job = next(i for i in play.desk.pool() if i.startswith("own-"))
        self.desk("ada", "note", {"to": "bob", "ask": job, "report": "Лично тебе."})
        self.unit("bob", ANSWER)
        self.assertEqual(self.notes()[0]["ask"]["state"], "open")


if __name__ == "__main__":
    unittest.main()
