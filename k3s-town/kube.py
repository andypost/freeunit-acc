"""The Kubernetes API from inside a pod, with the standard library only."""
import json
import os
import ssl
import urllib.request

ACCOUNT = "/var/run/secrets/kubernetes.io/serviceaccount"
ROUTES = "/apis/gateway.networking.k8s.io/v1"


def call(path, method="GET", body=None, timeout=10):
    """Return the open answer.  Errors come as urllib.error.HTTPError or OSError."""
    host = os.environ["KUBERNETES_SERVICE_HOST"]
    host = f"[{host}]" if ":" in host else host
    with open(f"{ACCOUNT}/token") as f:             # the kubelet renews this file
        headers = {"Authorization": "Bearer " + f.read().strip()}
    if body is not None:
        headers["Content-Type"] = "application/merge-patch+json"
        body = json.dumps(body).encode()
    request = urllib.request.Request(f"https://{host}:{os.environ['KUBERNETES_SERVICE_PORT']}{path}",
                                     data=body, method=method, headers=headers)
    trust = ssl.create_default_context(cafile=f"{ACCOUNT}/ca.crt")
    return urllib.request.urlopen(request, timeout=timeout, context=trust)


def get(path):
    with call(path) as answer:
        return json.load(answer)
