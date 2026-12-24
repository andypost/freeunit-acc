"""Tests of build.py on the made-up registry and on broken copies of it."""

import datetime
import os
import pathlib
import shutil
import stat
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build  # noqa: E402

NOW = datetime.datetime(2026, 12, 24, 1, 0, tzinfo=datetime.timezone.utc)
FAKE_TOKEN = "glpat-" + "x" * 20


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name) / "registry"
        shutil.copytree(HERE / "example", self.dir)

    def add(self, name, text):
        with open(self.dir / name, "a") as f:
            f.write(text)

    def build(self):
        return build.build(str(self.dir), NOW)["registry"]

    def refused(self, words):
        with self.assertRaises(build.Problem) as caught:
            self.build()
        self.assertIn(words, str(caught.exception))
        return str(caught.exception)

    def test_example(self):
        reg = self.build()
        self.assertEqual([m["id"] for m in reg["machines"]], ["web-1", "build-1", "bench-1"])
        self.assertEqual(reg["spend"], [{
            "id": "model-api", "currency": "USD", "month": "17.25", "total": "20.35",
            "cap": "20.00", "cap_per": "month", "state": "low"}])
        self.assertEqual(reg["fixed"],
                         {"month": [{"currency": "EUR", "amount": "12.00"}], "unknown": 1})

    def test_limit_reached(self):
        self.add("spending.csv", "2026-12-24,model-api,2.75,USD,\n")
        self.assertEqual(self.build()["spend"][0]["state"], "over")

    def test_total_limit_counts_all_months(self):
        path = self.dir / "services.yml"
        path.write_text(path.read_text().replace("cap_per: month", "cap_per: total"))
        self.assertEqual(self.build()["spend"][0]["state"], "over")

    def test_yearly_price(self):
        self.add("machines.yml", "- {id: dns, price: 24, currency: EUR, per: year}\n")
        self.assertEqual(self.build()["fixed"]["month"][0]["amount"], "14.00")

    def test_paid_by_use_has_no_price(self):
        self.add("services.yml", "- {id: y, per: use, price: 3, currency: EUR}\n")
        self.refused("takes no price")

    def test_secrets_are_refused_and_not_printed(self):
        for name, text in (
                ("machines.yml", f"- {{id: x, notes: '{FAKE_TOKEN}'}}\n"),
                ("access.yml", f"- {{who: bob, target: web-1, rights: all, via: '{FAKE_TOKEN}'}}\n"),
                ("machines.yml", "- {id: x, notes: 'https://bob:pw1@example.org/'}\n"),
                ("machines.yml", "- {id: x, notes: 'a1b2c3d4e5f6a7b8c9d0a1b2c3d4e5f6'}\n"),
                ("spending.csv", f"2026-12-01,model-api,1,USD,{FAKE_TOKEN}\n")):
            with self.subTest(name=name, text=text[:12]):
                before = (self.dir / name).read_text()
                self.add(name, text)
                message = self.refused("looks like a secret")
                self.assertNotIn(FAKE_TOKEN, message)
                (self.dir / name).write_text(before)

    def test_unknown_field_is_refused_and_not_printed(self):
        self.add("machines.yml", "- {id: x, hunter2: y}\n")
        self.assertNotIn("hunter2", self.refused("unknown field"))

    def test_broken_yaml_is_not_printed(self):
        self.add("machines.yml", "- {id: hunter2\n")
        self.assertNotIn("hunter2", self.refused("not valid YAML"))

    def test_broken_references(self):
        for name, text, words in (
                ("access.yml", "- {who: bob, target: nothing, rights: all}\n", "target is not"),
                ("spending.csv", "2026-12-01,nothing,1,USD,\n", "service is not"),
                ("services.yml", "- {id: web-1}\n", "used twice"),
                ("spending.csv", "2026-12-01,model-api,1,EUR,\n", "another currency"),
                ("spending.csv", "2027-01-01,model-api,1,USD,\n", "in the future"),
                ("spending.csv", "2026-12-01,model-api,nan,USD,\n", "not a number"),
                ("spending.csv", "2026-12-01,model-api\n", "number of columns")):
            with self.subTest(text=text):
                before = (self.dir / name).read_text()
                self.add(name, text)
                self.refused(words)
                (self.dir / name).write_text(before)

    def test_write_replaces_and_keeps_the_mode(self):
        path = os.path.join(self.tmp.name, "state.json")
        build.write(path, build.build(str(self.dir), NOW))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)

        with self.assertRaises(build.Problem):
            build.write(path, {"x": "y" * build.MAX_STATE})
        self.assertLess(os.path.getsize(path), build.MAX_STATE)
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.startswith(".state")], [])


if __name__ == "__main__":
    unittest.main()
