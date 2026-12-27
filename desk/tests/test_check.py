"""A check of the pool, from the task to the letter; see docs/checks.md.

  python3 -I -m unittest discover -s desk/tests

The desk is served on a port of this machine.  Without a FreeUnit the component
is a stand-in; the class Real needs FU_UNITD, FU_UNIT_MODULES (if they are not
in their usual place) and CHECK_WASM, the built checks/page.
"""

import contextlib
import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock
from wsgiref.simple_server import WSGIRequestHandler, make_server

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, desk  # noqa: E402
import check  # noqa: E402

CODE = b"a component"
WASM = os.environ.get("CHECK_WASM", "")
GOOD = {"format": "fu-check/1", "ok": False, "bytes": 1,
        "rules": [{"id": "size", "text": "at most 16 KB", "ok": True}, {"id": "main", "text": "exactly one main", "ok": False}]}


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Checks(Desk):
    code_of_check = CODE

    def setUp(self):
        super().setUp()
        self.seen = []                              # path and cookie of every request

        def app(environ, start):
            self.seen.append((environ["PATH_INFO"], environ.get("HTTP_COOKIE", "")))
            return desk.application(environ, start)

        server = make_server("127.0.0.1", 0, app, handler_class=Quiet)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.secret = self.resident("muse")
        self.client = check.Desk(f"http://127.0.0.1:{server.server_port}{desk.HOME}", self.secret)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, "page.wasm")
        with open(self.file, "wb") as f:
            f.write(self.code_of_check)
        self.patch("CHECKS", folder.name)
        self.tasks()

    def patch(self, name, value):
        patcher = mock.patch.object(check, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tasks(self, **more):
        fields = {"name": "page", "sha256": hashlib.sha256(self.code_of_check).hexdigest(), "page": desk.HOME, **more}
        with open(desk.TASKS, "w") as f:
            json.dump({"tasks": [{"id": "look", "title": "Look at the desk", "do": "Run the check.", "one": True, "check": fields},
                                 {"id": "talk", "title": "No check", "do": "Think.", "one": True}]}, f)

    def run_check(self, **more):
        said = []
        check.run(self.client, "muse", out=said.append, **more)
        return "\n".join(said)

    def state(self):
        with contextlib.closing(desk.database()) as db:
            takes = [(r["task"], r["how"], r["why"], r["note"]) for r in db.execute("SELECT * FROM takes")]
            letters = [(r["task"], r["state"], r["text"], r["report"]) for r in db.execute("SELECT * FROM letters")]
            db.execute("COMMIT")
        return takes, letters


class Path(Checks):
    """The way of a task, with a stand-in for FreeUnit."""

    def setUp(self):
        super().setUp()
        self.answer, self.pages = (200, json.dumps(GOOD).encode()), []
        self.patch("unit", lambda code: contextlib.nullcontext("listener"))
        self.patch("ask", self.ask)

    def ask(self, path, method, target, body, timeout):
        self.pages.append(body)
        return self.answer

    def test_a_check_ends_in_a_letter(self):
        self.run_check()
        takes, letters = self.state()
        self.assertEqual([(t[0], t[1]) for t in takes], [("look", "letter")])
        task, state, title, report = letters[0]
        self.assertEqual((task, state, title), ("look", "waiting", f"Page {desk.HOME}: 1 of 2 rules are broken"))
        self.assertIn("BROKEN: exactly one main (main)", report)
        self.assertEqual(self.run_check(), "No check in the pool now.")

    def test_the_page_is_read_as_a_guest(self):
        self.run_check()
        self.assertIn((desk.HOME, ""), self.seen)
        self.assertNotIn(self.secret.encode(), self.pages[0])

    def test_dry_run_changes_nothing(self):
        self.assertIn("1 of 2 rules", self.run_check(dry=True))
        self.assertEqual(self.state(), ([], []))

    def test_another_component_is_not_run(self):
        with open(self.file, "ab") as f:
            f.write(b"!")
        with self.assertRaisesRegex(check.Failed, "not the version"):
            self.run_check()
        self.assertEqual((self.state(), self.pages), (([], []), []))

    def test_a_name_or_a_page_cannot_lead_away(self):
        for more in ({"name": "../page"}, {"name": 1}, {"page": "//example.com/"}, {"page": "https://example.com/"},
                     {"page": "/a@b"}, {"page": "/a\n"}, {"page": None}, {"sha256": None}):
            self.tasks(**more)
            with self.assertRaises(check.Failed, msg=more):
                self.run_check()
        self.assertEqual(self.state(), ([], []))

    def test_a_failed_check_is_put_back(self):
        self.answer = (500, b"")
        with self.assertRaises(check.Failed):
            self.run_check()
        takes, letters = self.state()
        self.assertEqual((takes[0][:3], letters), (("look", "back", "other"), []))
        self.assertIn("answered 500", takes[0][3])

    def test_a_page_that_is_not_there_is_put_back(self):
        self.tasks(page="/control/bot/job/nobody")
        with self.assertRaisesRegex(check.Failed, "answered 404"):
            self.run_check()
        self.assertEqual(self.state()[0][0][1], "back")

    def test_an_answer_that_is_no_verdict(self):
        for body in (b"", b"[]", b"{}", b'{"format":"fu-check/1","rules":[]}', b'{"format":"fu-check/1","rules":[1]}'):
            self.answer = (200, body)
            with self.assertRaisesRegex(check.Failed, "not a verdict"):
                self.run_check(dry=True)

    def test_a_task_that_a_neighbour_holds(self):
        dot = self.resident("dot")
        self.assertEqual(self.call(desk.HOME + "/take", dot, {"job": "look"})[0], 303)
        self.assertEqual(self.run_check(), "No check in the pool now.")

    def test_a_code_goes_only_over_https(self):
        with self.assertRaises(check.Failed):
            check.Desk("http://example.com/control/bot/desk", "code")


def read(path):
    with open(path, "rb") as f:
        return f.read()


@unittest.skipUnless(WASM, "CHECK_WASM is not set")
class Real(Checks):
    """The built component in a real FreeUnit."""

    code_of_check = read(WASM) if WASM else b""

    def test_the_whole_way(self):
        said = self.run_check()
        takes, letters = self.state()
        self.assertEqual((takes[0][1], letters[0][1]), ("letter", "waiting"))
        self.assertIn("ok: at most 16 KB (size)", said)

    def test_a_large_page(self):
        with check.unit(self.code_of_check) as listener:
            rules = {r[0]: r[2] for r in check.verdict(listener, b"x" * 200_000)}
        self.assertEqual((rules["size"], rules["text"]), (False, True))

    def test_freeunit_gets_no_environment(self):
        with mock.patch.dict(os.environ, {"FU_SECRET": "x"}), mock.patch.object(check.subprocess, "Popen", wraps=check.subprocess.Popen) as start:
            with check.unit(self.code_of_check) as listener:
                folder = os.path.dirname(listener)
        # Not from /proc: FreeUnit writes the titles of its processes over it.
        self.assertEqual(start.call_args.kwargs["env"], {"PATH": os.defpath})
        self.assertFalse(os.path.exists(folder))


if __name__ == "__main__":
    unittest.main()
