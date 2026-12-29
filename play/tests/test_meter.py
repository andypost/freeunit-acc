"""The measurements: what is kept for how long, what counts as growth, and the pages.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_play  # noqa: E402
from test_play import play  # noqa: E402

meter, series = play.meter, play.series
START = 1_800_000_000 // 86400 * 86400
ROW = ("site-shop", "memory", "pss+swap")
MB = 1024


class Meter(unittest.TestCase):
    call = test_play.Play.call

    def setUp(self):
        test_play.Play.setUp(self)

    def fill(self, hours, value, row=ROW, start=START):
        """Four numbers an hour; value(hour) in MB."""
        for i in range(hours * 4):
            series.add({row: int(value(i // 4) * MB)}, start + i * 900)
        return start + hours * 3600

    def count(self, table):
        with play.closing(series.database()) as db:
            n = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            db.execute("COMMIT")
        return n

    def before(self, now):
        return series.read(now)[0]["before"]

    def test_old_numbers_are_thrown_away(self):
        self.fill(1, lambda h: 50)
        for days, left in ((3, (1, 2, 2)), (91, (1, 2, 3)), (366, (1, 1, 3))):
            series.add({ROW: 50 * MB}, START + days * 86400)
            self.assertEqual(tuple(map(self.count, ("minutes", "hours", "days"))), left, days)
        series.add({("site-new", "memory", "pss"): 1}, START + 800 * 86400)
        self.assertEqual([r["thing"] for r in series.read(START + 800 * 86400)], ["site-new"])
        self.assertEqual(self.count("series"), 1)

    def test_an_hour_keeps_its_lowest_highest_and_average(self):
        for i, value in enumerate((10, 40, 100)):
            series.add({ROW: value}, START + i * 60)
        found = series.history(1)
        self.assertEqual(found["hours"], [{"at": START, "low": 10, "average": 50, "high": 100}])

    def test_steady_numbers_do_not_grow(self):
        now = self.fill(60, lambda h: 50 + h % 3)
        self.assertIsNone(self.before(now))

    def test_a_leak_grows(self):
        now = self.fill(60, lambda h: 50 + max(0, h - 40))
        self.assertAlmostEqual(self.before(now) / MB, 50, delta=1)

    def test_one_high_hour_is_not_enough(self):
        self.assertIsNone(self.before(self.fill(60, lambda h: 200 if h == 59 else 50)))
        self.assertIsNotNone(self.before(self.fill(60, lambda h: 200 if h >= 58 else 50, start=START + 40 * 86400)))

    def test_few_megabytes_are_no_growth(self):
        self.assertIsNone(self.before(self.fill(60, lambda h: 6 if h < 50 else 12)))

    def test_a_slow_growth_is_seen_after_weeks(self):
        """One percent a day: a week does not show it, a month does."""
        now = self.fill(30 * 24, lambda h: 100 * 1.01 ** (h / 24))
        self.assertIsNotNone(self.before(now))
        with mock.patch.object(series, "MONTH", (400, 500)):
            self.assertIsNone(self.before(now))

    def test_nothing_is_said_too_early(self):
        self.assertIsNone(self.before(self.fill(20, lambda h: 50 if h < 10 else 500)))

    def test_growth_is_told_once_and_its_end_too(self):
        now = self.fill(60, lambda h: 50 if h < 50 else 90)
        for _ in range(3):
            series.tell(series.read(now), play.meter_page.grew)
        now = self.fill(5, lambda h: 50, start=now)
        series.tell(series.read(now), play.meter_page.grew)
        found = play.desk.events.read(source="meter")["events"]
        self.assertEqual([e["what"] for e in found], ["grows", "settles"])
        self.assertEqual(found[0]["text"], "Память, сайт shop: было 50 МБ, стало 90 МБ.")
        self.assertNotIn("bad", found[0])
        self.assertIn("было 50 МБ, стало 90 МБ", self.call("/events")[1])

    def test_no_source_fills_the_file(self):
        series.add({(f"site-{i}", "memory", "pss"): 1 for i in range(series.SERIES + 50)})
        self.assertEqual(self.count("series"), series.SERIES)
        page = self.call("/meter")[1]
        self.assertLess(len(page.encode()), 16_000)
        text = self.call("/meter?format=json")[1]
        self.assertLess(len(text.encode()), 16_000)
        found = json.loads(text)
        self.assertEqual(len(found["series"]) + found["left_out"], series.SERIES)

    def test_memory_in_the_swap_counts(self):
        rollup = "00400000-7fff [rollup]\nRss: 900 kB\nPss: 300 kB\nPss_Anon: 200 kB\nSwap: 80 kB\nSwapPss: 50 kB\n"
        for text, size in ((rollup, 350), (rollup.partition("Swap:")[0], 300), ("", None)):
            with mock.patch("builtins.open", mock.mock_open(read_data=text)):
                self.assertEqual(meter.pss(1), size)

    @unittest.skipUnless(os.path.exists("/proc/self/smaps_rollup"), "needs the /proc of Linux")
    def test_a_look_measures_this_town(self):
        child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        self.addCleanup(child.communicate)
        self.game.meter.took = {"shop": 4500}
        with mock.patch.object(meter, "build_cache", return_value=3 << 20):
            self.game.meter.look()
        found = {(r["thing"], r["what"]): r for r in json.loads(self.call("/meter?format=json")[1])["series"]}
        for row in (("town", "memory"), ("units", "memory"), ("town", "disk"), ("computer", "free")):
            self.assertGreater(found[row]["now"], 0, row)
        self.assertEqual(found["docker", "cache"]["now"], 3 << 20)
        self.assertEqual(found["site-shop", "time"]["unit"], "us")
        page = self.call("/meter")[1]
        self.assertIn("3,0 ГБ", page)
        self.assertIn("юниты, запущенные здесь", page)
        one = self.call(f"/meter?id={found['town', 'memory']['id']}")
        self.assertEqual(one[0], 200)
        self.assertIn("<strong>город</strong> запущен", one[1])
        self.assertEqual(self.call("/meter?id=999")[0], 404)

    def test_the_longest_history_fits(self):
        self.fill(31 * 24, lambda h: 123456)
        for _ in range(30):
            with play.closing(play.desk.events.database()) as db:
                play.desk.events.add(db, "town", "version", thing="FreeUnit", kind="1.37." + "9" * 20)
                db.execute("COMMIT")
        status, page = self.call("/meter?id=1")
        self.assertEqual(status, 200)
        self.assertLess(len(page.encode()), 16_000)
        self.assertNotIn("И ещё", page)

    def test_the_cache_of_docker(self):
        def says(text, code=0):
            return mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code, text, ""))
        with mock.patch.object(meter.shutil, "which", return_value="/bin/docker"), mock.patch.dict(os.environ):
            os.environ.pop("DOCKER_HOST", None)
            for text, size in (("ID\nReclaimable:\t1.5GB\nTotal:\t\t2.048GB\n", 2_000_000), ("Total:\t0B\n", 0), ("Total: 10.24kB\n", 10), ("no\n", None)):
                with says(text):
                    self.assertEqual(meter.build_cache(), size, text)
            with says("Total: 1GB\n", 1):
                self.assertIsNone(meter.build_cache())
            os.environ["DOCKER_HOST"] = "ssh://elsewhere"
            with says("Total: 1GB\n"):
                self.assertIsNone(meter.build_cache())


if __name__ == "__main__":
    unittest.main()
