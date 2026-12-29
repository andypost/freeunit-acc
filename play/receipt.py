"""A receipt under a finished work: who did it, what changed, whether the internet was used, what it cost.

One format for the page of a newcomer and for the yard, fu-receipt/1; docs/receipt.md has its fields.
What nobody knows is "unknown" or None and is said so: it is never shown as "no" or as 0.
"""

FORMAT = "fu-receipt/1"
KINDS = {"person": "человек", "agent": "бот с моделью", "script": "программа без модели", "wasm": "WebAssembly"}
HOW, INTERNET, TOLD = ("made", "changed", "removed"), ("no", "yes", "unknown"), ("town", "unit", "github")


def make(who, kind, what, at, changed=(), changed_left_out=0, internet="unknown", internet_to=(), model=None, cost=None,
         told_by="unit", version=None, back=None, url=None, others=()):
    """The receipt as a dict.  Without a word about the internet, the model or the cost they are unknown.

    who: the name of a unit, or None for the owner of the town.  changed: (thing, how, text) of each change.
    others: (who, kind, model) of each more unit that worked on it."""
    changed = [{"thing": thing, "how": how, "text": text} for thing, how, text in changed]
    others = [{"who": name, "kind": sort, "model": brain} for name, sort, brain in others]
    if any(k not in KINDS for k in (kind, *(o["kind"] for o in others))) or internet not in INTERNET or told_by not in TOLD or any(c["how"] not in HOW for c in changed):
        raise ValueError("not a receipt")
    if cost is not None and not cost >= 0 or changed_left_out < 0 or internet != "yes" and internet_to:
        raise ValueError("not a receipt")
    return {"format": FORMAT, "who": who, "kind": kind, "what": what, "at": int(at), "changed": changed, "changed_left_out": changed_left_out,
            "internet": internet, "internet_to": list(internet_to), "model": model, "cost": cost, "told_by": told_by, "version": version, "back": back,
            "url": url, "with": others}


def dollars(cost):
    return "меньше 0,0001 доллара" if cost < 0.0001 else f"{cost:.4f}".rstrip("0").rstrip(".").replace(".", ",") + " доллара"


def lines(r, names=None):
    """[(title, text)] in Russian, not escaped.  names: how to call a unit in a text for people, {"ada": "Ада"}."""
    units = [r, *r["with"]]
    who = "; ".join("вы" if u["who"] is None else f"{(names or {}).get(u['who'], u['who'])}, {KINDS[u['kind']]}" for u in units)
    found = [("Кто сделал", who), ("Что сделано", r["what"])]
    if r["changed"]:
        more = f"; и ещё {r['changed_left_out']}" if r["changed_left_out"] else ""
        found.append(("Что изменилось", "; ".join(c["text"] for c in r["changed"]) + more))
    if any(u["model"] != "" for u in units):
        models = ["неизвестно" if u["model"] is None else u["model"] or "без модели" for u in units]
        found.append(("Модель", "; ".join(dict.fromkeys(models))))
    found.append(("Интернет", {"no": "не понадобился", "unknown": "неизвестно"}.get(r["internet"]) or
                  "понадобился" + (": " + ", ".join(r["internet_to"]) if r["internet_to"] else "")))
    found.append(("Стоило", "неизвестно" if r["cost"] is None else dollars(r["cost"]) if r["cost"] else "ничего"))
    if r["told_by"] != "town":
        found.append(("Откуда известно", "со слов юнита, город этого не проверял" if r["told_by"] == "unit" else "с GitHub и из подписей в коммитах"))
    return found
