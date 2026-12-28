#!/usr/bin/env python3
"""A stand-in for Groq and OpenRouter on this computer: no key, no account and no internet.

  python3 play/tests/stand_in.py [PORT]      then: FU_THINK_URL=http://127.0.0.1:PORT FU_BOT_ENV=FU_THINK_URL python3 play/play.py

It takes the made-up keys below, answers `left` requests and then says that the limit is used up for `wait` seconds.
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEYS = {"groq": "gsk_" + "standinstandin" * 2, "openrouter": "sk-or-v1-" + "standin-" * 4}


class StandIn(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0, left=3, wait=5):
        super().__init__(("127.0.0.1", port), Handler)
        self.left, self.wait, self.until, self.a_day = left, wait, 0, 100
        self.status, self.finish, self.cost, self.busy = 200, "stop", 0, set()      # what a test changes
        self.asked, self.lock = [], threading.Lock()

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args):
        self.shutdown()
        self.server_close()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def send(self, status, answer, **headers):
        body = json.dumps(answer).encode()
        self.send_response(status)
        for name, value in {**headers, "Content-Length": len(body)}.items():
            self.send_header(name.replace("_", "-"), str(value))
        self.end_headers()
        self.wfile.write(body)

    def service(self):
        """Whose key it is, or None after a 401 that repeats the key, as a careless service could."""
        key = self.headers.get("Authorization", "").removeprefix("Bearer ")
        for name, good in KEYS.items():
            if key == good:
                return name
        return self.send(401, {"error": {"code": 401, "message": f"No such key: {key}"}})

    def do_GET(self):
        s = self.server
        if self.service() and self.path == "/key":
            self.send(200, {"data": {"free_model_daily_requests": {"used": 50 - s.left, "limit": 50, "remaining": s.left}}})

    def do_POST(self):
        s, form = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        service = self.service()
        if not service:
            return
        with s.lock:
            s.asked.append(form)
            if s.until and time.time() >= s.until:
                s.left, s.until = 100, 0
            if form["model"] in s.busy:
                return self.send(429, {"error": {"code": 429, "metadata": {"provider_name": "Someone", "limit_source": "upstream_provider_shared_pool"}}})
            if s.status != 200:
                return self.send(s.status, {"error": {"code": s.status}})
            if s.left <= 0:
                s.until = s.until or time.time() + s.wait
                return self.send(429, {"error": {"code": 429, "message": "Rate limit exceeded"}}, **(
                    {"Retry_After": s.wait} if service == "groq" else {"X_RateLimit_Reset": int(s.until * 1000)}))
            s.left -= 1
        words = "Порт занят\nЭту дверь уже заняла другая программа. Выберите дверь с другим номером."
        self.send(200, {"choices": [{"message": {"content": words}, "finish_reason": s.finish}], "usage": {"cost": s.cost}},
                  **({"x_ratelimit_limit_requests": s.a_day} if service == "groq" else {}))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = StandIn(int(sys.argv[1]) if sys.argv[1:] else 8399, wait=60)
    print(f"{server.url}\n" + "\n".join(f"{name}: {key}" for name, key in KEYS.items()), flush=True)
    server.serve_forever()
