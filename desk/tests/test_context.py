"""The context of a job, written for the resident who gets it.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, job  # noqa: E402
import desk  # noqa: E402

PR = {**job("c1"), "about": "pr/1271", "commit": "ad8ff78d", "files": ["src/nxt_unit.c:100-180"],
      "patch": "+the changed line", "answer": "findings with quotes"}


class Context(Desk):
    LISTS = {name: [PR, {**job("c2"), "needs": ["build"]}, job("c3")] for name in ("muse", "meta", "dot", "plain")}

    def lists(self, lists):
        with open(self.jobs + ".new", "w") as f:
            json.dump({"rules": "The rules.", "bots": lists, "profiles": {
                "muse": {"reads": "links"}, "meta": {"reads": "text", "limit": 1000}, "dot": {"can": ["build"]}}}, f)
        os.replace(self.jobs + ".new", self.jobs)

    def text(self, name, wanted="c1"):
        status, _, body = self.call(desk.JOB + f"{name}/{wanted}", self.resident(name))
        return body if status == 200 else ""

    def test_a_reader_of_the_repository_gets_paths(self):
        text = self.text("dot")
        self.assertIn("File: src/nxt_unit.c, lines 100-180", text)
        self.assertIn("https://github.com/freeunitorg/freeunit/pull/1271.diff", text)
        self.assertNotIn("+the changed line", text)

    def test_a_reader_of_links_gets_addresses_at_the_commit(self):
        self.assertIn("https://raw.githubusercontent.com/freeunitorg/freeunit/ad8ff78d/src/nxt_unit.c", self.text("muse"))

    def test_a_reader_of_text_gets_the_patch(self):
        text = self.text("meta")
        self.assertIn("+the changed line", text)
        self.assertNotIn("https://github.com", text)

    def test_what_a_resident_cannot_run_is_not_offered(self):
        self.assertEqual(self.open_jobs("muse"), ["c1", "c3"])
        self.assertEqual(self.open_jobs("dot"), ["c1", "c2", "c3"])
        self.assertEqual(self.open_jobs("plain"), ["c1", "c2", "c3"])       # no profile: all of them
        self.assertIn("not offered: c2, needs build", self.owner(desk.main, "jobs"))

    def test_a_text_over_the_limit_or_without_a_patch_is_not_offered(self):
        for changed, why in (({"patch": "x" * 2000}, "its limit is 1000"), ({"patch": ""}, "no patch for a reader of text")):
            self.lists({"meta": [{**PR, **changed}]})
            desk.job_file.kept = (None, None)
            self.assertEqual(self.open_jobs("meta"), [])
            self.assertIn(why, self.owner(desk.main, "jobs"))

    def test_a_job_without_these_fields_is_as_before(self):
        self.assertEqual(desk.served(job("c3"), "meta"), (job("c3"), ""))


if __name__ == "__main__":
    unittest.main()
