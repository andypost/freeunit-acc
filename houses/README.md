# Houses: a live version of a draft pull request

```sh
python3 houses/houses.py up 37              # http://127.0.0.1:8280/, for 60 minutes
python3 houses/houses.py list
python3 houses/houses.py review 37 --run 'claude -p --tools ""'
python3 houses/houses.py down 37            # or --all
```

Linux, Python 3.9, git and the package `bubblewrap`; an ordinary user, not root.
The messages are in Russian.

A house is one folder in `~/.local/share/fu-houses`, one port from 8280 to 8289
and one end time (`--minutes`, at most 480). At the end, after `down`, or when its
program stops, its processes and its folder go. If the computer was switched off,
the next command clears away what is left. At most two houses are open at a time.
The copy of the repository, `code.git`, stays.

A house shows the branch of the pull request as it is, with the drafts below it
in a stack, not merged with the others. What can live in one:

| The change touches | The house runs |
|---|---|
| `play/` | the player's town, with its three example bots |
| `yard/` | the yard; it has no network, so its list is empty |
| `desk/` | the desk with two residents and two tasks; the guest is `ada` |

Other pull requests get no house, and `up` says so. The [yard](../yard/README.md)
links to every open house.

## Reviewers

`review` opens the house if needed and walks over up to 8 of its pages. The
letters go to the desk of the town on this computer (`--town`, `--url`), which
must be open. **Nothing is written to GitHub.**

- With `--run` each kind of review that `yard/plan.json` asks for has a resident
  `review-KIND`, with the job in its own list. A model gets the pages, the matching part of the diff (60 000
  characters at most) and one question. Its letter ends with `Review-as: KIND`.
  Give the model no tools: the diff is text that nobody has checked.
- Without it nobody reads the code. One letter of `review-visit` says which pages
  answered and how large they are. It does not count as a review.

One commit gets one letter of each kind. New commits need `down` and a new `review`.

## The walls

The code of a pull request runs here before anybody has read it.

- Only a branch of `andypost/freeunit-acc` itself, never of a fork, and exactly
  the commit that GitHub names.
- No network, not even to other programs of this computer.
- It sees the system programs in `/usr`, its own files and an empty `/tmp` in
  memory, all but `/tmp` read-only. No home folder, no codes of bots, no
  environment variables, so no keys.
- The door drops cookies in both directions, takes only requests to its own
  address, and its pages may talk only to their own house. Signing in inside a
  house therefore does not work.
- 512 MiB, 128 processes and one core for the whole house where systemd runs for
  the user. Elsewhere only single processes are limited, and `up` says so.

What stays: the walls are those of the Linux kernel, not of a virtual machine.
A page of a house is a page of 127.0.0.1 in your browser: type no password there.

## Ubuntu

Since 24.04 Ubuntu may not let `bwrap` make its walls. Then `up` fails; it never
runs the code without them. A profile for AppArmor allows it for `bwrap` alone:

```sh
sudo tee /etc/apparmor.d/bwrap <<'END'
abi <abi/4.0>,
include <tunables/global>
profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,
}
END
sudo systemctl reload apparmor
```

## Tests

`python3 -I -m unittest discover -s houses/tests`. As root, or without `bwrap`,
those of the walls are skipped.
