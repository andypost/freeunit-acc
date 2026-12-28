# FreeUnit on K3s, prototype

Two small things that run in a cluster, both on the stock FreeUnit image. The
code goes in through ConfigMaps, so there is no image to build.

- **Gateway.** FreeUnit takes the traffic of the cluster in place of Traefik.
  `gateway.py` watches the Gateway API and writes the configuration of FreeUnit
  through its control socket, while it serves.
- **Town.** `town.py` is an app on FreeUnit that draws the cluster: a namespace
  is a village, a workload is a house, a pod is a resident, a route is a road.
  It only reads. It has no right to read Secrets or ConfigMaps, and it does not
  show environment variables.
  Kubernetes does send it the environment written in a pod as plain text, so
  keep passwords in Secrets, not there.

The town of FreeUnit does not need K3s. This is for those who have a cluster.

## Run

K3s needs root and changes the network of the machine, so try it on a spare
one. Put `k3s.yaml` to `/etc/rancher/k3s/config.yaml` before you install K3s:
port 80 must be free, and Traefik takes it. K3s brings the Gateway API itself.

    kubectl apply -k k3s-town/
    curl -H 'Host: town.localhost' http://127.0.0.1/
    curl -H 'Host: town.localhost' 'http://127.0.0.1/map?in=town'

In a browser: http://town.localhost/ . Only this machine can reach the port,
see `hostIP` in `gateway.yaml`. The page has no password.
It shows the names of machines and pods, so do not open it to others.
`DESK_TOWN` in the environment is the name of the town in the map.

Another app gets an address with an `HTTPRoute` whose `parentRefs` is
`{name: town, namespace: town}`; `town.yaml` has an example. Remove everything
with `kubectl delete -k k3s-town/`.

## What it costs

Measured on 2026-12-27: K3s 1.37.4 in Docker, limited to two cores, on a cloud
machine, idle for a minute. Memory is without the file cache.

| | Memory | Processor, idle |
|---|---|---|
| FreeUnit with one Python app, no K3s | 6 MB | under 0.01 % of a core |
| K3s without extras, gateway and town | 632 MB | 7 % of a core |
| of it the gateway, FreeUnit and translator | 20 MB | 0.02 % |
| of it the town | 15 MB | 0.01 % |
| K3s as it comes, with Traefik, no town | 651 MB | 9 % of a core |
| of it Traefik | 21 MB | 0.06 % |

With 2 GB of memory and two cores a new cluster showed the page 23 seconds
after the start, with the images already on the disk. K3s asks for two cores
and 2 GB for a server. Its data took 1 GB of the disk.

So FreeUnit is not lighter than Traefik here. What it can save is a server in
front of an app: FreeUnit also runs PHP, Python and others itself.

## What of the Gateway API works

With FreeUnit 1.37.3. The rows with a "yes" were tried in the cluster; the
others come from its answers to single requests and from its documentation.

| Gateway API | FreeUnit | Here |
|---|---|---|
| host names, exact and prefix paths, headers, query, method | `match` | yes |
| the order of the rules by the standard | the order of the steps | yes, `gateway.py` sorts |
| weights of the backends | `upstreams` | yes |
| redirect to another scheme, host or port | `return`, `location` | yes |
| a backend that is missing answers 500 | a step with `return` | yes |
| change without a break | the control API | yes: 6 changes, 6,508 requests, no failure |
| change a path before the backend | `rewrite` | FreeUnit can, not written |
| HTTPS with several certificates | `tls`, `/certificates` | FreeUnit can, not written: needs the right to read Secrets |
| change response headers | `response_headers` | only partly: not for answers 4xx and 5xx, cannot add a second value |
| change request headers (a core part of the standard) | none | no |
| WebSocket to a backend | none through `proxy` | no |
| HTTPS or HTTP/2 to a backend, gRPC | none | no |
| time limits and retries of one route, copies of requests | none | no |

FreeUnit does not tell the backend the address of the client: `proxy` adds no
`X-Forwarded-For`. It refuses a request body over 8 MB, unless the setting
`max_body_size` is raised.

A route that asks for something from the "no" rows, or for something that is
not written yet, is refused as a whole. Its status says why:

    kubectl get httproute NAME -o jsonpath='{.status}'

Without request headers this cannot pass the conformance tests of the Gateway
API, and they were not run. The same translation fits `Ingress`, which has only
hosts and paths; it is not written.

Other limits of the prototype: one gateway pod, one port, plain HTTP, no
backends in other namespaces, no headless Services, no listener that selects
namespaces by label. All Gateways of the class share the one FreeUnit.

## Tests

    python3 -I -m unittest discover -s k3s-town/tests -v
