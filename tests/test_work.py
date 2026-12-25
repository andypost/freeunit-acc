"""Tests of public/work.py."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "public", "work.py")
AT = "2026-12-25T04:00:00Z"
HEAD = f"#generated_at {AT}\n#total 9\n#done 7\n#project https://claude.ai/code/project/p?thread=\n"
THREADS = HEAD + (f"a\tworking\treview\t2026-12-25T03:00:00Z\tSecret bug\n"
                  f"b\twaiting\tother\t{AT}\tBuy a server\tSay yes or no\n")


def limit(used):
    return json.dumps({"agent": "x", "what": "week", "used": used, "total": 100, "unit": "%",
                       "reset": None, "seen": AT, "by": "screen", "note": "private note"}) + "\n"


class WorkTest(unittest.TestCase):
    def run_tool(self, threads, limits=""):
        with tempfile.TemporaryDirectory() as d:
            names = [os.path.join(d, n) for n in ("t", "l", "work.json", "neutral.json")]
            for name, text in zip(names, (threads, limits)):
                with open(name, "w", encoding="utf-8") as f:
                    f.write(text)
            done = subprocess.run([sys.executable, "-I", TOOL, "--write", names[2], "--neutral", names[3],
                                   names[0], names[1]], capture_output=True, text=True)
            made = []
            for name in names[2:]:
                if os.path.exists(name):
                    with open(name, encoding="utf-8") as f:
                        made.append(json.load(f))
            return done, made

    def test_newest_first_and_last_measurement(self):
        done, (work, _) = self.run_tool(THREADS, limit(10) + limit(75))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([t["title"] for t in work["threads"]], ["Buy a server", "Secret bug"])
        self.assertEqual(work["threads"][0]["url"], "https://claude.ai/code/project/p?thread=b")
        self.assertEqual([r["used"] for r in work["limits"]], [75])
        self.assertNotIn("private note", json.dumps(work))

    def test_the_neutral_file_has_no_text_of_a_thread(self):
        _, (_, neutral) = self.run_tool(THREADS, limit(75))
        self.assertEqual(neutral, {"version": 1, "generated_at": AT, "working": 1, "waiting": True,
                                   "kinds": {"review": 1}})

    def test_bad_input_writes_nothing(self):
        for threads in (THREADS.replace("working", "busy"), THREADS.replace("\tSay yes or no", ""),
                        THREADS.replace("Say yes", "the key is " + "a1" * 32)):
            done, made = self.run_tool(threads)
            self.assertNotEqual(done.returncode, 0)
            self.assertEqual(made, [])


if __name__ == "__main__":
    unittest.main()
