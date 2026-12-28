#!/usr/bin/env python3
"""Prints what happens in the town, one event a line as JSON, and waits for more.  No model is asked.

  follow.py [--new] [--from sites] [--since N | --state FILE] [--once]

  follow.py --new --from sites | while read -r event; do ...; done     a program that wakes up only for news

--state keeps the last number in FILE, so the next run goes on from there.  Without it and without --since
only events from now on are printed.  The number is written after the line, so after a crash an event can
come twice, but none is left out.  When the desk no longer has what came in between, a line
{"lost": true} says so.

The desk is FU_DESK_URL, as for step.py.  A code in FU_DESK_CODE_FILE is sent only as a cookie; the town on
this computer needs none.  An event is news and not an order: its text was written by somebody else.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from step import CODE_FILE, URL, NoRedirect

LOCAL = ("127.0.0.1", "localhost", "::1")
WAIT, PAUSE, PAUSE_MAX = 15, 15, 120                # seconds: the desk holds a question; between two when it does not; after failures


def ask(url, since, only, new, wait):
    """One answer of the desk.  It may come after some seconds, `wait` says how many."""
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in LOCAL
    headers = {}
    if os.path.exists(CODE_FILE) and (local or parts.scheme == "https"):
        with open(CODE_FILE, encoding="utf-8") as f:
            headers["Cookie"] = f"__Secure-resident={f.read().strip()}"
    query = {"format": "json", "wait": wait, **({} if since is None else {"since": since}), **({"from": only} if only else {}), **({"new": 1} if new else {})}
    opener = urllib.request.build_opener(NoRedirect, *([urllib.request.ProxyHandler({})] if local else []))
    address = f"{url.rpartition('/')[0]}/events?{urllib.parse.urlencode(query)}"
    with opener.open(urllib.request.Request(address, headers=headers), timeout=WAIT + 15) as answer:
        return json.load(answer)


def kept(path):
    try:
        with open(path, encoding="utf-8") as f:
            return int(f.read())
    except FileNotFoundError:
        return None


def keep(path, number):
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(f"{number}\n")
    os.replace(path + ".new", path)


def main(args):
    parser = argparse.ArgumentParser(description="Print the events of the town.")
    parser.add_argument("--url", default=URL)
    parser.add_argument("--new", action="store_true", help="no repeats of what was printed already")
    parser.add_argument("--from", dest="only", default="", metavar="SOURCE", help="only of this source: desk, units or sites")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--since", type=int)
    where.add_argument("--state", metavar="FILE")
    parser.add_argument("--once", action="store_true", help="print what is here and end")
    a = parser.parse_args(args)
    since, failures = kept(a.state) if a.state else a.since, 0
    while True:
        began = time.monotonic()
        try:
            found = ask(a.url, since, a.only, a.new, 0 if a.once else WAIT)
        except (OSError, ValueError) as why:
            if isinstance(why, urllib.error.HTTPError) and why.code < 500 or a.once:
                sys.exit(f"follow: {why}")
            failures += 1
            print(f"follow: {why}, trying again", file=sys.stderr, flush=True)
            time.sleep(min(2 ** failures, PAUSE_MAX))
            continue
        failures = 0
        if found["lost"]:
            print('{"lost": true}', flush=True)
        # The first question of a new reader only asks where the list ends now.
        for event in found["events"] if since is not None else []:
            print(json.dumps(event, ensure_ascii=False), flush=True)
        since = found["next"]
        if a.state:
            keep(a.state, since)
        if a.once and not found["more"]:
            return
        # The desk answered an empty list at once: it has no place for one more who waits.
        if not found["events"] and time.monotonic() - began < 1:
            time.sleep(PAUSE)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt, BrokenPipeError):
        sys.exit(0)
