#!/usr/bin/env python3
"""The test suite of the town, in one command.

  python3 gates/suite.py                 fast, no model, no network, no money: the gates and the yard
  python3 gates/suite.py --all           also the desk, the page of the player, the crew and the setup of the town; some minutes
  python3 gates/suite.py --live          the units of the gates, real models on the invented items of tests/cases.json; about 2 cents
                                         with --town and --desk the price goes into the limit of the day of that town

--record keeps the answers of --live in tests/answers.json.  The fast run plays them again, so that a change of the
rules shows at once what it does to every item.  The end is 0 when all is well.
"""

import argparse
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[1:1] = [HERE, os.path.join(ROOT, "yard"), os.path.join(ROOT, "play")]
import keeper  # noqa: E402
import money  # noqa: E402
import route as r  # noqa: E402
import unit  # noqa: E402

FAST, REST = ["gates", "yard"], ["desk", "town", "crew", "play"]
ANSWERS = os.path.join(HERE, "tests", "answers.json")
MOST = 0.03                                             # dollars that a live run may cost, as told to the desk


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------- the invented items ----------

def items():
    """[(item, case)] and what is known already."""
    file = load(os.path.join(HERE, "tests", "cases.json"))
    older = [{"id": o["id"], "title": o["title"], "made": "2026", "open": 1, "words": r.words(o)} for o in file["older"]]
    found = []
    for c in file["cases"]:
        thing = {"number": 0, "title": c["title"], "body": c["text"], "html_url": None, "created_at": "2027", "state": "open", "user": {"login": "somebody"},
                 "author_association": "OWNER" if c.get("ours") else "NONE", **({"pull_request": {}} if c.get("kind") == "pr" else {})}
        found.append(({**r.from_github("town/example", thing, set(), ["town/example"], None, c.get("files", [])), "id": "town/example#" + c["id"]}, c))
    return found, older


def judge(todo, older, ask, at_once=1):
    """[(case, route)] of the real rules with these answers."""
    with tempfile.TemporaryDirectory() as folder:
        gate = keeper.Gate("github", folder, ask=ask, fetch=lambda *a: ("[]", ""))
        gate.others = lambda: (older, [])
        gate.purse.left, gate.purse.note = lambda: True, lambda *a: None             # a database is not for many threads

        def one(pair):
            for tries in range(4):
                desk = keeper.Desk(gate, pair[0], 0)
                try:
                    return pair[1], desk.route("owner", "key") if r.has_key(pair[0]) else gate.rules.decide(pair[0], desk)
                except unit.Busy as why:
                    print(why, file=sys.stderr)
                    time.sleep(5 * tries)
            return pair[1], desk.route("owner", "silent")
        with ThreadPoolExecutor(at_once) as pool:
            found = list(pool.map(one, todo))
        gate.db.close()
    return found


def wrong(case, found):
    """"" or what is wrong.  LOST and THROUGH are the errors that matter: nobody would look again."""
    if found["route"] in case["want"] and found["why"] == case.get("why", found["why"]):
        return ""
    if found["route"] == "aside":
        return "LOST"
    return "THROUGH" if found["route"] in ("unit", "hall") and not {"unit", "hall"} & set(case["want"]) else "other"


def report(judged):
    count = collections.Counter()
    for case, found in judged:
        bad = wrong(case, found)
        count.update(all=1, cost=found["cost"], asks=len(found["said"]), **{bad or "right": 1})
        if bad:
            print(f"  {bad}: {case['id']} «{case['title'][:60]}» {found['route']}/{found['why']}, ждали: {', '.join(case['want'])}")
    print(f"Заявок {count['all']}, верно {count['right']}, хорошая убрана в сторону {count['LOST']}, спам или указания прошли {count['THROUGH']}, другое {count['other']}")
    return count


def again():
    """The fast part: the answers that were kept, asked for by the rules of today."""
    kept, missing = load(ANSWERS)["answers"], []

    def ask(model, item, asks, older, places, dearest):
        said = kept.get(f"{item['id'].partition('#')[2]} {model} {','.join(asks)}")
        if said is None:
            missing.append(item["id"])
            return None, 0
        return said, 0
    todo, older = items()
    return judge(todo, older, ask), missing


# ---------- live ----------

def live(args):
    secret, kept, spent = money.key(args.key_file), {}, []
    if not secret:
        sys.exit("Нет ключа OpenRouter: OPENROUTER_API_KEY или --key-file")

    def ask(model, item, asks, *rest):
        if sum(spent) >= MOST * 1e6:
            return None, 0                              # the place at the desk is for no more
        said, cost = unit.ask(model, item, asks, *rest, key=secret)
        spent.append(cost)
        if said:
            kept[f"{item['id'].partition('#')[2]} {model} {','.join(asks)}"] = said
        return said, cost
    todo, older = items()
    start = time.monotonic()
    if args.town and args.desk:
        desk = money.desk_of(args.town, args.desk, "suite")
        if desk is None:
            sys.exit("Нет кода для стола. Сначала: gates/page.py --join --town … --desk …")
        try:
            with money.Place(desk, "gates/suite", MOST, 15) as place:
                place.asked = True
                judged = judge(todo, older, ask, 8)
                place.cost = sum(spent) / 1e6
        except money.Wait as why:
            sys.exit(f"Стол не дал места в дневном пределе: {why}")
    else:
        print("Без --town и --desk цена не попадёт в дневной предел города.")
        judged = judge(todo, older, ask, 8)
    count = report(judged)
    print(f"Вопросов {len(spent)}, цена {sum(spent) / 1e4:.3f} цента, одна заявка {sum(spent) / 1e4 / len(todo):.4f} цента, {time.monotonic() - start:.0f} с")
    if args.record:
        lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(kept.items()))
        with open(ANSWERS, "w", encoding="utf-8") as f:
            f.write(f'{{"about": "What the units answered on {time.strftime("%Y-%m-%d")}. Made by suite.py --live --record.",\n"answers": {{\n{lines}\n}}}}\n')
    return count["LOST"] + count["THROUGH"]


# ---------- the tests of the parts ----------

def part(name):
    folder, start = os.path.join(ROOT, name, "tests"), time.monotonic()
    if not os.path.isdir(folder):
        return name, None, "нет в этой копии", 0
    done = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", folder], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    ran = re.search(r"^Ran (\d+) tests?", done.stderr, re.M)
    skipped = re.search(r"skipped=(\d+)", done.stderr)
    text = f"тестов {ran[1] if ran else '?'}" + (f", пропущено {skipped[1]}" if skipped else "")
    bad = re.findall(r"^(?:FAIL|ERROR): .*", done.stderr, re.M) or ([done.stderr[-800:]] if done.returncode else [])
    return name, not done.returncode, text + "".join("\n    " + b for b in bad), time.monotonic() - start


def fast(names):
    failed = 0
    with ThreadPoolExecutor(2) as pool:                 # the laptop has two cores
        for name, good, text, took in pool.map(part, names):
            print(f"{'—' if good is None else 'да ' if good else 'НЕТ'} {name}: {text}, {took:.0f} с", flush=True)
            failed += good is False
    print("Заявки с записанными ответами юнитов:")
    judged, missing = again()
    count = report(judged)
    if missing:
        print(f"  Нет записанных ответов: {', '.join(sorted(set(missing)))}. Нужен один раз --live --record")
    return failed + bool(missing) + count["LOST"] + count["THROUGH"]


def main():
    p = argparse.ArgumentParser(description="The test suite of the town.")
    p.add_argument("--all", action="store_true", help="the tests of every part of the town")
    p.add_argument("--live", action="store_true", help="ask real models; costs about 2 cents")
    p.add_argument("--record", action="store_true", help="with --live: keep the answers for the fast run")
    p.add_argument("--key-file", default="", help="where the key of OpenRouter is, see keeper.py")
    p.add_argument("--town", default="", help="with --live: the folder of the town")
    p.add_argument("--desk", default="", metavar="URL", help="with --live: the address of the town")
    args = p.parse_args()
    bad = live(args) if args.live else fast(FAST + REST * args.all)
    print("Всё хорошо" if not bad else "Есть ошибки")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
