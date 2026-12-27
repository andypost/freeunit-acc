"""Opening a site.  The programs `ngrok` and `lt` are stand-ins here: nothing goes to the internet.

With UNITD, a FreeUnit that has the Python and PHP modules, the whole way is walked.
"""

import contextlib
import http.client
import json
import os
import pty
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import board                                                                # noqa: E402
import tunnel                                                               # noqa: E402
from test_sites import Served as Sites                                      # noqa: E402
from test_town import PROGRAM, ROOT, UNITD                                  # noqa: E402

# The outer side of the stand-ins: http.server on a free port that asks the site as a tunnel does.
OUTSIDE = '''#!%s -I
import http.client, http.server, json, os, sys, threading
count = 0
class Guest(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        global count
        if self.path == "/api/tunnels":
            status, body = 200, json.dumps({"tunnels": [{"metrics": {"http": {"count": count}}}]}).encode()
        else:
            count += 1
            site = http.client.HTTPConnection("127.0.0.1", PORT)
            kept = {k: v for k, v in self.headers.items() if k.lower() != "host"}
            site.request(self.command, self.path, headers={**kept, "Host": "guest.example", "X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.9"})
            answer = site.getresponse()
            status, body = answer.status, answer.read()
            seen(self)
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_POST = do_GET
    def log_message(self, *a): pass
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Guest)
me = "127.0.0.1:%%d" %% server.server_port
''' % sys.executable
NGROK = OUTSIDE + '''
PORT = int(sys.argv[2].split(":")[1])
def seen(guest): pass
print(json.dumps({"msg": "starting web service", "addr": me}), flush=True)
print(json.dumps({"msg": "started tunnel", "url": "http://" + me}), flush=True)
server.serve_forever()
'''
LT = OUTSIDE + '''
PORT = int(sys.argv[2])
def seen(guest): print("Sun Dec 27 2026", guest.command, guest.path, flush=True)
print("your url is: http://" + me, flush=True)
server.serve_forever()
'''
REFUSED = "#!/bin/sh\necho 'ERROR: authentication failed: token SECRET123'\necho 'ERROR: ERR_NGROK_4018'\nexit 1\n"


class Words(unittest.TestCase):
    def test_ngrok(self):
        t = tunnel.Ngrok()
        for line in ('{"msg":"starting web service","addr":"127.0.0.1:4041"}', '{"msg":"started tunnel","url":"https://a.example"}', "[]", "words"):
            t.line(line)
        self.assertEqual((t.url, t.web, t.code), ("https://a.example", "127.0.0.1:4041", ""))
        t.line('{"err":"token SECRET, ERR_NGROK_108"}')
        self.assertEqual(t.code, "ERR_NGROK_108")
        with mock.patch.object(tunnel.urllib.request.OpenerDirector, "open", side_effect=OSError):
            t.look()
        self.assertIsNone(t.requests)

    def test_localtunnel(self):
        t = tunnel.Localtunnel()
        for line in ("your url is: https://b.example", "Sun Dec 27 2026 GET /", "Sun Dec 27 2026 GET /x", "other"):
            t.line(line)
        self.assertEqual((t.url, t.requests), ("https://b.example", 2))


class Board(unittest.TestCase):
    def test_silence_is_no_data_and_the_answer_is_short(self):
        with tempfile.TemporaryDirectory() as folder:
            def put(name, beat):
                with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as f:
                    json.dump({"name": name, "type": "drupal", "state": "open", "tunnel": "ngrok", "url": "https://" + "x" * 200, "since": "s",
                               "until": "u", "requests": None, "seen": tunnel.stamp(beat), "why": "", "beat": beat, "port": 1, "end": 1}, f)
            put("fresh", time.time())
            put("silent", time.time() - 100)
            fresh, silent = board.read(folder)
            self.assertEqual((fresh["state"], silent["state"]), ("open", "nodata"))
            self.assertGreaterEqual(silent["ago"], 100)
            self.assertNotIn("port", fresh)
            for i in range(100):
                put(f"n{i}", time.time())
            for as_json in (False, True):
                text = board.answer(folder, "t", as_json)
                self.assertLessEqual(len(text.encode()), board.SIZE)
            self.assertGreater(json.loads(text)["left_out"], 0)


@unittest.skipUnless(UNITD and not ROOT, "needs UNITD and an ordinary user")
class Opened(Sites):
    FILES = {**Sites.FILES, "index.php": '<?php echo $_SERVER["HTTPS"] ?? "", " ", $_SERVER["HTTP_HOST"], " ", $_SERVER["REQUEST_URI"];'}

    def setUp(self):
        self.programs = tempfile.mkdtemp(prefix="tun")
        self.addCleanup(subprocess.run, ["rm", "-rf", self.programs])
        os.chmod(self.programs, 0o755)
        for name, text in (("ngrok", NGROK), ("lt", LT)):
            self.program(name, text)
        changed = mock.patch.dict(os.environ, {"PATH": self.programs + ":" + os.environ["PATH"]})
        changed.start()
        self.addCleanup(changed.stop)
        super().setUp()
        self.add("one")

    # The tests of the class above run in their own module.
    test_from_adding_to_removing = test_a_site_that_does_not_answer_is_taken_back = None

    def program(self, name, text):
        path = os.path.join(self.programs, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def share(self, *args, says="yes"):
        """At a terminal, as the owner."""
        pid, terminal = pty.fork()
        if not pid:
            os.environ["FU_TOWN_DIR"] = self.folder
            os.execv(sys.executable, [sys.executable, PROGRAM, "share", *args])
        text, said = b"", False
        while select.select([terminal], [], [], 60)[0]:
            try:
                text += os.read(terminal, 4096)
            except OSError:
                break
            if b"Type yes" in text and not said:
                said = True
                os.write(terminal, says.encode() + b"\n")
        os.close(terminal)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        self.assertNotIn(b"Traceback", text)
        return code, text.decode()

    def state(self):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.board_port, timeout=5)) as c:
            c.request("GET", "/shares?format=json")
            found = json.load(c.getresponse())["shares"]
        return found[0] if found else None

    @property
    def board_port(self):
        with open(os.path.join(self.folder, "town.json"), encoding="utf-8") as f:
            return json.load(f)["port"] + 2

    def until(self, check, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.2)
        self.fail(f"not in time: {self.state()}")

    def guest(self, path="/", method="GET", **headers):
        with contextlib.closing(http.client.HTTPConnection(self.url.split("//")[1], timeout=10)) as c:
            c.request(method, path, headers={k.replace("_", "-"): v for k, v in headers.items()})
            answer = c.getresponse()
            return answer.status, answer.read().decode()

    def open(self, *args):
        code, text = self.share("one", *args)
        self.assertEqual(code, 0, text)
        self.url = self.state()["url"]
        return text

    def closed(self):
        with self.assertRaises(OSError):
            self.guest()

    def test_the_owner_has_to_agree(self):
        self.assertIn("at a terminal", self.town("share", "one", good=False))
        for says in ("", "y", "no"):
            self.assertIn("Nothing was opened", self.share("one", says=says)[1])
        for name in ("town-desk", "town-shares", "play"):
            self.assertIn("there is no site", self.town("share", name, good=False))
        self.assertIsNone(self.state())
        self.assertIn("no site was opened", self.town("share"))

    def test_what_a_guest_gets_and_the_numbers(self):
        for program in ("ngrok", "localtunnel"):
            self.open("--with", program)
            self.assertEqual(self.guest("/node/1"), (200, "on guest.example /node/1"))
            self.assertEqual(self.guest("/core/a.css"), (200, "css"))
            for path in ("/user/login", "/USER/login", "//user/login", "/%75ser/login", "/index.php/user/login", "/de/user", "/admin/x", "/update.php",
                         "/update.php/x", "/wp-login.php", "/wp-admin/x", "/sites/default/settings.php", "/sites/default/files/.sqlite"):
                self.assertEqual(self.guest(path)[0], 404, path)
            self.assertEqual(self.guest("/users-of-this")[0], 200)
            self.assertEqual(self.guest(method="POST")[0], 405)
            self.assertEqual(self.guest(X_HTTP_Method_Override="POST")[0], 405)
            self.assertEqual(self.guest(Authorization="Basic YTpi")[0], 405)
            self.assertEqual(self.guest("/?_method=DELETE")[0], 405)
            self.assertEqual(self.get("/user/login")[0], 200)               # the owner, here
            self.until(lambda: (self.state()["requests"] or 0) >= 20)
            state = self.state()
            self.assertEqual((state["name"], state["type"], state["state"], state["tunnel"]), ("one", "drupal", "open", program))
            self.assertLess(state["ago"], 20)
            self.assertIn("open already", self.share("one")[1])
            self.assertIn("one is closed", self.town("share", "one", "off"))
            self.assertEqual((self.state()["state"], self.state()["url"]), ("closed", None))
            self.closed()

    def test_it_ends_with_its_time_its_application_and_its_town(self):
        self.open("--minutes", "1")
        # The application is killed; FreeUnit starts it again, and it opens nothing.
        found = subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", '^unit: "share-one" application'], capture_output=True, text=True).stdout.split()
        self.assertTrue(found)
        for pid in found:
            os.kill(int(pid), signal.SIGKILL)
        self.until(lambda: self.state()["state"] == "closed")
        self.closed()
        time.sleep(1)
        self.assertEqual(self.state()["state"], "closed")

        self.open()
        self.add("two")                                                     # another change leaves the tunnel alone
        self.assertEqual(self.guest()[0], 200)
        self.town("down")
        self.closed()
        self.town("up")
        self.assertEqual(self.state()["state"], "closed")
        self.closed()

    def test_the_time_is_over(self):
        run = {"name": "one", "type": "drupal", "tunnel": "ngrok", "port": self.port, "since": "s", "until": "u", "end": time.time() + 3}
        path = os.path.join(self.base, "state.json")
        holder = subprocess.Popen([sys.executable, tunnel.__file__, path, json.dumps(run)], stdin=subprocess.PIPE)
        self.addCleanup(holder.stdin.close)
        self.assertEqual(holder.wait(20), 0)
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual((state["state"], state["why"]), ("closed", "its time was over"))

    def test_a_refused_tunnel_does_not_tell_the_token(self):
        self.program("ngrok", REFUSED)
        code, text = self.share("one", "--with", "ngrok")
        self.assertEqual(code, 1)
        self.assertIn("ERR_NGROK_4018", text)
        self.assertNotIn("SECRET123", text + json.dumps(self.state()))
        self.assertEqual(self.state()["state"], "failed")

    def test_the_answer_is_only_for_this_computer(self):
        for host, status in (("127.0.0.1", 200), ("localhost:1", 200), ("guest.example", 403)):
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.board_port, timeout=5)) as c:
                c.request("GET", "/shares", headers={"Host": host})
                self.assertEqual(c.getresponse().status, status)


del Sites                               # so that its own tests are not found here again

if __name__ == "__main__":
    unittest.main()
