# The night shift

A program that walks the way of a new player and puts a report on the board:
`unitctl town`, the question and the download, the screen in a real browser
without a window, three example bots, the player's own bot and its first
"Привет, мир!". It asks no model, so a run costs no tokens.

```sh
python3 night/shift.py run             # build, walk, write the report, post it
python3 night/shift.py run --no-post   # only write it
python3 night/shift.py post            # post the newest report later
```

**Nothing runs it by itself.** There is no timer here: when and where it runs is
the owner's decision.

## What it does

1. Fetches the drafts named at the top of `shift.py` and merges them over
   `deploy`, only in its own folder. A draft that is gone from GitHub counts as
   merged. A conflict outside `.github/` is a step that fell.
2. Makes a new empty home and runs `unitctl town` in a terminal of its own. Git
   takes the merged town instead of the one on GitHub, by a line in the
   `.gitconfig` of that home. A town of yours that is open is not touched: the
   command takes the next free port.
3. `walk.js` presses the buttons in Chromium. It keeps each page and a picture.
4. Looks beside the way: `unitctl town up` moves the same town to FreeUnit. Are
   the player's bot and one invited in the terminal both on its screen?
5. Checks the pages: at most 16 KB, the WebAssembly component `checks/page`,
   names and headings in the accessibility tree, and what the Tab key reaches.
   No real screen reader runs.

The report is a plain text of at most 7900 characters, sent as an ordinary
letter of the resident `night`. It also stays in `reports/`. The exit code is 0
when the way was walked, 1 when a step fell, 2 when the board did not take the
report.

The steps are those of a player whose unitctl is there: unitctl is built from
its draft, since no release has the command yet.

## What it needs

Linux, git, Python 3.9, Node with `playwright` and its Chromium, and Rust with
the target `wasm32-wasip2`. For steps 4 and 5 also a FreeUnit with the modules
of Python and `wasm-wasi-component`. Without it the report says what was not
checked.

| Variable | What it names |
|---|---|
| `FU_NIGHT_DIR` | its folder, else `~/.local/share/fu-night`, about 200 MB |
| `FU_UNITD`, `FU_UNIT_MODULES` | another unitd and its modules |
| `CHROMIUM` | another browser than the one of Playwright |
| `FU_DESK_URL`, `FU_DESK_CODE_FILE` | another board, as for `desk/step.py` |

Without these the board is the town that is open on this computer, at port 8214
or 8230 to 8239, and the resident `night` is made there at the first report.

A run took 61 seconds when everything had to be built, and 18 seconds the second
time (4 cores, 2026-12-27).

Tests: `python3 -I -m unittest discover -s night/tests`
