# SPDX-License-Identifier: MPL-2.0
"""Create and remove an isolated kind cluster, with no external kubeconfig."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import selectors
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from lab import LOOPBACK, Lab, docker, require_local

NODE = "kindest/node@sha256:452d707d4862f52530247495d180205e029056831160e22870e37e3f6c1ac31f"
NODES = ["control-plane", "worker", "worker2"]


def local_environment(lab: Lab, config: Path) -> dict:
    """Point both commands at a new temporary config and the lab's own bridge."""
    if (
        config.exists()
        or config.is_symlink()
        or config.parent != lab.root
        or not re.fullmatch(r"studio-qa-[a-f0-9]{12}", lab.id)
    ):
        raise ValueError("Expected a fresh lab-owned kubeconfig.")
    return {
        **{k: v for k, v in os.environ.items() if not k.startswith(("KIND_", "KUBE"))},
        "KUBECONFIG": str(config),
        "KIND_EXPERIMENTAL_PROVIDER": "docker",
        "KIND_EXPERIMENTAL_DOCKER_NETWORK": lab.id,
    }


def check_endpoint(config: dict, cluster: str) -> None:
    name = "kind-" + cluster
    entries = config["clusters"]
    if (
        len(entries) != 1
        or entries[0]["name"] != name
        or config.get("current-context") != name
    ):
        raise RuntimeError("Not the expected exercise cluster.")
    server = urlsplit(entries[0]["cluster"]["server"])
    if server.scheme != "https" or server.hostname != LOOPBACK or not server.port:
        raise RuntimeError("The test Kubernetes API must be on loopback.")


class Cluster:
    """All test traffic and kubectl operations are bound to this local cluster."""

    def __init__(self, lab: Lab):
        self.lab = lab
        self.config = lab.root / "kubeconfig"
        self.env = local_environment(lab, self.config)
        self.client = [
            "kubectl",
            "--kubeconfig",
            str(self.config),
            "--context",
            "kind-" + lab.id,
        ]
        self.nodes = [f"{lab.id}-{role}" for role in NODES]
        self.active = False

    def _run(self, *args: str, data: dict | None = None, timeout: int = 180) -> str:
        # Keep command output, credentials and manifest data out of errors and reports.
        result = subprocess.run(
            args,
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
            input=json.dumps(data) if data is not None else None,
            timeout=timeout,
        )
        if result.returncode:
            raise RuntimeError(
                f"{args[0]} failed with status {result.returncode} during local rehearsal."
            )
        return result.stdout.strip()

    def kubectl(self, *args: str, data: dict | None = None) -> str:
        if not self.active:
            raise RuntimeError("No verified lab cluster is open.")
        return self._run(*self.client, *args, data=data)

    def json(self, *args: str) -> dict:
        return json.loads(self.kubectl(*args, "-o", "json"))

    @contextmanager
    def open(self) -> Iterator[None]:
        require_local()
        if self.lab.id in self._run("kind", "get", "clusters").splitlines():
            raise RuntimeError("The test cluster name is already in use.")
        if (
            docker("image", "inspect", NODE, "--format", "{{.Id}}")
            != NODE.split("@")[1]
        ):
            raise RuntimeError("Install the pinned kind node image.")
        spec = {
            "apiVersion": "kind.x-k8s.io/v1alpha4",
            "kind": "Cluster",
            "networking": {"apiServerAddress": LOOPBACK},
            "nodes": [
                {"role": "control-plane"},
                {"role": "worker"},
                {"role": "worker"},
            ],
        }
        try:
            self._run(
                "kind",
                "create",
                "cluster",
                "--name",
                self.lab.id,
                "--image",
                NODE,
                "--kubeconfig",
                str(self.config),
                "--config",
                "-",
                "--wait",
                "120s",
                data=spec,
                timeout=300,
            )
            check_endpoint(
                json.loads(self._run(*self.client, "config", "view", "-o", "json")),
                self.lab.id,
            )
            self.active = True
            actual = sorted(
                i["metadata"]["name"] for i in self.json("get", "nodes")["items"]
            )
            if actual != self.nodes:
                raise RuntimeError("Unexpected cluster nodes.")
            self.kubectl(
                "wait", "node", "--all", "--for=condition=Ready", "--timeout=120s"
            )
            yield
        finally:
            self.active = False
            self._run(
                "kind",
                "delete",
                "cluster",
                "--name",
                self.lab.id,
                "--kubeconfig",
                str(self.config),
            )

    def identity_address(self) -> str:
        networks = json.loads(
            docker("inspect", "-f", "{{json .NetworkSettings.Networks}}", self.lab.idp)
        )
        address = ipaddress.ip_address(networks[self.lab.id]["IPAddress"])
        if not address.is_private or address.is_loopback or address.version != 4:
            raise ValueError("A private Docker bridge is required.")
        return str(address)

    def install_image(self, image_id: str) -> str:
        if not self.active or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
            raise ValueError("Use the local image digest in a verified lab.")
        name = f"{self.lab.id}:test-{image_id[7:19]}"
        if docker("image", "ls", "--quiet", name):
            raise RuntimeError("The temporary image alias is already in use.")
        docker("image", "tag", image_id, name)
        try:
            self._run(
                "kind", "load", "docker-image", name, "--name", self.lab.id, timeout=240
            )
            source = "docker.io/library/" + name
            target = f"docker.io/library/{self.lab.id}@{image_id}"
            for node in self.nodes:
                ctr = ("exec", node, "ctr", "-n", "k8s.io", "images")
                if target not in docker(*ctr, "ls", "-q").splitlines():
                    docker(*ctr, "tag", source, target)
                if target not in docker(*ctr, "ls", "-q").splitlines():
                    raise RuntimeError("The signed image is missing from a node.")
            return target
        finally:
            if docker("image", "inspect", name, "--format", "{{.Id}}") == image_id:
                docker("image", "rm", name)

    @contextmanager
    def forward(self, namespace: str) -> Iterator[None]:
        if not self.active:
            raise RuntimeError("No verified lab cluster is open.")
        port = self.lab.web_port
        with subprocess.Popen(
            [
                *self.client,
                "-n",
                namespace,
                "port-forward",
                "--address",
                LOOPBACK,
                "service/studio-web",
                f"{port}:443",
            ],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as process:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    expected = f"Forwarding from {LOOPBACK}:{port} -> 8443"
                    if (
                        not selector.select(timeout=25)
                        or process.stdout.readline().strip() != expected
                    ):
                        raise RuntimeError("Local HTTPS forwarding failed.")
                yield
            finally:
                process.terminate()
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    process.kill()
