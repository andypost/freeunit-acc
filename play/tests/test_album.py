"""The first evening: the page of the owner, its versions, the photos and the receipt.

  python3 -I -m unittest discover -s play/tests
"""

import json
import os
import re
import sys
import unittest
import urllib.error
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import test_play  # noqa: E402
import album  # noqa: E402
import receipt  # noqa: E402

PLACE = b"GPS 52.5200 N 13.4050 E"


def part(mark, data):
    return bytes([0xFF, mark]) + (len(data) + 2).to_bytes(2, "big") + data


def with_secrets():
    """A photo as from a telephone: Exif with a place, XMP, a comment, and a second file behind the picture."""
    with open(os.path.join(HERE, "..", "example", "sea.jpg"), "rb") as f:
        plain = f.read()
    return (plain[:2] + part(0xE1, b"Exif\0\0" + PLACE) + part(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + PLACE) + part(0xED, PLACE) +
            part(0xFE, PLACE) + plain[2:] + b"\xff\xd8" + part(0xE1, PLACE))


class Photo(unittest.TestCase):
    def test_only_the_picture_is_left(self):
        data, width, height = album.clean(with_secrets())
        self.assertEqual((width, height), (960, 640))
        for word in (b"GPS", b"Exif", b"adobe", b"52.5"):
            self.assertNotIn(word, data)
        self.assertTrue(data.endswith(b"\xff\xd9"))
        self.assertEqual(album.clean(data), (data, width, height))
        # The picture itself is the same: everything from the scan on.
        with open(os.path.join(HERE, "..", "example", "sea.jpg"), "rb") as f:
            plain = f.read()
        self.assertEqual(data[data.index(b"\xff\xda"):], plain[plain.index(b"\xff\xda"):])

    def test_what_is_no_photo(self):
        good = album.clean(with_secrets())[0]
        for bad in (b"", b"GIF89a", b"\xff\xd8", b"\xff\xd8\xff\xd9", b"<svg onload=alert(1)>", good[:300], good[:-2], good.replace(b"\xff\xda", b"\xff\x01", 1)):
            with self.assertRaises(album.Refused):
                album.clean(bad)


class Receipt(unittest.TestCase):
    def test_unknown_is_not_no(self):
        r = receipt.make("muse", "agent", "PR", 1, others=[("dot", "agent", "")], told_by="github", url="https://github.com/x")
        found = dict(receipt.lines(r))
        self.assertEqual((found["Интернет"], found["Стоило"], found["Модель"]), ("неизвестно", "неизвестно", "неизвестно; без модели"))
        self.assertIn("muse, бот с моделью; dot, бот с моделью", found["Кто сделал"])
        self.assertIn("GitHub", found["Откуда известно"])
        self.assertEqual(json.loads(json.dumps(r)), r)

    def test_known(self):
        r = receipt.make(None, "person", "x", 1, [("a", "made", "фото 1")], 2, "yes", ["example.org"], "m", 0.02, "town")
        self.assertEqual(receipt.lines(r), [("Кто сделал", "вы"), ("Что сделано", "x"), ("Что изменилось", "фото 1; и ещё 2"), ("Модель", "m"),
                                            ("Интернет", "понадобился: example.org"), ("Стоило", "0,02 доллара")])
        self.assertEqual(receipt.dollars(0.00001), "меньше 0,0001 доллара")

    def test_nonsense(self):
        for wrong in ({"internet": "maybe"}, {"cost": -1}, {"cost": float("nan")}, {"internet": "no", "internet_to": ["x"]}, {"changed": [("a", "eaten", "")]}, {"told_by": "me"}, {"others": [("x", "cat", "")]}):
            with self.assertRaises(ValueError):
                receipt.make("a", "agent", "x", 1, **wrong)


class Evening(unittest.TestCase):
    setUp, call = test_play.Play.setUp, test_play.Play.call

    def page(self):
        return json.loads(self.call("/page.json")[1])

    def press(self, do, **fields):
        return self.call("/page", {"do": do, **fields})

    def send(self, data, **headers):
        ask = urllib.request.Request(self.home + "/page/photo", data, {"Origin": self.home, "Content-Type": "image/jpeg", **headers})
        try:
            with test_play.OPEN(ask, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as r:
            with r:
                return r.code, r.read().decode()

    def raw(self, path):
        with test_play.OPEN(self.home + path, timeout=10) as r:
            return r.headers, r.read()

    def later(self, seconds=album.TOGETHER + 1):
        """The next changes come so much later."""
        real = album.time.time
        clock = mock.patch.object(album.time, "time", lambda: real() + seconds)
        clock.start()
        self.addCleanup(clock.stop)

    def test_the_first_page_is_only_the_house(self):
        with mock.patch.object(self.game, "state", side_effect=AssertionError("the whole town was asked")):
            first = self.call("/")[1]
        self.assertIn("Свет в доме уже горит", first)
        self.assertNotIn("Позвать трёх ботов", first)
        self.assertNotIn('name="name"', first)
        self.assertEqual(self.press("all")[0], 303)
        whole = self.call("/")[1]
        self.assertIn("Позвать трёх ботов", whole)
        self.assertIn('<a href="/page">Сделать свою страничку', whole)

    def test_a_town_that_lives_stays_whole(self):
        self.game.new_bot("muse")
        self.assertIn("Позвать трёх ботов", self.call("/")[1])

    def test_the_evening(self):
        self.assertEqual(self.press("example")[0], 303)
        page = self.page()
        self.assertEqual((page["count"], page["receipt"]["who"], page["receipt"]["internet"], page["receipt"]["cost"]), (3, "ada", "no", 0))
        text = self.call("/page")[1]
        for line in ("Кто сделал: Ада, программа без модели", "Интернет: не понадобился", "Стоило: ничего", "Возвращать пока нечего"):
            self.assertIn(line, text)
        self.assertEqual(self.press("auto", title="Рецепты <Веры>")[0], 303)
        self.assertIn("Рецепты &lt;Веры&gt;", self.call("/")[1])
        self.assertIn("Кто сделал: вы", self.call("/page")[1])
        self.assertIn("Страничка: «Рецепты <Веры>», фотографий: 3", self.call("/now")[1])
        self.press("back")
        self.assertEqual(self.page()["title"], "Мой альбом: пример")
        self.press("forward")
        self.assertEqual(self.page()["title"], "Рецепты <Веры>")
        self.assertEqual(self.press("forward")[0], 422)
        self.press("later")
        self.assertIn("Вы хотели добавить ещё фотографии", self.call("/")[1])

    def test_words_in_one_go_are_one_step_back(self):
        self.press("about")
        for word in ("М", "Мо", "Мои пироги"):
            self.press("auto", title=word)
        self.press("auto", text="Раз")
        self.later()
        self.press("auto", text="Раз, два")
        self.press("back")
        self.assertEqual((self.page()["title"], self.page()["text"]), ("Мои пироги", "Раз"))
        self.press("back")
        self.press("back")
        self.assertEqual((self.page()["title"], self.page()["text"]), ("Немного обо мне", ""))
        self.assertEqual(self.press("back")[0], 422)
        self.press("auto", title="Другое")
        self.assertEqual(self.press("forward")[0], 422)      # a new word ends what was undone

    def test_a_button_brings_the_words_along(self):
        """Without the script nothing is lost: the button saves first."""
        self.press("example")
        photo = self.page()["photos"][1]["address"].rpartition("/")[2]
        self.press("drop " + photo, text="Новые\r\nслова", **{"caption-" + photo: "x"})
        page = self.page()
        self.assertEqual((page["count"], page["text"]), (2, "Новые\nслова"))
        self.press("back")
        self.assertEqual(self.page()["count"], 3)
        self.assertEqual(self.page()["photos"][1]["caption"], "x")
        self.press("save", text="")
        self.assertEqual(self.page()["text"], "")

    def test_photos(self):
        self.assertEqual(self.send(with_secrets())[0], 200)
        self.assertEqual(self.send(with_secrets())[0], 200)
        page = self.page()
        self.assertEqual((page["count"], page["title"], page["receipt"]["what"]), (2, "Мой альбом", "добавлено: 2 фотографии"))
        headers, data = self.raw(page["photos"][0]["address"])
        self.assertEqual((headers["Content-Type"], headers["X-Content-Type-Options"]), ("image/jpeg", "nosniff"))
        self.assertNotIn(b"GPS", data)
        self.assertEqual(self.send(b"<svg/>")[0], 422)
        self.assertEqual(self.send(with_secrets(), Origin="http://evil.example")[0], 403)
        with mock.patch.object(album, "PHOTO_BYTES", 1000):
            self.assertEqual(self.send(with_secrets())[0], 422)
        with mock.patch.object(album, "PHOTOS", 2):
            self.assertIn("больше не поместится", self.send(with_secrets())[1])
        for root, _, names in os.walk(self.game.album.folder):
            for name in names:
                with open(os.path.join(root, name), "rb") as f:
                    self.assertNotIn(b"GPS", f.read())
        self.press("back")                          # both came together
        self.assertEqual(self.page()["count"], 0)

    def test_forgotten_photos_leave_the_disk(self):
        self.press("example")
        photo = self.page()["photos"][0]["address"]
        self.press("drop " + photo.rpartition("/")[2])
        self.assertEqual(len(os.listdir(self.game.album.photos)), 3)
        self.assertEqual(self.press("forget")[0], 303)
        self.assertEqual(len(os.listdir(self.game.album.photos)), 2)
        self.assertEqual(self.call(photo)[0], 404)
        self.assertEqual((self.page()["count"], self.press("back")[0]), (2, 422))

    def test_the_file_opens_alone(self):
        self.send(with_secrets())
        self.press("auto", title="Лето <1>", text="Да & нет")
        headers, data = self.raw("/page.html")
        text = data.decode()
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn("<h1>Лето &lt;1&gt;</h1><p>Да &amp; нет</p>", text)
        self.assertEqual(re.findall(r'(?:src|href)="(?!data:image/jpeg;base64,)', text), [])
        self.assertNotIn("<script", text)
        self.assertNotIn(self.folder, text)

    def test_too_long(self):
        self.press("about")
        status, text = self.press("auto", text="&" * 2000)
        self.assertEqual(status, 422)
        self.assertIn("&amp;" * 2000, text)          # the words come back
        self.assertEqual(self.page()["text"], "")
        self.assertEqual(self.press("auto", title="x" * 81)[0], 422)

    def test_forty_photos_fit_into_16_kb_and_all_are_reachable(self):
        for _ in range(album.PHOTOS):
            self.game.album.add(with_secrets())
        ids = [p["id"] for p in self.game.album.now()["photos"]]
        self.press("save", title="Я" * 80, text="я" * 3000, **{"caption-" + i: "&" * 120 for i in ids})
        for first in ("/page", "/page.json"):
            path, seen = first, []
            while path:
                status, text = self.call(path)
                self.assertEqual(status, 200)
                self.assertLess(len(text.encode()), 16_000, path)
                seen += re.findall(r"/page/photo/([0-9a-f]{16})", text)
                more = json.loads(text)["next"] if first == "/page.json" else (re.search(r'href="(/page\?from=[1-9][0-9]*)#list"', text) or [0, None])[1]
                path = more
            self.assertEqual(seen, ids)

    def test_the_folder_keeps_it(self):
        self.press("example")
        self.press("auto", title="Останется")
        again = album.Album(self.folder)
        self.assertEqual((again.now()["title"], again.now()["back"]), ("Останется", "правка названия"))
        self.assertEqual(os.listdir(again.photos), [n for n in os.listdir(again.photos) if n.endswith(".jpg")])


if __name__ == "__main__":
    unittest.main()
