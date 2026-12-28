"""How the desk hands out jobs: who sees which job, who may answer it, and what closes it.

The tests describe the desk as it is, also where it is loose (see the class
Loose).  A change of a rule has to change its test and docs/dispatch.md.

  python3 -I -m unittest discover -s desk/tests
"""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from urllib.parse import urlencode

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bots  # noqa: E402
import desk  # noqa: E402
from office import owner  # noqa: E402

HOST = "desk.test"


def job(name, alone=False):
    return {"id": name, "title": f"Title of {name}", "do": f"Text of {name}", **({"alone": True} if alone else {})}


class Desk(unittest.TestCase):
    """A desk with an empty database and a list of jobs, called as WSGI."""

    LISTS = {"muse": [job("m1"), job("m2"), job("m3"), job("m4"), job("m5"), job("m-alone", alone=True)],
             "plain": [job("p1"), job("p2"), job("p3"), job("p4"), job("p5"), job("p6"), job("p7")],
             "dot": [job("d1")]}

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        self.jobs = os.path.join(folder, "jobs.json")
        tasks = os.path.join(folder, "tasks.json")
        with open(tasks, "w") as f:
            json.dump({"tasks": []}, f)
        for module, name, value in ((bots, "DB", os.path.join(folder, "bots.db")),
                                    (desk, "JOBS", self.jobs), (desk, "TASKS", tasks)):
            self.addCleanup(setattr, module, name, getattr(module, name))
            setattr(module, name, value)
        desk.job_file.kept = (None, None)
        desk.town_json.kept = (float("-inf"), "")
        self.lists(self.LISTS)

    # ---------- the owner ----------

    def lists(self, lists):
        with open(self.jobs + ".new", "w") as f:
            json.dump({"rules": "The rules.", "bots": lists}, f)
        os.replace(self.jobs + ".new", self.jobs)

    def owner(self, function, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            function(list(args))
        return out.getvalue()

    def invite(self, name):
        return self.owner(bots.main, "invite", name).strip()

    def code(self, name):
        return self.owner(desk.main, "code", name).strip()

    def resident(self, name):
        """A new resident with a lasting code."""
        self.invite(name)
        return self.code(name)

    def settle(self, command, letter):
        """What the owner does with a letter.  "accept" also writes to the bus, so only its state is set here."""
        if command != "accept":
            self.owner(desk.main, command, str(letter), "A note.")
            return
        with closing(desk.database()) as db:
            db.execute("UPDATE letters SET state = 'accepted' WHERE id = ?", (letter,))
            db.execute("COMMIT")

    # ---------- a client of a resident: any chat or program ----------

    def call(self, path, secret="", form=None, query="", method=None):
        body = urlencode(form or {}).encode()
        environ = {"REQUEST_METHOD": method or ("GET" if form is None else "POST"), "PATH_INFO": path, "QUERY_STRING": query,
                   "HTTP_HOST": HOST, "HTTP_ORIGIN": "https://" + HOST, "CONTENT_LENGTH": str(len(body)),
                   "CONTENT_TYPE": "application/x-www-form-urlencoded", "wsgi.input": io.BytesIO(body)}
        if secret:
            environ["HTTP_COOKIE"] = f"{desk.COOKIE}={secret}"
        got = {}

        def start(status, headers):
            got["status"], got["headers"] = int(status.split()[0]), dict(headers)

        text = b"".join(desk.application(environ, start)).decode()
        return got["status"], got["headers"], text

    def send(self, secret, name, report="Checked, nothing found.", kind="finding"):
        status, headers, text = self.call(desk.HOME + "/letter", secret,
                                          {"kind": kind, "job": name, "title": f"About {name}", "report": report})
        if status != 303:
            return None
        return int(headers["Location"].rpartition("=")[2])

    def take(self, secret, name, back=False):
        form = {"job": name, **({"back": "1"} if back else {})}
        return self.call(desk.HOME + "/take", secret, form)[0]

    def view(self, resident, secret=""):
        status, headers, text = self.call(desk.JOB + resident, secret, query="format=json")
        self.assertEqual(status, 200, text)
        return json.loads(text), headers

    def open_jobs(self, name):
        with closing(desk.database()) as db:
            jobs = [j["id"] for j in desk.batch(db, name)[0]]
            db.execute("COMMIT")
        return jobs


class Addressing(Desk):
    def test_each_resident_has_its_own_list(self):
        muse, plain = self.resident("muse"), self.resident("plain")
        self.assertEqual(self.view("muse", muse)[0]["job"], "m1")
        self.assertEqual(self.view("plain", plain)[0]["job"], "p1")
        self.assertEqual(self.open_jobs("muse"), ["m1", "m2", "m3", "m4"])

    def test_nobody_may_take_or_answer_the_job_of_another(self):
        dot = self.resident("dot")
        self.assertEqual(self.take(dot, "m1"), 422)
        self.assertIsNone(self.send(dot, "m1"))
        self.assertEqual(self.open_jobs("muse")[0], "m1")

    def test_a_quorum_is_the_same_job_in_several_lists_and_each_copy_is_separate(self):
        self.lists({"muse": [job("review")], "dot": [job("review")]})
        muse, dot = self.resident("muse"), self.resident("dot")
        self.settle("accept", self.send(muse, "review"))
        self.assertEqual(self.open_jobs("muse"), [])
        self.assertEqual(self.open_jobs("dot"), ["review"])
        self.assertEqual(self.take(dot, "review"), 303)


class Queue(Desk):
    def test_at_most_four_at_once_in_the_order_of_the_list(self):
        self.assertEqual(self.open_jobs("plain"), ["p1", "p2", "p3", "p4"])

    def test_unread_letters_do_not_shrink_the_queue_today(self):
        plain = self.resident("plain")
        for name in ("p1", "p2", "p3"):
            self.assertIsNotNone(self.send(plain, name))
        self.assertEqual(self.open_jobs("plain"), ["p4", "p5", "p6", "p7"])

    def test_near_the_limit_of_waiting_letters_the_queue_shrinks(self):
        self.addCleanup(setattr, desk, "MORE", desk.MORE)
        desk.MORE = {"plain": (4, 500)}
        plain = self.resident("plain")
        for name in ("p1", "p2", "p3"):
            self.send(plain, name)
        self.assertEqual(self.open_jobs("plain"), ["p4"])
        self.send(plain, "p4")
        self.assertEqual(self.open_jobs("plain"), [])
        self.assertIsNone(self.send(plain, "p5"), "four letters wait already")

    def test_waiting_and_accepted_close_a_job_and_refused_opens_it_again(self):
        plain = self.resident("plain")
        letter = self.send(plain, "p1")
        self.assertNotIn("p1", self.open_jobs("plain"))
        self.settle("refuse", letter)
        self.assertEqual(self.open_jobs("plain")[0], "p1")
        self.settle("accept", self.send(plain, "p1", "Again, with the proof."))
        self.assertNotIn("p1", self.open_jobs("plain"))

    def test_an_asked_letter_keeps_its_job_closed_and_takes_no_place(self):
        plain = self.resident("plain")
        self.settle("ask", self.send(plain, "p1"))
        self.assertEqual(self.open_jobs("plain"), ["p2", "p3", "p4", "p5"])

    def test_an_asked_letter_cannot_be_refused_until_it_is_answered(self):
        plain = self.resident("plain")
        letter = self.send(plain, "p1")
        self.settle("ask", letter)
        with self.assertRaises(SystemExit):
            self.settle("refuse", letter)
        self.assertNotIn("p1", self.open_jobs("plain"))

    def test_a_claim_or_a_question_does_not_close_the_job(self):
        plain = self.resident("plain")
        for kind in ("claim", "request"):
            self.assertIsNotNone(self.send(plain, "p1", kind, kind=kind))
        self.assertEqual(self.open_jobs("plain")[0], "p1")

    def test_an_alone_job_is_never_in_the_queue_but_can_be_answered(self):
        muse = self.resident("muse")
        self.assertNotIn("m-alone", self.open_jobs("muse"))
        self.assertEqual(self.take(muse, "m-alone"), 422)
        status, _, text = self.call(desk.JOB + "muse/m-alone", muse)
        self.assertEqual(status, 200)
        self.assertIn("Text of m-alone", text)
        self.assertIsNotNone(self.send(muse, "m-alone"))

    def test_a_new_list_counts_the_next_time_without_a_restart(self):
        self.assertEqual(self.open_jobs("dot"), ["d1"])
        self.lists({"dot": [job("d2"), job("d1")]})
        self.assertEqual(self.open_jobs("dot"), ["d2", "d1"])


class Owner(Desk):
    """What the owner does with letters must not undo or lose work."""

    def test_a_refused_second_answer_does_not_reopen_an_accepted_job(self):
        muse = self.resident("muse")
        first = self.send(muse, "m1", "The answer of chat A.")
        second = self.send(muse, "m1", "The answer of chat B.")
        self.settle("accept", first)
        self.settle("refuse", second)
        self.assertNotIn("m1", self.open_jobs("muse"))
        self.assertEqual(self.view("muse")[0]["done"][0]["state"], "accepted")

    def test_an_upload_with_no_room_deletes_nothing(self):
        self.addCleanup(setattr, desk, "STORE_MAX", desk.STORE_MAX)
        desk.STORE_MAX = 100
        with closing(desk.database()) as db:
            for letter, state, size in ((1, "accepted", 10), (2, "waiting", 80)):
                db.execute("INSERT INTO letters (id, name, time, kind, task, text, report, state) "
                           "VALUES (?, 'muse', 0, 'fact', '', 't', 'r', ?)", (letter, state))
                db.execute("INSERT INTO files (letter, number, name, size, sha256, data) VALUES (?, 1, 'a.txt', ?, '', x'41')",
                           (letter, size))
            with self.assertRaises(desk.Refused):
                desk.make_room(db, 50)
            self.assertEqual(db.execute("SELECT count(*) FROM files WHERE data IS NOT NULL").fetchone()[0], 2)
            db.execute("COMMIT")

    def test_a_question_cannot_lock_a_letter(self):
        self.addCleanup(setattr, desk, "TURNS_MAX", desk.TURNS_MAX)
        desk.TURNS_MAX = 1
        muse = self.resident("muse")
        letter = self.send(muse, "m1")
        self.settle("ask", letter)
        status = self.call(desk.HOME + "/letter", muse, {"letter": str(letter), "report": "The answer."})[0]
        self.assertEqual(status, 303)

    def test_a_letter_that_the_bus_did_not_take_waits_again(self):
        self.addCleanup(setattr, owner, "to_bus", owner.to_bus)

        def fail(*args):
            raise SystemExit("the bus did not take it")

        owner.to_bus = fail
        muse = self.resident("muse")
        letter = self.send(muse, "m1")
        with self.assertRaises(SystemExit):
            self.owner(desk.main, "accept", str(letter), "1/2")
        self.assertIn(f"{letter} ", self.owner(desk.main, "list"))
        owner.to_bus = lambda *args: "line"
        self.owner(desk.main, "accept", str(letter), "1/2")

    def test_a_head_request_does_not_mark_changes_as_read(self):
        with open(self.jobs, "w") as f:
            json.dump({"rules": "", "bots": self.LISTS,
                       "changes": [{"id": 1, "date": "2026-12-26", "kind": "new", "title": "News", "text": "."}]}, f)
        desk.job_file.kept = (None, None)
        muse = self.resident("muse")
        self.call(desk.JOB + "muse", muse, method="HEAD")
        self.assertIn("News", self.call(desk.JOB + "muse", muse)[2])

    def test_since_takes_a_number_as_long_as_a_letter_number(self):
        with open(self.jobs, "w") as f:
            json.dump({"rules": "", "bots": self.LISTS,
                       "changes": [{"id": 1, "date": "2026-12-26", "kind": "new", "title": "News", "text": "."}]}, f)
        desk.job_file.kept = (None, None)
        text = self.call(desk.HOME + "/changes", self.resident("muse"), query="since=1000000")[2]
        self.assertEqual(json.loads(text)["changes"], [])

    def test_a_note_carries_no_foreign_link(self):
        muse = self.resident("muse")
        for text in ("See WWW.evil.example now", "Run evil.example.com/x.sh"):
            self.assertEqual(self.call(desk.HOME + "/note", muse, {"to": "dot", "report": text})[0], 422, text)
        self.assertEqual(self.call(desk.HOME + "/note", muse, {"to": "dot", "report": "Read desk.py, not src/a.c"})[0], 303)

    def test_an_id_of_the_general_task_list_is_open_to_everybody(self):
        with open(desk.TASKS, "w") as f:
            json.dump({"tasks": [{"id": "m1", "title": "t", "minutes": 1, "do": "d", "done_when": "w"}]}, f)
        self.assertIsNotNone(self.send(self.resident("dot"), "m1"))


class Identity(Desk):
    def test_the_code_and_not_the_client_says_who_it_is(self):
        code = self.resident("muse")
        chat_a, headers = self.view("muse", code)
        chat_b, _ = self.view("muse", code)
        self.assertEqual(headers["X-Control-User"], "page/muse")
        self.assertTrue(chat_a["signed_in"])
        self.assertEqual(chat_a["hash"], chat_b["hash"])
        self.assertEqual(self.call(desk.HOME, code)[1]["X-Control-User"], "bot/muse")

    def test_two_chats_with_one_code_share_the_mark_and_the_letters(self):
        code = self.resident("muse")
        self.assertEqual(self.take(code, "m1"), 303)
        self.assertEqual(self.take(code, "m1"), 303)
        hand = self.view("muse")[0]["hand"]
        self.assertEqual([(h["job"], h["state"]) for h in hand], [("m1", "taken")])
        self.assertIsNotNone(self.send(code, "m1"))
        self.assertIsNone(self.send(code, "m1"), "the very same letter waits already")
        self.assertEqual([h["state"] for h in self.view("muse")[0]["hand"]], ["sent"])

    def test_a_mark_can_be_put_back(self):
        code = self.resident("muse")
        self.take(code, "m1")
        self.take(code, "m1", back=True)
        self.assertEqual(self.view("muse")[0]["hand"], [])

    def test_a_new_code_ends_the_old_one(self):
        old = self.resident("muse")
        new = self.code("muse")
        self.assertFalse(self.view("muse", old)[0]["signed_in"])
        self.assertTrue(self.view("muse", new)[0]["signed_in"])

    def test_an_invitation_works_once(self):
        invitation = self.invite("muse")
        first = self.call(desk.HOME + "/enter", form={"invitation": invitation})
        second = self.call(desk.HOME + "/enter", form={"invitation": invitation})
        self.assertEqual((first[0], second[0]), (303, 410))


class Loose(Desk):
    """What the desk does not forbid.  These pass today; see docs/dispatch.md."""

    def test_two_chats_of_one_resident_can_both_answer_one_job(self):
        code = self.resident("muse")
        self.assertIsNotNone(self.send(code, "m1", "The answer of chat A."))
        self.assertIsNotNone(self.send(code, "m1", "The answer of chat B."))

    def test_every_signed_in_resident_reads_the_jobs_of_the_others(self):
        dot = self.resident("dot")
        self.assertEqual(self.view("muse", dot)[0]["body"], "Text of m1")
        status, _, text = self.call(desk.JOB + "muse", dot)
        self.assertEqual(status, 200)
        self.assertIn("Text of m1", text)

    def test_a_guest_reads_the_titles_and_not_the_text(self):
        data = self.view("muse")[0]
        self.assertEqual(data["title"], "Title of m1")
        self.assertNotIn("body", data)
        self.assertNotIn("Text of m1", self.call(desk.JOB + "muse")[2])
        self.assertEqual(self.call(desk.JOB + "muse/m1")[0], 401)


if __name__ == "__main__":
    unittest.main()
