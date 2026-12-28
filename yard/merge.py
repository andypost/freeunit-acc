"""The way of a pull request to the merge: CI, Astra and dsh, all clean on one and the same head.

The rule lives in one place, `tools/merge-ready` of freeunit-harness.  The yard shows its answers, one file for
each pull request, and never says "ready" by itself.  It only takes trust away: an answer for an older head or
from an hour ago is out of date, and a YES that GitHub contradicts by now is shown as waiting.
"""

import calendar
import json
import os
import subprocess
import sys
import time

FORMAT = "fu-merge/1"
SIZE_MAX, OLD = 100_000, 3600                       # bytes of one answer; seconds after which a YES is no longer one
NEEDED = ("ci", "astra", "dsh")
ANSWERS = ("YES", "NO", "WAITING")
STATES = ("clean", "open", "waiting")
LEVELS = ("blocker", "important", "minor")


def text(value, size):
    return " ".join(value.split())[:size] if isinstance(value, str) else ""


def number(value):
    return value if type(value) is int and value >= 0 else 0


class Answers:
    """A folder with the answers.  With a tool the yard asks for them itself."""

    def __init__(self, folder, tool=None, clone=None):
        self.folder, self.tool, self.clone = folder, tool, clone
        os.makedirs(folder, exist_ok=True)

    def ask(self, items):
        """Ask the script about these pull requests.  No answer takes the old one away: it could be a YES that no longer holds."""
        for item in items if self.tool else ():
            repo, _, n = item.partition("#")
            path = os.path.join(self.folder, item.replace("/", "_").replace("#", "_") + ".json")
            command = [self.tool, n, "--repo", repo, "--json"] + (["--git", self.clone] if self.clone else [])
            try:
                run = subprocess.run(command, capture_output=True, timeout=300, stdin=subprocess.DEVNULL)
                good, why = run.returncode in (0, 1, 2), run.stderr.decode(errors="replace").strip()[-300:]
            except (OSError, subprocess.TimeoutExpired) as error:
                good, why = False, repr(error)
            if good:
                with open(path + ".new", "wb") as f:
                    f.write(run.stdout)
                os.replace(path + ".new", path)
            else:
                print(f"yard: merge-ready {item}: {why}", file=sys.stderr)
                if os.path.exists(path):
                    os.remove(path)

    def read(self):
        """{pull request: its answer} and the number of files that cannot be read."""
        found, bad = {}, 0
        for name in sorted(os.listdir(self.folder)):
            if not name.endswith(".json"):
                continue
            path = os.path.join(self.folder, name)
            try:
                if os.path.getsize(path) > SIZE_MAX:
                    raise ValueError("too large")
                with open(path, encoding="utf-8") as f:
                    document = json.load(f)
                if document["format"] != FORMAT:
                    raise ValueError("another format")
                at = calendar.timegm(time.strptime(document["at"], "%Y-%m-%dT%H:%M:%SZ"))
                for p in [one(p, at) for p in document["prs"]]:
                    if p["pr"] not in found or found[p["pr"]]["at"] < at:
                        found[p["pr"]] = p
            except FileNotFoundError:
                pass                                # taken away between the list and the look
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                bad += 1
        return found, bad


def one(p, at):
    """One answer with known words only."""
    if p["answer"] not in ANSWERS or not isinstance(p["pr"], str) or not isinstance(p["head"], str) or not p["head"]:
        raise ValueError("another shape")
    checks = {}
    for c in p["checks"]:
        counts = c.get("open")
        checks[text(c["id"], 20)] = {"state": c["state"] if c["state"] in STATES else "waiting", "text": text(c.get("text"), 200), "head": str(c.get("head") or ""),
                                     "carried": c.get("carried") is True, "open": {k: number(counts.get(k)) for k in LEVELS} if counts else None,
                                     "waived": number(c.get("waived"))}
    waivers = [{"from": text(w["from"], 20), "count": number(w["count"]), "by": text(w.get("by"), 40), "why": text(w.get("why"), 200)} for w in p.get("waivers", [])]
    return {"pr": p["pr"], "head": p["head"], "at": at, "answer": p["answer"], "checks": checks, "waivers": waivers}


def way(house, answer):
    """The way of one pull request as it stands on GitHub now.

    answer: YES, NO, WAITING, or None when there is none.  A check is clean, open, waiting or old."""
    if answer is None:
        return {"answer": None, "why": "none", "at": None, "checks": [], "waivers": []}
    moved = answer["head"] != house["head"]
    checks = []
    for id_ in dict.fromkeys((*NEEDED, *answer["checks"])):
        c = answer["checks"].get(id_, {"state": "waiting", "text": "", "head": "", "carried": False, "open": None, "waived": 0})
        old = c["state"] != "waiting" and (moved or c["head"] != house["head"] and not (c["carried"] and id_ != "ci"))
        checks.append({"id": id_, **c, "state": "old" if old else c["state"], "carried": c["carried"] and not old})
    said, why = answer["answer"], "said"
    if moved:
        said, why = "WAITING", "moved"
    elif said == "YES" and any(c["state"] != "clean" for c in checks):
        said, why = "WAITING", "unclear"            # the answer does not agree with itself
    elif said == "YES" and (house["ci"] != "green" or house["conflict"]):
        said, why = "WAITING", "github"
    elif said == "YES" and time.time() - answer["at"] > OLD:
        said, why = "WAITING", "late"
    return {"answer": said, "why": why, "at": answer["at"], "checks": checks, "waivers": answer["waivers"]}
