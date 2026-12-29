"""How much the parts of the town take, over time: docs/meter.md.  The numbers lie beside the events, in events.db.

Every number is kept for a minute, an hour and a day.  Minutes stay two days, hours ninety days and days a year,
so the file stops growing, and a slow growth is still there to see after months.  An hour and a day keep the lowest,
the highest, the sum and the count of what was measured in them.
"""

import statistics
import time
from contextlib import closing

import events

SPANS = {"minutes": (60, 2 * 86400), "hours": (3600, 90 * 86400), "days": (86400, 365 * 86400)}   # seconds of one step; how long it is kept
SERIES = 200                                        # so that no source can fill the file
FRESH = 3 * 3600                                    # a part that was not measured for so long is gone
UNIT = {"memory": "KB", "disk": "KB", "cache": "KB", "free": "KB", "time": "us"}
# What counts as growth: so many times the usual, and at least so much more, in the unit of the row.
GROWTH = {"memory": (1.2, 10 * 1024), "disk": (1.2, 200 * 1024), "cache": (1.2, 200 * 1024), "time": (1.3, 100_000)}
RECENT, WEEK, MONTH = 2, (24, 8 * 24), (8, 35)      # the last whole hours that must all be above; hours and days of the past to compare with
ENOUGH = {"hours": 12, "days": 3}                   # steps of the past; with fewer nothing is said


def create(db):
    db.execute("CREATE TABLE IF NOT EXISTS series (id INTEGER PRIMARY KEY, thing TEXT NOT NULL, what TEXT NOT NULL, how TEXT NOT NULL, UNIQUE (thing, what, how))")
    db.execute("CREATE TABLE IF NOT EXISTS minutes (series INTEGER, t INTEGER, value INTEGER NOT NULL, PRIMARY KEY (series, t)) WITHOUT ROWID")
    for span in ("hours", "days"):
        db.execute(f"CREATE TABLE IF NOT EXISTS {span} (series INTEGER, t INTEGER, low INTEGER NOT NULL, high INTEGER NOT NULL, "
                   "total INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (series, t)) WITHOUT ROWID")


def database():
    db = events.database()
    create(db)
    return db


def add(found, at=None):
    """Keep what was measured now.  found: {(thing, what, how): whole number}.  Another way to measure is another row: the two cannot be compared."""
    at = int(time.time() if at is None else at)
    with closing(database()) as db:
        for (thing, what, how), value in found.items():
            row = db.execute("SELECT id FROM series WHERE thing = ? AND what = ? AND how = ?", (thing, what, how)).fetchone()
            if row is None:
                if db.execute("SELECT count(*) FROM series").fetchone()[0] >= SERIES:
                    continue
                n = db.execute("INSERT INTO series (thing, what, how) VALUES (?, ?, ?)", (thing, what, how)).lastrowid
            else:
                n = row["id"]
            db.execute("INSERT OR REPLACE INTO minutes VALUES (?, ?, ?)", (n, at // 60, value))
            for span in ("hours", "days"):
                db.execute(f"INSERT INTO {span} VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT (series, t) DO UPDATE SET low = min(low, excluded.low), "
                           "high = max(high, excluded.high), total = total + excluded.total, count = count + 1", (n, at // SPANS[span][0], value, value, value))
        for span, (step, kept) in SPANS.items():
            db.execute(f"DELETE FROM {span} WHERE series IN (SELECT id FROM series) AND t < ?", ((at - kept) // step,))
        db.execute("DELETE FROM series WHERE id NOT IN (SELECT series FROM days)")
        db.execute("COMMIT")


def usual(db, n, now):
    """What this row was a week ago and a month ago, as far as it is known: a list of zero to two numbers."""
    found = []
    for span, (near, far) in (("hours", WEEK), ("days", MONTH)):
        t = now // SPANS[span][0]
        past = [r["total"] / r["count"] for r in db.execute(f"SELECT total, count FROM {span} WHERE series = ? AND t >= ? AND t <= ?", (n, t - far, t - near))]
        if len(past) >= ENOUGH[span]:
            found.append(statistics.median(past))
    return found


def grown(db, n, what, now):
    """What it was before, if it grew; else None.  One high hour is not enough."""
    if what not in GROWTH:
        return None
    times, more = GROWTH[what]
    t = now // 3600
    last = [r["total"] / r["count"] for r in db.execute("SELECT total, count FROM hours WHERE series = ? AND t >= ? AND t < ?", (n, t - RECENT, t))]
    if len(last) < RECENT:
        return None
    before = [u for u in usual(db, n, now) if min(last) >= u * times and min(last) >= u + more]
    return int(min(before)) if before else None


def read(now=None):
    """Every part that is there now: the last number, the last 24 hours, and what it was before if it grew."""
    now = int(time.time() if now is None else now)
    found = []
    with closing(database()) as db:
        for s in db.execute("SELECT * FROM series ORDER BY what, thing, id").fetchall():
            last = db.execute("SELECT t, value FROM minutes WHERE series = ? ORDER BY t DESC LIMIT 1", (s["id"],)).fetchone()
            if last is None or last["t"] * 60 < now - FRESH:
                continue
            day = db.execute("SELECT min(low) AS low, max(high) AS high, sum(total) / sum(count) AS average FROM hours WHERE series = ? AND t > ?",
                             (s["id"], now // 3600 - 24)).fetchone()
            found.append({"id": s["id"], "thing": s["thing"], "what": s["what"], "how": s["how"], "now": last["value"], "at": last["t"] * 60,
                          **dict(day), "before": grown(db, s["id"], s["what"], now)})
        db.execute("COMMIT")
    return found


def history(n, hours=24, days=30):
    """One row over time, the newest first; None when there is no such row."""
    with closing(database()) as db:
        s = db.execute("SELECT * FROM series WHERE id = ?", (n,)).fetchone()
        steps = {span: [{"at": r["t"] * SPANS[span][0], "low": r["low"], "average": r["total"] // r["count"], "high": r["high"]}
                        for r in db.execute(f"SELECT * FROM {span} WHERE series = ? ORDER BY t DESC LIMIT ?", (n, limit))]
                 for span, limit in (("hours", hours), ("days", days))}
        db.execute("COMMIT")
    return {**dict(s), **steps} if s else None


def tell(found, words):
    """Make an event when a part begins to grow and when it is as before again.  words(row) says it for people."""
    with closing(events.database()) as db:
        for r in found:
            thing = f"{r['what']} {r['thing']}"
            before = events.last(db, "meter", thing=thing)
            grows = before is not None and before["what"] == "grows"
            if (r["before"] is not None) != grows:
                events.add(db, "meter", "settles" if grows else "grows", thing=thing, text="" if grows else words(r))
        db.execute("COMMIT")
