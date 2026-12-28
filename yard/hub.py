"""What the yard knows of GitHub: issues, pull requests, the bots on them, and the news.

GitHub is only read.  An event, from a webhook or from polling, never changes the picture by itself: it is a
line of the news and a reason to read GitHub again.  So a lost or a repeated event does no harm.

People are not shown by name, only bots are.
"""

import calendar
import fnmatch
import hashlib
import hmac
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

API = "https://api.github.com/"
EVENTS = ("issues", "issue_comment", "pull_request", "pull_request_review", "pull_request_review_comment")
ACTIONS = ("opened", "created", "submitted", "started", "closed", "merged", "reopened", "edited", "updated", "synchronize", "ready_for_review", "converted_to_draft")
LOOK, ROUND = 60, 600                   # seconds between two looks for news, and between two full rounds
NEWS_KEPT = 500
TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
LOGINS = {"chatgpt-codex-connector": "Codex"}
LINK = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|part of|refs?|часть)\b:?\s+([\w.-]+/[\w.-]+)?#(\d+)", re.I)
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)       # an example in a text is not a link
MADE = re.compile(r"^co-authored-by:\s*(.+?)\s*<", re.I | re.M)
POSTED = re.compile(r"^Posted-by:\s*(.+?)\s*(?:\(|$)", re.M)
SPECIALTY = re.compile(r"^Review-as:\s*([\w-]+)", re.I | re.M)
CODEX = re.compile(r"codex-review-state:v1 (\{.*?\}) *-->", re.S)
GATE = re.compile(r"^Review-gate: ", re.M)          # of tools/merge-ready: such a pull request is on its way to the merge
SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (path TEXT PRIMARY KEY, stamp TEXT, etag TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS workers (item TEXT, name TEXT, role TEXT, head TEXT, PRIMARY KEY (item, name, role, head));
CREATE TABLE IF NOT EXISTS news (n INTEGER PRIMARY KEY, key TEXT UNIQUE, at INTEGER, item TEXT, title TEXT, kind TEXT, action TEXT, bot TEXT);
"""


class Limit(Exception):
    """GitHub gives no more answers for now."""


def token():
    """The login of gh, or GITHUB_TOKEN.  Without one GitHub gives 60 answers an hour."""
    if found := os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
        return found
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def signed(secret, body, signature):
    """Is this X-Hub-Signature-256 of the body made with our secret?"""
    right = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(right.encode(), signature.encode())


def seconds(text):
    """The time of GitHub as a number, now if there is none."""
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return int(time.time())


class Hub:
    def __init__(self, folder, plan, fetch=None):
        self.plan, self.repos = plan, plan["repos"]
        self.db_file = os.path.join(folder, "yard.db")
        self.fetch = fetch or self.ask
        self.token = "" if fetch else token()
        self.wake, self.busy = threading.Event(), threading.Lock()
        self.after = lambda: None                   # called when a round has ended
        self.troubles = {}                          # what went wrong in the last round, by repository
        with closing(self.database()) as db:
            db.executescript(SCHEMA)
            row = db.execute("SELECT body, etag FROM answers WHERE path = 'picture'").fetchone()
        self.picture = json.loads(row["body"]) if row else {"at": None, "villages": [], "houses": [], "roads": []}

    def database(self):
        db = sqlite3.connect(self.db_file, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    # ---------- reading GitHub ----------

    def ask(self, path, etag):
        """One request.  Return the body and its ETag, or None if nothing changed."""
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "fu-yard"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if etag:
            headers["If-None-Match"] = etag
        try:
            with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=20) as answer:
                return answer.read().decode(), answer.headers.get("ETag") or ""
        except urllib.error.HTTPError as why:
            if why.code == 304:
                return None
            if why.code == 429 or why.code == 403 and why.headers.get("X-RateLimit-Remaining") == "0":
                raise Limit from None
            raise

    def get(self, path, stamp=None):
        """The answer of GitHub.  With a stamp it is asked for only once for each value of the stamp."""
        with closing(self.database()) as db:
            old = db.execute("SELECT * FROM answers WHERE path = ?", (path,)).fetchone()
            if old and stamp is not None and old["stamp"] == stamp:
                return json.loads(old["body"])
            new = self.fetch(path, old["etag"] if old else "")
            body, etag = new or (old["body"], old["etag"])
            db.execute("INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?)", (path, stamp, etag, body))
        return json.loads(body)

    def pages(self, path, stamp=None):
        found, mark = [], "&" if "?" in path else "?"
        for page in range(1, 11):
            more = self.get(f"{path}{mark}per_page=100&page={page}", stamp)
            found += more
            if len(more) < 100:
                break
        return found

    # ---------- who worked ----------

    def is_bot(self, name):
        return name.split()[0].lower() in (b.lower() for b in self.plan["bots"]) if name.strip() else False

    def bot_of(self, post):
        """The bot that wrote a comment or a review, or "" for a person.

        Bots also write under the login of their owner.  Then their signature counts, but only from somebody
        who has rights in the repository: anybody else could sign with any name."""
        user = post.get("user") or {}
        login = user.get("login", "")
        if login.endswith("[bot]"):
            return LOGINS.get(login[:-5], login[:-5])
        if post.get("author_association") not in TRUSTED:
            return ""
        text = post.get("body") or ""
        if (m := POSTED.search(text)) and self.is_bot(m[1]):
            return m[1][:40]
        return "Claude" if "Generated by [Claude Code]" in text else ""

    def note(self, rows):
        """Workers are only added, so that a bot stays in the list when its comment is no longer among the last ones."""
        with closing(self.database()) as db:
            db.executemany("INSERT OR IGNORE INTO workers VALUES (?, ?, ?, ?)", rows)

    # ---------- one round ----------

    def round(self):
        with self.busy:
            troubles, issues, pulls, details = {}, {}, {}, {}
            for repo in self.repos:
                try:
                    if self.get(f"repos/{repo}")["private"]:
                        troubles[repo] = "закрытый репозиторий, на странице не показан"
                        continue
                    for i in self.pages(f"repos/{repo}/issues?state=open"):
                        if "pull_request" not in i:
                            issues[f"{repo}#{i['number']}"] = i
                    for p in self.pages(f"repos/{repo}/pulls?state=open"):
                        pulls[f"{repo}#{p['number']}"] = p
                    self.note([(f"{repo}#{c['issue_url'].rpartition('/')[2]}", bot, "comment", "")
                               for c in self.get(f"repos/{repo}/issues/comments?sort=updated&direction=desc&per_page=100") if (bot := self.bot_of(c))])
                except Limit:
                    troubles[repo] = "GitHub пока не отвечает: кончился лимит запросов"
                except (OSError, ValueError, KeyError) as why:
                    print(f"yard: {repo}: {why!r}", file=sys.stderr)
                    troubles[repo] = "не удалось прочитать"
                if repo in troubles and "закрытый" not in troubles[repo]:     # the last known picture is better than none
                    issues.update({k: i for k, i in self.known("issues", repo).items() if k not in issues})
                    pulls.update({k: p for k, p in self.known("pulls", repo).items() if k not in pulls})
            def read(key):
                repo = key.partition("#")[0]
                try:
                    details[key] = self.detail(key, pulls[key])
                except Limit:
                    troubles.setdefault(repo, "часть PR ещё не прочитана: кончился лимит запросов")
                except (OSError, ValueError, KeyError) as why:
                    print(f"yard: {key}: {why!r}", file=sys.stderr)
                    troubles.setdefault(repo, "часть PR не удалось прочитать")
            with ThreadPoolExecutor(6) as pool:
                list(pool.map(read, pulls))
            self.troubles = troubles
            picture = self.draw(issues, pulls, details)
            # The time is that of the last round in which something was read.
            picture["at"] = self.picture["at"] if len(troubles) == len(self.repos) else int(time.time())
            with closing(self.database()) as db:
                db.execute("INSERT OR REPLACE INTO answers VALUES ('picture', NULL, '', ?)", (json.dumps(picture, ensure_ascii=False),))
            self.picture = picture
            self.after()

    def known(self, what, repo):
        """The open items of a repository from the answers that are kept."""
        with closing(self.database()) as db:
            rows = db.execute("SELECT body FROM answers WHERE path GLOB ? ORDER BY path", (f"repos/{repo}/{what}[?]state=open*",)).fetchall()
        return {f"{repo}#{i['number']}": i for r in rows for i in json.loads(r["body"]) if "pull_request" not in i}

    def detail(self, key, p):
        repo, _, n = key.partition("#")
        path, stamp, head = f"repos/{repo}/pulls/{n}", p["updated_at"], p["head"]["sha"]
        files = [f["filename"] for f in self.pages(path + "/files", head)]
        commits = self.pages(path + "/commits", head)
        reviews = self.pages(path + "/reviews", stamp)
        # A check and a conflict change without a sign on the pull request.  A question that is answered
        # "nothing changed" is free, but only with a login.
        now = None if self.token else stamp
        one = self.get(path, now)
        checks = self.get(f"repos/{repo}/commits/{head}/check-runs?per_page=100", now)["check_runs"]
        green = {c["name"] for c in checks if c["conclusion"] == "success"}        # a cancelled run that a newer one replaced says nothing
        ends = [c["conclusion"] for c in checks if not (c["conclusion"] == "cancelled" and c["name"] in green)]
        rows = [(key, m, "made", "") for c in commits for m in MADE.findall(c["commit"]["message"]) if self.is_bot(m)]
        if author := self.bot_of({"user": p["user"]}):
            rows.append((key, author, "made", ""))
        places = {}
        for r in reviews:                           # oldest first, so that the last word counts
            if bot := self.bot_of(r):
                rows.append((key, bot, "read", r["commit_id"] or ""))
            if (m := SPECIALTY.search(r["body"] or "")) and (bot or r["author_association"] in TRUSTED):
                places[m[1].lower()] = {"who": bot or "человек", "state": "old" if r["commit_id"] != head else
                                        "trouble" if r["state"] == "CHANGES_REQUESTED" else "done"}
        gate = False
        for c in self.pages(f"repos/{repo}/issues/{n}/comments", stamp):
            gate |= bool(GATE.search(c["body"] or "")) and c.get("author_association") in TRUSTED
            if bot := self.bot_of(c):
                rows.append((key, bot, "comment", ""))
            if bot == "Codex" and (m := CODEX.search(c["body"])):
                review = json.loads(m[1]).get("code_review") or {}
                if review.get("status") == "completed":
                    rows.append((key, "Codex", "read", review.get("commit_sha") or ""))
        self.note(rows)
        return {"files": files, "conflict": one.get("mergeable_state") == "dirty", "places": places, "gate": gate,
                "ci": "red" if any(e not in ("success", "skipped", "neutral", None) for e in ends) else "wait" if None in ends else "green" if ends else "none"}

    # ---------- the picture ----------

    def needed(self, files):
        """The kinds of review that a change needs, the first ones of the plan."""
        return [r for r in self.plan["reviews"] if any(fnmatch.fnmatchcase(f, g) for f in files for g in r["paths"])][:self.plan["reviews_max"]]

    def issue(self, key, issues):
        """An issue that a pull request names, also a closed one.  None: it is not an issue of our repositories."""
        repo, _, n = key.partition("#")
        if key not in issues and repo in self.repos:
            try:
                found = self.get(f"repos/{repo}/issues/{n}", "once")
            except (Limit, OSError, ValueError):
                return None
            if "pull_request" in found:
                return None
            issues[key] = found
        return issues.get(key)

    def draw(self, issues, pulls, details):
        """Villages are issues and directions of the plan, houses are pull requests, a road says who waits for whom."""
        villages, homes, roads = {}, {}, []
        heads = {(k.partition("#")[0], p["head"]["ref"]): k for k, p in pulls.items() if (p["head"]["repo"] or {}).get("full_name") == k.partition("#")[0]}
        parent = {k: up for k, p in pulls.items() if (up := heads.get((k.partition("#")[0], p["base"]["ref"]))) and up != k}
        for d in self.plan["directions"]:
            there = d["issue"] or d["id"]
            villages[there] = {"id": there, "kind": "direction", "name": d["title"], "state": "works", "native": "plan", "url": None}
            homes.update({k: (there, "plan") for k in d["prs"]})
        for key, p in pulls.items():
            for m in LINK.finditer(CODE.sub("", p["body"] or "")):
                target = f"{m[1] or key.partition('#')[0]}#{m[2]}"
                if self.issue(target, issues):
                    homes.setdefault(key, (target, "text"))
        for key, i in issues.items():
            villages[key] = {"id": key, "kind": "issue", "name": villages[key]["name"] if key in villages else i["title"],
                             "state": "works" if i["state"] == "open" else "off", "native": i["state"], "url": i["html_url"]}
        houses = []
        for key, p in pulls.items():
            up, seen = key, set()
            while up not in homes and up in parent and up not in seen:      # a stacked pull request lives where its parent does
                seen.add(up)
                up = parent[up]
            there, why = homes.get(up, (None, None))
            d = details.get(key)
            trouble = d and (d["ci"] == "red" or d["conflict"])
            places = d and [{"id": r["id"], "for": r["title"], "who": None, "state": "empty", **d["places"].get(r["id"], {})} for r in self.needed(d["files"])]
            houses.append({"id": key, "in": there, "why": "stack" if up != key and there else why, "kind": "pr", "name": p["title"],
                           "state": "trouble" if trouble else "nodata" if d is None else "starts" if p["draft"] else "works",
                           "native": "draft" if p["draft"] else "open", "url": p["html_url"], "head": p["head"]["sha"],
                           "ci": d and d["ci"], "conflict": d and d["conflict"], "gate": bool(d and d["gate"]), "places": places})
            roads += [{"from": key, "to": to} for to in [parent.get(key), *self.plan["after"].get(key, [])] if to in pulls]
        return {"villages": list(villages.values()), "houses": houses, "roads": roads}

    def workers(self):
        """{item: {name: {"roles": ..., "now": has it read the present state}}}"""
        heads, found = {h["id"]: h["head"] for h in self.picture["houses"]}, {}
        with closing(self.database()) as db:
            for r in db.execute("SELECT * FROM workers ORDER BY rowid"):
                w = found.setdefault(r["item"], {}).setdefault(r["name"], {"roles": [], "now": False})
                if r["role"] not in w["roles"]:
                    w["roles"].append(r["role"])
                w["now"] |= r["role"] == "read" and r["head"] == heads.get(r["item"])
        return found

    # ---------- the news ----------

    def event(self, kind, key, body, at=None):
        """One event, in the shape of a webhook.  True if it is new and about something that we show."""
        repo, thing = body["repository"], body.get("pull_request") or body.get("issue")
        if kind not in EVENTS or body.get("action") not in ACTIONS or thing is None or repo["full_name"] not in self.repos or repo.get("private"):
            return False
        post = body.get("comment") or body.get("review")
        if post:                                    # the same comment may come by both ways
            key = f"{kind} {post['id']} {body.get('action')}"
        bot = self.bot_of(post or {**(thing if body["action"] == "opened" else {}), "user": body.get("sender")})
        with closing(self.database()) as db:
            new = db.execute("INSERT OR IGNORE INTO news (key, at, item, title, kind, action, bot) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (key, at or int(time.time()), f"{repo['full_name']}#{thing['number']}", str(thing.get("title") or "")[:200], kind,
                              body["action"], bot)).rowcount == 1
            db.execute("DELETE FROM news WHERE n <= (SELECT max(n) FROM news) - ?", (NEWS_KEPT,))
        return new

    def look(self):
        """Ask GitHub for the news.  True if there are any.  The answer of GitHub may be some minutes late."""
        new = False
        names = {"IssuesEvent": "issues", "IssueCommentEvent": "issue_comment", "PullRequestEvent": "pull_request",
                 "PullRequestReviewEvent": "pull_request_review", "PullRequestReviewCommentEvent": "pull_request_review_comment"}
        for repo in self.repos:
            try:
                for ev in reversed(self.get(f"repos/{repo}/events?per_page=100")):
                    if ev["type"] in names and ev.get("public"):
                        new |= self.event(names[ev["type"]], ev["id"], {**ev["payload"], "repository": {"full_name": repo}, "sender": ev["actor"]}, seconds(ev["created_at"]))
            except Limit:
                break
            except (OSError, ValueError, KeyError) as why:
                print(f"yard: events of {repo}: {why!r}", file=sys.stderr)
        return new

    def news(self, count):
        with closing(self.database()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM news ORDER BY at DESC, n DESC LIMIT ?", (count,))]

    def watch(self, hooked):
        """The one on duty.  hooked() tells whether a webhook brings the news, else it asks for them itself."""
        last = float("-inf")
        while True:
            news = self.wake.is_set()
            self.wake.clear()
            try:
                if not hooked():
                    news |= self.look()
                if news or time.monotonic() - last >= ROUND:
                    last = time.monotonic()
                    self.round()
            except Exception as why:                # a round may fail, the one on duty stays
                print(f"yard: {why!r}", file=sys.stderr)
            # Without a login GitHub gives 60 answers an hour, so look only once in a round.
            if self.wake.wait(LOOK if self.token or hooked() else ROUND):
                time.sleep(3)                       # several events often come together
