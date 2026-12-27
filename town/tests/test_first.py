"""The first run.  With UNITD, a FreeUnit that has the Python module, it answers the questions and starts a town."""

import contextlib
import http.server
import io
import os
import pty
import re
import select
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import first                                                                # noqa: E402
from test_town import PROGRAM, ROOT, UNITD                       # noqa: E402

GOOD, INVITATION, KEY = "fud_" + "a" * 64, "fui_" + "b" * 64, "fuk_" + "c" * 64
LINUX = {"system": "linux", "title": "X", "wsl": False, "codename": "", "processor": "x86_64"}


class Desk(http.server.BaseHTTPRequestHandler):
    """The answers of desk.py to a code and to an invitation, which works once."""
    used = False

    def do_GET(self):
        self.reply(200 if self.headers["Cookie"] in (f"__Secure-resident={GOOD}", f"__Secure-resident={KEY}") else 401)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if body != f"invitation={INVITATION}" or Desk.used:
            return self.reply(410)
        Desk.used = True
        return self.reply(303, [("Location", "/"), ("Set-Cookie", f"__Secure-resident={KEY}; Path=/; Expires=Sun, 03 Jan 2027 00:00:00 GMT")])

    def reply(self, status, headers=()):
        self.send_response(status)
        for header in headers:
            self.send_header(*header)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class Codes(unittest.TestCase):
    def setUp(self):
        Desk.used = False
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Desk)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.path = os.path.join(base.name, "fu-desk", "code")
        for patch in (mock.patch.object(first, "PUBLIC", f"http://127.0.0.1:{server.server_port}/desk"),
                      mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"})):
            patch.start()
            self.addCleanup(patch.stop)

    def enter(self, secret):
        with contextlib.redirect_stdout(io.StringIO()):
            return first.enter(secret, self.path)

    def kept(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read().strip()

    def test_a_good_code_is_kept_for_its_owner_only(self):
        self.assertEqual(self.enter(GOOD), "")
        self.assertEqual(self.kept(), GOOD)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_a_wrong_code_is_not_kept(self):
        self.assertIn("does not know", self.enter("fud_" + "d" * 64))
        self.assertIn("no code", self.enter("hello"))
        self.assertFalse(os.path.exists(self.path))

    def test_an_invitation_becomes_a_key_once(self):
        self.assertEqual(self.enter(INVITATION), "")
        self.assertEqual(self.kept(), KEY)
        self.assertEqual(first.works(KEY), "")
        self.assertIn("was used", self.enter(INVITATION))
        self.assertEqual(self.kept(), KEY)

    def test_no_answer(self):
        with mock.patch.object(first, "PUBLIC", "http://127.0.0.1:1/desk"):
            self.assertIn("does not answer", self.enter(GOOD))


class Look(unittest.TestCase):
    def program(self, text):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        path = os.path.join(base.name, "unitd")
        with open(path, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n" + text.replace("BASE", base.name))
        os.chmod(path, 0o755)
        return base.name, path

    def test_a_server_with_and_without_the_module(self):
        base, path = self.program("echo 'unit version: 1.38.0'\necho '  --modulesdir DIR  set'\necho '   default: \"BASE\"'\n")
        self.assertEqual(first.look_at(path), ("1.38.0", []))
        open(os.path.join(base, "python3.13.unit.so"), "w").close()
        self.assertEqual(first.look_at(path), ("1.38.0", ["python3"]))
        self.assertEqual(first.look_at(self.program("exit 1\n")[1]), ("", []))

    def test_advice_for_each_system(self):
        def lines(**more):
            commands, text = first.advice({**LINUX, **more})
            self.assertNotEqual(bool(commands), bool(text))
            return "\n".join(commands or text)
        with mock.patch.object(first.shutil, "which", return_value="/opt/homebrew/bin/brew"):
            self.assertTrue(lines(system="mac").startswith("brew tap"))
        with mock.patch.object(first.shutil, "which", return_value=None):
            self.assertIn("https://brew.sh", lines(system="mac"))
        self.assertIn("freeunit-python3.13_", lines(codename="trixie"))
        self.assertNotIn(".deb", lines(codename="trixie", processor="aarch64"))
        self.assertIn(first.RELEASES, lines())
        self.assertIn("wsl --install", lines(wsl=True))
        self.assertNotIn("wsl", lines())

    def test_the_ports_are_three_free_ones_in_a_row(self):
        self.assertEqual(first.free_ports(lambda port: port not in (8216, 8218), 8214), 8219)

    def test_nothing_is_installed_without_a_yes(self):
        ran = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(first, "advice", return_value=(["true"], [])), mock.patch.object(first.subprocess, "run", ran), \
             mock.patch.object(first.os, "geteuid", return_value=1000), mock.patch.object(first.sys, "stdin") as stdin:
            for terminal, answer, good in ((False, "y", False), (True, "", False), (True, "n", False), (True, "y", True)):
                stdin.isatty.return_value = terminal
                with mock.patch("builtins.input", return_value=answer):
                    self.assertEqual(first.install(LINUX), good)
        self.assertEqual(ran.call_count, 1)

    def test_a_missing_server_gives_the_advice(self):
        out = io.StringIO()
        with mock.patch.object(first, "find_unitd", return_value=None), contextlib.redirect_stdout(out), \
             mock.patch.dict(os.environ, {"UNITCTL_CONTROL_SOCKET": ""}):
            self.assertFalse(first.check(LINUX))
        self.assertIn("MISSING", out.getvalue())
        self.assertIn(first.SOURCE, out.getvalue())


@unittest.skipUnless(UNITD and not ROOT, "needs UNITD and an ordinary user")
class Talk(unittest.TestCase):
    """A person at a terminal."""

    def setUp(self):
        base = tempfile.TemporaryDirectory(prefix="town")
        self.addCleanup(base.cleanup)
        os.symlink(UNITD, os.path.join(base.name, "unitd"))
        self.env = {**os.environ, "HOME": base.name, "FU_TOWN_DIR": os.path.join(base.name, "t"),
                    "PATH": base.name + os.pathsep + os.environ["PATH"]}
        for name in ("UNITCTL_CONTROL_SOCKET", "FU_DESK_CODE_FILE"):
            self.env.pop(name, None)

    def talk(self, answers):
        """Type each answer when its question is there.  Return the exit status and all text."""
        pid, terminal = pty.fork()
        if pid == 0:
            os.execve(sys.executable, [sys.executable, PROGRAM, "setup"], self.env)
        text, seen, end = "", 0, time.monotonic() + 60
        try:
            while time.monotonic() < end:
                if not select.select([terminal], [], [], 1)[0]:
                    continue
                try:
                    data = os.read(terminal, 4096)
                except OSError:         # Linux says so when the other side is closed
                    break
                if not data:
                    break
                text += data.decode()
                if answers and answers[0][0] in text[seen:]:
                    seen = len(text)
                    os.write(terminal, answers.pop(0)[1].encode())
        finally:
            os.close(terminal)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), text

    def test_the_whole_first_run(self):
        self.addCleanup(subprocess.run, [sys.executable, PROGRAM, "down"], env=self.env, stdout=subprocess.DEVNULL)
        code, text = self.talk([("first bot", "Pia\n"), ("first bot", "pia\n"), ("Code, or Enter", "\n")])
        self.assertEqual(code, 0, text)
        self.assertIn("starts with a letter", text)
        self.assertIn("pia may enter", text)
        port = re.search(r"is open: http://127.0.0.1:([0-9]+)/", text)[1]
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/control/bot/desk") as answer:
            self.assertEqual(answer.status, 200)
        # A second run shows what runs and asks nothing.
        code, text = self.talk([])
        self.assertEqual(code, 0, text)
        self.assertNotIn("first bot", text)

        # After `down` it starts again on the same port, and asks nothing.
        subprocess.run([sys.executable, PROGRAM, "down"], env=self.env, stdout=subprocess.DEVNULL, check=True)
        code, text = self.talk([])
        self.assertEqual(code, 0, text)
        self.assertNotIn("first bot", text)
        self.assertIn(f"up, http://127.0.0.1:{port}/", text)

    def test_stopping_changes_nothing(self):
        code, text = self.talk([("first bot", "\x03")])
        self.assertEqual(code, 1, text)
        self.assertIn("Stopped", text)
        self.assertFalse(os.path.exists(self.env["FU_TOWN_DIR"]))


if __name__ == "__main__":
    unittest.main()
