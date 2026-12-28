"""The two ways through a gate.  A gate may use them or bring its own.

`at` is what the gate offers for one item: route(), units(), seats(), trust, older, settings.
"""


def full(item, at):
    """For what strangers wrote, also when one of us retold it: every check, two units that do not see each other's answer.

    A pull request from here is shown alive only in a quarantine house, and only after the owner said yes."""
    pr = {"house": "quarantine"} if item["kind"] == "pr" else {}
    if item["source"] in at.settings.get("machines", {}):       # confirmed by GitHub: only the program itself has this login
        return at.route("unit", "machine", at.seats() or at.settings["machines"][item["source"]], **pr)
    if at.older and at.older[0][0] >= 0.8:
        return at.route("aside", "repeat", same=at.older[0][1])
    if not item["text"] and not item["files"] and len(item["title"].split()) < 4:
        return at.route("aside", "empty")
    asks = ["spam", "idea", "kind", "same", "who"]
    known = at.trust >= 1
    if known:                                                   # works of this source were accepted: one unit, no question about spam
        asks.remove("spam")
    said = at.units(asks, 1 if known else 2)
    if said is None:
        return at.route("owner", "silent", **pr)
    if not known and all(s["spam"] == "yes" for s in said):
        return at.route("aside", "spam")
    if not known and any(s["spam"] != "no" for s in said):
        return at.route("owner", "maybe_spam", **pr)
    if all(s["idea"] == "none" and s["kind"] != "question" for s in said):      # an honest question off the subject gets an answer
        return at.route("aside", "no_idea")
    same = {s["same"] for s in said} - {"none"}
    if len(same) == 1 and all(s["same"] != "none" for s in said):
        return at.route("owner", "repeat", same=same.pop(), **pr)      # only equal texts go aside without a person: two units together called a related issue a repeat
    if any(s["idea"] != "clear" for s in said):
        return at.route("owner", "vague", **pr)
    if same:
        return at.route("owner", "maybe_repeat", same=min(same), **pr)
    if item["kind"] == "pr":
        return at.route("unit", "review", at.seats() or dict.fromkeys(s["who"] for s in said), **pr)
    if all(s["kind"] == "question" for s in said):
        return at.route("owner", "question")
    if any(s["kind"] == "decision" for s in said):
        return at.route("hall", "decision", dict.fromkeys(s["who"] for s in said))
    return at.route("unit", "work", dict.fromkeys(s["who"] for s in said))


def short(item, at):
    """For what the owner and the units of the owner started.  Nobody asks whether it is spam or has sense.

    Keys were looked for before, and the review of the code stays: the files of a pull request say who does it."""
    if at.older and at.older[0][0] >= 0.8:
        return at.route("owner", "repeat", same=at.older[0][1])
    if item["kind"] == "pr":
        return at.route("unit", "review", at.seats())
    said = at.units(["kind", "who"], 1)
    if said is None:                                            # no unit, no harm: whoever is free may take it
        return at.route("unit", "work")
    if said[0]["kind"] == "work":
        return at.route("unit", "work", [said[0]["who"]])
    return at.route("hall" if said[0]["kind"] == "decision" else "owner", said[0]["kind"], [said[0]["who"]])
