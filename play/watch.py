"""Looks at the sites of this town now and then.  What changed becomes an event: desk/events.py."""

import http.client
import json
import os
import sys
import threading
import time

EVERY, AGAIN, PATIENCE = 30, 2, 10                  # seconds between two looks; before a bad answer is believed; for one answer
PAGES = {"drupal": "/user/login"}                   # a page that everybody may open, as KINDS in town/sites.py; else "/"


def ask(port, path):
    """(state, kind) of one site: the state as in fu-map/1, the kind is the status of a bad answer."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=PATIENCE)
    try:
        connection.request("HEAD", path)
        status = connection.getresponse().status
        return ("works", "") if status < 500 else ("trouble", str(status))
    except TimeoutError:
        return "trouble", "timeout"
    except (OSError, http.client.HTTPException):
        return "off", ""
    finally:
        connection.close()


def there(folder):
    """The sites in the town.json of this folder, without asking them.  A town without FreeUnit has none."""
    try:
        with open(os.path.join(folder, "town.json"), encoding="utf-8") as f:
            return json.load(f).get("sites", {})
    except FileNotFoundError:
        return {}


def sites(folder, took=None):
    """The state of every site.  took gets the microseconds that a good first answer needed."""
    found = {}
    for name, site in there(folder).items():
        path = PAGES.get(site["kind"], "/")
        begin = time.monotonic()
        found[name] = ask(site["port"], path)
        if took is not None and found[name][0] == "works":
            took[name] = int((time.monotonic() - begin) * 1e6)
        if found[name][0] != "works":               # one slow moment is no news
            time.sleep(AGAIN)
            found[name] = ask(site["port"], path)
    return found


def keep(look, every=EVERY):
    """Call look() again and again beside the server.  A look that fails does not end it."""
    def run():
        while True:
            try:
                look()
            except Exception as why:                # the next look may go well, and the town goes on without this one
                print(f"watch: {why!r}", file=sys.stderr, flush=True)
            time.sleep(every)
    threading.Thread(target=run, daemon=True).start()
