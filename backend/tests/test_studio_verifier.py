# SPDX-License-Identifier: MPL-2.0
"""The standalone inspection shares the original receipt implementation and limits."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import (
    cli,
    handoff,
    inspection,
    reader,
    received,
    releases,
    verifier,
)
from app.services.studio.buyer_schema import MAX_REQUEST
from app.services.studio.safety import MAX_TOTAL, MIB, StudioError

from .test_studio_buyer_transfer import supplier, transfer
from .test_studio_inspection import parts


@pytest.fixture(scope="module")
def sample():
    data = supplier()
    data["buyer"]["require"] = ["reader"]
    with TestClient(app) as client:
        _, archive = transfer(client, data)
    return json.dumps(data["buyer"]).encode(), archive, parts(archive)["product.aasx"]


def test_legacy_imports_still_resolve_to_one_implementation():
    assert verifier.inspect_receipt is inspection.inspect_receipt
    assert handoff.unwrap_delivery is received.unwrap_delivery
    assert handoff.Delivery is received.Delivery


def test_no_clock_or_scope_in_assessment_and_probe_sees_actual_bytes(sample):
    original, archive, product = sample
    observed = []

    def probe(raw, obj, attachments):
        observed.append(raw)
        return reader.independent(raw, obj, attachments)

    pins = releases.pins(releases.CURRENT)
    first, second = (
        verifier.assess_receipt(archive, "zip", original, registry=pins, probe=probe)
        for _ in range(2)
    )
    assert first == second and first["passed"]
    assert observed == [product, product]
    result = verifier.inspect_receipt(archive, "zip", original)
    assert result.pop("checkedAt") and result.pop("scope")
    assert result == first


@pytest.mark.parametrize("required", [True, False])
def test_unavailable_reader_is_explicit_and_never_waives_a_requirement(
    sample, required
):
    original, _, product = sample
    terms = json.loads(original)
    terms["require"] = ["reader"] if required else []
    result = verifier.assess_receipt(
        product,
        "aasx",
        json.dumps(terms).encode(),
        registry=releases.pins(releases.CURRENT),
        probe=None,
    )
    assert result["passed"] is (not required)
    assert result["reader"]["reason"] == "ReaderUnavailable"
    assert any(
        item["severity"] == ("error" if required else "warning")
        and item["group"] == ("buyer" if required else "reader")
        and "unavailable" in item["message"]
        for item in result["issues"]
    )


@pytest.mark.parametrize("pin", [None, "0" * 64])
def test_nonmatching_registry_stops_before_readback(sample, pin):
    original, archive, _ = sample
    restricted = {} if pin is None else {"02006": pin}
    with pytest.raises(releases.ReleaseMismatch, match="registry"):
        verifier.assess_receipt(
            archive,
            "zip",
            original,
            registry=restricted,
            probe=lambda *_: pytest.fail("untrusted guide reached reader"),
        )


def test_trusted_registry_can_only_narrow_the_installed_pins(sample):
    original, _, product = sample
    terms = json.loads(original)
    terms["guides"][0]["releaseHash"] = "0" * 64
    with pytest.raises(StudioError, match="installed release"):
        verifier.assess_receipt(
            product,
            "aasx",
            json.dumps(terms).encode(),
            registry={"02006": "0" * 64},
            probe=None,
        )


def test_file_api_and_command_use_same_original_and_preserve_inputs(
    tmp_path, sample, capsys
):
    original, archive, _ = sample
    order, delivery = tmp_path / "order.JSON", tmp_path / "received.ZIP"
    order.write_bytes(original)
    delivery.write_bytes(archive)
    expected = verifier.inspect_files(order, str(delivery))
    assert cli.main(["inspect", str(order), str(delivery)]) == 0
    actual = json.loads(capsys.readouterr().out)
    for result in (expected, actual):
        assert result.pop("checkedAt")
    assert actual == expected
    assert order.read_bytes() == original and delivery.read_bytes() == archive
    assert sorted(tmp_path.iterdir()) == [order, delivery]


@pytest.mark.parametrize("suffix", ["json", "xml", "aasx", "zip"])
def test_bounded_reads_stop_after_the_first_extra_byte(monkeypatch, suffix):
    limit = MAX_TOTAL + (2 * MIB if suffix == "zip" else 0)
    calls = []

    class Limited(io.BytesIO):
        def read(self, size=-1):
            calls.append(size)
            return b"{}" if len(calls) == 1 else b"x" * size

    monkeypatch.setattr(Path, "is_file", lambda _: True)
    monkeypatch.setattr(Path, "open", lambda *_: Limited())
    with pytest.raises(StudioError, match="size limit"):
        verifier.inspect_files("order.json", f"input.{suffix}")
    assert calls == [MAX_REQUEST + 1, limit + 1]


def test_refusals_do_not_disclose_files_or_paths(tmp_path, capsys):
    order = tmp_path / "sensitive-order.json"
    product = tmp_path / "confidential.aasx"
    for content in [b"private contents", b"x" * (MAX_REQUEST + 1)]:
        order.write_bytes(content)
        product.write_bytes(b"other private contents")
        assert cli.main(["inspect", str(order), str(product)]) == 2
        output = capsys.readouterr()
        assert "private" not in output.out and str(tmp_path) not in output.out
        assert json.loads(output.out)["inspection"] == "refused"
    with pytest.raises(StudioError, match="JSON"):
        verifier.inspect_files("order.txt", product)
    with pytest.raises(StudioError, match="ZIP"):
        verifier.inspect_files(order, "unknown.txt")


def test_required_reader_error_is_counted_even_after_150_warnings(sample, monkeypatch):
    original, _, product = sample
    warnings = [inspection.issue("model", "Advice", warning=True)] * 160
    monkeypatch.setattr(inspection, "evaluate_product", lambda *args: warnings)
    monkeypatch.setattr(inspection, "verify_model", lambda *args: [])
    result = verifier.assess_receipt(
        product, "aasx", original, registry=releases.pins(releases.CURRENT), probe=None
    )
    assert not result["passed"] and result["reader"]["reason"] == "ReaderUnavailable"
    assert result["issues"][0]["group"] == "buyer"
    assert result["issues"][0]["severity"] == "error"
    assert len(result["issues"]) == 150 and result["omittedIssues"] == 11
