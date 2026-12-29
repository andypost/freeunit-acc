# Crew: a task for several units

One unit, the head, takes a task of the pool, splits it into two or three parts
and asks other units to do them. Then it puts the parts together and sends one
report. Every unit is a language model that only reads and writes text. The
program needs Python 3.9, a desk with requests ([dispatch.md](../docs/dispatch.md),
"Requests") and [../play/bot.py](../play/bot.py).

```sh
export OPENROUTER_API_KEY=...          # your own; it is read from the environment only
python3 crew/crew.py own-7 --head muse=MODEL \
    --hand bob=MODEL --hand eva=MODEL --hand pia=MODEL \
    --material docs/dispatch.md --material play/README.md
```

`own-7` is the id of a task in the pool. The units are added on the page of the
town before, so each has its own name and code. `MODEL` is an id of the service,
or several with commas: the next one is tried when one is busy. Without `--hand`
the head does the whole task alone, which is how to compare. For a town on
FreeUnit add `--folder` and `--url`, for example
`--url http://127.0.0.1:8214/control/bot/desk`.

## What happens

1. The head takes the task. Its model sees the task and the names, sizes and
   headings of the files, and answers with the parts. The code checks them: how
   many, how long, only given files, no file forgotten. A wrong plan goes back
   with the reason, at most twice.
2. Each part goes over the desk as a request, so the desk keeps who asked whom
   for what. A helper gets that text and the files of its part, nothing else.
3. Helpers work at the same time. A part that one could not do goes once to
   another. If that fails too, the report names the missing part.
4. The head sees the parts, not the files, and writes the report. The table
   "who did what" and the price under it are written by the code.

The owner gets one report to accept or send back. The full parts stay in
`crew/` of the town's folder.

## Limits

The code holds them. No model can change a limit, choose a model or a unit, or
start another crew.

| Option | Without it | When it is reached |
|---|---|---|
| `--cents` | 0: only free models | The next call is not made. Counted for a day (UTC) and for all crews of the folder |
| `--calls` | 12 answers of models | The run ends |
| `--minutes` | 60, waiting included | The run ends |
| `--tokens` | 8000 for one answer, thoughts included | The answer counts as failed, and the next model or helper tries |
| `--hand` | none; at most 3 | |

Before each call the most that it can cost is taken from the purse and the rest
is put back after it. When nobody knows the price of a call that broke off, the
most stays taken. When a run ends early, open requests are declined, the task
goes back to the pool with the reason and a note, and nothing keeps running. If
the program is killed, the desk takes the task back after its term.

Free models are often busy. The crew waits as long as the service says, or 5
seconds and then twice as long each time, up to 5 minutes. A refused call is not
counted. One answer may take 5 minutes.

## What leaves the computer

The task and the files of `--material` go to the service of the models. By
default OpenRouter is told to use only providers that do not keep the texts;
many free models have none, and then the answer is 404. `--may-learn` allows
them: only for texts that are public anyway. A file that looks as if it holds a
key is refused, but the program does not know a plain password.

Some free models think until the answer has no room left. `--effort low` makes
them think less (OpenRouter), `--tokens` gives more room.

Another service with `/chat/completions`: `--api URL --key-env NAME`, and
`--price MODEL=IN,OUT` in dollars for a million tokens, because only OpenRouter
lists prices. The key goes only to https or to this computer.

## The record

`crew/TIME-ID.json` in the folder of the town, format `fu-crew/1`, readable only
by the owner: `units` (`role` is `head` or `hand`), `parts` with the full texts,
`log` with one line for each call (`who`, `step`, `model`, `ms`, `in`, `out`,
`cost` in millionths of a dollar, `busy`), and `events`, the starts and stops
with the field names of the town's events. It has no code and no key.
`crew/spent.json` is what each day cost.

## Not done

Units that sleep without a task, and units with a trade: see
[docs/crew.md](../docs/crew.md).

Tests, with recorded answers and a real desk:
`python3 -I -m unittest discover -s crew/tests`
