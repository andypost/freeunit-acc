"""The first process in the container: leads a local port to the door of the host, then is the resident play/bot.py.

  inside.py NAME [MODEL BUDGET]

The container has no network and no secrets.  The door (../agents.py) adds the code of the bot and the key of the model.
"""

import os
import socket
import sys
import threading
from socketserver import BaseRequestHandler, ThreadingTCPServer

import bot

DOOR = "/door/door.sock"


def pump(source, target):
    try:
        while part := source.recv(65536):
            target.sendall(part)
    except OSError:
        pass


class Relay(BaseRequestHandler):
    def handle(self):
        with socket.socket(socket.AF_UNIX) as door:
            door.connect(DOOR)
            threading.Thread(target=pump, args=(self.request, door), daemon=True).start()
            pump(door, self.request)


class Server(ThreadingTCPServer):
    daemon_threads = True


if __name__ == "__main__":
    name, *model = sys.argv[1:]
    server = Server(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://127.0.0.1:{server.server_address[1]}"
    os.environ.update(ANTHROPIC_BASE_URL=here, ANTHROPIC_API_KEY="at-the-door")
    with open("/tmp/code", "w", encoding="utf-8") as f:
        f.write("at-the-door")
    bot.main([name, "--url", here + "/control/bot/desk", "--code-file", "/tmp/code",
              *(["--run", f"python3 /agent/ask.py {model[0]} {model[1]}"] if model else [])])
