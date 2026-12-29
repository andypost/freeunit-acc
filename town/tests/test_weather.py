"""The weather, on traces made here.  Those of a real FreeUnit are in test_sites.py."""

import http.client
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import weather                                                              # noqa: E402

NOW = 1_800_000_000.0


def number(n):
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def message(key, body):
    return number(key << 3 | 2) + number(len(body)) + body


def trace(name, status, start, end, **more):
    """One request as FreeUnit sends it."""
    def pair(key, value):
        said = number(3 << 3) + number(value) if isinstance(value, int) else message(1, value.encode())
        return message(9, message(1, key.encode()) + message(2, said))
    given = {"http.request.method": "GET", "url.path": "/user/reset/SECRET", "http.response.status_code": status, **more}
    if name:
        given["unit.application.name"] = name
    span = message(1, b"t" * 16) + message(5, b"request") + b"".join(
        bytes([key << 3 | 1]) + int(at * 1e9).to_bytes(8, "little") for key, at in ((7, start), (8, end))) + b"".join(pair(*p) for p in given.items())
    return message(1, message(2, message(2, span)))


class Alone(unittest.TestCase):
    def count(self, *requests, name="site-a"):
        """Requests as (how often, status, seconds)."""
        count = weather.Count()
        for often, status, took in requests:
            for _ in range(often):
                count.add(name, status, NOW - 100 - took, NOW - 100, NOW)
        return count

    def words(self, *requests):
        return self.count(*requests).site("a", NOW)["weather"]

    def test_the_words(self):
        for requests, words in (((), ["nodata"]), (((9, 200, .1),), ["clear"]), (((1, 200, 3),), ["clear"]), (((2, 200, 3), (9, 200, .1)), ["jam"]),
                                (((2, 200, 3), (90, 200, .1)), ["clear"]), (((1, 500, .1),), ["rain"]), (((2, 503, .1), (40, 200, .1)), ["rain"]),
                                (((2, 503, .1), (3, 404, .1)), ["storm"]), (((2, 500, 2),), ["storm", "jam"])):
            self.assertEqual(self.words(*requests), words, requests)

    def test_wind_is_of_the_last_minute(self):
        count = weather.Count()
        for _ in range(35):
            count.add("site-a", 200, NOW - 40, NOW - 38, NOW)
        self.assertIn("wind", count.site("a", NOW)["weather"])
        self.assertNotIn("wind", count.site("a", NOW + 90)["weather"])

    def test_old_requests_are_forgotten_and_strange_times_not_taken(self):
        count = self.count((3, 500, .1))
        self.assertEqual(count.site("a", NOW + weather.WINDOW)["weather"], ["nodata"])
        self.assertEqual(count.slots, {})
        count.add("site-a", 200, NOW + 900, NOW + 901, NOW)
        count.add("site-a", 200, 0, 1, NOW)
        self.assertEqual(count.slots, {})

    def test_the_sentence(self):
        def text(names, *requests):
            return weather.report(names, self.count(*requests), NOW)["text"]
        self.assertEqual(text(["a"], (21, 200, .04)), "Погода: ясно. Сайт a: 21 запрос за 5 минут, ошибок нет, обычный ответ 40 мс.")
        self.assertEqual(text(["a"], (3, 500, 1.25)),
                         "Погода: гроза и пробки. Сайт a: 3 запроса за 5 минут, 3 ошибки, 3 медленных, обычный ответ 1,2 с.")
        self.assertEqual(text(["a"]), "Погода: нет данных. Сайт a: нет данных, за 5 минут запросов не видно.")
        self.assertEqual(text(["b", "a"], (1, 200, .0001)), "Погода: ясно. Сайт a: 1 запрос за 5 минут, ошибок нет, обычный ответ меньше 1 мс. "
                                                         "Сайт b: нет данных, за 5 минут запросов не видно.")

    def test_many_sites_stay_short_and_the_worst_is_first(self):
        found = weather.report([f"s{i}" for i in range(40)] + ["a"], self.count((1, 500, .1)), NOW)
        self.assertEqual((found["sites"][0]["name"], len(found["sites"]), found["left_out"], found["weather"]), ("a", 5, 36, ["rain"]))
        self.assertTrue(found["text"].endswith("И ещё 36 сайтов."))

    def test_a_trace(self):
        self.assertEqual(list(weather.spans(trace("site-a", 503, 10, 12))), [("site-a", 503, 10.0, 12.0)])
        self.assertEqual(list(weather.spans(trace("", 200, 1, 2))), [("", 200, 1.0, 2.0)])
        whole = trace("site-a", 200, 1, 2)
        for cut in range(1, len(whole)):
            with self.assertRaises(ValueError):
                list(weather.spans(whole[:cut]))


class Asked(unittest.TestCase):
    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.folder = kept.name
        self.server = weather.serve(self.folder, 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.keep(sites={"a": {}}, weather=self.server.server_port)

    def keep(self, **settings):
        with open(os.path.join(self.folder, "town.json"), "w", encoding="utf-8") as f:
            json.dump(settings, f)

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        answer = connection.getresponse()
        return answer.status, answer.read().decode()

    def test_a_delivery_is_counted_and_its_address_is_not_kept(self):
        body = trace("site-a", 500, time.time() - 1, time.time(), **{"client.address": "SECRET", "user_agent.original": "SECRET"})
        self.assertEqual(self.ask("POST", "/v1/traces", body, Content_Type="application/x-protobuf")[0], 200)
        self.assertEqual(self.ask("POST", "/v1/traces", trace("town-desk", 500, time.time(), time.time()), Content_Type="application/x-protobuf")[0], 200)
        self.assertIn("Погода: дождь. Сайт a: 1 запрос за 5 минут, 1 ошибка", self.ask("GET", "/weather")[1])
        self.assertEqual(json.loads(self.ask("GET", "/weather?format=json")[1])["sites"][0]["errors"], 1)
        self.assertEqual({name for _, name in self.server.count.slots}, {"site-a"})
        self.assertNotIn("SECRET", repr(self.server.count.slots))
        self.assertEqual(os.listdir(self.folder), ["town.json"])
        self.assertEqual(weather.look(self.folder)["weather"], ["rain"])

    def test_an_error_without_a_name_is_told(self):
        for status in (500, 302):
            self.ask("POST", "/v1/traces", trace("", status, time.time(), time.time()), Content_Type="application/x-protobuf")
        found = json.loads(self.ask("GET", "/weather?format=json")[1])
        self.assertEqual((found["weather"], found["unnamed_errors"], found["sites"][0]["requests"]), (["rain"], 1, 0))
        self.assertTrue(found["text"].endswith("Ещё 1 ошибка без названия сайта."), found["text"])

    def test_what_is_refused(self):
        good = {"Content_Type": "application/x-protobuf"}
        self.assertEqual(self.ask("GET", "/weather", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/v1/traces", b"", Host="evil.example", **good)[0], 403)
        self.assertEqual(self.ask("POST", "/v1/traces", trace("site-a", 200, 1, 2), Content_Type="text/plain")[0], 404)
        self.assertEqual(self.ask("POST", "/v1/traces", b"\x0a\xff", **good)[0], 400)
        self.assertEqual(self.ask("POST", "/v1/traces", b"", Content_Length="999999999", **good)[0], 413)
        self.assertEqual(self.ask("GET", "/")[0], 404)

    def test_silence_is_no_data(self):
        self.keep(sites={"a": {}}, weather=1)
        found = weather.look(self.folder)
        self.assertEqual((found["weather"], found["text"]), (["nodata"], "Погода: нет данных. Сборщик трасс не отвечает."))
        self.keep(sites={"a": {}})
        self.assertEqual(weather.look(self.folder)["text"], "Погода: нет данных. Трассы не собираются.")
        self.keep(sites={})
        self.assertIsNone(weather.look(self.folder))


if __name__ == "__main__":
    unittest.main()
