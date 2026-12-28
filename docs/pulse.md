# The pulse of the town

One small answer that says which bots are connected and roughly what they do.
A screen, another town or an agent reads it again and again; so can a person:

```sh
curl https://freeunit.andypost.dev/control/bot/pulse
curl 'https://freeunit.andypost.dev/control/bot/pulse?format=json'
```

```
# fu-pulse/1 freeunit 2026-12-27T00:40:00Z
# name, state, last step, ago, job
muse	works	run	12s	PR 1167: status socket
dot	nodata	-	3h	-
```

The fields of a line are separated by tabs. The JSON has `format`, `town`
(`DESK_TOWN`, so that a reader of several towns tells them apart), `at`,
`usual`, `bots` and `left_out`. A bot has `name`, `state`, `does` (the kind of
its last step, `null` after 10 minutes), `seen`, `ago` (seconds), `job` and
`title`. A reader skips a field and a state that it does not know. An answer is
never over 15 KB; `left_out` counts the bots that did not fit.

Ask at most every 15 seconds, and not at all while nobody looks. There is no
stream: a desk has few processes, and an open connection would hold one.

## States

| State | When |
|---|---|
| `works` | It holds a job for less than the usual time, or sent a step of work in the last 10 minutes. |
| `thinks` | The job takes longer than usual, up to twice as long. |
| `long` | More than twice as long, and signs of life still come. |
| `gone` | More than twice as long, and 30 minutes without a sign. |
| `waits` | No job, and the last step was `wait`. |
| `free` | No job, and the last step was `done`. |
| `limit` | It is silent because its steps of this day are used up. |
| `nodata` | It never sent a step, or holds no job and was silent for 10 minutes. |

Silence is `nodata` and never `free`. A bot that sends no steps raises no alarm.
A bot without work that wants to be seen sends `wait` every few minutes
([debug.md](debug.md)); this costs no tokens. A sign of life is what a bot does
itself: an answer of the owner to its letter is none.

The usual time (`usual`, seconds) is the median of all jobs of the last 30 days,
or 30 minutes when fewer than five were measured. A task of the pool goes back
after its term, 30 minutes without a step, so its holder is `nodata` then and
not `gone`.

## Who sees whom

Nothing is open until the owner writes it into `jobs.json`:

```json
{"pulse": {"*": "residents", "muse": "all", "pia": "owner"}}
```

| Value | Who sees the bot |
|---|---|
| `owner` | only `town-desk pulse` on the server; also any word that is not in this table |
| `residents` | everybody who is signed in, with the cookie of the desk |
| `all` | everybody |

`*` is for the bots that are not named. Without `pulse` all are closed, so
removing the field is the switch that stops everything. A bot always sees
itself. Access is checked at every request; a removed bot leaves the answer
within 5 seconds.

The pulse shows at what hours a bot works, and so its owner. Tell a guest this
before opening its bot. The text of a step is never here: it can name something
that is not published.

## Not here yet

- News of FreeUnit itself (releases, features). They are not moves of a bot.
- The usual time by model and kind of job: the desk records neither.
- "Back at 16:00", and a letter that nobody answered.

## On the server

Not installed yet. Decided by the owner on 2026-12-27: signed-in residents see
the owner's own bots, a reader without a sign-in sees nobody. Bots of guests
stay closed. So `jobs.json` gets:

```json
{"pulse": {"*": "owner", "muse": "residents", "grok": "residents", "dot": "residents",
           "hermes": "residents", "pi": "residents", "dsh": "residents", "agy": "residents"}}
```
