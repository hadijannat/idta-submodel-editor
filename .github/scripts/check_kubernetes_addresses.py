"""Check that the addresses in the rendered Kubernetes manifests lead somewhere.

Kustomize renames resources (``namePrefix``, ``nameSuffix``) and updates the
references it knows, such as the ConfigMap a Deployment reads. It does not
look inside a value like ``http://basyx-registry:4002``. This script renders
the base and every overlay, each without and with the dataspace component,
and reads every ConfigMap, Secret and container setting of the result. Each
address it finds must name

- a Service of the same render and namespace, on a port of that Service, or
- a host of an Ingress of the same render, or
- the pod itself (``localhost``, ``0.0.0.0``), or
- a host listed in ``EXTERNAL_HOSTS`` below, with the reason.

It also checks that every ``configMapKeyRef`` and ``secretKeyRef`` names a
key that the render contains.

Run it from the repository root. It needs PyYAML and ``kubectl`` (or
``kustomize``) and never contacts a cluster:

    python3 .github/scripts/check_kubernetes_addresses.py
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

# Kustomizations to render, relative to the kubernetes directory.
TARGETS = ("base", "overlays/development", "overlays/production")
# The optional component, relative to the kubernetes directory.
COMPONENT = "base/dataspace"

# Hosts outside the render that an address may name. Host -> reason.
# The two below are placeholders of the dataspace component and name no
# host: the top-level domain .invalid never resolves. The EDC does not start
# without the two settings, and a real dataspace gives each its own address.
EXTERNAL_HOSTS: dict[str, str] = {
    "dim.invalid": "placeholder for the wallet of a real dataspace, names no host",
    "bdrs.invalid": "placeholder for the BPN directory of a real dataspace, names no host",
}

# Hosts that mean the pod itself or, in a browser origin, the user's machine.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "::"}

DEFAULT_PORTS = {"http": 80, "https": 443}

URL_PATTERN = re.compile(
    r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*)://"
    r"(?:[^/@\s,]*@)?"
    r"(?P<host>\[[0-9A-Fa-f:.]+\]|[^/:\s,;?#\"'<>]+)"
    r"(?::(?P<port>\d+))?"
)
HOST_PORT_PATTERN = re.compile(
    r"^(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?):(?P<port>\d{1,5})$"
)
HOST_KEY_PATTERN = re.compile(r"(?:^|_)HOST(?:NAME)?$")
HOST_VALUE_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")


@dataclass(frozen=True)
class Address:
    """One address found in a rendered value."""

    where: str  # for example "ConfigMap/dataspace-config BASYX_REGISTRY_URL"
    namespace: str
    text: str  # the address as written
    scheme: str | None
    host: str
    port: int | None


@dataclass(frozen=True)
class Finding:
    where: str
    text: str
    ok: bool
    note: str


def _namespace(doc: dict[str, Any]) -> str:
    return (doc.get("metadata") or {}).get("namespace") or "default"


def _label(doc: dict[str, Any]) -> str:
    return f"{doc.get('kind')}/{(doc.get('metadata') or {}).get('name')}"


def _pod_specs(doc: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield the pod specification of a Pod, a workload or a CronJob."""
    if doc.get("kind") == "Pod":
        yield doc.get("spec") or {}
        return
    spec = doc.get("spec") or {}
    if "jobTemplate" in spec:
        spec = (spec["jobTemplate"] or {}).get("spec") or {}
    template = spec.get("template")
    if isinstance(template, dict) and isinstance(template.get("spec"), dict):
        yield template["spec"]


def _containers(pod_spec: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for field in ("initContainers", "containers"):
        yield from pod_spec.get(field) or []


def _secret_values(doc: dict[str, Any]) -> dict[str, str]:
    values: dict[str, str] = {}
    for key, value in (doc.get("data") or {}).items():
        try:
            values[key] = base64.b64decode(value or "").decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            values[key] = ""
    values.update(
        {key: str(value or "") for key, value in (doc.get("stringData") or {}).items()}
    )
    return values


def addresses_in(
    where: str, namespace: str, key: str, value: str, siblings: dict[str, str]
) -> list[Address]:
    """Return the addresses in one value.

    ``key`` is the ConfigMap key or the variable name. ``siblings`` are the
    other values next to it, so that ``X_HOST`` finds its ``X_PORT``.
    """
    found = [
        Address(
            where=where,
            namespace=namespace,
            text=match.group(0),
            scheme=match.group("scheme").lower(),
            host=match.group("host").strip("[]"),
            port=int(match.group("port")) if match.group("port") else None,
        )
        for match in URL_PATTERN.finditer(value)
    ]
    if found:
        return found
    value = value.strip()
    match = HOST_PORT_PATTERN.match(value)
    if match:
        return [
            Address(
                where,
                namespace,
                value,
                None,
                match.group("host"),
                int(match.group("port")),
            )
        ]
    if HOST_KEY_PATTERN.search(key) and HOST_VALUE_PATTERN.match(value):
        port_text = siblings.get(HOST_KEY_PATTERN.sub("_PORT", key).lstrip("_"), "")
        port = int(port_text) if port_text.isdigit() else None
        return [
            Address(
                where,
                namespace,
                value if port is None else f"{value} (port {port})",
                None,
                value,
                port,
            )
        ]
    return []


def collect(docs: list[dict[str, Any]]) -> tuple[list[Address], list[Finding]]:
    """Return every address of a render and a finding for every key reference."""
    addresses: list[Address] = []
    references: list[Finding] = []
    stores: dict[tuple[str, str, str], dict[str, str]] = {}

    for doc in docs:
        kind = doc.get("kind")
        if kind not in ("ConfigMap", "Secret"):
            continue
        if kind == "ConfigMap":
            values = {
                key: str(value or "") for key, value in (doc.get("data") or {}).items()
            }
        else:
            values = _secret_values(doc)
        stores[(kind, _namespace(doc), doc["metadata"]["name"])] = values
        for key, value in values.items():
            addresses += addresses_in(
                f"{_label(doc)} {key}", _namespace(doc), key, value, values
            )

    for doc in docs:
        namespace = _namespace(doc)
        for pod_spec in _pod_specs(doc):
            for container in _containers(pod_spec):
                where = f"{_label(doc)} container {container.get('name')}"
                env = container.get("env") or []
                literals = {
                    item["name"]: str(item.get("value") or "")
                    for item in env
                    if "valueFrom" not in item
                }
                for item in env:
                    source = item.get("valueFrom") or {}
                    for ref_field, store_kind in (
                        ("configMapKeyRef", "ConfigMap"),
                        ("secretKeyRef", "Secret"),
                    ):
                        ref = source.get(ref_field)
                        if not ref or ref.get("optional"):
                            continue
                        store = stores.get((store_kind, namespace, ref.get("name")))
                        found = store is not None and ref.get("key") in store
                        references.append(
                            Finding(
                                f"{where} env {item['name']}",
                                f"{store_kind}/{ref.get('name')} {ref.get('key')}",
                                found,
                                "key of this render"
                                if found
                                else f"the render has no such {store_kind} key",
                            )
                        )
                    if "valueFrom" not in item:
                        addresses += addresses_in(
                            f"{where} env {item['name']}",
                            namespace,
                            item["name"],
                            literals[item["name"]],
                            literals,
                        )
                for field in ("command", "args"):
                    for index, word in enumerate(container.get(field) or []):
                        addresses += addresses_in(
                            f"{where} {field}[{index}]", namespace, "", str(word), {}
                        )
    return addresses, references


def services_of(docs: list[dict[str, Any]]) -> dict[tuple[str, str], set[int]]:
    services: dict[tuple[str, str], set[int]] = {}
    for doc in docs:
        if doc.get("kind") == "Service":
            ports = {
                int(port["port"]) for port in (doc.get("spec") or {}).get("ports") or []
            }
            services[(_namespace(doc), doc["metadata"]["name"])] = ports
    return services


def ingress_hosts_of(docs: list[dict[str, Any]]) -> set[str]:
    hosts: set[str] = set()
    for doc in docs:
        if doc.get("kind") == "Ingress":
            for rule in (doc.get("spec") or {}).get("rules") or []:
                if rule.get("host"):
                    hosts.add(rule["host"])
    return hosts


def _service_key(host: str, namespace: str) -> tuple[str, str] | None:
    """Return (namespace, name) if the host has the form of a Service name."""
    parts = host.lower().split(".")
    if len(parts) == 1:
        return namespace, parts[0]
    if len(parts) == 2 or parts[2:] in (["svc"], ["svc", "cluster", "local"]):
        return parts[1], parts[0]
    return None


def judge(
    address: Address,
    services: dict[tuple[str, str], set[int]],
    ingress_hosts: set[str],
    external_hosts: dict[str, str] | None = None,
) -> Finding:
    external_hosts = EXTERNAL_HOSTS if external_hosts is None else external_hosts
    host = address.host.lower()
    if host in LOCAL_HOSTS:
        return Finding(
            address.where, address.text, True, "the pod itself or the user's machine"
        )
    key = _service_key(host, address.namespace)
    if key in services:
        port = (
            address.port
            if address.port is not None
            else DEFAULT_PORTS.get(address.scheme or "")
        )
        if port is not None and port not in services[key]:
            offered = ", ".join(str(item) for item in sorted(services[key]))
            return Finding(
                address.where,
                address.text,
                False,
                f"Service {key[1]} has no port {port} (it has {offered})",
            )
        return Finding(
            address.where, address.text, True, f"Service {key[1]} in namespace {key[0]}"
        )
    if host in ingress_hosts:
        return Finding(
            address.where, address.text, True, "host of an Ingress of this render"
        )
    if host in external_hosts:
        return Finding(
            address.where, address.text, True, f"external: {external_hosts[host]}"
        )
    return Finding(
        address.where,
        address.text,
        False,
        f"no Service named {address.host} in namespace {address.namespace}",
    )


def check(
    docs: list[dict[str, Any]], external_hosts: dict[str, str] | None = None
) -> tuple[list[Finding], list[Finding]]:
    """Return the findings on the addresses and on the key references of a render."""
    addresses, references = collect(docs)
    services = services_of(docs)
    ingress_hosts = ingress_hosts_of(docs)
    return [
        judge(address, services, ingress_hosts, external_hosts) for address in addresses
    ], references


def kustomize_command() -> list[str]:
    if shutil.which("kubectl"):
        return ["kubectl", "kustomize"]
    if shutil.which("kustomize"):
        return ["kustomize", "build"]
    raise RuntimeError("Neither kubectl nor kustomize is on the PATH.")


def render(
    kubernetes_dir: Path, target: str, with_component: bool
) -> list[dict[str, Any]]:
    """Render one kustomization from a copy of the kubernetes directory.

    With ``with_component`` the copy of the target's kustomization.yaml gets
    the dataspace component, which is what removing the comment signs in
    that file does.
    """
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "kubernetes"
        shutil.copytree(kubernetes_dir, root)
        target_dir = root / target
        if with_component:
            path = target_dir / "kustomization.yaml"
            kustomization = yaml.safe_load(path.read_text(encoding="utf-8"))
            component = Path(os.path.relpath(COMPONENT, target)).as_posix()
            kustomization["components"] = [
                *kustomization.get("components", []),
                component,
            ]
            path.write_text(
                yaml.safe_dump(kustomization, sort_keys=False), encoding="utf-8"
            )
        result = subprocess.run(
            [*kustomize_command(), str(target_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Rendering {target} failed:\n{result.stderr.strip()}")
        return [
            doc for doc in yaml.safe_load_all(result.stdout) if isinstance(doc, dict)
        ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kubernetes-dir", type=Path, default=Path("kubernetes"))
    parser.add_argument("--quiet", action="store_true", help="print only what fails")
    arguments = parser.parse_args(argv)

    failures = 0
    for target in TARGETS:
        for with_component in (False, True):
            title = f"{target}, dataspace component {'on' if with_component else 'off'}"
            try:
                docs = render(arguments.kubernetes_dir, target, with_component)
            except RuntimeError as error:
                print(f"== {title}\n  FAIL  {error}")
                failures += 1
                continue
            addresses, references = check(docs)
            bad = [finding for finding in addresses + references if not finding.ok]
            failures += len(bad)
            services = sorted(name for _namespace, name in services_of(docs))
            print(
                f"== {title}: {len(docs)} resources, {len(addresses)} addresses, "
                f"{len(references)} key references, {len(bad)} failed"
            )
            print(f"  Services: {', '.join(services) or 'none'}")
            # A key reference that is found is not listed: there are dozens.
            for finding in addresses + [
                finding for finding in references if not finding.ok
            ]:
                if finding.ok and arguments.quiet:
                    continue
                print(
                    f"  {'ok  ' if finding.ok else 'FAIL'}  {finding.where}: {finding.text} -> {finding.note}"
                )
    if failures:
        print(f"\n{failures} problem(s).")
        return 1
    print(
        "\nEvery address names a Service or host of its own render, and every key reference a key."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
