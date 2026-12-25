"""Tests of public/log-groups.py: what is counted, and what is cut out."""

import datetime as dt
import gzip
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "public", "log-groups.py")
spec = importlib.util.spec_from_file_location("log_groups", SCRIPT)
lg = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(lg)

NOW = dt.datetime(2026, 12, 25, 3, 30, tzinfo=lg.UTC)


class LogGroupsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        os.environ["TZ"] = "UTC"
        time.tzset()

    def log(self, *lines, name="unit.log"):
        path = os.path.join(self.dir, name)
        with (gzip.open if name.endswith(".gz") else open)(path, "wt", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return path

    def groups(self, *files):
        data, texts = lg.report(files, NOW)
        return data, {g["text"]: g for g in data["rows"]}, dict(texts)

    def test_equal_messages_meet_and_different_codes_do_not(self):
        _, groups, _ = self.groups(self.log(
            "2026/12/25 01:00:00 [alert] 1#1 process 41 exited on signal 11",
            "2026/12/25 03:00:00.123 [alert] 1#7 *9 process 42 exited on signal 11",
            "2026/12/25 03:00:01 [alert] 1#1 process 43 exited on signal 9",
            '2026/12/25 03:00:02 [error] 1#1 open("/srv/7/a") failed (13: Permission denied)'))
        g = groups["process <n> exited on signal 11"]
        self.assertEqual((g["count"], g["by_hour"][-3:]), (2, [1, 0, 1]))
        self.assertEqual((g["first"], g["last"]), ("2026-12-25T01:00:00Z", "2026-12-25T03:00:00Z"))
        self.assertIn("process <n> exited on signal 9", groups)
        self.assertIn('open("/srv/<n>/a") failed (13: Permission denied)', groups)

    def test_new_and_grown(self):
        day = "2026/12/23 04:00:01 [info] 1#1 start"
        old = ["2026/12/23 12:00:00 [warn] 1#1 slow", "2026/12/23 12:00:00 [warn] 1#1 same"]
        new = ["2026/12/24 12:00:00 [warn] 1#1 slow"] * 6 + [
            "2026/12/24 12:00:00 [warn] 1#1 same", "2026/12/24 12:00:00 [notice] 1#1 fresh"]
        data, groups, _ = self.groups(self.log(*new), self.log(day, *old, name="unit.log.1.gz"))
        self.assertTrue(data["compared"])
        self.assertEqual([(g["text"], g["news"]) for g in data["rows"]],
                         [("slow", "grew"), ("fresh", "new"), ("same", None)])
        self.assertEqual(groups["slow"]["before"], 1)

        data, groups, _ = self.groups(self.log(*new))
        self.assertFalse(data["compared"])
        self.assertIsNone(groups["fresh"]["news"])

    def test_private_parts_are_cut(self):
        secrets = ("192.0.2.7", "2001:db8::1", "2001:db8:0:0:0:0:0:9", "ann@example.org", "hunter2", "s3cr3t",
                   "eyJhbGciOiJIUzI1NiJ9abc", "q=private", "user:pw", "Zm9vYmFy")
        data, _, texts = self.groups(self.log(
            "2026/12/25 03:00:00 [error] 1#1 connect to 192.0.2.7:80 and [2001:db8::1]:443 and 2001:db8:0:0:0:0:0:9 failed",
            "2026/12/25 03:00:00 [error] 1#1 mail to ann@example.org at 10:20:30",
            '2026/12/25 03:00:00 [error] 1#1 {"password": "hunter2", "db_token":"s3cr3t"} DB_PASSWORD=hunter2',
            "2026/12/25 03:00:00 [error] 1#1 Authorization: Bearer s3cr3t",
            "2026/12/25 03:00:00 [error] 1#1 proxy-authorization: Basic Zm9vYmFy",
            "2026/12/25 03:00:00 [error] 1#1 GET /find?q=private and eyJhbGciOiJIUzI1NiJ9abc",
            "2026/12/25 03:00:00 [error] 1#1 mysql://user:pw@db/x \x1b[31mred"))
        text = json.dumps(data) + "".join(texts.values())
        for secret in secrets:
            self.assertNotIn(secret, text)
        self.assertNotIn("\x1b", texts["03.txt"])
        self.assertIn("at 10:20:30", texts["03.txt"])
        self.assertIn("GET /find?<cut>", texts["03.txt"])

    def test_a_trace_stays_with_its_message(self):
        data, groups, texts = self.groups(self.log(
            "2026/12/25 03:00:00 [error] 1#1 app failed", "Traceback (most recent call last):",
            '  File "a.py", line 7, in f', "    x()", "ValueError: 12 is too much"))
        self.assertEqual(set(groups), {"app failed", "Traceback (most recent call last):", "ValueError: <n> is too much"})
        self.assertIn('line 7, in f\n    x()', groups["Traceback (most recent call last):"]["samples"][0])
        self.assertIn("messages: 3\n", texts["03.txt"])

    def test_one_file_for_each_hour(self):
        many = [f"2026/12/25 02:00:00 [info] 1#1 step {i}" for i in range(600)]
        data, _, texts = self.groups(self.log("2026/12/24 03:59:59 [info] 1#1 too old", *many))
        self.assertEqual((data["messages"], data["from"]), (600, "2026-12-24T04:00:00Z"))
        self.assertEqual(sorted(texts), [f"{h:02}.txt" for h in range(24)])
        self.assertIn("... 100 messages left out ...", texts["02.txt"])
        self.assertTrue(texts["02.txt"].endswith("step 599\n"))
        self.assertTrue(texts["04.txt"].startswith("# 2026-12-24T04:00:00Z to 2026-12-24T05:00:00Z, messages: 0"))

    def test_command_writes_the_files(self):
        log = self.log("2026/12/25 03:00:00 [alert] 1#1 boom")
        out = os.path.join(self.dir, "out")
        os.mkdir(out)
        subprocess.run([sys.executable, "-I", SCRIPT, "--write", out, "--now", "2026-12-25T03:30:00Z", log], check=True)
        with open(os.path.join(out, "messages.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["rows"][0]["text"], "boom")
        self.assertEqual((len(os.listdir(os.path.join(out, "log"))), os.listdir(out).count("messages.json.new")), (24, 0))


if __name__ == "__main__":
    unittest.main()
