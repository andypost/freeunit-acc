"""A free model with the key of the player, against a stand-in on this computer.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import stand_in  # noqa: E402
import test_play  # noqa: E402
import think  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.config)
        self.service = stand_in.StandIn()
        self.service.__enter__()
        self.addCleanup(self.service.__exit__)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.config, "FU_THINK_URL": self.service.url, "FU_BOT_ENV": "FU_THINK_URL"})
        env.start()
        self.addCleanup(env.stop)


class Think(Base):
    def ask(self, service="groq", key=None):
        return think.ask(service, stand_in.KEYS[service] if key is None else key, "Привет")[0]

    def later(self, *args):
        with self.assertRaises(think.Later) as found:
            self.ask(*args)
        self.assertLessEqual(len(str(found.exception)), 160, "a step of the desk")
        return found.exception

    def test_only_free_models_are_asked_and_nothing_may_cost(self):
        for service in think.SERVICES:
            self.assertIn("Порт занят", self.ask(service))
        for model in think.SERVICES["openrouter"]["models"]:
            self.assertTrue(model.endswith(":free"))
        self.assertEqual(self.service.asked[1]["provider"]["max_price"], {"prompt": 0, "completion": 0})
        self.service.cost = 0.01
        self.assertEqual(self.later("openrouter").why, "access")
        for a_day in (500000, "?"):
            self.service.a_day, self.service.left = a_day, 9
            self.assertIn("платным", str(self.later("groq")))
            with self.assertRaisesRegex(think.Refused, "платного"):
                think.check("groq", stand_in.KEYS["groq"])

    def test_a_used_up_limit_names_the_time(self):
        self.service.left = 0
        for service in think.SERVICES:
            self.service.wait, self.service.until = 100, 0
            why = self.later(service)
            self.assertEqual(why.why, "limit")
            self.assertIn("на платную модель не перехожу", str(why))
        self.assertEqual(why.until, think.midnight(), "OpenRouter says that the day is used up")
        self.assertEqual({a["model"] for a in self.service.asked if a["model"].endswith(":free")}, {think.SERVICES["openrouter"]["models"][0]})

    def test_a_busy_model_is_not_the_limit(self):
        models = think.SERVICES["openrouter"]["models"]
        self.service.busy = {models[0]}
        self.assertIn("Порт занят", self.ask("openrouter"))
        self.service.busy = set(models)
        self.assertIn("заняты", str(self.later("openrouter")))

    def test_what_a_service_can_answer(self):
        for status, words in ((401, "не принял ключ"), (402, "просит оплату"), (404, "другой сервис"), (500, "заняты")):
            self.service.status = status
            self.assertIn(words, str(self.later("openrouter")))
        self.service.status = 413
        self.assertRaises(think.Refused, self.ask)
        self.service.status, self.service.finish, self.service.left = 200, "length", 9
        self.assertRaises(think.Refused, self.ask)      # an answer that was cut is not a report
        self.assertIn("нет ключа", str(self.later("groq", "")))

    def test_an_answer_that_drips_ends_in_time(self):
        class Drip:
            def read1(self, size):
                time.sleep(0.05)
                return b" "
        self.assertRaises(TimeoutError, think.body_of, Drip(), time.monotonic() + 0.2)

    def test_the_key_goes_nowhere_else(self):
        with mock.patch.dict(os.environ, {"FU_THINK_URL": "https://evil.example/v1"}):
            self.assertRaises(think.Refused, self.ask)
        self.assertIsNone(think.NoRedirect().redirect_request())

    def test_clock(self):
        noon = time.mktime((2026, 12, 27, 12, 0, 0, 0, 0, -1))
        with mock.patch.object(think.time, "localtime", lambda at=noon, real=time.localtime: real(at)):
            self.assertEqual([think.clock(noon + h * 3600) for h in (1, 13, 49)], ["в 13:00", "завтра в 01:00", "29.12 в 13:00"])


class Page(Base):
    """The whole way of a player: the page, the key, the first task, the end of the limit."""
    call, state, moves = test_play.Play.call, test_play.Play.state, test_play.Play.moves

    def setUp(self):
        Base.setUp(self)
        test_play.Play.setUp(self)

    def until(self, what, seconds=30):
        end = time.time() + seconds
        while not (found := what()) and time.time() < end:
            time.sleep(0.2)
        self.assertTrue(found, self.call("/now")[1])
        return found

    def test_the_way_of_a_player(self):
        key, seen = stand_in.KEYS["groq"], []

        def call(path, form=None):
            status, text = self.call(path, form)
            seen.append(text)
            return status, text
        self.game.album.mark(all=True)          # the first page is the whole town
        self.assertIn('href="/model"', call("/")[1])
        page = call("/model")[1]
        self.assertLess(page.index("не учит модели"), page.index('type="password"'))
        page = call("/model?service=openrouter")[1]
        self.assertLess(page.index("учить на них модели"), page.index('type="password"'))
        self.assertIn("Сначала вставьте ключ", call("/first", {"service": "groq", "name": "helper"})[1])
        self.assertEqual(call("/bots", {"name": "helper", "how": "here", "brain": "groq"})[0], 422)
        wrong = "gsk_" + "wrongwrongwrong" * 2
        status, text = call("/key", {"service": "groq", "key": wrong})
        self.assertEqual((status, "не принял ключ" in text, wrong in text), (422, True, False))
        self.assertFalse(os.path.exists(think.key_file("groq")))
        self.assertEqual(call("/key", {"service": "groq", "key": f" {key}\n"})[0], 303)
        self.assertEqual(os.stat(think.key_file("groq")).st_mode & 0o777, 0o600)
        self.assertIn("Ключ работает", call("/model?service=groq")[1])
        self.assertEqual(call("/first", {"service": "groq", "name": "helper"})[0], 303)
        first = self.until(lambda: next((m for m in self.moves() if m["what"] == "send"), None))
        self.assertEqual((first["task"], first["text"]), ("Объясни проще одно сообщение", "Порт занят"))
        with closing(test_play.play.desk.database()) as db:             # its reputation needs the name of the model
            self.assertEqual(tuple(db.execute("SELECT model, cost FROM letters WHERE id = ?", (first["letter"],)).fetchone()), ("openai/gpt-oss-120b", 0))
            db.execute("COMMIT")
        bot = self.until(lambda: next((b for b in self.state()["bots"] if b["state"] == "waits"), None))
        self.assertIn("бесплатный лимит кончился", bot["waits_for"])
        self.assertIn("helper: ждёт: бесплатный лимит", call("/now")[1])
        self.assertIn("ждёт: бесплатный лимит", call("/")[1])
        self.assertNotIn("taken", {t["state"] for t in self.state()["tasks"]})
        sent = self.state()["bots"][0]["sent"]
        self.until(lambda: self.state()["bots"][0]["sent"] > sent)      # it goes on by itself
        with open(f"/proc/{self.game.running['helper'].pid}/cmdline", "rb") as f:
            self.assertNotIn(key.encode(), f.read())
        self.assertEqual(call("/key", {"service": "groq", "drop": 1})[0], 303)
        self.assertFalse(os.path.exists(think.key_file("groq")))
        self.until(lambda: "нет ключа" in self.call("/now")[1])
        for path in ("/state", "/", "/news", "/model?service=groq"):
            call(path)
        self.assertNotIn(key, "".join(seen))
        for folder, _, files in os.walk(self.folder):
            for name in files:
                with open(os.path.join(folder, name), "rb") as f:
                    self.assertNotIn(key.encode(), f.read(), name)

    def test_a_new_key_ends_the_wait(self):
        think.keep("groq", "gsk_" + "old" * 9)
        self.call("/first", {"service": "groq", "name": "helper"})
        self.until(lambda: "не принял ключ" in self.call("/now")[1])
        self.call("/key", {"service": "groq", "key": stand_in.KEYS["groq"]})
        self.until(lambda: any(m["what"] == "send" for m in self.moves()))

    def test_a_used_up_limit_loses_no_answer_to_the_town_hall(self):
        self.service.left, self.service.wait = 0, 1
        think.keep("groq", stand_in.KEYS["groq"])
        desk = mock.Mock(**{"hall.return_value": {"asked": {"n": 1, "what": "propose"}, "proposals": []}, "look.return_value": {}})
        desk.name = "helper"
        command = [sys.executable, os.path.join(os.path.dirname(HERE), "think.py"), "groq"]
        test_play.play.bot.live(desk, command, 0, 1, True, ["FU_THINK_URL"])
        said = [c.kwargs["text"] for c in desk.post.call_args_list if c.kwargs.get("kind") == "wait"]
        self.assertIn("лимит кончился", said[0])
        self.assertIn("ничего не предложила", said[1], "the stand-in answers at last, though not with a proposal")

    def test_the_program_says_nothing_of_the_key(self):
        think.keep("openrouter", stand_in.KEYS["openrouter"][:-1])
        run = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "think.py"), "openrouter"], input="Привет", capture_output=True, text=True)
        self.assertEqual(run.returncode, think.LATER)
        self.assertEqual(json.loads(run.stdout)["why"], "access")
        self.assertNotIn("standin-standin", run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
