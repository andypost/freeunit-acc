"""Bots that take requests by skill: a real server on a free port, real bots, a command in place of a model.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import sys
import time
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

    def spend(self, name, **form):
        code, body = self.desk(name, "spend", form or None)
        return code, json.loads(body) if body.startswith("{") else body

    def place(self, name, **form):
        code, said = self.spend(name, **(form or {"model": "m"}))
        self.assertEqual(code, 200, said)
        return said

    def test_two_programs_with_one_name_do_a_task_once(self):
        self.units(bob="")
        self.call("/tasks", {"title": "Одно дело", "do": "Сделай."})
        log = os.path.join(self.folder, "asked")
        slow = f"import sys, time; 'Одно дело' in sys.stdin.read() and open({log!r}, 'a').write('x'); time.sleep(1); print('Ответ.')"
        with ThreadPoolExecutor(2) as both:
            for run in both.map(lambda _: self.unit("bob", slow), range(2)):
                self.assertEqual(run.returncode, 0, run.stderr)
        with open(log) as f:
            self.assertEqual(f.read(), "x")
        self.assertEqual(next(t["state"] for t in self.state()["tasks"] if t["title"] == "Одно дело"), "done")

    def test_the_day_is_spent_and_the_owner_raises_the_limit(self):
        self.begin(bob=["docs"])
        self.assertEqual(self.call("/money", {"cents": "0,5"})[0], 303)       # an answer of unknown price counts 1 cent
        run = self.unit("bob", ANSWER)
        self.assertIn("дневной предел", run.stderr)
        self.assertEqual(self.request(), "open")
        for path in ("/", "/now", "/state", "/money"):
            self.assertIn("дневной предел, 0,5 цента: bob", self.call(path)[1], path)
        self.assertEqual(self.call("/money", {"cents": "x"})[0], 422)
        self.assertEqual(self.call("/money", {"cents": "1,5"})[0], 303)
        self.assertNotIn("дневной предел, ", self.call("/now")[1])
        self.unit("bob", ANSWER)
        self.assertEqual(self.request(), "done")
        self.assertEqual(self.spend("bob")[1]["you"], {"spent": 0.01, "answers": 1, "unknown": 1})
        self.assertIn("bob</strong>: 1,0 цента", self.call("/money")[1])
        self.assertEqual(self.spend("ada", model="m")[0], 409)
        self.assertIn("не помещается", self.call("/money")[1])

    def test_an_answer_in_the_town_hall_costs_money_too(self):
        self.units(bob="")
        model = ("import sys; t = sys.stdin.read(); print('Готово' if 'JSON' not in t else '{\"id\": \"hall-1\", \"why\": \"польза\"}' if 'hall-1' in t "
                 "else '{\"title\": \"Идея\", \"do\": \"Текст\", \"why\": \"зачем\"}')")
        with open(play.desk.TASKS, "w") as f:
            f.write('{"tasks": []}')
        for answers, what in enumerate(("propose", "vote"), 1):
            self.call("/hall/ask", {"what": what})
            self.assertEqual(self.unit("bob", model).returncode, 0)
            self.assertEqual(self.spend("bob")[1]["you"]["answers"], answers, what)

    def test_a_free_model_needs_no_money(self):
        self.begin(bob=["docs"])
        self.call("/money", {"cents": "0"})
        run = play.subprocess.run([*self.game.command("bob", sys.executable), "--pause", "0.05", "--once", "--price", "0", "--run",
                                   play.shlex.join([sys.executable, "-c", ANSWER])], timeout=60, capture_output=True, text=True, check=False)
        self.assertEqual((run.returncode, self.request()), (0, "done"), run.stderr)
        self.assertEqual(self.spend("bob")[1]["spent"], 0)

    def test_a_place(self):
        self.units(ada="", bob="")
        first = self.place("ada")
        self.assertEqual(first["most"], 0.01)
        code, said = self.spend("ada", model="m")
        self.assertEqual((code, said["why"]), (409, "busy"))
        self.assertEqual(self.spend("bob", place=first["place"], end="1")[0], 422)         # of another unit
        self.assertEqual(self.place("ada", place=first["place"], minutes="9")["until"] // 60, (time.time() + 540) // 60)
        self.place("ada", place=first["place"], end="1", cost="0.0004")
        self.assertEqual(self.spend("ada", place=first["place"], end="1")[0], 422)
        self.assertEqual(self.place("bob")["most"], 0.0004)                                 # the last price of this model
        second = self.place("ada")
        self.place("ada", place=second["place"], end="1", unused="1")
        self.assertEqual(self.spend("ada")[1]["you"], {"spent": 0.0004, "answers": 1, "unknown": 0})
        for bad in ({"most": "-1"}, {"most": "nan"}, {"minutes": "0"}, {"minutes": "99"}):
            self.assertEqual(self.spend("ada", **bad)[0], 422, bad)
        self.assertEqual(self.call("/control/bot/desk/spend", {"model": "m"})[0], 401)

    def test_a_program_that_vanished_gives_its_place_back(self):
        self.units(ada="")
        first = self.place("ada")
        with play.spend.database() as db:
            db.execute("UPDATE places SET until = 1")
        second = self.place("ada")
        self.assertEqual(self.spend("ada", place=first["place"])[0], 409)                   # it woke up too late
        self.assertEqual(self.spend("ada")[1]["spent"], 0.02)
        self.place("ada", place=first["place"], end="1", cost="0.003")                       # but its price counts
        self.assertEqual(self.spend("ada")[1]["spent"], 0.013)
        self.assertEqual(self.spend("ada")[1]["held"], second["most"])
        with play.spend.database() as db:                                                   # the next day
            db.execute("UPDATE places SET time = ?", (play.spend.day() - 1,))
        self.assertEqual(self.spend("ada")[1]["spent"], 0)

    def test_many_at_once_stay_within_the_limit(self):
        names = [f"u{n}" for n in range(12)]
        self.units(**dict.fromkeys(names, ""))
        self.call("/money", {"cents": "4"})
        with ThreadPoolExecutor(12) as all_:
            codes = list(all_.map(lambda n: self.spend(n, model="new")[0], names))
        self.assertEqual(sorted(codes), [200] * 4 + [409] * 8)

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
