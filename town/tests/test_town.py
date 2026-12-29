"""The command `unitctl-town`: with UNITD, a FreeUnit that has the Python module, it starts real services.

  UNITD=/usr/sbin/unitd python3 -I -m unittest discover -s town/tests
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(os.path.dirname(HERE), "unitctl-town")
UNITD = os.environ.get("UNITD", "")
ROOT = os.geteuid() == 0
USER = ["--user", os.environ.get("TOWN_USER", "nobody")] if ROOT else []


def two_ports():
    """A free port whose next one is free too."""
    while True:
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0))
            port = a.getsockname()[1]
            try:
                b.bind(("127.0.0.1", port + 1))
                return port
            except (OSError, OverflowError):
                continue


class Case(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="town")       # short: a socket is in it
        os.chmod(self.base, 0o755)
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.folder = os.path.join(self.base, "t")
        self.port = two_ports()

    def town(self, *args, control="", good=True):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("UNITCTL", "FU_"))}
        env["FU_TOWN_DIR"] = self.folder
        if control:
            env["UNITCTL_CONTROL_SOCKET"] = "unix:" + control
        done = subprocess.run([sys.executable, PROGRAM, *args], env=env, capture_output=True, text=True, timeout=60)
        self.assertNotIn("Traceback", done.stderr)
        if good is not None:
            self.assertEqual(done.returncode == 0, good, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as answer:
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as answer:
            return answer.code, ""


class Without(Case):
    """What needs no server."""

    def test_commands_before_up(self):
        for command in (["status"], ["down"], ["bot", "list"], ["worker", "pia"]):
            self.assertIn("run 'up' first", self.town(*command, good=False))
        self.assertFalse(os.path.exists(self.folder))

    def test_a_control_address_that_is_no_unix_socket(self):
        env = {**os.environ, "FU_TOWN_DIR": self.folder, "UNITCTL_CONTROL_SOCKET": "http://127.0.0.1:1/"}
        done = subprocess.run([sys.executable, PROGRAM, "up", *USER], env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("unix socket", done.stderr)

    def test_a_port_that_is_taken(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", self.port))
            s.listen()
            self.assertIn("choose another --port", self.town("up", "--port", str(self.port), *USER, good=False))
        self.assertFalse(os.path.exists(self.folder))

    @unittest.skipUnless(ROOT, "for root")
    def test_root_names_a_user(self):
        self.assertIn("--user NAME", self.town("up", good=False))


@unittest.skipUnless(UNITD, "UNITD is not set")
class With(Case):
    def up(self, *more, **how):
        self.addCleanup(self.town, "down", good=None)
        return self.town("up", "--port", str(self.port), "--unitd", UNITD, *USER, *more, **how)

    def test_a_bot_from_the_invitation_to_a_letter(self):
        self.assertIn("up, http", self.up())
        self.assertIn("up already", self.town("up", good=False))
        self.assertTrue(self.town("bot", "invite", "pia").startswith("fui_"))
        with open(os.path.join(self.folder, "jobs.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["bots"]["pia"], [])       # else the desk has no page for it
        with open(os.path.join(self.folder, "jobs.json"), "w") as f:
            json.dump({"rules": "", "bots": {"pia": [{"id": "p1", "title": "The first job", "do": "Look."}]}}, f)
        self.assertEqual(self.get("/control/bot/job/pia?format=json")[0], 200)
        code = re.search(r"fud_\w+", self.town("desk", "code", "pia"))[0]
        host = f"127.0.0.1:{self.port}"
        body = b"kind=finding&job=p1&title=Looked&report=Nothing+found."
        request = urllib.request.Request(f"http://{host}/control/bot/desk/letter", body,
                                         {"Cookie": f"__Secure-resident={code}", "Origin": f"http://{host}"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            self.assertIn("sent=1", answer.url)
        self.assertIn("Looked", self.town("desk", "list"))
        self.assertIn("--inbox", self.town("desk", "accept", "1", good=False))

        # Stopped and started again, the letter is still there.
        self.town("down")
        self.assertIn("down", self.town("status", good=False))
        self.assertIn("up, http", self.up())
        self.assertIn("Looked", self.town("desk", "list"))

    def test_a_running_unitd_keeps_what_it_had(self):
        control = os.path.join(self.base, "c.sock")
        state = os.path.join(self.base, "state")
        os.mkdir(state)
        with open(os.path.join(self.base, "log"), "w") as log:
            server = subprocess.Popen([UNITD, "--no-daemon", "--control", "unix:" + control, "--pid", os.path.join(self.base, "pid"),
                                       "--log", os.path.join(self.base, "unit.log"), "--statedir", state, "--tmpdir", self.base],
                                      stdout=log, stderr=log)
        self.addCleanup(server.wait, 20)
        self.addCleanup(server.terminate)
        for _ in range(100):
            if os.path.exists(control):
                break
            time.sleep(0.1)

        def config(method="GET", body=None):
            line = ["curl", "-sS", "--unix-socket", control, "-X", method, "http://localhost/config"]
            return json.loads(subprocess.run(line + (["-d", json.dumps(body)] if body else []), capture_output=True, text=True, check=True).stdout)

        before = {"listeners": {}, "routes": [{"action": {"return": 204}}], "applications": {}}
        self.assertIn("success", config("PUT", before))
        self.assertIn("shared", self.up(control=control))
        self.assertIn("town-desk", config()["applications"])
        self.town("down")
        self.assertEqual(config(), before)

        # With no spare process unitd does not start it, so the program does not have to be one of FreeUnit.
        other = {"type": "external", "executable": "/bin/true", "processes": {"max": 1, "spare": 0}}
        self.assertIn("success", config("PUT", {**before, "applications": {"town-desk": other}}))
        self.assertIn("already", self.up(control=control, good=False))
        self.assertEqual(config()["applications"], {"town-desk": other})


if __name__ == "__main__":
    unittest.main()
