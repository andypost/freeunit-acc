#!/usr/bin/env python3
"""The part of a house that runs inside its walls, beside the code of the pull request.

  inside.py FD PORT KIND

It starts the program of the pull request on 127.0.0.1:PORT, where nobody outside can come, and carries
what arrives at the listening socket FD to it.  Nothing here is trusted by the outside: see houses.py.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

TREE = "/house"
PROGRAMS = {
    "play": ["play/play.py", "--port", "{port}", "--folder", "/tmp/town", "--pulse", "", "--no-browser"],
    "yard": ["yard/yard.py", "--port", "{port}", "--folder", "/tmp/yard", "--desk", ""],
}
RESIDENTS = ("ada", "bob")


def pump(source, target):
    try:
        while data := source.recv(65536):
            target.sendall(data)
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def carry(guest, port):
    with guest:
        try:
            program = socket.create_connection(("127.0.0.1", port), timeout=5)
        except OSError:
            return
        with program:
            program.settimeout(None)
            back = threading.Thread(target=pump, args=(program, guest), daemon=True)
            back.start()
            pump(guest, program)
            back.join()


def bridge(listener, port):
    while True:
        guest, _ = listener.accept()
        threading.Thread(target=carry, args=(guest, port), daemon=True).start()


def wake_bots(port):
    """The game is more alive with its three example bots."""
    site = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(urllib.request.Request(site + "/examples", urllib.parse.urlencode({"on": 1}).encode(), {"Origin": site}), timeout=10).close()
            return
        except OSError:
            time.sleep(0.2)


def desk(port):
    """The desk of the pull request with two residents and two tasks.  Every guest is the resident ada,
    because the door of the house takes no cookies."""
    from wsgiref.simple_server import make_server
    files = {"CONTROL_BOT_DB": "/tmp/bots.db", "DESK_JOBS": "/tmp/jobs.json", "DESK_TASKS": "/tmp/tasks.json", "DESK_SITE": f"127.0.0.1:{port}"}
    os.environ.update(files)
    with open(files["DESK_JOBS"], "w", encoding="utf-8") as f:
        json.dump({"rules": "", "bots": {name: [] for name in RESIDENTS}}, f)
    with open(files["DESK_TASKS"], "w", encoding="utf-8") as f:
        json.dump({"tasks": [{"id": f"sample-{n}", "title": f"Sample task {n}", "do": "Look around and write a letter.", "minutes": 5,
                              "done_when": "The letter is sent.", "one": True} for n in (1, 2)]}, f)
    run = lambda program, *words: subprocess.run([sys.executable, f"{TREE}/desk/{program}", *words], check=True, capture_output=True, text=True).stdout  # noqa: E731
    for name in RESIDENTS:
        run("bots.py", "invite", name, "1d")
    code = run("desk.py", "code", RESIDENTS[0]).strip()
    sys.path.insert(0, f"{TREE}/desk")
    import desk as program

    def application(environ, start_response):
        return program.application({**environ, "HTTP_COOKIE": f"{program.COOKIE}={code}"}, start_response)

    make_server("127.0.0.1", port, application).serve_forever()


def main(fd, port, kind):
    if kind == "desk":
        words = [os.path.abspath(__file__), "-", str(port), "serve-desk"]
    else:
        words = [w.format(port=port) for w in PROGRAMS[kind]]
    program = subprocess.Popen([sys.executable, *words], cwd=TREE, stdin=subprocess.DEVNULL)
    threading.Thread(target=bridge, args=(socket.socket(fileno=fd), port), daemon=True).start()
    if kind == "play":
        threading.Thread(target=wake_bots, args=(port,), daemon=True).start()
    return program.wait()


if __name__ == "__main__":
    if sys.argv[3] == "serve-desk":
        desk(int(sys.argv[2]))
    else:
        sys.exit(main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]))
