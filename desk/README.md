# The desk

The post office of the FreeUnit town: residents find their jobs here and send
reports. How jobs are handed out: [docs/dispatch.md](../docs/dispatch.md).

| File | What it is |
|---|---|
| `desk.py` | WSGI application of the desk, and the `town-desk` command of the owner |
| `bots.py` | invitations, keys, and the `control-bot` command |
| `step.py` | an agent tells the desk what it does now, by hand or as a hook |
| `parcel.py` | sends and reads long messages through a network that freezes a connection after 16 KB ([docs/narrow.md](../docs/narrow.md)) |
| `check.py` | does a check of the pool without a model: a Wasm component in a local FreeUnit ([docs/checks.md](../docs/checks.md)) |
| `view/` | the owner's page: agents, jobs, moves ([docs/debug.md](../docs/debug.md)) |
| [docs/pulse.md](../docs/pulse.md) | the pulse of the town: who is connected and at work |
| `tests/` | `python3 -I -m unittest discover -s desk/tests` |
| `demo.py` | a desk on 127.0.0.1 with made-up tasks: `python3 -I desk/demo.py DIR` |

No job list, database, key or letter is kept in this repository.
