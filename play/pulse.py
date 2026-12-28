"""What another town says about its bots: the pulse.  It is only read, nothing is sent there.

The source is the open board of a desk, format fu-town/1 (/control/bot/town.json).  It says who holds which
task, not who is connected, so the page does not claim that somebody is free or away.  A desk that has the
format fu-pulse/1 says that too.
"""

import json
import sys
import threading
import time
import urllib.request

STATES = ("works", "thinks", "long", "gone", "waits", "free", "limit", "nodata")      # of fu-pulse/1
EVERY, OLD = 30, 180                                # seconds between two looks; after this the last answer is no news
SIZE_MAX = 100_000


def read(url):
    """The bots of the town, each with one state and the task it belongs to.  ValueError if it is something else."""
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "fu-play"}), timeout=10) as answer:
        body = answer.read(SIZE_MAX + 1)
    if len(body) > SIZE_MAX:
        raise ValueError("too large")
    try:
        town = json.loads(body)
        if town["format"] == "fu-pulse/1":
            return [{"name": str(b["name"]), "state": b["state"] if b["state"] in STATES else "nodata", "task": str(b.get("title") or "")}
                    for b in town["bots"]]
        if town["format"] != "fu-town/1":
            raise ValueError("another format")
        found = []
        for b in town["bots"]:
            hand = {h["state"]: str(h["title"]) for h in reversed(b["hand"])}
            state = next((s for s in ("taken", "asked", "sent") if s in hand), "none")
            found.append({"name": str(b["name"]), "state": state, "task": hand.get(state, "")})
        return found
    except (KeyError, TypeError, AttributeError) as why:
        raise ValueError(f"another shape: {why!r}") from None


class Pulse:
    """The last answer.  A page never waits for the other town: it shows what is here and asks for news."""

    def __init__(self, url):
        self.url, self.bots, self.at, self.asked = url, [], 0, float("-inf")
        self.lock = threading.Lock()

    def look(self):
        try:
            self.bots, self.at = read(self.url), time.time()
        except (OSError, ValueError) as why:
            print(f"pulse: {self.url}: {why}", file=sys.stderr)

    def now(self):
        """None: switched off.  Else the time of the answer and the bots, or no bots when there is no fresh answer."""
        if not self.url:
            return None
        with self.lock:
            due = time.monotonic() - self.asked >= EVERY
            if due:
                self.asked = time.monotonic()
        if due:
            threading.Thread(target=self.look, daemon=True).start()
        fresh = time.time() - self.at < OLD
        return {"known": fresh, "at": int(self.at) or None, "bots": self.bots if fresh else []}
