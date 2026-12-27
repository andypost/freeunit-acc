"""The weather of the town: how its sites do, from the OpenTelemetry traces of FreeUnit.  Format fu-weather/1.

  curl http://127.0.0.1:8217/weather
  curl 'http://127.0.0.1:8217/weather?format=json'

FreeUnit makes one trace for each request (`settings/telemetry`) and sends it here, on this computer.
Nothing is changed in the site and no PHP extension is needed.  Of a trace only the name of the
application, the status, the start and the end are read; the address of the page, the browser and the
address of the visitor are dropped at once.  What stays is counted in memory for five minutes; no file is written.

An application of FreeUnit holds this server.  It has a port of its own, not one of FreeUnit: else the
delivery of traces would be a request too, with a trace of its own, without end.

Silence is `nodata`, never `clear`.
"""

import http.client
import json
import os
import re
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WINDOW, SLOT = 300, 10                  # seconds that count, and of one step of the count
SLOW = 1.0                              # seconds; a longer answer is slow
SAMPLES = 100                           # times that are kept of one step for the usual time; all requests are counted
PROCESSES = 2                           # that a site may have, as in sites.py
BODY_MAX = 4_000_000
SHOWN = 5                               # sites that are named; the worst come first
PREFIX = "site-"                        # of the applications of sites.py
WORDS = {"storm": "гроза", "rain": "дождь", "jam": "пробки", "wind": "ветер", "clear": "ясно", "nodata": "нет данных"}       # the worst first


# ---------- a trace, as OTLP has it in protobuf ----------

def fields(data):
    """(number, value) of one message: bytes, or an integer."""
    at, end = 0, len(data)

    def varint():
        nonlocal at
        value = shift = 0
        while True:
            if at >= end or shift > 63:
                raise ValueError("a broken number")
            byte = data[at]
            at += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value
    while at < end:
        key = varint()
        if key & 7 == 0:
            yield key >> 3, varint()
            continue
        size = {1: 8, 5: 4}.get(key & 7) or (varint() if key & 7 == 2 else None)
        if size is None or at + size > end:
            raise ValueError("a broken message")
        value, at = data[at:at + size], at + size
        yield key >> 3, value if key & 7 == 2 else int.from_bytes(value, "little")


def inside(data, *path):
    """The messages at a path of numbers."""
    for number, value in fields(data):
        if number == path[0]:
            if not isinstance(value, bytes):
                raise ValueError("a number where a message belongs")
            yield from inside(value, *path[1:]) if path[1:] else (value,)


def spans(data):
    """(application, status, start, end) of the requests; the application is "" when the trace does not name it."""
    for span in inside(data, 1, 2, 2):          # resource_spans, scope_spans, spans
        start = end = 0
        found = {}
        for number, value in fields(span):
            if number == 7:
                start = value
            elif number == 8:
                end = value
            elif number == 9:
                pair = dict(fields(value))
                if pair.get(1) in (b"unit.application.name", b"http.response.status_code"):
                    found[pair[1]] = dict(fields(pair.get(2, b"")))
        name = found.get(b"unit.application.name", {}).get(1, b"")
        if isinstance(name, bytes) and isinstance(start, int) and isinstance(end, int):
            status = found.get(b"http.response.status_code", {}).get(3, 0)
            yield name.decode(errors="replace"), status, start / 1e9, end / 1e9


# ---------- the count ----------

class Count:
    def __init__(self):
        self.lock, self.slots = threading.Lock(), {}

    def add(self, name, status, start, end, now):
        if not now - WINDOW < end < now + SLOT:
            return
        took = max(0.0, end - start)
        with self.lock:
            self.forget(now)
            slot = self.slots.setdefault((int(end // SLOT), name), {"requests": 0, "errors": 0, "slow": 0, "busy": 0.0, "times": []})
            slot["requests"] += 1
            slot["errors"] += status >= 500
            slot["slow"] += took >= SLOW
            slot["busy"] += took
            if len(slot["times"]) < SAMPLES:
                slot["times"].append(took)

    def forget(self, now):
        for key in [k for k in self.slots if (k[0] + 1) * SLOT <= now - WINDOW]:
            del self.slots[key]

    def site(self, name, now):
        """The last five minutes of one site."""
        with self.lock:
            self.forget(now)
            mine = [(at, slot) for (at, app), slot in self.slots.items() if app == PREFIX + name]
            total = {key: sum(slot[key] for _, slot in mine) for key in ("requests", "errors", "slow")}
            times = [t for _, slot in mine for t in slot["times"]]
            busy = sum(slot["busy"] for at, slot in mine if at * SLOT > now - 60) / 60 / PROCESSES
        found = {"name": name, "weather": [], **total, "usual_ms": round(statistics.median(times) * 1000) if times else None,
                 "busy": min(100, round(busy * 100)) if times else None}
        found["weather"] = judge(found)
        return found


    def unnamed(self, now):
        """Errors of nobody knows which site: FreeUnit 1.37.3 does not name the application of an answer without a body."""
        with self.lock:
            self.forget(now)
            return sum(slot["errors"] for (_, app), slot in self.slots.items() if not app)


def judge(site):
    """The words for one site.  One slow answer is no jam: the first one starts PHP."""
    n = site["requests"]
    if not n:
        return ["nodata"]
    words = ["storm" if site["errors"] >= max(2, n / 10) else "rain"] if site["errors"] else []
    if site["slow"] >= max(2, n / 10):
        words.append("jam")
    if site["busy"] >= 50:
        words.append("wind")
    return words or ["clear"]


# ---------- the words ----------

def many(n, one, few, more):
    word = one if n % 10 == 1 and n % 100 != 11 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else more
    return f"{n} {word}"


def sentence(site):
    n = site["requests"]
    if n is None:
        return f"Сайт {site['name']}: нет данных."
    if not n:
        return f"Сайт {site['name']}: нет данных, за {WINDOW // 60} минут запросов не видно."
    said = [f"{many(n, 'запрос', 'запроса', 'запросов')} за {WINDOW // 60} минут",
            many(site["errors"], "ошибка", "ошибки", "ошибок") if site["errors"] else "ошибок нет"]
    if site["slow"]:
        said.append(many(site["slow"], "медленный", "медленных", "медленных"))
    if "wind" in site["weather"]:
        said.append(f"занят на {site['busy']}%")
    ms = site["usual_ms"]
    said.append(f"обычный ответ {'меньше 1 мс' if ms < 1 else f'{ms} мс' if ms < 1000 else f'{ms / 1000:.1f} с'.replace('.', ',')}")
    return f"Сайт {site['name']}: {', '.join(said)}."


def report(names, count, now, why=""):
    """All of it.  `count` is None when nobody knows, and `why` says the reason."""
    order = list(WORDS)
    sites = [count.site(name, now) if count else
             {"name": name, "weather": ["nodata"], **dict.fromkeys(("requests", "errors", "slow", "usual_ms", "busy"))} for name in names]
    sites.sort(key=lambda s: ([order.index(w) for w in s["weather"]], s["name"]))
    unnamed = count.unnamed(now) if count else None
    seen = {word for site in sites for word in site["weather"]} | ({"rain"} if unnamed else set())
    # Bad weather of one site is that of the town; it is clear only when some site is, and no other has worse.
    words = [w for w in order[:4] if w in seen and not (w == "rain" and "storm" in seen)] or (["clear"] if "clear" in seen else ["nodata"])
    head = "Погода: " + " и ".join([", ".join(WORDS[w] for w in words[:-1]), WORDS[words[-1]]] if words[1:] else [WORDS[words[0]]]) + "."
    more = [why] if why else [sentence(s) for s in sites[:SHOWN]] + (
        [f"И ещё {many(len(sites) - SHOWN, 'сайт', 'сайта', 'сайтов')}."] if len(sites) > SHOWN else []) + (
        [f"Ещё {many(unnamed, 'ошибка', 'ошибки', 'ошибок')} без названия сайта."] if unnamed else [])
    return {"format": "fu-weather/1", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "weather": words,
            "text": " ".join([head, *more]), "seconds": WINDOW, "sites": sites[:SHOWN], "left_out": max(0, len(sites) - SHOWN), "unnamed_errors": unnamed}


# ---------- who asks ----------

def settings(folder):
    """What the town keeps about its sites and this server."""
    try:
        with open(os.path.join(folder, "town.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def look(folder):
    """The weather for the screen of the town, in the shape of `report`; None for a town without sites."""
    town = settings(folder)
    names = list(town.get("sites", {}))
    if not names:
        return None
    if not town.get("weather"):
        return report(names, None, time.time(), "Трассы не собираются.")
    connection = http.client.HTTPConnection("127.0.0.1", town["weather"], timeout=1)
    try:
        connection.request("GET", "/weather?format=json")
        answer = connection.getresponse()
        found = json.loads(answer.read(BODY_MAX))
        if answer.status == 200 and found["format"] == "fu-weather/1":
            return found
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    return report(names, None, time.time(), "Сборщик трасс не отвечает.")


# ---------- the server ----------

class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass                            # a line for each delivery would fill the log

    def answer(self, status, text, kind="text/plain"):
        body = text.encode()
        self.send_response(status)
        for name, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def known(self):
        # Another name that leads here is a page of the internet that tries to reach this computer.
        if re.fullmatch(r"(127\.0\.0\.1|localhost)(:[0-9]+)?", self.headers.get("Host", "")):
            return True
        self.answer(403, "Only for this computer.\n")
        return False

    def do_GET(self):
        if not self.known():
            return
        path, _, query = self.path.partition("?")
        if path != "/weather":
            return self.answer(404, "GET /weather\n")
        found = report(list(settings(self.server.folder).get("sites", {})), self.server.count, time.time())
        if query == "format=json":
            return self.answer(200, json.dumps(found, ensure_ascii=False) + "\n", "application/json")
        self.answer(200, found["text"] + "\n")

    def do_POST(self):
        if not self.known():
            return
        size = self.headers.get("Content-Length", "")
        # A page of the internet cannot send this type without asking first, and nobody answers such a question here.
        if self.path != "/v1/traces" or self.headers.get("Content-Type") != "application/x-protobuf":
            return self.answer(404, "POST /v1/traces\n")
        if not re.fullmatch(r"[0-9]{1,9}", size) or int(size) > BODY_MAX:
            self.close_connection = True
            return self.answer(413, "Too large.\n")
        try:
            found = list(spans(self.rfile.read(int(size))))
        except (ValueError, TypeError, AttributeError):
            return self.answer(400, "Not a trace.\n")
        now = time.time()
        for name, status, start, end in found:
            if name.startswith(PREFIX) or not name and status >= 500:
                self.server.count.add(name, status, start, end, now)
        self.answer(200, "", "application/x-protobuf")


class Server(ThreadingHTTPServer):
    daemon_threads = True


def serve(folder, port):
    """The server in a thread.  Port 0 takes a free one."""
    server = Server(("127.0.0.1", port), Handler)
    server.folder, server.count = folder, Count()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def application(environ, start_response):
    """Nothing leads here: the application is there to hold the server."""
    start_response("404 Not Found", [("Content-Length", "0")])
    return [b""]


if "WEATHER_FOLDER" in os.environ:
    SERVER = serve(os.environ["WEATHER_FOLDER"], int(os.environ["WEATHER_PORT"]))
