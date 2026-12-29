"""The report of the night shift, the drafts it merges, and its letter on a real desk.

  python3 -I -m unittest discover -s night/tests
"""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from wsgiref.simple_server import WSGIRequestHandler, make_server

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[1:1] = [os.path.dirname(HERE), os.path.join(HERE, "..", "..", "desk")]

import bots  # noqa: E402
import desk  # noqa: E402
import shift  # noqa: E402

HEARD = '- main:\n  - heading "Город" [level=1]\n  - heading "Боты" [level=2]\n  - button "Позвать"\n  - textbox "Имя"'


def about(**more):
    return {"when": "Ночь.", "cost": "Мало.", "made": ["deploy 1"], "ready": True, "rules": {}, "no_rules": "", **more}


def walked(**steps):
    """A walk where every step passed, but the ones that are given: a reason, or None for not reached."""
    night = shift.Walk()
    for name in shift.STEPS:
        why = steps.get(name, "")
        if why is not None:
            night.steps[name] = (not why, 1, why)
    night.pages = [{"name": "open", "text": "Город\n\nПока тихо.", "heard": HEARD, "controls": 2, "reached": 2}]
    night.sizes = {"/": 900}
    return night


class Report(unittest.TestCase):
    def test_a_good_night(self):
        title, text = shift.report(walked(), about())
        self.assertIn("пройден, шагов 10, замечаний 0", title)
        self.assertTrue(text.startswith(title + "\n"))
        self.assertIn("/: да, 900 байт", text)
        self.assertIn("первая страница: да, Tab доходит до 2 из 2", text)

    def test_the_step_that_fell(self):
        title, text = shift.report(walked(examples="не дождался", hello=None, close=None), about())
        self.assertIn("упал шаг 8 из 10", title)
        self.assertIn("УПАЛ. не дождался", text)
        self.assertEqual(text.count(": не дошли"), 2)
        self.assertIn("Пока тихо.", text)

    def test_what_is_wrong_with_pages(self):
        night = walked()
        night.sizes["/"] = shift.SIZE_MAX + 1
        night.pages[0].update(reached=1, heard=HEARD.replace(' "Имя"', "").replace("level=2", "level=3"))
        title, text = shift.report(night, about(rules={"open": ["has a title"]}))
        self.assertIn("замечаний 5", title)
        for said in ("больше 16 КБ", "до 1 из 2", "без имени: textbox", "[1, 3]", "has a title"):
            self.assertIn(said, text)

    def test_no_check_is_not_a_good_check(self):
        text = shift.report(walked(), about(rules=None, no_rules="нет FreeUnit"))[1]
        self.assertIn("на Wasm не запускалась: нет FreeUnit", text)
        self.assertNotIn("все правила", text)

    def test_it_fits_into_a_letter(self):
        night = walked(open="x" * 500)
        night.pages[0]["text"] = "строка\n" * 5000
        title, text = shift.report(night, about())
        self.assertLessEqual(len(text), desk.REPORT_MAX)
        self.assertLessEqual(len(title), desk.TEXT_MAX)


class Drafts(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.origin = os.path.join(self.folder, "origin")
        self.git("init", "-q", "-b", "deploy", self.origin, cwd=self.folder)
        self.commit("deploy", {"town": "1\n", ".github/ci.yml": "1\n"})

    def git(self, *words, cwd=None):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *words], cwd=cwd or self.origin, check=True, capture_output=True)

    def commit(self, branch, files):
        if branch != "deploy":
            self.git("checkout", "-q", "-b", branch, "deploy")
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.origin, name)), exist_ok=True)
            with open(os.path.join(self.origin, name), "w", encoding="utf-8") as f:
                f.write(text)
        self.git("add", ".")
        self.git("commit", "-q", "-m", branch)

    def test_merges_without_the_key_of_the_person(self):
        """A person who signs commits has a key that the night cannot use."""
        settings = os.path.join(self.folder, "gitconfig")
        with open(settings, "w", encoding="utf-8") as f:
            f.write("[commit]\n\tgpgsign = true\n[gpg]\n\tformat = ssh\n[user]\n\tsigningkey = /nowhere/key.pub\n")
        self.commit("one", {"one": "1\n"})
        self.commit("two", {"two": "2\n"})
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": settings}):
            place = self.tree("one", "two")[0]          # the second one needs a merge commit
        self.assertTrue({"one", "two"} <= set(os.listdir(place)))

    def tree(self, *drafts):
        source = shift.Source("origin", os.path.join(self.folder, "clone"), github=self.folder + "/")
        return source.tree("made", "deploy", drafts)

    def test_merges_and_leaves_out_a_merged_one(self):
        self.commit("one", {"one": "1\n", ".github/ci.yml": "one\n"})
        self.commit("two", {"two": "2\n", ".github/ci.yml": "two\n"})
        for _ in range(2):                          # the second night begins with the folder of the first
            place, made = self.tree("one", "gone", "two")
            self.assertTrue({"one", "two", "town"} <= set(os.listdir(place)))
            self.assertIn("gone: ветки нет, считаю влитой", made)

    def test_a_conflict_in_the_town_is_told(self):
        self.commit("one", {"town": "one\n"})
        self.commit("two", {"town": "two\n"})
        with self.assertRaisesRegex(shift.Failed, "two не сливается с остальными: town"):
            self.tree("one", "two")
        self.assertEqual(len(self.tree("one")[1]), 2)       # the next night is not hindered


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Board(unittest.TestCase):
    def test_the_letter_on_a_real_desk(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        server = make_server("127.0.0.1", 0, desk.application, handler_class=Quiet)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        code, tasks, jobs = (os.path.join(folder, name) for name in ("code", "tasks.json", "jobs.json"))
        for path, text in ((tasks, '{"tasks": []}'), (jobs, '{"bots": {}}')):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        at = f"127.0.0.1:{server.server_port}"
        env = {**os.environ, "CONTROL_BOT_DB": os.path.join(folder, "bots.db")}
        programs = os.path.join(HERE, "..", "..", "desk")
        subprocess.run([sys.executable, os.path.join(programs, "bots.py"), "invite", shift.NIGHT], env=env, check=True, capture_output=True)
        with open(code, "wb") as f:
            f.write(subprocess.run([sys.executable, os.path.join(programs, "desk.py"), "code", shift.NIGHT], env=env, check=True, capture_output=True).stdout)
        with mock.patch.object(bots, "DB", env["CONTROL_BOT_DB"]), mock.patch.object(desk, "SITE", at), \
                mock.patch.object(desk, "TASKS", tasks), mock.patch.object(desk, "JOBS", jobs), \
                mock.patch.object(shift, "CODE_FILE", code), mock.patch.object(shift, "BOARD", f"http://{at}/control/bot/desk"):
            title, text = shift.report(walked(), about())
            shift.post(text)
            with contextlib.closing(desk.database()) as db:
                letter = db.execute("SELECT * FROM letters").fetchone()
            self.assertEqual((letter["name"], letter["text"], letter["report"]), (shift.NIGHT, title, text))
            with self.assertRaisesRegex(shift.Failed, "доска ответила 422"):
                shift.post(text)                    # the same words twice

    def test_the_code_goes_only_to_https_or_here(self):
        with mock.patch.object(shift, "BOARD", "http://example.org/desk"), self.assertRaises(shift.Failed):
            shift.post("text")


if __name__ == "__main__":
    unittest.main()
