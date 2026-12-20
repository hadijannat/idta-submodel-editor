# SPDX-License-Identifier: MPL-2.0
"""
Compare what comes back with what was reviewed: more than an HTTP 200.

A receiver that answers ``200`` to an upload has accepted bytes. Whether it
kept the product is a separate question. This file sends one fictional
product through a route and compares what it retrieves with the reviewed
package in five separate parts: the model, the identifiers, the references,
the semantic IDs and the attached files.

Local routes need no network::

    PYTHONPATH=backend python backend/scripts/studio_interop.py local --out interop.json

A receiver is contacted only when it is named, and only with this file's own
fictional product. Use a disposable instance that you are allowed to write to::

    PYTHONPATH=backend python backend/scripts/studio_interop.py receiver \\
        --url http://127.0.0.1:8081 --tier stock \\
        --receiver "eclipsebasyx/aas-environment@sha256:..." \\
        --authorized-disposable --out receiver.json

Every report names its evidence tier. A result of one tier says nothing about
another. See ``docs/reference/benchmarks-interoperability.md``.
"""

from __future__ import annotations

import argparse
import base64
import copy
import errno
import http.client
import io
import ipaddress
import json
import math
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NoReturn

from scripts.studio_benchmark import (
    Service,
    basic_request,
    canonical,
    environment_facts,
    expect,
    sha256,
    synthetic_product,
)

FORMAT = 1
ROOTS = ("assetAdministrationShells", "submodels", "conceptDescriptions")
ROUTES = {
    "assetAdministrationShells": "shells",
    "submodels": "submodels",
    "conceptDescriptions": "concept-descriptions",
}
RECEIVER_TIERS = {
    "stock": "stock-receiver",
    "patched": "patched-receiver",
    "live": "live-external",
}
MAX_RESPONSE = 64 * 1024 * 1024
MAX_TOTAL_RESPONSE = 128 * 1024 * 1024
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_MODEL_VALUES = 100_000
MAX_MODEL_DEPTH = 64
MAX_PATH_CHARS = 4 * 1024 * 1024
MAX_REVIEWED_PATH_CHARS = 5 * 1024 * 1024
MAX_PAGES = 1000
SHOWN = 20


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


def _children(node: dict) -> Iterator[tuple[str, dict]]:
    """Elements directly below a submodel or element, with their path step."""
    for key in ("submodelElements", "value", "statements", "annotations"):
        items = node.get(key)
        if not isinstance(items, list):
            continue
        listed = node.get("modelType") == "SubmodelElementList"
        for index, child in enumerate(items):
            if isinstance(child, dict) and "modelType" in child:
                step = (
                    f"[{index}]" if listed else str(child.get("idShort", f"?{index}"))
                )
                yield step, child


def elements(submodel: dict) -> Iterator[tuple[str, dict]]:
    """Every element of a submodel with its idShort path, as the HTTP API spells it."""

    def below(node: dict, path: str) -> Iterator[tuple[str, dict]]:
        for step, child in _children(node):
            here = (
                path + step
                if step.startswith("[")
                else (f"{path}.{step}" if path else step)
            )
            yield here, child
            yield from below(child, here)

    yield from below(submodel, "")


def _is_reference(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("keys"), list)
        and value.get("type") in ("ModelReference", "ExternalReference")
    )


def _records(environment: dict) -> dict[str, dict]:
    """Shells, submodels and concept descriptions by ``kind:id``."""
    found: dict[str, dict] = {}
    seen: set[str] = set()
    for kind in ROOTS:
        for index, record in enumerate(environment.get(kind) or []):
            identifier = record.get("id")
            if (
                not isinstance(identifier, str)
                or not identifier.strip()
                or identifier in seen
            ):
                # A position is unique even for a missing ID or a second exact copy.
                found[f"!invalid:{kind}[{index}]"] = record
            else:
                found[f"{kind}:{identifier}"] = record
                seen.add(identifier)
    return found


def _locate(value: Any, path: str) -> Iterator[tuple[str, Any]]:
    """Every value below ``value`` with a path of field names and positions."""
    yield path, value
    if isinstance(value, dict):
        for key in sorted(value):
            yield from _locate(value[key], f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _locate(item, f"{path}[{index}]")


def identifiers(environment: dict) -> dict[str, Any]:
    """Record IDs and asset IDs: where each stands and what it is."""
    found: dict[str, Any] = {}

    def record_asset(name: str, asset: dict) -> None:
        if "globalAssetId" in asset:
            found[f"{name}.globalAssetId"] = asset["globalAssetId"]
        specific_ids = asset.get("specificAssetIds")
        if specific_ids is None:
            return
        # The receiver budget counts array elements, never characters in a scalar.
        if not isinstance(specific_ids, list):
            raise ValueError("Invalid specificAssetIds")
        for index, specific in enumerate(specific_ids):
            found[f"{name}.specificAssetIds[{index}]"] = specific

    for name, record in _records(environment).items():
        found[name] = str(record.get("id"))
        asset = record.get("assetInformation")
        if isinstance(asset, dict):
            record_asset(name, asset)
        for path, value in _locate(record, name):
            if isinstance(value, dict) and value.get("modelType") == "Entity":
                record_asset(path, value)
    return found


def references(environment: dict) -> dict[str, dict]:
    """Every reference in the model, semantic IDs included, by its position."""
    return {
        path: value
        for name, record in _records(environment).items()
        for path, value in _locate(record, name)
        if _is_reference(value)
    }


def semantics(environment: dict) -> dict[str, dict]:
    """What gives each element its meaning: semantic IDs and definitions."""
    found: dict[str, dict] = {}
    for name, record in _records(environment).items():
        if name.startswith("conceptDescriptions:"):
            found[name] = {
                key: record.get(key)
                for key in ("isCaseOf", "embeddedDataSpecifications")
            }
        for path, value in _locate(record, name):
            if isinstance(value, dict) and (
                "semanticId" in value
                or "supplementalSemanticIds" in value
                or "valueId" in value
            ):
                found[path] = {
                    key: value.get(key)
                    for key in ("semanticId", "supplementalSemanticIds", "valueId")
                }
    return found


def attachments(environment: dict, files: list[dict]) -> dict[str, dict[str, Any]]:
    """
    Each File or Blob element that carries content, by submodel and path.

    ``files`` are the parts of the package: path, media type and SHA-256.
    """
    parts = {part["path"]: part for part in files}
    expect(len(parts) == len(files), "duplicate attachment path")
    found: dict[str, dict[str, Any]] = {}
    for submodel in environment.get("submodels") or []:
        for path, element in elements(submodel):
            where = f"submodels:{submodel.get('id')}:{path}"
            if element.get("modelType") == "File" and element.get("value") in parts:
                part = parts[element["value"]]
                found[where] = {"sha256": part["sha256"], "media": part.get("media")}
            elif element.get("modelType") == "Blob" and isinstance(
                element.get("value"), str
            ):
                content = base64.b64decode(element["value"], validate=True)
                found[where] = {
                    "sha256": sha256(content),
                    "media": element.get("contentType"),
                }
    return found


def _differences(left: Any, right: Any, path: str) -> Iterator[str]:
    """Visit every difference, without retaining unbounded lists of positions."""
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(left.keys() | right.keys()):
            if key not in left:
                # Only reviewed field names may appear in diagnostic paths.
                yield f"{path}.<unexpected>"
            elif key not in right:
                yield f"{path}.{key}"
            else:
                yield from _differences(left[key], right[key], f"{path}.{key}")
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            yield path
        for index, (a, b) in enumerate(zip(left, right)):
            yield from _differences(a, b, f"{path}[{index}]")
    elif left != right or type(left) is not type(right):
        yield path


def _part(expected: dict[str, Any], retrieved: dict[str, Any]) -> dict[str, Any]:
    # Projections point into the two decoded trees. Comparing recursively avoids
    # retaining a serialized copy of every descendant at each nested reference.
    missing = sorted(expected.keys() - retrieved.keys())
    different = sorted(
        k
        for k in expected.keys() & retrieved.keys()
        if next(_differences(expected[k], retrieved[k], k), None) is not None
    )
    unexpected = sorted(retrieved.keys() - expected.keys())
    return {
        "matches": not (missing or different or unexpected),
        "expected": len(expected),
        "retrieved": len(retrieved),
        "missing": missing[:SHOWN],
        "different": different[:SHOWN],
        "unexpected": unexpected[:SHOWN],
        "counts": {
            "missing": len(missing),
            "different": len(different),
            "unexpected": len(unexpected),
        },
    }


def as_the_metamodel_reads(environment: dict) -> dict:
    """
    The environment with sets in one order and defaults written out.

    IDTA 01001 makes ``isCaseOf``, ``supplementalSemanticIds`` and language
    strings sets, and gives ``Submodel.kind``, ``Qualifier.kind`` and
    ``orderRelevant`` a default. Studio's review reads a second reader's
    answer this way, and this is the same function.
    """
    from app.services.studio.reader import comparison_view

    return comparison_view(environment)


def compare_both(
    expected: dict,
    expected_files: dict[str, dict[str, Any]],
    retrieved: dict,
    retrieved_files: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """
    Compare exactly, and compare as the metamodel reads the two.

    ``matches`` is the exact answer. ``equivalent`` is true when the only
    differences are the order of a set or a default that was written out.
    """
    result = compare(expected, expected_files, retrieved, retrieved_files)
    if result["matches"]:
        result["equivalent"] = True
        return result
    relaxed = compare(
        as_the_metamodel_reads(expected),
        expected_files,
        as_the_metamodel_reads(retrieved),
        retrieved_files,
    )
    result["equivalent"] = relaxed["matches"]
    result["as_the_metamodel_reads"] = {
        part: relaxed[part]["matches"]
        for part in ("model", "identifiers", "references", "semantics", "attachments")
    }
    return result


def compare(
    expected: dict,
    expected_files: dict[str, dict[str, Any]],
    retrieved: dict,
    retrieved_files: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """
    Compare a retrieved environment with the reviewed one, part by part.

    Records are matched by ID, so their order among each other is free.
    Everything inside a record is compared exactly: an added default, a
    dropped empty field and a reordered array each count as a difference.
    Attached files are compared by element and SHA-256; a media type is
    compared where the route reports one.
    """
    before, after = _records(expected), _records(retrieved)
    invalid_before = sum(name.startswith("!invalid:") for name in before)
    invalid_after = sum(name.startswith("!invalid:") for name in after)
    valid = not (invalid_before or invalid_after)
    changes: list[str] = []
    difference_count = 0
    changed = []
    for name in sorted(before.keys() & after.keys()):
        count = difference_count
        for position in _differences(before[name], after[name], name):
            difference_count += 1
            if len(changes) < SHOWN:
                changes.append(position)
        if difference_count > count:
            changed.append(name)
    model = {
        "matches": valid and not changed and before.keys() == after.keys(),
        "records": len(before),
        "retrieved": len(after),
        "invalid_expected": invalid_before,
        "invalid_retrieved": invalid_after,
        "exact": len(before.keys() & after.keys()) - len(changed),
        "missing": sorted(before.keys() - after.keys())[:SHOWN],
        "unexpected": sorted(after.keys() - before.keys())[:SHOWN],
        "different": changed[:SHOWN],
        "difference_count": difference_count,
        "first_differences": changes,
    }

    def files(
        parts: dict[str, dict[str, Any]], other: dict[str, dict[str, Any]]
    ) -> dict[str, Any]:
        return {
            where: (part["sha256"], part["media"])
            if "media" in part and "media" in other.get(where, {})
            else part["sha256"]
            for where, part in parts.items()
        }

    result = {
        "model": model,
        "identifiers": _part(identifiers(expected), identifiers(retrieved)),
        "references": _part(references(expected), references(retrieved)),
        "semantics": _part(semantics(expected), semantics(retrieved)),
        "attachments": _part(
            files(expected_files, retrieved_files),
            files(retrieved_files, expected_files),
        ),
    }
    if not valid:
        result["identifiers"]["matches"] = False
    result["matches"] = all(part["matches"] for part in result.values())
    return result


# --------------------------------------------------------------------------
# The fictional product and the local routes
# --------------------------------------------------------------------------


def reviewed_package(service: Service, seed: int, fmt: str) -> dict[str, Any]:
    """Review one fictional product and return what Studio would hand over."""
    quick_start = service.get("/templates", guides="v2").json()["02006"]
    product = synthetic_product(quick_start, seed, 7, logo=True)
    report = service.post("/review", product | {"buyer": basic_request(fmt)})
    errors = [i for i in report.get("issues", []) if i.get("severity") == "error"]
    expect(
        report.get("ready") is True and not errors,
        "the product is not ready",
    )
    package = base64.b64decode(report["data"], validate=True)
    expect(sha256(package) == report["sha256"], "the reported digest is wrong")
    return {
        "environment": product["environment"],
        "files": product["files"],
        "package": package,
        "sha256": report["sha256"],
        "format": fmt,
    }


def through_local_api(service: Service, reviewed: dict[str, Any]) -> dict[str, Any]:
    """Reopen the package with the Studio service and compare."""
    opened = service.upload(
        "/open", {"file": ("product.aasx", reviewed["package"])}, purpose="open"
    )
    parts = [
        part | {"sha256": sha256(base64.b64decode(part["data"], validate=True))}
        for part in opened["files"]
    ]
    return compare_both(
        reviewed["environment"],
        attachments(reviewed["environment"], reviewed["files"]),
        opened["environment"],
        attachments(opened["environment"], parts),
    )


def through_sdk(reviewed: dict[str, Any]) -> dict[str, Any]:
    """Read the package with BaSyx Python alone and compare."""
    from basyx.aas import model
    from basyx.aas.adapter import aasx
    from basyx.aas.adapter import json as basyx_json

    store: model.DictIdentifiableStore[model.Identifiable] = (
        model.DictIdentifiableStore()
    )
    container = aasx.DictSupplementaryFileContainer()
    with aasx.AASXReader(io.BytesIO(reviewed["package"]), failsafe=False) as reader:
        reader.read_into(store, container)
    rendered = io.StringIO()
    basyx_json.write_aas_json_file(rendered, store)
    environment = json.loads(rendered.getvalue())
    files = [
        {
            "path": name,
            "sha256": container.get_sha256(name).hex(),
            "media": container.get_content_type(name),
        }
        for name in container
    ]
    # BaSyx has already materialized isCaseOf as a Python set. Its iteration
    # order is not information about the package. Keep duplicates and keys intact.
    expected = copy.deepcopy(reviewed["environment"])
    for model_view in (expected, environment):
        for concept in model_view.get("conceptDescriptions", []):
            if "isCaseOf" in concept:
                concept["isCaseOf"].sort(key=canonical)
    comparison = compare_both(
        expected,
        attachments(expected, reviewed["files"]),
        environment,
        attachments(environment, files),
    )
    comparison["sdk_unordered"] = ["ConceptDescription.isCaseOf"]
    return comparison


def local(seed: int, formats: list[str]) -> dict[str, Any]:
    """Send exactly the same reviewed package through both local readers."""
    service = Service()
    report = _report(seed)
    for fmt in formats:
        try:
            reviewed = reviewed_package(service, seed, fmt)
        except Exception:
            reviewed = None
        for tier, route in (
            ("local-api", lambda r: through_local_api(service, r)),
            ("sdk-read-back", through_sdk),
        ):
            entry: dict[str, Any] = {"tier": tier, "format": fmt}
            if reviewed is None:
                entry["error"] = "Local review failed"
            else:
                entry["package_sha256"] = reviewed["sha256"]
                try:
                    entry["comparison"] = route(reviewed)
                except Exception:
                    entry["error"] = "Local read-back failed"
            report["results"].append(entry)
    return report


def _report(seed: int) -> dict[str, Any]:
    return {
        "studioInterop": FORMAT,
        "input": "synthetic",
        "seed": seed,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": environment_facts(Path(__file__).resolve().parents[2]),
        "results": [],
    }


# --------------------------------------------------------------------------
# A receiver, only when it is named
# --------------------------------------------------------------------------


class Refused(ValueError):
    """The probe was not started, and nothing was sent."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A receiver must answer itself. A redirect is reported, never followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    address = ipaddress.ip_address(host)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        return _address(host).is_loopback
    except ValueError:
        return False


def _local_address(host: str) -> bool:
    address = _address(host)
    if (
        address.is_loopback
        or address.is_unspecified
        or address.is_link_local
        or address.is_multicast
    ):
        return True
    # Binding a local ephemeral TCP port never sends a packet. This also
    # catches this machine's assigned non-loopback interface addresses.
    family = socket.AF_INET if address.version == 4 else socket.AF_INET6
    try:
        with socket.socket(family) as test:
            test.bind((str(address), 0))
    except OSError as error:
        if error.errno == errno.EADDRNOTAVAIL:
            return False
        raise Refused("Could not verify an external receiver address.") from None
    return True


def _path_only(path: str) -> None:
    # A caller-supplied base path or upload route must be an unencoded path.
    if (
        not re.fullmatch(r"/[A-Za-z0-9._~/-]*", path)
        or "//" in path
        or any(piece in (".", "..") for piece in path.split("/"))
    ):
        raise Refused("Give a plain absolute path on the selected receiver.")


def _field(field: str) -> None:
    if not re.fullmatch("[A-Za-z0-9_.-]{1,128}", field):
        raise Refused("Invalid multipart field name.")


def _check_authorization(value: str | None) -> None:
    if value is not None and (
        not value.strip()
        or any(
            ord(char) < 32 or 127 <= ord(char) <= 159 or ord(char) > 255
            for char in value
        )
    ):
        raise Refused("Invalid Authorization header value.")


def check_target(
    url: str,
    tier: str,
    *,
    authorized_disposable: bool,
    allow_remote: bool,
    patch_note: str,
) -> urllib.parse.SplitResult:
    """Refuse ambiguous addresses before starting a service or sending a request."""
    if tier not in RECEIVER_TIERS:
        raise Refused("Choose a supported receiver tier.")
    if not authorized_disposable:
        raise Refused(
            "Use --authorized-disposable only for a receiver you may write to and discard."
        )
    return _address_for_tier(url, tier, allow_remote, patch_note)


def loopback_target(url: str) -> urllib.parse.SplitResult:
    return _address_for_tier(url, "stock", False, "")


def _address_for_tier(
    url: str, tier: str, allow_remote: bool, patch_note: str
) -> urllib.parse.SplitResult:
    if not url.isascii() or any(
        ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in url
    ):
        raise Refused("Use a plain HTTP address.")
    try:
        target = urllib.parse.urlsplit(url)
        port = target.port
    except ValueError:
        raise Refused("Invalid receiver address or port.") from None
    host = target.hostname
    if target.scheme not in ("http", "https") or not host:
        raise Refused("Give an http or https address.")
    if "@" in target.netloc or "?" in url or "#" in url:
        raise Refused("Give the address without a user, password, query or fragment.")
    authority = f"[{host}]" if ":" in host else host
    if port is not None:
        authority += f":{port}"
    if port == 0 or authority != target.netloc.lower() or "%" in host:
        raise Refused("Invalid receiver hostname or port.")
    _path_only(target.path or "/")
    local_target = is_loopback(host)
    if tier == "live":
        if local_target or host.lower().rstrip(".").endswith(".localhost"):
            raise Refused("A receiver on this machine is stock or patched, not live.")
        if not allow_remote:
            raise Refused("A system on another machine needs --allow-remote.")
        if target.scheme != "https":
            raise Refused("A system on another machine is contacted over https only.")
        try:
            addresses = socket.getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
            if not addresses or any(
                _local_address(address[4][0]) for address in addresses
            ):
                raise Refused("The receiver resolves to a local address.")
        except OSError:
            raise Refused("Could not resolve the receiver address.") from None
    elif not local_target:
        raise Refused("A stock or patched receiver runs on this machine.")
    elif host.lower().rstrip(".") == "localhost":
        try:
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            if not addresses or not all(is_loopback(a[4][0]) for a in addresses):
                raise Refused("The local receiver must resolve only to loopback.")
        except OSError:
            raise Refused("Could not verify the local receiver address.") from None
    if tier == "patched" and not patch_note.strip():
        raise Refused("Describe the change to the receiver with --patch-note.")
    return target


def recorded_address(target: urllib.parse.SplitResult) -> str:
    """Only a loopback address is public."""
    return target.netloc if is_loopback(target.hostname) else "not recorded"


class ResponseLimit(Exception):
    """The probe exhausted its byte budget. Stop making requests."""


class ComparisonLimit(Exception):
    """A received model is too large to compare with the fictional product."""


def _bound_model(environment: dict, *, max_total: int | None = None) -> int:
    """Budget positions before building reference, semantic or element paths.

    A short response can repeat a long key or idShort in thousands of paths.
    Count their lengths using integers, without concatenating those strings.
    """
    if max_total is None:
        limit = MAX_PATH_CHARS
    else:
        limit = min(max_total, MAX_REVIEWED_PATH_CHARS)
    values = characters = start = 0

    def visit(value: Any, depth: int, length: int) -> None:
        nonlocal values, characters
        values += 1
        if isinstance(value, dict) and "idShort" in value:
            short = value["idShort"]
            if not isinstance(short, str):
                raise ValueError("Invalid idShort")
            length += len(short) + 1
        characters += length
        if (
            depth > MAX_MODEL_DEPTH
            or values > MAX_MODEL_VALUES
            or characters > limit
            or characters - start > MAX_PATH_CHARS
        ):
            raise ComparisonLimit
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, depth + 1, length + 1 + len(key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, depth + 1, length + 2 + len(str(index)))

    for kind in ROOTS:
        for record in environment.get(kind, ()):
            start = characters
            visit(record, 1, len(kind) + 1 + len(record["id"]))
    return characters


def _path_budget(expected: dict) -> int:
    """Path budget for retrieval, sized by the reviewed model (5,242,880 estimated characters maximum)."""
    counted = _bound_model(expected, max_total=MAX_REVIEWED_PATH_CHARS)
    if counted <= MAX_PATH_CHARS:
        return MAX_PATH_CHARS
    return MAX_REVIEWED_PATH_CHARS


def _reject_constant(_token: str) -> NoReturn:
    # json.loads accepts NaN and signed infinities as an extension by default.
    raise ValueError("Invalid JSON number")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Ambiguous JSON object")
    return result


class Receiver:
    """One named receiver, one time budget, no redirects and no response bodies in logs."""

    def __init__(
        self,
        target: urllib.parse.SplitResult,
        *,
        authorization: str | None,
        timeout: float,
    ) -> None:
        _check_authorization(authorization)
        if not math.isfinite(timeout) or timeout <= 0:
            raise Refused("Use a finite positive timeout.")
        self.origin = (target.scheme, target.netloc)
        self.prefix = target.path.rstrip("/")
        self.authorization = authorization
        self.authorization_sent = False
        self.deadline = time.monotonic() + timeout
        self.remaining_bytes = MAX_TOTAL_RESPONSE
        self.remaining_json = MAX_JSON_BYTES
        handlers: list[Any] = [_NoRedirect()]
        if is_loopback(target.hostname):
            handlers.append(urllib.request.ProxyHandler({}))
        self.opener = urllib.request.build_opener(*handlers)
        self.log: list[dict[str, Any]] = []

    def _time_left(self) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Probe deadline reached")
        return remaining

    def _read(self, response: Any) -> bytes:
        limit = min(MAX_RESPONSE, self.remaining_bytes)
        data = bytearray()

        def debit(size: int) -> None:
            if size > self.remaining_bytes:
                self.remaining_bytes = 0
                raise ResponseLimit
            self.remaining_bytes -= size

        while len(data) <= limit:
            self._time_left()
            try:
                chunk = response.read1(min(65536, limit + 1 - len(data)))
            except http.client.IncompleteRead as error:
                debit(len(error.partial))
                raise
            if not chunk:
                break
            debit(len(chunk))
            data.extend(chunk)
        self._time_left()
        if getattr(response, "length", None) and len(data) <= limit:
            raise http.client.IncompleteRead(b"")
        return bytes(data)

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[int, bytes]:
        route, _, query = path.partition("?")
        if (
            not route.startswith("/")
            or route.startswith("//")
            or "#" in path
            or "\\" in path
        ):
            raise Refused("Invalid receiver route.")
        if method == "POST":
            _path_only(path)
        url = urllib.parse.urlunsplit((*self.origin, self.prefix + route, query, ""))
        request = urllib.request.Request(url, data=body, method=method)
        if (request.type, request.host) != self.origin:
            raise Refused("The request does not address the chosen receiver.")
        request.add_header("Accept", "application/json, */*;q=0.5")
        if content_type:
            request.add_header("Content-Type", content_type)
        if self.authorization:
            request.add_unredirected_header("Authorization", self.authorization)
        if self.remaining_bytes <= 0:
            raise ResponseLimit
        timeout = self._time_left()
        budget = self.remaining_bytes
        started = time.perf_counter()
        # Query strings can carry another party's cursor. A custom upload
        # path can also contain private configuration.
        entry = {"method": method, "path": route if method == "GET" else "<upload>"}
        self.log.append(entry)
        try:
            try:
                response = self.opener.open(request, timeout=timeout)
            except urllib.error.HTTPError as error:
                response = error
            self.authorization_sent = bool(self.authorization)
            with response:
                status = response.code
                entry["status"] = status
                content = self._read(response)
            if len(content) > MAX_RESPONSE:
                entry["error"] = "Response exceeds size limit"
                status, content = 0, b""
            entry.update(status=status, bytes=budget - self.remaining_bytes)
            return status, content
        except (ResponseLimit, TimeoutError):
            entry.update(error="Probe stopped", bytes=budget - self.remaining_bytes)
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError):
            entry.update(error="Request failed", bytes=budget - self.remaining_bytes)
            return 0, b""
        finally:
            entry["ms"] = round((time.perf_counter() - started) * 1000, 1)

    def json(self, path: str) -> tuple[int, Any]:
        status, content = self.request("GET", path)
        if status != 200:
            return status, None
        self.remaining_json -= len(content)
        if self.remaining_json < 0:
            raise ResponseLimit
        try:
            return status, json.loads(
                content,
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
        except (ValueError, RecursionError):
            return status, None


def identifier_step(identifier: str) -> str:
    """An identifier in a path: base64url without padding (IDTA 01002)."""
    return base64.urlsafe_b64encode(identifier.encode()).decode().rstrip("=")


def multipart(field: str, name: str, content: bytes, media: str) -> tuple[bytes, str]:
    _field(field)
    boundary = "studio-interop-" + uuid.uuid4().hex
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
        f"Content-Type: {media}\r\n\r\n"
    ).encode()
    return head + content + f"\r\n--{boundary}--\r\n".encode(), (
        f"multipart/form-data; boundary={boundary}"
    )


def _pages(receiver: Receiver, route: str) -> dict[str, Any]:
    """Collect distinct IDs. A repeated cursor never certifies a complete list."""
    seen: set[str] = set()
    cursors: set[str] = set()
    status, complete, cursor = 0, False, None
    for _ in range(MAX_PAGES):
        query = "?limit=100" + (
            f"&cursor={urllib.parse.quote(cursor, safe='')}" if cursor else ""
        )
        status, page = receiver.json(f"/{route}{query}")
        if status != 200 or not isinstance(page, dict):
            break
        records = page.get("result")
        paging = page.get("paging_metadata", {})
        if not isinstance(records, list) or not isinstance(paging, dict):
            break
        identifiers = [r.get("id") for r in records if isinstance(r, dict)]
        if len(identifiers) != len(records) or not all(
            isinstance(i, str) and i for i in identifiers
        ):
            break
        previous = len(seen)
        seen.update(identifiers)
        if len(seen) != previous + len(records):
            break
        cursor = paging.get("cursor")
        if cursor is None or cursor == "":
            complete = True
            break
        if not isinstance(cursor, str) or len(cursor) > 4096 or cursor in cursors:
            break
        cursors.add(cursor)
    return {"status": status, "records": len(seen), "complete": complete, "ids": seen}


def _routes(environment: dict) -> Iterator[tuple[str, str, str]]:
    for kind in ROOTS:
        for record in environment.get(kind) or []:
            identifier = record["id"]
            yield kind, identifier, f"/{ROUTES[kind]}/{identifier_step(identifier)}"


def retrieved_attachments(
    receiver: Receiver,
    expected: dict,
    files: list[dict],
    retrieved: dict,
    statuses: dict[str, int],
) -> dict:
    # Inline blobs come from the returned record. Never use a returned URL
    # or untrusted idShort as a fetch destination.
    fetched = attachments(retrieved, [])
    parts = {part["path"] for part in files}
    for model in expected.get("submodels") or []:
        identifier = model["id"]
        for path, element in elements(model):
            if element.get("modelType") != "File" or element.get("value") not in parts:
                continue
            where = f"submodels:{identifier}:{path}"
            code, content = receiver.request(
                "GET",
                f"/submodels/{identifier_step(identifier)}/submodel-elements/"
                f"{urllib.parse.quote(path, safe='')}/attachment",
            )
            statuses[str(code)] = statuses.get(str(code), 0) + 1
            if code == 200:
                fetched[where] = {"sha256": sha256(content)}
    return fetched


def probe(
    receiver: Receiver,
    reviewed: dict[str, Any],
    *,
    upload_path: str = "/upload",
    upload_field: str = "file",
) -> dict[str, Any]:
    """Require confirmed absence, then compare retrieval with the reviewed input."""
    _path_only(upload_path)
    _field(upload_field)
    expected = reviewed["environment"]
    budget = _path_budget(expected)
    for _, _, route in _routes(expected):
        code, _ = receiver.request("GET", route)
        if code != 404:
            reason = (
                "pre-existing records" if 200 <= code < 300 else "absence unconfirmed"
            )
            return {"accepted": False, "verdict": "not comparable: " + reason}
    body, content_type = multipart(
        upload_field,
        "product.aasx",
        reviewed["package"],
        "application/asset-administration-shell-package",
    )
    status, _ = receiver.request("POST", upload_path, body, content_type)
    outcome: dict[str, Any] = {
        "upload_status": status,
        "accepted": 200 <= status < 300,
    }
    if not outcome["accepted"]:
        outcome["verdict"] = "not accepted" if status else "upload outcome unknown"
        return outcome
    retrieved: dict[str, list] = {kind: [] for kind in ROOTS}
    statuses: dict[str, int] = {}
    for kind, identifier, route in _routes(expected):
        code, found = receiver.json(route)
        statuses[str(code)] = statuses.get(str(code), 0) + 1
        # A response to an ID lookup must be for that ID. A returned
        # record from a different owner is neither compared nor logged.
        if code == 200 and isinstance(found, dict) and found.get("id") == identifier:
            retrieved[kind].append(found)
    _bound_model(retrieved, max_total=budget)
    wanted = attachments(expected, reviewed["files"])
    fetched = retrieved_attachments(
        receiver, expected, reviewed["files"], retrieved, statuses
    )
    listed = {}
    ours = {kind: {r["id"] for r in expected.get(kind) or []} for kind in ROOTS}
    for kind in ROOTS:
        pages = _pages(receiver, ROUTES[kind])
        ids = set(pages.pop("ids"))
        pages["of_this_product"] = len(ids & ours[kind])
        pages["other"] = len(ids - ours[kind])
        listed[ROUTES[kind]] = pages
    comparison = compare_both(expected, wanted, retrieved, fetched)
    # Unexpected paths can be arbitrary field names from another system.
    # Preserve counts and the positions we know from the reviewed package.
    for part in ("identifiers", "references", "semantics", "attachments"):
        comparison[part]["unexpected"] = [
            "<unexpected>" for _ in comparison[part]["unexpected"]
        ]
    outcome.update(
        retrieval_statuses=statuses,
        listed=listed,
        comparison=comparison,
        verdict=_verdict(comparison),
    )
    if comparison["equivalent"] and any(
        not listed[ROUTES[kind]]["complete"]
        or listed[ROUTES[kind]]["of_this_product"] != len(ours[kind])
        for kind in ROOTS
    ):
        outcome.update(
            error="Incomplete receiver listings",
            verdict="accepted, listings incomplete",
        )
    return outcome


def receiver_report(
    url: str,
    tier: str,
    *,
    seed: int,
    formats: list[str],
    receiver_name: str,
    authorized_disposable: bool = False,
    allow_remote: bool = False,
    patch_note: str = "",
    authorization: str | None = None,
    timeout: float = 30.0,
    upload_path: str = "/upload",
    upload_field: str = "file",
    service_factory: Callable[[], Service] = Service,
) -> dict[str, Any]:
    """Check all caller-supplied values before preparing a product."""
    _check_authorization(authorization)
    _path_only(upload_path)
    _field(upload_field)
    target = check_target(
        url,
        tier,
        authorized_disposable=authorized_disposable,
        allow_remote=allow_remote,
        patch_note=patch_note,
    )
    if not math.isfinite(timeout) or timeout <= 0:
        raise Refused("Use a finite positive timeout.")
    if not receiver_name.strip():
        raise Refused("Name the receiver and its version.")

    def public_label(text: str) -> str:
        # Restrict redaction to free text. A short token can match a digest,
        # status or format name entirely by coincidence.
        if tier == "live" and target.hostname and target.hostname in text.lower():
            return "<redacted>"
        if authorization and (
            authorization in text or authorization.split()[-1] in text
        ):
            return "<redacted>"
        return text

    report = _report(seed)
    report["receiver"] = {
        "tier": RECEIVER_TIERS[tier],
        "name": public_label(receiver_name),
        "address": recorded_address(target),
        "patch": public_label(patch_note) or None,
        "authorization_sent": False,
    }
    service = service_factory()
    for fmt in formats:
        entry: dict[str, Any] = {"tier": RECEIVER_TIERS[tier], "format": fmt}
        # A timed-out write may still be pending even if a fresh lookup returns 404.
        if report["results"] and _entry_failed(report["results"][-1]):
            entry["error"] = "Not attempted after a failed receiver check"
            report["results"].append(entry)
            continue
        receiver = None
        try:
            reviewed = reviewed_package(service, seed, fmt)
            entry["package_sha256"] = reviewed["sha256"]
            receiver = Receiver(target, authorization=authorization, timeout=timeout)
            entry.update(
                probe(
                    receiver,
                    reviewed,
                    upload_path=upload_path,
                    upload_field=upload_field,
                )
            )
        except TimeoutError:
            entry["error"] = "Probe deadline reached"
        except ResponseLimit:
            entry["error"] = "Probe response budget exhausted"
        except ComparisonLimit:
            entry["error"] = "Receiver model exceeds comparison limits"
        except Exception:
            # Protocol, input and transport exceptions may contain credentials,
            # response content or private paths. Do not copy their messages.
            entry["error"] = "Receiver check could not be completed"
        finally:
            if receiver is not None:
                entry["requests"] = receiver.log
                report["receiver"]["authorization_sent"] |= receiver.authorization_sent
        report["results"].append(entry)
    return report


def _verdict(comparison: dict[str, Any]) -> str:
    if comparison["matches"]:
        return "matches exactly"
    if comparison["equivalent"]:
        return "equivalent: only set order or explicit defaults differ"
    return "accepted, but different"


def _entry_failed(entry: dict, *, exact: bool = False) -> bool:
    wanted = "matches" if exact else "equivalent"
    return (
        "error" in entry
        or not entry.get("comparison", {}).get(wanted)
        or any(not page["complete"] for page in entry.get("listed", {}).values())
    )


def failed(report: dict[str, Any], *, exact: bool = False) -> bool:
    """Whether any route lost or changed something. ``exact`` also counts set order."""
    return not report["results"] or any(
        _entry_failed(entry, exact=exact) for entry in report["results"]
    )


def summary(report: dict[str, Any]) -> str:
    lines = [
        "| Tier | Format | Model | Identifiers | References | Semantics | Attachments | Verdict |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in report["results"]:
        comparison = entry.get("comparison")
        if not comparison:
            note = entry.get("error") or entry.get("verdict") or "no result"
            lines.append(f"| {entry['tier']} | {entry['format']} | | | | | | {note} |")
            continue
        relaxed = comparison.get("as_the_metamodel_reads", {})
        cells = [
            "matches"
            if comparison[part]["matches"]
            else ("equivalent" if relaxed.get(part) else "different")
            for part in (
                "model",
                "identifiers",
                "references",
                "semantics",
                "attachments",
            )
        ]
        cells.append(entry.get("verdict") or _verdict(comparison))
        lines.append(
            f"| {entry['tier']} | {entry['format']} | " + " | ".join(cells) + " |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = cli.add_subparsers(dest="command", required=True)

    def common(command: argparse.ArgumentParser) -> None:
        command.add_argument("--seed", type=int, default=20261218)
        command.add_argument(
            "--format",
            action="append",
            choices=["aasx-json", "aasx-xml"],
            dest="formats",
        )
        command.add_argument(
            "--exact",
            action="store_true",
            help="Fail also when only the order of a set or a written default differs.",
        )
        command.add_argument(
            "--out", help="Write the JSON report here instead of printing it."
        )

    common(
        commands.add_parser(
            "local", help="Studio's own reader and BaSyx Python. No network."
        )
    )
    remote = commands.add_parser("receiver", help="A named receiver. Opt-in.")
    common(remote)
    remote.add_argument("--url", required=True)
    remote.add_argument("--tier", required=True, choices=sorted(RECEIVER_TIERS))
    remote.add_argument(
        "--receiver", required=True, help="Image and digest, or product and version."
    )
    remote.add_argument("--authorized-disposable", action="store_true")
    remote.add_argument("--allow-remote", action="store_true")
    remote.add_argument("--patch-note", default="")
    remote.add_argument(
        "--authorization-env",
        help="Name of an environment variable that holds the Authorization header. "
        "The value is never written to the report.",
    )
    remote.add_argument("--timeout", type=float, default=30.0)
    remote.add_argument("--upload-path", default="/upload")
    remote.add_argument("--upload-field", default="file")
    args = cli.parse_args(argv)
    formats = args.formats or (
        ["aasx-json", "aasx-xml"] if args.command == "local" else ["aasx-json"]
    )

    if args.command == "local":
        report = local(args.seed, formats)
    else:
        authorization = None
        if args.authorization_env is not None:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.authorization_env):
                print("Give a valid authorization variable name.", file=sys.stderr)
                return 2
            authorization = os.environ.get(args.authorization_env)
            if not authorization:
                print("The authorization variable is not set.", file=sys.stderr)
                return 2
            try:
                _check_authorization(authorization)
            except Refused:
                print("Invalid value in " + args.authorization_env, file=sys.stderr)
                return 2
        try:
            report = receiver_report(
                args.url,
                args.tier,
                seed=args.seed,
                formats=formats,
                receiver_name=args.receiver,
                authorized_disposable=args.authorized_disposable,
                allow_remote=args.allow_remote,
                patch_note=args.patch_note,
                authorization=authorization,
                timeout=args.timeout,
                upload_path=args.upload_path,
                upload_field=args.upload_field,
            )
        except Refused as error:
            print(f"Not started: {error}", file=sys.stderr)
            return 2
        except Exception:
            print("Unable to prepare receiver check.", file=sys.stderr)
            return 1
    text = json.dumps(report, indent=1) + "\n"
    print(summary(report), file=sys.stderr)
    try:
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
            sys.stdout.flush()
    except OSError:
        # A local output error cannot undo a receiver write.
        print(
            "Could not write the report. Discard any partial output.", file=sys.stderr
        )
        if args.command == "receiver":
            print("Inspect the disposable receiver before retrying.", file=sys.stderr)
        return 1
    return 1 if failed(report, exact=args.exact) else 0


if __name__ == "__main__":
    raise SystemExit(main())
