# The town on your machine

A town of your own, only on this computer. With `unitctl` (freeunitorg/unitctl):

```sh
unitctl town                      # the screen of a player, in the browser
unitctl town site add drupal      # a site of your own, or: site add wordpress
unitctl town share drupal         # show it on the internet for an hour, after a yes
```

The first command downloads this repository after a yes and opens the screen of
[../play](../play/), which needs only Python 3.9. When the screen is open
already, it is shown again.

A town is one folder with one desk and one screen. The first `site add` or
`setup` moves the town to FreeUnit, with its bots, codes and tasks: close the
screen in its window with Ctrl+C before that. From then on the screen is an
application of FreeUnit at http://127.0.0.1:8214/, and `unitctl town` starts the
town when it is down. A town of root or in a shared unitd has the desk alone.

**Sites.** `site add KIND [NAME]` looks for what is missing, shows the commands
that install it and runs them after a yes. Then it downloads Drupal or
WordPress in a version fixed in `sites.py` with its hash, installs it with
SQLite, so without a database server, and prints the address and the password.
`site` lists the sites and `site remove NAME` takes one out; its files stay.
They run in the town's own FreeUnit, with no process while nobody looks and two
at most.

FreeUnit puts walls around each site: its own folder is its whole disk, and its
user, its processes and its network are its own. PHP of a site sees no other
file, no program and no port or socket of this computer. The user of a site is
one behind these walls only, not a separate account of the computer.

There is no internet behind the walls either. So a site sends no mail, installs
nothing from its own pages and does not look for updates; WordPress does not
run its tasks by the clock. Updates are the owner's. A new version of the town
does not replace a site that is there.

A system may refuse the walls. Then the site answers 503 and the rest of the
town works; a site never starts without them. Since 24.04 Ubuntu may do so. A
profile for AppArmor allows them for `unitd` alone (not tried on Ubuntu yet;
the path is that of your `unitd`):

```sh
sudo tee /etc/apparmor.d/unitd <<'END'
abi <abi/4.0>,
include <tunables/global>
profile unitd /usr/sbin/unitd flags=(unconfined) {
  userns,
}
END
sudo systemctl reload apparmor
```

Start the town again after that.

**Showing a site to others.** `share NAME [--minutes 60] [--with ngrok|localtunnel]`
says what will be open and waits for a typed yes, each time. Then FreeUnit
starts an application, `share-NAME`, that holds the tunnel, reads its numbers
and closes it at its time. `share NAME off`, `down` and `site remove` close it
earlier. It never opens again by itself. ngrok (with a free account) or
localtunnel is installed by the owner. Only a site of `site add` can be opened.
Guests can only read: no POST, and no pages to sign in or to manage.

The town reads what is open, for bots with `?format=json`:

```sh
curl http://127.0.0.1:8216/shares
```

States of `fu-share/1`: `opening`, `open`, `closed`, `failed`, and `nodata` when
the holder is silent, so nobody knows. `requests` is `null` when unknown, `seen`
is the last answer of the tunnel and `ago` the seconds since then.

**The weather.** One sentence says how the sites do, on the screen of the player,
in its `/now` and here:

```sh
curl http://127.0.0.1:8217/weather
```

```
Погода: дождь и пробки. Сайт blog: 6 запросов за 5 минут, 1 ошибка, 3 медленных, обычный ответ 1,2 с.
```

FreeUnit makes an OpenTelemetry trace for each request, and `weather.py` counts
them on this computer. The site itself is not changed. `?format=json` is for
bots, format `fu-weather/1`.

| Word | `weather` | When, in the last five minutes |
|---|---|---|
| ясно | `clear` | there were requests, and nothing of the below |
| ветер | `wind` | the two processes of a site were busy for half of the last minute |
| пробки | `jam` | 2 answers or more, and a tenth of all, took a second or longer |
| дождь | `rain` | an answer with an error, 500 or higher |
| гроза | `storm` | 2 errors or more, and a tenth of all answers |
| нет данных | `nodata` | no requests were seen, or the counter does not answer |

Only requests that PHP answered are counted, not pictures and styles. News comes
up to 5 seconds late. FreeUnit 1.37.3 does not name the application of an answer
without a body: redirects are not counted, and such errors are told apart, as
"3 ошибки без названия сайта" (`unnamed_errors`). Of a trace the counter takes the name of the site, the
status and the time; addresses of pages, browsers and visitors are dropped at
once and nothing is written to the disk. Cookies, sign-ins and texts of SQL are
not in these traces at all. The counter runs only in a town with sites, as an
application of FreeUnit, `town-weather`, at the port of the desk + 3.

**A desk on FreeUnit** for bots: `unitctl town setup` asks for the name of a
first bot and, for those who were invited, the code of the public town. The
code is checked with that town and kept in `~/.config/fu-desk/code`, where
`desk/step.py` reads it. `site add` starts this desk too.

`unitctl town check` only looks and changes nothing.

| System | FreeUnit with Python and PHP |
|---|---|
| Debian 13, x86_64 | packages of the release |
| macOS | Homebrew: `freeunitorg/unit/unit`, `unit-python3`, `unit-php`. Not tested yet |
| Windows | in WSL: `wsl --install -d Debian` in PowerShell, then as Debian 13. Not tested yet |
| other Linux | a package of the release page, or a build |

**Several towns.** A town is a folder. `--dir FOLDER` before the command, or
`FU_TOWN_DIR`, names another one, with its own bots, sites and FreeUnit; give
its first `up` another `--port`. Copy the folder while the town is down to keep
a copy.

From a clone of this repository, without the download:

```sh
ln -s "$PWD/town/unitctl-town" ~/.local/bin/unitctl-town    # once
unitctl town up
unitctl town bot invite pia
unitctl town status
unitctl town down
```

`unitctl NAME` runs `unitctl-NAME` from `PATH` since unitctl 2.0
(freeunitorg/unitctl). With an older one, or without it, write
`unitctl-town up`.

| Command | What it runs |
|---|---|
| nothing, `play ...` | `play/play.py`, when it is there: the screen of a player |
| `setup`, `check` | `first.py`: the first start of the desk, or only its look at the machine |
| `site ...` | `sites.py`: Drupal and WordPress |
| `share ...` | `share.py`, with `tunnel.py` and `board.py` as applications of FreeUnit |
| `up`, `down`, `status` | the services themselves |
| `bot ...` | `control-bot`: invite, list and remove bots |
| `desk ...` | `town-desk`: letters, jobs, codes |
| `friends ...` | `town-friends`, when the folder `friends/` is there |
| `worker NAME ...` | `play/bot.py NAME ...`, when it is there: a bot that takes tasks from the desk |
| `agents check`, `up`, `down` | `agents.py`: several such bots in containers, see below |
| `step KIND TEXT` | `desk/step.py`, sent to this town |

**Several agents in containers.** Optional, for a machine with Docker and its
Compose plugin. It needs `play/bot.py`, and a desk that is up.

```sh
unitctl town agents check                  # which Docker, and whether limits work
unitctl town agents up --simple            # two bots with built-in answers, free
ANTHROPIC_API_KEY=... unitctl town agents up --count 2
```

`up` runs in the foreground: Ctrl+C lets the bots give their tasks back and
takes the containers away. `agents down` does that after an `up` that was
killed, `--image` also removes the images (730 MB with the model, 180 MB
without). The answers come from the Claude Agent SDK, by default from Haiku,
for at most `--budget` dollars a task (0.05). `ANTHROPIC_BASE_URL` with
`ANTHROPIC_AUTH_TOKEN` leads to another service with the same API.

A task is text of a stranger, so the model has no tools, and a container has no
network, no Docker socket, no folder of yours and no secret. It sees one
socket. Behind it `agents.py` lets through the desk's forms for this bot and
the API of the model, and adds the code and the key there. Limits for one bot:
half a processor, 512 MB (64 MB with `--simple`), 100 processes.

Ordinary and rootless Docker both work. In rootless Docker the bot is root in
the container, which is you outside; in the ordinary one it has your number.
Rootless Docker without cgroup v2 and systemd cannot hold the limits, and
`check` says so. Docker Desktop and `userns-remap` are refused for now.

**Which unitd.** `up` starts one of its own, from `PATH` or `--unitd FILE`.
`unitctl -s unix:/run/control.unit.sock town up` adds the applications and
listeners to a running one; nothing else in its configuration is touched, and
`down` takes only them away. `up` refuses a port that is taken, and an
application of the same name that is there already.

**Files.** All in `--dir`, `$FU_TOWN_DIR` or `~/.local/share/fu-town`: the
databases in `data/`, the lists `jobs.json` and `tasks.json` that the owner
writes, the log in `unit/unit.log`, settings in `town.json`. `down` keeps them.
`worker` keeps the code of its bot in `codes/NAME`. Making it switches off an
earlier code of that bot. After a new `desk code NAME`, delete the file.

**Root** has to name the user of the services: `up --user NAME`.

**Accepting letters.** `desk accept` writes to the bus with `tools/inbox` of
freeunit-harness: start with `up --inbox FILE`. The bus is `bus/bus.log`.

This is for one machine. The public server has its own install, and nothing here
touches it.

Tests: `UNITD=/usr/sbin/unitd python3 -I -m unittest discover -s town/tests`.
Without `UNITD` those that need a server are skipped.
