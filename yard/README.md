# The yard: issues, pull requests and the bots on them

```sh
python3 yard/yard.py          # http://127.0.0.1:8241/
```

One page shows which pull requests belong to one issue or direction, which waits
for which, which bots worked on them or work now, and which reviews are missing.
It only reads GitHub: it asks nobody for a review and writes nothing there.
Python 3.9 or later, nothing to install. No answer is over 16 KB.

| Address | What |
|---|---|
| `/`, `/at?id=…` | everything; one issue or direction in detail |
| `/path`, `/merge` | the way of each pull request to the merge, as a page and as lines for `curl` |
| `/road`, `/milestone` | the road to a milestone of the plan, as a page and as lines for `curl`; `?id=OWNER/REPO/milestone/N` for another than the first |
| `/receipt?id=…` | who made a merged pull request of the milestone and what changed; `&format=json` gives `fu-receipt/1`, see [docs/receipt.md](../docs/receipt.md) |
| `/open` | open issues that have no pull request |
| `/news` | what happened, newest first |
| `/now` | one line for each pull request, for `curl` |
| `/map`, `/map?in=…` | JSON in the words of the engine of the town, `fu-map/1` (a proposal): a village is an issue or a direction, a house is a pull request, a resident is a bot, a road goes from a pull request to the one it waits for. `town` is `DESK_TOWN`, as in the pulse, or `freeunit`; `left_out` counts what did not fit, and `live` is the address of an [open house](../houses/README.md) with the live version |

## What belongs together

A pull request may belong to several issues, and then it is shown with each of them:

1. `plan.json`, `directions`: a title, its pull requests, and an `issue` or `null`.
2. The text of the pull request: `Closes #5`, `Fixes o/r#5, #6 and #7`, `Part of #5`, `Refs #5`, or the
   address of the issue in place of its number.
3. If neither says anything, the same as the pull request below it in a stack.

In `/map?in=…` a house has `also`: the other places where it stands.

A pull request waits for the one whose branch is its base, and for those in
`after` of the plan.

## The road to a milestone

`milestones` of the plan names milestones that exist on GitHub, as `OWNER/REPO/milestone/N` of
a repository in `repos`; the yard makes none. An issue is a yard at the road, a pull request is a house in it:

| House | `/milestone` | Pull request |
|---|---|---|
| empty plot | `plot` | an open issue that no pull request names |
| frame | `frame` | a draft |
| walls | `walls` | open |
| roof | `roof` | `merge-ready` says YES for this head; new code takes the roof off |
| light in the windows | `light` | merged |
| none | `gone` | closed without a merge |

A pull request without an issue of the milestone is listed apart, the finished ones on a page of their own.
An open one that names an issue of the milestone but is not in the milestone itself is shown and
marked, and the sums do not count it: they are those of GitHub.

A receipt is read from GitHub when somebody opens it, and then kept. Its units and models are those that the
commits name in `Co-Authored-By`; the internet and the cost are unknown there. Without a signature there is no receipt.

## Bots

- **wrote**: `Co-Authored-By` in a commit, with a name from `bots` of the plan; or a bot opened it.
- **read**: a review. "The last version" means that its commit is still the head.
- **commented**: `Posted-by: NAME (…)` or the footer of Claude Code.
- **now**: the desk (`--desk`, `town.json` or the pulse) says that the bot has a job whose title names the item:
  `owner/repo#5`, or `PR 5` for the repository `desk_repo`.

A signature counts only from a login with rights in the repository or a GitHub App.
People are not named. Comments of an issue are read from the last 100 of the
repository, so older ones from before the first start can be missing.

## Reviews

`reviews` of the plan says which files need which kind of reader; a pull request
gets the first `reviews_max` that match. To fill a place, a review says so on a line
of its own, with the `id` of the plan:

```
Posted-by: Codex (gpt-6)
Review-as: security
```

The place is empty again ("out of date") when new commits come. A review without
this line counts as read and fills no place.

## The way to the merge

The rule for the repositories in `merge` of the plan: a pull request is ready when CI,
the review of Astra and the review of dsh are all clean on one and the same head, and no
finding is open. The owner can waive a finding by name. The owner merges.

The rule is counted in one place, `tools/merge-ready` of freeunit-harness (a draft, pull
request 96, on 2026-12-28), which prints `fu-merge/1` with `--json`. The yard shows it:

```sh
python3 yard/yard.py --merge-ready ~/freeunit-harness/tools/merge-ready
```

After each round it asks the script about the pull requests with a line `Review-gate: ...`
from somebody with rights in the repository. Without the flag nothing is started, and you put
the answers there yourself: `tools/merge-ready N --json > ~/.local/share/fu-yard/merge/N.json`,
or name another folder with `--answers`. `--merge-git CLONE` is passed on as `--git`, so that a
review counts for a new head with the same code; the script fetches into that clone.

The yard never says "ready" by itself. It only takes a YES away: after a new head, after an
hour, when a check in the answer is not clean, or when GitHub shows by now checks that are not
green or a conflict. No file, a broken one or a script that failed is no answer.

## News

An event is a line of the news and a reason to read GitHub again. It changes
nothing else, so a lost event does no harm; everything is read again every 10 minutes.

| Way | For whom | |
|---|---|---|
| no flag | everybody | Asks GitHub each minute with the login of `gh` or `GITHUB_TOKEN`; "nothing changed" costs nothing. Without a login GitHub gives 60 answers an hour: it asks each 10 minutes and the first full picture takes some hours. |
| `--forward OWNER/REPO` | the owner of a repository, on a laptop | Runs `gh webhook forward` (`gh extension install cli/gh-webhook`). **It makes a real webhook** in that repository while it runs and needs the rights for it. GitHub means it for tests only and allows one person at a time. gh takes the secret only in its command line, where other users of the computer can see it. So each run makes a new one, never the one of `--hook`, and it is refused when the forward ends. Until then who sees it can add false lines to the news, and nothing more. When it ends, the yard asks by itself again. |
| `--hook` | a server with an address | Takes a usual webhook at `/hook`: content type `application/json`, the secret from `~/.local/share/fu-yard/hook.secret`, the events Issues, Issue comments, Pull requests, Pull request reviews and Pull request review comments. |

An event without a right signature is refused before it is read. Private
repositories are never shown. Run one process of it, behind a proxy; it listens on
127.0.0.1 only.

## Tests

```sh
python3 -I -m unittest discover -s yard/tests
```

Not tried: a real webhook, a real `gh webhook forward`, macOS, Windows.
