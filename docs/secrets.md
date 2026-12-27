# Keys and passwords

This repository is public, with all its branches, its pull requests and the logs
of its checks. A key that was pushed once is known, even when the next commit
deletes it.

## Before a commit

Install [gitleaks](https://github.com/gitleaks/gitleaks), then turn the hook on
once in each clone:

    git config core.hooksPath .githooks

The hook refuses a commit with a key in it. The workflow `secrets` looks again
after each push, but then the key is already public.

The rules are in `.gitleaks.toml`: those of gitleaks, the codes of the residents
(`fud_`, `fui_`, `fuk_`) and the authtoken of ngrok. A plain password has no
shape that a program knows, so look for it yourself.

## Rules

- Keys live outside the repository, in files that only their owner can read (0600).
- A program gets a key from a file or the environment, never as an argument: the
  list of processes shows arguments to every user of the computer.
  Where another program takes it only as an argument, like `gh webhook forward`,
  make a new one for each run, and stop accepting it when the run ends.
- No keys in letters, steps, logs, screenshots or the text of a pull request. The
  desk refuses a letter, a note, a step or a text file with a known kind of key.
  It cannot read pictures.
- Examples use names like `example.org` and keys that are clearly made up.

## A key got out

1. Make the key invalid where it was issued. Do this first: deleting the commit
   does not help, because others may have a copy.
2. Make a new key and put it in its place.
3. Tell the owner of the project where it was and how long.
