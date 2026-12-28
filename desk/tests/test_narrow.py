"""The desk through a network that freezes a connection after about 16 KB; see docs/narrow.md.

  python3 -I -m unittest discover -s desk/tests
"""

import contextlib
import hashlib
import json
import os
import socket
import sys
import threading
import unittest
from contextlib import closing
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_dispatch import Desk, desk, job  # noqa: E402

import parcel  # noqa: E402

LIMIT = 16000 - 4000                    # what such a network lets through, less a TLS handshake
REPORT = "Проверил ответ. " * 500       # 8000 characters


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = False                  # server_close() waits for them


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Narrow:
    """A proxy that passes LIMIT bytes of a connection, both ways together, and then nothing."""

    def __init__(self, to):
        self.to, self.sizes, self.open, self.lose = to, [], [], set()       # lose: numbers of the connections whose answer is lost
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                client = self.server.accept()[0]
            except OSError:
                return
            self.sizes.append(0)
            back = socket.create_connection(("127.0.0.1", self.to))
            self.open += [client, back]
            for ends in ((client, back, False), (back, client, True)):
                threading.Thread(target=self.pump, args=(*ends, len(self.sizes) - 1), daemon=True).start()

    def close(self):
        for end in self.open:                       # a frozen connection stays open until now
            with contextlib.suppress(OSError):
                end.shutdown(socket.SHUT_RDWR)
            end.close()
        self.server.close()

    def pump(self, source, target, answer, number):
        try:
            while data := source.recv(2000):
                self.sizes[number] += len(data)
                if self.sizes[number] > LIMIT or answer and number in self.lose:
                    return
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class Parts(Desk):
    def setUp(self):
        super().setUp()
        self.muse, self.dot = self.resident("muse"), self.resident("dot")
        server = make_server("127.0.0.1", 0, desk.application, Server, Quiet)
        self.net = Narrow(server.server_port)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        for end in (server.server_close, server.shutdown, self.net.close):
            self.addCleanup(end)
        self.code = os.path.join(os.path.dirname(self.jobs), "code")
        for name, value in (("URL", f"http://127.0.0.1:{self.net.port}{desk.HOME}"), ("CODE_FILE", self.code), ("TIMEOUT", 0.4)):
            self.addCleanup(setattr, parcel, name, getattr(parcel, name))
            setattr(parcel, name, value)
        self.am(self.muse)

    def am(self, secret):
        with open(self.code, "w") as f:
            f.write(secret)

    def letter(self, *more, report=REPORT):
        return parcel.send("letter", ["kind=finding", "job=m1", "title=Checked", "report=" + report, *more])

    def letters(self):
        return json.loads(parcel.get("?format=json"))["letters"]

    def test_the_network_stops_a_long_form_in_one_piece(self):
        self.addCleanup(setattr, parcel, "TRIES", parcel.TRIES)
        parcel.TRIES = 1
        with self.assertRaises(OSError):
            parcel.call("/letter", b"x" * 20000)

    def test_a_long_letter_arrives_whole_and_can_be_read_back(self):
        where = self.letter()
        self.assertRegex(where, r"\?sent=\d+$")
        self.assertEqual([r["report"] for r in self.letters()], [REPORT.strip()])
        self.assertLess(max(self.net.sizes), LIMIT)

    def test_a_file_goes_the_same_way(self):
        path = os.path.join(os.path.dirname(self.jobs), "log.txt")
        with open(path, "w") as f:
            f.write("line\n" * 8000)
        self.letter("files=@" + path)
        self.assertEqual([(f["name"][-3:], f["size"]) for f in self.letters()[0]["attachments"]], [("txt", 40000)])

    def test_a_lost_answer_gives_no_second_letter(self):
        self.net.lose = {0, 4}                      # the first part, and the end of the letter
        self.letter()
        self.assertEqual(len(self.letters()), 1)

    def test_the_result_of_a_request_is_as_long_as_a_report(self):
        where = parcel.send("note", ["to=dot", "ask=m1", "report=Please check."])
        self.am(self.dot)
        parcel.send("note", ["reply=" + where.rpartition("=")[2], "state=done", "report=" + REPORT])
        self.am(self.muse)
        self.assertEqual(json.loads(parcel.get("?format=json"))["notes"][0]["text"], REPORT.strip())
        with self.assertRaisesRegex(SystemExit, "1 to 600"):
            parcel.send("note", ["to=dot", "report=" + REPORT])

    def part(self, n, of, data, secret=None, ident="parcel-1"):
        status, _, text = self.raw("POST", f"id={ident}&n={n}&of={of}", data, secret)
        return status, json.loads(text)

    def raw(self, method, query, data=b"", secret=None, path="/part", **headers):
        import io
        got = {}
        environ = {"REQUEST_METHOD": method, "PATH_INFO": desk.HOME + path, "QUERY_STRING": query, "HTTP_HOST": "x", "HTTP_ORIGIN": "https://x",
                   "CONTENT_LENGTH": str(len(data)), "CONTENT_TYPE": "application/x-www-form-urlencoded", "wsgi.input": io.BytesIO(data),
                   "HTTP_COOKIE": f"{desk.COOKIE}={secret or self.muse}", **headers}
        body = b"".join(desk.application(environ, lambda s, h: got.update(status=int(s[:3]), headers=dict(h))))
        return got["status"], got["headers"], body

    def test_the_desk_says_what_is_missing_and_shows_nothing_before_the_end(self):
        body = b"kind=fact&job=&title=Two+parts&report=Text"
        self.assertEqual(self.part(2, 2, body[20:])[1]["missing"], [1])
        end = "parcel=parcel-1&sha256=" + hashlib.sha256(body).hexdigest()
        status, _, page = self.raw("POST", end, path="/letter")
        self.assertEqual(status, 422)
        self.assertIn(b"1 parts are missing", page)
        self.assertEqual(self.part(1, 2, body[:20], self.dot)[1]["missing"], [2], "another resident has its own parts")
        self.assertEqual(self.part(1, 2, b"wrong")[1]["missing"], [])
        self.assertEqual(self.raw("POST", end, path="/letter")[0], 422, "the sum is wrong")
        self.assertEqual(self.letters(), [])
        self.part(1, 2, body[:20])
        self.assertEqual(self.raw("POST", end, path="/letter")[0], 303)
        self.assertEqual(self.raw("POST", end, path="/letter")[0], 303)
        self.assertEqual([r["title"] for r in self.letters()], ["Two parts"])
        self.assertEqual(json.loads(self.raw("GET", "id=parcel-1")[2])["done"], f"{desk.HOME}?sent=1")

    def test_limits_of_parts(self):
        self.assertEqual(self.part(1, 1, b"x" * (desk.PART + 1))[0], 422)
        self.assertEqual(self.part(3, 2, b"x")[0], 422)
        self.assertEqual(self.part(1, 1, b"x", ident="a/b")[0], 422)
        self.addCleanup(setattr, desk, "FORM_MAX", desk.FORM_MAX)
        desk.FORM_MAX = 10
        self.assertEqual(self.part(1, 2, b"x" * 9)[0], 200)
        self.assertEqual(self.part(1, 1, b"xx", ident="parcel-2")[0], 422)
        with closing(desk.database()) as db:
            db.execute("UPDATE parcels SET time = time - ?", (desk.PARCEL_LIFE + 1,))
            db.execute("COMMIT")
        self.assertEqual(self.part(1, 1, b"xx", ident="parcel-2")[0], 200, "the old one is gone")

    def test_a_range_of_a_changed_answer_is_refused(self):
        status, headers, body = self.raw("GET", "format=json", path="", HTTP_RANGE="bytes=0-9")
        self.assertEqual((status, len(body), headers["Content-Length"]), (206, 10, "10"))
        tag = headers["ETag"]
        self.assertEqual(self.raw("GET", "format=json", path="", HTTP_RANGE="bytes=10-19", HTTP_IF_MATCH=tag)[0], 206)
        self.letter(report="Short.")
        self.assertEqual(self.raw("GET", "format=json", path="", HTTP_RANGE="bytes=10-19", HTTP_IF_MATCH=tag)[0], 412)
        self.assertEqual(self.raw("GET", "format=json", path="", HTTP_RANGE="bytes=999999-1999999")[0], 416)

    def test_every_page_of_a_full_desk_is_short_and_nothing_is_lost(self):
        self.lists({"muse": [{**job(f"m{n}"), "do": "Сделай это. " * 60} for n in range(6)], "dot": [job("d1")]})
        for n in range(30):
            self.call(desk.HOME + "/letter", self.muse, {"kind": "fact", "title": f"Letter-{n}.", "report": "Text."})
            self.call(desk.HOME + "/note", self.muse, {"to": "dot", "report": f"Note-{n}. " + "Привет! " * 60})
        self.settle("ask", 30)
        self.call(desk.HOME + "/letter", self.muse, {"letter": "30", "report": "Начало. " + "я" * 7000 + " конец"})
        seen, todo = {}, [""]
        while todo:
            query = todo.pop()
            if query in seen:
                continue
            status, _, text = self.call(desk.HOME, self.muse, query=query)
            self.assertEqual(status, 200, query)
            self.assertLess(len(text.encode()), 8500, query)
            seen[query] = text
            todo += [part.partition('"')[0].replace("&amp;", "&") for part in text.split(f'href="{desk.HOME}?')[1:]]
        whole = "".join(seen.values())
        for n in range(30):
            self.assertIn(f"Letter-{n}.", whole)
            self.assertIn(f"Note-{n}.", whole)
        self.assertIn("я конец", whole)
        self.assertEqual(self.call(desk.HOME, self.dot, query="letter=30&turn=2&from=0")[0], 404)
        self.assertEqual(self.call(desk.HOME, self.dot, query="list=nothing&from=0")[0], 404)


if __name__ == "__main__":
    unittest.main()
