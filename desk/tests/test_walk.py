"""The walk of demo.py over real HTTP: sign in, read a task, send a letter, what the owner sees.

  python3 -I -m unittest discover -s desk/tests
"""

import http.client
import io
import os
import shutil
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from urllib.parse import urlencode
from wsgiref.simple_server import WSGIRequestHandler, make_server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bots  # noqa: E402
import demo  # noqa: E402
import desk  # noqa: E402


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Walk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        for module, name in ((bots, "DB"), (desk, "JOBS"), (desk, "TASKS"), (desk, "BUS"), (desk, "INBOX"), (desk, "COOKIE")):
            self.addCleanup(setattr, module, name, getattr(module, name))
        self.addCleanup(setattr, desk.job_file, "kept", (None, None))
        self.codes = demo.load(folder)[2]
        server = make_server("127.0.0.1", 0, demo.plain_http(desk.application), handler_class=Quiet)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.port = server.server_port

    def ask(self, path, cookie="", form=None):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(link.close)
        headers = {"Cookie": cookie} if cookie else {}
        if form is not None:
            headers |= {"Content-Type": "application/x-www-form-urlencoded", "Origin": f"http://127.0.0.1:{self.port}"}
        link.request("GET" if form is None else "POST", path, urlencode(form) if form is not None else None, headers)
        answer = link.getresponse()
        return answer.status, answer.headers, answer.read().decode()

    def sign_in(self, name):
        status, headers, _ = self.ask(desk.HOME + "/enter", form={"invitation": self.codes[name]})
        self.assertEqual(status, 303)
        self.assertNotIn("Secure;", headers["Set-Cookie"])
        return headers["Set-Cookie"].partition(";")[0]

    def owner(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            desk.main(list(args))
        return out.getvalue()

    def test_the_whole_walk(self):
        texts = {name: self.ask(desk.JOB + name + "/walk-log", self.sign_in(name))[2] for name in self.codes}
        self.assertIn("File: src/nxt_router_access_log.c", texts["repo-bot"])
        self.assertIn("https://raw.githubusercontent.com/freeunitorg/freeunit/f1845d77/", texts["link-bot"])
        self.assertIn("The patch:", texts["text-bot"])
        self.assertNotIn("https://github.com", texts["text-bot"])

        cookie = self.sign_in("text-bot")
        self.assertIn('name="commit"', self.ask(desk.HOME, cookie)[2])
        status = self.ask(desk.HOME + "/letter", cookie, {"kind": "finding", "job": "walk-log", "title": "No lost line found",
                                                          "report": "Read the patch only."})[0]
        self.assertEqual(status, 303)
        self.assertIn("release 1.37.4, commit f1845d77", self.owner("list"))
        self.assertIn("not offered: walk-build, needs build", self.owner("jobs"))
        self.assertNotIn("Your other pages", self.ask(desk.HOME, cookie)[2])     # nothing under it
        self.owner("ask", "1", "Which line?")
        # The letters do not fit on the first page of the desk, so the link opens their own page.
        self.assertIn(f'<a href="{desk.HOME}?list=letters&amp;from=0">A question on letter 1 waits', self.ask(desk.HOME, cookie)[2])
        self.assertIn('<li id="letter1">', self.ask(desk.HOME + "?list=letters&from=0", cookie)[2])
        self.ask(desk.HOME + "/letter", cookie, {"letter": "1", "report": "The patch line."})
        self.assertNotIn("waits for your answer", self.ask(desk.HOME, cookie)[2])
        self.owner("tag", "1", "1.37.4", "d941353f")
        self.owner("accept", "1", "checked")
        with open(desk.BUS, encoding="utf-8") as f:
            line = f.read()
        self.assertIn('x-fu-release', line)
        self.assertIn('d941353f', line)


if __name__ == "__main__":
    unittest.main()
