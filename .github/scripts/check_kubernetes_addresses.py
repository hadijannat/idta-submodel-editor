#!/usr/bin/env python3
"""Check the addresses in the rendered Kubernetes manifests.

An overlay can rename every resource with a ``namePrefix``. kustomize then
renames a Service and each field that holds its name, but not a name inside
a longer text such as ``http://basyx-registry:4002``. An address written
that way keeps pointing at a name that no longer exists.

This script renders ``kubernetes/base`` and every overlay with
``kubectl kustomize``, as they are and with every component of the base
switched on in a copy. For each render it reports:

- an address whose host is the name a Service has without the prefix, while
  the render has no Service of that name,
- a ``$(NAME)`` in a container setting that Kubernetes would not fill in,
- a setting that reads a ConfigMap or Secret key the render does not have.

Hosts that are no Service of the manifests, such as an external Redis, are
listed and not counted as errors.

A value of a Secret is checked like any other, and no message shows it, nor
the name of the Secret or of its key. A setting that reads a Secret is
reported by its workload, container and variable. A setting built from one
is shown as the manifest writes it, with ``$(NAME)`` not filled in, and a
host found in such a value is not listed.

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

REPOSITORY = Path(__file__).resolve().parents[2]
MANIFESTS = REPOSITORY / "kubernetes"

LOCAL_HOSTS = {"localhost", "0.0.0.0", "127.0.0.1", "::1"}
# The host follows a user and password, if the address has them.
ADDRESS = re.compile(r"[a-z][a-z0-9+.:-]*://(?:[^/@\s,\"']*@)?([^/:\s,\"'@]+)")
REFERENCE = re.compile(r"\$\(([A-Za-z_][A-Za-z0-9_.-]*)\)")

Document = dict[str, Any]


def expand(value: str, environment: dict[str, str]) -> str:
    """Fill in ``$(NAME)`` as Kubernetes does for a container.

    Only a variable defined earlier in the same container is filled in. A
    reference to another name stays as it is, and ``$$(NAME)`` is an escaped
    reference that becomes the text ``$(NAME)``.
    """
    parts: list[str] = []
    position = 0
    for match in REFERENCE.finditer(value):
        start = match.start()
        if start > 0 and value[start - 1] == "$":
            parts.append(value[position : start - 1])
            parts.append(match.group(0))
        else:
            parts.append(value[position:start])
            parts.append(environment.get(match.group(1), match.group(0)))
        position = match.end()
    parts.append(value[position:])
    return "".join(parts)


def referenced(raw: str) -> list[str]:
    """Names that ``raw`` refers to with ``$(NAME)``, without escaped ones."""
    names = []
    for match in REFERENCE.finditer(raw):
        escaped = match.start() > 0 and raw[match.start() - 1] == "$"
        if not escaped:
            names.append(match.group(1))
    return names


def unfilled(raw: str, environment: dict[str, str]) -> list[str]:
    """Names referenced in ``raw`` that Kubernetes would leave as they are."""
    return [name for name in referenced(raw) if name not in environment]


def hosts(value: str) -> list[str]:
    """The host of every ``scheme://host`` in a text."""
    return ADDRESS.findall(value)


def service_names(documents: Iterable[Document]) -> set[str]:
    return {d["metadata"]["name"] for d in documents if d.get("kind") == "Service"}


def service_of(host: str, namespaces: set[str]) -> str:
    """The Service name in a host, which can carry the namespace.

    ``name.namespace.svc`` and ``name.namespace.svc.cluster.local`` name the
    Service ``name``, and so does ``name.namespace`` for a namespace of the
    render. Any other host is returned as it is.
    """
    labels = host.split(".")
    if len(labels) >= 3 and labels[2] == "svc":
        return labels[0]
    if len(labels) == 2 and labels[1] in namespaces:
        return labels[0]
    return host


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


def check(documents: list[Document], plain_services: set[str]) -> tuple[list[str], set[str], int]:
    """Check one render.

    ``plain_services`` are the Service names of the render without a prefix.
    Returns the errors, the hosts that are no Service of the manifests, and
    the number of addresses looked at.
    """
    services = service_names(documents)
    errors: list[str] = []
    stored: dict[tuple[str, str], dict[str, str]] = {}
    for document in documents:
        kind = document.get("kind")
        if kind not in ("ConfigMap", "Secret"):
            continue
        values = dict(document.get("data") or {})
        if kind == "Secret":
            for key, encoded in values.items():
                try:
                    # Binary data can be mounted in a Secret alongside text.
                    # Never interpolate a key, value or decoder error into CI logs.
                    raw = base64.b64decode(encoded, validate=True)
                    values[key] = raw.decode("utf-8", errors="replace")
                except (TypeError, ValueError):
                    errors.append("A Secret contains invalid base64 data")
                    values[key] = ""
            values.update(document.get("stringData") or {})
        stored[(kind, document["metadata"]["name"])] = values

    namespaces = {d["metadata"]["name"] for d in documents if d.get("kind") == "Namespace"}
    namespaces |= {d["metadata"]["namespace"] for d in documents if d["metadata"].get("namespace")}

    external: set[str] = set()
    seen = 0

    def judge(host: str, where: str, hidden: bool = False) -> None:
        """Check one host. ``hidden`` is set for a host from a value of a Secret."""
        nonlocal seen
        seen += 1
        if host in LOCAL_HOSTS:
            return
        name = service_of(host, namespaces)
        if name in services:
            return
        if name in plain_services:
            # The name equals that of a Service of the manifests, so showing
            # it shows nothing of a Secret.
            errors.append(f"{where}: no Service is named {name!r} in this render")
        elif not hidden:
            external.add(host)

    for document in documents:
        kind = document.get("kind")
        name = (document.get("metadata") or {}).get("name", "")

        if kind == "ConfigMap":
            for key, value in (document.get("data") or {}).items():
                text = str(value)
                found = hosts(text) + ([text] if key.endswith("_HOST") else [])
                for host in found:
                    judge(host, f"ConfigMap {name}, {key} = {text}")

        for pod in pod_specs(document):
            containers = (pod.get("initContainers") or []) + (pod.get("containers") or [])
            for container in containers:
                where = f"{kind} {name}, container {container.get('name', '')}"
                environment: dict[str, str] = {}
                # Variables whose value holds text of a Secret. No message
                # shows the value of one.
                from_secret: set[str] = set()
                # Kubernetes defines the variables of envFrom before those of env.
                for source in container.get("envFrom") or []:
                    reference = source.get("configMapRef") or source.get("secretRef") or {}
                    store = "ConfigMap" if "configMapRef" in source else "Secret"
                    values = stored.get((store, reference.get("name", "")), {})
                    for key, value in values.items():
                        variable = f"{source.get('prefix', '')}{key}"
                        environment[variable] = str(value)
                        if store == "Secret":
                            from_secret.add(variable)
                        else:
                            from_secret.discard(variable)
                # Check values imported directly by envFrom as well as references
                # expanded below. An explicit env entry overrides the inherited value.
                explicit = {item.get("name") for item in container.get("env") or []}
                for variable in from_secret - explicit:
                    value = environment[variable]
                    found = hosts(value) + ([value] if variable.endswith("_HOST") and value else [])
                    for host in found:
                        judge(host, f"{where}, envFrom read from a Secret", hidden=True)
                for entry in container.get("env") or []:
                    variable = entry.get("name", "")
                    source = entry.get("valueFrom") or {}
                    config_ref = source.get("configMapKeyRef")
                    secret_ref = source.get("secretKeyRef")
                    if config_ref:
                        values = stored.get(("ConfigMap", config_ref.get("name", "")))
                        key = config_ref.get("key", "")
                        if values is None or key not in values:
                            if not config_ref.get("optional"):
                                errors.append(
                                    f"{where}, {variable}: reads ConfigMap "
                                    f"{config_ref.get('name')}/{key}, which this render does not have"
                                )
                            continue
                        value = str(values[key])
                        hidden = False
                        shown = f"{variable} = {value}"
                    elif secret_ref:
                        # Nothing of the reference goes into a message: the
                        # variable is enough to find it in the manifest.
                        values = stored.get(("Secret", secret_ref.get("name", "")))
                        secret_key = secret_ref.get("key", "")
                        if values is None or secret_key not in values:
                            if not secret_ref.get("optional"):
                                errors.append(
                                    f"{where}, {variable}: reads a key of a Secret "
                                    "that this render does not have"
                                )
                            continue
                        value = str(values[secret_key])
                        hidden = True
                        shown = f"{variable}, read from a Secret"
                    elif source:
                        # A field or resource reference: Kubernetes fills it in.
                        environment[variable] = ""
                        from_secret.discard(variable)
                        continue
                    else:
                        raw = str(entry.get("value", ""))
                        for missing in unfilled(raw, environment):
                            errors.append(
                                f"{where}, {variable} = {raw}: $({missing}) is not "
                                "defined earlier in this container"
                            )
                        value = expand(raw, environment)
                        hidden = any(name in from_secret for name in referenced(raw))
                        shown = f"{variable} = {raw if hidden else value}"
                    environment[variable] = value
                    if hidden:
                        from_secret.add(variable)
                    else:
                        from_secret.discard(variable)
                    found = hosts(value) + ([value] if variable.endswith("_HOST") and value else [])
                    for host in found:
                        judge(host, f"{where}, {shown}", hidden)

                for field in ("command", "args"):
                    for raw in container.get(field) or []:
                        raw = str(raw)
                        for missing in unfilled(raw, environment):
                            errors.append(
                                f"{where}, {field}: $({missing}) is not defined in this container"
                            )
                        text = expand(raw, environment)
                        hidden = any(name in from_secret for name in referenced(raw))
                        for host in hosts(text):
                            judge(host, f"{where}, {field} {raw if hidden else text}", hidden)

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
        raise RuntimeError(f"kubectl kustomize {directory} failed:\n{result.stderr.strip()}")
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
            others = f"; not a Service of the manifests: {', '.join(sorted(external))}" if external else ""
            print(f"{label}: {len(documents)} resources, {seen} addresses, {len(errors)} wrong{others}")
            for error in errors:
                print(f"  {error}")
            failed = failed or bool(errors)

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
