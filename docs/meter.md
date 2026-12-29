# The measurements of the town

The player's screen writes down what each part of the town takes on this
computer, so that a growth that nobody expected is seen. The page is `/meter`,
for programs `/meter?format=json` (`fu-meter/1`) and `/meter?id=N&format=json`
for one row over time.

| `what` | Of which parts | How (`how`) | How often |
|---|---|---|---|
| `memory`, KB | FreeUnit itself (main, controller, router), each of its applications, the units that the town runs | `pss+swap` from `/proc` (`Pss` and `SwapPss`): shared memory is divided between the processes, so parts add up; what the system moved to the swap counts too | a minute |
| `time`, µs | each site | `head`: the answer to the request of `play/watch.py` | a minute |
| `disk`, KB | the folder of the town, each site | `blocks` that the files take | an hour |
| `cache`, KB | the build cache of Docker, when there is one | `docker buildx du` | an hour |
| `free`, KB | the disk of the town | `statvfs` | an hour |

A part measured in another way is another row, because the two cannot be compared.

## How it is kept

In `events.db`, beside the events of the town ([events.md](events.md)). Minutes
stay two days, hours 90 days, days a year. An hour and a day keep the lowest,
the highest and the average. The file stops growing at about 0.2 MB for each
row. At most 200 rows.

The numbers say that something grew; the events say what happened then: the
town was started, FreeUnit has another version, a site came or went.

## What counts as growth

The last two whole hours are both above the usual by this much:

| | Times | And at least |
|---|---|---|
| memory | 1.2 | 10 MB |
| disk, cache | 1.2 | 200 MB |
| time | 1.3 | 100 ms |

The usual is the median of the last week without its last day, and apart from it
the median of the days 8 to 35 days ago, so that a slow growth is seen too. It
takes 12 hours of a week or 3 days of a month to say anything. The limits are a
first proposal. A growth is an event of the source `meter`: `grows`, later
`settles`. It is no failure, so the morning news do not call it one.

## Limits

- Memory needs Linux. On macOS the page has only disk and time.
- A site has no process while nobody looks at it. Its memory is measured only when it has one.
- The time of a site includes the start of its process, so it is that of a first visit.
- Containers, also those of DDEV, are not measured yet.
- A desk without the player's screen measures nothing.
- Everything stays on this computer. The names of sites are in it, so do not publish it.
