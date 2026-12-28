# SPDX-License-Identifier: MPL-2.0
"""Opt-in local BaSyx qualification: STUDIO_TEST_LOCAL_BASYX=1 pytest backend/tests/qualify_basyx.py"""

import contextlib
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from app.services.studio import published
from app.services.studio.delivery import review
from scripts import studio_interop as interop
from scripts import studio_readback as rb

from . import studio_pilot
from .studio_battery import build, order_bytes
from .test_studio_published import GUIDES, product

IMAGE = (
    "eclipsebasyx/aas-environment@sha256:"
    "8b4dcb8a5d1652185fb230a052a5cacd4eea58e4c79ab145e21352afe89f00b3"
)
CID = re.compile(r"[0-9a-f]{64}")


def _docker(*args: str, timeout: float = 60) -> str:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout, check=True
    ).stdout.strip()


@pytest.fixture
def java():
    if os.environ.get("STUDIO_TEST_LOCAL_BASYX") != "1":
        pytest.skip("Set STUDIO_TEST_LOCAL_BASYX=1 to run local BaSyx qualification.")
    if "DOCKER_HOST" in os.environ:
        pytest.fail("Refusing: DOCKER_HOST is set.")
    host = _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not host.startswith("unix://"):
        pytest.fail("Refusing a non-local Docker context.")
    cid = ""
    label = f"studio-qualify-basyx={uuid.uuid4()}"
    try:
        cid = _docker(
            "run",
            "--rm",
            "--detach",
            "--pull=never",
            "--memory=2g",
            f"--label={label}",
            "-p",
            "127.0.0.1::8081",
            IMAGE,
        )
        assert CID.fullmatch(cid), "Unexpected container id."
        bound = _docker("port", cid, "8081/tcp").splitlines()
        port = (
            re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", bound[0])
            if len(bound) == 1
            else None
        )
        assert port and 0 < int(port[1]) < 65536, "Unexpected port binding."
        url = f"http://127.0.0.1:{port[1]}"
        deadline = time.monotonic() + 120
        while True:
            with contextlib.suppress(TimeoutError):
                receiver = interop.Receiver(
                    interop.loopback_target(url), authorization=None, timeout=3
                )
                code, _ = receiver.json("/shells")
                if code == 200:
                    break
            assert time.monotonic() < deadline, "BaSyx did not become ready."
            time.sleep(1)
        yield url
    finally:
        ids = (
            [cid]
            if CID.fullmatch(cid)
            else _docker(
                "ps", "--all", "--filter", f"label={label}", "--quiet", "--no-trunc"
            ).split()
        )
        for found in ids:
            if CID.fullmatch(found):
                _docker("rm", "--force", found)


PROFILE = "basyx-java-explicit-order"
FIXTURES = Path(__file__).parent / "fixtures" / "p402"
LOOPLINE = "3.1"
FORMATS = ("aasx-json", "aasx-xml")


def _check(url, data, order, positive=True, raw_false=True, *, save=None):
    receipt = rb.inspect_receipt(data, "aasx", order)
    assert isinstance(receipt, dict) and receipt.get("passed") is True, receipt
    assert (receipt.get("reader") or {}).get("status") == "passed", receipt
    product = rb.read_product(data, "aasx", receipt["target"])
    result = interop.probe(
        interop.Receiver(interop.loopback_target(url), authorization=None, timeout=150),
        {
            "environment": product.environment,
            "files": [p.as_json() for p in product.parts],
            "package": data,
        },
    )
    assert result["accepted"], result
    report, rebuilt = rb.read_back(
        rb.Repository(interop.loopback_target(url), authorization=None, timeout=150),
        data,
        order,
    )
    assert isinstance(report["rawExact"], bool), report
    assert isinstance(report["restoredExact"], bool), report
    if raw_false:
        assert report["rawExact"] is False, report
    if positive:
        assert report["passed"] is True, report
        assert report["restoredExact"] is True, report
        assert rebuilt == data
        if save is not None:
            save.mkdir(mode=0o700)
            with (save / "rebuilt.aasx").open("xb") as file:
                file.write(rebuilt)
            with (save / "readback.json").open("x", encoding="utf-8") as file:
                print(json.dumps(rb.passed_result(report), sort_keys=True), file=file)
    else:
        assert report["passed"] is False, report
        assert report["restoredExact"] is False, report
        assert rebuilt is None
    return report


def _delivered(body, profile=True):
    if profile:
        body["writerProfile"] = PROFILE
    report, data = review(body, set())
    assert report["ready"] and data, report["issues"][:4]
    return data


@pytest.mark.parametrize("fmt", ("json", "xml"))
@pytest.mark.parametrize(
    "scope,defaults,records,files", [("one", 0, 37, 2), ("five", 20, 136, 3)]
)
def test_pump(java, scope, fmt, defaults, records, files):
    data = (FIXTURES / f"{scope}-{fmt}.aasx").read_bytes()
    order = (FIXTURES / f"{fmt}.request.json").read_bytes()
    report = _check(java, data, order)
    assert report["restoredQualifierDefaults"] == defaults
    assert report["records"] == records
    assert report["verifiedFiles"] == files


@pytest.mark.parametrize("fmt", FORMATS)
def test_loopline_profiled(java, fmt):
    data = _delivered(build(LOOPLINE, fmt))
    _check(java, data, order_bytes(LOOPLINE, fmt))


@pytest.mark.parametrize("fmt", FORMATS)
def test_loopline_unprofiled_mismatch(java, fmt):
    data = _delivered(build(LOOPLINE, fmt), profile=False)
    _check(java, data, order_bytes(LOOPLINE, fmt), positive=False)


@pytest.mark.skipif(
    os.environ.get("STUDIO_TEST_ALL_GUIDES") != "1",
    reason="set STUDIO_TEST_ALL_GUIDES=1 for the guide matrix",
)
@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("code", GUIDES)
def test_guide(java, code, fmt):
    body = product(code, fmt)
    if published.summaries()[code].get("omittedDefinitions"):
        body["buyer"]["require"] = ["reader"]
    data = _delivered(body)
    _check(java, data, json.dumps(body["buyer"]).encode(), raw_false=False)


@pytest.mark.skipif(
    os.environ.get("STUDIO_TEST_PILOT") != "1",
    reason="set STUDIO_TEST_PILOT=1 for the Phase A matrix",
)
@pytest.mark.parametrize("case", studio_pilot.CASES, ids=lambda c: c.name)
def test_pilot(java, case):
    body = studio_pilot.build(case)
    package = _delivered(body)
    downloads = os.environ.get("STUDIO_TEST_PILOT_DOWNLOADS")
    if downloads:
        # Never pass an arbitrary file to the receiver. Its bytes and order
        # must match the pinned synthetic case before any HTTP transfer.
        folder = Path(downloads)
        pins = json.loads(
            (studio_pilot.FIXTURES / "phase-a/expected.json").read_bytes()
        )
        order = (folder / f"{case.name}.request.json").read_bytes()
        uploaded = (folder / f"{case.name}.aasx").read_bytes()
        if (
            order != case.original()
            or uploaded != package
            or studio_pilot.digest(order) != pins[case.name]["order"]
            or studio_pilot.digest(uploaded) != pins[case.name]["product"]
        ):
            raise ValueError("Only pinned synthetic downloads may be replayed.")
        archive = (folder / f"{case.name}.buyer.zip").read_bytes()
        if studio_pilot.handoff.unwrap_delivery(archive).product != uploaded:
            raise ValueError("The browser delivery and its package differ.")
        package = uploaded
    destination = os.environ.get("STUDIO_TEST_PILOT_READBACK")
    if destination and not downloads:
        raise ValueError("Retain a read-back only for pinned browser deliveries.")
    report = _check(
        java,
        package,
        case.original(),
        raw_false=False,
        save=Path(destination) / case.name if destination else None,
    )
    assert report["verifiedFiles"] == len(body["files"])
    print(
        json.dumps(
            {
                "case": case.name,
                "image": IMAGE,
                "browserDownload": bool(downloads),
                **report,
            },
            sort_keys=True,
        )
    )
