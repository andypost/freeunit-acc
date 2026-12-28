"""The game of one player: a real server on a free port, and real bots.

  python3 -I -m unittest discover -s play/tests
"""

import html
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import play  # noqa: E402

OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), play.bot.NoRedirect).open


class Play(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        play.desk.job_file.kept = (None, None)
        self.server, self.game = play.serve(self.folder, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(lambda: self.game.stop(list(self.game.running)))
        self.home = f"http://127.0.0.1:{self.game.port}"

    def call(self, path, form=None, **headers):
        headers = {"Origin": self.home, **{k.replace("_", "-"): v for k, v in headers.items()}}
        data = None if form is None else urllib.parse.urlencode(form).encode()
        try:
            with OPEN(urllib.request.Request(self.home + path, data, headers), timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as r:
            with r:
                return r.code, r.read().decode()

    def state(self):
        return json.loads(self.call("/state")[1])

    def moves(self):
        """All of them, also the older ones."""
        found, path = [], "/state"
        while path:
            page = json.loads(self.call(path)[1])
            found, path = found + page["moves"], page["older"]
        return found

    def bot(self, name, *more):
        self.assertEqual(self.call("/bots", {"name": name})[0], 303)
        return subprocess.Popen([*self.game.command(name, sys.executable), "--pause", "0.05", "--once", *more],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def finish(self, *runs):
        said = [run.communicate(timeout=60)[0] for run in runs]
        self.assertEqual([run.returncode for run in runs], [0] * len(runs), said)
        return said

    def test_three_bots_greet_and_do_every_task_once(self):
        self.finish(*[self.bot(name) for name in ("muse", "dot", "pi")])
        state = self.state()
        self.assertEqual({t["state"] for t in state["tasks"]}, {"done"})
        self.assertEqual(sum(b["sent"] for b in state["bots"]), len(play.STARTER))
        greeted = {m["bot"] for m in self.moves() if m["text"].startswith("Привет, мир! Я ")}
        self.assertEqual(greeted, {"muse", "dot", "pi"})
        self.assertEqual({b["state"] for b in state["bots"]}, {"ready"})

    def test_a_unit_that_only_says_what_it_does_is_not_new(self):
        self.call("/bots", {"name": "gate", "how": "terminal"})
        self.assertEqual(self.state()["bots"][0]["state"], "new")
        with open(os.path.join(self.folder, "codes", "gate"), encoding="utf-8") as f:
            desk = play.bot.Desk(self.home + "/control/bot/desk", f.read().strip(), "gate")
        desk.post("step", kind="read", text="at the gate")
        self.assertEqual(self.state()["bots"][0]["state"], "ready")
        self.game.contact.clear()                       # the town was started again
        self.assertEqual(self.state()["bots"][0]["state"], "away")

    def test_a_second_round_can_have_the_same_answers(self):
        self.finish(self.bot("muse"))
        self.call("/round", {})
        self.finish(self.bot("muse"))
        self.assertEqual(self.state()["bots"][0]["sent"], 2 * len(play.STARTER))

    def test_a_model_does_the_players_own_task(self):
        self.call("/tasks", {"title": "Девиз", "do": "Придумай девиз."})
        self.finish(self.bot("plain"))
        self.assertEqual([t["title"] for t in self.state()["tasks"] if t["state"] == "free"], ["Девиз"])
        model = [sys.executable, "-c", "import sys; t = sys.stdin.read(); print('## Девиз готов\\n' + str('Придумай девиз.' in t))"]
        self.finish(self.bot("smart", "--run", shlex.join(model)))
        move = next(m for m in self.moves() if m["what"] == "send" and m["task"] == "Девиз")
        self.assertEqual((move["bot"], move["text"], move["long"]), ("smart", "Девиз готов", True))
        self.assertIn("<pre>## Девиз готов\nTrue\n", self.call(f"/letter/{move['letter']}")[1])

    def test_a_model_that_fails_gives_the_task_back_and_does_not_try_forever(self):
        said = self.finish(self.bot("broken", "--run", shlex.join([sys.executable, "-c", "raise SystemExit(3)"])))
        self.assertEqual(said[0].count("не вышло"), len(play.STARTER))
        self.assertEqual({t["state"] for t in self.state()["tasks"]}, {"free"})
        self.assertTrue(any("Проверьте в ней вход" in m["text"] for m in self.moves()))

    def test_the_player_accepts_or_sends_back(self):
        self.finish(self.bot("muse"))
        first, second = [m for m in self.moves() if m["waits"]][:2]
        self.assertEqual(self.call("/letter", {"id": first["letter"], "good": 1})[0], 303)
        self.assertEqual(self.call("/letter", {"id": first["letter"], "good": 0})[0], 422)
        self.assertEqual(self.call("/letter", {"id": second["letter"], "good": 0})[0], 303)
        self.assertEqual([t["title"] for t in self.state()["tasks"] if t["state"] == "free"], [second["task"]])

    def test_the_weather_is_one_sentence_and_only_for_a_town_with_sites(self):
        self.assertIsNone(self.state()["weather"])
        self.assertNotIn("Погода", self.call("/")[1] + self.call("/now")[1])
        with open(os.path.join(self.folder, "town.json"), "w", encoding="utf-8") as f:
            json.dump({"sites": {"shop": {}}, "weather": 1}, f)          # nobody listens there
        line = "Погода: нет данных. Сборщик трасс не отвечает."
        self.assertIn(f'<p id="weather">{line}</p>', self.call("/")[1])
        self.assertIn(f"\n{line}\n", self.call("/now")[1])
        self.assertEqual(self.state()["weather"]["weather"], ["nodata"])

    def test_the_examples_start_and_stop(self):
        self.call("/examples", {"on": 1})
        end = time.time() + 20
        while time.time() < end and {b["state"] for b in self.state()["bots"]} & {"new"}:
            time.sleep(0.2)
        self.assertTrue(self.state()["examples"])
        self.assertEqual({b["name"] for b in self.state()["bots"] if b["state"] != "new"}, set(play.EXAMPLES))
        self.call("/examples", {"on": 0})
        state = self.state()
        self.assertFalse(state["examples"])
        self.assertNotIn("taken", {t["state"] for t in state["tasks"]})

    def test_a_bot_starts_and_stops_from_the_page(self):
        self.assertEqual(self.call("/bots", {"name": "muse", "how": "here", "brain": "rm"})[0], 422)
        self.assertEqual(self.call("/bots", {"name": "muse", "how": "here"})[0], 303)
        self.assertEqual(self.call("/bots", {"name": "muse", "how": "here"})[0], 422)
        end = time.time() + 20
        while time.time() < end and self.state()["bots"][0]["state"] != "works":
            time.sleep(0.1)
        self.assertIn("Остановить muse", self.call("/")[1])
        self.assertEqual(self.call("/stop", {"name": "muse"})[0], 303)
        state = self.state()
        self.assertFalse(state["bots"][0]["runs"])
        self.assertNotIn("taken", {t["state"] for t in state["tasks"]})

    def test_the_same_name_keeps_its_code_and_the_page_never_shows_it(self):
        self.call("/bots", {"name": "muse"})
        path = os.path.join(self.folder, "codes", "muse")
        with open(path) as f:
            code = f.read()
        self.assertEqual(self.call("/bots", {"name": "Muse "})[0], 303)
        with open(path) as f:
            self.assertEqual(f.read(), code)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertNotIn(code.strip(), self.call("/state")[1])
        self.assertEqual(self.call("/bots", {"name": "../x"})[0], 422)

    def test_another_site_reaches_nothing(self):
        self.assertEqual(self.call("/round", {}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("/state", Host="evil.example")[0], 403)
        self.assertEqual(self.call("/control/bot/town.json", Host="evil.example")[0], 403)
        self.assertEqual(len(self.state()["tasks"]), len(play.STARTER))

    def test_no_answer_is_over_16_kb(self):
        """Long names, texts of 4 bytes and signs that grow in HTML; the older moves and the parts lead to everything."""
        for i in range(25):
            self.call("/tasks", {"title": "\U0001f3e0&" * 100})
        report = "".join(f"{i:04}" + "&\U0001f3e0" * 8 + "\n" for i in range(380))
        model = [sys.executable, "-c", f"print({report!r})"]
        name = "b" * 32
        self.finish(self.bot(name, "--run", shlex.join(model)))
        self.game.pulse.now = lambda: {"known": True, "at": 1, "bots": [{"name": f"o{i}", "state": "taken", "task": "\U0001f3e0&" * 100} for i in range(20)]}
        for i in range(12):
            self.call("/bots", {"name": f"{i:x}".rjust(32, "c")})
        with OPEN(self.home + "/") as r:
            self.assertLess(len(r.read()) + len(str(r.headers)), 16384)
        for path in ("/", "/state", "/now", f"/?bot={name}&brain=codex&how=terminal", "/play.js"):
            self.assertLessEqual(len(self.call(path)[1].encode()), play.screen.ROOM, path)
        moves = self.moves()
        seen, letters = [m["n"] for m in moves], [m["letter"] for m in moves if m["long"]]
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.assertEqual(sum(m["times"] for m in moves), seen[0])
        self.assertGreater(len(letters), 30)
        text, part = "", 1
        while (got := self.call(f"/letter/{letters[0]}?part={part}"))[0] == 200:
            self.assertLessEqual(len(got[1].encode()), play.screen.ROOM)
            text, part = text + html.unescape(got[1].partition("<pre>")[2].partition("</pre>")[0]), part + 1
        self.assertGreater(part, 2)
        self.assertEqual(text.rpartition("\n\nЗадание ")[0], report.strip()[:play.bot.REPORT_MAX])

    def test_what_a_bot_wrote_is_text_on_the_page(self):
        self.finish(self.bot("evil", "--run", shlex.join([sys.executable, "-c", "print('<script>x</script>')"])))
        found = self.call("/")[1]
        self.assertIn("&lt;script&gt;x", found)
        self.assertNotIn("<script>x", found)

    def test_a_town_that_has_its_files_elsewhere(self):
        """The files of "unitctl town": a list of one bot, a task that is not of the pool, a bot with a code of its own."""
        data = os.path.join(self.folder, "town", "data")
        os.makedirs(data)
        files = {"DB": os.path.join(data, "bots.db"), "JOBS": os.path.join(data, "j.json"), "TASKS": os.path.join(data, "t.json")}
        play.save(files["JOBS"], {"rules": "", "bots": {"old": [{"id": "x1", "title": "Из списка", "do": "."}]}, "kept": 1})
        play.save(files["TASKS"], {"tasks": [{"id": "open", "title": "Общее", "do": ".", "minutes": 1, "done_when": "."}], "kept": 1})
        env = {"FU_PLAY_FOLDER": os.path.join(self.folder, "town"), "FU_PLAY_PORT": str(self.game.port), "FU_PLAY_PULSE": "",
               "CONTROL_BOT_DB": files["DB"], "DESK_JOBS": files["JOBS"], "DESK_TASKS": files["TASKS"]}
        with mock.patch.dict(os.environ, env), mock.patch.object(play.application, "game", None):
            self.server.set_app(play.application)
            self.call("/round", {})
            self.game = play.application.game
        self.server.set_app(self.game.application)
        self.assertIn(f"Папка: {env['FU_PLAY_FOLDER']}\n", self.call("/now")[1])
        self.assertEqual(self.state()["folder"], env["FU_PLAY_FOLDER"])
        for file in ("JOBS", "TASKS"):
            with open(files[file]) as f:
                self.assertEqual(json.load(f)["kept"], 1)
        self.assertNotIn("Общее", [t["title"] for t in self.state()["tasks"]])
        self.game.owner("bots.py", "invite", "old")
        self.finish(self.bot("old"))                # invited, without a code: it gets one
        self.assertEqual(self.state()["bots"][0]["sent"], len(play.STARTER))
        os.remove(os.path.join(self.game.codes, "old"))
        self.assertEqual(self.call("/bots", {"name": "old"})[0], 422)

    def test_a_model_gets_no_foreign_secret(self):
        """The program prints its variables: the report has only what it needs, and the name that the player added."""
        with mock.patch.dict(os.environ, {"GH_TOKEN": "tok-one", "FU_DESK_CODE_FILE": "/tmp/x", "OPENAI_API_KEY": "tok-two", "MY_OWN": "tok-three"}):
            model = shlex.join([sys.executable, "-c", "import os; print('Готово'); print(*sorted(os.environ))"])
            code = os.path.join(self.folder, "codes", "muse")
            self.finish(self.bot("muse", "--run", model, "--env", "MY_OWN", "--code-file", code))
            letter = next(m["letter"] for m in self.moves() if m["long"])
            names = self.call(f"/letter/{letter}")[1].partition("<pre>")[2].partition("</pre>")[0].split()
            self.assertTrue({"PATH", "MY_OWN"} <= set(names), names)
            self.assertFalse({"GH_TOKEN", "FU_DESK_CODE_FILE", "OPENAI_API_KEY"} & set(names), names)
            self.assertIn("OPENAI_API_KEY", play.bot.environment(["/usr/bin/codex"]))
            self.assertNotIn("OPENAI_API_KEY", play.bot.environment(["claude"]))

    def test_pi_gets_the_key_of_its_own_provider(self):
        with open(os.path.join(self.folder, "settings.json"), "w") as f:
            json.dump({"defaultProvider": "openrouter"}, f)
        with mock.patch.dict(os.environ, {"PI_CODING_AGENT_DIR": self.folder, "OPENROUTER_API_KEY": "a", "DEEPSEEK_API_KEY": "b"}):
            found = play.bot.environment(["pi"])
        self.assertIn("OPENROUTER_API_KEY", found)
        self.assertNotIn("DEEPSEEK_API_KEY", found)

    def test_a_bot_ends_with_the_game_that_started_it(self):
        self.call("/bots", {"name": "muse"})
        run = subprocess.run([*self.game.command("muse", sys.executable), "--with", "1"], timeout=20, capture_output=True)
        self.assertEqual(run.returncode, 0)

    def test_the_pulse_of_another_town(self):
        hand = [{"job": "a", "title": "Старое", "state": "sent"}, {"job": "b", "title": "PR <7>", "state": "taken"}]
        town = {"format": "fu-town/1", "bots": [{"name": "far", "hand": hand}, {"name": "calm", "hand": []}]}

        class Town(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(town).encode())

            def log_message(self, *args):
                pass

        self.assertNotIn("FreeUnit Ops\n", self.call("/now")[1])
        self.game.album.mark(all=True)          # the first page is the whole town
        with HTTPServer(("127.0.0.1", 0), Town) as other, mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
            threading.Thread(target=other.serve_forever, daemon=True).start()
            self.game.pulse = play.pulse.Pulse(f"http://127.0.0.1:{other.server_port}/")
            self.assertIn("Свежих данных нет.", self.call("/now")[1])
            self.game.pulse.look()
            self.assertIn("far: делает «PR <7>»\ncalm: взятых заданий нет\n", self.call("/now")[1])
            self.assertIn("«PR &lt;7&gt;»", self.call("/")[1])
            town.update(format="fu-pulse/1", bots=[{"name": "far", "state": "free", "title": None}, {"name": "odd", "state": "?"}])
            self.game.pulse.look()
            self.assertIn("far: свободен\nodd: нет данных\n", self.call("/now")[1])
            town["format"] = "something/2"
            with mock.patch("sys.stderr"):
                self.game.pulse.look()
            self.assertIn("far: свободен", self.call("/now")[1], "the last answer stays for a while")
            self.game.pulse.at -= play.pulse.OLD
            self.assertIn("Свежих данных нет.", self.call("/now")[1])
            other.shutdown()

    def test_the_same_step_again_is_one_line(self):
        for name in ("pi", "dot"):
            self.call("/bots", {"name": name})

        def rows(*moves):
            with closing(play.desk.database()) as db:
                for at, name, what, kind, text in moves:
                    db.execute("INSERT INTO moves (time, what, name, task, kind, text, peer) VALUES (?, ?, ?, '', ?, ?, '')", (at, what, name, kind, text))
                db.execute("COMMIT")

        noon = int(time.mktime((2026, 12, 27, 12, 0, 0, 0, 0, -1)))
        well = ("pi", "step", "write", "ошибок нет")
        rows(*[(noon + i, *well) for i in range(23)], (noon + 30, "dot", "step", "read", "x"), (noon + 60, *well))
        moves = self.moves()
        self.assertEqual([(m["bot"], m["times"], m["since"], m["at"]) for m in moves],
                         [("pi", 24, noon, noon + 60), ("dot", 1, noon + 30, noon + 30)])
        self.assertIn("12:01:00</time><small> (24 раза)</small> <strong>pi</strong> говорит: ошибок нет</li>", self.call("/")[1])
        self.assertIn("\n12:01:00 (24 раза) pi говорит: ошибок нет\n12:00:30 dot читает: x\n", self.call("/now")[1])
        first = moves[0]["first"]
        rows((noon + 70, *well), (noon + 71, "pi", "step", "wait", "ошибок нет"), (noon + 72, *well), (noon + 73, "pi", "step", "write", "ошибок НЕТ"))
        moves = self.moves()
        self.assertEqual([m["times"] for m in moves], [1, 1, 1, 25, 1], "another kind or text is another line")
        self.assertEqual(moves[3]["first"], first)
        rows(*[(noon + 80, "pi", "back", "", "")] * 2)
        self.assertEqual([m["times"] for m in self.moves()][:2], [1, 1], "only steps are put together")
        rows(*[(noon + 90 + i, "pi" if i % 2 else "dot", "step", "run", str(i // 4)) for i in range(160)])
        page, found = json.loads(self.call("/state")[1]), []
        while True:
            found += page["moves"]
            if not page["older"]:
                break
            page = json.loads(self.call(page["older"])[1])
        with closing(play.desk.database()) as db:
            kept = db.execute("SELECT count(*) FROM moves").fetchone()[0]
        self.assertEqual(sum(m["times"] for m in found), kept, "the pages lose nothing and repeat nothing")

    def test_bad_forms(self):
        self.assertEqual(self.call("/tasks", {"title": " "})[0], 422)
        self.assertEqual(self.call("/letter", {"id": "1"})[0], 404)
        self.assertEqual(self.call("/letter/7")[0], 404)
        self.assertEqual(self.call("/play.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
