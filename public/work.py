#!/usr/bin/env python3
"""Makes work.json, the threads of Claude and the limits of the agents for the page.

  work.py --write work.json [--neutral neutral.json] threads.tsv [limits.jsonl]

threads.tsv, one thread a line, with tabs: id, state, kind, time (UTC), title, what it
needs (may be empty).  Lines with # are comments, but these give the numbers of the whole:

  #generated_at 2026-12-25T04:32:00Z
  #total 194
  #done 140
  #project https://claude.ai/code/project/ID?thread=

limits.jsonl, one measurement a line; the last one of an agent and a limit counts.

work.json is private.  Titles can name bugs that nobody has published, so serve it only
to the key of the owner and never commit it.  --neutral writes the only part for a public
page: how many threads work on what kind of job, and whether anything waits.
"""
import argparse
import collections
import json
import os
import re
import sys

STATES = ('waiting', 'working', 'ready', 'failed', 'done')
KINDS = ('review', 'bench', 'build', 'other')
TIME = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ')
FIELDS = ('agent', 'what', 'used', 'total', 'unit', 'reset', 'seen')
# Keys and passwords have no place here.
SECRET = re.compile(r'\b[0-9a-f]{32,}\b|\b(?:sk|gh[pousr]|glpat|xox[bp])[-_]\w{10,}|://[^/\s]+:[^/\s]+@', re.I)


def die(text):
    sys.exit(f'work: {text}')


def moment(text, where):
    if not TIME.fullmatch(text):
        die(f'{where}: not a time in UTC')
    return text


def threads(lines):
    head, found = {}, []
    for n, line in enumerate(lines, 1):
        line = line.rstrip('\n')
        if line.startswith('#'):
            name, _, value = line[1:].partition(' ')
            head[name] = value.strip()
            continue
        if not line:
            continue
        part = line.split('\t')
        if len(part) not in (5, 6):
            die(f'line {n}: {len(part)} fields')
        name, state, kind, at, title = part[:5]
        if state not in STATES or kind not in KINDS or not title:
            die(f'line {n}: state, kind or title')
        needs = part[5] if len(part) == 6 else ''
        if (state == 'waiting') != bool(needs):
            die(f'line {n}: a waiting thread, and no other, says what it needs')
        found.append({'url': head['project'] + name, 'state': state, 'kind': kind,
                      'at': moment(at, f'line {n}'), 'title': title, 'needs': needs or None})
    found.sort(key=lambda t: t['at'], reverse=True)
    return head, found


def limits(lines):
    last = {}
    for line in lines:
        if line.strip():
            row = json.loads(line)
            last[row['agent'], row['what']] = {k: row[k] for k in FIELDS}
    return sorted(last.values(), key=lambda r: (left(r), r['agent'], r['what']))


def left(row):
    """What is left, from 0 to 1. A limit with no number goes to the end."""
    if row['used'] is None or not row['total']:
        return 2
    return 1 - row['used'] / row['total']


def write(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=1) + '\n'
    if SECRET.search(text):
        die(f'{path}: a text looks like a key, nothing is written')
    with open(path + '.new', 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(path + '.new', path)


def main():
    p = argparse.ArgumentParser(description='Threads and limits for the control center.')
    p.add_argument('threads')
    p.add_argument('limits', nargs='?')
    p.add_argument('--write', required=True)
    p.add_argument('--neutral')
    args = p.parse_args()

    with open(args.threads, encoding='utf-8') as f:
        head, found = threads(f)
    rows = []
    if args.limits:
        with open(args.limits, encoding='utf-8') as f:
            rows = limits(f)
    at = moment(head['generated_at'], 'generated_at')
    write(args.write, {'version': 1, 'generated_at': at, 'total': int(head['total']),
                       'done': int(head['done']), 'threads': found, 'limits': rows})
    if args.neutral:
        busy = collections.Counter(t['kind'] for t in found if t['state'] == 'working')
        write(args.neutral, {'version': 1, 'generated_at': at, 'working': sum(busy.values()),
                             'waiting': any(t['state'] == 'waiting' for t in found),
                             'kinds': dict(sorted(busy.items()))})


if __name__ == '__main__':
    main()
