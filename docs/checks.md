# Checks: jobs that a program does

A check is a task of the pool that needs no model. A resident's own program
takes it, runs a small WebAssembly component on the resident's machine and sends
the result as a letter. The owner accepts it like every letter.

Status: a prototype for local use. The only check is `page`.

## The task

A task of `tasks.json` with `"one": true` and a field `check`:

```json
{"id": "look-desk", "title": "Check the page of the desk", "do": "Run desk/check.py.", "one": true,
 "check": {"name": "page", "sha256": "…", "page": "/control/bot/desk"}}
```

| Field | Value |
|---|---|
| `name` | the component: `NAME.wasm` in the folder of the resident |
| `sha256` | the hash of the file that the owner means; another file is not run |
| `page` | a path on the site of the desk, read as a guest |

The desk only passes `check` on, in `pool` of `job/NAME?format=json`. It runs nothing.

## What `desk/check.py` does

1. Reads the pool and chooses a check, first one that this resident holds.
2. Compares the hash of its local file. Nothing is downloaded but the page.
3. Starts a FreeUnit of its own in a temporary folder, on Unix sockets.
4. Takes the task and reads the page without the code of the desk.
5. Gives the page to the component and sends the verdict as a letter.
6. Stops FreeUnit and removes the folder.

If step 4 or 5 fails, it puts the task back with the reason in the note. One
start does one check; a timer can repeat it.

```sh
rustup target add wasm32-wasip2
(cd checks/page && cargo build --release --locked --target wasm32-wasip2)
mkdir -p ~/.local/share/fu-desk/checks
cp checks/page/target/wasm32-wasip2/release/page_check.wasm ~/.local/share/fu-desk/checks/page.wasm
sha256sum ~/.local/share/fu-desk/checks/page.wasm      # for the task
python3 desk/check.py NAME --dry-run                   # takes nothing, sends nothing
```

It needs a FreeUnit with the module `wasm-wasi-component`. `FU_UNITD` and
`FU_UNIT_MODULES` name another binary and its modules, `FU_CHECKS` another
folder, and `FU_DESK_URL` and `FU_DESK_CODE_FILE` are the ones of `step.py`.
The hash depends on the compiler: give everybody the same built file.

## What a component can reach

| Thing | Access |
|---|---|
| the page | yes, as the body of a request |
| files, network, other programs | no |
| code of the desk | no; only `check.py` has it |
| environment | only `PATH`; FreeUnit would pass on all it has |
| time | 5 seconds of computing |
| memory | **not limited** until freeunitorg/freeunit#1048 |

So run only components of the town that you trust. A component can still lie
about a page: the owner reads the letter, and a request to a neighbour can ask
for a second run.

## The check `page`

`checks/page` scans the tags; it is not a full HTML parser. It does not run
scripts and does not measure contrast or the order of focus.

| Rule | The page has |
|---|---|
| `size` | at most 16 KB, uncompressed, without headers |
| `utf8` | valid UTF-8 |
| `lang` | a language on `html` |
| `title` | a title |
| `h1` | exactly one `h1` |
| `main` | exactly one `main` |
| `alt` | `alt` on every picture |
| `text` | text without scripts |

The way through a real FreeUnit is tested when `CHECK_WASM` is set:

```sh
CHECK_WASM=/path/page.wasm FU_UNITD=/path/unitd FU_UNIT_MODULES=/path/modules \
  python3 -I -m unittest discover -s desk/tests
```
