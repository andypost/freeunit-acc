"""The empty streets: the walk of a request, for eyes, for a screen reader and for curl.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import streets  # noqa: E402
import test_play  # noqa: E402


class Drawing(unittest.TestCase):
    def test_roads_join_places(self):
        """A road that ends beside its place would lie to the eyes only, so nobody would tell."""
        for a, b, line, _ in streets.ROADS:
            x, y = map(int, re.match(r"M(\d+) (\d+)", line).groups())
            start = (x, y)
            for way, value in re.findall(r"([HV])(\d+)", line):
                x, y = (int(value), y) if way == "H" else (x, int(value))
            self.assertEqual((x, y), streets.PLACES[b][1:3], (a, b))
            if (a, b) != ("router", "proxy"):       # it leaves the road to the library half way
                self.assertEqual(start, streets.PLACES[a][1:3], (a, b))

    def test_the_way_of_the_steps_is_the_way_of_the_roads(self):
        for n in range(1, 4):
            at, (road,), *_ = streets.STEPS[n]
            self.assertEqual(streets.ROADS[road][:2], (streets.STEPS[n - 1][0], at))
        self.assertEqual(streets.STEPS[4][:2], (streets.STEPS[0][0], (2, 1, 0)))


class Page(unittest.TestCase):
    setUp, call = test_play.Play.setUp, test_play.Play.call

    def test_the_walk(self):
        address, seen = "/streets", []
        while address.startswith("/streets"):
            status, text = self.call(address.partition("#")[0])[:2]
            self.assertEqual(status, 200)
            self.assertLess(len(text.encode()), 15_000)
            seen += re.findall(r'<h2 id="walk">(Шаг \d из 5)\.', text)
            self.assertEqual(text.count('class="on"'), 1 if "step=" in address else 0)
            address = re.search(r'class="next" href="([^"]+)"', text)[1]
        self.assertEqual((address, seen), ("/", [f"Шаг {n} из 5" for n in range(1, 6)]))

    def test_every_place_of_the_map_has_its_words(self):
        text = self.call("/streets")[1]
        on_map = re.findall(r'<a href="#([a-z0-9-]+)"(?: class="on" aria-current="step")?><g', text)
        self.assertEqual(on_map, list(streets.PLACES))
        for name in on_map:
            self.assertEqual(text.count(f'<li id="{name}">'), 1)
        self.assertIn("а не того, что сейчас работает", text)

    def test_a_step_that_is_not_there(self):
        for step in ("6", "-1", "x", "999999999"):
            self.assertIn("Сейчас улицы пусты", self.call(f"/streets?step={step}")[1])

    def test_looking_does_not_end_the_first_evening(self):
        self.assertNotIn("/streets", self.call("/")[1])         # the own page comes first
        self.call("/page", {"do": "example"})
        self.call("/streets?step=5")
        house = self.call("/")[1]
        self.assertIn('href="/streets"', house)
        self.assertNotIn("Позвать трёх ботов", house)
        self.call("/page", {"do": "all"})
        self.assertIn('href="/streets"', self.call("/")[1])
        self.assertIn(">В город</a>", self.call("/streets?step=5")[1])

    def test_curl(self):
        text = self.call("/streets.txt")[1]
        found = json.loads(self.call("/streets.json")[1])
        self.assertEqual((found["format"], found["live"], len(found["steps"])), ("fu-streets/1", False, 5))
        for place in found["places"]:
            self.assertIn(place["name"] + ": ", text)
        ids = {p["id"] for p in found["places"]}
        self.assertTrue(all({r["from"], r["to"]} <= ids for r in found["roads"]))


if __name__ == "__main__":
    unittest.main()
