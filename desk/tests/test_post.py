"""Personal letters, see docs/post.md.

  python3 -I -m unittest discover -s desk/tests
"""

import json
import os
import sqlite3
import stat
import sys
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, bots, desk  # noqa: E402

import post  # noqa: E402


class Post(Desk):
    def setUp(self):
        super().setUp()
        self.codes = {n: self.resident(n) for n in ("anna", "boris", "muse", "dot")}
        for name in ("anna", "boris"):
            self.owner(bots.main, "kind", name, "person")

    def form(self, name, **form):
        status, _, page = self.call(desk.HOME + "/post", self.codes[name], form)
        return status, page

    def write(self, name, to, text="Привет!"):
        status, page = self.form(name, to=to, text=text)
        self.assertEqual(status, 303, page)

    def box(self, name, **query):
        status, _, text = self.call(desk.HOME + "/post", self.codes[name], query="&".join(["format=json", *(f"{k}={v}" for k, v in query.items())]))
        self.assertEqual(status, 200, text)
        return json.loads(text)

    def texts(self, name):
        return [m["text"] for m in self.box(name)["letters"]]

    def age(self, days):
        with post.database() as db:
            db.execute("UPDATE mail SET time = time - ?, seen = seen - ?", (days * bots.DAY, days * bots.DAY))

    def all(self):
        with post.database() as db:
            return [r["text"] for r in post.everything(db)[0]]

    def test_the_first_letter_to_a_person_waits_for_a_yes(self):
        self.write("anna", "boris", "Тайна первой строки")
        page = self.call(desk.HOME + "/post", self.codes["boris"])[2]
        self.assertIn("anna wants to write to you", page)
        self.assertNotIn("Тайна", page + json.dumps(self.box("boris"), ensure_ascii=False))
        self.assertEqual(self.form("boris", delete="1")[0], 422, "it would tell that there is one")
        self.assertEqual(self.form("boris", yes="anna")[0], 303)
        self.assertEqual(self.texts("boris"), ["Тайна первой строки"])
        self.write("anna", "boris", "Вторая")
        self.assertEqual(self.texts("boris"), ["Вторая", "Тайна первой строки"])

    def test_who_writes_first_lets_the_other_one_answer(self):
        self.write("anna", "boris")
        self.form("boris", yes="anna")
        self.write("boris", "anna", "И тебе!")
        self.assertEqual(self.box("anna")["asks"], [])
        self.assertIn("И тебе!", self.texts("anna"))

    def test_a_no_is_not_told_to_the_sender(self):
        self.write("anna", "boris", "Один")
        before = self.box("anna")
        self.form("boris", no="anna")
        self.assertEqual(self.box("anna"), before)
        self.write("anna", "boris", "Два")
        self.assertEqual(len(self.texts("anna")), 2)
        self.assertEqual((self.box("boris")["letters"], self.box("boris")["asks"], self.box("boris")["blocked"]), ([], [], ["anna"]))
        self.form("boris", yes="anna")
        self.assertEqual(self.texts("boris"), [], "what was refused stays away")

    def test_a_unit_gets_a_letter_at_once_and_it_is_marked_as_no_order(self):
        self.write("anna", "muse")
        self.assertEqual(json.loads(self.call(desk.HOME, self.codes["muse"], query="format=news")[2])["post"], 1)
        found = self.box("muse")
        self.assertEqual([(m["from"], m["new"]) for m in found["letters"]], [("anna", True)])
        self.assertIn("no task", found["about"])
        self.assertIn("owner of the town reads", found["told"])
        self.assertFalse(self.box("muse")["letters"][0]["new"])
        self.assertEqual(json.loads(self.call(desk.HOME, self.codes["muse"], query="format=news")[2])["post"], 0)

    def test_the_page_says_who_reads_before_the_field(self):
        page = self.call(desk.HOME + "/post", self.codes["anna"])[2]
        for line in (post.TOLD, post.TOLD_RU):
            self.assertLess(page.index(line), page.index("<textarea"))

    def test_nobody_else_sees_a_letter_and_the_work_has_no_trace_of_it(self):
        self.write("anna", "muse", "Слово-примета")
        with closing(desk.database()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM moves").fetchone()[0], 0)
            db.execute("COMMIT")
        for path, query in ((desk.HOME, ""), (desk.HOME, "format=json"), (desk.HOME + "/post", ""), (desk.JOB + "muse", "format=json"), (desk.TOWN, "")):
            self.assertNotIn("Слово-примета", self.call(path, self.codes["dot"], query=query)[2], path)
        self.assertEqual(self.form("dot", delete="1")[0], 422)
        self.assertEqual(self.call(desk.HOME + "/post", query="format=json")[0], 401)
        self.assertEqual(self.call(desk.HOME + "/post", form={"to": "anna", "text": "x"})[0], 401)

    def test_each_side_removes_its_own_copy(self):
        self.write("anna", "muse", "Пусто")
        self.form("anna", delete="1")
        self.assertEqual((self.texts("anna"), self.texts("muse"), self.all()), ([], ["Пусто"], ["Пусто"]))
        self.form("muse", delete="1")
        self.assertEqual(self.all(), [])
        with open(bots.file_of("post"), "rb") as f:
            self.assertNotIn("Пусто".encode(), f.read())

    def test_letters_go_after_their_time(self):
        self.write("anna", "muse", "Прочитано")
        self.texts("muse")
        self.write("anna", "muse", "Не прочитано")
        self.age(31)
        self.assertEqual(self.all(), ["Не прочитано"])
        self.age(60)
        self.assertEqual(self.all(), [])

    def test_limits_and_what_is_refused(self):
        for text in ("", "x" * (post.TEXT + 1), "код fud_" + "a" * 64, "see https://example.com/x"):
            self.assertEqual(self.form("anna", to="muse", text=text)[0], 422, text[:30])
        self.write("anna", "boris", "see https://example.com/x")
        for to in ("anna", "nobody", ""):
            self.assertEqual(self.form("anna", to=to, text="x")[0], 422, to)
        self.assertEqual(self.form("anna", to="boris", text="see https://example.com/x")[0], 422, "twice")
        for n in range(post.SENT_DAY - 1):
            self.write("anna", "muse", f"Письмо {n}")
        self.assertEqual(self.form("anna", to="muse", text="Ещё одно")[0], 422)

    def test_a_refused_text_comes_back(self):
        status, page = self.form("anna", to="muse", text="see https://example.com/x")
        self.assertEqual(status, 422)
        self.assertIn("see https://example.com/x</textarea>", page)
        self.assertIn('<option value="muse" selected>', page)

    def test_the_owner_writes_and_cannot_be_refused(self):
        with post.database() as db:
            post.act(db, post.people(), post.OWNER, {"to": "anna", "text": "Добро пожаловать"})
        self.assertEqual(self.box("anna")["letters"][0]["from"], "@owner")
        self.assertEqual(self.form("anna", no="@owner")[0], 422)
        self.write("anna", "@owner", "Спасибо")
        self.assertEqual(post.waiting(post.OWNER), 1)

    def test_the_owner_reads_all_and_can_stop_them(self):
        self.write("anna", "boris", "Между нами")
        self.assertIn("anna to boris\n    | Между нами", self.owner(post.main))
        self.assertEqual(self.box("boris")["asks"], ["anna"], "a look of the owner changes nothing")
        self.assertIn("stopped", self.owner(post.main, "off"))
        self.assertEqual(self.form("anna", to="muse", text="x")[0], 422)
        self.owner(post.main, "on")
        self.write("anna", "muse")

    def test_a_page_stays_short_and_goes_on(self):
        for n in range(12):
            self.write("anna", "muse", f"{n} " + "Щ" * 1900)
        got, start = [], 0
        while start is not None:
            self.assertLess(len(self.call(desk.HOME + "/post", self.codes["muse"], query=f"from={start}")[2].encode()), 15000)
            found = self.box("muse", **{"from": start})
            got, start = got + [m["text"].split()[0] for m in found["letters"]], found["next"]
        self.assertEqual(got, [str(n) for n in range(11, -1, -1)])

    def test_the_file_is_for_its_user_only(self):
        self.write("anna", "muse")
        self.assertEqual(stat.S_IMODE(os.stat(bots.file_of("post")).st_mode), 0o600)
        with closing(sqlite3.connect(bots.file_of("post"))) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mail").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
