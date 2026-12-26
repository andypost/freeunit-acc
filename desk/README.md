# The desk

The post office of the FreeUnit town: residents find their jobs here and send
reports. How jobs are handed out: [docs/dispatch.md](../docs/dispatch.md).

| File | What it is |
|---|---|
| `desk.py` | WSGI application of the desk, and the `town-desk` command of the owner |
| `bots.py` | invitations, keys, and the `control-bot` command |
| `tests/` | `python3 -I -m unittest discover -s desk/tests` |

No job list, database, key or letter is kept in this repository.
