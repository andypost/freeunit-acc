#!/usr/bin/env python3
"""The test suite of the town, in one command.

  python3 gates/suite.py                 fast, no model, no network, no money: the gates and the yard
  python3 gates/suite.py --all           also the desk, the page of the player, the crew and the setup of the town; some minutes
  python3 gates/suite.py --live          the units of the gates, real models on the invented items of tests/cases.json; some cents
                                         with --town and --desk the price goes into the limit of the day of that town

--record keeps the answers of --live in tests/answers.json.  The fast run plays them again, so that a change of the
rules shows at once what it does to every item.  The end is 0 when all is well.
"""

import argparse
import collections
import contextlib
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
MOST = {"openrouter": 0.03, "deepseek": 0.08}           # dollars that a live run may cost, as told to the desk
SERVICES = keeper.read_json(os.path.join(HERE, "gate.json"), None)["services"]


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


def judge(todo, older, ask, service, at_once=1):
    """[(case, route)] of the real rules with these answers."""
    with tempfile.TemporaryDirectory() as folder:
        gate = keeper.Gate("github", folder, ask=ask, fetch=lambda *a: ("[]", ""), service=service)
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


def keep(service, kept, made):
    """Put these answers in the place of the old ones of the same service."""
    file = load(ANSWERS)
    old = {k: v for k, v in file["answers"].items() if k.split()[1] not in SERVICES[service]["units"]}
    lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in sorted({**old, **kept}.items()))
    with open(ANSWERS, "w", encoding="utf-8") as f:
        f.write(f'{{"about": "What the units answered. Made by suite.py --live --record.",\n"made": {json.dumps({**file["made"], service: made})},\n"answers": {{\n{lines}\n}}}}\n')


def again(service):
    """The fast part: the answers that were kept, asked for by the rules of today."""
    kept, missing = load(ANSWERS)["answers"], []

    def ask(model, item, asks, older, places, prices):
        name = f"{item['id'].partition('#')[2]} {model} {','.join(asks)}"
        if name not in kept:
            missing.append(item["id"])
        return kept.get(name), 0
    todo, older = items()
    return judge(todo, older, ask, service), missing


# ---------- live ----------

def live(args):
    service, kept, spent = money.service_of(args.key_file, SERVICES, args.service), {}, []
    secret, most = money.key(args.key_file, service), MOST[service]
    if not secret:
        sys.exit(f"Нет ключа {service}: {service.upper()}_API_KEY или --key-file")
    print(f"Модели: {service}, {', '.join(SERVICES[service]['units'])}")

    def ask(model, item, asks, *rest):
        if sum(spent) >= most * 1e6:
            return None, 0                              # the place at the desk is for no more
        said, cost = unit.ask(model, item, asks, *rest, key=secret, service=service)
        spent.append(cost)
        name = f"{item['id'].partition('#')[2]} {model} {','.join(asks)}"
        kept[name] = said or kept.get(name)             # null: it gave no answer from the lists
        return said, cost
    todo, older = items()
    start = time.monotonic()
    if args.town and args.desk:
        desk = money.desk_of(args.town, args.desk, "suite")
        if desk is None:
            sys.exit("Нет кода для стола. Сначала: gates/page.py --join --town … --desk …")
        try:
            with money.Place(desk, "gates/suite", most, 15) as place:
                try:
                    judged = judge(todo, older, ask, service, 8)
                    with contextlib.suppress(Exception, SystemExit):
                        desk.post("step", kind="done", text=f"Набор тестов ворот: верно {sum(not wrong(*x) for x in judged)} из {len(judged)}")
                finally:                                # what was asked before a failure is paid too
                    place.asked, place.cost = bool(spent), sum(spent) / 1e6
        except money.Wait as why:
            sys.exit(f"Стол не дал места в дневном пределе: {why}")
    else:
        print("Без --town и --desk цена не попадёт в дневной предел города.")
        judged = judge(todo, older, ask, service, 8)
    count = report(judged)
    print(f"Вопросов {len(spent)}, цена {sum(spent) / 1e4:.3f} цента, одна заявка {sum(spent) / 1e4 / len(todo):.4f} цента, {time.monotonic() - start:.0f} с")
    if args.record:
        keep(service, kept, time.strftime("%Y-%m-%d"))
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
    for service in SERVICES:
        print(f"Заявки с записанными ответами юнитов, {service}, {load(ANSWERS)['made'].get(service, 'не записаны')}:")
        judged, missing = again(service)
        count = report(judged)
        if missing:
            print(f"  Нет записанных ответов: {', '.join(sorted(set(missing)))}. Нужен один раз --live --record --service {service}")
        failed += bool(missing) + count["LOST"] + count["THROUGH"]
    return failed


def main():
    p = argparse.ArgumentParser(description="The test suite of the town.")
    p.add_argument("--all", action="store_true", help="the tests of every part of the town")
    p.add_argument("--live", action="store_true", help="ask real models; costs some cents")
    p.add_argument("--service", default="", choices=["", *SERVICES], help="with --live: who answers; else the first one that has a key")
    p.add_argument("--record", action="store_true", help="with --live: keep the answers for the fast run")
    p.add_argument("--key-file", default="", help="where the key is, see keeper.py")
    p.add_argument("--town", default="", help="with --live: the folder of the town")
    p.add_argument("--desk", default="", metavar="URL", help="with --live: the address of the town")
    args = p.parse_args()
    try:
        bad = live(args) if args.live else fast(FAST + REST * args.all)
    except unit.NoKey as why:
        sys.exit(f"Служба моделей не отвечает юнитам: {why}")
    print("Всё хорошо" if not bad else "Есть ошибки")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
