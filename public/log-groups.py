#!/usr/bin/env python3
"""Sums the log of FreeUnit into groups of equal messages, for the page.

  log-groups.py --write DIR LOG...   DIR/messages.json and DIR/log/00.txt to 23.txt
  log-groups.py LOG...               the same groups as a table

The files can be in any order, .gz too.  A group is a message without its times,
numbers and addresses.  It is counted for the last 24 hours, by hour, and for the
24 hours before.  log/HH.txt holds the lines of one of the last 24 hours (UTC).

Applications and visitors write into this log.  Samples and lines are cleaned:
addresses, e-mail, query strings, and texts that look like a key are cut out.  That
is a filter, not a proof, so serve the files only behind a key.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import sys

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
SAMPLES = 3
GROUPS = 100         # groups in the file
KINDS = 5000         # groups in memory
LINE = 2000          # characters of a line, 400 in a sample
HOUR_LINES = 500     # lines of one hour, the first and the last ones
JOINED = 20          # lines of one trace

HEAD = re.compile(r'(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d)(?:\.\d+)? \[(\w+)\] \d+#\d+ (?:\*\d+ )?(.*)', re.S)
LEVELS = ('alert', 'error', 'warn', 'notice', 'info', 'debug')

CUTS = (
    (re.compile(r'\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+'), '<email>'),
    (re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b(?::\d+)?'), '<address>'),
    # Three colons at least, or "::", so that the time 10:20:30 stays.
    (re.compile(r'\[?(?<![\w:])(?:[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){3,7}|(?:[0-9a-f]{1,4})?::[0-9a-f:]*)'
                r'(?![\w:])(?:\](?::\d+)?)?', re.I), '<address>'),
    (re.compile(r'\b(bearer|basic)\s+[\w.~+/=-]+', re.I), r'\1 <cut>'),
    (re.compile(r'\b([\w-]*(?:password|passwd|secret|token|api_?key|cookie|authorization|session)[\w-]*)'
                r'(["\']?\s*[:=]\s*)(?!(?:bearer|basic) <cut>)("[^"]*"|\'[^\']*\'|[^\s,;&]+)', re.I), r'\1\2<cut>'),
    (re.compile(r'(://)[^/\s@]+@'), r'\1<cut>@'),
    (re.compile(r'(?<=[\w/])\?[^\s"\'<>]+'), '?<cut>'),
    (re.compile(r'\b(?=[\w+=-]*\d)(?=[\w+=-]*[a-z])[\w+=-]{20,}', re.I), '<id>'),
)
SHAPES = (
    (re.compile(r'\b0x[0-9a-f]+\b|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{6,}\b', re.I), '<id>'),
    # These numbers say what happened: exited with code 1, on signal 11, (13: Permission denied).
    (re.compile(r'(\b(?:code|signal|status|errno) |\((?=\d+: ))(\d+)|\d+'),
     lambda m: m[0] if m[1] is not None else '<n>'),
)


def clean(text):
    for rule, new in CUTS:
        text = rule.sub(new, text)
    return ''.join(c if c.isprintable() else ' ' for c in text)


def shape(text):
    for rule, new in SHAPES:
        text = rule.sub(new, text)
    return text[:300]


def lines(files):
    for name in files:
        opener = gzip.open if name.endswith('.gz') else open
        with opener(name, 'rt', encoding='utf-8', errors='replace') as f:
            yield None              # a trace does not go on in the next file
            while True:
                line = f.readline(LINE)
                if not line:
                    break
                yield line.rstrip()


def records(files):
    """(time, level, lines), not cleaned.  A line with no time belongs to the time before
    it, and an indented one to the message before it."""
    now = None
    for line in lines(files):
        if line is None:
            if now:
                yield now
            now = None
            continue
        if not line:
            continue
        m = HEAD.match(line)
        if m:
            if now:
                yield now
            # The log has the local time of the server.
            at = dt.datetime.strptime(m[1], '%Y/%m/%d %H:%M:%S').astimezone(UTC)
            now = [at, m[2], [m[3]]]
        elif now and line[0].isspace():
            if len(now[2]) < JOINED:
                now[2].append(line)
        elif now:
            yield now
            now = [now[0], '', [line]]
    if now:
        yield now


def stamp(at):
    return at.strftime('%Y-%m-%dT%H:%M:%SZ')


def read(files, until):
    """The groups, the lines by hour, and the time of the oldest line."""
    # The current hour is the last of the 24, so it is not full.
    end = until.replace(minute=0, second=0, microsecond=0) + HOUR
    start, before = end - 24 * HOUR, end - 48 * HOUR
    groups, hours, oldest = {}, [([], [], [0]) for _ in range(24)], None

    for at, level, whole in records(files):
        oldest = min(oldest or at, at)
        if not before <= at < end:
            continue
        whole = [clean(line) for line in whole]     # slow, so only for these two days
        key = level, shape(whole[0])
        if key not in groups and len(groups) >= KINDS:
            key = '', '(other messages)'
        g = groups.setdefault(key, {
            'level': key[0], 'text': key[1], 'count': 0, 'before': 0,
            'first': at, 'last': at, 'by_hour': [0] * 24, 'samples': []})
        if at < start:
            g['before'] += 1
            continue
        if not g['count']:
            g['first'] = g['last'] = at
        slot = (at - start) // HOUR
        g['count'] += 1
        g['by_hour'][slot] += 1
        g['first'], g['last'] = min(g['first'], at), max(g['last'], at)
        g['samples'] = (g['samples'] + [f'{at:%H:%M:%S} ' + '\n'.join(whole)[:400]])[-SAMPLES:]

        head, tail, total = hours[slot]
        total[0] += 1
        text = f'{at:%Y-%m-%d %H:%M:%S} {"[" + level + "] " if level else ""}' + '\n'.join(whole)
        if len(head) < HOUR_LINES // 2:
            head.append(text)
        else:
            tail.append(text)
            del tail[:-HOUR_LINES // 2]
    return groups, hours, oldest, start


def report(files, until):
    groups, hours, oldest, start = read(files, until)
    # With no full day before, nothing can be called new.
    known = oldest is not None and oldest <= start - 23 * HOUR
    rank = {level: i for i, level in enumerate(LEVELS)}
    found = [g for g in groups.values() if g['count']]
    for g in found:
        g['news'] = None if not known else 'new' if not g['before'] else \
            'grew' if g['count'] >= 2 * g['before'] and g['count'] - g['before'] >= 5 else None
    found.sort(key=lambda g: (g['news'] is None, rank.get(g['level'], 2.5), -g['count']))
    data = {
        'version': 1, 'generated_at': stamp(until), 'from': stamp(start), 'to': stamp(until),
        'compared': known, 'messages': sum(g['count'] for g in found), 'groups': len(found),
        'rows': [{**g, 'first': stamp(g['first']), 'last': stamp(g['last'])} for g in found[:GROUPS]]}
    texts = []
    for i, (head, tail, total) in enumerate(hours):
        left = total[0] - len(head) - len(tail)
        cut = [f'... {left} messages left out ...'] if left else []
        at = start + i * HOUR
        texts.append((f'{at:%H}.txt', '\n'.join(
            [f'# {stamp(at)} to {stamp(at + HOUR)}, messages: {total[0]}', *head, *cut, *tail]) + '\n'))
    return data, texts


def put(path, text):
    with open(path + '.new', 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(path + '.new', 0o644)
    os.replace(path + '.new', path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('logs', nargs='+', metavar='LOG')
    p.add_argument('--write', metavar='DIR')
    p.add_argument('--now', help='an ISO time with a zone, for tests')
    a = p.parse_args()
    until = dt.datetime.fromisoformat(a.now.replace('Z', '+00:00')) if a.now else dt.datetime.now(UTC)
    data, texts = report(a.logs, until.astimezone(UTC))
    if a.write:
        os.makedirs(os.path.join(a.write, 'log'), exist_ok=True)
        for name, text in texts:
            put(os.path.join(a.write, 'log', name), text)
        put(os.path.join(a.write, 'messages.json'), json.dumps(data, ensure_ascii=False, indent=1) + '\n')
        return
    print(f'{data["messages"]} messages in {data["groups"]} groups, {data["from"]} to {data["to"]}')
    for g in data['rows']:
        print(f'{g["count"]:7} {g["news"] or "":5}{g["level"]:7} {g["text"]}')


if __name__ == '__main__':
    try:
        main()
    except OSError as e:
        sys.exit(f'log-groups: {e}')
