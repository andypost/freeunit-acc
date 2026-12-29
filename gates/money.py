"""The key of the owner, and the limit of the day that all units of a town share (docs/spend.md).

The desk of the town counts the money.  Without a place from it no model is asked, also when it does not answer: then the
items that need a unit wait, and everything else at the gate goes on.
"""

import json
import os
import urllib.parse

MOST = 0.003                                            # dollars; what one question can cost at the dearest price of gate.json


class Wait(Exception):
    """No model may be asked until `until`; None: the desk does not answer, try again soon."""

    def __init__(self, why, until=None):
        super().__init__(why)
        self.until = until


def key(path="", service="openrouter"):
    """The key of the service: the environment, a file with the key alone, or the auth.json of pi."""
    if found := os.environ.get(service.upper() + "_API_KEY"):
        return found
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
    except OSError:
        return ""
    if not text.startswith("{"):                        # one key alone; those of OpenRouter tell what they are
        return text if text.startswith("sk-or-") == (service == "openrouter") else ""
    try:
        found = json.loads(text)[service]["key"]
    except (ValueError, KeyError, TypeError):
        return ""
    # pi may also keep "!command" or the name of a variable there; no command is run here
    return "" if not isinstance(found, str) or found.startswith("!") else os.environ.get(found.strip("${}"), "" if found.startswith("$") else found)


def service_of(path, services, wanted=""):
    """What the owner chose, else the first of gate.json that has a key."""
    return wanted or next((s for s in services if key(path, s)), list(services)[0])


def unit_of(name):
    return "gate-" + name


def code_file(town, name):
    return os.path.join(town, "codes", unit_of(name))


def desk_of(town, url, name):
    """The desk as this gate, or None without its code.  play/bot.py knows how to speak with it."""
    import bot
    try:
        with open(code_file(town, name), encoding="utf-8") as f:
            return bot.Desk(url.rstrip("/") + "/control/bot/desk", f.read().strip(), unit_of(name))
    except OSError:
        return None


def join(town, url, names):
    """Give each gate a name and a code in the town, as the button of the player's page does."""
    import bot
    site = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))
    for name in names:
        if not os.path.exists(code_file(town, name)):
            bot.Desk(site, "", unit_of(name)).post("bots", name=unit_of(name), how="terminal")
        print(f"{unit_of(name)}: {'код есть' if os.path.exists(code_file(town, name)) else 'кода нет, город его не выдал'}")


class Place:
    """with Place(desk, model): one question, or one run of the suite.  Set `cost` before the end."""

    def __init__(self, desk, model, most=MOST, minutes=5):
        self.desk, self.model, self.most, self.minutes, self.cost, self.asked = desk, model, most, minutes, None, False

    def say(self, **form):
        import bot
        try:
            found = self.desk.spend(**form)
        except bot.NoPlace as why:
            raise Wait("no money for today" if why.why == "day" else "another program has the place", why.until) from None
        except (OSError, ValueError, SystemExit, bot.Refused) as why:       # SystemExit: the code is not known there
            raise Wait(f"the desk gave no place: {type(why).__name__}") from None
        if not found:                                   # an older desk without a limit
            raise Wait("the desk counts no money")
        return found

    def __enter__(self):
        self.number = self.say(model=self.model, most="0" if self.model.endswith(":free") else f"{self.most:.6f}", minutes=str(self.minutes))["place"]
        return self

    def __exit__(self, *_):
        told = {"unused": "1"} if not self.asked else {} if self.cost is None else {"cost": f"{self.cost:.6f}"}
        try:
            self.say(place=str(self.number), end="1", **told)
        except Wait:                                    # the place ends by itself and counts as expected
            pass
