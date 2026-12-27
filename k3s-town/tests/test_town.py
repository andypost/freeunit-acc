"""Tests of the translation to FreeUnit and of the map, without a cluster."""
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import gateway  # noqa: E402
import town  # noqa: E402

CLASS = {"metadata": {"name": "freeunit", "generation": 1}, "spec": {"controllerName": gateway.NAME}}


def gate(name="town", cls="freeunit", **listener):
    return {"metadata": {"namespace": "town", "name": name, "generation": 1}, "spec": {"gatewayClassName": cls, "listeners": [
        {"name": "web", "protocol": "HTTP", "port": 80, "allowedRoutes": {"namespaces": {"from": "All"}}, **listener}]}}


def route(*rules, name="shop", hosts=("shop.example",), parent="town"):
    return {"metadata": {"namespace": "default", "name": name, "generation": 1, "creationTimestamp": "2026-12-27T00:00:00Z"},
            "spec": {"parentRefs": [{"name": parent, "namespace": "town"}], "hostnames": list(hosts), "rules": list(rules)}}


def service(name, address):
    return {"metadata": {"namespace": "default", "name": name}, "spec": {"clusterIP": address, "ports": [{"port": 80}]}}


SERVICES = [service("blue", "10.0.0.1"), service("green", "10.0.0.2"), service("bare", "None")]
BLUE = {"name": "blue", "port": 80}


def run(*routes, gateways=None):
    config, status = gateway.translate([CLASS], gateways or [gate()], list(routes), SERVICES)
    return config, status


def conditions(status, name="shop"):
    return {c["type"]: (c["status"], c["reason"]) for c in status["httproutes", "default", name]["parents"][0]["conditions"]}


class Translate(unittest.TestCase):
    def test_order(self):
        config, _ = run(route(
            {"matches": [{"path": {"type": "PathPrefix", "value": "/"}}], "backendRefs": [BLUE]},
            {"matches": [{"path": {"type": "PathPrefix", "value": "/a/"}}], "backendRefs": [BLUE]},
            {"matches": [{"path": {"type": "PathPrefix", "value": "/a"}, "headers": [{"name": "X-Try", "value": "a.b"}]}], "backendRefs": [BLUE]},
            {"matches": [{"path": {"type": "Exact", "value": "/a"}}], "backendRefs": [BLUE]}))
        self.assertEqual([s.get("match") for s in config["routes"]["main"]], [
            {"host": "shop.example", "uri": "/a"},
            {"host": "shop.example", "uri": ["/a", "/a/*"], "headers": {"x-try": "~^a\\.b$"}},
            {"host": "shop.example", "uri": ["/a", "/a/*"]},
            {"host": "shop.example"}, None])

    def test_near_host_comes_first(self):
        rule = {"backendRefs": [BLUE]}
        config, _ = run(route(rule, name="any", hosts=()), route(rule, name="wild", hosts=["*.example"]), route(rule))
        self.assertEqual([s.get("match") for s in config["routes"]["main"]], [{"host": "shop.example"}, {"host": "*.example"}, None, None])

    def test_patterns_are_literal(self):
        config, _ = run(route({"matches": [{"path": {"type": "Exact", "value": "/a*"}, "queryParams": [{"name": "q", "value": "!~*"}]}], "backendRefs": [BLUE]}))
        self.assertEqual(config["routes"]["main"][0]["match"], {"host": "shop.example", "uri": "/a%2A", "arguments": {"q": "%21%7E%2A"}})

    def test_weights_and_bad_backends(self):
        config, status = run(route({"backendRefs": [{**BLUE, "weight": 9}, {"name": "green", "port": 80}, {"name": "nobody", "port": 80, "weight": 2}, {"name": "bare", "port": 80}]}))
        self.assertEqual(config["upstreams"]["default.shop.0"]["servers"],
                         {"10.0.0.1:80": {"weight": 9}, "10.0.0.2:80": {"weight": 1}, gateway.BROKEN: {"weight": 3}})
        self.assertEqual(conditions(status), {"Accepted": ("True", "Accepted"), "ResolvedRefs": ("False", "BackendNotFound")})
        config, status = run(route({"backendRefs": [{**BLUE, "namespace": "other"}]}))
        self.assertEqual(list(config["upstreams"]["default.shop.0"]["servers"]), [gateway.BROKEN])
        self.assertEqual(conditions(status)["ResolvedRefs"], ("False", "RefNotPermitted"))

    def test_redirect(self):
        def to(**more):
            config, _ = run(route({"filters": [{"type": "RequestRedirect", "requestRedirect": more}]}))
            return config["routes"]["main"][0]["action"]
        self.assertEqual(to(), {"return": 302, "location": "http://$host$request_uri"})
        self.assertEqual(to(scheme="https", hostname="b.example", statusCode=301), {"return": 301, "location": "https://b.example$request_uri"})
        self.assertEqual(to(scheme="https", port=8443)["location"], "https://$host:8443$request_uri")

    def test_refused_in_the_open(self):
        for rule in ({"filters": [{"type": "RequestHeaderModifier", "requestHeaderModifier": {}}], "backendRefs": [BLUE]},
                     {"timeouts": {"request": "1s"}, "backendRefs": [BLUE]},
                     {"matches": [{"path": {"type": "RegularExpression", "value": "/.*"}}], "backendRefs": [BLUE]}):
            config, status = run(route(rule))
            self.assertEqual(config["routes"]["main"], [{"action": {"return": 404}}])
            self.assertEqual(conditions(status)["Accepted"], ("False", "UnsupportedValue"))

    def test_who_may_attach(self):
        rule = {"backendRefs": [BLUE]}
        for listener, reason in (({"allowedRoutes": {}}, "NotAllowedByListeners"), ({"hostname": "other.example"}, "NoMatchingListenerHostname"),
                                 ({"protocol": "HTTPS"}, "NoMatchingParent"), ({"port": 81}, "NoMatchingParent")):
            config, status = run(route(rule), gateways=[gate(**listener)])
            self.assertEqual(conditions(status)["Accepted"], ("False", reason))
            self.assertEqual(len(config["routes"]["main"]), 1)
        _, status = run(route(rule), gateways=[gate(cls="traefik")])
        self.assertEqual(list(status), [("gatewayclasses", None, "freeunit")])      # not ours

    def test_host_names_meet(self):
        for a, b, both in ((None, None, None), (None, "a.b", "a.b"), ("*.b", "a.b", "a.b"), ("a.b", "*.b", "a.b"), ("*.b", "b", False), ("a.b", "c.b", False)):
            self.assertEqual(gateway.meet(a, b), both)

    def test_status_settles_and_keeps_the_others(self):
        item, other = route({"backendRefs": [BLUE]}), {"controllerName": "other", "parentRef": {"name": "x"}, "conditions": []}
        _, status = run(item)
        wanted = status["httproutes", "default", "shop"]
        item["status"] = {"parents": [other]}
        item["status"] = first = gateway.fresh("httproutes", wanted, item)
        self.assertEqual(first["parents"][0], other)
        for c in first["parents"][1]["conditions"]:
            c["lastTransitionTime"] = "2026-01-01T00:00:00Z"
        self.assertEqual(gateway.fresh("httproutes", wanted, item), first)


def pod(name, app, state=None, phase="Running", up=False, space="shop"):
    return {"metadata": {"namespace": space, "name": name, "labels": {"app": app}},
            "spec": {"nodeName": "n1", "containers": [{"env": [{"name": "PASSWORD", "value": "hidden"}]}]},
            "status": {"phase": phase, "conditions": [{"type": "Ready", "status": "True" if up else "False"}],
                       "containerStatuses": [{"state": state or {}, "ready": up}]}}


def deployment(name, want, have):
    return {"metadata": {"namespace": "shop", "name": name}, "status": {"readyReplicas": have},
            "spec": {"replicas": want, "selector": {"matchLabels": {"app": name}}, "template": {"metadata": {"labels": {"app": name}}}}}


def raw(**more):
    accepted = {"parents": [{"conditions": [{"type": "Accepted", "status": "True"}]}]}
    return {**{k: [] for k in town.READ},
            "nodes": [{"metadata": {"name": "n1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}],
            "namespaces": [{"metadata": {"name": n}, "status": {"phase": "Active"}} for n in ("shop", "empty")],
            "deployments": [deployment("web", 1, 1), deployment("db", 1, 0), deployment("new", 1, 0), deployment("rest", 0, 0)],
            "pods": [pod("web-1", "web", up=True), pod("db-1", "db", {"waiting": {"reason": "CrashLoopBackOff"}}),
                     pod("new-1", "new", {"waiting": {"reason": "ContainerCreating"}}, "Pending"), pod("job-1", "job", phase="Succeeded"), pod("alone", "alone", up=True)],
            "services": [{"metadata": {"namespace": "shop", "name": "front"}, "spec": {"selector": {"app": "web"}}}],
            "httproutes": [{**route({"backendRefs": [{"name": "front"}]}), "status": accepted}], **more}


class Map(unittest.TestCase):
    def setUp(self):
        data = raw()
        data["httproutes"][0]["metadata"]["namespace"] = "shop"
        self.town = town.draw(data)

    def test_states(self):
        houses = {h["name"]: (h["state"], h["why"]) for h in town.as_map(self.town, "shop")["houses"]}
        self.assertEqual(houses, {"web": ("works", None), "db": ("trouble", "CrashLoopBackOff"), "new": ("starts", None),
                                  "rest": ("off", None), "alone": ("works", None)})
        self.assertEqual({v["name"]: (v["state"], v["houses"]) for v in town.as_map(self.town)["villages"]}, {"shop": ("trouble", 5), "empty": ("off", 0)})

    def test_common_words(self):
        found = town.as_map(self.town)
        self.assertEqual((found["format"], found["town"], found["source"], type(found["at"])), ("fu-map/1", "freeunit", "kubernetes", int))

    def test_roads(self):
        found = town.as_map(self.town, "shop")
        self.assertEqual(found["roads"], [{"from": "shop/httproute/shop", "to": "shop/deployment/web", "service": "front", "host": "shop.example"}])
        self.assertEqual(next(h["url"] for h in found["houses"] if h["name"] == "web"), "http://shop.example/")

    def test_nothing_private(self):
        text = json.dumps(town.as_map(self.town, "shop")) + town.village_page(self.town, "shop")
        self.assertNotIn("hidden", text)

    def test_big_town_fits(self):
        many = [pod(f"web-{i}", "web", up=True) for i in range(500)]
        big = town.draw(raw(pods=many, deployments=[deployment(f"web{i}", 1, 0) for i in range(300)],
                            namespaces=[{"metadata": {"name": n}, "status": {"phase": "Active"}} for n in ["shop"] + [f"v{i}" for i in range(400)]]))
        for only in (None, "shop"):
            found = town.as_map(big, only)
            self.assertLess(len(json.dumps(found)), 16000)
            self.assertGreater(found["left_out"], 0)
        self.assertLess(len(town.village_page(big, "shop").encode()), 16000)
        self.assertLess(len(town.home_page(big).encode()), 16000)

    def test_answers(self):
        town.cache.update(town=self.town, at=float("inf"))

        def ask(path, query="", method="GET"):
            got = []
            town.application({"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query}, lambda s, h: got.append(s[:3]))
            return got[0]
        self.assertEqual([ask("/"), ask("/map", "in=shop"), ask("/", "in=none"), ask("/x"), ask("/", method="POST")], ["200", "200", "404", "404", "405"])


if __name__ == "__main__":
    unittest.main()
