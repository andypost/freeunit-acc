#!/usr/bin/env python3
"""Build a private state.json from a registry of machines, services, access
and spending.

  registry/build.py <registry directory> <state.json> [--records-url URL]

The registry directory holds machines.yml, services.yml, access.yml and
spending.csv (see registry/README.md; a made-up one is in registry/example).
The output is replaced by rename, with mode 0640.

The program checks before it writes: an unknown field, an unknown id, a
repeated id or a value that looks like a secret stops it, and the old
state.json stays.  A message names the place, never the value.

Needs PyYAML.
"""

import argparse
import csv
import datetime
import json
import os
import re
import sys
import tempfile
from decimal import Decimal, InvalidOperation

import yaml

MAX_STATE = 256 * 1024
MAX_ROWS = 200                      # the page shows no more

STATUSES = ("active", "idle", "planned", "off")
COMMON = {"id", "provider", "purpose", "owner", "status", "price", "currency",
          "per", "payer", "renews", "secret_at", "notes"}
FIELDS = {
    "machines": COMMON,
    "services": COMMON | {"cap", "cap_per"},
    "access": {"who", "target", "rights", "via", "until", "notes"},
}
SPENDING = ["date", "service", "amount", "currency", "note"]

SECRET = re.compile(
    r"-----BEGIN|\b(sk-|sk_|ghp_|gho_|ghs_|github_pat_|glpat-|glrt-|xox[abp]-|"
    r"AKIA|AIza|hf_|AGE-SECRET-KEY-)\w|://[^/\s:@]+:[^/\s@]+@")
LONG_TOKEN = re.compile(r"[A-Za-z0-9+_=-]{32,}")


class Problem(Exception):
    pass


def check_secret(value, where):
    text = str(value)
    hit = SECRET.search(text)

    for token in LONG_TOKEN.findall(text):
        if re.search(r"\d", token) and re.search(r"[A-Za-z]", token):
            hit = True

    if hit:
        raise Problem(f"{where}: the value looks like a secret; "
                      "write where it is kept instead")


def money(value, where):
    if isinstance(value, bool):
        raise Problem(f"{where}: not a number")

    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise Problem(f"{where}: not a number") from None

    if not number.is_finite():
        raise Problem(f"{where}: not a number")

    return number


def show(number):
    return f"{number:.2f}"


def date(value, where):
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError:
        raise Problem(f"{where}: not a date, use YYYY-MM-DD") from None


def currency(value, where):
    if not re.fullmatch(r"[A-Z]{3}", str(value or "")):
        raise Problem(f"{where}: needs a three-letter currency")
    return value


def load(directory, name):
    path = os.path.join(directory, name + ".yml")

    with open(path, encoding="utf-8") as f:
        try:
            rows = yaml.safe_load(f) or []
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            line = f", line {mark.line + 1}" if mark else ""
            raise Problem(f"{name}.yml{line}: not valid YAML") from None

    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise Problem(f"{name}.yml: must be a list of records")

    for i, row in enumerate(rows, 1):
        where = f"{name}.yml, record {i}"

        for key, value in row.items():
            if key not in FIELDS[name]:
                # The name itself can be a pasted secret, so do not print it.
                raise Problem(f"{where}: unknown field; allowed: "
                              + ", ".join(sorted(FIELDS[name])))
            if isinstance(value, (dict, list)):
                raise Problem(f"{where}, {key}: must be one value")
            check_secret(value, f"{where}, {key}")

    return rows


def text(row, *names):
    return {n: str(row[n]) for n in names if row.get(n) is not None}


def items(rows, name, seen):
    out = []

    for i, row in enumerate(rows, 1):
        where = f"{name}.yml, record {i}"
        ident = str(row.get("id") or "")

        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", ident):
            raise Problem(f"{where}: needs an id of small letters, digits, '-' and '.'")
        if ident in seen:
            raise Problem(f"{where}: the id is used twice")
        seen.add(ident)

        item = text(row, "id", "provider", "purpose", "owner", "payer",
                    "secret_at", "notes")
        item["status"] = row.get("status", "active")
        if item["status"] not in STATUSES:
            raise Problem(f"{where}, status: use one of " + ", ".join(STATUSES))

        if row.get("per") == "use":
            if row.get("price") is not None:
                raise Problem(f"{where}: 'per: use' takes no price")
            item["per"] = "use"
        elif row.get("price") is not None:
            price = money(row["price"], f"{where}, price")
            if price < 0:
                raise Problem(f"{where}, price: below zero")
            item["price"] = show(price)
            if price:
                item["currency"] = currency(row.get("currency"), where)
                item["per"] = row.get("per", "month")
                if item["per"] not in ("month", "year"):
                    raise Problem(f"{where}, per: use month, year or use")

        if row.get("renews") is not None:
            item["renews"] = date(row["renews"], f"{where}, renews").isoformat()

        if row.get("cap") is not None:
            cap = money(row["cap"], f"{where}, cap")
            if cap <= 0:
                raise Problem(f"{where}, cap: must be above zero")
            item["cap"] = show(cap)
            item["currency"] = currency(row.get("currency"), where)
            item["cap_per"] = row.get("cap_per", "month")
            if item["cap_per"] not in ("month", "total"):
                raise Problem(f"{where}, cap_per: use month or total")

        out.append(item)

    return out


def spending(directory, ids, today):
    """Sum per (id, currency): this month and in all."""
    sums = {}

    with open(os.path.join(directory, "spending.csv"), encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != SPENDING:
            raise Problem("spending.csv: the first line must be " + ",".join(SPENDING))

        for row in reader:
            where = f"spending.csv, line {reader.line_num}"
            if None in row or None in row.values():
                raise Problem(f"{where}: wrong number of columns")
            for key, value in row.items():
                check_secret(value, f"{where}, {key}")

            day = date(row["date"], where)
            if day > today:
                raise Problem(f"{where}: the date is in the future")
            if row["service"] not in ids:
                raise Problem(f"{where}: the service is not in the registry")

            amount = money(row["amount"], where)
            key = (row["service"], currency(row["currency"], where))
            month, total = sums.get(key, (Decimal(0), Decimal(0)))
            if (day.year, day.month) == (today.year, today.month):
                month += amount
            sums[key] = (month, total + amount)

    return sums


def spend_rows(everything, sums):
    rows = []

    for item in everything:
        ident, cap = item["id"], item.get("cap")
        used = {c: v for (i, c), v in sums.items() if i == ident}

        if cap:
            if set(used) - {item["currency"]}:
                raise Problem(f"spending.csv: {ident} has a limit in {item['currency']} "
                              "and spending in another currency")
            used.setdefault(item["currency"], (Decimal(0), Decimal(0)))

        for cur, (month, total) in sorted(used.items()):
            row = {"id": ident, "currency": cur, "month": show(month), "total": show(total)}
            if cap:
                part = (month if item["cap_per"] == "month" else total) / Decimal(cap)
                row.update(cap=cap, cap_per=item["cap_per"],
                           state="over" if part >= 1 else "low" if part >= Decimal("0.8") else "ok")
            rows.append(row)

    return rows


def fixed_costs(everything):
    """Known prices of the active items per month, by currency."""
    sums, unknown = {}, 0

    for item in everything:
        if item["status"] in ("planned", "off"):
            continue
        if item.get("per") == "use":
            continue
        if "price" not in item:
            unknown += 1
        elif item.get("per"):
            price = Decimal(item["price"]) / (12 if item["per"] == "year" else 1)
            sums[item["currency"]] = sums.get(item["currency"], Decimal(0)) + price

    return {"month": [{"currency": c, "amount": show(a)} for c, a in sorted(sums.items())],
            "unknown": unknown}


def build(directory, now, records_url=None):
    seen = set()
    machines = items(load(directory, "machines"), "machines", seen)
    services = items(load(directory, "services"), "services", seen)
    access = []

    for i, row in enumerate(load(directory, "access"), 1):
        where = f"access.yml, record {i}"
        if not row.get("who") or not row.get("rights"):
            raise Problem(f"{where}: needs who and rights")
        if row.get("target") not in seen:
            raise Problem(f"{where}: the target is not in the registry")
        entry = text(row, "who", "target", "rights", "via", "notes")
        if row.get("until") is not None:
            entry["until"] = date(row["until"], f"{where}, until").isoformat()
        access.append(entry)

    everything = machines + services
    spend = spend_rows(everything, spending(directory, seen, now.date()))

    for name, rows in (("machines", machines), ("services", services),
                       ("access", access), ("spending", spend)):
        if len(rows) > MAX_ROWS:
            raise Problem(f"{name}: more than {MAX_ROWS} rows")

    registry = {"machines": machines, "services": services, "access": access,
                "spend": spend, "fixed": fixed_costs(everything)}

    if records_url:
        if not records_url.startswith("https://"):
            raise Problem("--records-url: must start with https://")
        check_secret(records_url, "--records-url")
        registry["records_url"] = records_url

    return {"version": 2, "scope": "private",
            "updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stale_after_s": 26 * 3600, "registry": registry}


def write(path, state):
    data = (json.dumps(state, ensure_ascii=False, indent=1) + "\n").encode()
    if len(data) > MAX_STATE:
        raise Problem("the state is over 256 KiB")

    fd, tmp = tempfile.mkstemp(prefix=".state-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            os.fchmod(f.fileno(), 0o640)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("registry")
    parser.add_argument("state")
    parser.add_argument("--records-url", help="where the records are edited")
    args = parser.parse_args()

    try:
        now = datetime.datetime.now(datetime.timezone.utc)
        write(args.state, build(args.registry, now, args.records_url))
    except (Problem, OSError, UnicodeDecodeError, csv.Error) as e:
        sys.exit(f"build.py: {e}")


if __name__ == "__main__":
    main()
