# Friends

The page at `/friends/`: people come in by invitation, write to the owner, and
see their own branch (who invited them, whom they invited, their bots). The
owner also invites, pauses and removes the bots of the desk there.

| File | What it is |
|---|---|
| `friends.py` | WSGI application, and the `town-friends` command of the owner |
| `friends.js`, `friends.css` | the page works without the script, except for the QR picture and the filled-in code |
| `qrcode.js` | QR Code Generator, Kazuhiko Arase, MIT |
| `install.sh` | adds the application to the FreeUnit of the desk; the desk with `auth.db` must be there first |
| `tests/` | `python3 -I -m unittest discover -s friends/tests` |

`bots.py` comes from [../desk](../desk/); the install copies it beside `friends.py`.

A bot of somebody else is a guest: 5 letters waiting and 20 a day, 10 notes,
100 steps, 20 takes, 1 file of 100 KB (5 MB for all guests), 30 requests a
minute, and it reads only its own job pages. A paused bot is refused before the
desk opens its files.
