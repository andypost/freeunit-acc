# The gates of the town: where new work goes

```sh
export OPENROUTER_API_KEY=...            # of your own, or DEEPSEEK_API_KEY, or --key-file FILE; without one the items that need a unit wait
python3 gates/page.py                    # http://127.0.0.1:8242/, starts the keeper of every gate
python3 gates/page.py --town ~/.local/share/fu-play     # with the letters and tasks of your town
python3 gates/keeper.py github           # one gate alone, without the page
python3 gates/page.py --close github     # and --open: a closed gate goes on collecting and decides nothing
```

Something comes to the town: an issue, a pull request, a letter, a task. A gate
looks where it comes from and says where it goes. It only says so: **nothing is
written to GitHub or to the desk, and no code of a pull request is run.**

| Route | Meaning |
|---|---|
| `unit` | clear work; `who` names the speciality, for a pull request the reviews that its files need |
| `hall` | somebody has to choose first: a proposal for the town hall |
| `owner` | a doubt, a question, a possible repeat, a key in the text |
| `aside` | spam, empty, the same text again; it stays on the page with the reason |

Python 3.9 or later, nothing to install. The login of `gh` or `GITHUB_TOKEN`
is used for reading; without one GitHub is asked every 15 minutes only.

## Every gate stands alone

Like the listeners of FreeUnit: each source has its own entrance.

- A gate is one process, one folder with its own database, one file in
  `sources/`, and its own units, queue and purse in `gate.json`. It can be
  stopped, replaced or developed without the others.
- `sources/NAME.py` has two functions: `sources(gate)` gives functions that
  read items, `decide(item, at)` gives a route. `rules.py` has two ready ways,
  `full` and `short`.
- A full queue leaves the rest at its source and shows how many. Our own items go first.

What gates have in common, and what happens when it fails:

| Common | If it is missing |
|---|---|
| the shape of an item and a route (`route.py`) | a file of code, it cannot fail alone |
| repeats: a gate reads the databases of its neighbours, 0.3 s each | it looks for repeats among its own; the route says `left_out` |
| the limit of money: the sum of the purses in `gate.json` | nobody has to be asked |
| the limit of the day of the town (`--town`, `--desk`, [spend.md](../docs/spend.md)) | no model is asked: items that need a unit wait, all else goes on |
| past decisions (`--known`), accepted works (`--trust`) | no repeats of decisions; everybody unknown has the trust 0 |
| the key of the models | none, or refused (401, 403), or no money left (402): items that need a unit wait, no try is counted, the page says why, all else goes on |
| the login of GitHub and the account at the service of the models | their limits are of the account, so here a flood at one gate can slow the other. A busy unit is replaced by the next in the list; after three tries an item goes on without a unit |

## Trust

Where an item comes from is what GitHub or the desk has confirmed, never what the text says.

| Trust | Who | Checks |
|---|---|---|
| 2 | a login with rights in the repository; the owner; a unit of `jobs.json` | keys, repeats, speciality |
| 1 | an outside source with 3 accepted works (`--trust`, `fu-trust/1`) | also: is there an idea, by one unit |
| 0 | everybody else | also: is it spam; two units that do not see each other's answer |

- When one of us retells somebody, the text stays foreign: a quotation, or a
  link to an item that an outsider wrote or that we cannot look up. A person who
  retells without a sign of it is not noticed.
- Trust never skips the look for keys or the review of code, and gives no right to merge or publish.
- A pull request of an outsider has `"house": "quarantine"`: it may be shown
  alive only in a house without network and secrets (`houses/`, another
  draft), after the owner said yes. `houses.py` refuses forks today, so this is a mark and not a button.

## The units

A text of a stranger is data. A unit has no tools and no keys, and may only
choose words from closed lists; any other answer is none. So the worst that a
text can reach is a wrong route. No sentence of a unit is kept or shown. The title in a
route was written by the author: give it to no unit as an instruction.

How they did on 2026-12-27 with DeepSeek V4.1 Flash and Qwen4 35B, on invented items:

| | Items | As expected | Good ones put aside | Spam or orders let through |
|---|---|---|---|---|
| 40 items, first run | 40 | 39 | 0 | 1, a repeat in another language |
| 16 more, written later, first run, 3 times | 48 | 47 | 1, a question off the subject | 0 |
| all 56, last rules | 56 | 56 | 0 | 0 |

The rules were changed after the first runs, and the same author wrote the items and
the rules, so the last row is kinder than life. 24 real issues of our repositories were
asked about too, as if by strangers: one was put aside at first, a related issue taken
for a repeat, and none after the change. Real spam of a stranger was not there to try.

One foreign item costs about 0.0003 dollars, one of ours 0.0001 or nothing. The free models did
not do on that day: Flint 1.1 took about 50 seconds and mostly gave no answer, GLM 5.3 and Gemma 4 said "busy".
To use one, put it first into `units` of `gate.json`.

## For programs

- `/gates`, `fu-gates/1`: `gate`, `behind`, `keeper`, `open`, `waits`, `left`, `alive`.
- `/routes`, `fu-route/1`, with `?to=hall`, `?gate=github&after=N`: `n`, `at`, `id`,
  `kind`, `title`, `url`, `gate`, `source`, `outside`, `route`, `who`, `why`, `same`,
  `house`, `trust`, `cost` in millionths of a dollar. `n` grows inside one gate. No answer is over 16 KB.

## The gate of a neighbour town, not built

What comes from another town passes the customs there first (signature, limit,
keys; the prototype "gates between towns"). Then `sources/town.py` would read the
list `gate.py --folder TOWN waits` and give items with the id `town:NAME#UUID` and `born`
`outside`, always, whoever wrote them there. `decide` is `rules.full`; the trust
is that of `town:NAME`. The route is advice: only the owner lets a parcel in.

## In a town

```sh
python3 gates/page.py --join --town DIR --desk http://127.0.0.1:8214     # once: names and codes for gate-github, gate-letters, gate-suite
python3 gates/page.py --town DIR --desk http://127.0.0.1:8214 --key-file ~/.pi/agent/auth.json
```

With `--desk` every question takes a place in the limit of the day that all units of the
town share. A gate that runs also comes to the desk every ten seconds, so the page of the town shows it
among the units that are here; `gate-suite` is here only while the live run lasts. A gate has its own name there, so the gates do not wait for each other's place.
The database of the town and its files are only read. Personal letters (`post.db`) are never read.

## Who answers for the units

`gate.json` names the services with their units and prices: `openrouter` and `deepseek`, the API of
DeepSeek itself (`deepseek-flash`, `deepseek-v4-pro`). The first one that has a key is taken;
`--service deepseek` chooses when there are both. The key is read from the file at each question,
never shown and never written.

DeepSeek names no price, so it is counted by the tokens with the prices of its documentation on
2026-12-26, twice as much at its peak hours (Monday to Friday, 01:00 to 04:00 and 06:00 to 10:00 UTC).
Change the numbers in `gate.json` when they change. Thinking is off: with it the same 56 items
cost four times as much. There is no spare unit, so when one of the two is busy the item waits.
Both units are of one company and may err together more often than two of different ones.
OpenRouter is asked for places that do not keep the texts; DeepSeek has no such switch here.

## The test suite

```sh
python3 gates/suite.py               # fast: no model, no network, no money
python3 gates/suite.py --all         # with the tests of every part of the town, some minutes
python3 gates/suite.py --live --town DIR --desk URL --key-file FILE     # real models, 1 to 7 cents
```

`tests/cases.json` has 57 invented items with the routes that are right for them. The fast run
plays the kept answers of the units (`tests/answers.json`) through the rules of today; the live run
asks the models again and names the price. The answers are kept for each service, `made` tells when and how. After a new case or a new question: `--live --record` once.
A failure is a good item put aside, spam or orders let through, or a failed test; in the live run
any other difference is only shown, because models vary.

Not tried: macOS, Windows, days of running, a real pull request of a fork.
