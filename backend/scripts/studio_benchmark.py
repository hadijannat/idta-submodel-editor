# SPDX-License-Identifier: MPL-2.0
"""
Repeatable timing of Supplier Studio's service, with a check of every result.

The workloads go through the HTTP interface of the service in this process:
no server, no network and no external system. The same seed gives the same
fictional product and buyer terms. A hand-over includes a timestamp, so its
archive bytes may change.

Run one checkout::

    PYTHONPATH=backend python backend/scripts/studio_benchmark.py run --out candidate.json

Compare two checkouts under matched conditions (alternating runs)::

    PYTHONPATH=backend python backend/scripts/studio_benchmark.py matched \\
        --baseline ../baseline-checkout --candidate . --rounds 3 --out matched.json

Compare saved runs, also those of ``npm run bench:studio``::

    PYTHONPATH=backend python backend/scripts/studio_benchmark.py compare \\
        --baseline baseline.json --candidate candidate.json

A timing is only reported for a workload whose result was checked. The
numbers describe this machine at this moment. See
``docs/reference/benchmarks-interoperability.md`` for scope and noise.
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import io
import json
import math
import os
import platform
import random
import re
import statistics
import subprocess
import sys
import time
import tracemalloc
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

FORMAT = 1
TIER = "local-api"
PACKAGES = (
    "fastapi",
    "starlette",
    "pydantic",
    "httpx",
    "aas-core3.0",
    "aas-core3.1",
    "basyx-python-sdk",
    "lxml",
)
PROFILES: dict[str, dict[str, Any]] = {
    # Small enough for the ordinary test run: it checks results, not speed.
    "check": {"warmups": 0, "repetitions": 1, "batch": [3], "rules": [4]},
    "standard": {"warmups": 2, "repetitions": 15, "batch": [10, 50], "rules": [8, 24]},
}
# A difference between two medians below this share is not reported as a change.
NOISE_FLOOR = 0.10
# Two runs are comparable only when all of these are the same.
SETTINGS = ("tier", "seed", "profile", "warmups", "repetitions", "rounds")
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">'
    '<rect height="{size}" width="{size}"/></svg>'
)


class CheckFailed(AssertionError):
    """A workload returned something other than the expected result."""


def expect(condition: object, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


# --------------------------------------------------------------------------
# Fictional input
# --------------------------------------------------------------------------


def elements(node: dict) -> Iterator[dict]:
    """Every element below a submodel or element, the node itself first."""
    yield node
    for key in ("submodelElements", "value", "statements"):
        children = node.get(key)
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict) and "modelType" in child:
                    yield from elements(child)


def element(submodel: dict, id_short: str) -> dict:
    return next(e for e in elements(submodel) if e.get("idShort") == id_short)


def _fill(item: dict, rng: random.Random) -> None:
    """Give a text, address or date element a fictional value."""
    kind = item.get("modelType")
    code = f"{item['idShort'][:2].upper()}-{rng.randrange(10**8):08d}"
    if kind == "MultiLanguageProperty":
        item["value"] = [{"language": "en", "text": f"Example {code}"}]
    elif kind == "Property":
        value_type = item.get("valueType")
        if value_type == "xs:string":
            item["value"] = code
        elif value_type == "xs:anyURI":
            item["value"] = f"https://example.com/benchmark/{code}"
        elif value_type == "xs:date":
            item["value"] = (
                f"2026-{1 + rng.randrange(12):02d}-{1 + rng.randrange(28):02d}"
            )


def synthetic_product(
    quick_start: dict, seed: int, index: int, *, logo: bool = False
) -> dict:
    """
    A fictional product from the Digital Nameplate quick start.

    New shell, asset and submodel identifiers use ``urn:example:benchmark:``.
    Keep the template’s original semantic identifiers and concept descriptions.
    """
    rng = random.Random(f"{seed}:{index}")
    key = f"{seed}:{index:04d}"
    environment = copy.deepcopy(quick_start["environment"])
    shell = environment["assetAdministrationShells"][0]
    submodel = environment["submodels"][0]
    shell["id"] = f"urn:example:benchmark:shell:{key}"
    shell["assetInformation"]["globalAssetId"] = f"urn:example:benchmark:asset:{key}"
    submodel["id"] = f"urn:example:benchmark:submodel:{key}"
    shell["submodels"][0]["keys"][0]["value"] = submodel["id"]
    submodel["kind"] = "Instance"
    submodel["submodelElements"].remove(element(submodel, "Markings"))
    for item in elements(submodel):
        item.pop("qualifiers", None)
        if item is not submodel:
            _fill(item, rng)
    element(submodel, "PostalCode")["value"] = "07743"
    element(submodel, "CountryCode")["value"] = "DE"
    element(submodel, "CountryOfOrigin")["value"] = "DE"
    files = []
    if logo:
        content = SVG.format(size=2 + rng.randrange(30)).encode()
        part = {
            "path": "/aasx/files/logo.svg",
            "media": "image/svg+xml",
            "role": "file",
            "size": len(content),
            "sha256": sha256(content),
            "data": base64.b64encode(content).decode(),
        }
        element(submodel, "CompanyLogo").update(
            value=part["path"], contentType=part["media"]
        )
        files.append(part)
    return {
        "label": f"Fictional motor {index:04d}",
        "environment": environment,
        "files": files,
    }


def basic_request(fmt: str = "aasx-json", *require: str) -> dict:
    return {
        "schemaVersion": 1,
        "name": "Fictional buyer",
        "version": "1",
        "template": "any",
        "target": "3.1",
        "format": fmt,
        "languages": [],
        "require": list(require),
    }


def field_rules(product: dict, fields: dict, count: int) -> list[dict]:
    """
    Up to ``count`` rules that the product meets, one per field.

    A buyer request takes one rule per field, so the number of rules is
    limited by the fields the fictional product fills.
    """
    submodel = product["environment"]["submodels"][0]
    rules: list[dict] = []
    for row in fields["fields"]:
        name = row["field"]
        if row.get("unavailableReason") is not None or "[" in name:
            continue
        found = [e for e in elements(submodel) if e.get("idShort") == row["idShort"]]
        if len(found) != 1 or found[0].get("value") in (None, "", []):
            continue
        value = found[0]["value"]
        operators = row["operators"]
        if isinstance(value, str) and "equals" in operators and len(rules) % 3 == 0:
            operator, values = "equals", [value]
        elif isinstance(value, str) and "oneOf" in operators and len(rules) % 3 == 1:
            operator, values = "oneOf", [value, "ZZ-00000000"]
        elif "present" in operators:
            operator, values = "present", []
        else:
            continue
        rules.append(
            {
                "field": name,
                "operator": operator,
                "values": values,
                "severity": "required",
                "scope": "every",
                "note": "",
            }
        )
    return rules[:count]


def field_request(fields: dict, rules: list[dict]) -> dict:
    return {
        "schemaVersion": 2,
        "name": "Fictional buyer",
        "version": "2026.1",
        "target": "3.1",
        "format": "aasx-json",
        "template": "any",
        "languages": [],
        "require": ["reader"],
        "guides": [
            {
                "guide": fields["guide"],
                "version": fields["version"],
                "releaseHash": fields["releaseHash"],
                "rules": rules,
            }
        ],
    }


# --------------------------------------------------------------------------
# Workloads
# --------------------------------------------------------------------------


class Service:
    """The actual HTTP routes, without global startup or shutdown of unrelated tools."""

    def __init__(self) -> None:
        from app.main import app
        from fastapi.testclient import TestClient
        from starlette.routing import Router

        # A TestClient context owns one portal. Keep its lifespan local to the
        # measurement so it cannot reset the host application's tool registry.
        lifecycle = Router()

        async def local(scope, receive, send):
            target = lifecycle if scope["type"] == "lifespan" else app
            await target(scope, receive, send)

        self.client = TestClient(local)

    def get(self, path: str, **params: str) -> Any:
        url = path if path == "/health" else "/api/studio" + path
        response = self.client.get(url, params=params)
        expect(response.status_code == 200, f"GET {path}: {response.status_code}")
        return response

    def post(self, path: str, body: dict, **params: str) -> dict:
        response = self.client.post("/api/studio" + path, json=body, params=params)
        expect(response.status_code == 200, f"POST {path}: {response.status_code}")
        return response.json()

    def upload(self, path: str, files: dict, **params: str) -> dict:
        response = self.client.post("/api/studio" + path, files=files, params=params)
        expect(response.status_code == 200, f"POST {path}: {response.status_code}")
        return response.json()


def _ready(report: dict, what: str) -> None:
    errors = [i for i in report.get("issues", []) if i.get("severity") == "error"]
    expect(report.get("ready") is True and not errors, f"{what} is not ready")


def _same_files(sent: list[dict], returned: list[dict], what: str) -> None:
    def facts(parts: list[dict]) -> list[tuple]:
        result = []
        for part in parts:
            data = base64.b64decode(part["data"], validate=True)
            expect(
                sha256(data) == part["sha256"] and len(data) == part["size"],
                f"{what}: attachments differ",
            )
            result.append((part["path"], part["media"], part["sha256"]))
        return sorted(result)

    expect(facts(sent) == facts(returned), f"{what}: attachments differ")


@dataclass(frozen=True)
class Operation:
    """Only work is timed. The checker reduces a fresh result to reproducible facts."""

    work: Callable[[], Any]
    check: Callable[[Any], dict]

    def __call__(self) -> dict:
        return self.check(self.work())


Workload = tuple[str, dict[str, Any], Operation]


def _read(service: Service, path: str, key: str, **params: str) -> Operation:
    previous = None

    def check(response) -> dict:
        nonlocal previous
        data = response.json()
        values = data if not key else data[key]
        expect(values, "empty service response")
        if not key:
            expect("02006" in values, "missing Digital Nameplate quick start")
        digest = sha256(response.content)
        expect(previous is None or previous == digest, "response bytes changed")
        previous = digest
        return {
            "bytes": len(response.content),
            "sha256": digest,
            key or "templates": len(values),
        }

    return Operation(lambda: service.get(path, **params), check)


def _review(service: Service, product: dict, request: dict) -> Operation:
    payload = product | {"buyer": request}

    def check(report: dict) -> dict:
        _ready(report, "the product")
        package = base64.b64decode(report["data"], validate=True)
        expect(sha256(package) == report["sha256"], "the reported digest is wrong")
        facts = {"sha256": report["sha256"], "bytes": len(package)}
        if "reader" in request["require"]:
            second = report["reader"]
            expect(
                second.get("status") == "passed"
                and second.get("modelMatches") is True
                and second.get("identifiersMatch") is True
                and second.get("attachmentsMatch") is True,
                "the independent reader did not confirm the package",
            )
            facts["identifiables"] = second.get("identifiables")
        else:
            expect(report.get("roundtrip") is True, "the package was not reopened")
            # Warnings are allowed, but do not compare a warning with a clean read.
            status = report.get("reader", {}).get("status")
            expect(
                status in ("passed", "different", "unreadable"),
                "missing or unknown reader outcome",
            )
            facts["reader_status"] = status
        return facts

    return Operation(lambda: service.post("/review", payload), check)


def _batch(service: Service, rows: list[dict]) -> Operation:
    payload = {"rows": rows, "otherIds": []}

    def check(report: dict) -> dict:
        expect(
            report["count"] == len(rows) == len(report["products"]),
            "the batch lost products",
        )
        products = report["products"]
        for entry in products:
            _ready(entry["report"], "a batch product")
        archive = base64.b64decode(report["data"], validate=True)
        expect(sha256(archive) == report["sha256"], "the batch digest is wrong")
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            names = bundle.namelist()
            expect("manifest.json" in names, "missing batch manifest")
            manifest = json.loads(bundle.read("manifest.json"))
            expect(
                canonical(manifest["products"]) == canonical(products),
                "the batch manifest differs",
            )
            expected = {p["file"] for p in products}
            expect(
                len(names) == len(rows) + 1
                and len(expected) == len(rows)
                and set(names) == expected | {"manifest.json"},
                "the batch archive is incomplete",
            )
            for entry, row in zip(products, rows, strict=True):
                expect(entry["label"] == row["label"], "the batch order changed")
                expect(
                    sha256(bundle.read(entry["file"])) == entry["report"]["sha256"],
                    "a batch package differs",
                )
        return {
            "products": len(rows),
            "sha256": sha256(canonical([p["report"]["sha256"] for p in products])),
        }

    return Operation(lambda: service.post("/review", payload, kind="batch"), check)


def _delivery(issued: dict, expected: str, reader: dict) -> dict:
    archive = base64.b64decode(issued["data"], validate=True)
    expect(sha256(archive) == issued["sha256"], "the hand-over digest is wrong")
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        # A lookup by name alone would silently take the last duplicate.
        expect(
            sorted(bundle.namelist())
            == ["Review.txt", "buyer.request.json", "checks.json", "product.aasx"],
            "the hand-over members differ",
        )
        product = bundle.read("product.aasx")
        terms = json.loads(bundle.read("buyer.request.json"))
    expect(
        sha256(product) == expected == issued.get("fileSha256"),
        "the handed-over product differs",
    )
    expect(canonical(terms) == canonical(reader), "the handed-over request differs")
    # checkedAt changes the compressed length of the receipt, even for
    # identical product bytes. Only the product and terms are repeatable.
    return {"fileSha256": sha256(product), "requestSha256": sha256(canonical(terms))}


def workloads(
    service: Service,
    seed: int,
    profile: dict[str, Any],
    *,
    only: list[str] | None = None,
    failures: dict[str, dict] | None = None,
) -> list[Workload]:
    """Prepare only the selected operations, sharing their inputs within this run."""
    result: list[Workload] = []
    reader = basic_request("aasx-json", "reader")

    def add(name: str, sizes: dict, prepare: Callable[[], Operation]) -> None:
        if only and name not in only:
            return
        try:
            op = prepare()
        except Exception as error:
            if failures is None:
                raise
            failures[name] = _failed_record(error, sizes)
        else:
            result.append((name, sizes, op))

    @cache
    def template() -> dict:
        return service.get("/templates", guides="v2").json()["02006"]

    @cache
    def product(index: int) -> dict:
        return synthetic_product(template(), seed, index, logo=index == 2)

    def health(response) -> dict:
        data = response.json()
        expect(data.get("status") == "healthy", "unhealthy service")
        return {"status": data["status"]}

    add("health", {}, lambda: Operation(lambda: service.get("/health"), health))
    add("quick-starts", {}, lambda: _read(service, "/templates", "", guides="v2"))
    add("catalogue", {}, lambda: _read(service, "/catalogue", "entries"))
    add(
        "requirement-fields",
        {"guide": "02006"},
        lambda: _read(service, "/requirements/fields/02006", "fields"),
    )
    add(
        "review-product",
        {"format": "aasx-json", "reader_required": False, "files": 0},
        lambda: _review(service, product(1), basic_request()),
    )
    add(
        "review-product-reader",
        {"format": "aasx-json", "reader_required": True, "files": 1},
        lambda: _review(service, product(2), reader),
    )
    add(
        "review-product-xml",
        {"format": "aasx-xml", "reader_required": True, "files": 1},
        lambda: _review(service, product(2), basic_request("aasx-xml", "reader")),
    )

    @cache
    def request(count: int) -> dict:
        fields = service.get("/requirements/fields/02006").json()
        rules = field_rules(product(1), fields, count)
        expect(len(rules) == count, "the requested rule count cannot be prepared")
        return field_request(fields, rules)

    def validate(count: int) -> Operation:
        terms = request(count)
        expected = canonical(terms)

        def check(stored: dict) -> dict:
            actual = canonical(stored)
            expect(actual == expected, "the validated buyer request differs")
            return {"sha256": sha256(actual)}

        return Operation(lambda: service.post("/requirements/validate", terms), check)

    def evaluate(count: int) -> Operation:
        terms = request(count)
        accepted = product(1) | {"buyer": terms}
        other = product(3) | {"buyer": terms}
        refused = service.post("/review", other)
        expect(
            refused.get("ready") is False
            and any(r["passed"] is False for r in refused["requirements"][0]["rules"]),
            "a product that breaks a field rule was accepted",
        )

        def check(report: dict) -> dict:
            _ready(report, "the product under field rules")
            outcome = report["requirements"][0]["rules"]
            expect(
                len(outcome) == count
                and all(r["passed"] is True for r in outcome)
                and [r["field"] for r in outcome]
                == [r["field"] for r in terms["guides"][0]["rules"]],
                "a field rule that the product meets was not met",
            )
            return {"sha256": report["sha256"], "rules": len(outcome)}

        return Operation(lambda: service.post("/review", accepted), check)

    for count in profile["rules"]:
        add(
            f"requirements-validate-{count}",
            {"rules": count},
            lambda n=count: validate(n),
        )
        add(
            f"requirements-evaluate-{count}",
            {"rules": count},
            lambda n=count: evaluate(n),
        )

    def batch(count: int) -> Operation:
        return _batch(
            service,
            [
                synthetic_product(template(), seed, 100 + i) | {"buyer": reader}
                for i in range(count)
            ],
        )

    for count in profile["batch"]:
        add(f"review-batch-{count}", {"products": count}, lambda n=count: batch(n))

    @cache
    def reviewed() -> tuple[bytes, dict]:
        payload = product(2) | {"buyer": reader}
        first = service.post("/review", payload)
        _ready(first, "the product to hand over")
        package = base64.b64decode(first["data"], validate=True)
        expect(sha256(package) == first["sha256"], "the reported digest is wrong")
        return package, payload | {"expectedSha256": first["sha256"]}

    def deliver() -> Operation:
        _, release = reviewed()
        return Operation(
            lambda: service.post("/review", release, kind="delivery"),
            lambda issued: _delivery(issued, release["expectedSha256"], reader),
        )

    @cache
    def handover() -> bytes:
        op = deliver()
        issued = op.work()
        op.check(issued)
        return base64.b64decode(issued["data"], validate=True)

    def reopen(delivery: bool) -> Operation:
        data = handover() if delivery else reviewed()[0]
        files = {"file": ("handoff.zip" if delivery else "product.aasx", data)}
        params = (
            {"purpose": "delivery", "buyerSchema": "2"}
            if delivery
            else {"purpose": "open"}
        )
        original = product(2)
        model = canonical(original["environment"])

        def check(opened: dict) -> dict:
            reopened = canonical(opened["environment"])
            expect(
                reopened == model,
                "the model in the hand-over differs from the reviewed one"
                if delivery
                else "the reopened model differs from the reviewed one",
            )
            _same_files(
                original["files"],
                opened["files"],
                "reopened hand-over" if delivery else "reopened package",
            )
            if delivery:
                # Dict equality alone treats schemaVersion true and 1 as equal.
                expect(
                    canonical(opened["delivery"]["buyer"]) == canonical(reader),
                    "the hand-over terms differ",
                )
            return {
                "sha256": sha256(reopened),
                "fileSha256": opened["files"][0]["sha256"],
            }

        return Operation(lambda: service.upload("/open", files, **params), check)

    def inspect() -> Operation:
        bundle = handover()
        expected = reviewed()[1]["expectedSha256"]
        original = json.dumps(reader, indent=2, sort_keys=True).encode()
        files = {
            "original": ("request.json", original),
            "file": ("handoff.zip", bundle),
        }
        stricter = json.dumps(basic_request("aasx-xml", "reader")).encode()
        mismatch = service.upload(
            "/inspect", files | {"original": ("request.json", stricter)}
        )
        expect(
            mismatch.get("passed") is False,
            "incoming inspection passed a hand-over against other terms",
        )

        def check(receipt: dict) -> dict:
            expect(
                receipt.get("passed") is True
                and receipt.get("requestMatch") == "matched",
                "incoming inspection did not pass a hand-over that matches its request",
            )
            expect(receipt["sha256"] == expected, "inspection saw another product")
            expect(receipt["original"]["sha256"] == sha256(original), "wrong original")
            return {
                "sha256": receipt["sha256"],
                "requestMatch": receipt["requestMatch"],
            }

        return Operation(lambda: service.upload("/inspect", files), check)

    add("deliver", {"format": "aasx-json", "files": 1}, deliver)
    add("open-aasx", {"format": "aasx-json", "files": 1}, lambda: reopen(False))
    add("open-delivery", {"format": "aasx-json", "files": 1}, lambda: reopen(True))
    add("inspect", {"format": "aasx-json", "files": 1}, inspect)
    return result


# --------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------


def percentile(samples: list[float], share: float) -> float:
    """Nearest-rank percentile. With fewer than 20 samples p95 is the maximum."""
    ordered = sorted(samples)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def summarise(samples: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(percentile(samples, 0.95), 3),
        "min_ms": round(min(samples), 3),
        "max_ms": round(max(samples), 3),
        "mean_ms": round(statistics.fmean(samples), 3),
        "stdev_ms": round(statistics.stdev(samples), 3) if len(samples) > 1 else 0.0,
    }


def _message(error: Exception) -> str:
    """Keep local check reasons. Imported exceptions may contain paths or user data."""
    if isinstance(error, CheckFailed):
        message = str(error)
        if all(c.isprintable() for c in message) and not any(
            c in message for c in "/\\@"
        ):
            return f"CheckFailed: {message[:240]}"
    if isinstance(error, ImportError):
        return "ImportError: a dependency could not be loaded"
    if isinstance(error, OSError):
        return "OSError: local resource unavailable"
    return "Could not complete the local operation"


def _failed_record(error: Exception, sizes: dict) -> dict:
    return {
        "checked": False,
        "sizes": sizes,
        "samples_ms": [],
        "results": [],
        "failure_count": 1,
        "errors": [_message(error)],
    }


def measure(
    run: Operation | Callable[[], dict], warmups: int, repetitions: int, memory: bool
) -> dict[str, Any]:
    """Retain checked samples before a failure, but summarize only a complete run."""

    def require_untraced() -> None:
        # Tracing is global. Never reset or stop a caller's profiler.
        expect(not tracemalloc.is_tracing(), "memory tracing is already active")

    operation = (
        run if isinstance(run, Operation) else Operation(run, lambda result: result)
    )
    record: dict[str, Any] = {"samples_ms": [], "errors": []}
    facts: list[dict] = []
    try:
        for _ in range(warmups):
            require_untraced()
            operation()
        for _ in range(repetitions):
            require_untraced()
            started = time.perf_counter_ns()
            answer = operation.work()
            elapsed = time.perf_counter_ns() - started
            require_untraced()
            facts.append(operation.check(answer))
            record["samples_ms"].append(round(elapsed / 1e6, 3))
            del answer
        if memory:
            require_untraced()
            tracemalloc.start()
            try:
                answer = operation.work()
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            operation.check(answer)
            record["python_peak_bytes"] = peak
    except Exception as error:
        record["errors"].append(_message(error))
    record["checked"] = not record["errors"] and len(facts) == repetitions
    record["failure_count"] = len(record["errors"])
    record["results"] = facts
    if record["checked"]:
        record.update(summarise(record["samples_ms"]))
    if facts:
        record["result"] = facts[0]
        record["stable"] = all(canonical(f) == canonical(facts[0]) for f in facts)
    return record


def _git(tree: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(tree), *args], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _first_line(path: str, prefix: str) -> str | None:
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith(prefix):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def _hardware() -> tuple[str | None, int | None]:
    """Return a model and physical RAM in bytes when the OS exposes them."""
    if sys.platform == "darwin":

        def sysctl(key: str) -> str | None:
            try:
                r = subprocess.run(
                    ["/usr/sbin/sysctl", "-n", key],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                return r.stdout.strip() if r.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                return None

        size = sysctl("hw.memsize")
        total = int(size) if size and size.isdecimal() else None
        return sysctl("machdep.cpu.brand_string"), total
    size = _first_line("/proc/meminfo", "MemTotal")
    total = int(size.split()[0]) * 1024 if size and size.endswith(" kB") else None
    return _first_line("/proc/cpuinfo", "model name") or None, total


def _max_rss() -> int | None:
    if sys.platform not in ("darwin", "linux"):
        return None
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def environment_facts(tree: Path) -> dict[str, Any]:
    """Versions, hardware and commit. No host name, user name or path."""
    from importlib import metadata

    def version(name: str) -> str | None:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None

    # Only the checkout itself has a commit: a copy without history, or a
    # folder inside some other repository, has none that describes it.
    top = _git(tree, "rev-parse", "--show-toplevel")
    checkout = top is not None and Path(top).resolve() == tree.resolve()
    status = (
        _git(tree, "status", "--porcelain", "--untracked-files=no")
        if checkout
        else None
    )
    cpu, memory = _hardware()
    return {
        "commit": _git(tree, "rev-parse", "HEAD") if checkout else None,
        "uncommitted_changes": None if status is None else bool(status),
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "memory_total": memory,
        "packages": {name: version(name) for name in PACKAGES},
    }


def run(
    profile_name: str = "standard",
    seed: int = 20261218,
    *,
    warmups: int | None = None,
    repetitions: int | None = None,
    only: list[str] | None = None,
    memory: bool = True,
    tree: Path | None = None,
) -> dict[str, Any]:
    """Measure every workload of the service importable in this process."""
    profile = dict(PROFILES[profile_name])
    if warmups is not None:
        profile["warmups"] = warmups
    if repetitions is not None:
        profile["repetitions"] = repetitions
    expect(profile["warmups"] >= 0, "warm-ups cannot be negative")
    expect(0 <= seed < 2**32, "seed must fit an unsigned 32-bit integer")
    expect(profile["repetitions"] >= 1, "at least one repetition is needed")
    tree = tree or Path(__file__).resolve().parents[2]
    report: dict[str, Any] = {
        "studioBenchmark": FORMAT,
        "tier": TIER,
        "profile": profile_name,
        "memory_tracing": memory,
        "seed": seed,
        "warmups": profile["warmups"],
        "repetitions": profile["repetitions"],
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": environment_facts(tree),
        "workloads": {},
        "errors": [],
    }
    try:
        service = Service()
        with service.client:
            failed: dict[str, dict] = {}
            prepared = workloads(service, seed, profile, only=only, failures=failed)
            report["workloads"].update(failed)
            for name, sizes, operation in prepared:
                record = measure(
                    operation, profile["warmups"], profile["repetitions"], memory
                )
                record["sizes"] = sizes
                report["workloads"][name] = record
    except Exception as error:
        report["errors"].append(_message(error))
    for name, record in report["workloads"].items():
        report["errors"].extend(f"{name}: {message}" for message in record["errors"])
    if only and set(only) - report["workloads"].keys():
        report["errors"].append("Unknown workload selection")
    elif not report["workloads"] and not report["errors"]:
        report["errors"].append("No workload was measured")
    report["failure_count"] = len(report["errors"])
    report["max_rss"] = _max_rss()
    return report


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


def _tracing(report: dict) -> bool | None:
    """Infer the mode for old reports and reject missing or inconsistent peaks."""
    mode = report.get("memory_tracing", False)
    if type(mode) is not bool or (report["tier"] == "unit" and mode):
        return None
    known = "memory_tracing" in report or report["tier"] == "unit"
    for record in report["workloads"].values():
        if not record.get("checked"):
            continue
        peak = record.get("python_peak_bytes")
        traced = "python_peak_bytes" in record
        if traced and (type(peak) is not int or peak < 0):
            return None
        if known and traced != mode:
            return None
        known, mode = True, traced
    return mode


def _settings(report: dict, *, source: bool) -> dict:
    """Compare revisions between sides, but never mix them within one side."""
    environment = report["environment"].copy()
    if not source:
        for key in ("commit", "uncommitted_changes"):
            environment.pop(key, None)
    return {
        "studioBenchmark": report["studioBenchmark"],
        **{key: report[key] for key in SETTINGS if key != "rounds"},
        "rounds": report.get("rounds", 1),
        "memory_tracing": _tracing(report),
        "environment": environment,
    }


def _valid_environment(env: dict, tier: str) -> bool:
    """Only accept the flat machine facts and pinned package names we record."""

    def label(value: Any) -> bool:
        return (
            isinstance(value, str)
            and len(value) <= 256
            and value.isprintable()
            and not any(c in value for c in "/\\")
        )

    def version(value: Any) -> bool:
        return isinstance(value, str) and bool(
            re.fullmatch(r"[a-zA-Z0-9_.+!-]{1,96}", value)
        )

    commit = env["commit"]
    if commit is not None and not (
        isinstance(commit, str)
        and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit)
    ):
        return False
    if (
        env["uncommitted_changes"] is not None
        and type(env["uncommitted_changes"]) is not bool
    ):
        return False
    if not all(label(env[k]) for k in ("system", "release", "machine")):
        return False
    if env["cpu"] is not None and not label(env["cpu"]):
        return False
    for key in ("logical_cpus", "memory_total"):
        if env[key] is not None and (type(env[key]) is not int or env[key] < 0):
            return False
    if tier == "unit":
        return version(env["node"]) and version(env["v8"])
    packages = env["packages"]
    return (
        version(env["python"])
        and label(env["implementation"])
        and isinstance(packages, dict)
        and packages.keys() == set(PACKAGES)
        and all(value is None or version(value) for value in packages.values())
    )


def _valid_settings(report: dict) -> bool:
    runtime = {
        TIER: {"python", "implementation", "packages"},
        "unit": {"node", "v8"},
    }
    hardware = {"system", "release", "machine", "cpu", "logical_cpus", "memory_total"}
    return (
        type(report["studioBenchmark"]) is int
        and report["studioBenchmark"] == FORMAT
        and report["tier"] in runtime
        and _tracing(report) is not None
        and report["profile"] in PROFILES
        and (hardware | runtime[report["tier"]] | {"commit", "uncommitted_changes"})
        == report["environment"].keys()
        and _valid_environment(report["environment"], report["tier"])
        and all(type(report[key]) is int for key in ("seed", "warmups", "repetitions"))
        and 0 <= report["seed"] < 2**32
        and report["warmups"] >= 0
        and report["repetitions"] > 0
        and type(report.get("rounds", 1)) is int
        and report.get("rounds", 1) > 0
    )


def _complete(record: dict, report: dict) -> bool:
    samples = record["samples_ms"]
    rounds = report.get("rounds", 1)
    return (
        record["checked"] is True
        and not record["errors"]
        and not record.get("failure_count")
        and isinstance(record.get("sizes"), dict)
        and isinstance(record.get("result"), dict)
        and bool(record["result"])
        and record.get("rounds", 1) == rounds
        and len(samples) == rounds * report["repetitions"] > 0
        and all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in samples)
        and isinstance(record.get("results"), list)
        and len(record["results"]) == len(samples)
    )


def _stable(record: dict) -> bool:
    return record.get("stable") is True and all(
        canonical(result) == canonical(record["result"]) for result in record["results"]
    )


def _spread(samples: list[float]) -> float:
    median = statistics.median(samples)
    return 3 * statistics.median(abs(sample - median) for sample in samples) / median


def compare(baseline: dict, candidate: dict) -> dict[str, Any]:
    """Recompute statistics from complete samples. Never trust a saved summary."""
    left, right = (_settings(side, source=False) for side in (baseline, candidate))
    matched = left == right and _valid_settings(baseline) and _valid_settings(candidate)
    errors = baseline["errors"] + candidate["errors"]
    rows = []
    for name in sorted(set(baseline["workloads"]) | set(candidate["workloads"])):
        before = baseline["workloads"].get(name)
        after = candidate["workloads"].get(name)
        row: dict[str, Any] = {"workload": name}
        rows.append(row)
        if not before or not after:
            row["verdict"] = "only in " + ("baseline" if before else "candidate")
            continue
        if not (_complete(before, baseline) and _complete(after, candidate)):
            row["verdict"] = "not compared: a check failed"
            row["errors"] = before["errors"] + after["errors"]
            continue
        xs, ys = before["samples_ms"], after["samples_ms"]
        row.update(
            samples=[len(xs), len(ys)],
            same_result=_stable(before)
            and _stable(after)
            and canonical(before["result"]) == canonical(after["result"]),
        )
        if canonical(before["sizes"]) != canonical(after["sizes"]):
            row["verdict"] = "not compared: the sizes differ"
        elif not matched or errors:
            row["verdict"] = "not compared: incompatible or incomplete runs"
        else:
            a, b = statistics.median(xs), statistics.median(ys)
            noise = max(NOISE_FLOOR, _spread(xs), _spread(ys))
            row.update(
                baseline_median_ms=a,
                candidate_median_ms=b,
                baseline_p95_ms=percentile(xs, 0.95),
                candidate_p95_ms=percentile(ys, 0.95),
                ratio=round(b / a, 3),
                noise=round(noise, 3),
            )
            if max(a, b) / min(a, b) <= 1 + noise:
                row["verdict"] = "within noise"
            else:
                row["verdict"] = "slower" if b > a else "faster"
    return {
        "studioBenchmarkComparison": FORMAT,
        "matched_settings": matched,
        "errors": errors,
        "baseline": _settings(baseline, source=True),
        "candidate": _settings(candidate, source=True),
        "rows": rows,
    }


def conclusive(comparison: dict) -> bool:
    """Require the same work with matching conditions and stable, equal facts."""
    if not comparison["matched_settings"]:
        print(
            "The two sides were not measured with the same settings ("
            + ", ".join((*SETTINGS, "memory tracing", "environment"))
            + "). The table is not a comparison.",
            file=sys.stderr,
        )
        return False
    return (
        bool(comparison["rows"])
        and not comparison["errors"]
        and all("ratio" in row and row["same_result"] for row in comparison["rows"])
    )


def _maximum(records: list[dict], key: str) -> int | None:
    return max((r[key] for r in records if r.get(key) is not None), default=None)


def merge(rounds: list[dict]) -> dict:
    """Pool single-round reports. A missing or failed round cannot yield a timing."""
    expect(rounds, "at least one round is required")
    first = rounds[0]
    settings = _settings(first, source=True)
    errors = [message for run in rounds for message in run["errors"]]
    if any(
        run.get("failure_count", len(run["errors"])) != len(run["errors"])
        for run in rounds
    ):
        errors.append("Inconsistent failure count")
    compatible = all(
        _valid_settings(run)
        and run.get("rounds", 1) == 1
        and _settings(run, source=True) == settings
        for run in rounds
    )
    if not compatible:
        errors.append(
            "Invalid or mixed settings, source or environment within one side"
        )
    merged = {
        **settings,
        "rounds": len(rounds),
        "workloads": {},
        "errors": errors,
        "started": first.get("started"),
    }
    if "max_rss" in first:
        merged["max_rss"] = _maximum(rounds, "max_rss")
    names = sorted(set().union(*(run["workloads"] for run in rounds)))
    for name in names:
        present = [
            (run["workloads"][name], run) for run in rounds if name in run["workloads"]
        ]
        records = [record for record, _ in present]
        initial = records[0]
        samples = [v for record in records for v in record["samples_ms"]]
        failures = [message for record in records for message in record["errors"]]
        if len(present) != len(rounds):
            failures.append("a round is missing")
        if any(
            canonical(record.get("sizes")) != canonical(initial.get("sizes"))
            for record in records
        ):
            failures.append("the sizes differ between rounds")
        if not failures and not all(_complete(record, run) for record, run in present):
            failures.append("invalid or incomplete measurement")
        for reason in failures:
            if f"{name}: {reason}" not in errors:
                errors.append(f"{name}: {reason}")
        pooled = {
            "samples_ms": samples,
            "sizes": initial.get("sizes"),
            "errors": failures,
            "failure_count": len(failures),
            "checked": compatible and not failures,
            "rounds": len(records),
            "result": initial.get("result"),
            "stable": not failures
            and all(
                _stable(record)
                and canonical(record["result"]) == canonical(initial["result"])
                for record in records
            ),
        }
        pooled["results"] = [v for r in records for v in r.get("results", [])]
        if pooled["checked"]:
            peak = _maximum(records, "python_peak_bytes")
            if peak is not None:
                pooled["python_peak_bytes"] = peak
            pooled.update(summarise(samples))
        merged["workloads"][name] = pooled
    if not names:
        errors.append("No workload was measured")
    merged["failure_count"] = len(errors)
    return merged


def table(comparison: dict) -> str:
    lines = [
        "| Workload | Baseline median (ms) | Candidate median (ms) | Ratio | Noise | Verdict | Same result |",
        "| --- | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for row in comparison["rows"]:
        if "ratio" in row:
            lines.append(
                f"| {row['workload']} | {round(row['baseline_median_ms'], 6)} | "
                f"{round(row['candidate_median_ms'], 6)} | {row['ratio']} | {row['noise']} | "
                f"{row['verdict']} | {'yes' if row['same_result'] else 'no'} |"
            )
        else:
            lines.append(f"| {row['workload']} | | | | | {row['verdict']} | |")
    return "\n".join(lines)


def _run_in(tree: Path, arguments: list[str]) -> dict:
    """Run this file against the service of another checkout, in a new process."""
    tree = tree.resolve()
    backend = tree / "backend"
    expect((backend / "app" / "main.py").is_file(), "no service in checkout")
    environment = dict(os.environ, PYTHONPATH=str(backend))
    done = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "run",
            "--tree",
            str(tree),
            *arguments,
        ],
        cwd=backend,
        env=environment,
        capture_output=True,
        text=True,
    )
    reason = "child process failed to produce a benchmark report"
    try:
        report = json.loads(done.stdout)
    except ValueError:
        raise CheckFailed(reason) from None
    expect(
        isinstance(report, dict)
        and report.get("studioBenchmark") == FORMAT
        and isinstance(report.get("errors"), list)
        and done.returncode == int(bool(report["errors"])),
        reason,
    )
    return report


def matched(
    baseline: Path, candidate: Path, rounds: int, arguments: list[str]
) -> dict[str, Any]:
    """Alternate runs of two checkouts so that both see the same conditions."""
    runs: dict[str, list[dict]] = {"baseline": [], "candidate": []}
    expect(rounds >= 1, "at least one round is required")
    sides = [("baseline", baseline), ("candidate", candidate)]
    for turn in range(rounds):
        for side, checkout in reversed(sides) if turn % 2 else sides:
            runs[side].append(_run_in(checkout, arguments))
    before, after = merge(runs["baseline"]), merge(runs["candidate"])
    return {
        "comparison": compare(before, after),
        "baseline": before,
        "candidate": after,
    }


def _write(report: dict, out: str | None) -> None:
    text = json.dumps(report, indent=1, allow_nan=False) + "\n"
    if out:
        Path(out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = cli.add_subparsers(dest="command", required=True)

    def settings(command: argparse.ArgumentParser) -> None:
        command.add_argument("--profile", choices=sorted(PROFILES), default="standard")
        command.add_argument("--seed", type=int, default=20261218)
        command.add_argument("--warmups", type=int)
        command.add_argument("--repetitions", type=int)
        command.add_argument(
            "--only", action="append", help="A workload name. Repeatable."
        )
        command.add_argument("--no-memory", action="store_true")
        command.add_argument(
            "--out", help="Write the JSON report here instead of printing it."
        )

    one = commands.add_parser("run", help="Measure the service of one checkout.")
    settings(one)
    one.add_argument("--tree", type=Path, help=argparse.SUPPRESS)
    two = commands.add_parser("matched", help="Alternate two checkouts and compare.")
    settings(two)
    two.add_argument("--baseline", type=Path, required=True)
    two.add_argument("--candidate", type=Path, required=True)
    two.add_argument("--rounds", type=int, default=3)
    saved = commands.add_parser(
        "compare", help="Compare saved runs. Several files of one side are pooled."
    )
    saved.add_argument("--baseline", type=Path, nargs="+", required=True)
    saved.add_argument("--candidate", type=Path, nargs="+", required=True)
    saved.add_argument("--out")
    args = cli.parse_args(argv)
    try:
        return _command(args)
    except (
        CheckFailed,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
        subprocess.SubprocessError,
    ) as error:
        print(_message(error), file=sys.stderr)
        return 1


def _saved(path: Path) -> dict:
    """Keep local paths and arbitrary diagnostics out of a re-published comparison."""
    data = json.loads(path.read_text(encoding="utf-8"))
    expect(_valid_settings(data), "invalid report settings")
    # Keep the association between each failure and its copy in the run log.
    # Otherwise pooling a saved report would count a single error twice.
    message = "Saved measurement failed"
    expect(isinstance(data["errors"], list), "invalid error list")
    seen = {}
    for name, record in data["workloads"].items():
        expect(re.fullmatch(r"[a-z0-9-]{1,96}", name), "invalid workload name")
        expect(isinstance(record["errors"], list), "invalid error list")
        for error in record["errors"]:
            seen[f"{name}: {error}"] = f"{name}: {message}"
        record["errors"] = [message] * len(record["errors"])
    data["errors"] = [seen.get(error, message) for error in data["errors"]]
    return data


def _observations(run: dict) -> tuple:
    """Identify a saved round by the ordered samples of every named workload."""
    return tuple(
        (name, tuple(record["samples_ms"]))
        for name, record in sorted(run["workloads"].items())
    )


def _command(args: argparse.Namespace) -> int:
    if args.command == "compare":

        def pooled(files: list[Path]) -> dict:
            runs = [_saved(f) for f in files]
            expect(
                len({_observations(run) for run in runs}) == len(runs),
                "a saved measurement was repeated within a pool",
            )
            return merge(runs)

        comparison = compare(pooled(args.baseline), pooled(args.candidate))
        # Match all environment facts, but never republish free text from
        # imported reports. Hardware and runtime details stay in the originals.
        for side in ("baseline", "candidate"):
            env = comparison[side]["environment"]
            comparison[side]["environment"] = {
                key: env[key] for key in ("commit", "uncommitted_changes")
            }
        _write(comparison, args.out)
        print(table(comparison), file=sys.stderr)
        return 0 if conclusive(comparison) else 1
    passed = ["--profile", args.profile, "--seed", str(args.seed)]
    for flag, value in (
        ("--warmups", args.warmups),
        ("--repetitions", args.repetitions),
    ):
        if value is not None:
            passed += [flag, str(value)]
    for name in args.only or []:
        passed += ["--only", name]
    if args.no_memory:
        passed.append("--no-memory")
    if args.command == "matched":
        report = matched(args.baseline, args.candidate, args.rounds, passed)
        _write(report, args.out)
        print(table(report["comparison"]), file=sys.stderr)
        failed = report["baseline"]["errors"] or report["candidate"]["errors"]
        return 1 if failed or not conclusive(report["comparison"]) else 0
    from importlib.util import find_spec

    app = find_spec("app")
    expect(app and app.origin, "the service package is unavailable")
    tree = Path(app.origin).resolve().parents[2]
    expect(not args.tree or args.tree.resolve() == tree, "wrong service checkout")
    report = run(
        args.profile,
        args.seed,
        warmups=args.warmups,
        repetitions=args.repetitions,
        only=args.only,
        memory=not args.no_memory,
        tree=tree,
    )
    _write(report, args.out)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
