#!/usr/bin/env python3
"""Calls the application directly, on a database in a temporary folder:  python3 -I -m unittest discover -s friends/tests"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from contextlib import closing
from urllib.parse import urlencode

folder = tempfile.mkdtemp()
os.environ["FRIENDS_DB"] = folder + "/friends.db"
os.environ["CONTROL_BOT_DB"] = folder + "/bots.db"
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, APP)
import friends  # noqa: E402
import bots  # noqa: E402


class Browser:
    def __init__(self):
        self.cookie = ""

    def ask(self, path="", form=None, origin=friends.SITE):
        path, _, query = path.partition("?")
        body = urlencode(form or {}).encode()
        env = {"REQUEST_METHOD": "GET" if form is None else "POST", "PATH_INFO": "/friends/" + path, "QUERY_STRING": query,
               "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body), "HTTP_ACCEPT_LANGUAGE": "ru",
               "HTTP_COOKIE": self.cookie}
        if origin:
            env["HTTP_ORIGIN"] = origin
        got = {}

        def start(status, headers):
            got["status"] = int(status[:3])
            for k, v in headers:
                if k == "Set-Cookie":
                    self.cookie = v.partition(";")[0]
        text = b"".join(friends.application(env, start)).decode()
        self.text = text
        return got["status"]

    def state(self, path="state"):
        self.ask(path)
        return json.loads(self.text)["state"]

    def new(self, kind):
        assert self.ask("new", {"kind": kind}) == 200, self.text
        code = re.search(r"/friends/#([\w-]+)", self.text)[1]
        n = re.search(r"wait\?n=(\d+)", self.text)
        return code, n and n[1]


def cli(*args):
    return subprocess.run([sys.executable, APP + "/friends.py", *args], capture_output=True, text=True, check=True).stdout


class Test(unittest.TestCase):
    def setUp(self):
        for f in os.listdir(folder):
            os.unlink(f"{folder}/{f}")
        self.owner = Browser()
        self.assertEqual(self.owner.ask("enter", {"code": cli("owner").strip().partition("#")[2]}), 303)

    def guest(self, host=None):
        b = Browser()
        self.assertEqual(b.ask("enter", {"code": (host or self.owner).new("link")[0]}), 303)
        self.assertEqual(b.state(), "in")
        b.ask()
        b.number = re.search(r"№(\d+)", b.text)[1]
        return b

    def manage(self, b, do):
        return self.owner.ask("manage", {"n": b.number, "do": do})

    def test_link_works_once(self):
        code, _ = self.owner.new("link")
        self.assertEqual(Browser().ask("enter", {"code": code}), 303)
        self.assertEqual(Browser().ask("enter", {"code": code}), 403)

    def test_owner_link_works_once(self):
        code = cli("owner").strip().partition("#")[2]
        self.assertEqual(Browser().ask("enter", {"code": code}), 303)
        self.assertEqual(Browser().ask("enter", {"code": code}), 403)

    def test_link_ends(self):
        code, _ = self.owner.new("link")
        with mock.patch.object(friends, "now", return_value=friends.now() + 8 * friends.DAY):
            self.assertEqual(Browser().ask("enter", {"code": code}), 403)

    def test_switch_off_kills_all(self):
        link, _ = self.owner.new("link")
        old = self.guest()
        waiting = Browser()
        code, n = self.owner.new("qr")
        self.assertEqual(waiting.ask("enter", {"code": code}), 303)
        self.assertEqual(self.owner.ask("switch", {"name": "all", "value": 0}), 303)
        self.assertEqual(Browser().ask("enter", {"code": link}), 403)
        self.assertEqual(self.owner.ask("confirm", {"n": n, "yes": 1}), 403)
        self.assertEqual(waiting.state(), "no")
        for kind in ("link", "qr"):
            self.assertEqual(self.owner.ask("new", {"kind": kind}), 403)
        self.assertEqual(old.state(), "in")
        self.assertEqual(self.owner.ask("switch", {"name": "all", "value": 1}), 303)
        self.assertEqual(Browser().ask("enter", {"code": link}), 403)      # stays dead
        self.guest()

    def test_switch_from_the_server(self):
        link, _ = self.owner.new("link")
        cli("off")
        self.assertEqual(Browser().ask("enter", {"code": link}), 403)
        self.assertEqual(self.owner.ask("new", {"kind": "link"}), 403)
        self.owner.new("device")            # the owner is never locked out
        cli("on")
        self.guest()

    def test_switch_of_trusted_only(self):
        a = self.guest()
        self.manage(a, "trust")
        link, _ = a.new("link")
        self.owner.ask("switch", {"name": "trusted", "value": 0})
        self.assertEqual(Browser().ask("enter", {"code": link}), 403)
        self.assertEqual(a.ask("new", {"kind": "link"}), 403)
        self.guest()

    def test_guest_cannot_switch_manage_or_invite(self):
        a = self.guest()
        for path, form in (("switch", {"name": "all", "value": 0}), ("manage", {"n": a.number, "do": "trust"}),
                           ("new", {"kind": "link"}), ("new", {"kind": "qr"}), ("new", {"kind": "owner"})):
            self.assertEqual(a.ask(path, form), 403, path)
        self.guest()

    def test_qr_needs_the_yes(self):
        code, n = self.owner.new("qr")
        b = Browser()
        self.assertEqual(b.ask("enter", {"code": code[:5].lower() + "-" + code[5:]}), 303)
        self.assertEqual(b.state(), "waiting")
        b.ask()
        number = re.search(r'class="number">(\d+)', b.text)[1]
        self.assertEqual(b.ask("letter", {"text": "x"}), 200)              # still only the waiting page
        self.assertIn(number, b.text)
        self.assertEqual(self.owner.state(f"wait?n={n}"), "waiting")
        self.owner.ask(f"wait?n={n}&page=1")
        self.assertIn(number, self.owner.text)
        self.assertEqual(Browser().ask("enter", {"code": code}), 403)
        self.assertEqual(self.owner.ask("confirm", {"n": n, "yes": 1}), 303)
        self.assertEqual(b.state(), "in")

    def test_qr_refused_and_late(self):
        code, n = self.owner.new("qr")
        b = Browser()
        b.ask("enter", {"code": code})
        self.owner.ask("confirm", {"n": n, "yes": 0})
        self.assertEqual(b.state(), "no")
        self.assertEqual(self.owner.ask("confirm", {"n": n, "yes": 1}), 403)
        code, n = self.owner.new("qr")
        with mock.patch.object(friends, "now", return_value=friends.now() + 121):
            self.assertEqual(Browser().ask("enter", {"code": code}), 403)

    def test_somebody_else_cannot_confirm(self):
        a = self.guest()
        code, n = self.owner.new("qr")
        Browser().ask("enter", {"code": code})
        self.assertEqual(a.ask("confirm", {"n": n, "yes": 1}), 403)
        self.assertEqual(a.ask(f"wait?n={n}"), 403)

    def test_second_device_is_the_same_person(self):
        a = self.guest()
        code, n = a.new("device")
        b = Browser()
        b.ask("enter", {"code": code})
        self.assertEqual(a.ask("confirm", {"n": n, "yes": 1}), 303)
        b.ask()
        self.assertIn("№" + a.number, b.text)
        self.manage(a, "close")
        self.assertEqual((a.state(), b.state()), ("out", "out"))

    def test_two_places(self):
        a = self.guest()
        self.manage(a, "trust")
        first = self.guest(a)
        a.new("link")
        self.assertEqual(a.ask("new", {"kind": "link"}), 403)
        self.manage(first, "trust")
        a.new("link")
        self.assertEqual(a.ask("new", {"kind": "qr"}), 403)

    def test_close_pauses_invited_and_keeps_trusted(self):
        a = self.guest()
        self.manage(a, "trust")
        invited, trusted = self.guest(a), self.guest(a)
        self.manage(trusted, "trust")
        link, _ = a.new("link")
        self.assertEqual(self.manage(a, "close"), 303)
        self.assertEqual(a.state(), "out")
        self.assertEqual(Browser().ask("enter", {"code": link}), 403)
        self.assertEqual(invited.ask("letter", {"text": "x"}), 403)
        self.assertEqual(trusted.ask("letter", {"text": "x"}), 303)
        self.assertEqual(self.manage(a, "trust"), 403)
        self.manage(invited, "open")
        self.assertEqual(invited.ask("letter", {"text": "x"}), 303)

    def test_access_ends(self):
        a = self.guest()
        with mock.patch.object(friends, "now", return_value=friends.now() + 91 * friends.DAY):
            self.assertEqual(a.state(), "out")
            with closing(friends.database()) as db:         # the owner signs in again after such a time
                code = friends.new_invite(db, friends.person_of(db, 1), "owner")[1]
                db.execute("COMMIT")
            self.assertEqual(self.owner.ask("enter", {"code": code}), 303)
            self.manage(a, "renew")
            self.assertEqual(a.state(), "in")

    def test_letters_are_private_and_limited(self):
        a, b = self.guest(), self.guest()
        a.ask("letter", {"text": "<script>alert(1)</script> тайна"})
        self.owner.ask("letter", {"n": a.number, "text": "ответ"})
        a.ask()
        self.assertIn("&lt;script&gt;", a.text)
        self.assertNotIn("<script>alert", a.text)
        self.assertIn("ответ", a.text)
        b.ask()
        self.assertNotIn("тайна", b.text)
        self.owner.ask()
        self.assertIn("тайна", self.owner.text)
        self.assertEqual([a.ask("letter", {"text": "x"}) for _ in range(5)], [303] * 4 + [429])

    def test_erase(self):
        a = self.guest()
        a.ask("name", {"name": "Имя\n<b>"})
        a.ask("letter", {"text": "тайна"})
        self.assertEqual(a.ask("erase", {}), 303)
        self.assertEqual(a.state(), "out")
        self.owner.ask()
        self.assertNotIn("Имя", self.owner.text)
        self.assertNotIn("тайна", self.owner.text)

    def test_other_site_and_odd_input(self):
        for origin in ("https://evil.example", "null", ""):
            self.assertEqual(self.owner.ask("switch", {"name": "all", "value": 0}, origin), 403)
        self.guest()
        for path, form in (("manage", {"n": "1", "do": "close"}), ("manage", {"n": "99", "do": "close"}),
                           ("manage", {"n": "x", "do": "close"}), ("switch", {"name": "zz"}), ("nothing", {}),
                           ("letter", {"n": "1", "text": "x"}), ("erase", {}), ("letter", {"n": "1", "text": "x" * 40000})):
            self.assertEqual(self.owner.ask(path, form), 403, path)
        b = Browser()
        b.cookie = friends.COOKIE + "=nonsense"
        self.assertEqual((b.ask(), b.state(), b.ask("wait?n=1")), (200, "out", 303))
        self.assertEqual(Browser().ask("switch", {"name": "all", "value": 0}), 303)
        self.guest()

    def test_no_secret_in_the_database(self):
        code, _ = self.owner.new("link")
        with open(folder + "/friends.db", "rb") as f:
            data = f.read()
        self.assertNotIn(code.encode(), data)
        self.assertNotIn(self.owner.cookie.partition("=")[2].encode(), data)

    # ---------- the bots on the owner's page ----------

    def desk_on(self):
        with closing(bots.database()) as auth:
            auth.execute("COMMIT")

    def bot(self, name, host=""):
        self.assertEqual(self.owner.ask("bot", {"do": "invite", "name": name, "host": host}), 200, self.owner.text)
        return re.search(r"fui_[0-9a-f]{64}", self.owner.text)[0]

    def join(self, secret):
        with closing(bots.database()) as auth:
            status, _, body = bots.join(auth, secret)
            auth.execute("COMMIT")
        return status, body

    def alive(self, key):
        with closing(bots.database()) as auth:
            found = bots.sign_in(auth, key)[0]
            auth.execute("COMMIT")
        return found is not None

    def reissue(self, by, number, status=200):
        self.assertEqual(by.ask("reissue", {"n": number}), status, by.text)
        found = re.search(r"/friends/#([\w-]+)", by.text)
        return found and found[1]

    def test_inviter_gives_the_same_account_again(self):
        friend = self.guest()
        self.owner.ask("manage", {"n": friend.number, "do": "trust"})
        guest = self.guest(friend)
        friend.ask("letter", {"text": "x"})
        code = self.reissue(friend, guest.number)
        self.assertEqual(guest.state(), "in")           # nothing ends before the link is used
        new = Browser()
        self.assertEqual(new.ask("enter", {"code": code}), 303)
        new.ask()
        self.assertIn(f"№{guest.number},", new.text)
        self.assertIn("новую ссылку", new.text)
        self.assertEqual(guest.state(), "out")
        self.assertEqual(Browser().ask("enter", {"code": code}), 403)

    def test_only_the_inviter_or_the_owner_reissues(self):
        friend = self.guest()
        self.owner.ask("manage", {"n": friend.number, "do": "trust"})
        guest, other = self.guest(friend), self.guest()
        self.assertIsNone(self.reissue(other, guest.number, 403))
        self.assertIsNone(self.reissue(guest, friend.number, 403))
        first = self.reissue(self.owner, guest.number)
        second = self.reissue(friend, guest.number)      # the newer link takes back the older
        self.assertEqual(Browser().ask("enter", {"code": first}), 403)
        self.owner.ask("manage", {"n": friend.number, "do": "pause"})
        self.assertEqual(Browser().ask("enter", {"code": second}), 403)

    def test_reissue_limits(self):
        friend = self.guest()
        self.owner.ask("manage", {"n": friend.number, "do": "trust"})
        guest = self.guest(friend)
        for _ in range(friends.BACK_MAX):
            self.reissue(friend, guest.number)
        self.assertIsNone(self.reissue(friend, guest.number, 409))
        code = self.reissue(self.owner, guest.number)   # the owner has no such limit
        self.owner.ask("manage", {"n": guest.number, "do": "close"})
        self.assertEqual(Browser().ask("enter", {"code": code}), 403)
        self.owner.ask()
        self.assertIn("отклонена", self.owner.text)

    def test_what_became_of_an_invitation(self):
        code = self.owner.new("link")[0]
        self.owner.ask()
        self.assertIn("не открыта", self.owner.text)
        b = Browser()
        self.assertEqual(b.ask("enter", {"code": code}), 303)
        b.ask("name", {"name": "Саша"})
        b.ask("name", {"name": "Александр"})
        self.owner.ask()
        self.assertIn("подключился", self.owner.text)
        self.assertIn("Раньше звали: Саша", self.owner.text)
        self.assertNotIn("не открыта", self.owner.text)
        with mock.patch.object(friends, "now", return_value=friends.now() + friends.LINK_LIFE + 60):
            self.owner.new("link")
        with mock.patch.object(friends, "now", return_value=friends.now() + 2 * friends.LINK_LIFE + 120):
            self.owner.ask()
            self.assertIn("срок вышел", self.owner.text)

    def test_bots_of_an_older_desk_are_the_owners(self):
        """The one file of a desk from before the split, as on the server today."""
        now = friends.now()
        with closing(friends.sqlite3.connect(bots.DB)) as db, db:
            db.execute("CREATE TABLE bots (name TEXT PRIMARY KEY, final_end INTEGER NOT NULL, invite TEXT NOT NULL UNIQUE, "
                       "invite_end INTEGER NOT NULL, key TEXT, key_end INTEGER, next TEXT, next_end INTEGER, old TEXT, warning TEXT)")
            for name in ("muse", "grok"):
                db.execute("INSERT INTO bots (name, final_end, invite, invite_end, key) VALUES (?, ?, ?, 0, 'k')",
                           (name, now + friends.DAY, name))
            db.execute("CREATE TABLE letters (name TEXT, time INTEGER)")
            db.execute("INSERT INTO letters VALUES ('muse', ?)", (now - 60,))
        bots.split.done = None
        friends.with_bots(lambda auth: None)        # the new desk does this at its first request
        self.owner.ask()
        for name in ("muse", "grok"):
            self.assertIn(f"<h3>{name} ", self.owner.text)
        self.assertIn("хозяин вы · был " + friends.day(now), self.owner.text)
        self.assertNotIn("чужой", self.owner.text.split("<h3>muse ")[1].split("</h3>")[0])

    def test_a_removed_bot_keeps_its_name_and_comes_back(self):
        friends.with_bots(lambda auth: None)
        for do in ("invite", "remove"):
            self.assertEqual(self.owner.ask("bot", {"do": do, "name": "muse"}), 200 if do == "invite" else 303)
        self.owner.ask()
        self.assertNotIn("<h3>muse ", self.owner.text)
        self.assertIn("Вернуть muse", self.owner.text)
        self.owner.ask("bot", {"do": "invite", "name": "muse"})
        self.assertIn("занято", self.owner.text)
        self.assertEqual(self.owner.ask("bot", {"do": "extend", "name": "muse"}), 403)
        self.assertEqual(self.owner.ask("bot", {"do": "return", "name": "muse"}), 200)
        self.assertIn("fui_", self.owner.text)

    def test_no_desk_no_bots(self):
        self.owner.ask()
        self.assertNotIn("Пригласить бота", self.owner.text)
        self.assertFalse(os.path.exists(folder + "/auth.db"))

    def test_bot_invited_paused_removed(self):
        self.desk_on()
        key = self.join(self.bot("muse"))[1]["key"]
        self.assertTrue(self.alive(key))
        self.owner.ask("bot", {"do": "pause", "name": "muse"})
        self.assertFalse(self.alive(key))
        self.owner.ask("bot", {"do": "resume", "name": "muse"})
        self.assertTrue(self.alive(key))
        self.assertEqual(self.owner.ask("bot", {"do": "code", "name": "muse"}), 200)
        self.assertIn("fud_", self.owner.text)
        self.assertEqual(self.owner.ask("bot", {"do": "extend", "name": "muse"}), 303)
        self.assertEqual(self.owner.ask("bot", {"do": "remove", "name": "muse"}), 303)
        self.assertFalse(self.alive(key))

    def test_guest_bots_stop_together_and_with_their_person(self):
        self.desk_on()
        a = self.guest()
        mine = self.join(self.bot("mine"))[1]["key"]
        theirs = self.join(self.bot("theirs", a.number))[1]["key"]
        self.assertTrue(bots.is_guest("theirs") and not bots.is_guest("mine"))
        self.owner.ask("guests", {"value": "stop"})
        self.assertEqual((self.alive(mine), self.alive(theirs)), (True, False))
        self.owner.ask("guests", {"value": "open"})
        self.manage(a, "pause")
        self.assertEqual((self.alive(mine), self.alive(theirs)), (True, False))

    def test_only_the_owner_touches_bots(self):
        self.desk_on()
        a = self.guest()
        for path, form in (("bot", {"do": "invite", "name": "evil"}), ("guests", {"value": "stop"})):
            self.assertEqual(a.ask(path, form), 403, path)

    def test_everyone_sees_their_own_branch(self):
        self.desk_on()
        a, b = self.guest(), self.guest()
        a.ask("name", {"name": "Аня"})
        b.ask("name", {"name": "Боря"})
        self.bot("anyabot", a.number)
        a.ask()
        self.assertIn("anyabot", a.text)
        self.assertNotIn("Боря", a.text)
        b.ask()
        self.assertNotIn("anyabot", b.text)
        self.assertNotIn("Аня", b.text)
        self.owner.ask()
        for word in ("Аня", "Боря", "anyabot"):
            self.assertIn(word, self.owner.text)

    def test_owner_sign_in_ends_without_visits(self):
        with mock.patch.object(friends, "now", return_value=friends.now() + 29 * friends.DAY):
            self.assertEqual(self.owner.state(), "in")
        with mock.patch.object(friends, "now", return_value=friends.now() + 60 * friends.DAY):
            self.assertEqual(self.owner.state(), "out")

    def test_sign_out_everywhere(self):
        phone = Browser()
        self.assertEqual(phone.ask("enter", {"code": cli("owner").strip().partition("#")[2]}), 303)
        self.assertEqual(self.owner.ask("signout", {}), 303)
        self.assertEqual((self.owner.state(), phone.state()), ("out", "out"))
        self.assertEqual(phone.ask("enter", {"code": cli("owner").strip().partition("#")[2]}), 303)
        cli("signout")
        self.assertEqual(phone.state(), "out")


if __name__ == "__main__":
    unittest.main()
