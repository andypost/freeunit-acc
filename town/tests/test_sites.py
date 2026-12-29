"""Sites.  With UNITD, a FreeUnit that has the Python and PHP modules, a small stand-in for Drupal is served.

The real downloads are not made here.
"""

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import first                                                                # noqa: E402
import sites                                                                # noqa: E402
import weather                                                              # noqa: E402
from test_town import PROGRAM, ROOT, UNITD, Case                            # noqa: E402


def has_traces():
    said = subprocess.run([UNITD, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
    return "--otel" in said


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class Alone(unittest.TestCase):
    def test_a_changed_download_is_refused(self):
        with mock.patch.object(sites.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(b"other")):
            self.assertRaisesRegex(sites.Failed, "not the file", sites.fetch, "https://x/", "0" * 64)
            self.assertEqual(sites.fetch("https://x/", hashlib.sha256(b"other").hexdigest()).read(), b"other")

    def test_what_php_lacks(self):
        def said(text, code=0):
            return mock.patch.object(sites.subprocess, "run", return_value=mock.Mock(stdout=text, returncode=code))
        with mock.patch.object(sites.shutil, "which", return_value=None):
            self.assertIn("missing", sites.php_problem())
        with mock.patch.object(sites.shutil, "which", return_value="/usr/bin/php"):
            everything = "\n".join(["8.4.1", *sites.EXTENSIONS, "SimpleXML"])
            for text, code, problem in ((everything, 0, ""), ("8.2.9\ndom", 0, "too old"), ("8.4.1\ndom", 0, "pdo_sqlite"), ("", 1, "does not work")):
                with said(text, code):
                    self.assertIn(problem, sites.php_problem()) if problem else self.assertEqual(sites.php_problem(), "")

    def test_the_advice_has_php_only_for_a_site(self):
        debian = {"system": "linux", "title": "X", "wsl": False, "codename": "trixie", "processor": "x86_64"}
        self.assertNotIn("php", "\n".join(first.advice(debian)[0]))
        for text in ("freeunit-php8.4_", "php8.4-cli", "php8.4-sqlite3"):
            self.assertIn(text, "\n".join(first.advice(debian, php=True)[0]))


    def test_a_site_has_walls(self):
        app = sites.application("/t/sites/one/web")
        self.assertEqual(app["isolation"]["rootfs"], "/t/sites/one")
        self.assertEqual([n for n in ("credential", "mount", "network", "pid") if app["isolation"]["namespaces"].get(n) is not True], [])
        self.assertNotIn("/t/", json.dumps({**app, "isolation": None}))         # its paths are those behind the walls
        self.assertEqual([r["action"]["chroot"] for kind in sites.KINDS for r in sites.routes(kind, "/w", "a") if "share" in r["action"]], ["/w", "/w"])


@unittest.skipUnless(UNITD and not ROOT, "needs UNITD and an ordinary user")
class Served(Case):
    FILES = {"index.php": '<?php echo "front ", $_SERVER["REQUEST_URI"];', "other.php": "<?php echo 'other';",
             "core/a.css": "css", "core/a.module": "source", "sites/default/settings.php": "<?php // secret",
             "core/install.php": "<?php echo json_encode([@file_get_contents(dirname(__DIR__, 2) . '/login'), @file_get_contents('/etc/passwd'),"
                                 " function_exists('exec'), function_exists('proc_open'), (bool) tempnam(sys_get_temp_dir(), 'x'), ini_get('open_basedir')]);", "sites/default/files/.sqlite": "data",
             # What a broken plugin could try.  The limits of PHP do not hold a socket, the walls do.
             "update.php": """<?php $in = json_decode(file_get_contents('/data/ask.json'), true); $said = [];
                 foreach ($in as $to) $said[] = (bool) @stream_socket_client($to, $code, $why, 2);
                 file_put_contents('/data/count', '1', FILE_APPEND);
                 echo json_encode([$said, strlen(file_get_contents('/data/count'))]);""",
             "core/authorize.php": "<?php http_response_code(500); echo 1;"}

    def setUp(self):
        super().setUp()
        if "php" not in first.look_at(UNITD)[1]:
            self.skipTest("this FreeUnit has no PHP module")
        self.town("up", "--port", str(self.port), "--unitd", UNITD)
        self.addCleanup(self.town, "down", good=None)
        loader = importlib.machinery.SourceFileLoader("unitctl_town", PROGRAM)
        self.control = importlib.util.module_from_spec(importlib.util.spec_from_loader("unitctl_town", loader))
        sys.modules["unitctl_town"] = self.control
        loader.exec_module(self.control)

    def sites(self):
        return sites.Sites(self.control.Town(self.folder), self.control)

    def get_files(self, web):
        for name, text in self.FILES.items():
            os.makedirs(os.path.dirname(os.path.join(web, name)), exist_ok=True)
            with open(os.path.join(web, name), "w", encoding="utf-8") as f:
                f.write(text)

    def add(self, name):
        with quiet(), mock.patch.object(sites, "get_drupal", self.get_files), \
             mock.patch.object(sites, "install_drupal", return_value=("admin", "word")):
            self.sites().add("drupal", name)
        self.port = self.sites().sites[name]["port"]

    def test_from_adding_to_removing(self):
        self.add("one")
        first_port = self.port
        for path, answer in (("/", (200, "front /")), ("/node/1", (200, "front /node/1")), ("/index.php/x", (200, "front /index.php/x")),
                             ("/core/a.css", (200, "css"))):
            self.assertEqual(self.get(path), answer)
        for path in ("/other.php", "/core/a.module", "/sites/default/settings.php", "/sites/default/files/.sqlite",
                     "/sites/default/files/%2esqlite", "/core/../sites/default/files/.sqlite"):
            self.assertEqual(self.get(path)[0], 404, path)
        *seen, limit = json.loads(self.get("/core/install.php")[1])
        self.assertEqual(seen, [False, False, False, False, True], limit)
        login = os.path.join(self.folder, "sites", "one", "login")
        self.assertEqual(os.stat(login).st_mode & 0o777, 0o600)

        with self.assertRaisesRegex(sites.Failed, "another name"):
            self.add("one")
        self.add("two")
        self.assertNotEqual(self.port, first_port)

        # After a stop and a start both are there.
        self.town("down")
        self.town("up")
        self.assertIn("up, http", self.town("site").splitlines()[1])
        self.assertEqual(self.get("/")[0], 200)
        self.assertIn("stay in", self.town("site", "remove", "two"))
        self.assertNotIn("two", self.town("site"))
        with self.assertRaises(OSError):
            self.get("/")
        self.assertTrue(os.path.exists(os.path.join(self.folder, "sites", "two", "login")))

    def test_a_site_reaches_nothing_of_this_computer(self):
        self.add("walled")
        folder = os.path.join(self.folder, "sites", "walled")
        os.makedirs(os.path.join(folder, "data"), exist_ok=True)
        with socket.create_server(("127.0.0.1", 0)) as server:
            doors = [f"tcp://127.0.0.1:{server.getsockname()[1]}", "unix://" + self.control.Town(self.folder).settings["socket"]]
            socket.create_connection(server.getsockname()).close()              # they are open from here
            with open(os.path.join(folder, "data", "ask.json"), "w", encoding="utf-8") as f:
                json.dump(doors, f)
            self.assertEqual(json.loads(self.get("/update.php")[1])[0], [False, False])
        # Its data stay when the town goes down and comes back.
        self.town("down")
        self.town("up")
        self.assertEqual(json.loads(self.get("/update.php")[1])[1], 2)

    def test_a_link_of_a_site_leads_nowhere_outside(self):
        self.add("linked")
        mark = os.path.join(self.base, "mark")
        with open(mark, "w", encoding="utf-8") as f:
            f.write("a file of the owner")
        os.symlink(mark, os.path.join(self.folder, "sites", "linked", "web", "link"))
        code, text = self.get("/link")
        self.assertNotIn("a file of the owner", text)
        self.assertEqual((code, text.rpartition(" ")[2]), (200, "/link"))       # the site answers itself

    def test_a_site_that_does_not_answer_is_taken_back(self):
        with mock.patch.dict(self.FILES, {"index.php": "<?php http_response_code(500);"}), self.assertRaisesRegex(sites.Failed, "answers 500"):
            self.add("bad")
        self.assertIn("no sites", self.town("site"))

    def test_a_freeunit_without_traces_says_so(self):
        if has_traces():
            self.skipTest("this FreeUnit has OpenTelemetry")
        self.add("a")
        town = self.control.Town(self.folder)
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.control.start_weather(town)
        self.assertIn("built without OpenTelemetry", said.getvalue())
        self.assertNotIn("weather", town.settings)

    def test_the_weather_from_the_traces_of_freeunit(self):
        if not has_traces():
            self.skipTest("this FreeUnit was built without OpenTelemetry")
        self.add("a")
        with quiet():
            self.control.start_weather(self.control.Town(self.folder))
        self.assertEqual(weather.look(self.folder)["weather"], ["nodata"])
        for path, code in (("/", 200), ("/", 200), ("/core/authorize.php?key=SECRET", 500)):
            self.assertEqual(self.control.page(self.port, path), code)
        end = time.monotonic() + 15
        while weather.look(self.folder)["sites"][0]["requests"] != 3 and time.monotonic() < end:
            time.sleep(0.2)
        found = weather.look(self.folder)
        self.assertEqual((found["weather"], found["sites"][0]["requests"], found["sites"][0]["errors"]), (["rain"], 3, 1))
        self.assertIn("weather  up, http", self.town("status"))

        # It comes back with the town, and goes with the last site.
        self.town("down")
        self.assertEqual(weather.look(self.folder)["weather"], ["nodata"])
        self.assertIn("weather  up, http", self.town("up"))
        for name in list(self.sites().sites):
            self.town("site", "remove", name)
        self.assertNotIn("weather", self.town("status"))
        self.assertEqual(self.control.ask(self.control.Town(self.folder).settings["socket"], "GET", "/config/settings/telemetry")[0], 404)


if __name__ == "__main__":
    unittest.main()
