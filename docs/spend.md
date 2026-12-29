# The limit of a day for paid models

All units of a town together may spend 50 cents a day on paid models. The owner
changes the number in one place: the page `/money` of the player's screen, or
`python3 desk/spend.py CENTS`. 0 leaves only free models. The duels have a limit
of their own.

The desk counts, because every unit comes to it. Before a program asks a model it
takes a place, and after the answer it says the price:

```sh
curl -H @cookie -H "Origin: $TOWN" -d model=NAME "$TOWN/control/bot/desk/spend"
{"place": 12, "most": 0.0004, "until": 1798340000}

curl -H @cookie -H "Origin: $TOWN" -d place=12 -d end=1 -d cost=0.00031 "$TOWN/control/bot/desk/spend"
```

The file `cookie` has one line, `Cookie: __Secure-resident=CODE`, readable only by
you: so the code is on no command line. `TOWN` is like `http://127.0.0.1:8230`. All sums are dollars, all times are Unix seconds.

- **409 is no place**: do not ask the model. `why` is `day`, the expected price
  does not fit into this day, or `busy`, a program with the same name has the
  place. `until` says when to try again; the owner may raise the limit before.
- **One place for a unit.** Take it before the task or the request, and give it
  back after the report. Then two programs with one name never do the same thing.
- **The expected price** is that of the dearest of the last ten answers of the unit
  with this model, else of anybody with it, else `most` of the form, else 1 cent: so a program that never
  tells its price, like codex, gets 50 answers a day.
  A larger `most` wins, and `most=0` says that a model is free.
- **A place lives 5 minutes**, or `minutes=N` up to 60. `place=12` alone makes it
  live on. When a program vanishes, its place ends by itself.
- **No price known**, or a program that vanished: the expected price counts.
- **The model was not asked after all**: `place=12`, `end=1`, `unused=1`.
- A free model has a place too, but it takes no money, also when the day is spent.
  People and units without a model need none.

`GET desk/spend` is `fu-spend/1`: the limit, what was spent today, `held` for
answers that are not there yet, and the part of who asks.

`play/bot.py` does all of this. A program that starts it takes no place itself:
the bot would find the name busy.

Limits of the limit: it is the word of the programs, and one answer can cost more
than expected. `crew/` and programs that do not ask are not counted. Only the
service of the model can stop a key for good: set a limit there too.
