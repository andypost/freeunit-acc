"""Personal letters on the screen of the owner: a real server on a free port.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import play  # noqa: E402
import test_hall  # noqa: E402


class Letters(unittest.TestCase):
    setUp, call, state, moves, units, desk = (getattr(test_hall.Hall, n) for n in ("setUp", "call", "state", "moves", "units", "desk"))

    def test_the_owner_writes_reads_all_and_answers(self):
        self.assertIn("Писать пока некому", self.call("/post")[1])
        self.units(ada="", bob="")
        self.assertEqual(self.call("/post", {"to": "ada", "text": "Привет, <b>ада</b>"})[0], 303)
        self.assertEqual(json.loads(self.desk("ada", "post?format=json")[1])["letters"][0]["text"], "Привет, <b>ада</b>")
        self.assertEqual(self.desk("ada", "post", {"to": "@owner", "text": "Здравствуйте"})[0], 303)
        self.assertEqual(self.desk("ada", "post", {"to": "bob", "text": "Между нами"})[0], 303)
        self.assertIn("Новых для вас: 1.", self.call("/")[1])
        page = self.call("/post")[1]
        self.assertIn("Привет, &lt;b&gt;ада&lt;/b&gt;", page)
        self.assertIn("<strong>Вам, новое.</strong>", page)
        self.assertIn("от: ada, кому: bob, получатель ещё не прочитал<pre>Между нами", page)
        self.assertNotIn("Вам, новое", self.call("/post")[1])
        self.assertTrue(json.loads(self.desk("bob", "post?format=json")[1])["letters"][0]["new"], "the owner's look is not bob's")

    def test_no_text_of_a_letter_on_the_other_pages(self):
        self.units(ada="")
        self.call("/post", {"to": "ada", "text": "Слово-примета"})
        for path in ("/", "/state", "/now", "/events", "/news"):
            self.assertNotIn("Слово-примета", self.call(path)[1], path)
        self.assertNotIn("Слово-примета", json.dumps(play.desk.events.read()))

    def test_the_owner_stops_a_sender_and_all_letters(self):
        self.units(ada="")
        self.desk("ada", "post", {"to": "@owner", "text": "Раз"})
        self.assertEqual(self.call("/post", {"no": "ada"})[0], 303)
        self.assertEqual(self.desk("ada", "post", {"to": "@owner", "text": "Два"})[0], 303)
        self.assertIn("Новых для вас: 0.", self.call("/")[1])
        self.assertIn("Снова получать от ada", self.call("/post")[1])
        self.assertEqual(self.call("/post", {"stop": "1"})[0], 303)
        self.assertEqual(self.desk("ada", "post", {"to": "@owner", "text": "Три"})[0], 422)
        status, page = self.call("/post", {"to": "ada", "text": "Четыре"})
        self.assertEqual(status, 422)
        self.assertIn("Письмо не принято", page)

    def test_only_a_form_of_this_page_writes(self):
        self.units(ada="")
        self.assertEqual(self.call("/post", {"to": "ada", "text": "x"}, Origin="https://example.com")[0], 403)


if __name__ == "__main__":
    unittest.main()
