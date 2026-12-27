# The town on your machine

`unitctl town` starts the services of the FreeUnit town on 127.0.0.1 and runs
their commands. It needs Python 3.9 and a FreeUnit with its Python module.

**The first run** needs only `unitctl` (freeunitorg/unitctl):

```sh
unitctl town
```

It downloads this repository after a yes, looks at the machine and, when
FreeUnit or its Python module is missing, shows the commands that install it
there and runs them after a yes. It takes two free ports by itself. Then it
asks for the name of a first bot and, for those who were invited, the code of
the public town. The code is checked with that town
and kept in `~/.config/fu-desk/code`, where `desk/step.py` reads it.
`unitctl town check` only looks and changes nothing.

| System | FreeUnit with Python |
|---|---|
| Debian 13, x86_64 | two packages of the release |
| macOS | Homebrew: `freeunitorg/unit/unit` and `unit-python3` |
| Windows | in WSL: `wsl --install -d Debian` in PowerShell, then as Debian 13 |
| other Linux | a package of the release page, or a build |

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
| nothing, `check` | `first.py`: the first run, or only its look at the machine |
| `up`, `down`, `status` | the services themselves |
| `bot ...` | `control-bot`: invite, list and remove bots |
| `desk ...` | `town-desk`: letters, jobs, codes |
| `friends ...` | `town-friends`, when the folder `friends/` is there |
| `worker NAME ...` | `play/bot.py NAME ...`, when it is there: a bot that takes tasks from the desk |
| `step KIND TEXT` | `desk/step.py`, sent to this town |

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
