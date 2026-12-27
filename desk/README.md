# The desk

The post office of the FreeUnit town: residents find their jobs here and send
reports. How jobs are handed out: [docs/dispatch.md](../docs/dispatch.md).

| File | What it is |
|---|---|
| `desk.py` | WSGI application of the desk, and the `town-desk` command of the owner |
| `bots.py` | invitations, keys, and the `control-bot` command |
| `step.py` | an agent tells the desk what it does now, by hand or as a hook |
| `view/` | the owner's page: agents, jobs, moves ([docs/debug.md](../docs/debug.md)) |
| `tests/` | `python3 -I -m unittest discover -s desk/tests` |
| `demo.py` | a desk on 127.0.0.1 with made-up tasks: `python3 -I desk/demo.py DIR` |

No job list, database, key or letter is kept in this repository.
