#!/usr/bin/env python3
"""Invitations for people: who invited whom, the level of each person, letters to the owner.

FreeUnit runs this file as a WSGI application at /friends/.  Root runs it on the
server:

  town-friends owner        prints a link that signs the owner in; one use, one hour
  town-friends list         people, levels, ends
  town-friends off|on       the switch for all invitations, the same as on the page
  town-friends signout      signs the owner out on every device: for a lost phone
  town-friends close N      ends the access of person N

The owner's page also holds the bots of the desk: it invites them, stops them and
takes them away with the functions of desk/bots.py, on the same auth.db.

The database holds only hashes of links, codes and sign-ins.  A secret stands
after "#" in a link, so it reaches neither a log nor a link preview.
"""

import hashlib
import html
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[1:1] = [HERE, os.path.join(HERE, "..", "desk")]     # bots.py: beside this file, or in the desk of the repository
import bots  # noqa: E402

DB = os.environ.get("FRIENDS_DB", "/var/lib/control-bot/friends.db")
SITE = os.environ.get("FRIENDS_SITE", "https://freeunit.andypost.dev")
HOME = "/friends/"
COOKIE = "__Secure-friend"
MINUTE, HOUR, DAY = 60, 3600, 86400
LINK_LIFE = 7 * DAY
CODE_LIFE = 2 * MINUTE                  # a QR code; the inviter then has as long again to confirm
ACCESS = {"invited": 90 * DAY, "trusted": 365 * DAY, "owner": 3650 * DAY}
PLACES = 2                              # people that one trusted person answers for at a time
OWNER_IDLE = 30 * DAY                  # the owner's sign-in ends after this time without a visit
LINKS_MAX = 20                          # unused links of the owner
BACK_LIFE = DAY                         # a new link to an account that exists
BACK_MAX = 3                            # new links that an inviter may make for one person in 30 days
LETTERS_DAY = {"invited": 5, "trusted": 20, "owner": 500}
TEXT_MAX, NAME_MAX, BODY_MAX = 2000, 40, 30_000
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
FILES = {"friends.js": "text/javascript", "qrcode.js": "text/javascript", "friends.css": "text/css"}

WORDS = {
    "ru": {
        "title": "Друзья города", "enter": "Войти", "code": "Код приглашения",
        "door": "Сюда входят по приглашению. Откройте ссылку, которую вам прислали, или введите код с экрана друга.",
        "have": "У вас есть приглашение. Нажмите «Войти», ссылка сработает один раз.",
        "bad": "Это приглашение не работает: оно уже использовано, отозвано или его время вышло. Попросите новое.",
        "off": "Приглашения сейчас выключены. Попробуйте позже или спросите того, кто вас позвал.",
        "number": "Ваше число", "tell": "Покажите его тому, кто вас позвал. Вход откроется, когда он подтвердит.",
        "refused": "Вход не подтвердили. Попросите новый код.", "refresh": "Обновить",
        "hello": "Здравствуйте", "name": "Ваше имя в городе", "save": "Сохранить",
        "town": "Гулять по городу", "until": "Доступ до", "paused": "Ваш доступ на паузе. Если это ошибка, напишите тому, кто вас пригласил.",
        "letters": "Письма", "write": "Письмо Andy", "send": "Отправить", "me": "Вы",
        "limit": "На сегодня писем достаточно, продолжим завтра.",
        "device": "Войти с другого устройства", "leave": "Выйти на этом устройстве",
        "erase": "Удалить меня", "erase_sure": "Да, стереть имя, письма и вход",
        "level_invited": "приглашённый", "level_trusted": "доверенный", "level_owner": "владелец",
        "invite": "Пригласить", "link": "Создать ссылку", "qr": "Показать QR-код",
        "places": "Свободных мест", "closed_now": "Приглашения сейчас выключены.",
        "link_ready": "Ссылка готова. Она на один вход и живёт 7 дней. Отправьте её лично: кто первым войдёт, тот и гость. Второй раз мы её не покажем.",
        "copy": "Скопировать", "scan": "Пусть гость наведёт телефон на код и нажмёт «Войти». Код живёт 2 минуты.",
        "scan_device": "Наведите на код новое устройство или введите там эти буквы. Код живёт 2 минуты.",
        "same": "На другом экране то же число?", "yes": "Да, это мой гость", "yes_device": "Да, это я", "no": "Нет",
        "sent": "Ваши приглашения", "joined": "подключился", "not_opened": "не открыта, ждёт до",
        "ran_out": "срок вышел", "taken_back": "отозвана", "knocking": "ждёт вашего «да»",
        "last": "был", "never": "ещё не заходил", "was": "раньше",
        "yours": "Кого вы пригласили", "reissue": "Новая ссылка для входа",
        "reissue_about": "Если гость потерял вход, сделайте новую ссылку и отправьте её лично. Аккаунт и письма останутся. Кто откроет ссылку, тот и войдёт в этот аккаунт и увидит его письма.",
        "back_ready": "Ссылка на тот же аккаунт готова. Она на один вход и живёт сутки. Отправьте её лично. Когда по ней войдут, прежние входы гостя погаснут. Второй раз мы её не покажем.",
        "reissued": "Вам выдавали новую ссылку для входа, вход по ней",
        "back_expired": "Срок доступа вышел, продлить его может только Andy.",
        "back_many": "Новые ссылки для этого гостя на этот месяц кончились. Напишите Andy.",
        "back_closed": "Сейчас новую ссылку этому гостю сделать нельзя. Напишите Andy.",
        "branch": "Ваша ветка", "came": "Вас позвали", "bot": "бот", "stopped": "остановлен",
        "everywhere": "Выйти на всех устройствах",
        "back": "Назад", "unused": "Неиспользованные ссылки", "revoke": "Отозвать", "guests": "Ваши гости",
        "full": "Сейчас свободных мест нет.", "type": "Адрес",
    },
    "en": {
        "title": "Friends of the town", "enter": "Come in", "code": "Invitation code",
        "door": "You need an invitation to come in. Open the link that you got, or type the code from your friend's screen.",
        "have": "You have an invitation. Press \"Come in\", the link works once.",
        "bad": "This invitation does not work: it was used, taken back, or its time is over. Ask for a new one.",
        "off": "Invitations are switched off now. Try later, or ask the person who invited you.",
        "number": "Your number", "tell": "Show it to the person who invited you. The door opens when they confirm it.",
        "refused": "The entry was not confirmed. Ask for a new code.", "refresh": "Refresh",
        "hello": "Hello", "name": "Your name in the town", "save": "Save",
        "town": "Walk through the town", "until": "Access until", "paused": "Your access is paused. If this is a mistake, write to the person who invited you.",
        "letters": "Letters", "write": "A letter to Andy", "send": "Send", "me": "You",
        "limit": "That is enough letters for today, let us go on tomorrow.",
        "device": "Sign in on another device", "leave": "Sign out on this device",
        "erase": "Delete me", "erase_sure": "Yes, erase my name, letters and sign-in",
        "level_invited": "invited", "level_trusted": "trusted", "level_owner": "owner",
        "invite": "Invite", "link": "Make a link", "qr": "Show a QR code",
        "places": "Free places", "closed_now": "Invitations are switched off now.",
        "link_ready": "The link is ready. It works once and lives 7 days. Send it in person: whoever comes in first is the guest. We do not show it again.",
        "copy": "Copy", "scan": "Your guest points a phone at the code and presses \"Come in\". The code lives 2 minutes.",
        "scan_device": "Point the new device at the code, or type these letters there. The code lives 2 minutes.",
        "same": "Is the same number on the other screen?", "yes": "Yes, this is my guest", "yes_device": "Yes, this is me", "no": "No",
        "sent": "Your invitations", "joined": "came in", "not_opened": "not opened, waits until",
        "ran_out": "ran out", "taken_back": "taken back", "knocking": "waits for your yes",
        "last": "seen", "never": "never came", "was": "was",
        "yours": "People you invited", "reissue": "New sign-in link",
        "reissue_about": "If your guest lost the sign-in, make a new link and send it in person. The account and its letters stay. Whoever opens the link gets into this account and sees its letters.",
        "back_ready": "A link to the same account is ready. It works once and lives one day. Send it in person. When somebody comes in by it, the earlier sign-ins of the guest end. We do not show it again.",
        "reissued": "A new sign-in link was made for you and used on",
        "back_expired": "The access has ended, only Andy can renew it.",
        "back_many": "There are no more new links for this guest this month. Write to Andy.",
        "back_closed": "A new link for this guest cannot be made now. Write to Andy.",
        "branch": "Your branch", "came": "You were invited by", "bot": "bot", "stopped": "stopped",
        "everywhere": "Sign out on every device",
        "back": "Back", "unused": "Unused links", "revoke": "Take back", "guests": "Your guests",
        "full": "There is no free place now.", "type": "Address",
    },
}


class Refused(Exception):
    """The request asks for something that this person may not do."""


def now():
    return int(time.time())


def digest(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def day(seconds):
    return time.strftime("%d.%m.%Y", time.gmtime(seconds))


def database():
    db = sqlite3.connect(DB, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS people (
        id INTEGER PRIMARY KEY AUTOINCREMENT, inviter INTEGER, name TEXT NOT NULL DEFAULT '',
        level TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open', made INTEGER NOT NULL, end INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS invites (
        id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT NOT NULL UNIQUE, person INTEGER NOT NULL, kind TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'new', end INTEGER NOT NULL, number TEXT)""")
    if "back" not in [c["name"] for c in db.execute("PRAGMA table_info(invites)")]:
        db.execute("ALTER TABLE invites ADD COLUMN back INTEGER")
    if "became" not in [c["name"] for c in db.execute("PRAGMA table_info(invites)")]:
        db.execute("ALTER TABLE invites ADD COLUMN became INTEGER")    # the person that a link or QR code brought in
    for column, kind in (("seen", "INTEGER"), ("prev", "TEXT")):       # last visit; the name before this one
        if column not in [c["name"] for c in db.execute("PRAGMA table_info(people)")]:
            db.execute(f"ALTER TABLE people ADD COLUMN {column} {kind}")
    db.execute("""CREATE TABLE IF NOT EXISTS sessions (
        hash TEXT PRIMARY KEY, person INTEGER, invite INTEGER, made INTEGER NOT NULL)""")
    if "seen" not in [c["name"] for c in db.execute("PRAGMA table_info(sessions)")]:
        db.execute("ALTER TABLE sessions ADD COLUMN seen INTEGER")
    db.execute("""CREATE TABLE IF NOT EXISTS letters (
        id INTEGER PRIMARY KEY AUTOINCREMENT, person INTEGER NOT NULL, owner INTEGER NOT NULL,
        text TEXT NOT NULL, made INTEGER NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS switches (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS log (made INTEGER NOT NULL, person INTEGER, text TEXT NOT NULL)")
    db.execute("INSERT OR IGNORE INTO switches VALUES ('all', 1), ('trusted', 1)")
    db.execute("BEGIN IMMEDIATE")
    return db


def note(db, person, text):
    db.execute("INSERT INTO log VALUES (?, ?, ?)", (now(), person, text))


def is_on(db, level):
    """Whether a person of this level can invite now."""
    on = dict(db.execute("SELECT name, value FROM switches"))
    return bool(on["all"]) and (level == "owner" or level == "trusted" and bool(on["trusted"]))


def switch(db, who, name, value):
    if name not in ("all", "trusted"):
        raise Refused
    db.execute("UPDATE switches SET value = ? WHERE name = ?", (value, name))
    if not value:       # a link that was sent before must not come back to life later
        db.execute("""UPDATE invites SET state = 'dead' WHERE state IN ('new', 'waiting') AND kind IN ('link', 'qr')
                      AND (? = 'all' OR person IN (SELECT id FROM people WHERE level = 'trusted'))""", (name,))
        if name == "all":
            db.execute("""UPDATE invites SET state = 'dead' WHERE state = 'new' AND kind = 'return'
                          AND person IN (SELECT id FROM people WHERE level != 'owner')""")
    note(db, who, f"приглашения{' от доверенных' if name == 'trusted' else ''}: {'включены' if value else 'выключены'}")


def person_of(db, number):
    return db.execute("SELECT * FROM people WHERE id = ?", (number,)).fetchone()


def free_places(db, person):
    if person["level"] == "owner":
        used = db.execute("SELECT count(*) FROM invites WHERE person = ? AND kind = 'link' AND state = 'new' AND end > ?",
                          (person["id"], now())).fetchone()[0]
        return max(0, LINKS_MAX - used)
    if person["level"] != "trusted":
        return 0
    used = db.execute("""SELECT (SELECT count(*) FROM invites WHERE person = ?1 AND kind IN ('link', 'qr')
                                 AND state IN ('new', 'waiting') AND end > ?2)
                              + (SELECT count(*) FROM people WHERE inviter = ?1 AND level = 'invited'
                                 AND state != 'closed' AND end > ?2)""", (person["id"], now())).fetchone()[0]
    return max(0, PLACES - used)


def new_invite(db, person, kind):
    if kind in ("link", "qr"):
        if not is_on(db, person["level"]) or not free_places(db, person):
            raise Refused
    elif kind not in ("device", "owner"):
        raise Refused
    if kind in ("qr", "device"):        # one code on the screen at a time
        db.execute("UPDATE invites SET state = 'dead' WHERE person = ? AND kind IN ('qr', 'device') AND state IN ('new', 'waiting')",
                   (person["id"],))
        code, life = "".join(secrets.choice(ALPHABET) for _ in range(10)), CODE_LIFE
    else:
        code, life = secrets.token_urlsafe(24), HOUR if kind == "owner" else LINK_LIFE
    number = db.execute("INSERT INTO invites (hash, person, kind, end) VALUES (?, ?, ?, ?)",
                        (digest(code), person["id"], kind, now() + life)).lastrowid
    note(db, person["id"], f"приглашение {number} ({kind})")
    return number, code


def works(db, invite):
    """Whether the person who made this invitation may still let somebody in with it."""
    host = person_of(db, invite["person"])
    if host["state"] != "open" or host["end"] <= now():
        return False
    if invite["kind"] == "return":
        guest = person_of(db, invite["back"])
        if guest["state"] == "closed" or guest["end"] <= now():
            return False
        return host["level"] == "owner" or (is_on(db, "owner") and guest["state"] == "open"
                                            and guest["level"] == "invited" and guest["inviter"] == host["id"])
    return invite["kind"] in ("device", "owner") or is_on(db, host["level"])


def reissue(db, actor, guest):
    """A new link into an account that exists, made by its inviter or by the owner.

    Return the number and the code of the link and "", or None, None and the name of the message why not.
    The earlier sign-ins end only when the link is used, so a link that goes astray locks nobody out.
    """
    owner = actor["level"] == "owner"
    if guest is None or guest["level"] == "owner" or not owner and guest["inviter"] != actor["id"]:
        raise Refused
    number = guest["id"]
    why = ""
    if guest["end"] <= now():
        why = "back_expired"
    elif guest["state"] == "closed" or not owner and (guest["state"] != "open" or guest["level"] != "invited"
                                                      or not is_on(db, "owner")):
        why = "back_closed"
    elif not owner and db.execute("SELECT count(*) FROM invites WHERE back = ? AND person = ? AND end > ?",
                                  (number, actor["id"], now() - 30 * DAY + BACK_LIFE)).fetchone()[0] >= BACK_MAX:
        why = "back_many"
    if why:
        note(db, actor["id"], f"новая ссылка для №{number} отклонена: {why}")
        return None, None, why
    db.execute("""UPDATE invites SET state = 'dead' WHERE state IN ('new', 'waiting')
                  AND (back = ?1 OR person = ?1 AND kind = 'device')""", (number,))
    code = secrets.token_urlsafe(24)
    link = db.execute("INSERT INTO invites (hash, person, kind, end, back) VALUES (?, ?, 'return', ?, ?)",
                      (digest(code), actor["id"], now() + BACK_LIFE, number)).lastrowid
    note(db, actor["id"], f"приглашение {link}: №{actor['id']} выдал новую ссылку для №{number}")
    return link, code, ""


def let_in(db, invite, session):
    """Give the sign-in a person: a new one, or for a device the person who made the code."""
    who = invite["person"]
    if invite["kind"] in ("link", "qr"):
        who = db.execute("INSERT INTO people (inviter, level, made, end) VALUES (?, 'invited', ?, ?)",
                         (invite["person"], now(), now() + ACCESS["invited"])).lastrowid
        db.execute("UPDATE invites SET became = ? WHERE id = ?", (who, invite["id"]))
    if invite["kind"] == "return":
        who = invite["back"]
        db.execute("DELETE FROM sessions WHERE person = ?", (who,))
        db.execute("UPDATE invites SET state = 'dead' WHERE person = ? AND state IN ('new', 'waiting')", (who,))
        note(db, who, f"№{who}: вход по новой ссылке от №{invite['person']}, прежние входы погашены")
    db.execute("UPDATE sessions SET person = ? WHERE hash = ?", (who, session))
    db.execute("UPDATE people SET seen = ? WHERE id = ?", (now(), who))
    db.execute("UPDATE invites SET state = 'used' WHERE id = ?", (invite["id"],))
    note(db, who, f"№{who} вошёл по приглашению {invite['id']} от №{invite['person']}")


def enter(db, code):
    """Use an invitation.  Return the secret of the new sign-in, or the name of the message why not."""
    code = code.strip()
    if len(code) < 20:
        code = re.sub(r"[\s-]", "", code).upper()
    invite = db.execute("SELECT * FROM invites WHERE hash = ?", (digest(code),)).fetchone()
    if invite is None:
        return None, "bad"
    if invite["kind"] in ("link", "qr") and not is_on(db, "owner"):
        return None, "off"
    if invite["state"] != "new" or invite["end"] <= now() or not works(db, invite):
        return None, "bad"
    secret = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE person IS NULL AND made < ?", (now() - HOUR,))
    db.execute("INSERT INTO sessions (hash, invite, made, seen) VALUES (?, ?, ?, ?)",
               (digest(secret), invite["id"], now(), now()))
    if invite["kind"] in ("link", "owner", "return"):
        let_in(db, invite, digest(secret))
    else:
        db.execute("UPDATE invites SET state = 'waiting', number = ?, end = ? WHERE id = ?",
                   (f"{secrets.randbelow(900) + 100}", now() + CODE_LIFE, invite["id"]))
    return secret, ""


def confirm(db, person, number, yes):
    invite = db.execute("SELECT * FROM invites WHERE id = ? AND person = ?", (number, person["id"])).fetchone()
    if invite is None or invite["state"] != "waiting" or invite["end"] <= now():
        raise Refused
    if not yes:
        db.execute("UPDATE invites SET state = 'dead' WHERE id = ?", (number,))
    elif not works(db, invite):
        raise Refused
    else:
        let_in(db, invite, db.execute("SELECT hash FROM sessions WHERE invite = ?", (number,)).fetchone()["hash"])


def close(db, who, person):
    """End the access.  The people who are only invited by this person wait until the owner looks."""
    if person["level"] == "owner":
        raise Refused
    number = person["id"]
    db.execute("UPDATE people SET state = 'closed' WHERE id = ?", (number,))
    db.execute("DELETE FROM sessions WHERE person = ?", (number,))
    db.execute("UPDATE invites SET state = 'dead' WHERE (person = ?1 OR back = ?1) AND state IN ('new', 'waiting')", (number,))
    db.execute("UPDATE people SET state = 'paused' WHERE inviter = ? AND level = 'invited' AND state = 'open'", (number,))
    stop_bots(number)
    note(db, who, f"доступ №{number} закрыт")


def manage(db, owner, action, person):
    if person is None or person["level"] == "owner":
        raise Refused
    number = person["id"]
    if action == "close":
        close(db, owner["id"], person)
        return
    if person["state"] == "closed":
        raise Refused
    if action == "renew":
        db.execute("UPDATE people SET end = ? WHERE id = ?", (now() + ACCESS[person["level"]], number))
    elif action in ("trust", "untrust"):
        level = "trusted" if action == "trust" else "invited"
        db.execute("UPDATE people SET level = ?, end = ? WHERE id = ?", (level, now() + ACCESS[level], number))
        db.execute("UPDATE invites SET state = 'dead' WHERE person = ? AND kind IN ('link', 'qr') AND state IN ('new', 'waiting')",
                   (number,))
    elif action in ("pause", "open"):
        db.execute("UPDATE people SET state = ? WHERE id = ?", ("paused" if action == "pause" else "open", number))
        if action == "pause":
            stop_bots(number)
            db.execute("UPDATE invites SET state = 'dead' WHERE person = ? AND state IN ('new', 'waiting')", (number,))
    else:
        raise Refused
    note(db, owner["id"], f"№{number}: " + {"renew": "продлён", "trust": "доверие", "untrust": "доверие снято",
                                             "pause": "пауза", "open": "пауза снята"}[action])


def signout(db, person):
    """End every sign-in of this person, also codes that wait for a new device."""
    db.execute("DELETE FROM sessions WHERE person = ?", (person["id"],))
    db.execute("""UPDATE invites SET state = 'dead' WHERE (person = ?1 AND kind IN ('device', 'owner') OR back = ?1)
                  AND state IN ('new', 'waiting')""", (person["id"],))
    note(db, person["id"], f"№{person['id']} вышел на всех устройствах")


# Bots: who may enter is in auth.db of the desk; what a bot did is only read here.

def bots_on():
    return os.path.exists(bots.file_of("auth"))


def with_bots(change):
    """Run `change` on auth.db in one transaction and return what it returns."""
    with closing(bots.database()) as auth:
        found = change(auth)
        auth.execute("COMMIT")
    return found


def all_bots():
    """The bots and whether all guest bots are stopped."""
    if not bots_on():
        return [], False
    return with_bots(lambda auth: (auth.execute("SELECT * FROM contributors ORDER BY name").fetchall(),
                                   bool(auth.execute("SELECT 1 FROM halts WHERE what = 'guests'").fetchone())))


def stop_bots(number):
    """The bots of a person who is paused or closed stop too; the owner starts them again one by one."""
    if bots_on():
        with_bots(lambda auth: auth.execute("UPDATE contributors SET paused = 1 WHERE host = ?", (number,)))


def activity(name):
    """When the bot last did something at the desk, and how many letters it sent in a day.  None: not known."""
    def one(path, query, values):
        try:
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)) as db:
                return db.execute(query, values).fetchone()[0]
        except sqlite3.Error:
            return None

    # The journal is younger than some bots and keeps a limited number of lines, so letters count too.
    seen = [one(bots.file_of("journal"), "SELECT max(time) FROM moves WHERE name = ?", (name,)),
            one(bots.DB, "SELECT max(time) FROM letters WHERE name = ?", (name,))]
    today = one(bots.DB, "SELECT count(*) FROM letters WHERE name = ? AND time > ?", (name, now() - DAY))
    return max((t for t in seen if t), default=None), today


def bot_action(db, owner, form):
    """A pressed button of the bot cards.  Return a page to show once, or None."""
    do, name = form.get("do", ""), form.get("name", "").strip()
    if not bots_on() or not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
        return owner_page(db, owner, "Имя бота: от 1 до 32 знаков a-z, 0-9 и -, первая буква латинская.")
    if do == "invite":
        host = person_of(db, number_of(form["host"])) if form.get("host") else owner
        if host is None or host["state"] != "open":
            raise Refused
        guest = host["id"] != owner["id"]
        secret = with_bots(lambda auth: bots.invite(auth, name, host=host["id"], guest=guest))
        if secret is None:
            return owner_page(db, owner, f"Имя {name} занято. Убранного бота можно вернуть кнопкой в списке убранных.")
        note(db, owner["id"], f"бот {name} приглашён" + (f", хозяин №{host['id']}" if guest else ""))
        return show_secret(name, secret, "Приглашение бота", "Живёт сутки и срабатывает один раз. Отдайте его только этому боту. "
                           "Второй раз мы его не покажем.",
                           f"Open {SITE}/control/bot/desk and type this invitation. It works once: {secret}")
    if do == "code":
        code = with_bots(lambda auth: bots.new_code(auth, name))[0]
        if not code:
            raise Refused
        note(db, owner["id"], f"бот {name}: новый код")
        return show_secret(name, code, "Код браузера", "Для бота, который забывает вход. Прежний код больше не работает.",
                           f"Open {SITE}/control/bot/desk and type this code at every visit: {code}")
    if do == "return":
        secret = with_bots(lambda auth: bots.give_back(auth, name))
        if secret is None:
            raise Refused
        note(db, owner["id"], f"бот {name} возвращён")
        return show_secret(name, secret, "Приглашение бота", "Живёт сутки и срабатывает один раз. Отдайте его только этому боту. "
                           "Второй раз мы его не покажем.",
                           f"Open {SITE}/control/bot/desk and type this invitation. It works once: {secret}")
    done = {"pause": ("UPDATE contributors SET paused = 1 WHERE name = ? AND removed IS NULL", "пауза"),
            "resume": ("UPDATE contributors SET paused = 0 WHERE name = ? AND removed IS NULL", "пауза снята"),
            "remove": (None, "убран"),
            "extend": (None, "продлён на 30 дней")}.get(do)
    if done is None:
        raise Refused
    sql, word = done
    change = {"extend": bots.extend, "remove": bots.remove}.get(do)
    if not with_bots(lambda auth: change(auth, name) if change else auth.execute(sql, (name,)).rowcount):
        raise Refused
    note(db, owner["id"], f"бот {name}: {word}")
    return None


def write(db, person, by_owner, text, level):
    text = "".join(c for c in text.replace("\r\n", "\n") if c == "\n" or c.isprintable()).strip()[:TEXT_MAX]
    if not text:
        return True
    where = "owner = 1" if by_owner else "owner = 0 AND person = %d" % person["id"]
    today = db.execute(f"SELECT count(*) FROM letters WHERE {where} AND made > ?", (now() - DAY,)).fetchone()[0]
    if today >= LETTERS_DAY[level]:
        return False
    db.execute("INSERT INTO letters (person, owner, text, made) VALUES (?, ?, ?, ?)",
               (person["id"], int(by_owner), text, now()))
    return True


def erase(db, person):
    close(db, person["id"], person)
    db.execute("DELETE FROM letters WHERE person = ?", (person["id"],))
    db.execute("UPDATE people SET name = '', prev = NULL WHERE id = ?", (person["id"],))
    db.execute("DELETE FROM log WHERE person = ? AND text LIKE '%сменил имя:%'", (person["id"],))


# Pages

e = html.escape


def button(action, label, css="", **fields):
    hidden = "".join(f'<input type="hidden" name="{k}" value="{e(str(v))}">' for k, v in fields.items())
    return f'<form method="post" action="{HOME}{action}">{hidden}<button class="{css}">{e(label)}</button></form>'


def page(lang, body, notice=""):
    w = WORDS[lang]
    notice = f'<p class="notice" role="status">{e(notice)}</p>' if notice else ""
    return (f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            f'<title>{e(w["title"])}</title><link rel="stylesheet" href="{HOME}friends.css"></head>'
            f'<body><main><h1>{e(w["title"])}</h1>{notice}{body}</main>'
            f'<script src="{HOME}qrcode.js"></script><script src="{HOME}friends.js"></script></body></html>')


def door(lang, notice=""):
    w = WORDS[lang]
    return page(lang, f'<p id="door" data-have="{e(w["have"])}">{e(w["door"])}</p>'
                f'<form id="enter" method="post" action="{HOME}enter"><label>{e(w["code"])}'
                f'<input name="code" required maxlength="80" autocomplete="off" autocapitalize="characters" spellcheck="false"></label>'
                f'<button class="main">{e(w["enter"])}</button></form>', notice)


def waiting(lang, number):
    w = WORDS[lang]
    return page(lang, f'<p>{e(w["number"])}</p><p class="number">{e(number)}</p><p>{e(w["tell"])}</p>'
                f'<p id="poll" data-url="{HOME}state" data-was="waiting"><a href="{HOME}">{e(w["refresh"])}</a></p>')


def show_code(lang, invite, code, kind):
    w = WORDS[lang]
    url = f"{SITE}{HOME}#{code}"
    if kind in ("link", "return"):
        body = (f'<p>{e(w["link_ready" if kind == "link" else "back_ready"])}</p><label>{e(w["type"])}<input id="link" readonly value="{e(url)}"></label>'
                f'<button id="copy" class="main" type="button">{e(w["copy"])}</button>')
    else:
        text = w["scan_device" if kind == "device" else "scan"]
        body = (f'<p>{e(text)}</p><div id="qr" data-text="{e(url)}"></div><p class="code">{code[:5]}-{code[5:]}</p>'
                f'<p>{e(SITE.partition("//")[2] + HOME)}</p>'
                f'<p id="poll" data-url="{HOME}wait?n={invite}" data-was="new"><a href="{HOME}wait?n={invite}&amp;page=1">{e(w["refresh"])}</a></p>')
    return page(lang, body + f'<p><a href="{HOME}">{e(w["back"])}</a></p>')


def ask_same(lang, invite):
    w = WORDS[lang]
    yes = w["yes_device" if invite["kind"] == "device" else "yes"]
    return page(lang, f'<p>{e(w["same"])}</p><p class="number">{e(invite["number"])}</p><div class="row">'
                + button("confirm", yes, "main", n=invite["id"], yes=1) + button("confirm", w["no"], n=invite["id"], yes=0) + "</div>")


def letters_of(db, person, w, as_owner=False):
    rows = db.execute("SELECT * FROM (SELECT * FROM letters WHERE person = ? ORDER BY id DESC LIMIT 30) ORDER BY id",
                      (person["id"],)).fetchall()
    out = []
    for r in rows:
        mine = bool(r["owner"]) == as_owner
        name = w["me"] if mine else ("Andy" if r["owner"] else person["name"] or f"№{person['id']}")
        out.append(f'<li class="{"mine" if mine else ""}"><b>{e(name)}</b> <small>{day(r["made"])}</small><p>{e(r["text"])}</p></li>')
    return f'<ul class="letters">{"".join(out)}</ul>' if out else ""


def letter_form(label, w, number=""):
    hidden = f'<input type="hidden" name="n" value="{number}">' if number else ""
    return (f'<form method="post" action="{HOME}letter">{hidden}<label>{e(label)}<textarea name="text" rows="3" required '
            f'maxlength="{TEXT_MAX}"></textarea></label><button>{e(w["send"])}</button></form>')


def invite_part(db, person, w):
    if person["level"] == "invited":
        return ""
    out = f'<section><h2>{e(w["invite"])}</h2>'
    places = free_places(db, person)
    if not is_on(db, person["level"]):
        out += f'<p>{e(w["closed_now"])}</p>'
    elif not places:
        out += f'<p>{e(w["full"])}</p>'
    else:
        if person["level"] == "trusted":
            out += f'<p>{e(w["places"])}: {places}</p>'
        out += '<div class="row">' + button("new", w["qr"], "main", kind="qr") + button("new", w["link"], "main", kind="link") + "</div>"
    out += invites_part(db, person, w)
    return out + "</section>"


def guests_part(db, person, w):
    """The people that this person invited, each with a way back into their account."""
    rows = db.execute("SELECT * FROM people WHERE inviter = ? AND level = 'invited' AND state = 'open' ORDER BY id",
                      (person["id"],)).fetchall()
    if not rows:
        return ""
    out = "".join(f'<div class="row"><span>№{p["id"]} {e(p["name"])}{renamed(p, w)} <small>{visit(db, p, w)}</small></span>'
                  f'{button("reissue", w["reissue"], n=p["id"])}</div>'
                  for p in rows)
    return f'<section><h2>{e(w["yours"])}</h2><p><small>{e(w["reissue_about"])}</small></p>{out}</section>'


def reissued_part(db, person, w):
    """Tell a person that somebody made a new way into their account."""
    row = db.execute("SELECT max(made) AS made FROM log WHERE person = ? AND text LIKE '%вход по новой ссылке%'",
                     (person["id"],)).fetchone()
    return f'<p><small>{e(w["reissued"])} {day(row["made"])}.</small></p>' if row["made"] else ""


def visit(db, p, w):
    """When this person was here last, as words.  Sign-ins from before the column exist only in sessions."""
    last = p["seen"] or db.execute("SELECT max(coalesce(seen, made)) FROM sessions WHERE person = ?", (p["id"],)).fetchone()[0]
    return f'{w["last"]} {day(last)}' if last else w["never"]


def renamed(p, w):
    return f' <small>{e(w["was"])} {e(p["prev"])}</small>' if p["prev"] else ""


def invites_part(db, person, w):
    """What became of each link and QR code that this person made in the last 30 days."""
    rows = db.execute("""SELECT * FROM invites WHERE person = ? AND kind IN ('link', 'qr') AND end > ?
                         ORDER BY id DESC LIMIT 20""", (person["id"], now() - 30 * DAY)).fetchall()
    out = ""
    for r in rows:
        take_back = ""
        if r["state"] == "used":
            guest = person_of(db, r["became"]) if r["became"] else None
            state, tone = w["joined"], "on"
            if guest:
                state += f': №{guest["id"]} {e(guest["name"])}{renamed(guest, w)}, {visit(db, guest, w)}'
        elif r["state"] == "dead":
            state, tone = w["taken_back"], "off"
        elif r["end"] <= now():
            state, tone = w["ran_out"], "off"
        elif r["state"] == "waiting":
            state, tone = w["knocking"], ""
        else:
            state, tone = f'{w["not_opened"]} {day(r["end"])}', ""
            if r["kind"] == "link":
                take_back = button("revoke", w["revoke"], n=r["id"])
        out += f'<li class="row"><span>№{r["id"]} <span class="{tone}">{state}</span></span>{take_back}</li>'
    return f'<h3>{e(w["sent"])}</h3><ul class="log">{out}</ul>' if out else ""


def device_part(w, person):
    out = ('<section class="row">' + button("new", w["device"], kind="device") + button("leave", w["leave"])
           + button("signout", w["everywhere"]))
    if person["level"] != "owner":
        out += f'<details><summary>{e(w["erase"])}</summary>{button("erase", w["erase_sure"], "bad")}</details>'
    return out + "</section>"


def act_row(control, hint):
    """A button and, under it, what happens, to whom, and whether it can be taken back."""
    return f'<li>{control}<small>{e(hint)}</small></li>'


def sure(summary, control):
    """A step that cannot be taken back asks a second time."""
    return f'<details><summary>{e(summary)}</summary>{control}</details>'


def person_acts(p, w):
    n = p["id"]
    rows = []
    if p["level"] == "trusted":
        rows.append(act_row(button("manage", "Запретить приглашать", n=n, do="untrust"),
                            "Не сможет звать новых, доступ станет на 90 дней с сегодня. Неиспользованные ссылки погаснут, гости останутся."))
    else:
        rows.append(act_row(button("manage", "Разрешить приглашать", n=n, do="trust"),
                            f"Сможет звать своих гостей, не больше {PLACES} сразу, доступ на год. Это можно отменить."))
    rows.append(act_row(button("reissue", w["reissue"], n=n),
                        "Если вход потерян: тот же аккаунт и письма. Когда по ссылке войдут, прежние входы погаснут."))
    if p["state"] == "open":
        rows.append(act_row(button("manage", "Приостановить доступ", n=n, do="pause"),
                            "Не сможет писать и приглашать, боты остановятся, ссылки погаснут. Доступ можно вернуть."))
    else:
        rows.append(act_row(button("manage", "Вернуть доступ", n=n, do="open"),
                            "Снова сможет писать и приглашать. Боты останутся на паузе, включайте их по одному."))
    term = "на год" if p["level"] == "trusted" else f"на {ACCESS[p['level']] // DAY} дней"
    rows.append(act_row(button("manage", f"Продлить доступ {term}", n=n, do="renew"),
                        "Срок считается с сегодняшнего дня. Укоротить потом нельзя, только приостановить или закрыть."))
    rows.append(act_row(sure("Закрыть доступ навсегда", button("manage", "Да, закрыть навсегда", "bad", n=n, do="close")),
                        "Выйдет везде, боты остановятся, его гости встанут на паузу. Вернуть нельзя, письма останутся."))
    return f'<ul class="acts">{"".join(rows)}</ul>'


def show_secret(name, secret, title, about, text):
    return page("ru", f'<section><h2>{e(title)}: {e(name)}</h2><p>{e(about)}</p>'
                f'<label>Текст для бота<textarea id="link" rows="4" readonly>{e(text)}</textarea></label>'
                f'<button id="copy" class="main" type="button">Копировать</button></section>'
                f'<p><a href="{HOME}">Назад</a></p>')


def branch_of(db, viewer, rows):
    """Who invited this person, whom they invited, and which bots each of them connected.  Data only.

    A person sees the line of names above and everything below; the owner is the root, so sees all.
    These are names for signed-in eyes: the town shows none of it until each person allows it.
    """
    people = {p["id"]: p for p in db.execute("SELECT * FROM people ORDER BY id")}
    owner = next((i for i, p in people.items() if p["level"] == "owner"), None)

    def called(p):
        return "Andy" if p["level"] == "owner" else p["name"] or f"№{p['id']}"

    def node(p):
        return {"name": called(p), "level": p["level"],
                "bots": [{"name": b["name"], "stopped": bool(b["paused"])} for b in rows if not b["removed"] and (b["host"] or owner) == p["id"]],
                "invited": [node(c) for c in people.values() if c["inviter"] == p["id"] and c["state"] != "closed"]}

    above, p = [], viewer
    while p["inviter"] in people and len(above) < len(people):
        p = people[p["inviter"]]
        above.insert(0, called(p))
    return {"above": above, "me": node(viewer)}


def branch_view(tree, w, title=None):
    """The same tree on every page, without a single button."""
    def item(n, root=False):
        below = "".join(f'<li class="bot"><span class="chip">{e(w["bot"])}</span> {e(b["name"])}'
                        + (f' <small>{e(w["stopped"])}</small>' if b["stopped"] else "") + "</li>" for b in n["bots"])
        below += "".join(item(c) for c in n["invited"])
        level = "" if n["level"] == "owner" else f' <small>{e(w["level_" + n["level"]])}</small>'
        return (f'<li{" class=me" if root else ""}><span class="who">{e(n["name"])}</span>{level}'
                + (f"<ul>{below}</ul>" if below else "") + "</li>")

    came = f'<p><small>{e(w["came"])}: {e(" → ".join(tree["above"]))}</small></p>' if tree["above"] else ""
    return f'<section><h2>{e(title or w["branch"])}</h2>{came}<ul class="tree">{item(tree["me"], True)}</ul></section>'


def bot_part(db, owner, rows, halted):
    if not bots_on():
        return ""
    people = {p["id"]: p for p in db.execute("SELECT * FROM people WHERE state != 'closed' ORDER BY id")}
    gone = [b for b in rows if b["removed"]]
    rows = [b for b in rows if not b["removed"]]
    out = '<section><h2>Боты</h2>'
    for b in rows:
        mine = (b["host"] or owner["id"]) == owner["id"]
        host = "вы" if mine else f"№{b['host']}"
        last, today = activity(b["name"])
        most = bots.GUEST_DAY if b["guest"] else bots.OWN_DAY
        state, tone = ("на паузе", "off") if b["paused"] or b["guest"] and halted else \
            ("срок вышел", "off") if b["final_end"] <= now() else ("ждёт входа", "") if not b["key"] else ("работает", "on")
        warning = f'<p class="off">{e(b["warning"])}</p>' if b["warning"] else ""
        hidden = dict(name=b["name"])
        out += (f'<article class="card"><h3>{e(b["name"])} <span class="chip">{"чужой" if b["guest"] else "ваш"}</span> '
                f'<span class="chip {tone}">{state}</span></h3>'
                f'<p><small>хозяин {e(host)} · {"был " + day(last) if last else "ещё не заходил"} · писем за сутки '
                f'{"—" if today is None else today} из {most} · доступ до {day(b["final_end"])}</small></p>{warning}<ul class="acts">'
                + (act_row(button("bot", "Включить бота", do="resume", **hidden), "Снова сможет брать задания и писать.") if b["paused"]
                   else act_row(button("bot", "Остановить бота", do="pause", **hidden), "Стол не примет его запросы. Включить можно в любой момент."))
                + act_row(button("bot", "Продлить на 30 дней", do="extend", **hidden), "30 дней добавятся к сроку доступа этого бота.")
                + act_row(button("bot", "Новый код браузера", do="code", **hidden),
                          "Для бота, который забывает вход. Прежний код перестанет работать.")
                + act_row(sure("Убрать бота", button("bot", "Да, убрать " + b["name"], "bad", do="remove", **hidden)),
                          "Больше не сможет входить. Имя и письма остаются, вернуть можно.")
                + "</ul></article>")
    if not rows:
        out += "<p>Ботов пока нет.</p>"
    if gone:
        out += "<details><summary>Убранные</summary><ul class=\"acts\">" + "".join(
            act_row(button("bot", "Вернуть " + b["name"], do="return", name=b["name"]),
                    "Тот же бот с тем же именем получит новое приглашение.") for b in gone) + "</ul></details>"
    hosts = "".join(f'<option value="{i}">№{i} {e(p["name"])}</option>' for i, p in people.items() if p["level"] != "owner")
    out += (f'<h3>Пригласить бота</h3><form method="post" action="{HOME}bot"><input type="hidden" name="do" value="invite">'
            '<label>Имя<input name="name" required maxlength="32" pattern="[a-z][a-z0-9\\-]*" autocapitalize="off" autocomplete="off"></label>'
            f'<label>Чей бот<select name="host"><option value="">мой</option>{hosts}</select></label>'
            '<button class="main">Пригласить бота</button></form>'
            f'<p><small>Чужому боту: {bots.GUEST_DAY} писем в сутки, {bots.GUEST_WAITING} ждут проверки, читает только свои задания.</small></p>')
    out += ('<div class="row"><span>Чужие боты: ' + ('<b class="off">остановлены</b>' if halted else '<b class="on">работают</b>') + "</span>"
            + button("guests", "Включить" if halted else "Остановить всех", "main" if halted else "bad",
                     value="open" if halted else "stop") + "</div>"
            "<p><small>Касается только чужих ботов, ваши работают дальше. Переключить можно в любой момент.</small></p>")
    return out + "</section>"


def journal(db):
    rows = db.execute("SELECT * FROM log ORDER BY made DESC, rowid DESC LIMIT 15").fetchall()
    items = "".join(f'<li><small>{time.strftime("%d.%m %H:%M", time.gmtime(r["made"]))} UTC</small> {e(r["text"])}</li>' for r in rows)
    return f'<section><h2>Журнал</h2><ul class="log">{items}</ul></section>' if rows else ""


def friend_page(db, lang, person, notice=""):
    w = WORDS[lang]
    if person["state"] != "open":
        return page(lang, f'<p>{e(w["paused"])}</p>' + button("leave", w["leave"]))
    hello = w["hello"] + (", " + person["name"] if person["name"] else "") + "!"
    return page(lang, f'<p class="hello">{e(hello)}</p>'
                f'<p>№{person["id"]}, {e(w["level_" + person["level"]])}. {e(w["until"])} {day(person["end"])}.</p>'
                + reissued_part(db, person, w) +
                f'<p><a class="main" href="/town/">{e(w["town"])}</a></p>'
                f'<form method="post" action="{HOME}name"><label>{e(w["name"])}<input name="name" maxlength="{NAME_MAX}" '
                f'value="{e(person["name"])}"></label><button>{e(w["save"])}</button></form>'
                f'<section><h2>{e(w["letters"])}</h2>{letters_of(db, person, w)}{letter_form(w["write"], w)}</section>'
                + branch_view(branch_of(db, person, all_bots()[0]), w) + guests_part(db, person, w) + invite_part(db, person, w) + device_part(w, person), notice)


def owner_page(db, owner, notice=""):
    w = WORDS["ru"]
    on = dict(db.execute("SELECT name, value FROM switches"))
    rows, halted = all_bots()
    body = '<div class="cards"><section class="switches">'
    for name, label in (("all", "Приглашения"), ("trusted", "Приглашения от доверенных")):
        state = "включены" if on[name] else "выключены"
        body += (f'<div class="row"><span>{label}: <b class="{"on" if on[name] else "off"}">{state}</b></span>'
                 + button("switch", "Выключить" if on[name] else "Включить", "bad" if on[name] else "main", name=name,
                          value=0 if on[name] else 1) + "</div>")
    body += "<p><small>Выключение сразу гасит все неиспользованные ссылки и коды. Кто уже вошёл, остаётся.</small></p></section>"
    body += invite_part(db, owner, w) + bot_part(db, owner, rows, halted) + "<section><h2>Люди</h2>"
    people = db.execute("SELECT * FROM people WHERE level != 'owner' ORDER BY state = 'closed', id").fetchall()
    states = {"open": "", "paused": ", на паузе", "closed": ", доступ закрыт"}
    for p in people:
        name = e(p["name"] or "без имени")
        ended = ", срок вышел" if p["state"] != "closed" and p["end"] <= now() else ""
        by = "вы" if p["inviter"] == owner["id"] else f"№{p['inviter']}"
        body += (f'<details class="person"><summary>№{p["id"]} {name} <small>{w["level_" + p["level"]]}{states[p["state"]]}{ended} · {visit(db, p, w)}</small></summary>'
                 f'<p>Пригласил: {by}, {day(p["made"])}. Доступ до {day(p["end"])}.{(" Раньше звали: " + e(p["prev"]) + ".") if p["prev"] else ""}</p>{letters_of(db, p, w, True)}')
        if p["state"] != "closed":
            body += letter_form("Ответ", w, p["id"])
            body += person_acts(p, w)
        body += "</details>"
    if not people:
        body += "<p>Пока никого нет.</p>"
    return page("ru", body + "</section>" + branch_view(branch_of(db, owner, rows), w, "Всё дерево") + journal(db) + "</div>" + device_part(w, owner), notice)


# Requests

def session_of(environ):
    try:
        cookie = SimpleCookie(environ.get("HTTP_COOKIE", "")).get(COOKIE)
    except CookieError:
        return ""
    return cookie.value if cookie else ""


def cookie(secret):
    life = 400 * DAY if secret else 0
    return "Set-Cookie", f"{COOKIE}={secret}; Path={HOME}; Max-Age={life}; Secure; HttpOnly; SameSite=Lax"


def form_of(environ):
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        size = -1
    if not 0 <= size <= BODY_MAX:
        raise Refused
    fields = parse_qs(environ["wsgi.input"].read(size).decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=10)
    return {k: v[0] for k, v in fields.items()}


def number_of(text):
    if not re.fullmatch(r"[0-9]{1,9}", text or ""):
        raise Refused
    return int(text)


GO = 303, HOME, []


def signed_out(db, method, path, form, lang):
    if method == "POST" and path == "enter":
        secret, why = enter(db, form.get("code", ""))
        if secret:
            return 303, HOME, [cookie(secret)]
        return 403, door(lang, WORDS[lang][why]), []
    if path == "state":
        return 200, {"state": "out"}, []
    return (200, door(lang), []) if path == "" else GO


def pending(db, path, session, lang):
    """A device that waits until the other side confirms the number."""
    invite = db.execute("SELECT * FROM invites WHERE id = ?", (session["invite"],)).fetchone()
    live = invite["state"] == "waiting" and invite["end"] > now()
    if path == "state":
        return 200, {"state": "waiting" if live else "no"}, []
    if live:
        return 200, waiting(lang, invite["number"]), []
    db.execute("DELETE FROM sessions WHERE hash = ?", (session["hash"],))
    return 200, door(lang, WORDS[lang]["refused"]), [cookie("")]


def act(db, person, path, form, lang, session):
    """A pressed button of a signed-in person."""
    owner = person["level"] == "owner"
    if path == "leave":
        db.execute("DELETE FROM sessions WHERE hash = ?", (session["hash"],))
        return 303, HOME, [cookie("")]
    if path == "signout":
        signout(db, person)
        return 303, HOME, [cookie("")]
    if path == "enter":         # signed in already, the invitation stays unused
        return GO
    if person["state"] != "open":
        raise Refused
    if path == "new":
        kind = form.get("kind", "")
        if kind == "owner":
            raise Refused
        number, code = new_invite(db, person, kind)
        return 200, show_code(lang, number, code, kind), []
    if path == "reissue":
        number, code, why = reissue(db, person, person_of(db, number_of(form.get("n"))))
        if why:
            return 409, home(db, person, lang, WORDS[lang][why]), []
        return 200, show_code(lang, number, code, "return"), []
    if path == "confirm":
        confirm(db, person, number_of(form.get("n")), form.get("yes") == "1")
    elif path == "revoke":
        db.execute("UPDATE invites SET state = 'dead' WHERE id = ? AND person = ? AND state = 'new'",
                   (number_of(form.get("n")), person["id"]))
    elif path == "name" and not owner:
        name = " ".join("".join(c for c in form.get("name", "") if c.isprintable()).split())[:NAME_MAX]
        if person["name"] and name != person["name"]:
            db.execute("UPDATE people SET prev = ? WHERE id = ?", (person["name"], person["id"]))
            note(db, person["id"], f"№{person['id']} сменил имя: {person['name']} → {name or 'без имени'}")
        db.execute("UPDATE people SET name = ? WHERE id = ?", (name, person["id"]))
    elif path == "letter":
        to = person_of(db, number_of(form.get("n"))) if owner else person
        if to is None or to["level"] == "owner" or to["state"] == "closed":
            raise Refused
        if not write(db, to, owner, form.get("text", ""), person["level"]):
            return 429, home(db, person, lang, WORDS[lang]["limit"]), []
    elif path == "erase" and not owner:
        erase(db, person)
        return 303, HOME, [cookie("")]
    elif path == "switch" and owner:
        switch(db, person["id"], form.get("name"), int(form.get("value") == "1"))
    elif path == "bot" and owner:
        shown = bot_action(db, person, form)
        if shown:
            return 200, shown, []
    elif path == "guests" and owner and bots_on():
        stop = form.get("value") == "stop"
        with_bots(lambda auth: auth.execute("INSERT OR IGNORE INTO halts VALUES ('guests')" if stop
                                            else "DELETE FROM halts WHERE what = 'guests'"))
        note(db, person["id"], "чужие боты " + ("остановлены" if stop else "включены"))
    elif path == "manage" and owner:
        manage(db, person, form.get("do"), person_of(db, number_of(form.get("n"))))
    else:
        raise Refused
    return GO


def home(db, person, lang, notice=""):
    return owner_page(db, person, notice) if person["level"] == "owner" else friend_page(db, lang, person, notice)


def look(db, person, path, query, lang):
    if path == "state":
        return 200, {"state": "in"}, []
    if path == "wait":
        invite = db.execute("SELECT * FROM invites WHERE id = ? AND person = ?",
                            (number_of(query.get("n", [""])[0]), person["id"])).fetchone()
        if invite is None:
            raise Refused
        state = invite["state"] if invite["end"] > now() or invite["state"] == "used" else "dead"
        if "page" not in query:
            return 200, {"state": state}, []
        return (200, ask_same(lang, invite), []) if state == "waiting" else GO
    return (200, home(db, person, lang), []) if path == "" else GO


def serve(environ, path, lang):
    method = environ["REQUEST_METHOD"]
    if method not in ("GET", "HEAD", "POST"):
        return 405, page(lang, "<p>GET, POST</p>"), []
    form = {}
    if method == "POST":
        if environ.get("HTTP_ORIGIN") != SITE:
            raise Refused
        form = form_of(environ)
    secret = session_of(environ)
    if method != "POST" and not secret:         # a passer-by does not touch the database
        return signed_out(None, method, path, form, lang)
    with closing(database()) as db:
        session = db.execute("SELECT * FROM sessions WHERE hash = ?", (digest(secret),)).fetchone() if secret else None
        person = person_of(db, session["person"]) if session and session["person"] else None
        if person:
            seen = session["seen"] or session["made"]
            if person["level"] == "owner" and now() - seen > OWNER_IDLE:
                db.execute("DELETE FROM sessions WHERE hash = ?", (session["hash"],))
                session, person = None, None
            elif now() - seen > HOUR:
                db.execute("UPDATE sessions SET seen = ? WHERE hash = ?", (now(), session["hash"]))
                db.execute("UPDATE people SET seen = ? WHERE id = ?", (now(), person["id"]))
        if session and not person:
            result = pending(db, path, session, lang)
        elif person is None or person["state"] == "closed" or person["end"] <= now():
            result = signed_out(db, method, path, form, lang)
        elif method == "POST":
            result = act(db, person, path, form, "ru" if person["level"] == "owner" else lang, session)
        else:
            result = look(db, person, path, parse_qs(environ.get("QUERY_STRING", "")), "ru" if person["level"] == "owner" else lang)
        db.execute("COMMIT")
    return result


REASONS = {200: "OK", 303: "See Other", 403: "Forbidden", 404: "Not Found", 409: "Conflict", 405: "Method Not Allowed", 429: "Too Many Requests"}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'self'; "
          "base-uri 'none'; frame-ancestors 'none'")


def application(environ, start_response):
    full = environ["PATH_INFO"]
    path = full.partition(HOME)[2]
    lang = "ru" if re.match(r"\s*(ru|uk|be)\b", environ.get("HTTP_ACCEPT_LANGUAGE", ""), re.I) else "en"
    kind, headers = "text/html", []
    if path in FILES:
        with open(os.path.join(HERE, path), encoding="utf-8") as f:
            status, body, kind = 200, f.read(), FILES[path]
    elif not full.startswith(HOME):
        status, body = 303, HOME
    else:
        try:
            status, body, headers = serve(environ, path, lang)
        except Refused:
            status, body = 403, page(lang, f'<p>{e(WORDS[lang]["bad"])}</p><p><a href="{HOME}">{e(WORDS[lang]["back"])}</a></p>')
    if isinstance(body, dict):
        kind, body = "application/json", json.dumps(body)
    if status == 303:
        headers, body = headers + [("Location", body)], ""
    body = body.encode()
    start_response(f"{status} {REASONS[status]}", headers + [
        ("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))),
        ("Cache-Control", "no-cache" if path in FILES else "no-store"), ("X-Content-Type-Options", "nosniff"),
        ("X-Robots-Tag", "noindex"), ("Referrer-Policy", "same-origin"), ("Content-Security-Policy", POLICY)])
    return [b"" if environ["REQUEST_METHOD"] == "HEAD" else body]


def main(args):
    folder = os.stat(os.path.dirname(DB))
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(folder.st_gid)
        os.setuid(folder.st_uid)
    os.umask(0o077)
    command = args[0] if args else ""
    if len(args) != (2 if command == "close" else 1) or command not in ("owner", "list", "on", "off", "close", "signout"):
        sys.exit("use: owner | list | on | off | close N | signout")
    with closing(database()) as db:
        if command == "owner":
            owner = db.execute("SELECT * FROM people WHERE level = 'owner'").fetchone()
            if owner is None:
                db.execute("INSERT INTO people (name, level, made, end) VALUES ('Andy', 'owner', ?, ?)", (now(), now() + ACCESS["owner"]))
                owner = db.execute("SELECT * FROM people WHERE level = 'owner'").fetchone()
            db.execute("UPDATE invites SET state = 'dead' WHERE kind = 'owner' AND state = 'new'")
            print(f"{SITE}{HOME}#{new_invite(db, owner, 'owner')[1]}")
        elif command == "signout":
            owner = db.execute("SELECT * FROM people WHERE level = 'owner'").fetchone()
            if owner:
                signout(db, owner)
            print("the owner is signed out on every device")
        elif command in ("on", "off"):
            switch(db, None, "all", int(command == "on"))
            print(f"invitations are {command}")
        elif command == "close":
            person = person_of(db, args[1]) if args[1].isdigit() else None
            if person is None or person["level"] == "owner":
                sys.exit("no such person")
            close(db, None, person)
            print(f"{person['id']} is closed")
        else:
            for name, value in db.execute("SELECT * FROM switches"):
                print(f"invitations {name}: {'on' if value else 'off'}")
            for p in db.execute("SELECT * FROM people ORDER BY id"):
                print(f"{p['id']}  {p['level']}  {p['state']}  invited by {p['inviter']}  until {day(p['end'])}")
        db.execute("COMMIT")


if __name__ == "__main__":
    main(sys.argv[1:])
