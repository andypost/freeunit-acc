"""The journal of the desk (fu-moves/1), the steps of the agents and "town-desk debug".

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk  # noqa: E402
import desk  # noqa: E402
import step  # noqa: E402


class Moves(Desk):
    def setUp(self):
        super().setUp()
        self.muse = self.resident("muse")

    def step(self, **form):
        return self.call(desk.HOME + "/step", self.muse, form)[0]

    def debug(self):
        return json.loads(self.owner(desk.main, "debug"))

    def whats(self):
        return [m["what"] for m in self.debug()["moves"]]

    def agent(self, name):
        return next(a for a in self.debug()["agents"] if a["name"] == name)

    def test_a_step_is_seen_by_the_owner(self):
        self.assertEqual(self.step(kind="search", text="docs of  hooks", job="m2"), 204)
        now = self.agent("muse")["step"]
        self.assertEqual((now["kind"], now["text"], now["id"]), ("search", "docs of hooks", "m2"))
        self.assertIsNone(self.agent("dot")["step"])

    def test_the_text_of_a_step_is_not_public(self):
        self.step(kind="read", text="only-for-the-owner")
        for path in (desk.TOWN, desk.PUBLIC, desk.JOB + "muse"):
            self.assertNotIn("only-for-the-owner", self.call(path, query="format=json")[2], path)

    def test_a_step_needs_a_resident(self):
        self.assertEqual(self.call(desk.HOME + "/step", "", {"kind": "read"})[0], 401)
        self.assertEqual(self.whats(), [])

    def test_bad_steps_are_refused(self):
        for form in ({"kind": "sleep"}, {"kind": "read", "job": "d1"}, {"kind": "read", "text": "x" * 161},
                     {"kind": "read", "text": "sk-" + "a" * 20}, {"kind": "read", "text": "a\u202eb"}):
            self.assertEqual(self.step(**form), 422, form)
        self.assertEqual(self.whats(), [])

    def test_the_same_step_counts_once(self):
        for _ in range(3):
            self.step(kind="run", text="tests")
        self.step(kind="write", text="tests")
        self.assertEqual(self.whats(), ["step", "step"])

    def test_the_day_has_a_limit(self):
        self.addCleanup(setattr, desk, "STEPS_DAY", desk.STEPS_DAY)
        desk.STEPS_DAY = 2
        self.assertEqual([self.step(kind="run", text=str(n)) for n in range(3)], [204, 204, 422])

    def test_old_rows_leave_and_numbers_grow(self):
        self.addCleanup(setattr, desk, "MOVES_KEPT", desk.MOVES_KEPT)
        desk.MOVES_KEPT = 2
        for n in range(4):
            self.step(kind="run", text=str(n))
        self.assertEqual([m["n"] for m in self.debug()["moves"]], [3, 4])

    def test_the_way_of_a_job(self):
        take = lambda **more: self.call(desk.HOME + "/take", self.muse, {"job": "m1", **more})
        take()
        take(back="1")
        take(back="1")                  # nothing to put back: no line
        take()
        self.assertEqual(self.agent("muse")["jobs"][0]["state"], "taken")
        letter = self.send(self.muse, "m1", report="secret-report")
        self.settle("ask", letter)
        self.call(desk.HOME + "/letter", self.muse, {"letter": str(letter), "report": "An answer."})
        self.settle("refuse", letter)
        self.assertEqual(self.whats(), ["take", "back", "take", "send", "ask", "add", "refuse"])
        self.assertNotIn("secret-report", json.dumps(self.debug()))

    def test_a_note_has_no_text(self):
        self.resident("dot")
        self.assertEqual(self.call(desk.HOME + "/note", self.muse, {"to": "dot", "report": "secret-note"})[0], 303)
        move, = self.debug()["moves"]
        self.assertEqual((move["what"], move["bot"], move["to"]), ("note", "muse", "dot"))
        self.assertNotIn("secret-note", json.dumps(self.debug()))


class Queues(Desk):
    def queues(self):
        return json.loads(self.owner(desk.main, "debug"))["queues"]

    def test_an_empty_desk(self):
        q = self.queues()
        self.assertEqual((q["check"], q["held"]["jobs"], q["work"]["median"], q["checked"]["of"]), ([], 0, None, 0))

    def test_what_waits_and_what_was_read(self):
        muse = self.resident("muse")
        self.call(desk.HOME + "/take", muse, {"job": "m1"})
        first, second = self.send(muse, "m1"), self.send(muse, "m2", report="Another.")
        self.assertEqual([(c["name"], c["jobs"]) for c in self.queues()["check"]], [("muse", 2)])
        self.settle("refuse", first)
        self.settle("accept", second)
        q = self.queues()
        self.assertEqual(q["check"], [])
        self.assertEqual(q["share"], [{"name": "muse", "accepted": 1, "read": 2}])
        self.assertEqual((q["work"]["of"], q["checked"]["of"]), (1, 1))

    def test_a_return_is_counted(self):
        muse = self.resident("muse")
        for back in ("", "1"):
            self.call(desk.HOME + "/take", muse, {"job": "m1", "back": back})
        self.assertEqual(self.queues()["back"], {"none": 1})


class Hook(unittest.TestCase):
    def test_only_the_name_of_the_tool(self):
        event = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "secret"}}
        self.assertEqual(step.of_hook(event), ("run", "Bash"))
        self.assertEqual(step.of_hook({"hook_event_name": "Stop"}), ("done", ""))
        self.assertEqual(step.of_hook({"tool_name": "mcp__x__y"}), ("run", "mcp__x__y"))
        self.assertIsNone(step.of_hook({}))

    def test_the_cookie_is_the_one_of_the_desk(self):
        with open(step.__file__, encoding="utf-8") as f:
            self.assertIn(f"{desk.COOKIE}={{code}}", f.read())


if __name__ == "__main__":
    unittest.main()
