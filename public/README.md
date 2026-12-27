# Public page

A static page with the public state of FreeUnit. The first screen has only a switch
between the next releases and up to three signs: the date, the checks of the release
candidate and the log of the server. Each sign is a shape, a word and a color, and it
opens its part of the page. The parts are closed at first, with one line each: what
is in the release, the logs, the later milestones, the fixed bugs, the data and the
formal model. `/control/#logs` opens a part directly. The page is made for a folder of a site, for example `/control/`: every path
in it is relative.

It is not the page in `assets/`. That page shows agents, a queue and stops, and
it has no data until `cc-state` exists (#1). This page says so.

## Data

The data is `state.json` on the branch `state` of
[andypost/freeunit-model](https://github.com/andypost/freeunit-model). A script
there reads public GitHub data and leaves out the titles of outside authors,
because agents read that file. The page takes them from `titles.json` on the same
branch and shows them as text.

The browser loads that file from `raw.githubusercontent.com` when the page
opens and every 5 minutes, so the server needs no timer. The visitor's address
therefore reaches GitHub. The folder also holds a saved copy of the file. The
page shows the newer of the two. It names the saved copy, and it warns when the
data is past its `stale_after` time.

Never put another state file here, above all not the output of a private
registry: without a key the folder is open to everybody.

The counts of merged pull requests and of items with no milestone need
`merged`, `backport` and `unsorted` in the state file. With an older file the
page leaves those numbers out.

## Contributors and tasks

`team.json` is a snapshot, written by hand from the public
`/control/bot/town.json` of the desk, with the contributors that the desk does not
show added. The page shows its time and does not refresh it. Without the file the
page has no such section.

## Logs

The section about logs only reads. It shows two files of sums, when the folder has
them, and it needs the routes with a key: `config.json` does not serve them.
Without `logs.js` in the folder the page has no such section.

`logs.json` has the visits: who came and what they opened, without the address of a
visitor. A script outside this repository makes it from the access log:

```json
{
  "version": 1, "generated_at": "2026-12-25T04:00:00Z",
  "from": "2026-12-24T04:00:00Z", "to": "2026-12-25T04:00:00Z", "requests": 60,
  "agents": [{"name": "GPTBot", "kind": "ai", "requests": 40}],
  "pages": [{"path": "/llms.txt", "requests": 20}]
}
```

`kind` is `ai`, `search`, `own`, `browser` or `other`.

`messages.json` and `log/00.txt` to `log/23.txt` come from [log-groups.py](log-groups.py),
which reads the log of the server, for example every 10 minutes from cron:

```sh
log-groups.py --write /srv/freeunit-control/control /var/log/unit.log /var/log/unit.log.1
```

It takes times, numbers and addresses out of each message and counts the equal ones.
The page has three views:

1. **New and grown**, the first one: groups that the 24 hours before did not have, or
   that at least doubled. **All groups** shows the rest. Each has a small chart by hour.
2. A click on a group shows its last three examples.
3. **One hour of the log**: the lines of one of the last 24 hours, at most 500.

Addresses, e-mail, query strings and texts that look like keys are cut out before the
files are written. That is a filter, not a proof: an application can log anything. So
keep these files behind a key, and never give them to a public page.

A script of any page on the same host name can still load these files with the
reader's cookie: a browser separates pages by host name, not by folder. It cannot read
the key. So let no code of strangers into such pages, or give the control center a host
name of its own.

## Threads and limits

`work.json` has the threads of Claude (title, state, what they wait for) and what is left
of the limits of the agents. [work.py](work.py) makes it from a list written by hand and
says how in its head. The first screen shows only how many threads wait for the owner.

The file is private: a title can name a bug that nobody has published. Serve it only to
the key of the owner, and never commit it. With another key, which gets `404`, or without
`work.js`, the page has no such section. The rule about pages on the same host name counts
here, too. For a public page `work.py --neutral` writes a file with no titles.

## Languages

English, German, Spanish, French, Russian and Ukrainian. The English text is the
key in `lang/<code>.json`; `i18n.js` is the loader of the FreeUnit game pages, so
both share the choice of the reader. The translations are by a model, and no
native speaker has read them. Titles from GitHub are not translated.

## Install

```sh
install -d -m 755 /srv/freeunit-site/control
install -m 644 public/index.html public/app.js public/team.js public/team.json public/logs.js public/app.css public/i18n.js /srv/freeunit-site/control/
install -D -m 644 -t /srv/freeunit-site/control/lang public/lang/*.json
curl -fsS -o /srv/freeunit-site/control/state.json \
  https://raw.githubusercontent.com/andypost/freeunit-model/state/state.json
```

[config.json](config.json) holds the routes. On a server with other routes, add
only its first four, before the routes of the site, and add the `host` of the
site to each `match`. Save the present configuration first
(`GET /config`); to go back, `PUT` it again and remove the folder.

## Behind an access key

[config.key.json](config.key.json) shows the page only to a browser that has
the key. Without it `/control/` is a page that asks for the key (`login/`), and
all other paths are `404`. There is no program on the server: the page keeps
the key in a cookie, and the route compares the cookie. Every answer to the right
key sets the cookie again for 90 days with `HttpOnly`, so no script can read it.

1. Keep the files outside the folder that the site serves:
   `/srv/freeunit-control/control/` for the page, and
   `/srv/freeunit-control/login/control/` for the files of `login/`, `i18n.js`
   and `lang/`, which both pages load from there.
2. Put a random value in place of `@KEY@` before the first `PUT`. It is a
   placeholder that everybody can read here.
3. Run [control-key.sh](control-key.sh) on the server: `control-key renew admin`.
   It makes a new key and prints it once.

Give everybody a key of their own, programs too:

```sh
control-key add test-bot      # prints the key of the new name
control-key list
control-key renew test-bot    # the old key stops working
control-key remove test-bot   # the other keys keep working
control-key add ci-run 2h     # a key with an end
```

`add` copies the route of a key that is there, but without the files that only
the owner may read: `work.json`. The key of the owner is the one from
`config.key.json`, so change it with `renew`, never with `remove` and `add`.
Before 2026-12-27 `add` copied `work.json`, too. Give each name from that time a
new key, with `remove` and `add`; `renew` keeps the addresses of the old route.

FreeUnit cannot compare times, so cron must run `control-key prune`, for
example every 15 minutes. A key lives until the first run after its end.

Each name is one route, with the name in its `X-Control-User` response header.
The page shows it, and an access log can record it:

```json
{
  "path": "/var/log/control.log",
  "if": "$response_header_x_control_user",
  "format": "$time_local $response_header_x_control_user $status $request_line"
}
```

FreeUnit has one `access_log` for all sites, so on a server that has one, add
the variable to its format. Never log `$cookie_control_key`, `$header_cookie` or
`$response_header_set_cookie`: FreeUnit warns about the last two and writes them.

A program sends the key as a cookie. With the key in a file:

```sh
{ printf 'Cookie: control_key='; cat .key.test-bot; } |
  curl -fsS -H @- https://example.org/control/state.json
```

### Rights

Today every key opens the same page, and there is nothing to do there but read.
If actions come, the route decides who may call them, not the page:

| Right | May | For |
|---|---|---|
| `read` | see the page and the data, without `work.json` | every key |
| `test` | also start a test run | the test bot |
| `admin` | everything | the owner |

An action gets an address of its own, for example `POST /control/run/tests`,
and a route for each key that has the right. A key without the right gets `404`
from FreeUnit before any program sees the request. This is a proposal: no
action and no such route exists.

### Limits

A name says whose key was used, not who used it.
The keys need HTTPS. They are readable in `GET /config` and in saved copies of
the configuration, so keep those for the administrator only.

## Check

```sh
python3 -I tests/test_public.py                                          # files only
CONTROL_PUBLIC_URL=http://127.0.0.1:8080 python3 -I tests/test_public.py # with a server
CONTROL_PUBLIC_URL=http://localhost:8080 CONTROL_KEY_FILE=.key.test-bot CONTROL_USER=test-bot \
  node tests/browser.js                                                  # sign-in in a browser
```

The browser test only reads, so it can also run against the live site with the
key of the test bot.
