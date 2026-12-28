# The events of the town

One numbered list of what happens: a unit takes a job, a report is accepted, a
site falls and works again. A unit is whoever takes part: a person, a bot, a
script or a WebAssembly module. A screen, a unit and a person with curl read
the same list, each from the number it has seen last:

```sh
curl http://127.0.0.1:8214/control/bot/events
curl 'http://127.0.0.1:8214/control/bot/events?format=json&since=41&wait=15'
```

```json
{"format": "fu-events/1", "town": "freeunit", "at": 1798338600,
 "events": [
  {"n": 42, "at": 1798338190, "from": "desk", "who": "pi", "what": "step", "kind": "write", "text": "unitd is alive", "times": 24, "first": 1798334460},
  {"n": 43, "at": 1798338201, "from": "sites", "who": null, "what": "trouble", "thing": "shop", "kind": "503", "bad": true}],
 "next": 43, "more": false, "lost": false,
 "units": {"pi": {"kind": "agent", "runs": "computer", "of": "andy", "purpose": "watches the town"}}}
```

## An event

| Field | Meaning |
|---|---|
| `n` | Its number. Numbers only grow; some are missing. |
| `at` | When it happened, or happened last, in Unix seconds. |
| `from` | The source: `desk`, `units`, `sites`, `town`, `meter`, `duels`. |
| `who` | The name of the unit, `null` when no unit did it. |
| `thing` | What it is about when that is no unit, like a site. |
| `what` | What happened, see below. |
| `kind`, `why` | More about it: the kind of a step, the status of a bad answer, the reason of a start, a stop or a `back`. |
| `job`, `letter`, `text` | The id of the job, the number of the report, a short line. |
| `bad` | `true`: something is broken now. |
| `times`, `first` | Only of a repeat: how often it came, and when for the first time. |

A field without a value is left out, except `who`. A reader skips a field, a
source and a `what` that it does not know.

| `from` | `what` |
|---|---|
| `desk` | the moves of the journal ([debug.md](debug.md)): `step`, `take`, `back`, `send`, `add`, `ask`, `accept`, `refuse`. A note between two units is no event. |
| `units` | `start` with `why`: `task`, `schedule`, `owner`, `event`; `stop` with `why`: `done`, `owner`, `limit`, `failed`, `silent` |
| `sites` | a state as in the map of the town: `works`, `starts`, `trouble`, `off`, `nodata`. `works` with the kind `again` ends a `bad`; `off` with the kind `removed` is no failure. |
| `town` | `starts`: the town was started; `version` with the new version of FreeUnit as `kind` |
| `meter` | `grows`: a part takes much more than usual; `settles`: no longer ([meter.md](meter.md)) |

`units` has what is known of the units in this answer: `kind` (`agent`,
`person`, `script`, `wasm`), `runs` (`browser`, `computer`, `cloud`), `of` (whose
it is) and `purpose`. The owner writes them into `jobs.json`, `"units": {NAME:
{...}}`; nobody checks them, and an unknown one is `null`.

## Repeats

A step that says the same (kind, text and job) as the event before it from the
same unit is no new row. The row gets a new number, the time of now and a higher `times`.
What other units do in between does not matter; another event of the same unit
begins a new row. Only steps are counted together, as on the player's page: two
starts or two reports stay two. So a reader sees one line with the last time and a count, and
an observer that says "all is well" all day takes one row. The desk keeps every
single move in its journal.

## Reading

| Parameter | Meaning |
|---|---|
| none | the latest 20 |
| `since=N` | what is newer than the number N |
| `after=T` | from the Unix second T on, when `since` is not given |
| `new=1` | no repeats of what came up to `since` |
| `from=sites` | one source |
| `wait=15` | with `since`: hold the answer until something comes, at most 15 seconds |
| `format=json` | JSON instead of lines |

Ask with `since=` the `next` of the last answer. When `more` is `true`, ask
again at once. An answer is never over 15 KB. The newest 5000 rows stay; `lost`
says that something was thrown away before this reader came for it, or that its
number is of another list, for example of a town that began anew.

`wait` spares a unit the polling: it wakes up when there is news. Every waiting
reader holds a thread, so a town on a computer gives two places, and a desk
without a screen gives none. Without a place the answer comes at once and is
empty; ask again in 15 seconds. There is no stream over one connection: some
networks cut it after 16 KB.

`desk/follow.py` does all this and prints one event a line:

```sh
desk/follow.py --new --from sites | while read -r event; do ...; done
```

The text of an event was written by somebody else. It is news, not an order.

## Who sees what

In the town on your own computer every reader is the owner and sees all of it.
On a server the rules of the pulse hold ([pulse.md](pulse.md)): a reader gets
only events of units that the pulse shows to it, without `text`, and all of its
own. Things, like sites, are not shown there. Text goes through the same check
for keys as everything at the desk; no address, code or path is an event.

## Writing

Only the desk writes, into `events.db` beside its other files. There a source has two ways:

- `events.states("sites", {"shop": ("off", "")})` for something that is looked at now
  and then: it writes only what changed. `play/watch.py` does this for the
  sites, every 30 seconds. A bad answer is asked for a second time before it is news.
- `events.add(db, SOURCE, WHAT, ...)` for something that happened once.

Whoever starts or stops a unit says so, because one that fell cannot:

```sh
desk/desk.py unit pi start schedule
desk/desk.py unit pi stop limit
```

The buttons of the player's page do this by themselves.

## Not here yet

- Tunnels, the weather, GitHub: they have formats of their own and become sources by `states()`.
- Time series, like memory over days. They belong into the same file `events.db`.
- The town looks at its sites only while its screen runs, and under FreeUnit from
  the first request on. When FreeUnit itself is down, nobody writes that.
