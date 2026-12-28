"""A letter can say which model did the work and what it cost.

  python3 -I -m unittest discover -s desk/tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import desk  # noqa: E402


class Model(unittest.TestCase):
    def test_the_form_or_the_report_says_it(self):
        of = desk.model_of
        self.assertEqual(of({"model": "deepseek/deepseek-v4.1-flash", "cost": "0.0000698"}, ""), ("deepseek/deepseek-v4.1-flash", 70, None, None))
        self.assertEqual(of({}, "text\nmodel=sonnet 5"), ("sonnet 5", None, None, None))
        self.assertEqual(of({"cost": "0", "work": "12", "way": " pi 1.12.0,  effort high "}, "x"), (None, 0, 12, "pi 1.12.0, effort high"))
        self.assertEqual(of({}, "I am a person"), (None,) * 4)

    def test_what_is_refused(self):
        for form in ({"cost": "-1"}, {"cost": "1e3"}, {"cost": "1001"}, {"cost": "nan"}, {"model": "<b>"}, {"model": "x" * 61}, {"work": "-1"}, {"work": "1.5"}, {"way": "x" * 121},
                     {"model": "sk-" + "a" * 20}):
            with self.assertRaises(desk.Refused, msg=form):
                desk.model_of(form, "")


if __name__ == "__main__":
    unittest.main()
