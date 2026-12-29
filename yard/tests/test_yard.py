"""The yard with a small GitHub of its own: no network, no real webhook.

  python3 -I -m unittest discover -s yard/tests
"""

import hashlib
import hmac
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock
from wsgiref.simple_server import make_server

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import hub  # noqa: E402
import yard  # noqa: E402

OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
OWNER = {"user": {"login": "owner"}, "author_association": "OWNER"}
PLAN = {"repos": ["o/a", "o/b"], "desk_repo": "o/a", "after": {"o/b#1": ["o/a#10"]}, "bots": ["Claude", "Muse"], "reviews_max": 2,
        "directions": [{"id": "mail", "title": "Почта", "issue": None, "prs": ["o/b#1"]}],
        "reviews": [{"id": "security", "title": "безопасность", "paths": ["desk/*"]}, {"id": "python", "title": "Python", "paths": ["*.py"]},
                    {"id": "words", "title": "тексты", "paths": ["*.md"]}]}


def pull(repo, n, base="main", body="", draft=True, title="", user="owner"):
    return {"number": n, "title": title or f"change {n}", "body": body, "draft": draft, "html_url": f"https://github.com/{repo}/pull/{n}", "updated_at": "t1",
            "user": {"login": user}, "head": {"ref": f"b{n}", "sha": f"sha{n}", "repo": {"full_name": repo}}, "base": {"ref": base}}


class GitHub:
    """Answers by path.  What is not set is an empty list."""

    def __init__(self):
        self.asked, self.down, self.commit = [], None, "x\n\nCo-Authored-By: Claude Opus 5.6 <a@b>\nCo-authored-by: Some Person <p@q>"
        issue = {"number": 1, "title": "Наладить <почту>", "state": "open", "html_url": "https://github.com/o/a/issues/1"}
        self.pulls = {"o/a": [pull("o/a", 10, body="Part of #1"), pull("o/a", 11, base="b10"), pull("o/a", 12, body="Closes #10")], "o/b": [pull("o/b", 1)]}
        self.issues = {"o/a": [issue, {"number": 10, "pull_request": {}}, {**issue, "number": 2, "title": "Без PR"}], "o/b": []}
        self.reviews, self.comments, self.checks, self.private = {}, [], ["success"], False
        self.stone, self.items = {"title": "1.<0>", "state": "open", "html_url": "https://github.com/o/a/milestone/3", "due_on": "2099-12-31T00:00:00Z"}, []
        self.files, self.talk = ["desk/desk.py", "README.md"], {}

    def __call__(self, path, etag):
        self.asked.append(path)
        if self.down:
            raise self.down
        owner, name, *rest = path.removeprefix("repos/").partition("?")[0].split("/")
        repo, second = f"{owner}/{name}", rest[0] if rest else ""
        if not rest:
            found = {"private": self.private}
        elif second == "milestones":
            found = self.stone
        elif rest == ["issues"] and "milestone=" in path:
            found = self.items
        elif rest == ["issues"]:
            found = self.issues[repo]
        elif rest == ["pulls"]:
            found = self.pulls[repo]
        elif rest == ["issues", "comments"]:
            found = self.comments if repo == "o/a" else []
        elif second == "issues" and rest[-1] == "comments":
            found = self.talk.get(f"{repo}#{rest[1]}", [])
        elif second == "issues" and len(rest) == 2:
            found = next(i for i in self.issues[repo] if i["number"] == int(rest[1]))
        elif second == "commits":
            found = {"check_runs": [{"name": f"c{i}", "conclusion": c} for i, c in enumerate(self.checks)]}
        elif second == "pulls" and len(rest) == 2:
            found = {"mergeable_state": "clean"}
        else:
            found = {"files": [{"filename": f} for f in self.files], "commits": [{"commit": {"message": self.commit}}],
                     "reviews": self.reviews.get(f"{repo}#{rest[1]}" if len(rest) > 1 else "", [])}.get(rest[-1], [])
        return json.dumps(found), ""


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.github = GitHub()
        self.yard = yard.Yard(self.folder, PLAN, hook=True, fetch=self.github)

    def houses(self):
        self.yard.hub.round()
        return {h["id"]: h for v in self.yard.look() for h in v["houses"]}

    def get(self, path, method="GET", body=b"", **env):
        path, _, query = path.partition("?")
        codes = []
        found = self.yard({"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query, "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body), "HTTP_HOST": "127.0.0.1:8241", **env},
                          lambda code, headers: codes.append(int(code[:3])))
        return codes[0], b"".join(found).decode()


class Picture(Base):
    def test_a_pull_request_finds_its_issue(self):
        found = self.houses()
        self.assertEqual([[(x["in"], x["why"]) for x in found[k]["homes"]] for k in ("o/a#10", "o/a#11", "o/a#12", "o/b#1")],
                         [[("o/a#1", "text")], [("o/a#1", "stack")], [], [("mail", "plan")]])      # 12 names a pull request, not an issue
        self.assertEqual((found["o/a#11"]["after"], found["o/b#1"]["after"]), (["o/a#10"], ["o/a#10"]))

    def test_an_example_in_code_is_no_link(self):
        self.github.pulls["o/a"] = [pull("o/a", 10, body="Write `Part of #1` or\n```\nCloses #1\n```")]
        self.assertEqual(self.houses()["o/a#10"]["homes"], [])

    def test_the_ways_to_name_an_issue(self):
        for text, found in (("Closes #1", ["o/a#1"]), ("Fixes #1, #2 and o/b#3.", ["o/a#1", "o/a#2", "o/b#3"]), ("Closes https://github.com/o/a/issues/2\nCloses #1", ["o/a#2", "o/a#1"]),
                            ("Refs #1, and #1", ["o/a#1"]), ("Closes https://github.com/o/a/pull/2", []), ("Since #1, #2", []), (None, [])):
            self.assertEqual(hub.links(text, "o/a"), found, text)

    def test_a_pull_request_stands_with_each_of_its_issues(self):
        self.yard.hub.plan = {**PLAN, "merge": ["o/a"], "directions": [{"id": "mail", "title": "Почта", "issue": None, "prs": ["o/a#10"]}]}
        self.github.pulls["o/a"] = [pull("o/a", 10, body="Closes #1, #2", draft=False)]
        self.houses()
        self.assertEqual({v["id"]: [(h["why"], h["also"]) for h in v["houses"]] for v in self.yard.look() if any(h["id"] == "o/a#10" for h in v["houses"])},
                         {"mail": [("plan", ["o/a#1", "o/a#2"])], "o/a#1": [("text", ["mail", "o/a#2"])], "o/a#2": [("text", ["mail", "o/a#1"])]})
        self.assertIn("Относится и к: <a href=\"/at?id=mail\">Почта</a>", self.get("/at?id=o/a%231")[1])
        self.assertEqual(self.yard.map("o/a#2")["houses"][0]["also"], ["mail", "o/a#1"])
        self.assertEqual([self.get(p)[1].count("o/a#10\t") for p in ("/now", "/merge")], [1, 1])       # but it is one pull request
        self.assertEqual(self.get("/path")[1].count("a#10</a>"), 1)

    def test_a_picture_of_an_older_version_is_shown(self):
        self.houses()
        self.yard.hub.picture = {"at": 1, "villages": [], "roads": [], "houses": [{**{k: v for k, v in h.items() if k != "homes"}, "in": None} for h in self.yard.hub.picture["houses"]]}
        self.assertEqual([self.get(p)[0] for p in ("/", "/at?id=none", "/road")], [200, 200, 404])

    def test_news_of_an_older_version_are_shown(self):
        with yard.hub.closing(self.yard.hub.database()) as db:
            db.execute("INSERT INTO news (key, at, item, title, kind, action, bot) VALUES ('k', 1, 'o/a#10', '', 'issues', 'assigned', '')")
        self.assertEqual(self.get("/")[0], 200)

    def test_an_issue_of_the_plan_is_one_village_with_the_direction(self):
        self.yard.hub.plan = {**PLAN, "directions": [{"id": "mail", "title": "Почта", "issue": "o/a#1", "prs": ["o/b#1"]}]}
        self.houses()
        self.assertEqual([(v["name"], v["kind"], len(v["houses"])) for v in self.yard.look() if v["id"] == "o/a#1"], [("Почта", "issue", 3)])

    def test_places_for_reviews(self):
        review = {**OWNER, "state": "COMMENTED", "commit_id": "sha10", "body": "Posted-by: Muse Spark (x)\nReview-as: security"}
        self.github.reviews["o/a#10"] = [review]
        house = self.houses()["o/a#10"]
        self.assertEqual([(p["id"], p["who"], p["state"]) for p in house["places"]], [("security", "Muse Spark", "done"), ("python", None, "empty")])
        self.assertEqual(house["bots"], [{"name": "Claude Opus 5.6", "roles": ["made"], "now": False}, {"name": "Muse Spark", "roles": ["read"], "now": True}])
        for change, state in (({"commit_id": "old"}, "old"), ({"state": "CHANGES_REQUESTED"}, "trouble")):
            self.github.reviews["o/a#10"] = [review, {**review, **change}]
            self.github.pulls["o/a"][0]["updated_at"] += "+"
            self.assertEqual(self.houses()["o/a#10"]["places"][0]["state"], state)

    def test_a_stranger_can_not_sign_as_a_bot_or_fill_a_place(self):
        self.github.reviews["o/a#10"] = [{**OWNER, "author_association": "NONE", "state": "APPROVED", "commit_id": "sha10", "body": "Posted-by: Muse\nReview-as: security"}]
        house = self.houses()["o/a#10"]
        self.assertEqual((house["places"][0]["state"], [b["name"] for b in house["bots"]]), ("empty", ["Claude Opus 5.6"]))

    def test_people_are_not_named(self):
        self.github.comments = [{**OWNER, "body": "hi", "issue_url": "x/1"}, {**OWNER, "body": "Posted-by: Claude Opus 5.5 (c)", "issue_url": "x/1"}]
        self.houses()
        page = self.get("/at?id=o/a%231")[1]
        self.assertIn("Claude Opus 5.5 (комментировал)", page)
        self.assertNotIn("Some Person", page + json.dumps(self.yard.map("o/a#1")))
        self.assertNotIn("owner", page)

    def test_red_checks_and_the_desk(self):
        self.github.checks = ["success", "failure"]
        self.yard.pulse.now = lambda: {"bots": [{"name": "muse", "state": "works", "task": "PR 10: x"}, {"name": "dot", "state": "free", "task": "PR 11"},
                                                {"name": "pi", "state": "taken", "task": "o/b#1 y"}]}
        found = self.houses()
        self.assertEqual((found["o/a#10"]["state"], found["o/a#10"]["busy"], found["o/a#11"]["busy"], found["o/b#1"]["busy"]),
                         ("trouble", [{"name": "muse", "state": "works"}], [], [{"name": "pi", "state": "taken"}]))

    def test_no_answer_keeps_the_last_picture_and_its_time(self):
        self.houses()
        self.yard.hub.picture["at"] = 1000
        for why in (hub.Limit(), OSError("down")):
            self.github.down = why
            self.assertEqual(len(self.houses()), 4)
            self.assertEqual(self.yard.hub.picture["at"], 1000)
        self.assertIn("не удалось прочитать", self.get("/")[1])

    def test_a_limit_in_the_middle_leaves_the_rest_unread(self):
        with mock.patch.object(self.yard.hub, "detail", side_effect=hub.Limit):
            self.assertEqual({h["state"] for h in self.houses().values()}, {"nodata"})
        self.assertIn("подробности ещё не прочитаны", self.get("/")[1])

    def test_unchanged_pull_requests_are_not_read_again(self):
        self.houses()
        self.github.asked.clear()
        self.houses()
        self.assertFalse([p for p in self.github.asked if "/pulls/" in p])

    def test_a_private_repository_is_not_shown(self):
        self.github.private = True
        self.assertEqual(self.houses(), {})
        self.assertIn("закрытый", self.get("/")[1])


class Pages(Base):
    def test_no_answer_is_over_16_kb_and_nothing_is_lost(self):
        self.github.pulls["o/a"] = [pull("o/a", n, body="Part of #1", title="Ж<" * 100) for n in range(20, 110)]
        self.github.issues["o/a"] += [{"number": n, "title": "Ж" * 200, "state": "open", "html_url": "https://x"} for n in range(200, 260)]
        self.houses()
        for i in range(400):
            self.yard.hub.event("issues", str(i), {"action": "opened", "repository": {"full_name": "o/a"}, "issue": {"number": 1, "title": "Ж" * 200}})
        for path in ("/now", "/map", "/map?in=o/a%231"):
            self.assertLess(len(self.get(path)[1].encode()), 15_500, path)
        self.assertGreater(self.yard.map("o/a#1")["left_out"], 0)
        seen, path = set(), "/at?id=o/a%231"
        while path:
            code, page = self.get(path)
            self.assertLess(len(page.encode()), 15_500, path)
            seen |= {n for n in range(20, 110) if f"/pull/{n}\"" in page}
            path = page.partition('<p><a href="/at?id=o/a%231&amp;from=')[2].partition('"')[0]
            path = path and "/at?id=o/a%231&from=" + path
        self.assertEqual(len(seen), 90)
        for path in ("/", "/open", "/news"):
            self.assertLess(len(self.get(path)[1].encode()), 15_500, path)

    def test_text_from_github_is_escaped(self):
        self.houses()
        self.assertIn("Наладить &lt;почту&gt;", self.get("/")[1])
        self.assertNotIn("<почту>", self.get("/")[1])

    def test_the_map_names_its_town(self):
        self.assertEqual(json.loads(self.get("/map")[1])["town"], "freeunit")
        with mock.patch.dict(os.environ, {"DESK_TOWN": "local"}):
            self.assertEqual(json.loads(self.get("/map")[1])["town"], "local")

    def test_unknown_addresses(self):
        self.assertEqual([self.get(p)[0] for p in ("/x", "/at?id=x", "/map?in=x")], [404] * 3)


def item(n, state="open", title="", **more):
    return {"number": n, "title": title or f"thing {n}", "state": state, "html_url": f"https://github.com/o/a/issues/{n}", "body": "", **more}


def closed_pull(n, body="", merged="2026-12-01T00:00:00Z"):
    return item(n, "closed", body=body, pull_request={"merged_at": merged})


class Road(Base):
    """The road to a milestone that exists on GitHub."""

    def setUp(self):
        super().setUp()
        self.yard.hub.plan = {**PLAN, "merge": ["o/a"], "milestones": ["o/a/milestone/3", "o/x/milestone/1"]}
        self.github.items = [item(1), item(2, title="Пусто <2>"), item(3, "closed"), item(4, "closed", state_reason="not_planned"),
                             item(10, body="Part of #1", pull_request={"merged_at": None}, draft=True), closed_pull(20, "Closes #1, #3"), closed_pull(21), closed_pull(22, merged=None)]

    def lines(self):
        self.houses()
        return [line.split("\t")[:3] for line in self.get("/milestone")[1].splitlines() if not line.startswith("#")]

    def test_issues_houses_and_sums(self):
        self.assertEqual(self.lines(), [["frame", "o/a#10", "o/a#1"], ["frame", "o/a#11", "o/a#1"], ["plot", "-", "o/a#2"], ["light", "o/a#20", "o/a#1,o/a#3"],
                                        ["light", "o/a#21", "-"], ["gone", "o/a#22", "-"], ["dropped", "-", "o/a#4"]])
        page = self.get("/road")[1]
        self.assertIn("Срок 31 декабря 2099. Осталось: задач 2, PR 1. Сделано: задач 2, PR 2, ещё 1 закрыто без слияния.", page)
        self.assertIn(page.partition("<p>Срок")[2].partition("</p>")[0], self.get("/")[1])
        self.assertIn("Тот же дом стоит и во дворе a#3", page)
        self.assertIn("Тот же дом стоит и во дворе a#1", page)
        self.assertIn("Пусто &lt;2&gt;", page)
        self.assertIn("Сам PR к вехе не приписан", page)                    # 11 is in the stack of 10, not in the milestone
        self.assertNotIn("a#21", page)
        self.assertIn("a#21", self.get("/road?rest=1")[1])
        self.assertEqual([self.get(p)[0] for p in ("/road?id=o/a/milestone/3", "/road?id=o/x/milestone/1", "/milestone?id=x")], [200, 404, 404])
        self.assertFalse([v for v in self.yard.look() if v["id"] == "o/a#3"])       # a closed issue of a milestone is no village

    def test_the_roof_comes_from_merge_ready_and_new_code_takes_it_off(self):
        self.github.pulls["o/a"][0]["draft"] = self.github.items[4]["draft"] = False
        self.assertEqual(self.lines()[0][0], "walls")
        checks = [{"id": i, "state": "clean", "text": "", "head": "sha10", "carried": False} for i in ("ci", "astra", "dsh", "codex")]
        with open(os.path.join(self.yard.merge.folder, "10.json"), "w", encoding="utf-8") as f:
            json.dump({"format": "fu-merge/1", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prs": [{"pr": "o/a#10", "head": "sha10", "answer": "YES", "checks": checks, "waivers": []}]}, f)
        self.assertEqual(self.lines()[0][0], "roof")
        self.github.pulls["o/a"][0]["head"]["sha"] = "new"
        self.assertEqual(self.lines()[0][0], "walls")

    def test_the_receipt_of_a_merged_one(self):
        self.houses()
        files = [{"filename": f"<{n}>.py", "status": s, "additions": 2, "deletions": 1} for n, s in enumerate(("added", "renamed", "removed"))]
        answers = {"": {"title": "Fix <it>", "merged_at": "2026-12-20T22:46:59Z", "changed_files": 15, "head": {"sha": "a" * 40}, "user": {"login": "owner"}},
                   "files": files, "commits": [{"commit": {"message": "x\n\nCo-Authored-By: Claude Opus 5.6 (claude 2) <a@b>\nCo-authored-by: Some Person <p@q>\nCo-Authored-By: Muse (cli 0.1)"}}]}
        def read(path, stamp):
            return answers[path.partition("?")[0].removeprefix("repos/o/a/pulls/20").strip("/")]
        with mock.patch.object(self.yard.hub, "get", read):
            page = self.get("/receipt?id=o/a%2320")[1]
            for said in ("Claude, бот с моделью; Muse, бот с моделью", "Fix &lt;it&gt;", "новый &lt;0&gt;.py (+2, -1); изменён &lt;1&gt;.py (+2, -1); удалён", "и ещё 12",
                         "Claude Opus 5.6; неизвестно", "<strong>Интернет:</strong> неизвестно", "<strong>Стоило:</strong> неизвестно", "Влит 20 декабря 2026, версия aaaaaaaa."):
                self.assertIn(said, page)
            self.assertNotIn("Person", page)
            found = json.loads(self.get("/receipt?id=o/a%2320&format=json")[1])
            self.assertEqual((found["format"], found["told_by"], found["cost"], found["with"]), ("fu-receipt/1", "github", None, [{"who": "Muse", "kind": "agent", "model": None}]))
            answers["commits"] = []
            self.assertIn("Кто сделал, неизвестно", self.get("/receipt?id=o/a%2320")[1])
            self.assertEqual(self.get("/receipt?id=o/a%2320&format=json")[0], 404)
            answers[""]["user"] = {"login": "dependabot[bot]"}
            self.assertIn("dependabot, программа без модели", self.get("/receipt?id=o/a%2320")[1])
        self.assertEqual([self.get(p)[0] for p in ("/receipt", "/receipt?id=o/a%2310", "/receipt?id=o/a%2322", "/receipt?id=x/y%231")], [404] * 4)     # only what is merged
        self.github.down = OSError("down")
        self.assertEqual(self.get("/receipt?id=o/a%2320")[0], 503)

    def test_an_open_issue_whose_work_is_merged(self):
        self.github.pulls["o/a"], self.github.items = [], [item(1), closed_pull(20, "Refs #1")]
        self.houses()
        self.assertIn("Задача открыта, хотя все её PR уже влиты", self.get("/road")[1])

    def test_a_late_one_and_one_without_a_date(self):
        for due, said in (("2020-01-02T00:00:00Z", "Срок 2 января 2020, он прошёл."), (None, "Срока нет.")):
            self.github.stone["due_on"] = due
            self.houses()
            self.assertIn(said, self.get("/road")[1])

    def test_no_answer_keeps_the_road_but_a_private_repository_loses_it(self):
        self.houses()
        self.github.down = OSError("down")
        self.houses()
        self.assertEqual(self.get("/road")[0], 200)
        self.github.down, self.github.private = None, True
        self.houses()
        self.assertEqual(self.get("/road")[0], 404)

    def test_a_large_milestone_is_shown_in_parts_and_nothing_is_lost(self):
        self.github.items = [item(n, title="Ж" * 200) for n in range(100, 150)] + [{**closed_pull(n), "title": "Ж" * 200} for n in range(200, 300)]
        self.houses()
        for path, numbers in (("/road", range(100, 150)), ("/road?rest=1", range(200, 300))):
            seen = set()
            while path:
                page = self.get(path)[1]
                self.assertLess(len(page.encode()), 15_500, path)
                seen |= {n for n in numbers if f"/issues/{n}\"" in page}
                more = [x.partition('"')[0] for x in page.split('href="')[1:] if "from=" in x.partition('"')[0]]
                path = more and more[0].replace("&amp;", "&")
            self.assertEqual(seen, set(numbers))
        self.assertLess(len(self.get("/milestone")[1].encode()), 15_500)


class Way(Base):
    """The way to the merge: the answer of merge-ready, and when it is no longer worth anything."""

    def setUp(self):
        super().setUp()
        self.yard.hub.plan = {**PLAN, "merge": ["o/a"]}
        self.github.pulls["o/a"][0]["draft"] = False

    def say(self, answer="YES", head="sha10", states=("clean", "clean", "clean", "clean"), heads=(None,) * 4, carried=False, ago=0, waivers=(), minor=0):
        checks = [{"id": i, "state": s, "text": "33 <passed>", "head": h or head, "carried": carried} for i, s, h in zip(("ci", "astra", "dsh", "codex"), states, heads)]
        checks[2].update({"open": {"blocker": 0, "important": 0, "minor": minor}, "waived": sum(w["count"] for w in waivers)})
        self.write({"format": "fu-merge/1", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago)),
                    "prs": [{"pr": "o/a#10", "head": head, "answer": answer, "notes": [], "checks": checks, "waivers": list(waivers)}]})
        way = self.houses()["o/a#10"]["way"]
        return way["answer"], way["why"], [c["state"] for c in way["checks"]]

    def write(self, document):
        with open(os.path.join(self.yard.merge.folder, "10.json"), "w", encoding="utf-8") as f:
            f.write(document if isinstance(document, str) else json.dumps(document))

    def test_the_answer_is_shown(self):
        self.assertEqual(self.say(), ("YES", "said", ["clean"] * 4))
        page = self.get("/path")[1]
        self.assertIn("Можно сливать", page)
        self.assertIn("CI: чисто (33 &lt;passed&gt;)", page)
        self.assertIn("Можно сливать: 1, ещё в пути: 0, без ответа скрипта: 2.", self.get("/")[1])
        self.assertIn("o/a#10\tYES\tsaid\tclean\tclean\tclean\tclean\t-\t0\t0\tsha10", self.get("/merge")[1])

    def test_a_new_head_makes_everything_old(self):
        self.assertEqual(self.say(head="before"), ("WAITING", "moved", ["old"] * 4))
        self.assertNotIn("Можно сливать", self.get("/path")[1])

    def test_a_review_moves_to_a_new_head_only_when_the_script_says_so_and_ci_never(self):
        heads = (None, "before", None, None)
        self.assertEqual(self.say(heads=heads), ("WAITING", "unclear", ["clean", "old", "clean", "clean"]))
        self.assertEqual(self.say(heads=heads, carried=True), ("YES", "said", ["clean"] * 4))
        self.assertEqual(self.say(heads=("before", None, None, None), carried=True), ("WAITING", "unclear", ["old", "clean", "clean", "clean"]))

    def test_findings_and_what_the_owner_waived(self):
        self.assertEqual(self.say("NO", states=("clean", "clean", "open", "clean"), minor=2)[:2], ("NO", "said"))
        self.assertIn("dsh: есть замечания: мелких 2</li>", self.get("/path")[1])
        self.assertEqual(self.say(minor=1, waivers=[{"from": "dsh", "count": 1, "by": "andypost", "why": "goes to <1.38>"}])[0], "YES")
        page = self.get("/path")[1]
        self.assertIn("dsh: чисто: мелких 1, из них снято 1</li>", page)
        self.assertIn("dsh, 1: goes to &lt;1.38&gt; (andypost)", page)

    def test_a_yes_can_only_be_taken_away(self):
        self.github.checks = ["success", "failure"]
        self.assertEqual(self.say()[:2], ("WAITING", "github"))
        self.assertEqual(self.say("NO")[:2], ("NO", "said"))
        self.github.checks = ["success"]
        self.github.pulls["o/a"][0]["updated_at"] += "+"
        self.assertEqual(self.say(ago=4000)[:2], ("WAITING", "late"))
        self.assertEqual(self.say(states=("clean", "waiting", "clean", "clean"))[:2], ("WAITING", "unclear"))
        self.assertEqual(self.say(states=("clean", "clean", "clean", "open"))[:2], ("WAITING", "unclear"))

    def test_no_file_or_a_broken_one_is_never_a_yes(self):
        self.assertEqual(self.houses()["o/a#10"]["way"]["answer"], None)
        self.assertIn("Ответов merge-ready ещё нет", self.get("/path")[1])
        self.say()
        for text in ("", "{", "[]", '{"format": "fu-merge/2", "at": "2026-12-28T16:00:00Z", "prs": []}',
                     '{"format": "fu-merge/1", "at": "2026-12-28T16:00:00Z", "prs": [{"pr": "o/a#10", "head": "sha10", "answer": "OK", "checks": []}]}'):
            self.write(text)
            self.assertEqual(self.houses()["o/a#10"]["way"]["answer"], None, text)
            self.assertIn("не читаются: 1.", self.get("/path")[1])

    def test_drafts_without_an_answer_are_only_counted(self):
        self.houses()
        self.assertIn("Черновиков без ответа скрипта: 2.", self.get("/path")[1])

    def test_the_script_is_asked_about_pull_requests_with_a_verdict(self):
        tool = os.path.join(self.folder, "merge-ready")
        with open(tool, "w", encoding="utf-8") as f:
            f.write(f"""#!{sys.executable}
import json, os, sys, time
assert sys.argv[1:] == ["10", "--repo", "o/a", "--json", "--git", "clone"], sys.argv
if os.path.exists({os.path.join(self.folder, "down")!r}):
    sys.exit(3)
checks = [{{"id": i, "state": "clean", "text": "", "head": "sha10", "carried": False}} for i in ("ci", "astra", "dsh", "codex")]
print(json.dumps({{"format": "fu-merge/1", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prs": [{{"pr": "o/a#10", "head": "sha10", "answer": "YES", "checks": checks, "waivers": []}}]}}))
""")
        os.chmod(tool, 0o755)
        self.yard.merge.tool, self.yard.merge.clone = tool, "clone"
        stranger = {**OWNER, "author_association": "NONE", "body": "Review-gate: dsh x 0/0/0"}
        self.github.talk = {"o/a#10": [{**OWNER, "body": "Fine.\nReview-gate: astra x 0/0/0"}], "o/a#11": [stranger]}
        self.assertEqual({k: h["way"]["answer"] for k, h in self.houses().items() if h["way"]["answer"]}, {"o/a#10": "YES"})
        open(os.path.join(self.folder, "down"), "w").close()
        self.assertIsNone(self.houses()["o/a#10"]["way"]["answer"])         # no answer now, so the old YES is gone


class Names(Base):
    PAGES = ("/", "/map", "/now", "/road", "/nothing")

    def test_a_page_under_another_name_gets_nothing(self):
        self.houses()
        for name in ("evil.example", "evil.example:8241", "127.0.0.1.evil.example", "localhost.evil.example:8241", "127.0.0.1:8241@evil.example", ""):
            for path in self.PAGES:
                self.assertEqual(self.get(path, HTTP_HOST=name), (403, "only for this computer\n"), (name, path))

    def test_the_names_of_this_computer(self):
        self.houses()
        for name in ("127.0.0.1", "127.0.0.1:8241", "localhost", "localhost:8241"):
            self.assertEqual([self.get(path, HTTP_HOST=name)[0] != 403 for path in self.PAGES], [True] * len(self.PAGES), name)


class Hook(Base):
    def send(self, body, kind="issue_comment", key="d1", secret=None, **env):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        sign = "sha256=" + hmac.new((secret or self.yard.secret()).encode(), body, hashlib.sha256).hexdigest()
        return self.get("/hook", "POST", body, HTTP_X_GITHUB_EVENT=kind, HTTP_X_GITHUB_DELIVERY=key, HTTP_X_HUB_SIGNATURE_256=sign, **env)

    comment = {"action": "created", "repository": {"full_name": "o/a", "private": False}, "sender": {"login": "owner"}, "issue": {"number": 10, "title": "change 10"},
               "comment": {**OWNER, "id": 5, "body": "Posted-by: Claude Opus 5.6 (x)"}}

    def test_an_event_wakes_the_one_on_duty_once(self):
        self.assertEqual(self.send(self.comment), (202, "new\n"))
        self.assertTrue(self.yard.hub.wake.is_set())
        self.yard.hub.wake.clear()
        self.assertEqual(self.send(self.comment, key="d2"), (202, "nothing new\n"))
        self.assertFalse(self.yard.hub.wake.is_set())
        self.assertEqual([(n["item"], n["bot"], n["action"]) for n in self.yard.hub.news(9)], [("o/a#10", "Claude Opus 5.6", "created")])

    def test_a_webhook_comes_under_the_name_of_its_tunnel(self):
        self.assertEqual(self.send(self.comment, HTTP_HOST="x.example.org")[0], 202)
        self.assertEqual(self.send(self.comment, secret="other", HTTP_HOST="x.example.org")[0], 403)

    def test_what_is_refused(self):
        self.assertEqual(self.send(self.comment, secret="other")[0], 403)
        self.assertEqual(self.get("/hook", "POST", b"{}")[0], 403)
        self.assertEqual(self.get("/hook", "POST", b"{}", HTTP_X_HUB_SIGNATURE_256="sha256=\xff")[0], 403)
        self.assertEqual(self.send(b"")[0], 413)
        self.assertEqual(self.send(b"{", key="d")[0], 400)
        for change in ({"repository": {"full_name": "x/y"}}, {"repository": {"full_name": "o/a", "private": True}}, {"action": "locked"}):
            self.assertEqual(self.send({**self.comment, **change})[1], "nothing new\n")
        self.assertEqual(self.send({"zen": "x", "repository": {"full_name": "o/a"}}, kind="ping")[0], 202)
        self.assertEqual(self.yard.hub.news(9), [])
        self.yard.hook = False
        self.assertEqual(self.send(self.comment)[0], 404)

    def test_the_lasting_secret_is_not_given_to_gh(self):
        with mock.patch("subprocess.Popen") as run:
            run.return_value.poll.return_value = None
            self.yard.forward("o/a", 1)
        self.assertNotIn(self.yard.secret(), run.call_args[0][0])
        self.assertEqual([self.send(self.comment, secret=s)[0] for s in (self.yard.passing, self.yard.secret())], [202, 202])

    def test_the_secret_is_for_the_owner_only(self):
        self.yard.secret()
        self.assertEqual(os.stat(self.yard.secret_file).st_mode & 0o777, 0o600)

    def test_polling_brings_the_same_news_once(self):
        event = {"id": "77", "type": "IssueCommentEvent", "public": True, "actor": {"login": "owner"}, "created_at": "2026-12-27T00:00:00Z",
                 "payload": {k: self.comment[k] for k in ("action", "issue", "comment")}}
        with mock.patch.object(self.yard.hub, "get", lambda path: [event] if "o/a" in path else []):
            self.assertTrue(self.yard.hub.look())
            self.assertFalse(self.yard.hub.look())
        self.assertEqual(self.send(self.comment)[1], "nothing new\n")
        self.assertEqual(self.yard.hub.news(1)[0]["at"], 1798329600)

    def test_a_forward_through_gh(self):
        """A stand-in for gh posts one signed event and ends; then the yard asks by itself again."""
        self.yard.hook = False
        gh = os.path.join(self.folder, "gh")
        with open(gh, "w", encoding="utf-8") as f:
            f.write(f"""#!{sys.executable}
import hashlib, hmac, sys, time, urllib.request
args = dict(zip(sys.argv[3::2], sys.argv[4::2]))
assert sys.argv[1:3] == ["webhook", "forward"] and args["--repo"] == "o/a" and "issue_comment" in args["--events"]
body = {json.dumps(self.comment).encode()!r}
sign = "sha256=" + hmac.new(args["--secret"].encode(), body, hashlib.sha256).hexdigest()
urllib.request.build_opener(urllib.request.ProxyHandler({{}})).open(urllib.request.Request(args["--url"], body, {{"X-GitHub-Event": "issue_comment", "X-GitHub-Delivery": "d", "X-Hub-Signature-256": sign}}))
time.sleep(1)
""")
        os.chmod(gh, 0o755)
        with make_server("127.0.0.1", 0, self.yard, yard.Server, yard.Quiet) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            with mock.patch.dict(os.environ, {"PATH": self.folder + os.pathsep + os.environ["PATH"]}):
                self.yard.forward("o/a", server.server_port)
            self.assertTrue(self.yard.hub.wake.wait(20))
            self.assertTrue(self.yard.hooked())
            self.yard.forwards[0].wait(20)
            self.assertFalse(self.yard.hooked())
            self.assertFalse(os.path.exists(self.yard.secret_file))         # the lasting secret has no part in it
            self.assertEqual(self.send(self.comment, secret=self.yard.passing)[0], 403)
            self.assertIn("Claude Opus 5.6", OPEN(f"http://127.0.0.1:{server.server_port}/news").read().decode())
            server.shutdown()


class Ask(unittest.TestCase):
    """The answers of GitHub that mean something else than a page."""

    def test_unchanged_limit_and_error(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        with mock.patch.object(hub, "token", return_value="t"):
            h = hub.Hub(folder, PLAN)
        for code, headers, found in ((304, {}, None), (403, {"X-RateLimit-Remaining": "0"}, hub.Limit), (429, {}, hub.Limit), (404, {}, urllib.error.HTTPError)):
            why = urllib.error.HTTPError("u", code, "", headers, None)
            with mock.patch("urllib.request.urlopen", side_effect=why) as call:
                if found:
                    self.assertRaises(found, h.ask, "x", "e")
                else:
                    self.assertIsNone(h.ask("x", "e"))
                request = call.call_args[0][0]
                self.assertEqual((request.full_url, request.get_header("Authorization"), request.get_header("If-none-match")), ("https://api.github.com/x", "Bearer t", "e"))

    def test_seconds(self):
        self.assertEqual(hub.seconds("1970-01-01T00:01:00Z"), 60)
        self.assertAlmostEqual(hub.seconds(None), time.time(), delta=5)


if __name__ == "__main__":
    unittest.main()
