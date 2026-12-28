"""The gate of GitHub: issues and pull requests.  GitHub is only read."""

import json

import route as r
import rules

GUARD = ""                                              # the units of gate.json


def sources(gate):
    return {repo: (lambda repo=repo: read(gate, repo)) for repo in gate.plan["repos"]}


def read(gate, repo):
    github = gate.github
    if github.get(f"repos/{repo}")["private"]:
        return []
    things = github.pages(f"repos/{repo}/issues?state=open") + github.get(f"repos/{repo}/issues?state=closed&sort=updated&direction=desc&per_page=100")
    pulls = {p["number"]: p for p in github.pages(f"repos/{repo}/pulls?state=open")}
    gate.say(**{"out " + repo: json.dumps([f"{repo}#{t['number']}" for t in things if not r.trusted(t)])})
    outsiders = {id_ for row in gate.db.execute("SELECT value FROM state WHERE name GLOB 'out *'").fetchall() for id_ in json.loads(row["value"])}
    items = []
    for thing in things:
        pull = pulls.get(thing["number"])
        files = [f["filename"] for f in github.pages(f"repos/{repo}/pulls/{pull['number']}/files", pull["head"]["sha"])] if pull else []
        items.append(r.from_github(repo, thing, outsiders, gate.plan["repos"], pull, files))
    return items


def decide(item, at):
    return rules.short(item, at) if item["born"] == "own" else rules.full(item, at)
