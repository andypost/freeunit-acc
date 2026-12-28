"""Who asks: the code or the key in the cookie."""

import time
from contextlib import closing

import bots
from office import conf


def by_code(db, code):
    """Return the bot of this code, or None."""
    if not code.startswith(conf.CODE):
        return None
    bot = db.execute("SELECT contributors.* FROM contributors JOIN codes USING (invite) WHERE code = ? AND final_end > ?",
                     (bots.digest(code), int(time.time()))).fetchone()
    return None if bot is None or bots.shut(db, bot) else bot


def cookie_of(environ):
    """The last one: a browser sends a former cookie, which was only for the desk, before the one with the wider path."""
    found = ""
    for part in environ.get("HTTP_COOKIE", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == conf.COOKIE:
            found = value
    return found


def signed_in(environ):
    """The name of the resident with this code or key, or ""."""
    secret = cookie_of(environ)
    if not secret:
        return ""
    with closing(bots.database()) as auth:
        try:
            bot = by_code(auth, secret) or bots.sign_in(auth, secret)[0]
            return bot["name"] if bot else ""
        finally:
            auth.execute("COMMIT")


def cookie(new):
    end = time.strptime(new["key_end"], "%Y-%m-%dT%H:%M:%SZ")
    return ("Set-Cookie", f"{conf.COOKIE}={new['key']}; Path={conf.WIDE}; Secure; HttpOnly; SameSite=Strict; "
                          f"Expires={time.strftime('%a, %d %b %Y %H:%M:%S GMT', end)}")
