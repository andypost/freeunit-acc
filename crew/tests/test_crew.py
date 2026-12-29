"""A crew on a real desk (play.py), with models that answer from a record.

  python3 -I -m unittest discover -s crew/tests
"""

import contextlib
import io
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import crew  # noqa: E402
import play  # noqa: E402

PLAN = {"parts": [{"title": "Первая", "do": "Прочитай a.md.", "files": ["a.md"]}, {"title": "Вторая", "do": "Прочитай b.md.", "files": ["b.md"]}]}


class Api(BaseHTTPRequestHandler):
    """The models: free, cheap and dear.  "answer" of the test decides what they say."""

    def do_GET(self):
        price = {"free": "0", "free2": "0", "cheap": "0.000001", "dear": "0.01"}
        self.say(200, {"data": [{"id": m, "pricing": {"prompt": p, "completion": p}} for m, p in price.items()]})

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = asked["messages"][0]["content"]
        step = "plan" if "Раздели задание" in prompt else "whole" if "Помощники сдали" in prompt else "part" if "Ты помощник" in prompt else "alone"
        with self.server.lock:
            self.server.seen.append((step, asked["model"], prompt))
            self.server.bodies.append(asked)
        self.say(*self.server.answer(step, asked["model"], prompt))

    def say(self, status, value, **headers):
        body = json.dumps(value).encode()
        self.send_response(status)
        for name, v in headers.items():
            self.send_header(name.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def said(text, cost=0, finish="stop"):
    return 200, {"choices": [{"message": {"content": text}, "finish_reason": finish}], "usage": {"prompt_tokens": 5, "completion_tokens": 7, "cost": cost}}


def usual(step, model, prompt):
    if step == "plan":
        return said("Вот план:\n```json\n" + json.dumps(PLAN, ensure_ascii=False) + "\n```")
    if step == "part":
        return said("Итог части.\nТайна файла: " + ("красный" if "красный" in prompt else "синий"))
    return said("Общий итог.\nВсё собрано.")


class Crew(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        play.desk.job_file.kept = (None, None)
        self.town, self.game = play.serve(self.folder, 0)
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), Api)
        self.api.seen, self.api.bodies, self.api.answer, self.api.lock = [], [], usual, threading.Lock()
        for server in (self.town, self.api):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        for name in ("muse", "bob", "eva"):
            self.game.new_bot(name)
        self.game.new_task("Общее дело", "Сделай из двух файлов один отчёт.")
        self.job = next(i for i in play.desk.pool() if i.startswith("own-"))
        self.files = []
        for name, text in (("a.md", "# A\nкрасный"), ("b.md", "# B\nсиний")):
            self.files.append(os.path.join(self.folder, name))
            with open(self.files[-1], "w", encoding="utf-8") as f:
                f.write(text)
        for name in ("WAIT_FIRST", "WAIT_MAX"):
            patch = mock.patch.object(crew, name, 0.05)
            patch.start()
            self.addCleanup(patch.stop)

    def run_crew(self, *more, head="free", hands=("bob=free", "eva=free")):
        """What it said when it failed, or "" ."""
        args = [self.job, "--head", f"muse={head}", "--api", f"http://127.0.0.1:{self.api.server_port}", "--folder", self.folder,
                "--url", f"http://127.0.0.1:{self.game.port}/control/bot/desk", *more]
        for hand in hands:
            args += ["--hand", hand]
        for path in self.files:
            args += ["--material", path]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                crew.main(args)
            except SystemExit as why:
                return str(why.code)
        return ""

    def rows(self, sql):
        with closing(play.desk.database()) as db:
            found = [dict(r) for r in db.execute(sql)]
            db.execute("COMMIT")
        return found

    def record(self):
        folder = os.path.join(self.folder, "crew")
        [name] = [n for n in os.listdir(folder) if n != "spent.json"]
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)

    def spent(self):
        try:
            with open(os.path.join(self.folder, "crew", "spent.json"), encoding="utf-8") as f:
                return sum(json.loads(f.read() or "{}").values())
        except FileNotFoundError:
            return 0

    def test_two_helpers_do_the_parts_and_the_head_sends_one_report(self):
        self.assertEqual(self.run_crew(), "")
        [letter] = self.rows("SELECT * FROM letters")
        self.assertEqual((letter["name"], letter["task"], letter["text"]), ("muse", self.job, "Общий итог."))
        self.assertIn("- Первая: bob\n- Вторая: eva\nЗапросов к моделям: 4", letter["report"])
        self.assertEqual({r["state"] for r in self.rows("SELECT * FROM requests")}, {"done"})
        self.assertEqual(sorted(r["what"] for r in self.rows("SELECT * FROM moves") if r["peer"]), ["agree", "agree", "help", "help", "request", "request"])
        record = self.record()
        self.assertEqual((record["state"], record["calls"], record["cost"]), ("done", 4, 0))
        self.assertEqual([p["text"].split()[-1] for p in record["parts"]], ["красный", "синий"], "the whole parts stay for the owner")
        self.assertEqual([(e["what"], e["why"]) for e in record["events"] if e["who"] == "muse"], [("start", "task"), ("stop", "done")])

    def test_a_helper_reads_only_its_request_and_its_files(self):
        self.run_crew()
        first, second = sorted((p for s, _, p in self.api.seen if s == "part"), key=lambda p: "синий" in p)
        self.assertIn("красный", first)
        self.assertNotIn("синий", first)
        self.assertNotIn("красный", second)
        for note in self.rows("SELECT text FROM notes JOIN requests ON note = notes.id"):
            self.assertTrue(note["text"] in first or note["text"] in second, "the desk keeps the very words")
        [plan] = [p for s, _, p in self.api.seen if s == "plan"]
        self.assertIn("a.md", plan)
        self.assertNotIn("красный", plan, "the head sees the headings")

    def test_one_resident_alone(self):
        self.assertEqual(self.run_crew(hands=()), "")
        self.assertEqual([s for s, _, _ in self.api.seen], ["alone"])
        self.assertIn("Работал один юнит muse", self.rows("SELECT report FROM letters")[0]["report"])

    def test_a_bad_plan_is_asked_for_again_and_the_head_hears_why(self):
        bad = iter(["Не знаю.", json.dumps({"parts": PLAN["parts"][:1]}), None])

        def answer(step, model, prompt):
            return said(text) if step == "plan" and (text := next(bad)) else usual(step, model, prompt)
        self.api.answer = answer
        self.assertEqual(self.run_crew(), "")
        plans = [p for s, _, p in self.api.seen if s == "plan"]
        self.assertEqual(len(plans), 3)
        self.assertIn("частей 1, а нужно от 2 до 2", plans[2])

    def test_a_head_that_cannot_split_gives_the_task_back(self):
        self.api.answer = lambda step, model, prompt: said("Не знаю.")
        self.assertIn("не смог разделить", self.run_crew())
        [take] = self.rows("SELECT * FROM takes")
        self.assertEqual((take["how"], take["why"]), ("back", "other"))
        self.assertEqual(self.rows("SELECT * FROM requests"), [])
        self.assertEqual(self.record()["state"], "failed")

    def test_plans_that_do_not_fit(self):
        def why(parts, most=3):
            with self.assertRaises(ValueError) as caught:
                crew.read_plan(json.dumps({"parts": parts}), {"a.md": "", "b.md": ""}, most)
            return str(caught.exception)
        a, b = PLAN["parts"]
        self.assertIn("частей 4", why([a, b, a, b]))
        self.assertIn("нет", why([a, {**b, "files": ["/etc/passwd"]}]))
        self.assertIn("b.md не достался", why([a, a]))
        self.assertIn("длинная", why([a, {**b, "do": "x" * 500}]))
        self.assertIn("JSON", why([a, "b"]))
        self.assertIn("JSON", why([a, {**b, "files": [["b.md"]]}]))

    def test_a_busy_model_is_waited_for_and_costs_no_call(self):
        busy = iter([429, 503, 429])

        def answer(step, model, prompt):
            if status := next(busy, 0):
                return status, {"error": {"code": status}}
            return usual(step, model, prompt)
        self.api.answer = answer
        self.assertEqual(self.run_crew("--calls", "4"), "")
        self.assertEqual(sum(c["busy"] for c in self.record()["log"]), 3)

    def test_a_service_that_sends_only_spaces_is_left(self):
        """OpenRouter keeps a slow answer open with white space, so a time limit of the socket never comes."""
        gone = threading.Event()
        self.addCleanup(gone.set)

        class Spaces:
            def read1(self, size):
                gone.wait(0.01)
                return b" "
        purse = crew.Purse(os.path.join(self.folder, "p.json"), 0, 9, 1)
        with mock.patch.object(crew, "ANSWER_TIME", 0.2), self.assertRaises(OSError):
            crew.Models("http://127.0.0.1:1", "", purse, 9, {}).read(Spaces())

    def test_the_next_model_works_while_the_first_is_busy(self):
        self.api.answer = lambda step, model, prompt: (429, {}) if model == "free" else usual(step, model, prompt)
        self.assertEqual(self.run_crew(head="free,free2", hands=("bob=free2", "eva=free,free2")), "")
        self.assertEqual({p["model"] for p in self.record()["parts"]}, {"free2"})

    def test_the_time_ends_while_all_models_are_busy(self):
        self.api.answer = lambda step, model, prompt: (429, {})
        self.assertIn("модели заняты", self.run_crew("--minutes", "0.01"))
        [take] = self.rows("SELECT * FROM takes")
        self.assertEqual(take["why"], "limit")
        self.assertIn("Бригада остановилась", take["note"])

    def test_a_part_that_one_helper_cannot_do_goes_to_the_other(self):
        self.api.answer = lambda step, model, prompt: said("") if step == "part" and model == "free2" else usual(step, model, prompt)
        self.assertEqual(self.run_crew(hands=("bob=free2", "eva=free")), "")
        self.assertEqual([p["who"] for p in self.record()["parts"]], ["eva", "eva"])
        self.assertEqual(sorted(r["state"] for r in self.rows("SELECT * FROM requests")), ["declined", "done", "done"])

    def test_a_missing_part_is_named_in_the_report(self):
        self.api.answer = lambda step, model, prompt: said("") if step == "part" and "красный" in prompt else usual(step, model, prompt)
        self.assertEqual(self.run_crew(), "")
        self.assertIn("- Первая: eva, НЕ СДЕЛАНА", self.rows("SELECT report FROM letters")[0]["report"])
        [whole] = [p for s, _, p in self.api.seen if s == "whole"]
        self.assertIn("НЕ СДЕЛАНА", whole)

    def test_a_cut_answer_is_not_a_report(self):
        self.api.answer = lambda step, model, prompt: said("Начало", finish="length")
        self.assertIn("обрезанный", self.run_crew(hands=()))

    def test_what_is_in_the_request(self):
        """Every option that is for the service must be in the bytes that it gets."""
        url = f"http://127.0.0.1:{self.api.server_port}"
        self.assertEqual(self.run_crew("--effort", "low", "--tokens", "77", hands=()), "")
        [plain] = self.api.bodies
        self.assertEqual((plain["model"], plain["max_tokens"], plain["reasoning"]), ("free", 77, {"effort": "low"}))
        self.assertNotIn("provider", plain, "a field of OpenRouter only")
        self.game.settle(1, False)
        self.api.bodies.clear()
        with mock.patch.object(crew, "API", url):
            self.assertEqual(self.run_crew("--cents", "9", head="cheap", hands=()), "")
            self.game.settle(2, False)
            self.assertEqual(self.run_crew("--may-learn", hands=()), "")
        paid, open_ = self.api.bodies
        self.assertNotIn("reasoning", paid, "without --effort the model decides")
        self.assertEqual(paid["provider"], {"max_price": {"prompt": 1, "completion": 1}, "data_collection": "deny"})
        self.assertEqual(open_["provider"], {"max_price": {"prompt": 0, "completion": 0}})

    def test_a_paid_model_needs_leave(self):
        self.assertIn("costs money", self.run_crew(head="cheap"))
        self.assertEqual(self.api.seen, [])
        self.assertIn("no price", self.run_crew(head="unknown"))

    def test_the_purse_stops_before_the_call_that_could_cost_too_much(self):
        self.assertIn("предел 1 центов", self.run_crew("--cents", "1", head="dear"))
        self.assertEqual((self.api.seen, self.spent()), ([], 0))

    def test_the_price_is_counted_and_two_runs_share_a_day(self):
        self.api.answer = lambda step, model, prompt: said(usual(step, model, prompt)[1]["choices"][0]["message"]["content"], cost=0.004)
        self.assertEqual(self.run_crew("--cents", "3", head="cheap"), "")
        self.assertEqual((self.record()["cost"], self.spent()), (8000, 8000), "the head: a plan and the whole")
        with open(os.path.join(self.folder, "crew", "spent.json"), encoding="utf-8") as f:
            day, = json.load(f)
        with open(os.path.join(self.folder, "crew", "spent.json"), "w", encoding="utf-8") as f:
            json.dump({day: 29_000}, f)
        self.game.settle(1, False)
        self.assertIn("предел 3 центов", self.run_crew("--cents", "3", head="cheap"))

    def test_an_answer_without_a_price_costs_the_most(self):
        purse = crew.Purse(os.path.join(self.folder, "p.json"), 50, 9, 1)
        purse.settle(purse.reserve(700), 700, None)
        purse.settle(purse.reserve(700), 700, 100)
        self.assertEqual(purse.spent, 800)

    def test_no_more_calls_than_allowed(self):
        self.assertIn("это предел", self.run_crew("--calls", "2"))
        self.assertEqual(len(self.api.seen), 2)
        self.assertEqual(self.rows("SELECT * FROM letters"), [])

    def test_stopped_by_the_owner(self):
        """Ctrl+C while the helpers wait for a model: no open request and no held task stay behind."""
        silent = threading.Event()
        self.addCleanup(silent.set)

        def answer(step, model, prompt):
            if step == "part":
                threading.Timer(0.3, signal.raise_signal, (signal.SIGINT,)).start() if "красный" in prompt else None
                silent.wait(30)
            return usual(step, model, prompt)
        self.api.answer = answer
        start = time.monotonic()
        self.assertIn("остановлено", self.run_crew())
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual({r["state"] for r in self.rows("SELECT * FROM requests")}, {"declined"})
        self.assertEqual([t["how"] for t in self.rows("SELECT * FROM takes")], ["back"])

    def test_a_desk_without_requests(self):
        with mock.patch.object(crew.Desk, "asks", return_value=None):
            self.assertIn("не умеет просьбы", self.run_crew())
        self.assertEqual((self.api.seen, self.rows("SELECT * FROM takes")), ([], []))

    def test_who_may_be_in_a_crew(self):
        self.assertIn("no code", self.run_crew(hands=("bob=free", "stranger=free")))
        self.assertIn("different names", self.run_crew(hands=("bob=free", "bob=free")))
        self.assertIn("different names", self.run_crew(hands=("bob=free",)))
        self.assertEqual(self.api.seen, [])

    def test_a_key_in_a_file_goes_nowhere(self):
        with open(self.files[0], "a", encoding="utf-8") as f:
            f.write("ghp_" + "a" * 30)
        self.assertIn("key", self.run_crew())
        self.assertEqual(self.api.seen, [])

    def test_the_hint_of_a_busy_service(self):
        self.assertEqual(crew.seconds({"Retry-After": "7"}), 7)
        self.assertAlmostEqual(crew.seconds({"X-RateLimit-Reset": str((crew.time.time() + 60) * 1000)}), 60, delta=1)
        self.assertEqual(crew.seconds({"Retry-After": "Sun, 27 Dec 2026 10:00:00 GMT"}), 0)
        self.assertEqual(crew.seconds({}), 0)


if __name__ == "__main__":
    unittest.main()
