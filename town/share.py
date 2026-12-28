"""Open one site of the town to the internet for a limited time, after a yes of its owner.

  share                              what is open, and what happened to the last ones
  share NAME [--minutes 60] [--with ngrok|localtunnel]
  share NAME off                     close it now

Only a site of `site add` can be opened: not the desk, not the screen of a player.  Guests can only
read: nothing but GET and HEAD comes through, and the pages to sign in and to manage are closed.
"""

import json
import os
import shutil
import sys
import time

import board
import sites
import tunnel

PORT = 8270                             # the first door for a tunnel; only the tunnel uses it
DOCKER = "/var/run/docker.sock"
HELP = {"ngrok": "ngrok needs a free account: https://ngrok.com/download, then ngrok config add-authtoken YOUR_TOKEN",
        "localtunnel": "it needs Node.js: npm install -g localtunnel"}
# What guests do not get beside what the site itself keeps closed.
# Nobody can sign in with GET alone; this also keeps the doors out of sight and the slow pages out of reach.
OWNER_ONLY = [r"~(?i)^/+(index\.php/+)?([a-z-]{2,12}/+)?(admin|user|batch)(/|$)", r"~(?i)^/+(update|core/install|core/authorize|wp-login|xmlrpc|wp-cron|wp-signup)\.php",
              r"~(?i)^/+wp-admin(/|$)"]
# A site can take a GET for another method when one of these asks for it.
NOT_READING = [{"method": ["!GET", "!HEAD"]}, {"headers": [{"x-http-method-override": "*"}, {"x-http-method": "*"}, {"authorization": "*"}]},
               {"arguments": [{"_method": "*"}]}]


class Shares:
    def __init__(self, town, control):
        self.town, self.control, self.sites = town, control, sites.Sites(town, control)
        self.folder = town.path("shares")

    def file(self, name, end=".json"):
        return os.path.join(self.folder, name + end)

    def show(self):
        found = board.read(self.folder)
        if not found:
            print("no site was opened to the internet")
        for s in found:
            more = f"{s['url']} until {s['until']}, requests: {'unknown' if s['requests'] is None else s['requests']}" if s["state"] == "open" else s["why"]
            print(f"{s['name']:8} {s['state']}{', ' + more if more else ''}")

    def state(self, name):
        """Its state in the town, "" when it was never open."""
        return next((s for s in board.read(self.folder) if s["name"] == name), {"state": "", "why": ""})

    def open(self, name, kind, minutes):
        if name not in self.sites.sites:
            raise sites.Failed(f"there is no site {name}; only a site of 'site add' can be opened")
        if not 1 <= minutes <= 1440:
            raise sites.Failed("the time is 1 to 1440 minutes")
        if self.state(name)["state"] in ("opening", "open"):
            raise sites.Failed(f"{name} is open already; close it first: share {name} off")
        kind = kind or next((k for k, t in tunnel.KINDS.items() if shutil.which(t.program)), "")
        if not kind or not shutil.which(tunnel.KINDS[kind].program):
            raise sites.Failed("there is no program for a tunnel here. " + (HELP[kind] if kind else "; or ".join(HELP.values())))
        if not sys.stdin.isatty():
            raise sites.Failed("only the owner at a terminal can agree to this")

        site = self.sites.sites[name]
        print(f"This opens the site {name} to everybody on the internet who has the address,\nfor {minutes} minutes, through {kind}. "
              "What they read goes through the computers of that service.\nGuests can only read. The rest of the town stays closed.")
        if os.access(DOCKER, os.W_OK):
            print("Take care: you may use Docker here, and so may a site that somebody breaks into. That is as good as the whole computer.")
        self.sites.start(name)          # with the limits of this version, when the town runs since an older one
        if self.control.page(site["port"], "/", 60) != 200:
            print("Its front page is closed for guests now, so they will see little. Choose another front page in the site first.")
        try:
            agreed = input(f"Open {name} to the internet? Type yes: ").strip().lower() == "yes"
        except (KeyboardInterrupt, EOFError):
            agreed = False
        if not agreed:
            print("\nNothing was opened.")
            return 1

        self.close(name)                # what is left of the last time
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        # A tunnel of a last time that was never seen to end still leads to its old door: leave that one shut.
        port = next(p for p in range(PORT, 65535) if p != self.old_port(name) and self.control.free(p))
        if os.path.exists(self.file(name)):
            os.unlink(self.file(name))
        now = int(time.time())
        share = {"name": name, "type": site["kind"], "tunnel": kind, "port": port, "end": now + minutes * 60,
                 "since": tunnel.stamp(now), "until": tunnel.stamp(now + minutes * 60)}
        with open(os.open(self.file(name, ".consent"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(share, f)
        try:
            self.configure(name, site, port)
            state = self.wait(name, ("open", "failed", "closed"), tunnel.PATIENCE + 10)
        except (RuntimeError, OSError) as why:
            self.close(name)
            raise sites.Failed(str(why)) from None
        except KeyboardInterrupt:
            self.close(name)
            print("\nStopped, and closed again.")
            return 1
        if state["state"] != "open":
            self.close(name)
            raise sites.Failed(f"the tunnel did not open: {state['why'] or 'no answer'}. {HELP[kind]}")
        print(f"\nOpen     {state['url']}\nUntil    {state['until']}\nClose    unitctl town share {name} off")
        return 0

    def configure(self, name, site, port):
        to, app, web = self.town.settings["socket"], "share-" + name, self.sites.web(name)
        self.control.put(to, f"/config/applications/{app}", {
            "type": "python", "path": [os.path.dirname(os.path.abspath(__file__))], "module": "tunnel", "processes": 1,
            "environment": {"SHARE_CONSENT": self.file(name, ".consent"), "SHARE_STATE": self.file(name), "SHARE_PYTHON": sys.executable,
                            "HOME": os.path.expanduser("~"), "PATH": os.environ["PATH"]}})
        self.control.put(to, f"/config/routes/{app}", [
            *({"match": match, "action": {"return": 405}} for match in NOT_READING),
            {"match": {"uri": OWNER_ONLY}, "action": {"return": 404}},
            *sites.routes(site["kind"], web, "site-" + name)])
        # The tunnel says that its guest came by https, and the site makes its links so.
        self.control.put(to, f"/config/listeners/127.0.0.1:{port}", {
            "pass": f"routes/{app}", "forwarded": {"protocol": "X-Forwarded-Proto", "client_ip": "X-Forwarded-For", "source": ["127.0.0.1"]}})

    def old_port(self, name):
        try:
            with open(self.file(name), encoding="utf-8") as f:
                return json.load(f)["port"]
        except FileNotFoundError:
            return None

    def wait(self, name, states, seconds):
        end = time.monotonic() + seconds
        while (state := self.state(name))["state"] not in states and time.monotonic() < end:
            time.sleep(0.2)
        return state

    def close(self, name):
        """Take the application away, and the tunnel goes with it.  Return its last state."""
        to, app = self.town.settings["socket"], "share-" + name
        if os.path.exists(self.file(name, ".consent")):
            os.unlink(self.file(name, ".consent"))
        listeners = self.control.ask(to, "GET", "/config/listeners")[1]
        for address, listener in listeners.items() if isinstance(listeners, dict) else ():
            if isinstance(listener, dict) and listener.get("pass") == f"routes/{app}":
                self.control.ask(to, "DELETE", f"/config/listeners/{address}")
        self.control.ask(to, "DELETE", f"/config/routes/{app}")
        held = self.control.ask(to, "DELETE", f"/config/applications/{app}")[0] == 200
        return self.wait(name, ("closed", "failed"), 10 if held else 0)

    def forget(self, name):
        self.close(name)
        if os.path.exists(self.file(name)):
            os.unlink(self.file(name))

    def off(self, name):
        if name not in self.sites.sites:
            raise sites.Failed(f"there is no site {name}")
        state = self.close(name)
        if state["state"] not in ("closed", "failed", ""):
            raise sites.Failed(f"{name} gets nothing from the internet any more, but its tunnel program did not say that it ended. "
                               f"Look for it: ps ax | grep {tunnel.KINDS[state['tunnel']].program}")
        print(f"{name} is closed")

    def close_all(self):
        for name in self.sites.sites:
            self.close(name)
