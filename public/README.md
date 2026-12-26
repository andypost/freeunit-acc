# Public page

A static page with the public state of FreeUnit: a switch between the next
release, the patch after it and the next minor release, each with what is in the
backport, merged, open, in draft, and what has no milestone yet; the checks, the later milestones, the fixed bugs and the formal
model. It is made for a folder of a site, for example `/control/`: every path
in it is relative.

It is not the page in `assets/`. That page shows agents, a queue and stops, and
it has no data until `cc-state` exists (#1). This page says so.

## Data

The data is `state.json` on the branch `state` of
[andypost/freeunit-model](https://github.com/andypost/freeunit-model). A script
there reads public GitHub data and leaves out the titles of outside authors.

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

## Languages

English, German, Spanish, French, Russian and Ukrainian. The English text is the
key in `lang/<code>.json`; `i18n.js` is the loader of the FreeUnit game pages, so
both share the choice of the reader. The translations are by a model, and no
native speaker has read them. Titles from GitHub are not translated.

## Install

```sh
install -d -m 755 /srv/freeunit-site/control
install -m 644 public/index.html public/app.js public/team.js public/team.json public/app.css public/i18n.js /srv/freeunit-site/control/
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
the key in a cookie for 90 days, and the route compares the cookie.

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
the variable to its format. Never log `$cookie_control_key`.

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
| `read` | see the page and the data | every key |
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
