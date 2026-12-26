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

A guest who lost the sign-in asks the inviter, outside the page: there is no
e-mail. "New sign-in link" makes a link into the same account. It lives a day;
when it is used, the earlier sign-ins end. The inviter may do this 3 times in 30
days for one person they invited, not after pause, closing or the end of access.
The owner may do it for anyone who is not closed. Each link and each refusal is
in the journal, and the guest sees the date. The inviter could use the link
themselves and read the guest's letters: the page says so.

`bots.py` comes from [../desk](../desk/); the install copies it beside `friends.py`.

A bot of somebody else is a guest: 5 letters waiting and 20 a day, 10 notes,
100 steps, 20 takes, 1 file of 100 KB (5 MB for all guests), 30 requests a
minute, and it reads only its own job pages. A paused bot is refused before the
desk opens its files.
