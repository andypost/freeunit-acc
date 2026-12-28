"""Duels and reputation, with recorded answers: small programs named pi and claude print what the real ones do.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import play  # noqa: E402
import test_play  # noqa: E402

PI = f"""#!{sys.executable}
import json, os, sys, time
if "--version" in sys.argv:
    sys.exit(print("1.12.0"))
task = sys.stdin.read()
model = sys.argv[sys.argv.index("--model") + 1].partition("/")[2] if "--model" in sys.argv else "own/default"
if "СТОЙ" in task:
    time.sleep(60)
bad = "broken" in model
text = "" if bad or "ТИХО" in task else ("Б" * 7000 + "\\n<b>конец</b>" if "ДЛИННО" in task else "Ответ <i>" + str(len(model)))
print(json.dumps({{"type": "message_end", "message": {{"role": "user", "content": []}}}}))
print(json.dumps({{"type": "message_end", "message": {{"role": "assistant", "content": [{{"type": "text", "text": text}}], "model": model,
    "stopReason": "error" if bad else "stop", "errorMessage": "нет такой модели", "usage": {{"cost": {{"total": 0.0002}}}}}}}}))
print(json.dumps({{"type": "agent_settled"}}))
"""
CLAUDE = f"""#!{sys.executable}
import json, sys
if "--version" in sys.argv:
    sys.exit(print("2.1.9 (Claude Code)"))
sys.stdin.read()
print(json.dumps({{"is_error": False, "result": "Ответ от него", "total_cost_usd": 0.03, "modelUsage": {{"small-1": {{"outputTokens": 1}}, "big-5": {{"outputTokens": 9}}}}}}))
"""


class Duel(unittest.TestCase):
    call, state, moves, bot, finish = (getattr(test_play.Play, n) for n in ("call", "state", "moves", "bot", "finish"))

    def setUp(self):
        self.programs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.programs)
        for name, text in (("pi", PI), ("claude", CLAUDE)):
            path = os.path.join(self.programs, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(path, 0o755)
        env = mock.patch.dict(os.environ, {"PATH": f"{self.programs}:/usr/bin:/bin", "PI_CODING_AGENT_DIR": self.programs, "OPENROUTER_API_KEY": "x"})
        env.start()
        self.addCleanup(env.stop)
        play.bot.version.cache_clear()
        test_play.Play.setUp(self)
        self.addCleanup(lambda: self.game.duels.close())
        self.one, self.two = "deepseek/deepseek-v4.1-flash", "openai/gpt-oss-120b"

    def fight(self, title="Девиз", first=None, second=None, **more):
        status, _ = self.call("/duels", {"title": title, "do": "Кратко.", "first": first or self.one, "second": second or self.two, **more})
        self.assertEqual(status, 303)
        end = time.time() + 20
        while (d := self.duels()[0])["state"] == "running" and time.time() < end:
            time.sleep(0.05)
        return d

    def duels(self):
        return json.loads(self.call("/duels?format=json")[1])["duels"]

    def reputation(self):
        r = json.loads(self.call("/reputation?format=json")[1])
        return {x["name"]: x for x in r["models"]}, {x["name"]: x for x in r["units"]}

    def test_names_are_hidden_until_the_choice(self):
        d = self.fight()
        self.assertEqual((d["state"], set(d)), ("ready", {"id", "at", "title", "state"}))
        for path in ("/", "/state", "/now", "/duel/1", "/duel/1?answer=1", "/duels?format=json", "/reputation", "/reputation?format=json"):
            text = self.call(path)[1]
            for word in (self.one, self.two, "0,02 цента"):
                self.assertNotIn(word, text, path)
        self.assertNotIn(self.one, self.call("/duels")[1].partition("Прошлые дуэли")[2])
        self.assertIn("Дуэль 1 ждёт вашего выбора", self.call("/")[1])
        self.assertIn("Ответ &lt;i&gt;", self.call("/duel/1")[1])
        self.assertEqual(self.call("/duel/1", {"choice": "2"})[0], 303)
        self.assertEqual(self.call("/duel/1", {"choice": "1"})[0], 422, "the choice stays")
        d = self.duels()[0]
        winner, loser = d["models"][1]["model"], d["models"][0]["model"]
        self.assertEqual({winner, loser}, {self.one, self.two})
        self.assertIn(f"Победа: {winner}, против {loser}.", self.call("/duel/1")[1])
        models, units = self.reputation()
        self.assertEqual([(models[n]["duels"], models[n]["won"], models[n]["cost"]) for n in (winner, loser)], [(1, 1, 200), (1, 0, 200)])
        self.assertEqual(units, {})
        self.assertIn("примерно 0,02 цента", self.call("/duels")[1])

    def test_the_events_of_a_duel_name_no_model(self):
        self.fight()
        self.call("/duel/1", {"choice": "1"})
        text = self.call("/events")[1]
        for part in ("дуэль 1</strong> ждёт вашего выбора", "дуэль 1</strong> выбор сделан"):
            self.assertIn(part, text)
        self.assertNotIn(self.one, self.call("/control/bot/events?format=json")[1])

    def test_the_order_is_by_chance(self):
        first = set()
        for _ in range(30):
            number = self.fight()["id"]
            self.call(f"/duel/{number}", {"choice": "both"})
            first.add(self.duels()[0]["models"][0]["model"])
            if len(first) == 2:
                break
        self.assertEqual(first, {self.one, self.two})
        self.assertEqual({m["won"] for m in self.reputation()[0].values()}, {0})

    def test_a_duel_without_two_answers_counts_for_nobody(self):
        self.assertEqual(self.call("/duels/models", {"model": "openrouter/x/broken"})[0], 303)
        d = self.fight(second="openrouter/x/broken", unknown=1)
        self.assertEqual(d["state"], "failed")
        self.assertIn("нет такой модели", self.call("/duel/1")[1])
        self.assertEqual(self.call("/duel/1", {"choice": "1"})[0], 422)
        self.assertEqual(self.reputation()[0], {})

    def today(self):
        return json.loads(self.call("/duels?format=json")[1])["today"]

    def test_what_the_duels_of_today_cost(self):
        self.assertEqual(self.today(), {"spent": 0, "unknown": 0, "limit": 200_000})
        self.assertIn("Сегодня дуэли потратили: 0. Их дневной предел: 20 центов.", self.call("/duels")[1])
        self.fight()
        self.fight("ТИХО")
        self.assertEqual(self.duels()[0]["state"], "failed")
        self.assertEqual(self.today()["spent"], 800, "an empty answer costs too")
        self.assertIn("Сегодня дуэли потратили: 0,08 цента.", self.call("/duels")[1])
        with play.duel.closing(play.duel.database()) as db:
            db.execute("UPDATE duels SET time = time - 86400 WHERE id = 1")
            db.execute("UPDATE answers SET cost = NULL WHERE duel = 2 AND place = 1")
            db.execute("COMMIT")
        self.assertEqual(self.today(), {"spent": 200, "unknown": 1, "limit": 200_000})
        self.assertIn("программа не назвала: 1,", self.call("/duels")[1])

    def test_a_duel_over_the_limit_does_not_start(self):
        self.call("/duels/models", {"model": "openrouter/x/new"})
        for text in ("", "-1", "много", "1001", "1e3"):
            status, page = self.call("/duels/limit", {"cents": text})
            self.assertEqual((status, "от 0 до 1000" in page), (422, True), text)
        self.assertEqual(self.call("/duels/limit", {"cents": "0,1"})[0], 303)
        self.assertIn("openrouter/x/new", self.call("/duels")[1], "the models stay")
        self.call("/duels/models", {"model": "openrouter/x/newer"})
        self.assertEqual(self.today()["limit"], 1000, "the limit stays")
        self.fight()                                # 0,04 цента, about 0,074 expected
        self.fight()                                # its own answers are known now: 0,04 more
        status, page = self.call("/duels", {"title": "Мой текст", "first": self.one, "second": self.two})
        self.assertEqual(status, 422)
        for part in ("не помещается в дневной предел. Предел 0,1 цента, сегодня потрачено: 0,08 цента, эта дуэль: примерно 0,04 цента", 'value="Мой текст"'):
            self.assertIn(part, page)
        self.call("/duels/limit", {"cents": "0"})
        status, page = self.call("/duels", {"title": "a", "first": self.one, "second": "openrouter/x/new", "unknown": 1})
        self.assertEqual((status, "не помещается" in page), (422, True))
        self.assertEqual(len(self.duels()), 2)

    def test_an_unknown_price_needs_consent(self):
        self.assertIn("обычная модель: цена пока неизвестна", self.call("/duels")[1])
        form = {"title": "Мой текст", "first": self.one, "second": "claude, обычная модель"}
        status, page = self.call("/duels", form)
        self.assertEqual((status, self.duels()), (422, []))
        for part in ("неизвестно, сколько стоит ответ claude, обычная модель", "может превысить предел", 'value="Мой текст"', 'name="unknown"'):
            self.assertIn(part, page)
        self.fight(second=form["second"], unknown=1)
        self.assertEqual(self.today()["spent"], 30_200)
        self.assertEqual(self.call("/duels", form)[0], 303, "the price is known now")

    def test_cents_in_words(self):
        self.assertEqual([play.duel.cents(n) for n in (0, 0.5, 1, 2, 11, 20, 21, 25, 112)],
                         ["0 центов", "0,5 цента", "1 цент", "2 цента", "11 центов", "20 центов", "21 цент", "25 центов", "112 центов"])

    def test_bad_forms(self):
        for first, second in ((self.one, self.one), (self.one, "rm -rf /")):
            status, text = self.call("/duels", {"title": "Мой текст", "first": first, "second": second})
            self.assertEqual(status, 422)
            self.assertIn('value="Мой текст"', text)
        for name in ("x; rm", "--model", "a/--b", "../x/y", "a/b c"):
            self.assertEqual(self.call("/duels/models", {"model": name})[0], 422, name)
        self.assertEqual(self.call("/duels", {"title": "a", "first": self.one, "second": self.two}, Origin="https://evil.example")[0], 403)
        for path in ("/duel/7", "/duel/x", "/duels/models", "/reputations"):
            self.assertEqual(self.call(path)[0], 404, path)

    def test_the_town_closes_during_a_duel(self):
        self.call("/duels", {"title": "СТОЙ", "first": self.one, "second": self.two})
        self.assertIn('id="wait"', self.call("/duel/1")[1])
        self.assertEqual(self.call("/duel/1?answer=1")[0], 404)
        self.assertEqual(self.call("/duels", {"title": "Ещё", "first": self.one, "second": self.two})[0], 422)
        start = time.time()
        self.game.duels.close()
        self.assertLess(time.time() - start, 9)
        self.assertEqual(self.duels()[0]["state"], "failed")

    def test_long_answers_fit(self):
        self.fight("ДЛИННО " + "я" * 190)
        for _ in range(23):
            with play.duel.closing(play.duel.database()) as db:
                db.execute("INSERT INTO duels (time, title, do, state) VALUES (1, ?, '', 'ready')", ("&" * 200,))
                db.execute("COMMIT")
        for path in ("/duel/1", "/duels", "/duels?format=json", "/duel/1?answer=2", "/"):
            self.assertLessEqual(len(self.call(path)[1].encode()), play.screen.ROOM, path)
        text = self.call("/duel/1?answer=2")[1]
        self.assertIn("Часть 2", text)
        self.assertIn("&lt;b&gt;конец", self.call("/duel/1?answer=2&part=2")[1])

    def judged(self, *letters):
        """Letters as the desk keeps them: (unit, model, way, good, branch, weight)."""
        with play.duel.closing(play.desk.database()) as db:
            for name, model, way, good, branch, weight in letters:
                db.execute("INSERT INTO letters (name, time, kind, task, text, report, state, model, way, branch, weight) VALUES (?, 1, 'finding', '', '', '', ?, ?, ?, ?, ?)",
                           (name, "accepted" if good else "refused", model, way, branch, weight))
            db.execute("COMMIT")

    def test_reports_tell_the_model_and_a_script_needs_none(self):
        self.finish(self.bot("smart", "--run", "claude -p"))
        self.call("/round", {})
        self.finish(self.bot("plain"))
        waits = {m["bot"]: m["letter"] for m in self.moves() if m["waits"]}
        self.assertIn("Трудность", self.call(f"/letter/{waits['smart']}")[1])
        self.call("/letter", {"id": waits["smart"], "good": 1, "branch": "code", "weight": 5})
        self.call("/letter", {"id": waits["plain"], "good": 1})
        models, units = self.reputation()
        self.assertEqual(set(models), {"big-5"})
        self.assertEqual((models["big-5"]["skill"], models["big-5"]["cost"]), ({"right": 1, "checked": 1, "proven": None}, 30000))
        self.assertEqual([(units[n]["xp"], units[n]["waits"], units[n]["hp"]) for n in ("smart", "plain")], [(5, 5, None), (1, 5, None)])
        life = units["smart"]["lives"][0]
        self.assertRegex(life["way"], r"^claude 2\.1\.9, промпт [0-9a-f]{6}$")
        self.assertEqual(set(life["skills"]), {"code"})
        self.assertEqual(units["plain"]["lives"][0]["way"], "bot.py без модели")
        text = self.call("/reputation")[1]
        for part in ("3,0 цента", "код: верно 1 из 1", "HP неизвестно", 'id="unit-plain"'):
            self.assertIn(part, text)
        self.assertEqual(json.loads(self.call("/reputation?format=trust")[1]),
                         {"format": "fu-trust/1", "sources": {"unit:plain": {"accepted": 1}, "unit:smart": {"accepted": 1}}})

    def test_a_returned_report_lowers_the_skill_and_not_the_experience(self):
        self.judged(("u", "a", "p", 1, "docs", 3), ("u", "a", "p", 0, "docs", None), ("u", "a", "p", 1, "docs", 0))
        u = self.reputation()[1]["u"]
        self.assertEqual((u["xp"], u["returned"], u["lives"][0]["skills"]["docs"]["right"]), (3, 1, 2))

    def test_a_new_incarnation_proves_its_skill_again(self):
        self.judged(*[("u", "old", "p", i >= 4, "code", 1) for i in range(20)], ("u", "new", "p", 1, "code", 1))
        models, units = self.reputation()
        self.assertEqual([(x["model"], x["now"], x["skills"]["code"]["proven"]) for x in units["u"]["lives"]], [("new", True, None), ("old", False, True)])
        self.assertEqual(units["u"]["xp"], 17)
        self.assertEqual(list(models), ["old", "new"])
        text = self.call("/reputation")[1]
        self.assertIn("80 %, доказан", text)
        self.assertIn("Раньше, для нынешнего не считается. old", text)

    def test_the_first_twenty_decide(self):
        s = play.reputation.Skill()
        for i in range(100):
            s.add(int(i >= 5), 1)
        self.assertEqual((s.proven, s.right), (False, 95))

    def test_strength_is_the_limit_that_ends_first(self):
        now = int(time.time())
        with play.duel.closing(play.desk.database()) as db:
            db.executemany("INSERT INTO limits VALUES ('u', ?, ?, ?, ?, 'contributor', 1)",
                           [("runs", 3, 10, None), ("money", 9, 10, now + 99), ("old", 0, 10, now - 1), ("words", 1, None, None)])
            self.assertEqual(play.reputation.strength(db, "u", now), 30)
            self.assertIsNone(play.reputation.strength(db, "nobody", now))
            db.execute("COMMIT")

    def test_people_are_apart(self):
        for name in ("vera", "robot"):
            self.call("/bots", {"name": name})
            self.judged((name, None, None, 1, None, None))
        self.game.owner("bots.py", "kind", "vera", "person")
        text = self.call("/reputation")[1]
        people, bots = text.partition("<h2>Люди</h2>")[2].split("<h2>Боты и скрипты</h2>")
        self.assertIn("vera", people)
        self.assertNotIn("robot", people)
        self.assertNotIn("vera", bots)
        self.assertNotIn("воплощение", people)

    def test_a_long_reputation_fits(self):
        self.judged(*[(f"u{i}" + "x" * 28, f"m{j}/" + "&" * 50, "ж" * 120, 1, b, 1) for i in range(12) for j in range(5) for b in ("code", "docs")])
        for path in ("/reputation", "/reputation?format=json"):
            self.assertLessEqual(len(self.call(path)[1].encode()), play.screen.ROOM, path)

    def test_a_program_of_another_version(self):
        self.assertEqual(play.bot.told("pi", "просто текст"), ("просто текст", "", None, ""))
        self.assertEqual(play.bot.told("claude", '{"new": 1}')[1:], ("", None, ""))
        self.assertEqual(play.bot.telling(["pi", "--mode", "text"]), ["pi", "--mode", "text"])
        self.assertTrue(re.fullmatch(r"\$1,20", play.reputation.money(1_200_000)))
        with self.assertRaisesRegex(play.bot.Refused, "закончила без ответа"):
            play.bot.ask(["pi", "--no-tools"], "ТИХО", 1)
        self.assertEqual(play.reputation.money(70), "0,007 цента")


if __name__ == "__main__":
    unittest.main()
