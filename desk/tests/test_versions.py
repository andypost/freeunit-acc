"""The release and the commit that a letter is about.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sys
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, job  # noqa: E402
import desk  # noqa: E402


class Versions(Desk):
    LISTS = {"muse": [{**job("m1"), "release": "1.37.4", "commit": "d941353f"}, job("m2")]}

    def setUp(self):
        super().setUp()
        self.muse = self.resident("muse")

    def write(self, task, **form):
        return self.call(desk.HOME + "/letter", self.muse,
                         {"kind": "finding", "job": task, "title": "Checked " + task, "report": "Nothing found.", **form})[0]

    def versions(self):
        with closing(desk.database()) as db:
            found = [(r["release"], r["rev"]) for r in db.execute("SELECT * FROM letters ORDER BY id")]
            db.execute("COMMIT")
        return found

    def test_from_the_task_unless_the_letter_says_it(self):
        self.write("m1")
        self.write("m2")
        self.assertEqual(self.versions(), [("1.37.4", "d941353f"), ("", "")])

    def test_the_letter_goes_before_the_task(self):
        self.write("m1", commit="4C685D30")
        self.assertEqual(self.versions(), [("1.37.4", "4c685d30")])

    def test_bad_values_are_refused_and_no_letter_is_kept(self):
        for form in ({"release": "next"}, {"commit": "main"}, {"commit": "abc"}):
            self.write("m2", **form)
        self.assertEqual(self.versions(), [])

    def test_an_addition_replaces_only_what_it_names(self):
        self.write("m1")
        self.call(desk.HOME + "/letter", self.muse, {"letter": "1", "report": "Again on the new head.", "commit": "eb080e93"})
        self.assertEqual(self.versions(), [("1.37.4", "eb080e93")])

    def test_the_owner_tags_an_old_letter(self):
        self.write("m2")
        self.owner(desk.main, "tag", "1", "1.37.4", "b05852a9")
        self.assertEqual(self.versions(), [("1.37.4", "b05852a9")])
        self.assertIn("release 1.37.4, commit b05852a9", self.owner(desk.main, "list"))
        self.owner(desk.main, "tag", "1", "-")
        self.assertEqual(self.versions(), [("", "")])
        for args in (("9", "1.37.4"), ("1", "soon")):
            with self.assertRaises(SystemExit):
                self.owner(desk.main, "tag", *args)

    def test_both_lists_of_letters_carry_them(self):
        self.write("m1")
        self.settle("accept", 1)
        self.owner(desk.main, "show", "1")
        public = json.loads(desk.public_letters())["letters"][0]
        with closing(desk.database()) as db:
            own = json.loads(desk.own_letters(db, "muse"))["letters"][0]
            db.execute("COMMIT")
        for letter in (public, own):
            self.assertEqual((letter["release"], letter["commit"]), ("1.37.4", "d941353f"))


if __name__ == "__main__":
    unittest.main()
