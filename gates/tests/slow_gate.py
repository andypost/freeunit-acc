"""A keeper with a small GitHub of its own, for the test with two real processes."""

import itertools
import sys
import time

from test_gates import PLAN, SETTINGS, GitHub, Units, issue

import keeper

folder, name, *town = sys.argv[1:]
big = {**SETTINGS, "gates": {n: {**g, "queue": 9999, "asks_a_day": 99999} for n, g in SETTINGS["gates"].items()}}
github = GitHub()
gate = keeper.Gate(name, folder, PLAN, big, github, Units(), town=(town or [""])[0])
for n in itertools.count(1):
    github.issues.append(issue(n % 60 + 1, title=f"word{n}x word{n}y", body=f"word{n}z", rights="OWNER"))
    gate.collect()
    while gate.step():
        pass
    time.sleep(0.02)
