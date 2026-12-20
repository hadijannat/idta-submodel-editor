#!/usr/bin/env python3
"""Check the addresses in the rendered Kubernetes manifests.

An overlay can rename every resource with a ``namePrefix``. kustomize then
renames a Service and each field that holds its name, but not a name inside
a longer text such as ``http://basyx-registry:4002``. An address written
that way keeps pointing at a name that no longer exists.

This script renders ``kubernetes/base`` and every overlay with
``kubectl kustomize``, as they are and with every component of the base
switched on in a copy. Resolve the effective container environment, named
Services and TCP ports in each namespace. Reject missing sources and keys,
unresolved references and unknown hosts. Ingress hosts, loopback and
explicitly documented external hosts are accepted.

Never log a Secret, its keys, or the addresses and ports derived from it.
Diagnostics identify the workload and field without printing raw values.

Run it from anywhere in the repository. It needs ``kubectl`` and PyYAML.
"""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

REPOSITORY = Path(__file__).resolve().parents[2]
MANIFESTS = REPOSITORY / "kubernetes"

LOCAL_HOSTS = {"localhost", "0.0.0.0", "127.0.0.1", "::1", "::"}
EXTERNAL_HOSTS: dict[str, str] = {}
# These reserved names deliberately have no live identity service. A typo in
# another field must still fail, including a reference to one of these hosts.
SANDBOX_IDENTITY = {
    "EDC_IAM_STS_OAUTH_TOKEN_URL": "sts.invalid",
    "EDC_IAM_STS_DIM_URL": "dim.invalid",
    "TX_IAM_IATP_BDRS_SERVER_URL": "bdrs.invalid",
}
DEFAULT_PORTS = {"http": 80, "https": 443, "redis": 6379, "postgresql": 5432, "amqp": 5672}
ADDRESS = re.compile(r"""(?<![a-zA-Z0-9+.\-])[a-zA-Z][a-zA-Z0-9+.\-]*://[^/\s,;?#"'<>]*""")
HOST_PORT = re.compile(r"(?P<host>[A-Za-z0-9][A-Za-z0-9.\-]*|\[[0-9A-Fa-f:.]+\]):(?P<port>[0-9]+)")
HOST_KEY = re.compile(r"(^|_)HOST(?:NAME)?$")
# Scan $$ before $(NAME), once from left to right. $$$(HOST) is a dollar
# followed by a variable. An expanded value is never expanded again.
REFERENCE = re.compile(r"\$\$|\$\(([A-Za-z_][A-Za-z0-9_.-]*)\)")
DNS_HOST = re.compile(r"[a-z0-9.-]+")
Document = dict[str, Any]


def expand(value: str, environment: dict[str, str]) -> str:
    """Resolve earlier variables in one pass, as kubelet does."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        return "$" if name is None else environment.get(name, match.group(0))

    return REFERENCE.sub(replace, value)


def referenced(raw: str) -> list[str]:
    return [match.group(1) for match in REFERENCE.finditer(raw) if match.group(1)]


def unfilled(raw: str, environment: dict[str, str]) -> list[str]:
    """Names referenced in ``raw`` that Kubernetes would leave as they are."""
    return [name for name in referenced(raw) if name not in environment]


def addresses(
    value: str, key: str = "", siblings: dict[str, str] | None = None
) -> Iterable[tuple[str, int | None]]:
    """Parse URL authorities, bare host:port and related FOO_HOST/FOO_PORT keys.

    A malformed authority or port produces a rejected address. Do not print
    the matched text or parser exception, which can include credentials.
    """
    found = False
    for match in ADDRESS.finditer(value):
        found = True
        try:
            url = urlsplit(match.group(0))
            port = url.port
            if not url.hostname or url.netloc.endswith(":"):
                raise ValueError
            yield url.hostname, port if port is not None else DEFAULT_PORTS.get(url.scheme)
        except ValueError:
            yield "", None
    if found:
        return

    text = value.strip()
    pair = HOST_PORT.fullmatch(text)
    if pair:
        yield pair["host"].strip("[]"), parse_port(pair["port"])
    elif HOST_KEY.search(key) and text:
        port = (siblings or {}).get(port_key(key))
        yield text.strip("[]"), parse_port(port) if port is not None else None


def parse_port(value: str) -> int:
    """Return zero for an invalid port. A Service cannot expose port zero."""
    return int(value) if re.fullmatch(r"[0-9]{1,5}", value) else 0


def port_key(key: str) -> str:
    return HOST_KEY.sub(r"\1PORT", key)


def service_names(documents: Iterable[Document]) -> set[str]:
    return {d["metadata"]["name"] for d in documents if d.get("kind") == "Service"}


def namespace(document: Document) -> str:
    return document["metadata"].get("namespace") or "default"


def service_key(host: str, current: str) -> tuple[str, str] | None:
    # A final dot makes the name absolute. DNS will not append the
    # namespace or cluster search suffixes to an abbreviated name.
    if host.endswith("."):
        if not host.endswith(".svc.cluster.local."):
            return None
        host = host[:-1]
    labels = host.split(".")
    if len(labels) == 1:
        return current, host
    if len(labels) == 2 or labels[2:] in (["svc"], ["svc", "cluster", "local"]):
        return labels[1], labels[0]
    return None


def pod_specs(document: Document) -> list[Document]:
    """The pod specification of a workload, if the resource is one."""
    spec = document.get("spec") or {}
    if document.get("kind") == "Pod":
        return [spec]
    if document.get("kind") == "CronJob":
        spec = (spec.get("jobTemplate") or {}).get("spec") or {}
    template = spec.get("template")
    if isinstance(template, dict) and isinstance(template.get("spec"), dict):
        return [template["spec"]]
    return []


def check(
    documents: list[Document],
    plain_services: set[str],
    *,
    external_hosts: dict[str, str] | None = None,
) -> tuple[list[str], set[str], int]:
    """Return errors, explicitly permitted external hosts, and the number of addresses checked."""
    allowed = EXTERNAL_HOSTS if external_hosts is None else external_hosts
    services = {
        (namespace(d), d["metadata"]["name"]): {
            p["port"] for p in (d.get("spec") or {}).get("ports") or [] if p.get("protocol", "TCP") == "TCP"
        }
        for d in documents
        if d.get("kind") == "Service"
    }
    ingress = {
        rule["host"].lower()
        for d in documents
        if d.get("kind") == "Ingress"
        for rule in (d.get("spec") or {}).get("rules") or []
        if rule.get("host")
    }
    errors: list[str] = []
    external: set[str] = set()
    seen = 0

    def inspect(
        current: str, where: str, key: str, value: str, siblings: dict[str, str], hidden: bool = False
    ) -> None:
        nonlocal seen
        for host, port in addresses(value, key, siblings):
            seen += 1
            host = host.lower()
            target = service_key(host, current)
            if not host or (port is not None and not 0 < port <= 65535):
                problem = "invalid host or port"
            elif host in LOCAL_HOSTS:
                continue
            elif not DNS_HOST.fullmatch(host):
                problem = "invalid host"
            elif target in services:
                if port is None or port in services[target]:
                    continue
                problem = f"Service {target[1]!r} in {target[0]} does not expose TCP port {port}"
            elif host in ingress:
                continue
            elif host == SANDBOX_IDENTITY.get(key) or (host in allowed and allowed[host].strip()):
                if not hidden:
                    external.add(host)
                continue
            else:
                hint = " (check the overlay prefix)" if target and target[1] in plain_services else ""
                problem = f"no matching Service for {host!r} from namespace {current}{hint}"
            errors.append(f"{where}: " + ("invalid address from a Secret" if hidden else problem))

    stored: dict[tuple[str, str, str], dict[str, str]] = {}
    for document in documents:
        kind = document.get("kind")
        if kind not in ("ConfigMap", "Secret"):
            continue
        current = namespace(document)
        name = document["metadata"]["name"]
        values = {k: str(v) for k, v in (document.get("data") or {}).items()}
        if kind == "Secret":
            for key, encoded in values.items():
                try:
                    raw = base64.b64decode(encoded, validate=True)
                    values[key] = raw.decode("utf-8", errors="replace")
                except (TypeError, ValueError):
                    errors.append("A Secret contains invalid base64 data")
                    values[key] = ""
            values.update({k: str(v) for k, v in (document.get("stringData") or {}).items()})
        stored[kind, current, name] = values
        for key, value in values.items():
            label = "A Secret" if kind == "Secret" else f"ConfigMap {name}, {key}"
            inspect(current, label, key, value, values, kind == "Secret")

    for document in documents:
        current = namespace(document)
        kind = document.get("kind")
        name = document["metadata"]["name"]
        for pod in pod_specs(document):
            containers = (pod.get("initContainers") or []) + (pod.get("containers") or [])
            for container in containers:
                where = f"{kind} {name}, container {container.get('name', '')}"
                environment: dict[str, str] = {}
                from_secret: set[str] = set()
                labels: dict[str, str] = {}
                # envFrom sources are processed in order before explicit env.
                for source in container.get("envFrom") or []:
                    reference = source.get("configMapRef") or source.get("secretRef") or {}
                    store = "ConfigMap" if "configMapRef" in source else "Secret"
                    values = stored.get((store, current, reference.get("name", "")))
                    if values is None:
                        if not reference.get("optional"):
                            errors.append(f"{where}, envFrom: no such {store} in {current}")
                        continue
                    for key, value in values.items():
                        variable = f"{source.get('prefix', '')}{key}"
                        environment[variable] = value
                        if store == "Secret":
                            from_secret.add(variable)
                            labels[variable] = "envFrom read from a Secret"
                        else:
                            from_secret.discard(variable)
                            labels[variable] = f"envFrom {variable}"

                for entry in container.get("env") or []:
                    variable = entry["name"]
                    source = entry.get("valueFrom") or {}
                    config_ref = source.get("configMapKeyRef")
                    secret_ref = source.get("secretKeyRef")
                    shown = variable
                    if config_ref or secret_ref:
                        hidden = bool(secret_ref)
                        store = "Secret" if hidden else "ConfigMap"
                        ref = secret_ref or config_ref
                        values = stored.get((store, current, ref.get("name", "")), {})
                        key = ref.get("key", "")
                        if key not in values:
                            if not ref.get("optional"):
                                what = (
                                    "a key of a Secret"
                                    if hidden
                                    else f"ConfigMap {config_ref.get('name')}/{config_ref.get('key')}"
                                )
                                errors.append(
                                    f"{where}, {variable}: reads {what} that this render does not have"
                                )
                            continue
                        value = values[key]
                        if hidden:
                            shown += ", read from a Secret"
                    elif source:
                        # The kubelet fills in field and resource references at runtime.
                        value, hidden = "", False
                    else:
                        raw = str(entry.get("value", ""))
                        missing = unfilled(raw, environment)
                        for refname in missing:
                            errors.append(
                                f"{where}, {variable}: $({refname}) is not defined earlier in this container"
                            )
                        value = expand(raw, environment)
                        hidden = any(refname in from_secret for refname in referenced(raw))
                        if missing:
                            # Already reported. An unresolved reference is not a DNS name.
                            value = ""
                    environment[variable] = value
                    labels[variable] = shown
                    if hidden:
                        from_secret.add(variable)
                    else:
                        from_secret.discard(variable)

                # Pair hosts with ports after overrides and single-pass expansion.
                for key, value in environment.items():
                    hidden = key in from_secret or (
                        HOST_KEY.search(key) is not None and port_key(key) in from_secret
                    )
                    inspect(current, f"{where}, {labels[key]}", key, value, environment, hidden)

                for field in ("command", "args"):
                    for index, word in enumerate(container.get(field) or []):
                        raw = str(word)
                        for missing in unfilled(raw, environment):
                            errors.append(f"{where}, {field}: $({missing}) is not defined in this container")
                        hidden = any(refname in from_secret for refname in referenced(raw))
                        inspect(
                            current, f"{where}, {field}[{index}]", "", expand(raw, environment), {}, hidden
                        )

    return errors, external, seen


def render(directory: Path) -> list[Document]:
    import yaml  # PyYAML; imported here so that the checks above need only the standard library

    result = subprocess.run(
        ["kubectl", "kustomize", str(directory)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        # A Kustomize diagnostic can quote an entire malformed Secret.
        raise RuntimeError(f"kubectl kustomize {directory} failed. Inspect the render locally.")
    return [d for d in yaml.safe_load_all(result.stdout) if isinstance(d, dict)]


def kustomization_file(directory: Path) -> Path | None:
    for name in ("kustomization.yaml", "kustomization.yml", "Kustomization"):
        if (directory / name).is_file():
            return directory / name
    return None


def find_components(base: Path) -> list[Path]:
    """Directories below the base that hold a kustomize Component."""
    import yaml

    found = []
    for directory in sorted(p for p in base.iterdir() if p.is_dir()):
        file = kustomization_file(directory)
        if file and (yaml.safe_load(file.read_text()) or {}).get("kind") == "Component":
            found.append(directory)
    return found


def find_overlays(manifests: Path) -> list[Path]:
    overlays = manifests / "overlays"
    if not overlays.is_dir():
        return []
    return sorted(p for p in overlays.iterdir() if p.is_dir() and kustomization_file(p))


def switch_components_on(directory: Path, components: list[Path]) -> None:
    """Add the components to the kustomization of ``directory``, in place."""
    import os

    import yaml

    file = kustomization_file(directory)
    if file is None:
        raise RuntimeError(f"{directory} has no kustomization file")
    content = yaml.safe_load(file.read_text()) or {}
    listed = list(content.get("components") or [])
    resolved = {(directory / entry).resolve() for entry in listed}
    for component in components:
        if component.resolve() not in resolved:
            listed.append(os.path.relpath(component, directory))
    content["components"] = listed
    file.write_text(yaml.safe_dump(content, sort_keys=False))


def main() -> int:
    if shutil.which("kubectl") is None:
        print("error: kubectl is not installed", file=sys.stderr)
        return 2

    failed = False
    with tempfile.TemporaryDirectory() as temporary:
        targets = [Path("base")] + [p.relative_to(MANIFESTS) for p in find_overlays(MANIFESTS)]

        plain = service_names(render(MANIFESTS / "base"))
        renders: list[tuple[str, list[Document], set[str]]] = []
        for target in targets:
            renders.append((f"kubernetes/{target}", render(MANIFESTS / target), plain))

        components = [p.relative_to(MANIFESTS) for p in find_components(MANIFESTS / "base")]
        if components:
            names = ", ".join(c.name for c in components)
            plain_with: set[str] = set()
            for number, target in enumerate(targets):
                # One copy for each target: a component that is switched on in
                # the base and in an overlay at once would be included twice.
                copy = Path(temporary) / str(number) / "kubernetes"
                shutil.copytree(MANIFESTS, copy)
                switch_components_on(copy / target, [copy / c for c in components])
                documents = render(copy / target)
                if target == Path("base"):
                    plain_with = service_names(documents)
                renders.append((f"kubernetes/{target} with {names} switched on", documents, plain_with))

        for label, documents, plain_services in renders:
            errors, external, seen = check(documents, plain_services)
            others = f"; explicitly external: {', '.join(sorted(external))}" if external else ""
            print(f"{label}: {len(documents)} resources, {seen} addresses, {len(errors)} wrong{others}")
            for error in errors:
                print(f"  {error}")
            failed = failed or bool(errors)

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
