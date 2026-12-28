"""The events in the game: a site that falls, a unit that waits for news, and the page for a person.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_play  # noqa: E402
from test_play import play  # noqa: E402

FOLLOW = os.path.join(os.path.dirname(play.HERE), "desk", "follow.py")


class Site(BaseHTTPRequestHandler):
    status = 200

    def do_HEAD(self):
        self.send_response(self.status)
        self.end_headers()

    def log_message(self, *args):
        pass


class Events(unittest.TestCase):
    call, bot, finish = (getattr(test_play.Play, name) for name in ("call", "bot", "finish"))

    def setUp(self):
        # A reader that waits is still in the folder when its program is gone, so the end of the server waits for it.
        short = mock.patch.object(play.desk, "WAIT_MAX", 2)
        short.start()
        self.addCleanup(short.stop)
        test_play.Play.setUp(self)
        self.server.daemon_threads = False

    def site(self):
        server = HTTPServer(("127.0.0.1", 0), type("One", (Site,), {}))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with open(os.path.join(self.folder, "town.json"), "w") as f:
            json.dump({"sites": {"shop": {"kind": "wordpress", "port": server.server_port}}}, f)
        return server

    def events(self, query=""):
        status, text = self.call("/control/bot/events?format=json&" + query)
        self.assertEqual(status, 200)
        return json.loads(text)

    def follow(self, *args):
        env = {**os.environ, "FU_DESK_CODE_FILE": os.path.join(self.folder, "none")}
        run = subprocess.Popen([sys.executable, FOLLOW, "--url", self.home + "/control/bot/desk", *args], env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(run.stdout.close)
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        return run

    @mock.patch.object(play.watch, "AGAIN", 0)
    def test_a_site_falls_and_a_unit_hears_of_it_at_once(self):
        site = self.site()
        self.game.look()
        unit = self.follow("--since", "0", "--from", "sites")
        self.assertEqual(json.loads(unit.stdout.readline())["what"], "works")
        site.RequestHandlerClass.status = 503
        self.game.look()
        self.game.look()
        event = json.loads(unit.stdout.readline())
        self.assertEqual((event["thing"], event["what"], event["kind"], event["bad"]), ("shop", "trouble", "503", True))
        site.shutdown()
        site.server_close()
        self.game.look()
        self.assertEqual(json.loads(unit.stdout.readline())["what"], "off")
        home = self.call("/")[1]
        self.assertIn("<strong>сайт shop</strong> Поломка: не отвечает", home)
        self.assertIn("отвечает с ошибкой, код 503", home)
        self.assertEqual(json.loads(self.call("/state")[1])["sites"][0]["what"], "off")

    def test_the_page_counts_repeats(self):
        self.game.new_bot("pi", kind="agent", runs="computer")
        with mock.patch.object(play.desk, "STEP_SAME", 0), play.closing(play.desk.database()) as db:
            for _ in range(24):
                play.desk.step(db, "pi", {"kind": "write", "text": "unitd жив <b>"})
            db.execute("COMMIT")
        page = self.call("/events")[1]
        self.assertRegex(page, r"</time> \(24 раза\) <strong>pi</strong> говорит: unitd жив &lt;b&gt;</li>")
        self.assertIn("<strong>pi</strong>: бот, на компьютере. Назначение: берёт задания с доски", page)
        self.assertLess(len(page.encode()), 16_000)

    def test_a_full_page_stays_under_16_kb(self):
        with play.closing(play.desk.database()) as db:
            for i in range(40):
                name = f"unit-{i}-" + "x" * 20
                play.desk.move(db, "step", name, kind="write", text="&" * 160)
            db.execute("COMMIT")
        self.assertLess(len(self.call("/events")[1].encode()), 16_000)
        self.assertLess(len(self.call("/")[1].encode()), 16_000)

    def test_a_unit_that_was_started_here_starts_and_stops_in_the_events(self):
        self.game.start("ada")
        self.game.stop(["ada"])
        self.game.start("bob")
        self.game.running["bob"].kill()
        self.game.running["bob"].wait()
        self.game.look()
        moves = [(e["who"], e["what"], e["why"], e.get("bad", False)) for e in self.events("since=0&from=units")["events"]]
        self.assertEqual(moves, [("ada", "start", "owner", False), ("ada", "stop", "owner", False),
                                 ("bob", "start", "owner", False), ("bob", "stop", "failed", True)])
        self.assertEqual(self.events()["units"]["ada"]["kind"], "script")

    def test_the_last_number_is_kept_in_a_file(self):
        self.finish(self.bot("muse"))
        state = os.path.join(self.folder, "seen")
        self.assertEqual(self.follow("--state", state, "--once").communicate(timeout=30)[0], "")
        play.desk.unit_moves("muse", "start", "schedule")
        said = self.follow("--state", state, "--once").communicate(timeout=30)[0].splitlines()
        self.assertEqual([json.loads(s)["what"] for s in said], ["start"])
        self.assertEqual(self.follow("--state", state, "--once").communicate(timeout=30)[0], "")


if __name__ == "__main__":
    unittest.main()
