# SPDX-License-Identifier: MPL-2.0
"""Check both sides of the Studio NetworkPolicy using only lab-owned pods."""

from __future__ import annotations

from local_cluster import Cluster

GATEWAY = "lab-gateway"
OTHER = "lab-other"
PRIMARY = "lab-primary"
SECONDARY = "lab-restore"

# One passive TCP listener, used as an unrelated in-cluster destination.
LISTENER = """
import socket
with socket.create_server(('0.0.0.0', 9191)) as server:
    while True:
        connection, _ = server.accept()
        connection.close()
"""

# Always resolve the specific service name first. Failure to resolve is a test
# failure, and does not count as a policy denial. The TLS client checks the lab CA.
CLIENT = """
import socket,ssl,sys
host,mode=sys.argv[1:]
port=443 if mode=='ready' else 9191
addr=socket.gethostbyname(host)
try:
    raw=socket.create_connection((addr,port),timeout=2.0)
except TimeoutError:
    print('timeout')
except ConnectionRefusedError:
    print('refused')
else:
    with raw:
        if mode=='ready':
            trust=ssl.create_default_context(cafile='/trust/ca.pem')
            with trust.wrap_socket(raw,server_hostname='localhost') as tls:
                tls.sendall(b'GET /health/ready HTTP/1.1\\r\\nHost: localhost\\r\\nConnection: close\\r\\n\\r\\n')
                response=tls.makefile('rb').read()
                if not response.startswith(b'HTTP/1.1 200 ') or b'"status":"ready"' not in response:
                    raise RuntimeError('Unexpected response from the lab service')
        print('connected')
"""


def peer(namespace: str, name: str, image: str, *, labelled: bool = False) -> dict:
    """An unprivileged peer that only has the public test CA mounted."""
    listener = name == "sink"
    role = {"studio-access": "gateway"} if labelled else {}
    container = {
        "name": name,
        "image": image,
        "imagePullPolicy": "Never",
        "command": [
            "python",
            "-I",
            "-c",
            LISTENER if listener else "import time; time.sleep(1200)",
        ],
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "volumeMounts": [{"name": "ca", "mountPath": "/trust", "readOnly": True}],
        "resources": {
            "requests": {"cpu": "10m", "memory": "32Mi"},
            "limits": {"cpu": "250m", "memory": "96Mi"},
        },
    }
    if listener:
        container["readinessProbe"] = {"tcpSocket": {"port": 9191}, "periodSeconds": 2}
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": role},
        "spec": {
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "restartPolicy": "Never",
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 10001,
                "runAsGroup": 10001,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [container],
            "volumes": [{"name": "ca", "configMap": {"name": "test-ca"}}],
        },
    }


def install_peers(c: Cluster, image: str) -> None:
    for ns in [GATEWAY, OTHER]:
        c.kubectl(
            "-n", ns, "create", "configmap", "test-ca", f"--from-file=ca.pem={c.lab.ca}"
        )
    for obj in [
        peer(GATEWAY, "edge", image, labelled=True),
        peer(GATEWAY, "unlabelled", image),
        peer(OTHER, "wrong-namespace", image, labelled=True),
        peer(OTHER, "sink", image),
    ]:
        c.kubectl("create", "-f", "-", data=obj)
    for ns in [GATEWAY, OTHER]:
        c.kubectl(
            "-n", ns, "wait", "--for=condition=Ready", "pods", "--all", "--timeout=75s"
        )


def connection(
    c: Cluster, ns: str, pod: str, dst: str, *, expected: bool, mode: str = "ready"
) -> str:
    result = c.kubectl(
        "-n", ns, "exec", pod, "--", "python", "-I", "-c", CLIENT, dst, mode
    )
    if result not in ({"connected"} if expected else {"timeout", "refused"}):
        raise RuntimeError(f"Unexpected result from {ns}/{pod} for {mode} policy test.")
    return result


def verify_policy(c: Cluster, workers: list[str]) -> dict:
    """Use a successful control before and after each set of refusals."""
    target = f"studio-web.{PRIMARY}.svc"
    if len(set(workers)) != 2 or len(workers) != 2:
        raise RuntimeError("Two distinct application pods must exercise the policy.")
    service_ip = c.json("-n", PRIMARY, "get", "service", "studio-web")["spec"][
        "clusterIP"
    ]
    for pod in workers:
        answer = c.kubectl(
            "-n",
            PRIMARY,
            "exec",
            pod,
            "--",
            "python",
            "-I",
            "-c",
            "import socket,sys; print(socket.gethostbyname(sys.argv[1]))",
            target,
        )
        if answer != service_ip:
            raise RuntimeError("Application pod service discovery failed.")
    sink = c.json("-n", OTHER, "get", "pod", "sink")["status"]["podIP"]
    ingress = {
        "gateway": connection(c, GATEWAY, "edge", target, expected=True),
        "missingLabel": connection(c, GATEWAY, "unlabelled", target, expected=False),
        "wrongNamespace": connection(
            c, OTHER, "wrong-namespace", target, expected=False
        ),
        "gatewayAgain": connection(c, GATEWAY, "edge", target, expected=True),
    }
    before = connection(c, GATEWAY, "edge", sink, expected=True, mode="sink")
    denials = [
        connection(c, PRIMARY, pod, sink, expected=False, mode="sink")
        for pod in workers
    ]
    after = connection(c, GATEWAY, "edge", sink, expected=True, mode="sink")
    return {
        "dnsLookups": len(workers),
        "ingress": ingress,
        "egress": {"controlBefore": before, "otherPod": denials, "controlAfter": after},
    }
