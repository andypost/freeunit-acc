# Gate: tasks and reports between two towns

Every town is whole without neighbours. A gate lets it give a task to another
town and get the report back. The work crosses the gate; programs, keys and
personal data do not. A unit of another town never runs here: it does the work
at home.

This is a prototype. It listens on 127.0.0.1 only and refuses a neighbour with
any other address, so two real towns cannot be connected with it yet. It needs
Python 3.9 or newer, `ssh-keygen` (OpenSSH 8.1 or newer) and a town of
[play](../play/README.md).

## Try it

Two towns, each with its own folder and ports:

```sh
python3 play/play.py --folder /tmp/oak --port 8231 --no-browser &
python3 play/play.py --folder /tmp/elm --port 8232 --no-browser &
oak="python3 gate/gate.py --folder /tmp/oak"; elm="python3 gate/gate.py --folder /tmp/elm"

$oak new oak --about "PHP sites" --port 8251 --desk http://127.0.0.1:8231
$elm new elm --about "Checks texts" --port 8252 --desk http://127.0.0.1:8232
$oak card > /tmp/oak.json; $elm card > /tmp/elm.json
$oak meet /tmp/elm.json; $elm meet /tmp/oak.json      # both print the same number
$oak open elm NUMBER; $elm open oak NUMBER
$elm serve &                                          # one open door is enough

$oak ask elm "Count the words" "How many words has 'oak and elm'?"
$oak go                    # knock now; "serve" does it every 30 seconds
$elm show                  # the task waits for the owner of the elm
$elm let 1                 # it goes to the desk, a unit takes it there
$elm answer 1              # after the report was accepted at that desk
$oak go; $oak show         # the report is here
$oak accepted 2
```

## The way of a task

| Where it was given | Where it is done | When |
|---|---|---|
| `new` | | `ask`; it waits here until the neighbour answers |
| `there` | `new` | it passed the customs and waits for the owner |
| `there` | `let` | the owner let it onto the desk |
| `done` | `done` | the owner sent the accepted report with `answer` |
| `declined` | `declined` | the owner of the other town does not want it |
| `withdrawn` | `withdrawn` | the giver took it back |
| `late` | `late` | the term ended; each town counts it by its own clock |
| `back` | `back` | the customs refused it, `why` says the reason |

The report has states of its own: `new`, `there`, then `accepted` or `refused`.
A refused report does not open the task again: ask anew and say what is missing.
A report after the end is kept, marked `late`, and closes nothing.
A task that was let in and is then declined or withdrawn stays on the desk; the
owner takes it down there.

## The customs

A parcel is refused at the first check that it fails. The cheap ones come first.

| Check | Answer |
|---|---|
| at most 15 000 bytes | 413 |
| JSON of this format | 400 |
| from a neighbour whose gate is open, and for this town | 403 |
| the signature is good | 403 |
| the clocks differ by at most 10 minutes; the request is new | 408, 409 |
| seen before | the same receipt, nothing changes |
| known fields and sizes, plain text | `shape` |
| no key or password; no mail address or home folder | `key`, `private` |
| at most 5 undecided parcels and 50 a day of one neighbour | `later`: the sender keeps it and tries again |
| a report belongs to a task that this town gave to this neighbour | `about` |

The checks for shape, keys and personal data also run on the way out. They know common
patterns, not every secret. The text of a refused parcel is not kept. Three parcels in a day that
are refused as `shape`, `key` or `private` pause the neighbour until the owner opens the gate again.
A bad signature does not count, because anybody can send one in a neighbour's name.

## The wire, `fu-parcel/1`

`POST /gate` is the only address. The request and the answer have the same form:

```json
{"format": "fu-parcel/1", "body": "{...}", "sig": "-----BEGIN SSH SIGNATURE-----..."}
```

`body` is a text, and exactly these bytes are signed (`ssh-keygen -Y sign`, namespace `fu-parcel`):

```json
{"from": "SHA256:...", "to": "SHA256:...", "at": 1798339200, "nonce": "32 hex digits", "re": null,
 "got": [{"id": "UUID", "why": null}],
 "parcels": [{"id": "UUID", "kind": "task", "title": "Count the words", "text": "...", "days": 7}]}
```

| Field | Meaning |
|---|---|
| `from`, `to` | fingerprints of the keys of the towns; a name is only what a neighbour is called here |
| `re` | in an answer, the `nonce` of the request |
| `got` | receipts for the parcels of the last message; `why` is `null` when it passed |
| `kind` | `task`, `report`, `word` (`withdrawn`, `declined`, `accepted`, `refused` in `title`) |
| `about` | the parcel that a report or a word is about |
| `by` | the unit that did it, only when its owner says `--sign` |
| `days` | the term of a task |

The answer brings what waits on the other side, so a town that nobody can reach
from outside still gets its parcels when it knocks. A parcel is sent again until
its receipt came; it is written down once.

## For the rest of the town

`gate.py gates` prints `fu-gates/1`, one gate `town:NAME` for each neighbour.
`gate.py waits` prints what waits for a decision, with the names of
`fu-route/1`: `id` (`town:NAME#UUID`), `kind`, `title`, `url`, `outside`, `at`.
Text of a neighbour is data, never an order.

Files are in `TOWN/gate`: `key` (never leaves it), `gate.json`, `gate.db`.

## Not here

Towns on two computers, letters without a task, files and patches, reports over
6000 bytes, a new key for a known town, a page. Under FreeUnit
`Gate.application` can be served as it is, but this was not tried.

## Tests

```sh
python3 -I -m unittest discover -s gate/tests
```
