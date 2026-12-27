"""FreeUnit as a gateway of a small cluster: reads the Gateway API, writes the configuration of FreeUnit.

A prototype.  It knows GatewayClass, Gateway with HTTP listeners on one port, and HTTPRoute.
What FreeUnit cannot do is refused in the status of the route, never skipped in silence.
"""
import http.client
import json
import os
import re
import socket
import threading
import time
from urllib.parse import quote

import kube

NAME = "freeunit.org/town-gateway"
PORT = int(os.environ.get("GATEWAY_PORT", "80"))        # the port of the Gateway, outside
INSIDE = os.environ.get("GATEWAY_LISTEN", "*:8000")     # where FreeUnit listens in the pod
BROKEN = "127.0.0.1:8500"                               # answers 500 for a backend that cannot be used
SOCKET = os.environ.get("CONTROL_SOCKET", "/run/unit/control.sock")
WATCHED = [kube.ROUTES + "/gatewayclasses", kube.ROUTES + "/gateways", kube.ROUTES + "/httproutes", "/api/v1/services"]


class Refused(Exception):
    """FreeUnit or this prototype cannot do what a route asks."""


# ---------- from the Gateway API to FreeUnit; no input and output here ----------

def meet(listener, route):
    """The host names that both sides allow: None for any, False for none."""
    if not listener or not route:
        return listener or route or None
    if listener == route:
        return route
    if listener.startswith("*.") and route.endswith(listener[1:]):
        return route
    if route.startswith("*.") and listener.endswith(route[1:]):
        return listener
    return False


def exact_header(value):
    # A plain pattern of FreeUnit ignores the case of a header value, a regular expression does not.
    return "~^" + re.escape(value) + "$"


def literal(text):
    return quote(text, safe="").replace("~", "%7E")


def matcher(match):
    """One match of a route: its order among the others, and the pattern of FreeUnit."""
    if set(match) - {"path", "headers", "queryParams", "method"}:
        raise Refused("unknown kind of match")
    path = match.get("path") or {}
    kind, value = path.get("type", "PathPrefix"), path.get("value", "/").replace("*", "%2A")
    headers, query, found = {}, {}, {}
    if kind == "Exact":
        found["uri"] = value
    elif kind == "PathPrefix":
        value = value.rstrip("/")
        if value:
            found["uri"] = [value, value + "/*"]
    else:
        raise Refused(f"path type {kind}")
    for items, into, name, text in ((match.get("headers", []), headers, str.lower, exact_header),
                                    (match.get("queryParams", []), query, literal, literal)):
        for item in items:
            if item.get("type", "Exact") != "Exact":
                raise Refused("a regular expression in a match")
            into.setdefault(name(item["name"]), text(item["value"]))
    if match.get("method"):
        found["method"] = match["method"]
    if headers:
        found["headers"] = headers
    if query:
        found["arguments"] = query
    return (kind != "Exact", -len(value), "method" not in found, -len(headers), -len(query)), found


def redirect(rule):
    """The address for a redirect, or None.  Every other filter is refused."""
    found = None
    for item in rule.get("filters", []):
        if item["type"] != "RequestRedirect":
            raise Refused(f"filter {item['type']}")
        to = item["requestRedirect"]
        if "path" in to:
            raise Refused("a new path in a redirect")
        scheme = to.get("scheme", "http")
        port = to.get("port") or (PORT if "scheme" not in to else None)
        port = "" if port in (None, {"http": 80, "https": 443}[scheme]) else f":{port}"
        found = {"return": to.get("statusCode", 302),
                 "location": f"{scheme}://{to.get('hostname', '$host')}{port}$request_uri"}
    return found


def backend(ref, space, services):
    """The address of a backend, or the reason why there is none."""
    if (ref.get("group", ""), ref.get("kind", "Service")) != ("", "Service"):
        return None, ("InvalidKind", "Only a Service can be a backend")
    if ref.get("namespace", space) != space:
        return None, ("RefNotPermitted", "A backend in another namespace is not supported")
    spec = services.get((space, ref["name"]), {})
    port = next((p for p in spec.get("ports", []) if p["port"] == ref.get("port")), None)
    address = spec.get("clusterIP")
    if port is None or address in (None, "", "None"):
        return None, ("BackendNotFound", f"No Service {ref['name']} with a cluster address and port {ref.get('port')}")
    if port.get("appProtocol", "http") not in ("http", "HTTP"):
        return None, ("UnsupportedProtocol", f"FreeUnit cannot proxy {port['appProtocol']}")
    return (f"[{address}]" if ":" in address else address) + f":{port['port']}", None


def rules(route, services):
    """The rules of a route as (order, match, action, upstream), and the first bad backend."""
    space, name = route["metadata"]["namespace"], route["metadata"]["name"]
    found, bad = [], None
    for number, rule in enumerate(route["spec"].get("rules", [])):
        more = set(rule) - {"name", "matches", "filters", "backendRefs"}
        if more:
            raise Refused(", ".join(sorted(more)))
        action, servers = redirect(rule), None
        if action is None:
            servers = {}
            for ref in rule.get("backendRefs", []):
                if ref.get("filters"):
                    raise Refused("a filter of one backend")
                address, problem = backend(ref, space, services)
                bad = bad or problem
                address = address or BROKEN
                servers[address] = servers.get(address, 0) + ref.get("weight", 1)
            if not any(servers.values()):
                servers = {BROKEN: 1}
            action = {"pass": f"upstreams/{space}.{name}.{number}"}
        for place, match in enumerate(rule.get("matches") or [{}]):
            order, pattern = matcher(match)
            age = (route["metadata"].get("creationTimestamp", ""), f"{space}/{name}", number, place)
            found.append((order + age, pattern, action, servers))
    return found, bad


def listeners(gateway):
    """The listeners of a Gateway: (listener, why it is refused or None)."""
    for item in gateway["spec"].get("listeners", []):
        why = None
        if item["protocol"] != "HTTP":
            why = ("UnsupportedProtocol", f"This prototype serves HTTP only, not {item['protocol']}")
        elif item["port"] != PORT:
            why = ("PortUnavailable", f"This gateway has port {PORT} only")
        elif allowed(item).get("from", "Same") not in ("Same", "All"):
            why = ("UnsupportedValue", "allowedRoutes by a selector is not supported")
        yield item, why


def allowed(listener):
    return (listener.get("allowedRoutes") or {}).get("namespaces") or {}


def attach(route, ref, gateway):
    """The listeners that take the route, with its host names there, or the reason why none does."""
    reason, taken = "NoMatchingParent", []
    for item, why in listeners(gateway):
        if why or ref.get("sectionName", item["name"]) != item["name"] or ref.get("port", item["port"]) != item["port"]:
            continue
        if allowed(item).get("from", "Same") == "Same" and route["metadata"]["namespace"] != gateway["metadata"]["namespace"]:
            reason = "NotAllowedByListeners"
            continue
        hosts = {meet(item.get("hostname"), h) for h in route["spec"].get("hostnames") or [None]} - {False}
        if hosts:
            taken.append((item["name"], hosts))
        else:
            reason = "NoMatchingListenerHostname"
    return taken, reason


def condition(kind, good, reason, message=""):
    return {"type": kind, "status": "True" if good else "False", "reason": reason, "message": message}


def translate(classes, gateways, routes, services, address=None):
    """The configuration of FreeUnit, and the wanted status of every object that is ours."""
    services = {(s["metadata"]["namespace"], s["metadata"]["name"]): s["spec"] for s in services}
    ours = {c["metadata"]["name"] for c in classes if c["spec"]["controllerName"] == NAME}
    gateways = {(g["metadata"]["namespace"], g["metadata"]["name"]): g for g in gateways
                if g["spec"]["gatewayClassName"] in ours}
    status = {("gatewayclasses", None, name): {"conditions": [condition("Accepted", True, "Accepted")]} for name in ours}
    steps, upstreams, count = [], {}, {}

    for route in routes:
        space, name = route["metadata"]["namespace"], route["metadata"]["name"]
        parents, ready, refused, bad = [], [], None, None
        for ref in route["spec"].get("parentRefs", []):
            at = (ref.get("namespace", space), ref["name"])
            if ref.get("kind", "Gateway") != "Gateway" or at not in gateways:
                continue                                # not ours, so its status is not ours either
            if not parents:
                try:
                    ready, bad = rules(route, services)
                except Refused as err:
                    refused = f"Not supported: {err}"
            taken, reason = attach(route, ref, gateways[at])
            if refused:
                accepted = condition("Accepted", False, "UnsupportedValue", refused)
            else:
                accepted = condition("Accepted", bool(taken), "Accepted" if taken else reason)
                for listener, hosts in taken:
                    count[at, listener] = count.get((at, listener), 0) + 1
                    for host in hosts:
                        for order, pattern, action, servers in ready:
                            near = (host is None, (host or "").startswith("*"), -len(host or ""))
                            steps.append((near + order, {**({"host": host} if host else {}), **pattern}, action))
                            if servers:
                                upstreams[action["pass"].split("/", 1)[1]] = {
                                    "servers": {a: {"weight": w} for a, w in servers.items()}}
            parents.append({"parentRef": ref, "controllerName": NAME, "conditions": [
                accepted, condition("ResolvedRefs", not bad, *(bad or ("ResolvedRefs",)))]})
        if parents:
            status["httproutes", space, name] = {"parents": parents}

    for (space, name), gateway in gateways.items():
        each, good = [], False
        for item, why in listeners(gateway):
            good = good or not why
            each.append({"name": item["name"], "attachedRoutes": count.get(((space, name), item["name"]), 0),
                         "supportedKinds": [{"group": "gateway.networking.k8s.io", "kind": "HTTPRoute"}],
                         "conditions": [condition("Accepted", not why, *(why or ("Accepted",))),
                                        condition("Programmed", not why, "Invalid" if why else "Programmed"),
                                        condition("ResolvedRefs", True, "ResolvedRefs")]})
        status["gateways", space, name] = {
            "addresses": [{"type": "IPAddress", "value": address}] if address else [], "listeners": each,
            "conditions": [condition("Accepted", good, "Accepted" if good else "ListenersNotValid"),
                           condition("Programmed", good, "Programmed" if good else "Invalid")]}

    chain, seen = [], set()
    for _, match, action in sorted(steps, key=lambda s: s[0]):
        key = json.dumps(match, sort_keys=True)
        if key not in seen:                             # two listeners can give one step twice
            seen.add(key)
            chain.append({"match": match, "action": action} if match else {"action": action})
    config = {"listeners": {INSIDE: {"pass": "routes/main"}, BROKEN: {"pass": "routes/broken"}},
              "routes": {"main": chain + [{"action": {"return": 404}}], "broken": [{"action": {"return": 500}}]},
              "upstreams": upstreams,
              # Without this FreeUnit answers 411 to a request body of unknown length.
              "settings": {"http": {"chunked_transform": True}}}
    return config, status


# ---------- FreeUnit and the cluster ----------

class Control(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(SOCKET)


def control(method, body=None):
    link = Control("localhost")
    try:
        link.request(method, "/config", body=body and json.dumps(body))
        answer = link.getresponse()
        data = json.load(answer)
        if answer.status != 200:
            raise OSError(f"FreeUnit refused the configuration: {data}")
        return data
    finally:
        link.close()


def dated(wanted, old, generation):
    """The conditions with their dates; a condition that did not change keeps its date."""
    before = {c["type"]: c for c in old or []}
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return [{**c, "observedGeneration": generation, "lastTransitionTime":
             before[c["type"]]["lastTransitionTime"] if before.get(c["type"], {}).get("status") == c["status"] else now}
            for c in wanted]


def fresh(kind, wanted, item):
    """The new status of an object.  The parts that other controllers wrote stay."""
    old, generation = item.get("status") or {}, item["metadata"]["generation"]
    if kind == "httproutes":
        mine = {json.dumps(p["parentRef"], sort_keys=True): p for p in old.get("parents", []) if p["controllerName"] == NAME}
        others = [p for p in old.get("parents", []) if p["controllerName"] != NAME]
        return {"parents": others + [{**p, "conditions": dated(
            p["conditions"], mine.get(json.dumps(p["parentRef"], sort_keys=True), {}).get("conditions"), generation)}
            for p in wanted["parents"]]}
    new = {**old, **wanted, "conditions": dated(wanted["conditions"], old.get("conditions"), generation)}
    if "listeners" in wanted:
        before = {i["name"]: i.get("conditions") for i in old.get("listeners", [])}
        new["listeners"] = [{**i, "conditions": dated(i["conditions"], before.get(i["name"]), generation)}
                            for i in wanted["listeners"]]
    return new


def report(status, lists):
    for kind, items in lists.items():
        for item in items:
            meta = item["metadata"]
            wanted = status.get((kind, meta.get("namespace"), meta["name"]))
            if wanted is None:
                # A route that left our gateway: take our lines away.
                if kind != "httproutes" or not any(p["controllerName"] == NAME for p in (item.get("status") or {}).get("parents", [])):
                    continue
                wanted = {"parents": []}
            new = fresh(kind, wanted, item)
            if new != item.get("status"):
                space = f"/namespaces/{meta['namespace']}" if meta.get("namespace") else ""
                # The version makes the server refuse this if somebody changed the object meanwhile.
                kube.call(f"{kube.ROUTES}{space}/{kind}/{meta['name']}/status", "PATCH",
                          {"metadata": {"resourceVersion": meta["resourceVersion"]}, "status": new}).close()


def watch(path, wake):
    """Wake the main loop when something in the list changes."""
    while True:
        try:
            version = kube.get(path + "?limit=1")["metadata"]["resourceVersion"]
            wake.set()
            with kube.call(f"{path}?watch=1&timeoutSeconds=300&resourceVersion={version}", timeout=330) as events:
                for line in events:
                    if json.loads(line)["type"] == "ERROR":
                        break
                    wake.set()
        except (OSError, ValueError, http.client.HTTPException) as err:
            print(f"watch {path}: {err}", flush=True)
            time.sleep(5)


def main():
    wake = threading.Event()
    for path in WATCHED:
        threading.Thread(target=watch, args=(path, wake), daemon=True).start()
    config, dirty = None, True
    while True:
        # Without news only the local socket is asked, in case FreeUnit started again and is empty.
        if wake.wait(5):
            time.sleep(0.2)                             # changes often come together
            wake.clear()
            dirty = True
        try:
            if dirty:
                classes, gateways, routes, services = (kube.get(p)["items"] for p in WATCHED)
                config, status = translate(classes, gateways, routes, services, os.environ.get("NODE_IP"))
            if config and control("GET") != config:
                control("PUT", config)
                print(f"configured: {len(config['routes']['main']) - 1} steps", flush=True)
            if dirty:
                report(status, {"gatewayclasses": classes, "gateways": gateways, "httproutes": routes})
            dirty = False
        except (OSError, ValueError, http.client.HTTPException) as err:
            print(f"try again: {err}", flush=True)


if __name__ == "__main__":
    main()
