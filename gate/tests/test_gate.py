"""Two towns on this computer: real desks and screens, real units, real gates.  Needs ssh-keygen.

  python3 -I -m unittest discover -s gate/tests
"""

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import closing
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))

import gate as g  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def post(url, data, **headers):
    try:
        with g.OPEN(urllib.request.Request(url, data, headers), timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as r:
        with r:
            return r.code, r.read()


class Towns(unittest.TestCase):
    """Two gates that know each other.  The desks are not needed for most of it."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.oak, self.elm = self.town("oak", "Сайты на PHP"), self.town("elm", "Проверка текстов")
        self.servers = {}
        for one, other in ((self.oak, self.elm), (self.elm, self.oak)):
            one.open(other.me["name"], one.meet(other.card()))
            self.up(one)

    def town(self, name, about, desk_url="http://127.0.0.1:9"):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        return g.Gate.new(folder, name, about, free_port(), desk_url)

    def up(self, gate):
        server = g.make_server("127.0.0.1", gate.me["port"], gate.application, g.Server, g.Quiet)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.servers[gate.me["name"]] = server
        self.addCleanup(lambda: self.servers.get(gate.me["name"]) is server and self.down(gate))

    def down(self, gate):
        server = self.servers.pop(gate.me["name"])
        server.shutdown()
        server.server_close()

    def rows(self, gate, way):
        with closing(gate.database()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM parcels WHERE way = ? AND kind != 'word' ORDER BY n", (way,))]

    def state(self, gate, way):
        return [(r["state"], r["why"]) for r in self.rows(gate, way)]

    def neighbour(self, gate):
        with closing(gate.database()) as db:
            return dict(db.execute("SELECT * FROM neighbours").fetchone())

    def send(self, parcels, sender=None, **changes):
        """A request of the oak to the elm that its own code would not make."""
        sender = sender or self.oak
        body = {"from": sender.id, "to": self.elm.id, "at": int(time.time()), "nonce": uuid.uuid4().hex, "re": None, "got": [], "parcels": parcels, **changes}
        return post(self.elm.card()["address"], sender.seal(body))

    def raw(self, **changes):
        return {"id": str(uuid.uuid4()), "kind": "task", "title": "Проверь текст", "text": "", "days": 7, **changes}

    def let_by_hand(self, n):
        with closing(self.elm.database()) as db:
            db.execute("UPDATE parcels SET state = 'let' WHERE n = ?", (n,))
            db.execute("COMMIT")

    def report(self, task, title="Готово"):
        with closing(self.elm.database()) as db:
            self.elm.put(db, self.oak.id, "report", title, about=task)
            db.execute("COMMIT")


class Passing(Towns):
    def test_a_task_waits_for_the_owner_and_is_no_order(self):
        self.oak.ask("elm", "Проверь текст", "Одна страница.")
        self.assertEqual(self.state(self.oak, "out"), [("new", None)])
        self.assertTrue(self.oak.visit("elm"))
        self.assertEqual(self.state(self.oak, "out"), [("there", None)])
        waits, = self.elm.waits()
        self.assertRegex(waits["id"], "^town:oak#" + g.UUID + "$")
        self.assertEqual((waits["kind"], waits["outside"], waits["title"]), ("task", True, "Проверь текст"))
        gates = self.elm.gates()["gates"]
        self.assertEqual(gates, [{"gate": "town:oak", "behind": "Сайты на PHP", "keeper": None, "open": True, "waits": 1}])

    def test_the_one_who_knocks_takes_what_waits_there(self):
        """The elm has no address that the oak can reach: the oak is down when the elm answers."""
        self.elm.ask("oak", "Собери страницу")
        self.assertTrue(self.oak.visit("elm"))
        self.assertEqual(self.state(self.oak, "in"), [("new", None)])
        self.assertEqual(self.state(self.elm, "out"), [("there", None)])

    def test_the_verdict_comes_back(self):
        self.oak.ask("elm", "Проверь текст")
        self.oak.visit("elm")
        task = self.elm.waits()[0]
        self.let_by_hand(task["n"])
        self.report(task["id"].partition("#")[2])
        self.elm.visit("oak")
        self.assertEqual(self.state(self.oak, "out"), [("done", None)])
        self.oak.word(self.oak.waits()[0]["n"], "accepted")
        self.oak.visit("elm")
        self.assertEqual(self.state(self.elm, "out"), [("accepted", None)])

    def test_declined_and_withdrawn(self):
        first, second = self.oak.ask("elm", "Первая"), self.oak.ask("elm", "Вторая")
        self.oak.visit("elm")
        self.elm.word(self.elm.waits()[0]["n"], "declined")
        self.elm.visit("oak")
        self.oak.word(second, "withdrawn")
        self.oak.visit("elm")
        self.assertEqual(self.state(self.oak, "out"), [("declined", None), ("withdrawn", None)])
        self.assertEqual(self.state(self.elm, "in"), [("declined", None), ("withdrawn", None)])
        with self.assertRaises(g.Refused):
            self.oak.word(first, "withdrawn")

    def test_withdrawn_before_it_left_never_arrives(self):
        self.oak.word(self.oak.ask("elm", "Первая"), "withdrawn")
        self.assertTrue(self.oak.visit("elm"))
        self.assertEqual(self.rows(self.elm, "in"), [])

    def test_many_long_parcels_go_in_several_requests(self):
        sizes = []
        unseal = self.elm.unseal
        with mock.patch.object(self.elm, "unseal", lambda db, data, re_=None: (sizes.append(len(data)), unseal(db, data, re_))[1]):
            for i in range(4):
                self.oak.ask("elm", f"Задача {i}", 'Слово "да". ' * 230)
            self.assertTrue(self.oak.visit("elm"))
        self.assertEqual(len(self.elm.waits()), 4)
        self.assertGreater(len(sizes), 1)
        self.assertLessEqual(max(sizes), g.WIRE_MAX)


class Customs(Towns):
    def test_secrets_do_not_leave(self):
        for text in ("ключ sk-" + "a1" * 12, "password: swordfish", "пиши на someone@example.org", "лежит в /home/someone/x",
                     "-----BEGIN OPENSSH PRIVATE KEY-----", r"C:\Users\someone"):
            with self.subTest(text), self.assertRaises(g.Refused):
                self.oak.ask("elm", "Проверь текст", text)
        self.assertEqual(self.rows(self.oak, "out"), [])

    def test_secrets_do_not_enter_and_are_not_kept(self):
        secret = "sk-" + "a1" * 12
        self.assertEqual(self.send([self.raw(text=secret)])[0], 200)
        self.assertEqual(self.state(self.elm, "in"), [("back", "key")])
        self.assertEqual(self.elm.waits(), [])
        for name in os.listdir(self.elm.folder):
            with open(os.path.join(self.elm.folder, name), "rb") as f:
                self.assertNotIn(secret.encode(), f.read(), name)

    def test_three_bad_parcels_close_the_gate(self):
        for _ in range(3):
            self.assertEqual(self.send([self.raw(text="password: swordfish")])[0], 200)
        self.assertEqual(self.neighbour(self.elm)["state"], "paused")
        self.assertEqual(self.send([self.raw()])[0], 403)

    def test_a_wrong_shape(self):
        for changes in ({"run": "rm"}, {"kind": "program"}, {"days": 0}, {"days": True}, {"title": ""}, {"title": "a\nb"}, {"title": "a\u202eb"},
                        {"title": "\ud800"}, {"text": 5}, {"about": str(uuid.uuid4())}, {"by": "Not A Name"}, {"text": "я" * 3000}):
            with self.subTest(changes):
                self.assertIsNotNone(g.checked(self.raw(**changes)))
        self.assertIsNone(g.checked(self.raw()))

    def test_a_repeat_changes_nothing(self):
        parcel = self.raw()
        self.assertEqual([self.send([parcel])[0] for _ in range(3)], [200] * 3)
        self.assertEqual(len(self.elm.waits()), 1)

    def test_too_many_wait_at_home(self):
        for i in range(g.WAITING_MAX + 2):
            self.oak.ask("elm", f"Задача {i}")
        self.assertTrue(self.oak.visit("elm"))
        self.assertEqual(len(self.elm.waits()), g.WAITING_MAX)
        self.assertEqual(self.state(self.oak, "out").count(("new", None)), 2)
        self.elm.word(self.elm.waits()[0]["n"], "declined")
        self.oak.visit("elm")
        self.assertEqual(self.state(self.oak, "out").count(("new", None)), 1)

    def test_a_report_must_be_about_a_task_of_these_two(self):
        self.send([self.raw(kind="report", about=str(uuid.uuid4()))])
        self.assertEqual(self.state(self.elm, "in"), [("back", "about")])
        ash = self.town("ash", "Чужой")
        self.elm.open("ash", self.elm.meet(ash.card()))
        ash.open("elm", ash.meet(self.elm.card()))
        task = self.elm.ask("oak", "Собери страницу")
        about = next(r["id"] for r in self.rows(self.elm, "out") if r["n"] == task)
        self.send([self.raw(kind="report", about=about)], sender=ash)
        self.assertEqual(self.state(self.elm, "in")[-1], ("back", "about"))
        self.assertEqual(self.state(self.elm, "out"), [("new", None)])


class Wire(Towns):
    def test_who_is_let_in(self):
        ash = self.town("ash", "Чужой")
        address, good = self.elm.card()["address"], {"from": self.oak.id, "to": self.elm.id}
        with mock.patch.object(g, "keygen", wraps=g.keygen) as keygen:
            data = ash.seal({**good, "from": ash.id, "at": int(time.time()), "nonce": uuid.uuid4().hex, "re": None, "got": [], "parcels": []})
            keygen.reset_mock()
            self.assertEqual(post(address, data)[0], 403, "a stranger")
            keygen.assert_not_called()
        self.assertEqual(self.send([], sender=ash, **{"from": self.oak.id})[0], 403, "the key of another town")
        self.assertEqual(self.send([], to=self.oak.id)[0], 403, "for another town")
        self.assertEqual(self.send([], at=int(time.time()) - 2 * g.CLOCK)[0], 408, "old")
        nonce = uuid.uuid4().hex
        self.assertEqual([self.send([], nonce=nonce)[0] for _ in range(2)], [200, 409], "the same twice")
        changed = json.loads(self.oak.seal({**good, "at": int(time.time()), "nonce": uuid.uuid4().hex, "re": None, "got": [], "parcels": []}))
        changed["body"] = changed["body"].replace('"got": []', '"got": [1]')
        self.assertEqual(post(address, json.dumps(changed).encode())[0], 403, "changed on the way")
        for rubbish in (b"", b"[]", b"{", b'{"body": "[]", "sig": ""}', b"[" * 9000, json.dumps({**changed, "sig": "\ud800"}).encode()):
            self.assertEqual(post(address, rubbish)[0], 400, rubbish[:20])
        self.assertEqual(post(address, b"x" * (g.WIRE_MAX + 1))[0], 413)

    def test_nothing_else_is_behind_the_gate(self):
        base = self.elm.card()["address"][:-len("/gate")]
        for path in ("/", "/gate/", "/control/bot/desk", "/state", "/bots", "/gate/key"):
            self.assertEqual(post(base + path, b"{}")[0], 404, path)
        self.assertEqual(post(base + "/gate", None)[0], 404)


class Neighbours(Towns):
    def test_no_neighbour_no_trouble(self):
        self.assertEqual(self.town("ash", "Один").rounds(), {})

    def test_a_neighbour_that_sleeps(self):
        self.down(self.elm)
        self.oak.ask("elm", "Проверь текст")
        self.assertFalse(self.oak.visit("elm"))
        self.assertEqual(self.state(self.oak, "out"), [("new", None)])
        self.assertEqual(self.oak.rounds(), {}, "it does not knock again at once")
        for _ in range(12):
            self.oak.visit("elm")
        self.assertLess(self.neighbour(self.oak)["next"] - time.time(), g.PAUSES[1] + 1)
        self.up(self.elm)
        self.assertTrue(self.oak.visit("elm"))
        self.assertEqual(len(self.elm.waits()), 1)

    def test_the_answer_got_lost(self):
        self.oak.ask("elm", "Проверь текст")
        town = self.neighbour(self.oak)
        with closing(self.oak.database()) as db:
            data, _ = self.oak.pack(db, town, [])
        self.assertEqual(post(self.elm.card()["address"], data)[0], 200)        # it arrived, the oak does not know
        self.assertTrue(self.oak.visit("elm"))
        self.assertEqual((len(self.elm.waits()), self.state(self.oak, "out")), (1, [("there", None)]))

    def test_a_late_report_is_kept_and_closes_nothing(self):
        self.oak.ask("elm", "Проверь текст", days=1)
        self.oak.visit("elm")
        with closing(self.oak.database()) as db:
            db.execute("UPDATE parcels SET at = at - 2 * 86400")
            db.execute("COMMIT")
        self.report(self.rows(self.oak, "out")[0]["id"])
        self.elm.visit("oak")
        self.assertEqual(self.state(self.oak, "out"), [("late", None)])
        self.assertEqual(self.state(self.oak, "in"), [("new", "late")])

    def test_the_end_needs_nobody_else(self):
        self.oak.ask("elm", "Первая")
        self.oak.visit("elm")
        self.oak.ask("elm", "Вторая")
        self.down(self.elm)
        self.oak.part("elm")
        self.assertEqual(self.state(self.oak, "out"), [("withdrawn", None)])
        self.assertEqual((self.oak.rounds(), self.oak.gates()["gates"]), ({}, []))
        self.assertFalse(self.elm.visit("oak"))
        with self.assertRaises(g.Refused):
            self.oak.ask("elm", "Третья")

    def test_the_number_and_the_card(self):
        self.assertEqual(self.oak.meet(self.elm.card()), self.elm.meet(self.oak.card()))
        ash = self.town("ash", "Чужой")
        number = self.oak.meet(ash.card())
        with self.assertRaises(g.Refused):
            self.oak.ask("ash", "До сверки ничего не уходит")
        self.assertNotEqual(number, self.elm.meet(ash.card()))
        with self.assertRaises(g.Refused):
            self.oak.open("ash", "0000-0000-0000-0000")
        with self.assertRaises(g.Refused):          # another town under a known name
            self.oak.meet({**self.town("fir", "Чужой").card(), "name": "elm"})
        for address in ("https://example.org/gate", "http://127.0.0.1:80@example.org/gate", "http://192.0.2.1:80/gate"):
            with self.assertRaises(g.Refused):
                self.oak.meet({**ash.card(), "address": address})

    def test_the_card_has_no_name_of_the_user_or_computer(self):
        with open(self.oak.key + ".pub", encoding="utf-8") as f:
            self.assertEqual(len(f.read().split()), 2)
        self.assertEqual(os.stat(self.oak.key).st_mode & 0o077, 0)


class Whole(unittest.TestCase):
    """The way of one task through two whole towns, only with the commands and pages that a person has."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.desks = {}
        for name in ("oak", "elm"):
            self.desks[name] = f"http://127.0.0.1:{free_port()}"
            os.makedirs(self.folder(name))
            self.start("play/play.py", "--folder", self.folder(name), "--port", self.desks[name].rpartition(":")[2], "--pulse", "", "--no-browser")
            self.until(lambda: self.page(name, "/state")[0] == 200)

    def folder(self, name):
        return os.path.join(self.root, name)

    def start(self, *command):
        run = subprocess.Popen([sys.executable, *command], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(run.stdout.close)
        self.addCleanup(run.wait)
        self.addCleanup(run.terminate)
        return run

    def until(self, true):
        for _ in range(200):
            try:
                if true():
                    return
            except OSError:
                pass
            time.sleep(0.05)
        self.fail("it did not come")

    def page(self, name, path, form=None):
        code, text = post(self.desks[name] + path, None if form is None else urllib.parse.urlencode(form).encode(), Origin=self.desks[name])
        return code, text.decode()

    def gate(self, name, *command, good=True):
        run = subprocess.run([sys.executable, "gate/gate.py", "--folder", self.folder(name), *command], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode == 0, good, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def test_a_task_and_its_report(self):
        for name, about in (("oak", "Сайты на PHP"), ("elm", "Проверка текстов")):
            self.gate(name, "new", name, "--about", about, "--port", str(free_port()), "--desk", self.desks[name])
            with open(os.path.join(self.root, name + ".json"), "w", encoding="utf-8") as f:
                f.write(self.gate(name, "card"))
        numbers = [re.search(r"[0-9]{4}(-[0-9]{4}){3}", self.gate(a, "meet", os.path.join(self.root, b + ".json")))[0] for a, b in (("oak", "elm"), ("elm", "oak"))]
        self.assertEqual(*numbers)
        self.gate("oak", "open", "elm", numbers[0])
        self.gate("elm", "open", "oak", numbers[1])
        self.start("gate/gate.py", "--folder", self.folder("elm"), "serve").stdout.readline()     # only the elm has an open door

        self.gate("oak", "ask", "elm", "Посчитай слова", "Сколько слов в строке «дуб и вяз»?")
        self.assertIn("обменялись", self.gate("oak", "go"))
        waits, = json.loads(self.gate("elm", "waits"))
        self.assertNotIn("Посчитай слова", self.page("elm", "/state")[1], "nothing is on the desk before the owner lets it in")
        task = re.search(r"own-[0-9]+", self.gate("elm", "let", str(waits["n"])))[0]
        self.assertIn("Сначала примите отчёт", self.gate("elm", "answer", str(waits["n"]), good=False))

        # A unit of the elm does it at home.  Its model is a line of Python.
        self.assertEqual(self.page("elm", "/bots", {"name": "ada"})[0], 303)
        with open(os.path.join(self.folder("elm"), "codes", "ada"), encoding="utf-8") as f:
            code = f.read().strip()
        self.assertTrue(code)
        model = shlex.join([sys.executable, "-c", "import sys; sys.stdin.read(); print('Три слова')"])
        unit = self.start("play/bot.py", "ada", "--url", self.desks["elm"] + "/control/bot/desk",
                          "--code-file", os.path.join(self.folder("elm"), "codes", "ada"), "--pause", "0.05", "--once", "--run", model)
        said = unit.communicate(timeout=60)[0]
        self.assertEqual(unit.returncode, 0, said)
        with closing(g.sqlite3.connect(os.path.join(self.folder("elm"), "bots.db"))) as db:
            letter = db.execute("SELECT id FROM letters WHERE task = ?", (task,)).fetchone()[0]
        self.assertEqual(self.page("elm", "/letter", {"id": letter, "good": "1"})[0], 303)
        self.gate("elm", "answer", str(waits["n"]))

        self.assertIn("обменялись", self.gate("oak", "go"))
        report, = json.loads(self.gate("oak", "waits"))
        self.assertEqual(report["kind"], "report")
        shown = self.gate("oak", "show")
        self.assertIn("Три слова", shown)
        self.assertNotIn("ada", shown, "the name of the unit stays at home without --sign")
        self.gate("oak", "accepted", str(report["n"]))
        self.gate("oak", "go")
        self.assertIn("сосед принял", self.gate("elm", "show"))
        for path, _, files in os.walk(self.folder("oak")):
            for file in files:
                with open(os.path.join(path, file), "rb") as f:
                    self.assertNotIn(code.encode(), f.read())


if __name__ == "__main__":
    unittest.main()
