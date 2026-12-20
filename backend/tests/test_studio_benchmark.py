# SPDX-License-Identifier: MPL-2.0
"""
The benchmark checks what it times, and compares runs without overstating.

These tests run the smallest profile once. They show that every workload
returns a checked result. They say nothing about speed.
"""

from __future__ import annotations

import base64
import copy
import io
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from scripts import studio_benchmark as bench

SEED = 20261218
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def report() -> dict:
    return bench.run("check", SEED, tree=ROOT)


@pytest.fixture(scope="module")
def service() -> bench.Service:
    return bench.Service()


@pytest.fixture(scope="module")
def quick_start(service) -> dict:
    return service.get("/templates", guides="v2").json()["02006"]


def test_every_workload_is_checked_and_none_fails(report):
    assert report["errors"] == []
    assert report["failure_count"] == 0
    assert list(report["workloads"]) == [
        "health",
        "quick-starts",
        "catalogue",
        "requirement-fields",
        "review-product",
        "review-product-reader",
        "review-product-xml",
        "requirements-validate-4",
        "requirements-evaluate-4",
        "review-batch-3",
        "deliver",
        "open-aasx",
        "open-delivery",
        "inspect",
    ]
    for name, record in report["workloads"].items():
        assert record["checked"] is True, name
        assert record["stable"] is True, name
        assert record["errors"] == [], name
        assert len(record["samples_ms"]) == report["repetitions"] == 1, name
        assert record["median_ms"] > 0, name
        assert record["python_peak_bytes"] > 0, name
        assert record["result"], name
        assert record["results"] == [record["result"]]
        assert record["failure_count"] == 0


def test_the_report_says_what_was_run_and_where(report):
    assert report["studioBenchmark"] == 1
    assert report["tier"] == "local-api"
    assert (report["profile"], report["seed"], report["warmups"]) == ("check", SEED, 0)
    facts = report["environment"]
    if (ROOT / ".git").exists():
        assert len(facts["commit"]) == 40
        assert isinstance(facts["uncommitted_changes"], bool)
    else:
        # A copy of the sources without their history: no commit is made up.
        assert facts["commit"] is None
        assert facts["uncommitted_changes"] is None
    assert facts["python"].count(".") == 2
    assert facts["logical_cpus"] >= 1
    assert facts["packages"]["fastapi"]
    assert facts["packages"]["basyx-python-sdk"]
    assert report["max_rss"] is None or report["max_rss"] > 0


def test_a_folder_that_is_not_a_checkout_has_no_commit(tmp_path):
    for folder in (tmp_path, ROOT / "backend"):
        facts = bench.environment_facts(folder)

        assert facts["commit"] is None, folder
        assert facts["uncommitted_changes"] is None, folder
        assert facts["python"]


def test_the_report_names_no_machine_user_or_folder(monkeypatch):
    import getpass
    import socket

    monkeypatch.setattr(getpass, "getuser", lambda: "fictional-login-name")
    monkeypatch.setattr(socket, "gethostname", lambda: "fictional-hostname.invalid")
    report = bench.run("check", only=["health"], memory=False)
    text = json.dumps(report)

    assert str(ROOT) not in text
    assert str(Path.home()) not in text or str(Path.home()) == "/"
    assert socket.gethostname() not in text
    assert getpass.getuser() not in text
    assert set(report["environment"]) == {
        "commit",
        "uncommitted_changes",
        "python",
        "implementation",
        "system",
        "release",
        "machine",
        "cpu",
        "logical_cpus",
        "memory_total",
        "packages",
    }


def test_the_results_are_what_the_service_returned(report):
    results = {name: record["result"] for name, record in report["workloads"].items()}

    # The handed-over product is the reviewed one, and inspection saw the same file.
    assert (
        results["deliver"]["fileSha256"] == results["review-product-reader"]["sha256"]
    )
    assert results["inspect"]["sha256"] == results["review-product-reader"]["sha256"]
    assert results["inspect"]["requestMatch"] == "matched"
    # The same model was reopened from the package and from the hand-over.
    assert results["open-aasx"]["sha256"] == results["open-delivery"]["sha256"]
    assert results["review-batch-3"]["products"] == 3
    assert results["requirements-evaluate-4"]["rules"] == 4
    assert results["requirement-fields"]["fields"] > 20
    assert results["catalogue"]["entries"] > 70
    assert results["review-product"]["reader_status"] == "passed"
    assert results["review-product-reader"]["identifiables"] > 30


def test_the_same_seed_gives_the_same_results_and_another_seed_does_not(report):
    names = ["review-product", "requirements-evaluate-4", "review-batch-3", "open-aasx"]

    again = bench.run("check", SEED, only=names, memory=False, tree=ROOT)
    other = bench.run("check", SEED + 1, only=names, memory=False, tree=ROOT)

    assert list(again["workloads"]) == names
    for name in names:
        assert (
            again["workloads"][name]["result"] == report["workloads"][name]["result"]
        ), name
        assert (
            other["workloads"][name]["result"] != report["workloads"][name]["result"]
        ), name
    assert "python_peak_bytes" not in again["workloads"]["open-aasx"]


@pytest.mark.parametrize(
    "name,fmt,required,attachments",
    [
        ("review-product", "aasx-json", False, 0),
        ("review-product-reader", "aasx-json", True, 1),
        ("review-product-xml", "aasx-xml", True, 1),
    ],
)
def test_review_sizes_describe_the_buyer_policy_not_reader_invocation(
    service, monkeypatch, name, fmt, required, attachments
):
    from app.services.studio import reader

    calls = []

    def different(data, obj, parts):
        calls.append(sum(part.role == "file" for part in parts))
        return {
            "status": "different",
            "firstDifference": "environment.submodels[0].idShort",
        }

    monkeypatch.setattr(reader, "independent", different)
    [(_, sizes, operation)] = bench.workloads(
        service, SEED, bench.PROFILES["check"], only=[name]
    )
    report = operation.work()
    assert calls == [attachments]
    assert report["format"] == fmt
    assert report["roundtrip"] and report["reader"]["status"] == "different"
    if required:
        assert not report["ready"] and "data" not in report
        with pytest.raises(bench.CheckFailed, match="not ready"):
            operation.check(report)
    else:
        assert report["ready"] and report["issues"][0]["severity"] == "warning"
        warned = operation.check(report)
        assert warned["sha256"] == report["sha256"]
        assert warned["reader_status"] == "different"
        passed = operation.check(report | {"reader": {"status": "passed"}})
        assert passed["sha256"] == warned["sha256"] and passed != warned
        assert passed["reader_status"] == "passed"
        baseline = saved({name: [1.0]})
        candidate = copy.deepcopy(baseline)
        for side, facts in ((baseline, passed), (candidate, warned)):
            side["workloads"][name].update(result=facts, results=[facts], sizes=sizes)
        comparison = bench.compare(baseline, candidate)
        assert comparison["matched_settings"]
        assert comparison["rows"][0]["same_result"] is False
        assert not bench.conclusive(comparison)
        unreadable = operation.check(report | {"reader": {"status": "unreadable"}})
        assert unreadable["reader_status"] == "unreadable"
        for invalid in ({}, {"status": "not-tested"}, {"status": "private text"}):
            with pytest.raises(bench.CheckFailed, match="reader outcome"):
                operation.check(report | {"reader": invalid})
    assert sizes == {"format": fmt, "reader_required": required, "files": attachments}


def test_repetitions_and_warmups_can_be_set(report):
    twice = bench.run(
        "check",
        SEED,
        warmups=1,
        repetitions=3,
        only=["quick-starts"],
        memory=False,
        tree=ROOT,
    )

    record = twice["workloads"]["quick-starts"]
    assert (twice["warmups"], twice["repetitions"]) == (1, 3)
    assert len(record["samples_ms"]) == 3
    assert (
        record["min_ms"] <= record["median_ms"] <= record["p95_ms"] == record["max_ms"]
    )
    with pytest.raises(bench.CheckFailed):
        bench.run("check", SEED, repetitions=0)


def test_a_service_that_answers_wrongly_is_an_error_and_not_a_timing(monkeypatch):
    real = bench.Service.post

    def tampered(self, path, body, **params):
        answer = real(self, path, body, **params)
        if path == "/review" and "sha256" in answer and "rows" not in body:
            answer["sha256"] = "0" * 64
        return answer

    monkeypatch.setattr(bench.Service, "post", tampered)

    report = bench.run("check", SEED, memory=False, tree=ROOT)

    failed = report["workloads"]["review-product"]
    assert failed["errors"] == ["CheckFailed: the reported digest is wrong"]
    assert not failed["samples_ms"] and "median_ms" not in failed
    assert report["workloads"]["catalogue"]["checked"]
    assert not report["workloads"]["open-delivery"]["checked"]
    assert report["failure_count"] == len(report["errors"]) > 0
    assert not any("422" in message for message in report["errors"])


def test_a_workload_that_fails_its_check_is_recorded_as_failed(monkeypatch):
    calls = {"count": 0}
    real = bench.Service.get

    def flaky(self, path, **params):
        if path == "/catalogue":
            calls["count"] += 1
            raise bench.CheckFailed("the catalogue is empty")
        return real(self, path, **params)

    monkeypatch.setattr(bench.Service, "get", flaky)

    report = bench.run(
        "check", SEED, only=["catalogue", "quick-starts"], memory=False, tree=ROOT
    )

    failed = report["workloads"]["catalogue"]
    assert failed["checked"] is False
    assert failed["samples_ms"] == []
    assert "median_ms" not in failed
    assert failed["errors"] == ["CheckFailed: the catalogue is empty"]
    assert report["errors"] == ["catalogue: CheckFailed: the catalogue is empty"]
    assert report["workloads"]["quick-starts"]["checked"] is True
    assert calls["count"] == 1


class Changed(bench.Service):
    """The service, with one of its answers changed on the way back."""

    def __init__(self, real: bench.Service, change=None) -> None:
        self.client = real.client
        self.change = change

    def _changed(self, path: str, sent: dict, answer: dict) -> dict:
        return self.change(path, sent, answer) if self.change else answer

    def post(self, path: str, body: dict, **params: str) -> dict:
        return self._changed(path, body, super().post(path, body, **params))

    def upload(self, path: str, files: dict, **params: str) -> dict:
        return self._changed(path, files, super().upload(path, files, **params))


@pytest.fixture(scope="module")
def prepared(service) -> tuple[Changed, dict]:
    changed = Changed(service)
    works = bench.workloads(changed, SEED, dict(bench.PROFILES["check"]))
    return changed, {name: work for name, _, work in works}


def _set(path: str, *keys, to):
    """Change one value in the answers of one route."""

    def change(asked: str, sent: dict, answer: dict) -> dict:
        if asked == path:
            target = answer
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = to
        return answer

    return change


def _drop(path: str, *keys):
    def change(asked: str, sent: dict, answer: dict) -> dict:
        if asked == path:
            target = answer
            for key in keys[:-1]:
                target = target[key]
            del target[keys[-1]]
        return answer

    return change


AN_ERROR = [{"severity": "error", "message": "fictional"}]


@pytest.mark.parametrize(
    ("workload", "change", "message"),
    [
        ("review-product", _set("/review", "ready", to=False), "is not ready"),
        ("review-product", _set("/review", "issues", to=AN_ERROR), "is not ready"),
        (
            "review-product",
            _set("/review", "sha256", to="0" * 64),
            "the reported digest is wrong",
        ),
        (
            "review-product",
            _set("/review", "roundtrip", to=None),
            "the package was not reopened",
        ),
        (
            "review-product",
            _set("/review", "roundtrip", to="false"),
            "the package was not reopened",
        ),
        *(
            (
                "review-product-reader",
                _set("/review", "reader", key, to=value),
                "the independent reader did not confirm the package",
            )
            for key, value in (
                ("status", "failed"),
                ("modelMatches", False),
                ("identifiersMatch", False),
                ("attachmentsMatch", False),
                ("modelMatches", 1),
                ("identifiersMatch", "false"),
                ("attachmentsMatch", 1),
            )
        ),
        (
            "review-product-xml",
            _set("/review", "reader", "modelMatches", to=False),
            "the independent reader did not confirm the package",
        ),
        (
            "requirements-validate-4",
            _drop("/requirements/validate", "guides", 0, "rules", 0),
            "the validated buyer request differs",
        ),
        (
            "requirements-validate-4",
            _set("/requirements/validate", "schemaVersion", to=2.0),
            "the validated buyer request differs",
        ),
        (
            "requirements-evaluate-4",
            _set("/review", "ready", to=False),
            "the product under field rules is not ready",
        ),
        (
            "requirements-evaluate-4",
            _set("/review", "requirements", 0, "rules", 0, "passed", to=False),
            "a field rule that the product meets was not met",
        ),
        (
            "requirements-evaluate-4",
            _set("/review", "requirements", 0, "rules", 0, "passed", to="false"),
            "a field rule that the product meets was not met",
        ),
        (
            "requirements-evaluate-4",
            _drop("/review", "requirements", 0, "rules", 0),
            "a field rule that the product meets was not met",
        ),
        (
            "requirements-evaluate-4",
            _set("/review", "requirements", 0, "rules", 0, "field", to="OtherField"),
            "a field rule that the product meets was not met",
        ),
        (
            "open-delivery",
            _set("/open", "files", 0, "media", to="image/jpeg"),
            "attachments differ",
        ),
        ("review-batch-3", _set("/review", "count", to=2), "the batch lost products"),
        (
            "review-batch-3",
            _set("/review", "products", 0, "report", "buyer", "schemaVersion", to=True),
            "the batch manifest differs",
        ),
        (
            "review-batch-3",
            _set("/review", "products", 1, "report", "ready", to=False),
            "is not ready",
        ),
        (
            "review-batch-3",
            _set("/review", "sha256", to="0" * 64),
            "the batch digest is wrong",
        ),
        (
            "deliver",
            _set("/review", "sha256", to="0" * 64),
            "the hand-over digest is wrong",
        ),
        (
            "deliver",
            _set("/review", "fileSha256", to="0" * 64),
            "the handed-over product differs",
        ),
        (
            "open-aasx",
            _set("/open", "environment", "submodels", 0, "idShort", to="Other"),
            "the reopened model differs from the reviewed one",
        ),
        ("open-aasx", _set("/open", "files", to=[]), "attachments differ"),
        ("open-delivery", _set("/open", "files", to=[]), "attachments differ"),
        (
            "open-delivery",
            _set("/open", "files", 0, "data", to="YQ=="),
            "attachments differ",
        ),
        (
            "open-aasx",
            _set("/open", "files", 0, "data", to="YQ=="),
            "attachments differ",
        ),
        (
            "open-aasx",
            _set("/open", "files", 0, "sha256", to="0" * 64),
            "attachments differ",
        ),
        (
            "open-delivery",
            _set("/open", "environment", "submodels", 0, "idShort", to="Other"),
            "the model in the hand-over differs from the reviewed one",
        ),
        (
            "open-delivery",
            _set("/open", "delivery", "buyer", "format", to="aasx-xml"),
            "the hand-over terms differ",
        ),
        (
            "open-delivery",
            _set("/open", "delivery", "buyer", "schemaVersion", to=True),
            "the hand-over terms differ",
        ),
        (
            "inspect",
            _set("/inspect", "passed", to=False),
            "incoming inspection did not pass",
        ),
        (
            "inspect",
            _set("/inspect", "requestMatch", to="different"),
            "incoming inspection did not pass",
        ),
        (
            "inspect",
            _set("/inspect", "sha256", to="0" * 64),
            "inspection saw another product",
        ),
        (
            "inspect",
            _set("/inspect", "original", "sha256", to="0" * 64),
            "wrong original",
        ),
    ],
)
def test_each_workload_refuses_a_wrong_answer(prepared, workload, change, message):
    # The service answers correctly; the answer is changed on its way back. A
    # workload that only timed the call would not notice.
    service, works = prepared
    assert works[workload]()
    service.change = change
    try:
        with pytest.raises(bench.CheckFailed, match=message):
            works[workload]()
    finally:
        service.change = None


def _a_broken_rule_passes(path: str, sent: dict, answer: dict) -> dict:
    if path == "/review" and sent.get("label") == "Fictional motor 0003":
        answer["ready"] = True
    return answer


def _broken_rule_has_no_boolean_result(path: str, sent: dict, answer: dict) -> dict:
    if path == "/review" and sent.get("label") == "Fictional motor 0003":
        for rule in answer["requirements"][0]["rules"]:
            if rule["passed"] is False:
                rule["passed"] = 0
    return answer


def _other_terms_pass(path: str, sent: dict, answer: dict) -> dict:
    if path == "/inspect" and b"aasx-xml" in sent["original"][1]:
        answer["passed"] = True
    return answer


def _handed_over_is_not_ready(path: str, sent: dict, answer: dict) -> dict:
    if path == "/review" and sent.get("label") == "Fictional motor 0002":
        answer["ready"] = False
    return answer


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_a_broken_rule_passes, "a product that breaks a field rule was accepted"),
        (
            _broken_rule_has_no_boolean_result,
            "a product that breaks a field rule was accepted",
        ),
        (
            _other_terms_pass,
            "incoming inspection passed a hand-over against other terms",
        ),
        (_handed_over_is_not_ready, "the product to hand over is not ready"),
    ],
)
def test_the_negative_controls_are_checked_before_anything_is_timed(
    service, change, message
):
    with pytest.raises(bench.CheckFailed, match=message):
        bench.workloads(Changed(service, change), SEED, dict(bench.PROFILES["check"]))


# --------------------------------------------------------------------------
# Fictional input
# --------------------------------------------------------------------------


def test_a_fictional_product_depends_on_seed_and_index_alone(quick_start):
    first = bench.synthetic_product(quick_start, 7, 1, logo=True)

    assert bench.synthetic_product(quick_start, 7, 1, logo=True) == first
    assert bench.synthetic_product(quick_start, 7, 2, logo=True) != first
    assert bench.synthetic_product(quick_start, 8, 1, logo=True) != first

    # Apart from the identifiers, which name the seed, the values differ too.
    def values(seed: int, index: int) -> list:
        product = bench.synthetic_product(quick_start, seed, index, logo=True)
        return [
            item.get("value")
            for item in bench.elements(product["environment"]["submodels"][0])
            if item.get("modelType") in ("Property", "MultiLanguageProperty")
        ] + [product["files"][0]["sha256"]]

    assert values(7, 1) == values(7, 1)
    assert values(8, 1) != values(7, 1)
    assert values(7, 2) != values(7, 1)


def test_the_quick_start_is_left_as_it_was(quick_start):
    before = copy.deepcopy(quick_start)

    bench.synthetic_product(quick_start, 7, 1, logo=True)

    assert quick_start == before


def test_a_fictional_product_carries_only_example_identifiers(quick_start):
    product = bench.synthetic_product(quick_start, 7, 1, logo=True)
    shell = product["environment"]["assetAdministrationShells"][0]
    submodel = product["environment"]["submodels"][0]

    for identifier in (
        shell["id"],
        shell["assetInformation"]["globalAssetId"],
        submodel["id"],
    ):
        assert identifier.startswith("urn:example:benchmark:")
    assert shell["submodels"][0]["keys"][0]["value"] == submodel["id"]
    assert all("qualifiers" not in item for item in bench.elements(submodel))
    text = json.dumps(product["environment"]["submodels"])
    assert "https://example.com/benchmark/" in text
    [part] = product["files"]
    assert part["path"] == "/aasx/files/logo.svg"
    assert part["sha256"] == bench.sha256(base64.b64decode(part["data"]))
    assert bench.element(submodel, "CompanyLogo")["value"] == part["path"]
    assert bench.synthetic_product(quick_start, 7, 1)["files"] == []


def test_a_request_has_one_rule_for_a_field(service, quick_start):
    fields = service.get("/requirements/fields/02006").json()
    product = bench.synthetic_product(quick_start, 7, 1)

    every = bench.field_rules(product, fields, 10_000)
    few = bench.field_rules(product, fields, 4)

    assert len({rule["field"] for rule in every}) == len(every) >= 24
    assert few == every[:4]
    assert {rule["operator"] for rule in every} >= {"equals", "oneOf", "present"}
    usable = {
        row["field"] for row in fields["fields"] if row.get("unavailableReason") is None
    }
    assert {rule["field"] for rule in every} <= usable


# --------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------


def test_every_sample_is_kept_and_warmups_are_not():
    calls = []

    def work() -> dict:
        calls.append(len(calls))
        bytearray(4096)
        return {"value": 1}

    record = bench.measure(work, warmups=2, repetitions=5, memory=True)

    # Two warm-ups, five timed runs and one traced run.
    assert len(calls) == 8
    assert len(record["samples_ms"]) == 5
    assert record["checked"] is True and record["stable"] is True
    assert record["result"] == {"value": 1}
    assert record["python_peak_bytes"] > 0


def test_a_result_that_changes_between_runs_is_not_stable():
    results = iter(range(10))

    record = bench.measure(lambda: {"value": next(results)}, 0, 3, memory=False)

    assert record["checked"] is True
    assert record["stable"] is False


def test_a_failure_part_way_is_not_a_checked_measurement():
    results = iter([{"ok": 1}, {"ok": 1}])

    def work() -> dict:
        try:
            return next(results)
        except StopIteration:
            raise bench.CheckFailed("the third answer was wrong") from None

    record = bench.measure(work, 0, 5, memory=True)

    assert record["checked"] is False
    assert len(record["samples_ms"]) == 2
    assert "median_ms" not in record and "p95_ms" not in record
    assert record["failure_count"] == 1
    assert record["errors"] == ["CheckFailed: the third answer was wrong"]


def test_the_percentile_is_a_sample_that_was_measured():
    samples = [float(n) for n in range(1, 101)]

    assert bench.percentile(samples, 0.95) == 95.0
    assert bench.percentile(samples, 0.5) == 50.0
    assert bench.percentile([3.0, 1.0, 2.0], 0.95) == 3.0
    assert bench.percentile([4.0], 0.95) == 4.0
    summary = bench.summarise([1.0, 2.0, 3.0, 10.0])
    assert summary == {
        "median_ms": 2.5,
        "p95_ms": 10.0,
        "min_ms": 1.0,
        "max_ms": 10.0,
        "mean_ms": 4.0,
        "stdev_ms": 4.082,
    }
    assert bench.summarise([5.0])["stdev_ms"] == 0.0


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


def saved(samples: dict[str, list[float]], **settings) -> dict:
    workloads = {}
    for name, values in samples.items():
        workloads[name] = {
            "samples_ms": values,
            "sizes": {"items": 1},
            "errors": [],
            "checked": True,
            "stable": True,
            "result": {"sha256": "a"},
            "results": [{"sha256": "a"} for _ in values],
            "failure_count": 0,
            **bench.summarise(values),
        }
    return {
        "seed": SEED,
        "tier": "local-api",
        "studioBenchmark": 1,
        "started": "2026-12-20T00:00:00Z",
        "profile": "standard",
        "warmups": 2,
        "repetitions": len(next(iter(samples.values()), [])),
        "environment": {
            "commit": "c" * 40,
            "uncommitted_changes": False,
            "python": "3.11.0",
            "implementation": "CPython",
            "packages": {
                key: "0.28.1" if key == "httpx" else None for key in bench.PACKAGES
            },
            "system": "Example OS",
            "release": "6",
            "machine": "arm64",
            "cpu": "Example",
            "logical_cpus": 4,
            "memory_total": 4000,
        },
        "errors": [],
        "workloads": workloads,
    } | settings


def verdicts(comparison: dict) -> dict[str, str]:
    return {row["workload"]: row["verdict"] for row in comparison["rows"]}


def test_a_difference_within_the_spread_of_a_run_is_noise():
    steady = [100.0, 101.0, 99.0, 100.0, 102.0]
    baseline = saved(
        {"same": steady, "slower": steady, "faster": steady, "noisy": steady}
    )
    candidate = saved(
        {
            "same": [104.0, 103.0, 105.0, 104.0, 106.0],
            "slower": [150.0, 151.0, 149.0, 150.0, 152.0],
            "faster": [60.0, 61.0, 59.0, 60.0, 62.0],
            # A median a quarter higher, in a run that itself varies by half.
            "noisy": [125.0, 100.0, 160.0, 110.0, 150.0],
        }
    )

    comparison = bench.compare(baseline, candidate)

    assert verdicts(comparison) == {
        "same": "within noise",
        "slower": "slower",
        "faster": "faster",
        "noisy": "within noise",
    }
    assert comparison["matched_settings"] is True
    row = next(r for r in comparison["rows"] if r["workload"] == "slower")
    assert row["ratio"] == 1.5
    assert row["noise"] == bench.NOISE_FLOOR
    assert row["samples"] == [5, 5]
    assert row["same_result"] is True


def test_runs_with_other_settings_are_marked():
    baseline = saved({"same": [1.0, 1.0]})

    for change in (
        {"seed": 1},
        {"profile": "check"},
        {"repetitions": 3},
        {"warmups": 0},
        {"tier": "unit"},
        {"rounds": 2},
    ):
        comparison = bench.compare(baseline, baseline | change)
        assert comparison["matched_settings"] is False, change
        assert comparison["baseline"]["tier"] == "local-api"
        assert comparison["candidate"]["tier"] == change.get("tier", "local-api")
        assert bench.conclusive(comparison) is False, change
    assert bench.conclusive(bench.compare(baseline, dict(baseline))) is True


def test_a_workload_of_another_size_is_not_compared():
    baseline = saved({"batch": [1.0, 1.0]})
    candidate = saved({"batch": [1.0, 1.0]})
    baseline["workloads"]["batch"]["sizes"] = {"products": 10}
    candidate["workloads"]["batch"]["sizes"] = {"products": 50}

    comparison = bench.compare(baseline, candidate)

    assert verdicts(comparison) == {"batch": "not compared: the sizes differ"}
    assert "ratio" not in comparison["rows"][0]
    assert bench.conclusive(comparison) is False


def test_a_failed_check_is_not_compared_and_a_missing_workload_is_named():
    baseline = saved({"both": [1.0, 1.0], "gone": [1.0, 1.0], "broken": [1.0, 1.0]})
    candidate = saved({"both": [1.0, 1.0], "new": [1.0, 1.0], "broken": [9.0, 9.0]})
    candidate["workloads"]["broken"].update(
        checked=False, errors=["CheckFailed: wrong"]
    )
    candidate["workloads"]["both"].update(
        result={"sha256": "b"}, results=[{"sha256": "b"}, {"sha256": "b"}]
    )

    comparison = bench.compare(baseline, candidate)

    assert verdicts(comparison) == {
        "both": "within noise",
        "broken": "not compared: a check failed",
        "gone": "only in baseline",
        "new": "only in candidate",
    }
    rows = {row["workload"]: row for row in comparison["rows"]}
    assert rows["broken"]["errors"] == ["CheckFailed: wrong"]
    assert "ratio" not in rows["broken"]
    assert rows["both"]["same_result"] is False
    table = bench.table(comparison)
    assert "| both | 1.0 | 1.0 | 1.0 | 0.1 | within noise | no |" in table
    assert "| broken | | | | | not compared: a check failed | |" in table


def test_rounds_of_one_checkout_are_pooled():
    first = saved({"a": [1.0, 2.0], "b": [5.0]})
    second = saved({"a": [3.0, 4.0], "c": [7.0, 9.0]})
    second["workloads"]["a"]["result"] = {"sha256": "other"}
    untouched = copy.deepcopy(first)

    merged = bench.merge([first, second])

    assert merged["rounds"] == 2
    assert merged["workloads"]["a"]["samples_ms"] == [1.0, 2.0, 3.0, 4.0]
    assert merged["workloads"]["a"]["median_ms"] == 2.5
    assert merged["workloads"]["a"]["stable"] is False
    assert merged["workloads"]["b"]["samples_ms"] == [5.0]
    assert merged["workloads"]["c"]["samples_ms"] == [7.0, 9.0]
    assert first == untouched
    assert bench.merge([first])["workloads"]["a"]["samples_ms"] == [1.0, 2.0]


def test_a_failed_round_fails_the_pooled_workload():
    first = saved({"a": [1.0, 2.0]})
    # One successful repetition followed by a failed second one.
    second = saved({"a": [3.0]}, repetitions=2)
    second["workloads"]["a"].update(checked=False, errors=["CheckFailed: wrong"])
    second["errors"] = ["a: CheckFailed: wrong"]

    merged = bench.merge([first, second])

    assert merged["workloads"]["a"]["checked"] is False
    assert merged["errors"] == ["a: CheckFailed: wrong"]
    assert verdicts(bench.compare(first, merged)) == {
        "a": "not compared: a check failed"
    }


# --------------------------------------------------------------------------
# The command
# --------------------------------------------------------------------------


@pytest.mark.parametrize("side", ["--baseline", "--candidate"])
@pytest.mark.parametrize(
    "duplicate_kind", ["original", "reformatted", "stale", "missing", "metadata"]
)
def test_repeated_saved_measurement_does_not_count_twice(
    tmp_path, capsys, side, duplicate_kind
):
    one, two, out = (tmp_path / name for name in ("one.json", "two.json", "out.json"))
    sample = saved({"read": [1.0, 2.0]})
    one.write_text(json.dumps(sample))
    two.write_text(json.dumps(saved({"read": [2.0, 1.0]})))
    duplicate = one
    if duplicate_kind != "original":
        duplicate = tmp_path / "copy.json"
        if duplicate_kind == "stale":
            sample["workloads"]["read"]["median_ms"] = 900
        elif duplicate_kind == "missing":
            del sample["workloads"]["read"]["median_ms"]
        elif duplicate_kind == "metadata":
            sample["started"] = "2026-12-20T01:00:00Z"
            sample["workloads"]["read"]["samples_ms"] = [1, 2]
        duplicate.write_text(json.dumps(sample, sort_keys=True, indent=2))

    args = ["compare"]
    for flag in ("--baseline", "--candidate"):
        args.extend([flag, str(one), str(duplicate if flag == side else two)])
    assert bench.main([*args, "--out", str(out)]) == 1
    assert not out.exists()
    message = capsys.readouterr().err
    assert "repeated within a pool" in message and str(tmp_path) not in message
    # One report on both sides is still a valid self-check.
    assert (
        bench.main(
            [
                "compare",
                "--baseline",
                str(one),
                "--candidate",
                str(one),
                "--out",
                str(out),
            ]
        )
        == 0
    )


def test_one_matching_duration_does_not_make_two_rounds_duplicates(tmp_path):
    a, b = [tmp_path / name for name in ("a.json", "b.json")]
    a.write_text(json.dumps(saved({"get": [1.0, 2.0], "post": [4.0, 5.0]})))
    b.write_text(json.dumps(saved({"get": [1.0, 2.0], "post": [4.0, 6.0]})))
    paths = [str(a), str(b)]
    assert bench.main(["compare", "--baseline", *paths, "--candidate", *paths]) == 0


def test_the_command_writes_a_report_and_compares_saved_runs(
    tmp_path, capsys, monkeypatch
):
    one, two, out = (
        tmp_path / "one.json",
        tmp_path / "two.json",
        tmp_path / "compared.json",
    )
    arguments = ["--profile", "check", "--no-memory", "--only", "quick-starts"]

    three, four = tmp_path / "three.json", tmp_path / "four.json"
    # Avoid a coincidental tie between one-sample rounds on a coarse clock.
    ticks_ms = iter([0, 1, 2, 4, 5, 8, 9, 13])
    monkeypatch.setattr(
        bench.time, "perf_counter_ns", lambda: next(ticks_ms) * 1_000_000
    )
    for path in (one, two, three, four):
        assert bench.main(["run", *arguments, "--out", str(path)]) == 0
    code = bench.main(
        [
            "compare",
            "--baseline",
            str(one),
            "--candidate",
            str(two),
            str(four),
            "--out",
            str(out),
        ]
    )

    comparison = json.loads(out.read_text(encoding="utf-8"))
    assert [row["workload"] for row in comparison["rows"]] == ["quick-starts"]
    assert comparison["rows"][0]["samples"] == [1, 2]
    assert comparison["rows"][0]["same_result"] is True
    # One round against two is not a matched comparison, and the command says so.
    assert comparison["matched_settings"] is False
    assert code == 1
    printed = capsys.readouterr().err
    assert "| quick-starts |" in printed
    assert "not measured with the same settings" in printed

    both = ["--baseline", str(one), str(three), "--candidate", str(two), str(four)]
    assert bench.main(["compare", *both, "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["matched_settings"] is True


def test_two_checkouts_are_run_in_turn_and_compared(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    seed = 9842
    out = tmp_path / "matched.json"

    code = bench.main(
        [
            "matched",
            "--baseline",
            ".",
            "--candidate",
            ".",
            "--seed",
            str(seed),
            "--rounds",
            "2",
            "--profile",
            "check",
            "--no-memory",
            "--only",
            "quick-starts",
            "--only",
            "open-aasx",
            "--out",
            str(out),
        ]
    )

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0
    assert report["baseline"]["rounds"] == report["candidate"]["rounds"] == 2
    for side in ("baseline", "candidate"):
        env = report[side]["environment"]
        source = bench.environment_facts(ROOT)
        assert env["commit"] == source["commit"]
        assert env["uncommitted_changes"] == source["uncommitted_changes"]
        assert report[side]["seed"] == seed
    comparison = report["comparison"]
    assert comparison["matched_settings"] is True
    assert [row["workload"] for row in comparison["rows"]] == [
        "open-aasx",
        "quick-starts",
    ]
    for row in comparison["rows"]:
        assert row["samples"] == [2, 2]
        assert row["same_result"] is True
    assert str(tmp_path) not in out.read_text(encoding="utf-8")
    assert str(ROOT) not in out.read_text(encoding="utf-8")


def test_a_folder_without_the_service_is_not_run(tmp_path):
    with pytest.raises(bench.CheckFailed, match="no service"):
        bench.matched(tmp_path, ROOT, 1, ["--profile", "check"])


@pytest.mark.parametrize(
    "profile,warmups,count", [("check", 0, 1), ("standard", 2, 15)]
)
def test_profiles_drive_request_counts(monkeypatch, profile, warmups, count):
    observed = []
    get = bench.Service.get

    def observe(client, path, **params):
        observed.append(path)
        return get(client, path, **params)

    monkeypatch.setattr(bench.Service, "get", observe)
    run = bench.run(profile, only=["health"], memory=False)
    assert not run["errors"]
    assert (run["profile"], run["warmups"], run["repetitions"]) == (
        profile,
        warmups,
        count,
    )
    assert len(run["workloads"]["health"]["samples_ms"]) == count
    assert observed == ["/health"] * (warmups + count)


def test_distinct_checkouts_serve_their_own_catalogue(tmp_path, monkeypatch):
    # Real child interpreters and a different response from each application.
    # Neither checkout needs a Git executable or a copy of the Studio resources.
    for folder, count in (("before", 1), ("after", 2)):
        package = tmp_path / folder / "backend/app"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
        (package / "main.py").write_text(
            "from starlette.applications import Starlette\n"
            "from starlette.responses import JSONResponse\n"
            "from starlette.routing import Route\n"
            "async def catalogue(request):\n"
            f"    return JSONResponse({{'entries': list(range({count}))}})\n"
            "app = Starlette(routes=[Route('/api/studio/catalogue', catalogue)])\n",
            encoding="utf-8",
        )
    monkeypatch.chdir(tmp_path)
    report = bench.matched(
        Path("before"),
        Path("after"),
        1,
        ["--profile", "check", "--no-memory", "--only", "catalogue"],
    )
    for side, count in (("baseline", 1), ("candidate", 2)):
        assert not report[side]["errors"]
        record = report[side]["workloads"]["catalogue"]
        assert record["result"]["entries"] == count
    assert report["comparison"]["matched_settings"]
    assert not report["comparison"]["rows"][0]["same_result"]
    assert not bench.conclusive(report["comparison"])


def test_memory_tracing_must_match_between_sides_and_across_rounds(tmp_path):
    traced = bench.run("check", only=["health"])
    plain = bench.run("check", only=["health"], memory=False)
    assert not traced["errors"] and not plain["errors"]
    assert traced["memory_tracing"] is True and plain["memory_tracing"] is False
    assert "python_peak_bytes" in traced["workloads"]["health"]
    assert "python_peak_bytes" not in plain["workloads"]["health"]
    assert not bench.compare(traced, plain)["matched_settings"]
    assert not bench.conclusive(bench.compare(plain, traced))
    for mode in (traced, plain):
        assert bench.conclusive(bench.compare(mode, mode))
        old = {key: value for key, value in mode.items() if key != "memory_tracing"}
        assert bench.conclusive(bench.compare(old, mode))
    paths = [tmp_path / "with.json", tmp_path / "without.json"]
    for path, data in zip(paths, (traced, plain)):
        path.write_text(json.dumps(data), encoding="utf-8")
    mixed = bench.merge([traced, plain])
    assert mixed["errors"] and not mixed["workloads"]["health"]["checked"]
    assert "python_peak_bytes" not in mixed["workloads"]["health"]
    a, b = map(str, paths)
    assert bench.main(["compare", "--baseline", a, b, "--candidate", a, b]) == 1
    assert bench.main(["compare", "--baseline", a, "--candidate", b]) == 1


def test_partial_or_mislabeled_memory_peaks_are_invalid():
    before = saved({"a": [1.0], "b": [2.0]})
    for record in before["workloads"].values():
        record["python_peak_bytes"] = 512
    assert bench.conclusive(bench.compare(before, before))
    for bad in (False, None, "false", 1):
        wrong = before | {"memory_tracing": bad}
        assert not bench.conclusive(bench.compare(wrong, wrong))
    for peak in (None, -1, True, "bad"):
        partial = copy.deepcopy(before)
        partial["workloads"]["a"]["python_peak_bytes"] = peak
        assert not bench.conclusive(bench.compare(partial, partial))
    del before["workloads"]["a"]["python_peak_bytes"]
    assert not bench.conclusive(bench.compare(before, before))
    before["memory_tracing"] = False
    assert not bench.conclusive(bench.compare(before, before))


@pytest.mark.parametrize(
    "profile,rules,batches", [("check", [4], [3]), ("standard", [8, 24], [10, 50])]
)
def test_prepared_sizes_match_the_published_profile(service, profile, rules, batches):
    sizes = {
        name: size
        for name, size, _ in bench.workloads(service, SEED, bench.PROFILES[profile])
    }
    for operation in ("validate", "evaluate"):
        assert {
            k: d["rules"]
            for k, d in sizes.items()
            if k.startswith(f"requirements-{operation}-")
        } == {f"requirements-{operation}-{n}": n for n in rules}
    assert {
        k: d["products"] for k, d in sizes.items() if k.startswith("review-batch-")
    } == {f"review-batch-{n}": n for n in batches}
    assert [
        n for n in sizes if not n.startswith(("requirements-", "review-batch-"))
    ] == [
        "health",
        "quick-starts",
        "catalogue",
        "requirement-fields",
        "review-product",
        "review-product-reader",
        "review-product-xml",
        "deliver",
        "open-aasx",
        "open-delivery",
        "inspect",
    ]


def test_too_few_available_rules_fails_preparation(service, monkeypatch):
    real = bench.field_rules
    monkeypatch.setattr(bench, "field_rules", lambda *args: real(*args)[:-1])
    with pytest.raises(bench.CheckFailed, match="requested rule count"):
        bench.workloads(
            service, SEED, bench.PROFILES["standard"], only=["requirements-validate-24"]
        )


def test_only_the_service_work_is_timed_and_every_output_is_checked(monkeypatch):
    events = []

    def tick():
        events.append("clock")
        return len(events) * 1_000_000

    def work():
        events.append("work")
        return len(events)

    def check(value):
        assert value == len(events) - (events[-1] == "clock")
        events.append("check")
        return {"value": value}

    monkeypatch.setattr(bench.time, "perf_counter_ns", tick)
    record = bench.measure(bench.Operation(work, check), 1, 2, True)
    assert events == ["work", "check"] + ["clock", "work", "clock", "check"] * 2 + [
        "work",
        "check",
    ]
    assert record["samples_ms"] == [2.0, 2.0]
    assert record["results"] == [{"value": 4}, {"value": 8}]
    assert not record["stable"]


def test_failed_check_discards_the_sample_and_the_summary():
    def check(value):
        bench.expect(value == 1, "wrong sample")
        return {"number": value}

    readings = iter([1, 0, 1])
    record = bench.measure(bench.Operation(lambda: next(readings), check), 0, 3, False)
    assert len(record["samples_ms"]) == 1
    assert record["results"] == [{"number": 1}]
    assert record["failure_count"] == 1 and not record["checked"]
    assert "median_ms" not in record and "p95_ms" not in record


@pytest.mark.parametrize("memory", [False, True])
def test_caller_memory_tracing_prevents_work_without_stopping_the_profiler(memory):
    calls = []
    already_tracing = bench.tracemalloc.is_tracing()
    try:
        if not already_tracing:
            bench.tracemalloc.start()
        r = bench.measure(lambda: calls.append(1) or {"n": 1}, 1, 1, memory)
        assert calls == []
        assert bench.tracemalloc.is_tracing()
        assert not r["checked"] and not r["samples_ms"] and r["failure_count"] == 1
        assert "memory tracing is already active" in r["errors"][0]
    finally:
        if not already_tracing:
            bench.tracemalloc.stop()


@pytest.mark.parametrize("warmups", [0, 1])
def test_tracing_enabled_during_work_excludes_the_sample(monkeypatch, warmups):
    calls = []
    monkeypatch.setattr(bench.tracemalloc, "is_tracing", lambda: bool(calls))
    r = bench.measure(lambda: calls.append(1) or {"n": 1}, warmups, 1, False)
    assert calls == [1]
    assert not r["checked"] and not r["samples_ms"]


def test_memory_high_water_is_from_the_separate_pass(monkeypatch):
    readings = []
    monkeypatch.setattr(bench.tracemalloc, "get_traced_memory", lambda: (123, 8765))

    def work():
        readings.append(bench.tracemalloc.is_tracing())
        return {"a": 1}

    r = bench.measure(work, 1, 1, True)
    assert r["python_peak_bytes"] == 8765
    assert readings == [False, False, True]
    assert not bench.tracemalloc.is_tracing()


def test_studio_irrelevant_setup_does_not_hide_measurable_work(monkeypatch):
    real = bench.Service.upload

    def unavailable(self, path, files, **params):
        if path == "/inspect":
            raise bench.CheckFailed("inspection unavailable")
        return real(self, path, files, **params)

    monkeypatch.setattr(bench.Service, "upload", unavailable)
    r = bench.run("check", memory=False)
    assert r["workloads"]["review-product-reader"]["checked"]
    assert r["workloads"]["open-delivery"]["checked"]
    assert not r["workloads"]["inspect"]["checked"]
    assert r["failure_count"] == 1 and len(r["errors"]) == 1
    assert not bench.run("check", only=["catalogue"], memory=False)["errors"]


def test_the_run_reuses_one_request_portal_and_includes_a_floor(monkeypatch):
    seen = []
    get = bench.Service.get

    def observe(self, path, **params):
        seen.append(self.client.portal)
        return get(self, path, **params)

    monkeypatch.setattr(bench.Service, "get", observe)
    r = bench.run("check", only=["health", "quick-starts"], repetitions=3, memory=False)
    assert r["workloads"]["health"]["result"]["status"] == "healthy"
    assert len(seen) >= 3 and seen[0] is not None and all(p is seen[0] for p in seen)


@pytest.mark.parametrize(
    "name,container",
    [
        ("quick-starts", {}),
        ("catalogue", {"entries": []}),
        ("requirement-fields", {"fields": []}),
    ],
)
def test_reads_check_nonempty_data_and_every_repetition(monkeypatch, name, container):
    import httpx

    paths = {
        "quick-starts": "/templates",
        "catalogue": "/catalogue",
        "requirement-fields": "/requirements/fields/02006",
    }
    real = bench.Service.get
    service = bench.Service()
    works = {
        n: op for n, _, op in bench.workloads(service, SEED, bench.PROFILES["check"])
    }

    def empty(self, path, **params):
        assert path == paths[name]
        return httpx.Response(200, json=container)

    monkeypatch.setattr(bench.Service, "get", empty)
    with pytest.raises(bench.CheckFailed):
        works[name]()
    calls = []

    def inconsistent(self, path, **params):
        response = real(self, path, **params)
        calls.append(path)
        return httpx.Response(200, content=response.content + b" " * len(calls))

    monkeypatch.setattr(bench.Service, "get", inconsistent)
    result = bench.measure(works[name], 1, 2, False)
    assert not result["checked"] and "median_ms" not in result
    assert len(calls) == 2 and not result["samples_ms"]
    assert "bytes changed" in result["errors"][0]


def test_other_templates_cannot_replace_the_nameplate(prepared):
    import httpx

    _, works = prepared
    with pytest.raises(bench.CheckFailed, match="missing Digital Nameplate"):
        works["quick-starts"].check(httpx.Response(200, json={"02003": {}}))


def test_results_ignore_the_handover_clock(monkeypatch):
    from app.services.studio import handoff

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, 0, 0, second, tzinfo=timezone.utc)

    monkeypatch.setattr(handoff, "datetime", Clock)
    recorded = []
    for second in (0, 59):
        r = bench.run("check", memory=False)
        assert not r["errors"]
        recorded.append({k: rec["result"] for k, rec in r["workloads"].items()})
    assert recorded[0] == recorded[1]
    assert "bytes" not in recorded[0]["deliver"]


@pytest.mark.parametrize(
    "name,change,message",
    [
        ("review-batch-3", "manifest.json", "manifest"),
        ("review-batch-3", "label", "manifest"),
        ("review-batch-3", "package", "a batch package differs"),
        ("review-batch-3", "duplicate", "the batch archive is incomplete"),
        ("deliver", "product.aasx", "product differs"),
        ("deliver", "buyer.request.json", "request differs"),
        ("deliver", "schema-type", "request differs"),
        ("deliver", "missing", "hand-over members differ"),
        ("deliver", "extra", "hand-over members differ"),
    ],
)
def test_zip_checks_look_inside_even_when_the_digest_matches(
    prepared, name, change, message
):
    service, works = prepared

    def tamper(path, sent, answer):
        buf = io.BytesIO()
        if change == "duplicate":
            # Keep both product lists in agreement so the archive check runs.
            answer["products"][1]["file"] = answer["products"][0]["file"]
        with (
            zipfile.ZipFile(io.BytesIO(base64.b64decode(answer["data"]))) as old,
            zipfile.ZipFile(buf, "w") as new,
        ):
            package = next(n for n in old.namelist() if n.endswith(".aasx"))
            if change == "extra":
                new.writestr("extra.txt", b"unreviewed")
            for entry in old.namelist():
                body = old.read(entry)
                if change == "missing" and entry == "checks.json":
                    continue
                if change == "schema-type" and entry == "buyer.request.json":
                    parsed = json.loads(body)
                    assert parsed["schemaVersion"] == 1
                    body = json.dumps(parsed | {"schemaVersion": True}).encode()
                if entry == change == "manifest.json":
                    entry = "other.json"
                elif entry == "manifest.json" and change == "duplicate":
                    body = json.dumps(
                        json.loads(body) | {"products": answer["products"]}
                    ).encode()
                elif entry == "manifest.json" and change == "label":
                    contents = json.loads(body)
                    contents["products"][0]["label"] = "Changed batch item"
                    body = json.dumps(contents).encode()
                elif entry == change == "buyer.request.json":
                    body = b"{}"
                elif entry == change == "product.aasx" or (
                    entry == package and change == "package"
                ):
                    body = b"wrong"
                new.writestr(entry, body)
        return answer | {
            "data": base64.b64encode(buf.getvalue()).decode(),
            "sha256": bench.sha256(buf.getvalue()),
        }

    service.change = tamper
    try:
        with pytest.raises(bench.CheckFailed, match=message):
            works[name]()
    finally:
        service.change = None


@pytest.mark.parametrize(
    "filename", ["product.aasx", "buyer.request.json", "checks.json", "Review.txt"]
)
def test_zip_checks_look_for_duplicates_even_when_the_last_entry_matches(
    prepared, filename
):
    _, works = prepared
    op = works["deliver"]
    issued = op.work()
    assert op.check(issued)
    buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base64.b64decode(issued["data"]))) as old,
        zipfile.ZipFile(buf, "w") as new,
    ):
        new.writestr(filename, b"wrong")
        with pytest.warns(UserWarning, match="Duplicate name"):
            for name in old.namelist():
                new.writestr(name, old.read(name))
    changed = buf.getvalue()
    with pytest.raises(bench.CheckFailed, match="hand-over members differ"):
        op.check(
            issued
            | {
                "data": base64.b64encode(changed).decode(),
                "sha256": bench.sha256(changed),
            }
        )


@pytest.mark.parametrize("n,rank", [(15, 15), (25, 24), (45, 43), (50, 48)])
def test_standard_percentiles_and_noise_are_robust_and_symmetric(n, rank):
    assert bench.percentile(list(range(n, 0, -1)), 0.95) == rank
    baseline = saved({"api": [100.0] * (n - 1) + [20_000.0]})
    for value, verdict, reverse in (
        (111, "slower", "faster"),
        (110, "within noise", "within noise"),
        (90, "faster", "slower"),
        (93, "within noise", "within noise"),
    ):
        after = saved({"api": [float(value)] * n})
        fwd = bench.compare(baseline, after)["rows"][0]
        rev = bench.compare(after, baseline)["rows"][0]
        assert fwd["noise"] == rev["noise"] == 0.1
        assert (fwd["verdict"], rev["verdict"]) == (verdict, reverse)


def saved_browser_report() -> dict:
    # Mirrors Report and Measurement in tests/benchmarks/studioBenchmark.ts.
    first = saved(
        {"index-catalogue": [2.0, 4.0]},
        tier="unit",
        warmups=3,
        environment={
            "node": "20.19.0",
            "v8": "11.3",
            "system": "linux",
            "machine": "arm64",
            "release": "6",
            "cpu": "Example",
            "logical_cpus": 4,
            "memory_total": 4000,
            "commit": "a" * 40,
            "uncommitted_changes": False,
        },
    )
    facts = {"rows": 235, "guided": 76, "guides": 77, "current": 84}
    first["failure_count"] = 0
    first["workloads"]["index-catalogue"].update(
        sizes={"lines": 84, "releases": 235},
        result=facts,
        results=[facts, facts],
        failure_count=0,
    )
    return first


def test_comparison_checks_every_runtime_and_hardware_field():
    common = {
        "system": "Other OS",
        "release": "7",
        "machine": "x86_64",
        "cpu": "Other CPU",
        "logical_cpus": 12,
        "memory_total": 8000,
    }
    api = saved({"api": [1.0, 2.0]})
    python = {
        "python": "3.14.4",
        "implementation": "PyPy",
        "packages": api["environment"]["packages"] | {"httpx": "0.28.0"},
    }
    browser = {"node": "25.7.0", "v8": "14.1"}
    for report, runtime in ((api, python), (saved_browser_report(), browser)):
        changes = common | runtime
        assert changes.keys() == report["environment"].keys() - {
            "commit",
            "uncommitted_changes",
        }
        assert bench.conclusive(bench.compare(report, report))
        assert not bench.merge([report])["errors"]
        for field, value in changes.items():
            other = copy.deepcopy(report)
            other["environment"][field] = value
            # A malformed report would be rejected even if the field was ignored.
            assert bench.conclusive(bench.compare(other, other)), field
            assert not bench.merge([other])["errors"], field

            comparison = bench.compare(report, other)
            assert not comparison["matched_settings"], field
            assert not bench.conclusive(comparison), field
            assert "ratio" not in comparison["rows"][0], field
            pool = bench.merge([report, other])
            assert pool["errors"], field
            assert not bench.conclusive(bench.compare(pool, pool)), field

        # Source state can differ between sides, but must agree within a pool.
        revision = {"commit": "f" * 40}
        edits = {"uncommitted_changes": True}
        for change in (revision, edits, revision | edits):
            other = copy.deepcopy(report)
            other["environment"].update(change)
            assert bench.conclusive(bench.compare(report, other)), change
            assert not bench.merge([other])["errors"], change
            assert bench.merge([report, other])["errors"], change


def test_invalid_machine_facts_are_rejected_even_on_both_sides():
    report = saved({"api": [1.0, 2.0]})
    for field in ("logical_cpus", "memory_total", "packages", "node", "v8"):
        invalid = copy.deepcopy(report)
        invalid["environment"][field] = "different"
        for other in (report, invalid):
            comparison = bench.compare(other, invalid)
            assert not comparison["matched_settings"], field
            assert not bench.conclusive(comparison), field
            assert "ratio" not in comparison["rows"][0], field
            pool = bench.merge([other, invalid])
            assert pool["errors"], field
            assert not bench.conclusive(bench.compare(pool, pool)), field


@pytest.mark.parametrize(
    "key,changed",
    [
        ("seed", 0),
        ("tier", "unit"),
        ("profile", "check"),
        ("warmups", 0),
        ("repetitions", 3),
        ("studioBenchmark", 100),
    ],
)
def test_mixed_rounds_never_produce_a_matching_pool(key, changed):
    original = saved({"read": [1.0, 2.0]})
    later = original | {key: changed}
    pool = bench.merge([original, later])
    assert pool["errors"] and not bench.conclusive(bench.compare(pool, pool))


def test_incomplete_rounds_and_errors_stay_visible_after_pooling():
    original = saved({"a": [1.0, 2.0], "b": [4.0, 8.0]})
    first = original["workloads"]["a"]
    first["python_peak_bytes"] = 304
    original["workloads"]["b"]["python_peak_bytes"] = 190
    later = copy.deepcopy(original)
    later["workloads"]["a"]["python_peak_bytes"] = 980
    later["workloads"].pop("b")
    later["errors"] = ["CheckFailed: reading failed"]
    pool = bench.merge([original | {"max_rss": 100}, later | {"max_rss": 300}])
    assert pool["rounds"] == 2
    assert pool["max_rss"] == 300
    assert pool["workloads"]["a"]["python_peak_bytes"] == 980
    assert pool["workloads"]["b"]["rounds"] == 1
    assert pool["workloads"]["a"]["rounds"] == 2
    assert not pool["workloads"]["b"]["checked"]
    assert "CheckFailed: reading failed" in pool["errors"]
    assert not bench.conclusive(bench.compare(pool, pool))
    changed = copy.deepcopy(original)
    changed["workloads"]["a"]["sizes"] = {"products": 5}
    assert bench.merge([original, changed])["errors"]


def test_empty_mismatched_and_error_reports_exit_unsuccessfully(tmp_path):
    a = saved({"api": [1.0, 2.0]})
    assert not bench.conclusive(bench.compare(saved({}), saved({})))
    f = tmp_path / "a.json"
    assert (
        bench.main(
            ["run", "--only", "no-such-workload", "--profile", "check", "--out", str(f)]
        )
        == 1
    )
    assert json.loads(f.read_text())["errors"]
    for bad in [saved({}), a | {"errors": ["Setup failed"]}, a | {"repetitions": 9}]:
        f.write_text(json.dumps(bad))
        assert bench.main(["compare", "--baseline", str(f), "--candidate", str(f)]) == 1


@pytest.mark.parametrize(
    "invalid", [0.0, -0.5, None, "1", True, float("inf"), float("nan")]
)
def test_invalid_samples_never_compare(invalid):
    a = saved({"api": [1.0, 2.0]})
    a["workloads"]["api"]["samples_ms"][0] = invalid
    pooled = bench.merge([a])
    assert "median_ms" not in pooled["workloads"]["api"]
    assert not bench.conclusive(bench.compare(pooled, pooled))


def test_missing_environment_and_stale_summaries_do_not_give_false_matches():
    a = saved({"api": [1.0, 1.0]})
    b = copy.deepcopy(a)
    b["workloads"]["api"]["median_ms"] = 400
    assert verdicts(bench.compare(a, b))["api"] == "within noise"
    del b["environment"]["system"]
    assert not bench.conclusive(bench.compare(b, b))
    for field in ("sizes", "result"):
        bad = copy.deepcopy(a)
        del bad["workloads"]["api"][field]
        assert not bench.conclusive(bench.compare(bad, bad))
    unstable = copy.deepcopy(a)
    unstable["workloads"]["api"]["stable"] = False
    c = bench.compare(a, unstable)
    assert c["rows"][0]["same_result"] is False
    assert not bench.conclusive(c)


@pytest.mark.parametrize("facts", [None, [], [{"sha256": "a"}]])
def test_missing_raw_facts_prevent_a_timing_even_with_matching_summaries(facts):
    a = saved({"read": [1.0, 2.0]})
    row = a["workloads"]["read"]
    if facts is None:
        del row["results"]
    else:
        row["results"] = facts
    result = bench.compare(a, a)
    assert not bench.conclusive(result)
    assert "ratio" not in result["rows"][0]
    assert "median_ms" not in bench.merge([a])["workloads"]["read"]


def test_unreadable_input_and_invalid_commands_hide_paths(tmp_path, capsys):
    path = tmp_path / "example-person.json"
    args = ["compare", "--baseline", str(path), "--candidate", str(path)]
    assert bench.main(args) == 1
    for text in ("{", "{}", "[]", "null"):
        path.write_text(text)
        assert bench.main(args) == 1
    assert bench.main(["run", "--warmups", "-1"]) == 1
    assert bench.main(["matched", "--baseline", str(tmp_path), "--candidate", "."]) == 1
    captured = capsys.readouterr()
    assert captured.err and str(tmp_path) not in captured.err + captured.out
    assert "example-person" not in captured.err + captured.out
    assert "Traceback" not in captured.err


def test_matched_propagates_seed_and_alternates_round_order(monkeypatch, tmp_path):
    calls = []

    def record(tree, args):
        assert "--no-memory" in args
        calls.append((tree.name, int(args[args.index("--seed") + 1])))
        return saved({"measure": [1.0, 2.0]}, seed=177)

    monkeypatch.setattr(bench, "_run_in", record)
    code = bench.main(
        [
            "matched",
            "--baseline",
            "first",
            "--candidate",
            "second",
            "--seed",
            "177",
            "--no-memory",
            "--rounds",
            "3",
            "--out",
            str(tmp_path / "m.json"),
        ]
    )
    assert code == 0
    assert calls == [
        (name, 177)
        for name in ("first", "second", "second", "first", "first", "second")
    ]


def test_crashed_child_is_reported_without_echoing_stderr(monkeypatch):
    process = subprocess.CompletedProcess(
        [], 1, "", "cannot import from /folder/person/temp/file.py"
    )
    monkeypatch.setattr(bench.subprocess, "run", lambda *a, **k: process)
    with pytest.raises(bench.CheckFailed, match="child") as exc:
        bench._run_in(ROOT, [])
    assert "person" not in str(exc.value)
    with pytest.raises(bench.CheckFailed, match="round"):
        bench.matched(ROOT, ROOT, 0, [])


def test_command_exits_one_for_a_real_check_failure(monkeypatch, tmp_path):
    def failed(*args, **kwargs):
        raise bench.CheckFailed("the catalogue is empty")

    monkeypatch.setattr(bench.Service, "get", failed)
    f = tmp_path / "failed.json"
    assert (
        bench.main(
            ["run", "--profile", "check", "--only", "catalogue", "--out", str(f)]
        )
        == 1
    )
    assert json.loads(f.read_text())["errors"]
    failed_run = saved({"read": [1.0]}, errors=["CheckFailed: the catalogue is empty"])
    monkeypatch.setattr(bench, "_run_in", lambda *a: failed_run)
    assert (
        bench.main(["matched", "--baseline", ".", "--candidate", ".", "--out", str(f)])
        == 1
    )
    assert json.loads(f.read_text())["comparison"]["errors"]


def test_an_exception_with_paths_is_never_copied_into_a_report(
    monkeypatch, tmp_path, capsys
):
    def fail(*args, **kwargs):
        raise ImportError(
            f"unavailable /home/example-person/site-packages/pkg.py ({tmp_path}) {ROOT} {sys.prefix}"
        )

    monkeypatch.setattr(bench.Service, "get", fail)
    run = bench.run("check", memory=False)
    assert run["errors"]
    record = bench.measure(fail, 0, 1, False)
    assert record["errors"]
    monkeypatch.setattr(bench, "_run_in", lambda *args: run)
    assert (
        bench.main(["matched", "--baseline", ".", "--candidate", ".", "--rounds", "1"])
        == 1
    )
    captured = capsys.readouterr()
    text = json.dumps([record, run]) + captured.out + captured.err
    for private in [
        str(ROOT),
        str(tmp_path),
        "/home/",
        "example-person",
        "site-packages",
        sys.prefix,
    ]:
        assert private not in text


def test_tracked_changes_are_distinct_from_untracked_reports(monkeypatch, tmp_path):
    # Minimal production containers have neither Git nor a .git folder.
    # Exercise the actual commands and both status values without relying on either.
    statuses = ["", " M tracked.txt", "M  staged.txt"]

    def git(*args, **kwargs):
        argv = args[0]
        if argv[0] != "git":
            return subprocess.CompletedProcess(argv, 1, "", "")
        if "status" in argv:
            assert "--untracked-files=no" in argv
            text = statuses.pop(0)
        elif "--show-toplevel" in argv:
            text = str(tmp_path)
        else:
            text = "f" * 40
        return subprocess.CompletedProcess(argv, 0, text, "")

    monkeypatch.setattr(bench.subprocess, "run", git)
    assert [
        bench.environment_facts(tmp_path)["uncommitted_changes"] for _ in range(3)
    ] == [False, True, True]


def test_compare_reads_browser_reports(tmp_path):
    first = saved_browser_report()
    base, candidate, out = [
        tmp_path / (name + ".json") for name in ("base", "candidate", "result")
    ]
    base.write_text(json.dumps(first))
    second = copy.deepcopy(first)
    second["environment"]["commit"] = "b" * 40
    candidate.write_text(json.dumps(second))
    args = [
        "compare",
        "--baseline",
        str(base),
        "--candidate",
        str(candidate),
        "--out",
        str(out),
    ]
    assert bench.main(args) == 0
    assert json.loads(out.read_text())["rows"][0]["same_result"]
    second["environment"]["v8"] = "different"
    candidate.write_text(json.dumps(second))
    assert bench.main(args) == 1
    assert not json.loads(out.read_text())["matched_settings"]


def test_browser_nameplate_is_the_installed_quick_start():
    import gzip

    from app.services.studio.model_sources import quick_start

    snapshot = ROOT / "frontend/tests/benchmarks/02006-4.0.json.gz"
    assert json.loads(gzip.decompress(snapshot.read_bytes())) == quick_start("02006")


def test_platform_memory_units_and_cpu_facts(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setitem(
        sys.modules,
        "resource",
        SimpleNamespace(
            RUSAGE_SELF=0, getrusage=lambda _: SimpleNamespace(ru_maxrss=456)
        ),
    )
    monkeypatch.setattr(bench.sys, "platform", "linux")
    monkeypatch.setattr(
        bench,
        "_first_line",
        lambda path, key: "8192 kB" if key == "MemTotal" else "Example",
    )
    assert bench._max_rss() == 456 * 1024
    assert bench._hardware() == ("Example", 8192 * 1024)
    monkeypatch.setattr(bench.sys, "platform", "darwin")

    def sysctl(argv, **kwargs):
        value = {"hw.memsize": "8192", "machdep.cpu.brand_string": "Example"}[argv[-1]]
        return subprocess.CompletedProcess(argv, 0, value, "")

    monkeypatch.setattr(bench.subprocess, "run", sysctl)
    assert bench._max_rss() == 456
    assert bench._hardware() == ("Example", 8192)


def test_selections_and_rounds_cannot_silently_disappear(tmp_path, monkeypatch):
    with pytest.raises(bench.CheckFailed):
        bench.merge([])
    r = bench.run("check", only=["catalogue", "typo"], memory=False)
    assert r["errors"] and r["workloads"]["catalogue"]["checked"]
    run = saved({"api": [1.0, 2.0]})
    extra = copy.deepcopy(run)
    extra["failure_count"] = 1
    assert bench.merge([run, extra])["errors"]
    for change in ({"checked": False}, {"rounds": 2}, {"errors": ["Failed"]}):
        bad = copy.deepcopy(run)
        bad["workloads"]["api"].update(change)
        assert bench.merge([run, bad])["errors"]
    monkeypatch.setattr(
        bench.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess([], 1, json.dumps(run), "private"),
    )
    with pytest.raises(bench.CheckFailed, match="child"):
        bench._run_in(ROOT, [])


def test_a_malformed_saved_report_cannot_add_host_or_path_to_output(tmp_path, capsys):
    path = tmp_path / "report.json"
    bad = saved({"read": [1.0]})
    marker = "example-person.test"
    bad["environment"]["hostname"] = marker
    bad["errors"] = [f"File unavailable at {path}"]
    path.write_text(json.dumps(bad))
    assert (
        bench.main(["compare", "--baseline", str(path), "--candidate", str(path)]) == 1
    )
    output = capsys.readouterr()
    assert marker not in output.out + output.err
    assert str(tmp_path) not in output.out + output.err


def test_mad_coefficient_and_p95_are_specific_to_each_side():
    a = saved({"read": [90.0, 100.0, 110.0] * 5})
    b = saved({"read": [125.0] * 15})
    for left, right, p95 in [(a, b, (110, 125)), (b, a, (125, 110))]:
        [row] = bench.compare(left, right)["rows"]
        assert row["noise"] == 0.3 and row["verdict"] == "within noise"
        assert (row["baseline_p95_ms"], row["candidate_p95_ms"]) == p95


@pytest.mark.parametrize(
    "damage",
    [
        "commit",
        "packages",
        "cpu",
        "memory",
        "source",
        "nested",
        "missing",
        "empty",
        "wrong",
        "type",
    ],
)
def test_saved_comparison_refuses_invalid_or_incomplete_facts(tmp_path, capsys, damage):
    bad = saved({"health": [1.0, 2.0]})
    marker = "fictional-user.invalid"
    env = bad["environment"]
    row = bad["workloads"]["health"]
    if damage == "commit":
        env["commit"] = "/folder/" + marker
    elif damage == "packages":
        env["packages"]["hostname"] = marker
    elif damage == "cpu":
        env["cpu"] = "/folder/" + marker
    elif damage == "memory":
        env["memory_total"] = marker
    elif damage == "source":
        env["uncommitted_changes"] = marker
    elif damage == "nested":
        env["packages"]["httpx"] = {"user": marker}
    elif damage == "missing":
        del row["results"]
    elif damage == "empty":
        row.update(result={}, results=[{}, {}])
    elif damage == "wrong":
        row["results"][1] = {"sha256": "other"}
    else:
        row.update(result={"count": 1}, results=[{"count": 1}, {"count": True}])
    path = tmp_path / "input.json"
    path.write_text(json.dumps(bad))
    out = tmp_path / "out.json"
    rc = bench.main(
        [
            "compare",
            "--baseline",
            str(path),
            "--candidate",
            str(path),
            "--out",
            str(out),
        ]
    )
    output = capsys.readouterr()
    assert marker not in output.out + output.err + (
        out.read_text() if out.exists() else ""
    )
    assert rc == 1


def test_redacted_saved_diagnostics_are_counted_once_per_failure(tmp_path):
    data = saved({"health": [1.0]})
    message = "private-local-diagnostic"
    data["workloads"]["health"].update(checked=False, errors=[message], failure_count=1)
    data.update(errors=["health: " + message], failure_count=1)
    path = tmp_path / "failed.json"
    path.write_text(json.dumps(data))
    for n in (1, 2):
        merged = bench.merge([bench._saved(path) for _ in range(n)])
        assert (
            merged["failure_count"]
            == merged["workloads"]["health"]["failure_count"]
            == n
        )
        assert message not in json.dumps(merged)


def test_saved_comparison_uses_environment_without_republishing_labels(tmp_path):
    a = saved({"read": [1.0, 2.0]})
    a["environment"]["cpu"] = "Example Processor 42"
    first, second, result = [tmp_path / (name + ".json") for name in ("a", "b", "out")]
    first.write_text(json.dumps(a))
    args = [
        "compare",
        "--baseline",
        str(first),
        "--candidate",
        str(second),
        "--out",
        str(result),
    ]
    for label, code in [("Example Processor 42", 0), ("A different processor", 1)]:
        a["environment"]["cpu"] = label
        second.write_text(json.dumps(a))
        assert bench.main(args) == code
        raw = result.read_text()
        assert label not in raw and "Example Processor 42" not in raw
        assert json.loads(raw)["candidate"]["environment"] == {
            "commit": "c" * 40,
            "uncommitted_changes": False,
        }
