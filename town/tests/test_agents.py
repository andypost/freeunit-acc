"""`unitctl town agents`: the choice of Docker, the containers and the door.  No test needs Docker or a model."""

import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agents                                                               # noqa: E402

INFO = {"ServerVersion": "29.1.0", "SecurityOptions": ["name=seccomp,profile=builtin", "name=cgroupns"], "OperatingSystem": "Debian",
        "MemoryLimit": True, "CpuCfsQuota": True, "PidsLimit": True}


class Town:
    def __init__(self, folder):
        self.folder, self.settings = folder, {"port": 1}

    def path(self, *names):
        return os.path.join(self.folder, *names)


def look(compose=0, code=0, **more):
    def docker(*args):
        if args[0] == "info":
            return subprocess.CompletedProcess(args, code, json.dumps({**INFO, **more}), "")
        return subprocess.CompletedProcess(args, compose, "5.1.0\n", "")
    with mock.patch.object(agents, "ask_docker", docker):
        return agents.look()


class Docker(unittest.TestCase):
    def test_ordinary_and_rootless(self):
        self.assertFalse(look()["rootless"])
        self.assertTrue(look(SecurityOptions=["name=seccomp,profile=builtin", "name=rootless"])["rootless"])

    def test_what_is_missing_is_named(self):
        with self.assertRaisesRegex(agents.Failed, "docker-compose-plugin"):
            look(compose=1)
        with self.assertRaisesRegex(agents.Failed, "permission denied"):
            look(code=1, ServerVersion="", ServerErrors=["permission denied"])
        with mock.patch.dict(os.environ, {"PATH": "/nowhere"}), self.assertRaisesRegex(agents.Failed, "works without it"):
            agents.look()

    def test_what_cannot_work_is_refused(self):
        with mock.patch("os.geteuid", return_value=1000):
            agents.usable(look())
            for more in ({"OperatingSystem": "Docker Desktop"}, {"SecurityOptions": ["name=userns"]}):
                with self.assertRaises(agents.Failed):
                    agents.usable(look(**more))
        with mock.patch("os.geteuid", return_value=0), self.assertRaises(agents.Failed):
            agents.usable(look())


class Containers(unittest.TestCase):
    def made(self, model="m", **more):
        return agents.compose_file(Town("/t"), ["agent-1", "agent-2"], look(**more), model, 0.05)["services"]

    def test_a_container_gets_little(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "secret-key"}):
            services = self.made()
        self.assertNotIn("secret-key", json.dumps(services))
        for name, one in services.items():
            self.assertEqual((one["network_mode"], one["read_only"], one["cap_drop"]), ("none", True, ["ALL"]))
            self.assertEqual([v["source"] for v in one["volumes"]], [f"/t/agents/{name}"])
            self.assertNotIn("environment", one)
            self.assertEqual((one["mem_limit"], one["memswap_limit"], one["cpus"]), ("512m", "512m", 0.5))

    def test_the_user_is_the_same_outside(self):
        self.assertEqual(self.made()["agent-1"]["user"], f"{os.getuid()}:{os.getgid()}")
        self.assertEqual(self.made(SecurityOptions=["name=rootless"])["agent-1"]["user"], "0:0")

    def test_no_limit_that_docker_refuses(self):
        one = self.made(MemoryLimit=False, CpuCfsQuota=False, PidsLimit=False)["agent-1"]
        self.assertFalse({"mem_limit", "cpus", "pids_limit"} & set(one))


class Upstream(http.server.BaseHTTPRequestHandler):
    """The desk and the model at once: it writes down what came."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.path, dict(self.headers), body))
        self.send_response(self.server.status)
        self.send_header("Location", "http://127.0.0.1:9/")
        self.end_headers()
        self.wfile.write(b"answer")

    do_GET = do_POST


class Door(unittest.TestCase):
    def setUp(self):
        self.up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        self.up.seen, self.up.status = [], 200
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        port = self.up.server_address[1]
        folder = tempfile.TemporaryDirectory(prefix="door")
        self.path = os.path.join(folder.name, "s")
        model = agents.Model({"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "ANTHROPIC_API_KEY": "real-key"})
        self.door = agents.Door(self.path, "pia", port, "real-code", model)
        for undo in (folder.cleanup, self.up.server_close, self.up.shutdown, self.door.server_close, self.door.shutdown):
            self.addCleanup(undo)

    def ask(self, line, body=b"", **headers):
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(self.path)
            head = {"Content-Length": len(body), **{k.replace("_", "-"): v for k, v in headers.items()}}
            s.sendall(f"{line} HTTP/1.1\r\n".encode() + "".join(f"{k}: {v}\r\n" for k, v in head.items()).encode() + b"\r\n" + body)
            answer = s.makefile("rb").read()
        return int(answer.split()[1]), answer.partition(b"\r\n\r\n")[2]

    def test_the_desk_gets_the_code_and_never_the_key(self):
        self.assertEqual(self.ask("POST /control/bot/desk/step", b"kind=wait", Cookie="other", Origin="http://evil"), (200, b"answer"))
        path, headers, body = self.up.seen[0]
        self.assertEqual((headers["Cookie"], headers["Origin"], body), ("__Secure-resident=real-code", "http://" + headers["Host"], b"kind=wait"))
        self.assertNotIn("real-key", str(headers))

    def test_the_model_gets_the_key_and_never_the_code(self):
        self.assertEqual(self.ask("POST /v1/messages?beta=true", b"{}", X_Api_Key="fake", Authorization="fake", Anthropic_Version="1"), (200, b"answer"))
        headers = {k.lower(): v for k, v in self.up.seen[0][1].items()}
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), ("real-key", "1"))
        self.assertNotIn("authorization", headers)
        self.assertNotIn("real-code", str(headers))

    def test_everything_else_stays_out(self):
        for line in ("GET /control/bot/job/bob?format=json", "GET /control/bot/desk", "POST /control/bot/desk/enter", "GET /v1/models",
                     "POST /v1/messages/../files", "POST http://example.com/v1/messages", "POST /control/bot/desk/note"):
            self.assertEqual(self.ask(line)[0], 403, line)
        self.assertEqual(self.ask("POST /v1/messages", Content_Length=agents.BODY_MAX + 1)[0], 413)
        self.assertEqual(self.up.seen, [])

    def test_the_key_does_not_follow_a_redirect(self):
        self.up.status = 302
        self.assertEqual(self.ask("POST /v1/messages", b"{}")[0], 302)
        self.assertEqual(len(self.up.seen), 1)

    def test_a_key_goes_only_to_https(self):
        with self.assertRaises(agents.Failed):
            agents.Model({"ANTHROPIC_BASE_URL": "http://example.com", "ANTHROPIC_API_KEY": "k"})
        with self.assertRaisesRegex(agents.Failed, "--simple"):
            agents.Model({})


if __name__ == "__main__":
    unittest.main()
