"""Tests of the public page (public/).

The file tests always run.  The HTTP tests need a server with the routes of
public/config.json and its address:

  CONTROL_PUBLIC_URL=http://127.0.0.1:8080 python3 -I -m unittest discover -s tests

With the routes of public/config.key.json also set CONTROL_KEY to the key
of "admin".  CONTROL_KEY_TOOL is the path of control-key.sh; its tests change the
keys and need CONTROL_SOCK.
"""

import http.client
import json
import os
import re
import subprocess
import unittest
from urllib.parse import urlsplit

PUBLIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "public")
URL = os.environ.get("CONTROL_PUBLIC_URL")
KEY = os.environ.get("CONTROL_KEY")
TOOL = os.environ.get("CONTROL_KEY_TOOL")


def read(name):
    with open(os.path.join(PUBLIC, name), encoding="utf-8") as f:
        return f.read()


class PublicFilesTest(unittest.TestCase):
    def test_page_works_in_any_folder(self):
        page = read("index.html")
        for url in re.findall(r'(?:src|href)="([^"]*)"', page):
            self.assertRegex(url, r"\A(https://github\.com/|[a-z0-9.]+\Z)")

    def test_no_inline_script_or_style(self):
        page = read("index.html")
        self.assertIsNone(re.search(r"<script(?![^>]*\ssrc=)", page))
        self.assertIsNone(re.search(r"<style|\sstyle=|\son[a-z]+=", page))

    def test_script_never_parses_the_state_as_markup(self):
        for name in ("app.js", "team.js", "logs.js", "work.js"):
            self.assertIsNone(re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(",
                                        read(name)), name)

    def test_every_text_has_every_language(self):
        langs = json.loads(read("lang/index.json"))
        texts = {code: json.loads(read(f"lang/{code}.json")) for code in langs if code != "en"}
        keys = set(texts["fr"])
        for code, words in texts.items():
            self.assertEqual(set(words), keys, code)
            for key, value in words.items():
                self.assertTrue(value, (code, key))
                self.assertEqual(sorted(re.findall(r"{\w+}", key)),
                                 sorted(re.findall(r"{\w+}", value)), (code, key))

        script = re.sub(r'" \+\s*"', "", read("app.js") + read("team.js") + read("logs.js") + read("work.js"))
        used = set(re.findall(r'\bT\("([^"]+)"', script))
        table = script[script.index("var WORDS"):script.index("};")]
        used |= set(re.findall(r'"[\w-]+": "([^"]+)"', table))
        kinds = script[script.index("var KINDS"):]
        used |= set(re.findall(r': "([^"]+)"', kinds[:kinds.index("};")]))
        lists = script[script.index("var GROUPS"):]
        used |= set(re.findall(r'", "([^"]+)"\]', lists[:lists.index("];")]))
        used |= set(re.findall(r'say\("([^"]+)"', read("login/login.js")))
        for page in ("index.html", "login/index.html"):
            page = re.sub(r"<(p|noscript)[^>]*data-raw>.*?</\1>|<!.*?>", "", read(page), flags=re.S)
            used |= {t.strip() for t in re.findall(r">([^<]+)<", page) if t.strip()}
        self.assertEqual(used - keys, set())

    def test_policy_is_the_same_in_the_page_and_in_the_route(self):
        page = re.search(r'Content-Security-Policy" content="([^"]*)"', read("index.html")).group(1)
        routes = json.loads(read("config.json"))["routes"]
        header = [r["action"]["response_headers"]["Content-Security-Policy"]
                  for r in routes if "response_headers" in r["action"]]
        self.assertEqual(header, [page + "; frame-ancestors 'none'"])


class HttpTest(unittest.TestCase):
    key = KEY

    def request(self, method, path, key=None):
        parts = urlsplit(URL)
        conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=10)
        try:
            key = key or self.key
            conn.request(method, path, headers={"Cookie": "control_key=" + key} if key else {})
            response = conn.getresponse()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
        finally:
            conn.close()


@unittest.skipUnless(URL, "set CONTROL_PUBLIC_URL")
class PublicHttpTest(HttpTest):
    def test_files(self):
        for path, ctype in (("", "text/html"), ("app.js", "javascript"), ("team.js", "javascript"), ("team.json", "json"), ("logs.js", "javascript"), ("work.js", "javascript"), ("app.css", "text/css"),
                            ("state.json", "application/json"),
                            ("i18n.js", "javascript"), ("lang/fr.json", "application/json")):
            status, headers, body = self.request("GET", "/control/" + path)
            self.assertEqual(status, 200, path)
            self.assertIn(ctype, headers["content-type"], path)
            self.assertIn("frame-ancestors 'none'", headers["content-security-policy"], path)
            self.assertEqual(headers["x-content-type-options"], "nosniff", path)
            self.assertTrue(body, path)

    def test_folder_without_slash(self):
        status, headers, _ = self.request("GET", "/control")
        self.assertEqual((status, headers["location"]), (301, "/control/"))

    def test_nothing_else_is_served(self):
        for path in ("/control/config.json", "/control/README.md", "/control/../secret",
                     "/control/%2e%2e/secret", "/control/x"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_other_methods_are_refused(self):
        for method in ("POST", "PUT", "DELETE"):
            self.assertEqual(self.request(method, "/control/")[0], 405, method)


@unittest.skipUnless(URL and KEY, "set CONTROL_PUBLIC_URL and CONTROL_KEY")
class KeyTest(HttpTest):
    key = None

    def test_closed_without_the_right_key(self):
        for key in (None, "x", "*", KEY[:-1], KEY + "0", KEY.upper(), "@KEY@"):
            status, _, body = self.request("GET", "/control/", key)
            self.assertEqual(status, 200)
            self.assertIn(b"Access key", body)
            for path in ("app.js", "team.js", "team.json", "logs.js", "logs.json", "work.js", "work.json", "messages.json", "log/03.txt", "state.json", "/state.json", "%73tate.json", "index.html",
                         "../login/control/", "lang/../state.json", "lang/x.json",
                         "state.json?control_key=" + KEY):
                self.assertEqual(self.request("GET", "/control/" + path, key)[0], 404, path)

    def test_open_with_the_key(self):
        self.assertIn(b"headline", self.request("GET", "/control/", KEY)[2])


@unittest.skipUnless(URL and KEY and TOOL, "set CONTROL_KEY and CONTROL_KEY_TOOL")
class KeyToolTest(HttpTest):
    key = None

    def tool(self, *args, fails=False):
        run = subprocess.run([TOOL, *args], capture_output=True, text=True)
        self.assertEqual(run.returncode != 0, fails, run.stderr)
        return run.stdout.strip()

    def user(self, key):
        status, headers, _ = self.request("GET", "/control/state.json", key)
        return headers["x-control-user"] if status == 200 else status

    def test_names(self):
        self.assertEqual(self.tool("list"), "admin  no end")
        bot = self.tool("add", "test-bot")
        self.assertRegex(bot, r"\A[0-9a-f]{64}\Z")
        self.assertEqual((self.user(KEY), self.user(bot)), ("admin", "test-bot"))
        self.assertEqual(sorted(self.tool("list").splitlines()), ["admin  no end", "test-bot  no end"])

        self.tool("add", "test-bot", fails=True)
        new = self.tool("renew", "test-bot")
        self.assertEqual((self.user(KEY), self.user(bot), self.user(new)), ("admin", 404, "test-bot"))

        self.tool("remove", "test-bot")
        self.assertEqual((self.user(KEY), self.user(new)), ("admin", 404))
        self.tool("remove", "admin", fails=True)
        for name in ("", "Bot", "a b", "$uri", "a\nb", "-x", "a" * 33):
            self.tool("add", name, fails=True)
        self.assertEqual(self.user(KEY), "admin")

    def test_a_new_key_does_not_open_the_file_of_the_owner(self):
        def status(key):
            return self.request("GET", "/control/work.json", key)[0]

        self.assertEqual(status(KEY), 200, "the test needs a work.json on the server")
        first, second = self.tool("add", "first"), self.tool("add", "second")
        self.assertEqual((self.user(first), self.user(second)), ("first", "second"))
        self.assertEqual((status(first), status(second), status(KEY)), (404, 404, 200))
        first, admin = self.tool("renew", "first"), self.tool("renew", "admin")
        self.assertEqual((status(first), status(admin)), (404, 200))
        self.tool("remove", "first")
        self.tool("remove", "second")
        # The other tests go on with the key that they know.
        sock = ["curl", "-fsS", "--unix-socket", os.environ["CONTROL_SOCK"]]
        base = "http://localhost/config/routes"
        routes = subprocess.check_output([*sock, base], text=True)
        subprocess.run([*sock, "-o", "/dev/null", "-X", "PUT", "-d", routes.replace(admin, KEY), base], check=True)

    def test_key_with_an_end(self):
        ci = self.tool("add", "ci-run", "1h")
        self.assertRegex(self.tool("list"), r"(?m)^ci-run  \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.tool("prune")
        self.assertEqual(self.user(ci), "ci-run")

        # Move the end into the past, as if the hour had gone by.
        sock = ["curl", "-fsS", "--unix-socket", os.environ["CONTROL_SOCK"]]
        base = "http://localhost/config/routes"
        routes = json.loads(subprocess.check_output([*sock, base]))
        for route in routes:
            headers = route.get("action", {}).get("response_headers", {})
            if headers.get("X-Control-User") == "ci-run":
                headers["X-Control-Until"] = "2026-01-01T00:00:00Z"
        subprocess.run([*sock, "-o", "/dev/null", "-X", "PUT", "-d", json.dumps(routes), base], check=True)

        self.tool("prune")
        self.assertEqual((self.user(KEY), self.user(ci)), ("admin", 404))
        self.tool("renew", "admin", "1h", fails=True)
        for time in ("0h", "1", "1w", "-1h", "1h;id"):
            self.tool("add", "ci-run", time, fails=True)
        self.assertEqual(self.tool("list"), "admin  no end")


if __name__ == "__main__":
    unittest.main()
