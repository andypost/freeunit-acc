"""The morning news: invented nights in the journal of a real desk.

  python3 -I -m unittest discover -s play/tests
"""

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from contextlib import closing
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import play  # noqa: E402  It says where the desk is.

news = play.news


def at(clock, day=27):
    hour, minute = map(int, clock.split(":"))
    return int(time.mktime((2026, 12, day, hour, minute, 0, 0, 0, -1)))


class Morning(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        play.desk.job_file.kept = (None, None)
        self.server, self.game = play.serve(self.folder, 0)
        self.game.album.mark(all=True)          # the first page is the whole town
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.clock = mock.patch.object(news.time, "time", lambda: self.time)     # the same module everywhere
        self.time = at("09:12")
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def move(self, clock, what, name, day=27, **more):
        now, self.time = self.time, at(clock, day)
        with closing(play.desk.database()) as db:
            play.desk.move(db, what, name, **more)
            db.execute("COMMIT")
        self.time = now

    def letter(self, clock, name, title, day=27, state="waiting", job=""):
        with closing(play.desk.database()) as db:
            n = db.execute("INSERT INTO letters (name, time, kind, task, text, report, state, uid) VALUES (?, ?, 'finding', ?, ?, 'r', ?, ?)",
                           (name, at(clock, day), job, title, state, play.bots.uid())).lastrowid
            db.execute("COMMIT")
        self.move(clock, "send", name, day, job=job, letter=n)
        return n

    def call(self, path, form=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.game.port, timeout=10)
        self.addCleanup(c.close)
        body = None if form is None else urllib.parse.urlencode(form)
        c.request("GET" if form is None else "POST", path, body, {"Origin": f"http://127.0.0.1:{self.game.port}", **{k.replace("_", "-"): v for k, v in headers.items()}})
        r = c.getresponse()
        return r.status, r.read().decode()

    def open(self):
        return self.call("/", Sec_Fetch_Dest="document")[1]

    def news(self):
        return json.loads(self.call("/news?format=json")[1])

    def test_no_data_is_said_and_is_not_called_quiet(self):
        self.move("19:59", "step", "pi", 26, kind="run")
        found = self.news()
        self.assertEqual(found["text"], "Утренние новости, 27 декабря. Нет данных: с 20:00 до 09:12 в городе нет ни одного события.")
        self.assertIn("не пришёл", found["sources"][1]["text"])
        self.assertIn("нет данных", found["sources"][2]["text"])
        self.move("23:00", "step", "pi", 26, kind="run")
        self.assertIn("Поломок не видно. Отчётов нет, на связи были: pi.", self.news()["text"])

    def test_what_broke_comes_first_and_every_fact_has_a_source(self):
        a = self.letter("22:00", "ada", "Привет <миру>", 26, "accepted", "play-hello-1")
        self.letter("23:00", "bob", "Своё", 26)
        self.move("01:00", "back", "eva", job="play-dice-1", kind="silent")
        n = self.letter("03:10", "night", "Ночная смена: упал шаг 3 из 7, поставить игру")
        found = self.news()
        self.assertEqual(found["text"], "Утренние новости, 27 декабря. Сломалось: ночная проверка: упал шаг 3 из 7, поставить игру; "
                         "eva больше не отвечает, задание «Брось кубик» вернулось на доску. Сделано: 2 отчёта, «Передай привет миру», «Своё»; принято 1; ждут вашего ответа 1.")
        self.assertIn(found["text"], self.call("/now")[1])
        self.assertEqual(json.loads(self.call("/state")[1])["news"]["text"], found["text"])
        self.assertIn(found["text"], self.open())
        page = self.call("/news")[1]
        self.assertLess(page.index("<h2>Сломалось"), page.index("<h2>Сделано"))
        self.assertIn(f'03:10 Ночная проверка: упал шаг 3 из 7, поставить игру (<a href="/letter/{n}">отчёт {n}</a>)', page)
        self.assertIn(f'<a href="/letter/{a}">отчёт {a}</a>', page)
        self.assertRegex(page, r'\(<a href="/control/bot/events\?since=[0-9]+">событие [0-9]+</a>\)')

    def test_a_repaired_thing_is_not_broken(self):
        self.move("01:00", "back", "eva", job="play-dice-1", kind="silent")
        self.move("02:00", "step", "pi", kind="write", text="Тревога: сайт молчит")
        self.move("02:01", "step", "pi", kind="write", text="alert sendmsg, Тревога: внутри текста")
        self.letter("03:00", "night", "Ночная смена: упал шаг 3 из 7, x")
        self.assertEqual(len(self.news()["broken"]), 3)
        self.open()
        self.letter("09:30", "bob", "Кубик", job="play-dice-1")
        self.move("09:31", "step", "pi", kind="write", text="Тревога снята: сайт молчит")
        self.letter("09:40", "night", "Ночная смена: путь игрока пройден, шагов 7, замечаний 0")
        self.time = at("10:00")
        found = self.news()
        self.assertEqual((found["broken"], len(found["fixed"]), found["done"]), ([], 2, []))
        self.assertIn("Поломок не видно. Сломалось и уже исправлено: 2. Ночная проверка: путь игрока пройден, шагов 7, замечаний 0.", found["text"])

    def sites(self, clock, day=27, **state):
        now, self.time = self.time, at(clock, day)
        play.desk.events.states("sites", {name: (what, kind) for name, (what, kind) in state.items()})
        self.time = now

    def test_a_site_that_is_down_since_before_the_night(self):
        self.sites("10:00", 26, shop=("works", ""), blog=("works", ""), old=("works", ""))
        self.sites("15:00", 26, shop=("off", ""), blog=("trouble", "503"), old=("off", ""))
        self.sites("16:00", 26, shop=("off", ""), blog=("works", ""), old=("off", ""))
        self.sites("22:00", 26, shop=("off", ""), blog=("trouble", "timeout"))      # "old" was removed by its owner
        found = self.news()
        self.assertEqual([b["text"] for b in found["broken"]], ["сайт shop не отвечает", "сайт blog отвечает слишком долго"])
        self.sites("08:00", shop=("works", ""), blog=("trouble", "timeout"))
        found = self.news()
        self.assertEqual(([b["text"] for b in found["broken"]], [b["text"] for b in found["fixed"]]),
                         (["сайт blog отвечает слишком долго"], ["сайт shop не отвечает"]))

    def test_the_first_night_with_events(self):
        """A town that had a journal before it had events loses nothing."""
        self.letter("22:00", "ada", "Старое", 26)
        self.move("23:00", "back", "eva", 26, job="play-dice-1", kind="silent")
        with closing(play.desk.database()) as db:
            db.execute("DELETE FROM events")
            db.execute("COMMIT")
        self.assertIn("Сломалось: eva больше не отвечает", self.news()["text"])
        self.assertIn("(доска, запись ", self.call("/news")[1])
        self.time = at("02:00", 28)                 # the events begin in the next night
        self.move("02:00", "step", "pi", 28, kind="run")
        self.assertEqual(self.news()["sources"][0]["text"], "только доска с 20:00 до 12:00.")
        with closing(play.desk.database()) as db:
            db.execute("DELETE FROM events")
            db.execute("COMMIT")
        self.time = at("09:12")
        self.letter("08:00", "bob", "Новое")
        found = self.news()
        self.assertEqual([d["title"] for d in found["done"]], ["Новое", "Старое"])
        self.assertIn("но до 08:00 только доска", found["sources"][0]["text"])

    def test_a_unit_that_stopped(self):
        now, self.time = self.time, at("02:00")
        for name, why in (("pi", "failed"), ("dot", "owner"), ("muse", "limit")):
            play.desk.unit_moves(name, "start", "schedule")
            play.desk.unit_moves(name, "stop", why)
        play.desk.unit_moves("muse", "start", "owner")
        self.time = now
        found = self.news()
        self.assertEqual(([b["text"] for b in found["broken"]], len(found["fixed"])), (["работа pi прервалась"], 1))
        self.assertIn("на связи были: pi, dot, muse", found["text"])

    def test_the_night_ends_when_a_person_comes(self):
        self.time = at("06:00")
        self.call("/now")                           # a program does not end it
        self.call("/", Sec_Fetch_Dest="empty")
        self.time = at("08:00")
        self.open()
        self.time = at("15:00")
        self.assertEqual(self.news()["until"], at("08:00"))
        self.assertEqual(self.call("/news", {})[0], 303)
        self.assertEqual((self.news()["since"], self.news()["until"]), (at("20:00", 26), at("15:00")))
        self.time = at("07:00", 28)
        self.assertEqual((self.news()["since"], self.news()["until"]), (at("20:00"), at("07:00", 28)))
        self.time = at("15:00", 28)                 # nobody came: the day is not the night
        self.open()
        self.assertEqual(self.news()["until"], at("12:00", 28))
        self.time = at("02:00", 29)
        self.assertEqual(self.news()["until"], at("12:00", 28))
        self.call("/news", {})
        self.time = at("03:00", 29)
        self.assertEqual((self.news()["since"], self.news()["until"]), (at("20:00", 28), at("02:00", 29)))
        self.time = at("05:30", 29)
        self.assertEqual(self.news()["until"], at("05:30", 29))

    def test_weather_only_of_now(self):
        sky = {"weather": ["rain"], "text": "Погода: дождь. Сайт shop: 9 ошибок."}
        with mock.patch.object(news, "weather", mock.Mock(look=lambda folder: sky)):
            self.assertIn("Сломалось: погода: дождь. Сайт shop: 9 ошибок. Отчётов нет.", self.news()["text"])
            self.open()
            self.time = at("11:00")
            self.assertEqual(self.news()["broken"], [])
            self.assertIn("не сохранилась", self.news()["sources"][2]["text"])

    def test_a_long_night_fits_into_16_kb(self):
        for i in range(150):
            self.letter("22:00", "ada", f"{i} " + "<&\"" * 60, 26)
            self.move("23:00", "back", "bob", 26, job=f"{i}" + "&" * 100, kind="silent")
        for path in ("/", "/now", "/state", "/news", "/news?format=text", "/news?format=json"):
            status, text = self.call(path)
            self.assertEqual(status, 200)
            self.assertLess(len(text.encode()), 16_000, path)
        self.assertGreater(self.news()["done_left_out"], 0)
        self.assertIn("и ещё 148", self.news()["text"])


if __name__ == "__main__":
    unittest.main()
