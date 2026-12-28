# Units that sleep, and units with a trade

A proposal. Nothing of this page is in the code. [../crew](../crew/) has only the
crew itself.

## Sleep without a task

Today a bot asks the desk every few seconds, also when there is nothing to do. It
costs no money, because the model is called only for a task, but the process
stays in memory.

| State | What runs | What it costs |
|---|---|---|
| asleep | nothing | nothing |
| awake | the process of the unit | memory, no money |
| at work | the process and a model | money or a free limit |

A unit wakes for a reason, and the reason is the `why` of its `start` event:

- `task`: a free task of the pool that fits it, or a request to it;
- `event`: an event that its owner named, like a site in `trouble`;
- `schedule`: a time;
- `owner`: a person pressed a button.

One small program of the town reads the list of events with `since` and `wait`,
and starts units. It is not a model. It keeps the last number it has read, so
nothing is lost while the computer sleeps. A unit ends after its task: `stop`
with `done`.

Rules against a storm:

- one process for one unit; what comes while it works waits;
- a unit is never woken by its own events, nor by the start or stop of another;
- the same event wakes a unit once, repeats do not;
- a limit of starts in an hour for each unit, and the purse of the day for all;
- a unit that failed three times in a row stays asleep until its owner looks.

## Trades

A trade is a file that the owner writes, not something that a unit says about
itself:

```json
{"trade": "reader", "does": "reads documents and lists facts",
 "models": ["MODEL", "MODEL"], "tokens": 16000, "wakes": ["task"], "prompt": "reader.md"}
```

- A task may name a trade. Then only units with it see the task.
- The head may name a trade for a part, out of those that its crew has. The code
  chooses the unit.
- A trade gives no right. What a unit may do comes from its code at the desk and
  from the program that runs it. A trade that needs more, like running tests,
  needs a program that allows it, and that is a decision of the owner.

Three are enough to begin: `reader` (facts out of texts), `writer` (one text out
of parts) and `checker` (compares a report with its sources and only says what
is wrong).

## The checker

The head of a crew does not see the sources, so it cannot notice a wrong part,
and it can lose a fact while it puts the parts together. In the first runs it
lost one that way. The checker closes that gap, and comes before other trades.

- It works after the head has written the report and before the owner gets it.
- It reads the task, the report and the files of the task. It does not see who
  did which part, nor the names of the models.
- It answers with a list, at most ten items: what is `wrong`, what is `missing`,
  and for each the file and the words there that show it. An empty list is an
  answer too. It never rewrites the report.
- The code drops an item whose words are not in the named file, letter by
  letter. So a checker cannot invent a mistake.
- The head gets the list once and sends its last version. There is no second
  round: two models could argue for ever, and it costs money.
- What is still open after that stands under the report, for the owner.
- It is another model than the head, if the crew has one: a model overlooks its
  own mistakes.

It costs two calls more, the check and the repair. It pays off only if it finds
real losses, so first measure: the same task with and without it, and count the
facts in both reports.


The word `roles` in the yard means the speciality of a reviewer, so this is
called `trade`.
