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
list) echo '{"raw":[{"name":"old","status":"running","type":"php","primary_url":"http://old.ddev.site","approot":"/srv/old"}]}';;
describe) [ "$2" = old ] || exit 1; echo '{"raw":{"mailpit_url":"http://old.ddev.site:8025","services":{
"db":{"status":"running"},"web":{"status":"running","http_url":"http://old.ddev.site"},
"xhgui":{"status":"stopped"}}}}' | tr -d '\\n';;
stop) sleep 1; echo stopped;;
config) exit 3;;
esac
"""
DOCKER = """#!/bin/sh
case "$1" in
info) echo '["name=seccomp,profile=builtin","name=rootless"]';;
version) echo '[{"Name":"Engine"}]';;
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
        tool = root / "docker"
        tool.write_text(DOCKER)
        tool.chmod(0o755)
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

    def test_password_stays_out_of_the_page(self):
        (self.root / "ddev").write_text("""#!/bin/sh
case "$1" in
list) echo '{"raw":[]}';;
describe) exit 1;;
wp) [ "$3" = download ] || { echo "Admin password: s3cret-word"; exit 1; };;
drush) echo "User password: s3cret-word"; exit 1;;
esac
""")
        for kind in ("drupal", "wordpress"):
            with self.subTest(kind):
                self.ask("POST", "/new", f"name=my-{kind}&kind={kind}")
                self.assertEqual(self.settle(f"my-{kind}"), "failed")
                login = self.root / f"jobs/my-{kind}.login"
                self.assertIn("s3cret-word", login.read_text())
                self.assertEqual(login.stat().st_mode & 0o777, 0o600)
                last = self.app.job(f"my-{kind}", output=True)["output"]
                self.assertIn(str(login), last)
                self.assertNotIn("s3cret-word", last)

    def test_docker_kind(self):
        found = json.loads(self.ask("GET", "/town.json")[1])["docker"]
        self.assertEqual(found, {"engine": "docker", "rootless": True})
        self.assertIn("rootless", self.ask("GET", "/")[1])

    def test_delete_only_what_the_page_built(self):
        self.assertEqual(self.ask("POST", "/delete", "name=old&confirm=old")[0], 400)
        self.ask("POST", "/new", "name=fresh&kind=drupal")
        self.settle("fresh")
        self.assertEqual(self.ask("POST", "/delete", "name=fresh&confirm=no")[0], 400)
        self.assertTrue((self.root / "sites/fresh").is_dir())
        self.assertEqual(self.ask("POST", "/delete", "name=fresh&confirm=fresh")[0], 303)
        self.assertEqual(self.settle("fresh"), "done")
        self.assertFalse((self.root / "sites/fresh").exists())
        self.assertEqual(self.ask("GET", "/p/fresh")[0], 404)
        self.assertEqual([p.name for p in (self.root / "jobs").iterdir()], ["fresh.lock"])

    def test_map(self):
        found = json.loads(self.ask("GET", "/map")[1])
        self.assertEqual((found["format"], found["source"], found["left_out"]), ("fu-map/1", "ddev", 0))
        self.assertEqual(found["villages"][0]["state"], "works")
        one = json.loads(self.ask("GET", "/map", QUERY_STRING="in=ddev:old")[1])
        self.assertEqual([h["id"] for h in one["houses"]], ["ddev:old/web", "ddev:old/db", "ddev:old/mail"])
        self.assertEqual(one["roads"][0], {"from": "ddev:old/web", "to": "ddev:old/db"})
        self.assertEqual(self.ask("GET", "/map", QUERY_STRING="in=ddev:none")[0], 404)


if __name__ == "__main__":
    unittest.main()
