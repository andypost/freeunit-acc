"""Tests of the page, with a stand-in for the ddev command."""
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
FAKE = """#!/bin/sh
case "$1" in
list) echo '{"raw":[{"name":"old","status":"running","type":"php","primary_url":"http://old.ddev.site"}]}';;
describe) echo '{"raw":{"mailpit_url":"http://old.ddev.site:8025","services":{
"db":{"status":"running"},"web":{"status":"running","http_url":"http://old.ddev.site"},
"xhgui":{"status":"stopped"}}}}' | tr -d '\\n';;
stop) sleep 1; echo stopped;;
config) exit 3;;
esac
"""


class Town(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        fake = root / "ddev"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        new = {"DDEV_BIN": str(fake), "TOWN_JOBS": str(root / "jobs"),
               "TOWN_SITES": str(root / "sites"), "PATH": f"{root}:{os.environ['PATH']}"}
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update(new)
        spec = importlib.util.spec_from_file_location("town_wsgi", HERE.parent / "wsgi.py")
        self.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.app)
        self.root = root

    def ask(self, method, path, body="", **headers):
        got = {}
        env = {"REQUEST_METHOD": method, "PATH_INFO": path, "HTTP_HOST": "127.0.0.1:8240",
               "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body.encode()), **headers}
        out = b"".join(self.app.application(env, lambda s, h: got.update(status=int(s[:3]))))
        return got["status"], out.decode()

    def settle(self, name):
        for _ in range(100):
            last = self.app.job(name)
            if last and last["state"] != "in progress":
                return last["state"]
            time.sleep(0.05)
        self.fail("the action did not end")

    def test_houses(self):
        status, text = self.ask("GET", "/p/old.json")
        self.assertEqual(status, 200)
        self.assertEqual([h["name"] for h in json.loads(text)["houses"]], ["web", "db", "mail"])
        self.assertEqual(self.ask("GET", "/p/none")[0], 404)

    def test_action_and_busy(self):
        self.assertEqual(self.ask("POST", "/do", "name=old&action=stop")[0], 303)
        self.assertEqual(self.ask("POST", "/do", "name=old&action=stop")[0], 409)
        self.assertEqual(self.settle("old"), "done")

    def test_refusals(self):
        self.assertEqual(self.ask("GET", "/", HTTP_HOST="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/do", "name=old&action=stop", HTTP_ORIGIN="http://evil.example")[0], 403)
        for form in ("name=old&action=delete", "name=none&action=stop"):
            self.assertEqual(self.ask("POST", "/do", form)[0], 400)
        for form in ("name=../x&kind=drupal", "name=A&kind=drupal", "name=a-&kind=drupal", "name=a&kind=joomla"):
            self.assertEqual(self.ask("POST", "/new", form)[0], 400)
        self.assertEqual(self.ask("POST", "/new", "name=old&kind=drupal")[0], 409)

    def test_failed_build_stays_visible(self):
        self.assertEqual(self.ask("POST", "/new", "name=fresh&kind=drupal")[0], 303)
        self.assertEqual(self.settle("fresh"), "failed")
        found = {p["name"]: p for p in json.loads(self.ask("GET", "/town.json")[1])["projects"]}
        self.assertEqual(found["fresh"]["status"], "not ready")
        self.assertEqual(self.ask("GET", "/p/fresh")[0], 200)


if __name__ == "__main__":
    unittest.main()
