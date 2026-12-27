"""A cluster as a town.  A namespace is a village, a workload is a house, a pod is a resident.

FreeUnit runs this app in the cluster, and the app only reads.
GET /               the villages, for people and screen readers;  /?in=NAME one village
GET /map.json       the same for bots, format fu-map/1;           /map.json?in=NAME
Secrets, configuration and environment variables are not read or shown.
"""
import html
import json
import time
import urllib.error
from urllib.parse import parse_qs, quote

import kube

ROOM = 15_000                                       # bytes of one answer; some networks cut at 16 KB
WORDS = {"works": "works", "starts": "starting", "trouble": "in trouble", "off": "switched off"}
WORKLOADS = {"deployments": "deployment", "statefulsets": "statefulset", "daemonsets": "daemonset"}
WAITS = {"ContainerCreating", "PodInitializing", None}
READ = {"nodes": "/api/v1/nodes", "namespaces": "/api/v1/namespaces", "pods": "/api/v1/pods", "services": "/api/v1/services",
        **{k: f"/apis/apps/v1/{k}" for k in WORKLOADS},
        "ingresses": "/apis/networking.k8s.io/v1/ingresses", "httproutes": kube.ROUTES + "/httproutes"}
cache = {"at": 0, "town": None}


def ready(item):
    return any(c["type"] == "Ready" and c["status"] == "True" for c in item.get("status", {}).get("conditions", []))


def pod_state(pod):
    """One of the five states, the word of Kubernetes, and the reason of a trouble."""
    status = pod.get("status", {})
    phase = status.get("phase", "Unknown")
    if pod["metadata"].get("deletionTimestamp"):
        return "off", "Terminating", None
    if phase == "Succeeded":
        return "off", phase, None
    if phase == "Running" and ready(pod):
        return "works", phase, None
    for box in status.get("initContainerStatuses", []) + status.get("containerStatuses", []):
        state = box.get("state", {})
        why = state.get("waiting", {}).get("reason")
        if state.get("terminated", {}).get("exitCode"):
            return "trouble", phase, f"stopped with code {state['terminated']['exitCode']}"
        if why not in WAITS:
            return "trouble", phase, why
        if box.get("restartCount", 0) > 2 and not box.get("ready"):
            return "trouble", phase, f"restarted {box['restartCount']} times"
    for c in status.get("conditions", []):
        if c["type"] == "PodScheduled" and c["status"] == "False":
            return "trouble", phase, c.get("reason")
    if phase in ("Failed", "Unknown"):
        return "trouble", phase, status.get("reason")
    return "starts", phase, None


def lives_in(pod, house):
    labels = pod["metadata"].get("labels", {})
    return bool(house) and all(labels.get(k) == v for k, v in house.items())


def draw(raw):
    """The whole town from the lists of the API."""
    nodes = [{"id": f"node/{n['metadata']['name']}", "kind": "node", "name": n["metadata"]["name"],
              "state": "works" if ready(n) else "trouble", "native": "Ready" if ready(n) else "NotReady"} for n in raw["nodes"]]
    town = {n["metadata"]["name"]: {"native": n["status"]["phase"], "houses": [], "residents": [], "roads": []} for n in raw["namespaces"]}
    for pod in raw["pods"]:
        space, name = pod["metadata"]["namespace"], pod["metadata"]["name"]
        state, native, why = pod_state(pod)
        if space in town:
            town[space]["residents"].append({"id": f"{space}/pod/{name}", "in": None, "kind": "pod", "name": name, "state": state, "native": native,
                                             "url": None, "why": why, "node": pod["spec"].get("nodeName"), "labels": pod})
    for kind in WORKLOADS:
        for item in raw[kind]:
            space, name, status = item["metadata"]["namespace"], item["metadata"]["name"], item.get("status", {})
            if space not in town:
                continue
            daemon = kind == "daemonsets"
            want = status.get("desiredNumberScheduled", 0) if daemon else item["spec"].get("replicas", 1)
            have = status.get("numberReady" if daemon else "readyReplicas", 0)
            id_ = f"{space}/{WORKLOADS[kind]}/{name}"
            people = [r for r in town[space]["residents"] if r["in"] is None and lives_in(r["labels"], item["spec"]["selector"].get("matchLabels"))]
            for r in people:
                r["in"] = id_
            why = next((r["why"] for r in people if r["state"] == "trouble"), None)
            state = "off" if not want else "works" if have >= want else "trouble" if why else "starts"
            town[space]["houses"].append({"id": id_, "in": space, "kind": WORKLOADS[kind], "name": name, "state": state, "native": f"{have}/{want} ready",
                                          "url": None, "why": why if state == "trouble" else None,
                                          "labels": item["spec"]["template"]["metadata"].get("labels", {})})
    for space, village in town.items():
        # A pod without a workload stands as a house of its own; finished jobs are not shown.
        for r in village["residents"]:
            if r["in"] is None and r["state"] != "off":
                r["in"] = r["id"].replace("/pod/", "/single/")
                village["houses"].append({**{k: r[k] for k in ("name", "state", "native", "url", "why")}, "id": r["in"], "in": space,
                                          "kind": "pod", "labels": r["labels"]["metadata"].get("labels", {})})
        village["residents"] = [r for r in village["residents"] if r["in"]]
        behind = {s["metadata"]["name"]: s["spec"].get("selector") for s in raw["services"] if s["metadata"]["namespace"] == space}
        for road, host, service in roads(raw, space):
            for house in village["houses"]:
                if behind.get(service) and all(house["labels"].get(k) == v for k, v in behind[service].items()):
                    village["roads"].append({"from": road, "to": house["id"], "service": service, "host": host})
                    if host and "*" not in host:
                        house["url"] = house["url"] or f"http://{host}/"
        for item in village["houses"] + village["residents"]:
            del item["labels"]
        village["houses"].sort(key=lambda h: h["id"])
        states = [h["state"] for h in village["houses"]]
        village["state"] = next((s for s in ("trouble", "starts", "works") if s in states), "off")
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "nodes": nodes, "villages": town}


def roads(raw, space):
    """The ways from outside: (id, host, service)."""
    for item in raw["httproutes"]:
        if item["metadata"]["namespace"] == space and any(
                c["type"] == "Accepted" and c["status"] == "True"
                for p in item.get("status", {}).get("parents", []) for c in p["conditions"]):
            for host in item["spec"].get("hostnames") or [None]:
                for name in {b["name"] for r in item["spec"].get("rules", []) for b in r.get("backendRefs", [])
                             if b.get("kind", "Service") == "Service" and b.get("namespace", space) == space}:
                    yield f"{space}/httproute/{item['metadata']['name']}", host, name
    for item in raw["ingresses"]:
        if item["metadata"]["namespace"] == space:
            for rule in item["spec"].get("rules", []):
                for name in {p["backend"]["service"]["name"] for p in rule.get("http", {}).get("paths", []) if "service" in p["backend"]}:
                    yield f"{space}/ingress/{item['metadata']['name']}", rule.get("host"), name


def look():
    """The town, read again after a few seconds."""
    if cache["town"] is None or time.monotonic() - cache["at"] > 5:
        raw = {}
        for name, path in READ.items():
            try:
                raw[name] = kube.get(path)["items"]
            except urllib.error.HTTPError as err:
                if err.code != 404 or name != "httproutes":     # a cluster may have no Gateway API
                    raise
                raw[name] = []
        cache.update(town=draw(raw), at=time.monotonic())
    return cache["town"]


def fit(items, size, room):
    """As many items as the room allows, and the number of the others."""
    for n, item in enumerate(items):
        room -= size(item)
        if room < 0:
            return items[:n], len(items) - n
    return items, 0


def as_map(town, only=None):
    """The words of the engine of the town, the same form as in the yard."""
    found = {"format": "fu-map/1", "source": "kubernetes", "at": town["at"], "left_out": 0}

    def village(name):
        v = town["villages"][name]
        return {"id": name, "kind": "namespace", "name": name, "state": v["state"], "native": v["native"], "url": None}

    if only is None:
        parts = {"nodes": town["nodes"], "villages": [{**village(n), "houses": len(v["houses"])} for n, v in town["villages"].items()]}
    elif only in town["villages"]:
        found["villages"] = [village(only)]
        parts = {k: town["villages"][only][k] for k in ("houses", "residents", "roads")}
    else:
        return None
    for name, items in parts.items():
        room = ROOM - 100 - len(json.dumps(found))
        found[name], left = fit(items, lambda i: len(json.dumps(i)) + 2, room)
        found["left_out"] += left
    return found


e = html.escape


def page(title, body):
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            f'<title>{e(title)}</title><meta name="viewport" content="width=device-width">'
            '<style>body{font:1.1em sans-serif;max-width:40em;margin:1em auto;padding:0 1em}li{margin:.4em 0}</style>'
            f'<h1>{e(title)}</h1>{body}</html>')


def words(item):
    why = f", {item['why']}" if item.get("why") else ""
    return e(f"{WORDS[item['state']]} ({item['native']}{why})")


def listing(rows):
    rows, left = fit(rows, lambda r: len(r.encode()), ROOM - 1500)
    return f"<ul>{''.join(rows)}</ul>" + (f"<p>{left} more do not fit here.</p>" if left else "")


def home_page(town):
    rows = [f'<li><a href="/?in={quote(n)}">{e(n)}</a>: {WORDS[v["state"]] if v["houses"] else "empty"}, houses: {len(v["houses"])}</li>'
            for n, v in town["villages"].items()]
    land = ", ".join(f"{e(n['name'])} {WORDS[n['state']]}" for n in town["nodes"][:20])
    return page("Town of the cluster", f"<p>Machines: {land}.</p><h2>Villages</h2>{listing(rows)}"
                '<p><a href="/">Refresh</a>. <a href="/map.json">Same data as JSON</a></p>')


def village_page(town, name):
    v = town["villages"][name]
    rows = []
    for h in v["houses"]:
        title = f'<a href="{e(h["url"])}">{e(h["name"])}</a>' if h["url"] else e(h["name"])
        people = [f"{e(r['name'])} {words(r)}" for r in v["residents"] if r["in"] == h["id"]]
        more = f", and {len(people) - 5} more" if len(people) > 5 else ""
        rows.append(f'<li>{title}, {e(h["kind"])}: {words(h)}.' + (f'<br>Residents: {"; ".join(people[:5])}{more}.' if people else "") + "</li>")
    return page(f"Village {name}", '<p><a href="/">All villages</a></p><h2>Houses</h2>' + (listing(rows) if rows else "<p>No houses here.</p>") +
                f'<p><a href="/?in={quote(name)}">Refresh</a>. <a href="/map.json?in={quote(name)}">Same data as JSON</a></p>')


def application(environ, start_response):
    def reply(status, text, kind="text/plain"):
        raw = text.encode()
        start_response(status, [("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(raw))),
                                ("X-Frame-Options", "DENY"), ("Cache-Control", "no-store")])
        return [raw]

    path = environ["PATH_INFO"]
    only = parse_qs(environ.get("QUERY_STRING", "")).get("in", [None])[0]
    if environ["REQUEST_METHOD"] not in ("GET", "HEAD"):
        return reply("405 Method Not Allowed", "This town can only be looked at\n")
    if path not in ("/", "/map.json"):
        return reply("404 Not Found", "Not found\n")
    try:
        town = look()
    except (OSError, ValueError) as err:
        print(f"the cluster did not answer: {err}", flush=True)
        return reply("503 Service Unavailable", "No data: the cluster did not answer\n")
    if only is not None and only not in town["villages"]:
        return reply("404 Not Found", "No such village\n")
    if path == "/map.json":
        return reply("200 OK", json.dumps(as_map(town, only)) + "\n", "application/json")
    return reply("200 OK", village_page(town, only) if only else home_page(town), "text/html")
