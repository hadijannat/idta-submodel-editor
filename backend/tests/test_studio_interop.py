# SPDX-License-Identifier: MPL-2.0
"""
What comes back is compared with what was reviewed, part by part.

The receiver in this file is a stand-in written for these tests. It shows
that the probe finds a loss behind an HTTP 200. It is not evidence about any
real receiver.
"""

from __future__ import annotations

import base64
import copy
import errno
import getpass
import hashlib
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from scripts import studio_interop as interop
from scripts.studio_benchmark import Service

SEED = 20261218
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def offline_hosts(monkeypatch):
    # The only real network allowed here is the ephemeral IPv4 loopback server.
    original = socket.getaddrinfo
    monkeypatch.setattr(socket, "gethostname", lambda: "fictional-hostname.invalid")
    monkeypatch.setattr(getpass, "getuser", lambda: "fictional-login-name")

    def resolve(host, *args, **kwargs):
        if host == "receiver.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.7", 443))]
        assert host in {"127.0.0.1", "::1", "localhost"}, "unexpected name lookup"
        return original(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)


@pytest.fixture(scope="module")
def service() -> Service:
    return Service()


@pytest.fixture(scope="module")
def reviewed(service) -> dict:
    return interop.reviewed_package(service, SEED, "aasx-json")


def facts(reviewed: dict) -> dict:
    return interop.attachments(reviewed["environment"], reviewed["files"])


def both(reviewed: dict, retrieved: dict, files: dict | None = None) -> dict:
    return interop.compare_both(
        reviewed["environment"],
        facts(reviewed),
        retrieved,
        facts(reviewed) if files is None else files,
    )


def nameplate(environment: dict) -> dict:
    return environment["submodels"][0]


def field(environment: dict, id_short: str) -> dict:
    return next(
        element
        for _, element in interop.elements(nameplate(environment))
        if element.get("idShort") == id_short
    )


PARTS = ("model", "identifiers", "references", "semantics", "attachments")


def different(comparison: dict) -> set[str]:
    return {part for part in PARTS if not comparison[part]["matches"]}


# --------------------------------------------------------------------------
# Unit: the comparison
# --------------------------------------------------------------------------


def test_the_same_product_matches_in_every_part(reviewed):
    comparison = both(reviewed, copy.deepcopy(reviewed["environment"]))

    assert comparison["matches"] is True
    assert comparison["equivalent"] is True
    assert different(comparison) == set()
    assert comparison["model"]["records"] == comparison["model"]["exact"] > 30
    assert comparison["identifiers"]["expected"] > 30
    assert comparison["references"]["expected"] > 100
    assert comparison["semantics"]["expected"] > 50
    assert comparison["attachments"]["expected"] == 1


def test_records_may_come_back_in_another_order(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    retrieved["conceptDescriptions"].reverse()

    assert both(reviewed, retrieved)["matches"] is True


def test_a_changed_value_is_a_model_difference_only(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    field(retrieved, "PostalCode")["value"] = "07745"

    comparison = both(reviewed, retrieved)

    assert comparison["matches"] is False
    assert comparison["equivalent"] is False
    assert different(comparison) == {"model"}
    assert comparison["model"]["different"] == [
        f"submodels:{nameplate(retrieved)['id']}"
    ]
    [position] = comparison["model"]["first_differences"]
    assert position.endswith(".value")
    # The report says where, never what.
    assert "07745" not in json.dumps(comparison)
    assert "07743" not in json.dumps(comparison)


def test_a_number_is_not_its_text(reviewed):
    expected = copy.deepcopy(reviewed)
    field(expected["environment"], "PostalCode")["value"] = "7743"
    retrieved = copy.deepcopy(expected["environment"])
    field(retrieved, "PostalCode")["value"] = 7743

    assert different(both(expected, retrieved)) == {"model"}


@pytest.mark.parametrize(("sent", "returned"), [(1, 1.0), (1, True), (0, False)])
def test_a_value_of_another_type_is_named_where_it_stands(sent, returned):
    # Python calls these equal. A receiver that returns one for the other
    # changed the document.
    expected, retrieved = _small(), _small()
    expected["submodels"][0]["submodelElements"][0]["value"] = sent
    retrieved["submodels"][0]["submodelElements"][0]["value"] = returned

    comparison = interop.compare(expected, {}, retrieved, {})

    assert different(comparison) == {"model"}
    assert comparison["model"]["first_differences"] == [
        "submodels:urn:example:interop:submodel.submodelElements[0].value"
    ]


def test_every_changed_record_is_counted_when_more_change_than_are_listed():
    def many(note: str) -> dict:
        return {
            "conceptDescriptions": [
                {
                    "modelType": "ConceptDescription",
                    "id": f"urn:example:c:{i:02d}",
                    "category": note,
                }
                for i in range(interop.SHOWN + 5)
            ]
        }

    comparison = interop.compare(many("a"), {}, many("b"), {})

    assert comparison["model"]["records"] == interop.SHOWN + 5
    assert comparison["model"]["exact"] == 0
    assert len(comparison["model"]["different"]) == interop.SHOWN
    assert len(comparison["model"]["first_differences"]) == interop.SHOWN
    assert comparison["matches"] is False


def test_a_changed_asset_id_is_an_identifier_difference(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    retrieved["assetAdministrationShells"][0]["assetInformation"]["globalAssetId"] += (
        "-x"
    )

    comparison = both(reviewed, retrieved)

    assert different(comparison) == {"model", "identifiers"}
    assert comparison["identifiers"]["counts"]["different"] == 1


def _reference(value: str) -> dict:
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": value}],
    }


def _small() -> dict:
    """A shell with a specific asset ID and a property with two supplemental IDs."""
    return {
        "assetAdministrationShells": [
            {
                "modelType": "AssetAdministrationShell",
                "id": "urn:example:interop:shell",
                "assetInformation": {
                    "assetKind": "Instance",
                    "globalAssetId": "urn:example:interop:asset",
                    "specificAssetIds": [
                        {"name": "serial", "value": "S-1"},
                        {"name": "batch", "value": "B-7"},
                    ],
                },
            }
        ],
        "submodels": [
            {
                "modelType": "Submodel",
                "id": "urn:example:interop:submodel",
                "submodelElements": [
                    {
                        "modelType": "Property",
                        "idShort": "Speed",
                        "valueType": "xs:int",
                        "value": "3",
                        "supplementalSemanticIds": [
                            _reference("urn:example:interop:meaning:1"),
                            _reference("urn:example:interop:meaning:2"),
                        ],
                    }
                ],
            }
        ],
    }


def test_nested_projections_share_the_payload_and_detect_the_changed_leaf():
    def nested(value):
        model = _small()
        model["conceptDescriptions"] = []
        asset = model["assetAdministrationShells"][0]["assetInformation"]
        specific = asset["specificAssetIds"][0]
        ref = _reference(value)
        for _ in range(40):
            ref = _reference("urn:example:parent") | {"referredSemanticId": ref}
        specific["semanticId"] = ref
        return model, specific, ref

    text = "ö" * 4096
    expected, specific, ref = nested(text)
    interop._bound_model(expected)
    # Keep one decoded tree. Serializing each ancestor would copy the text 41 times.
    prefix = "assetAdministrationShells:urn:example:interop:shell."
    path = prefix + "assetInformation.specificAssetIds[0]"
    assert interop.identifiers(expected)[prefix + "specificAssetIds[0]"] is specific
    assert interop.semantics(expected)[path]["semanticId"] is ref
    refs = interop.references(expected)
    key = path + ".semanticId"
    while True:
        assert refs[key] is ref
        if "referredSemanticId" not in ref:
            break
        ref = ref["referredSemanticId"]
        key += ".referredSemanticId"
    assert interop.compare(expected, {}, copy.deepcopy(expected), {})["matches"]
    retrieved, _, _ = nested(text + "x")
    result = interop.compare(expected, {}, retrieved, {})
    assert different(result) == {"model", "references", "semantics", "identifiers"}
    assert result["references"]["counts"]["different"] == 41


@pytest.mark.parametrize("other", [True, 1.0, "1"])
def test_projections_distinguish_the_types_of_nested_values(other):
    def with_type(value):
        model = _small()
        specific = model["assetAdministrationShells"][0]["assetInformation"][
            "specificAssetIds"
        ][0]
        specific["semanticId"] = _reference("urn:example:ref")
        specific["semanticId"]["keys"][0]["value"] = value
        return model

    result = interop.compare(with_type(1), {}, with_type(other), {})
    assert different(result) == {"model", "references", "semantics", "identifiers"}


def test_a_changed_specific_asset_id_is_an_identifier_difference():
    expected, retrieved = _small(), _small()
    asset = retrieved["assetAdministrationShells"][0]["assetInformation"]
    asset["specificAssetIds"][1]["value"] = "B-8"

    comparison = interop.compare(expected, {}, retrieved, {})

    assert different(comparison) == {"model", "identifiers"}
    assert comparison["identifiers"]["different"] == [
        "assetAdministrationShells:urn:example:interop:shell.specificAssetIds[1]"
    ]
    assert comparison["identifiers"]["expected"] == 5
    assert "B-7" not in json.dumps(comparison) and "B-8" not in json.dumps(comparison)

    del asset["specificAssetIds"][1]
    comparison = interop.compare(expected, {}, retrieved, {})
    assert comparison["identifiers"]["counts"]["missing"] == 1


def test_a_changed_supplemental_semantic_id_is_a_semantic_difference():
    expected, retrieved = _small(), _small()
    speed = retrieved["submodels"][0]["submodelElements"][0]
    speed["supplementalSemanticIds"][1] = _reference("urn:example:interop:other")

    comparison = interop.compare(expected, {}, retrieved, {})

    assert different(comparison) == {"model", "references", "semantics"}
    assert comparison["semantics"]["different"] == [
        "submodels:urn:example:interop:submodel.submodelElements[0]"
    ]

    # The same two in another order: different as written, the same set.
    speed["supplementalSemanticIds"] = list(
        reversed(
            expected["submodels"][0]["submodelElements"][0]["supplementalSemanticIds"]
        )
    )
    comparison = interop.compare_both(expected, {}, retrieved, {})
    assert comparison["matches"] is False
    assert comparison["equivalent"] is True


def test_a_record_under_another_id_is_missing_and_unexpected(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    nameplate(retrieved)["id"] += "-copy"

    comparison = both(reviewed, retrieved)

    assert {"model", "identifiers"} <= different(comparison)
    assert comparison["model"]["missing"] == [
        f"submodels:{nameplate(reviewed['environment'])['id']}"
    ]
    assert comparison["model"]["unexpected"] == [
        f"submodels:{nameplate(retrieved)['id']}"
    ]
    assert comparison["identifiers"]["counts"] == {
        "missing": 1,
        "different": 0,
        "unexpected": 1,
    }


def test_a_shell_that_points_elsewhere_is_a_reference_difference(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    retrieved["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"] += (
        "-x"
    )

    comparison = both(reviewed, retrieved)

    assert different(comparison) == {"model", "references"}
    assert comparison["references"]["counts"]["different"] == 1


def test_a_dropped_semantic_id_is_a_semantic_difference(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    del field(retrieved, "ManufacturerName")["semanticId"]

    comparison = both(reviewed, retrieved)

    assert different(comparison) == {"model", "references", "semantics"}
    assert comparison["semantics"]["counts"] == {
        "missing": 1,
        "different": 0,
        "unexpected": 0,
    }
    assert comparison["references"]["counts"] == {
        "missing": 1,
        "different": 0,
        "unexpected": 0,
    }


def test_a_changed_definition_is_a_semantic_difference(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    definition = next(
        d
        for d in retrieved["conceptDescriptions"]
        if d.get("embeddedDataSpecifications")
    )
    content = definition["embeddedDataSpecifications"][0]["dataSpecificationContent"]
    content["preferredName"] = [{"language": "en", "text": "Another meaning"}]

    comparison = both(reviewed, retrieved)

    assert different(comparison) == {"model", "semantics"}


def test_a_dropped_definition_is_missing_in_three_parts(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    dropped = retrieved["conceptDescriptions"].pop()

    comparison = both(reviewed, retrieved)

    assert comparison["model"]["missing"] == [f"conceptDescriptions:{dropped['id']}"]
    assert {"model", "identifiers", "semantics"} <= different(comparison)


def test_an_added_default_is_different_and_equivalent(reviewed):
    expected = copy.deepcopy(reviewed)
    del nameplate(expected["environment"])["kind"]
    retrieved = copy.deepcopy(expected["environment"])
    nameplate(retrieved)["kind"] = "Instance"

    comparison = both(expected, retrieved)

    assert comparison["matches"] is False
    assert comparison["equivalent"] is True
    assert different(comparison) == {"model"}


def test_another_kind_is_not_a_default(reviewed):
    expected = copy.deepcopy(reviewed)
    del nameplate(expected["environment"])["kind"]
    retrieved = copy.deepcopy(expected["environment"])
    nameplate(retrieved)["kind"] = "Template"

    comparison = both(expected, retrieved)

    assert comparison["matches"] is False
    assert comparison["equivalent"] is False


def test_a_set_in_another_order_is_different_and_equivalent(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    several = next(
        d for d in retrieved["conceptDescriptions"] if len(d.get("isCaseOf", [])) > 1
    )
    several["isCaseOf"].reverse()

    comparison = both(reviewed, retrieved)

    assert comparison["matches"] is False
    assert comparison["equivalent"] is True
    assert different(comparison) == {"model", "references", "semantics"}
    assert all(comparison["as_the_metamodel_reads"].values())


def test_elements_in_another_order_are_not_equivalent(reviewed):
    retrieved = copy.deepcopy(reviewed["environment"])
    nameplate(retrieved)["submodelElements"].reverse()

    comparison = both(reviewed, retrieved)

    assert comparison["matches"] is False
    assert comparison["equivalent"] is False


@pytest.mark.parametrize(
    ("change", "counts"),
    [
        (lambda files, key: files[key].update(sha256="0" * 64), {"different": 1}),
        (lambda files, key: files.pop(key), {"missing": 1}),
        (lambda files, key: files.update(other=files[key]), {"unexpected": 1}),
        (lambda files, key: files[key].update(media="image/png"), {"different": 1}),
    ],
    ids=["other-bytes", "missing", "unexpected", "other-media-type"],
)
def test_an_attachment_that_differs_is_an_attachment_difference(
    reviewed, change, counts
):
    files = copy.deepcopy(facts(reviewed))
    [key] = files
    change(files, key)

    comparison = both(reviewed, copy.deepcopy(reviewed["environment"]), files)

    assert different(comparison) == {"attachments"}
    assert comparison["equivalent"] is False
    assert (
        comparison["attachments"]["counts"]
        == {
            "missing": 0,
            "different": 0,
            "unexpected": 0,
        }
        | counts
    )


def test_a_route_that_reports_no_media_type_is_compared_by_digest(reviewed):
    files = {key: {"sha256": part["sha256"]} for key, part in facts(reviewed).items()}

    assert (
        both(reviewed, copy.deepcopy(reviewed["environment"]), files)["matches"] is True
    )


def test_an_attachment_is_named_by_submodel_and_path(reviewed):
    [where] = facts(reviewed)
    submodel = nameplate(reviewed["environment"])

    assert where == f"submodels:{submodel['id']}:CompanyLogo"
    assert facts(reviewed)[where] == {
        "sha256": reviewed["files"][0]["sha256"],
        "media": "image/svg+xml",
    }


def test_paths_follow_lists_by_position():
    submodel = {
        "modelType": "Submodel",
        "submodelElements": [
            {
                "modelType": "SubmodelElementList",
                "idShort": "Files",
                "value": [
                    {"modelType": "SubmodelElementCollection", "value": []},
                    {
                        "modelType": "SubmodelElementCollection",
                        "value": [
                            {"modelType": "File", "idShort": "Sheet", "value": "/a.pdf"}
                        ],
                    },
                ],
            },
            {
                "modelType": "Entity",
                "idShort": "Part",
                "statements": [{"modelType": "Property", "idShort": "Mass"}],
            },
        ],
    }

    assert [path for path, _ in interop.elements(submodel)] == [
        "Files",
        "Files[0]",
        "Files[1]",
        "Files[1].Sheet",
        "Part",
        "Part.Mass",
    ]


def test_a_blob_is_compared_by_its_content():
    content = b"fictional"
    environment = {
        "submodels": [
            {
                "modelType": "Submodel",
                "id": "urn:example:s",
                "submodelElements": [
                    {
                        "modelType": "Blob",
                        "idShort": "Seal",
                        "contentType": "text/plain",
                        "value": base64.b64encode(content).decode(),
                    }
                ],
            }
        ]
    }

    assert interop.attachments(environment, []) == {
        "submodels:urn:example:s:Seal": {
            "sha256": hashlib.sha256(content).hexdigest(),
            "media": "text/plain",
        }
    }


def test_the_fictional_product_is_the_same_for_the_same_seed(service, reviewed):
    again = interop.reviewed_package(service, SEED, "aasx-json")
    other = interop.reviewed_package(service, SEED + 1, "aasx-json")

    assert again["sha256"] == reviewed["sha256"]
    assert again["environment"] == reviewed["environment"]
    assert other["sha256"] != reviewed["sha256"]
    for record in interop.identifiers(reviewed["environment"]).values():
        if isinstance(record, str) and record.startswith("urn:"):
            assert record.startswith("urn:example:")


# --------------------------------------------------------------------------
# Local routes: Studio's own reader and BaSyx Python
# --------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_the_service_returns_the_reviewed_product_exactly(service, fmt):
    package = interop.reviewed_package(service, SEED, fmt)

    comparison = interop.through_local_api(service, package)

    assert comparison["matches"] is True, comparison


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_basyx_returns_an_equivalent_product(service, fmt):
    package = interop.reviewed_package(service, SEED, fmt)

    comparison = interop.through_sdk(package)

    assert comparison["equivalent"] is True, comparison
    assert comparison["identifiers"]["matches"] is True
    assert comparison["attachments"]["matches"] is True
    assert comparison["attachments"]["expected"] == 1
    # The SDK exposes isCaseOf as a set. Compare its members, then pin every
    # remaining difference, including a default omitted by the SDK writer.
    assert comparison["sdk_unordered"] == ["ConceptDescription.isCaseOf"]
    check_sdk(comparison, nameplate(package["environment"])["id"])


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("change", ["model", "attachment", "both"])
def test_basyx_sees_a_changed_package(service, fmt, change):
    package = interop.reviewed_package(service, SEED, fmt)
    claimed = copy.deepcopy(package)
    if change != "attachment":
        field(claimed["environment"], "PostalCode")["value"] = "07745"
    if change != "model":
        claimed["files"][0]["sha256"] = "0" * 64

    comparison = interop.through_sdk(claimed)

    assert comparison["equivalent"] is False
    assert comparison["as_the_metamodel_reads"]["model"] is (change == "attachment")
    assert comparison["attachments"]["matches"] is (change == "model")
    assert comparison["model"]["difference_count"] == (
        1 if change == "attachment" else 2
    )


class Changed:
    """The service, with one of its answers changed on the way back."""

    def __init__(self, real: Service, change) -> None:
        self.real = real
        self.change = change

    def get(self, path: str, **params: str):
        return self.real.get(path, **params)

    def post(self, path: str, body: dict, **params: str) -> dict:
        return self.change(path, self.real.post(path, body, **params))

    def upload(self, path: str, files: dict, **params: str) -> dict:
        return self.change(path, self.real.upload(path, files, **params))


def test_a_product_that_is_not_ready_is_not_compared(service):
    def not_ready(path: str, answer: dict) -> dict:
        return answer | {"ready": False} if path == "/review" else answer

    def with_an_error(path: str, answer: dict) -> dict:
        if path == "/review":
            answer["issues"] = [{"severity": "error", "message": "fictional"}]
        return answer

    for change in (not_ready, with_an_error):
        with pytest.raises(AssertionError, match="the product is not ready"):
            interop.reviewed_package(Changed(service, change), SEED, "aasx-json")


def test_a_package_with_another_digest_is_not_compared(service):
    def other_digest(path: str, answer: dict) -> dict:
        return answer | {"sha256": "0" * 64} if path == "/review" else answer

    with pytest.raises(AssertionError, match="the reported digest is wrong"):
        interop.reviewed_package(Changed(service, other_digest), SEED, "aasx-json")


def test_what_the_service_reopens_is_what_is_compared(service, reviewed):
    def reopened_changed(path: str, answer: dict) -> dict:
        if path == "/open":
            field(answer["environment"], "PostalCode")["value"] = "07745"
        return answer

    def reopened_without_file(path: str, answer: dict) -> dict:
        if path == "/open":
            answer["files"] = []
        return answer

    changed = interop.through_local_api(Changed(service, reopened_changed), reviewed)
    without = interop.through_local_api(
        Changed(service, reopened_without_file), reviewed
    )

    assert different(changed) == {"model"}
    assert different(without) == {"attachments"}
    assert without["attachments"]["missing"] == list(facts(reviewed))


def test_a_file_element_that_names_no_part_carries_no_attachment(reviewed):
    environment = copy.deepcopy(reviewed["environment"])
    logo = field(environment, "CompanyLogo")

    for value in ("https://example.com/logo.svg", "/aasx/files/other.svg", "", None):
        logo["value"] = value

        assert interop.attachments(environment, reviewed["files"]) == {}

    del logo["value"]
    assert interop.attachments(environment, reviewed["files"]) == {}
    assert len(facts(reviewed)) == 1


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_the_local_report_names_its_tiers_and_no_machine(
    tmp_path, capsys, service, fmt
):
    out = tmp_path / "interop.json"

    code = interop.main(["local", "--format", fmt, "--out", str(out)])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0
    assert [entry["tier"] for entry in report["results"]] == [
        "local-api",
        "sdk-read-back",
    ]
    assert report["input"] == "synthetic"
    assert report["seed"] == SEED
    assert set(report["environment"]) >= {"commit", "python", "packages"}
    assert str(tmp_path) not in out.read_text(encoding="utf-8")
    assert_private(report)
    check = interop.reviewed_package(service, SEED, fmt)
    from app.services.studio.package import unpack

    assert unpack(check["package"])[1] == fmt.removeprefix("aasx-")
    for entry in report["results"]:
        assert entry["format"] == fmt
        assert entry["package_sha256"] == check["sha256"]
    assert f"| local-api | {fmt} | matches |" in capsys.readouterr().err
    # The omitted default fails only when exactness is asked for.
    assert interop.main(["local", "--format", fmt, "--exact", "--out", str(out)]) == 1


# --------------------------------------------------------------------------
# The probe, against a stand-in receiver on this machine
# --------------------------------------------------------------------------


class StandIn(ThreadingHTTPServer):
    """
    Answers like the HTTP interface of a repository, for these tests only.

    It holds what Studio read from a package and returns it by ID. ``fault``
    makes it lose or change something while it still answers 200.
    """

    daemon_threads = True

    def __init__(self, known: dict[str, dict], fault: str | None = None) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.known = known
        self.fault = fault
        self.held: dict[str, dict] = {}
        self.files: dict[str, bytes] = {}
        self.seen: list[tuple[str, str, dict[str, str]]] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


def _decode(step: str) -> str:
    return base64.urlsafe_b64decode(step + "=" * (-len(step) % 4)).decode()


class _Handler(BaseHTTPRequestHandler):
    server: StandIn

    def log_message(self, *args: object) -> None:
        pass

    def _send(
        self, status: int, body: bytes = b"", media: str = "application/json"
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value: object) -> None:
        self._send(200, json.dumps(value).encode())

    def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
        self.server.seen.append(("POST", self.path, dict(self.headers.items())))
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.server.fault == "refuse":
            return self._send(500, b'{"message":"no"}')
        if (self.server.fault or "").startswith("redirect-upload-"):
            # To a list this stand-in does answer, so that a client that
            # follows the redirect is seen a second time.
            self.send_response(int(self.server.fault.rsplit("-", 1)[1]))
            self.send_header("Location", self.server.url + "/shells")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
        part = body.split(b"--" + boundary)[1]
        head, _, content = part.partition(b"\r\n\r\n")
        content = content[: -len(b"\r\n")]
        package = self.server.known.get(hashlib.sha256(content).hexdigest())
        if self.path != "/upload" or b'name="file"' not in head or package is None:
            return self._send(400, b'{"message":"not the package"}')
        environment = copy.deepcopy(package["environment"])
        for kind in interop.ROOTS:
            for record in environment.get(kind, []):
                self.server.held[f"{kind}:{record['id']}"] = record
        submodel = environment["submodels"][0]
        for part_ in package["files"]:
            self.server.files[f"{submodel['id']}:CompanyLogo"] = base64.b64decode(
                part_["data"]
            )
        self._apply_fault(environment)
        return self._send(200, b"true")

    def _apply_fault(self, environment: dict) -> None:
        fault = self.server.fault
        submodel = environment["submodels"][0]
        if fault == "drop-attachment":
            self.server.files.clear()
        elif fault == "change-attachment":
            for key in self.server.files:
                self.server.files[key] += b"\n"
        elif fault == "drop-semantics":
            del submodel["submodelElements"][0]["semanticId"]
        elif fault == "change-asset-id":
            environment["assetAdministrationShells"][0]["assetInformation"][
                "globalAssetId"
            ] += "x"
        elif fault == "long-parent":
            submodel["private-" + "x" * 4096] = [
                {"type": "ModelReference", "keys": []} for _ in range(256)
            ]
        elif fault == "shell-ids-string":
            environment["assetAdministrationShells"][0]["assetInformation"][
                "specificAssetIds"
            ] = "private-value"
        elif fault == "entity-ids-object":
            submodel["submodelElements"].append(
                {
                    "modelType": "Entity",
                    "idShort": "Drive",
                    "specificAssetIds": {"private-key": 1},
                }
            )
        elif fault == "unexpected-text":
            submodel["private-label"] = {
                "semanticId": {"type": "ModelReference", "keys": []},
                "value": "private-value",
            }
            submodel["submodelElements"].append(
                {"modelType": "Blob", "idShort": "private-path", "value": "YQ=="}
            )
        elif fault == "wrong-lookup":
            submodel["id"] = "urn:example:private-record"
        elif fault == "reorder-elements":
            submodel["submodelElements"].reverse()
        elif fault == "reorder-set":
            for record in environment["conceptDescriptions"]:
                record.get("isCaseOf", []).reverse()
        elif fault == "drop-definition":
            last = environment["conceptDescriptions"][-1]
            del self.server.held[f"conceptDescriptions:{last['id']}"]
        elif fault == "truncate-value":
            for element in submodel["submodelElements"]:
                if isinstance(element.get("value"), str):
                    element["value"] = element["value"][:3]
        elif fault == "preloaded":
            self.server.held["submodels:urn:example:preloaded"] = {
                "modelType": "Submodel",
                "id": "urn:example:preloaded",
            }

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        self.server.seen.append(("GET", self.path, dict(self.headers.items())))
        path, _, query = self.path.partition("?")
        if self.server.fault == "preflight-refused":
            return self._send(403)
        if (
            self.server.fault == "redirect-reads"
            and self.server.held
            and "moved=1" not in query
        ):
            self.send_response(302)
            self.send_header("Location", self.server.url + "/shells?moved=1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        steps = path.strip("/").split("/")
        kinds = {route: kind for kind, route in interop.ROUTES.items()}
        if steps[0] not in kinds:
            return self._send(404)
        kind = kinds[steps[0]]
        if len(steps) == 1:
            options = urllib.parse.parse_qs(query)
            if self.server.fault == "missing-list":
                return self._json({"result": []})
            if self.server.fault == "duplicate-list":
                return self._json({"result": [{"id": "copy"}, {"id": "copy"}]})
            if self.server.fault == "repeated-cursor":
                return self._json(
                    {
                        "result": [
                            {"id": f"urn:example:other:{len(self.server.seen)}"}
                        ],
                        "paging_metadata": {"cursor": "personal-marker"},
                    }
                )
            start = int(options.get("cursor", ["0"])[0])
            size = min(int(options.get("limit", ["100"])[0]), 10)
            records = [
                r for name, r in self.server.held.items() if name.startswith(kind + ":")
            ]
            page = {"result": records[start : start + size], "paging_metadata": {}}
            if self.server.fault in ("NaN", "Infinity", "-Infinity"):
                # All the requested IDs are present, but the page is not JSON.
                page["extra"] = float(self.server.fault)
            if start + size < len(records):
                page["paging_metadata"]["cursor"] = str(start + size)
            return self._json(page)
        identifier = _decode(steps[1])
        if len(steps) == 2:
            record = self.server.held.get(f"{kind}:{identifier}")
            if record and kind == "submodels":
                if self.server.fault == "truncated":
                    body = json.dumps(record).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body) + 10))
                    self.end_headers()
                    self.wfile.write(body)
                    return None
                if self.server.fault == "duplicate-key":
                    body = '{"id":"other",' + json.dumps(record)[1:]
                    return self._send(200, body.encode())
            return self._json(record) if record else self._send(404)
        if steps[2] == "submodel-elements" and steps[-1] == "attachment":
            content = self.server.files.get(
                f"{identifier}:{urllib.parse.unquote(steps[3])}"
            )
            if content is None:
                return self._send(404)
            return self._send(200, content, "application/octet-stream")
        return self._send(404)


@pytest.fixture
def stand_in(service, reviewed):
    servers: list[StandIn] = []

    def start(fault: str | None = None, *, package=reviewed) -> StandIn:
        opened = service.upload(
            "/open", {"file": ("product.aasx", package["package"])}, purpose="open"
        )
        known = {
            package["sha256"]: {
                "environment": opened["environment"],
                "files": opened["files"],
            }
        }
        server = StandIn(known, fault)
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def run_probe(
    server: StandIn, reviewed: dict, **options
) -> tuple[dict, interop.Receiver]:
    target = interop.check_target(
        server.url,
        "stock",
        authorized_disposable=True,
        allow_remote=False,
        patch_note="",
    )
    receiver = interop.Receiver(
        target, authorization=options.pop("authorization", None), timeout=10
    )
    return interop.probe(receiver, reviewed, **options), receiver


def test_a_faithful_stand_in_matches_exactly(stand_in, reviewed):
    server = stand_in()

    outcome, receiver = run_probe(server, reviewed)

    assert outcome["accepted"] is True
    assert outcome["verdict"] == "matches exactly"
    assert outcome["comparison"]["matches"] is True
    assert outcome["retrieval_statuses"] == {"200": 38}
    listed = outcome["listed"]
    assert listed["shells"] == {
        "status": 200,
        "records": 1,
        "complete": True,
        "of_this_product": 1,
        "other": 0,
    }
    # Thirty-five definitions come ten to a page, and every page is collected.
    assert listed["concept-descriptions"]["records"] == 35
    assert listed["concept-descriptions"]["complete"] is True
    pages = [
        path
        for method, path, _ in server.seen
        if path.startswith("/concept-descriptions?")
    ]
    assert len(pages) == 4
    assert_preflight(server, reviewed)
    assert all(entry.get("status") == 404 for entry in receiver.log[:37])
    assert all(entry.get("status") == 200 for entry in receiver.log[37:])
    assert all("cursor" not in entry["path"] for entry in receiver.log)
    methods = {method for method, _, _ in server.seen}
    assert methods == {"POST", "GET"}


@pytest.mark.parametrize(
    ("fault", "parts"),
    [
        ("drop-attachment", {"attachments"}),
        ("change-attachment", {"attachments"}),
        ("drop-semantics", {"model", "references", "semantics"}),
        ("change-asset-id", {"model", "identifiers"}),
        ("reorder-elements", {"model", "references", "semantics"}),
        ("drop-definition", {"model", "identifiers", "references", "semantics"}),
        ("truncate-value", {"model"}),
    ],
)
def test_a_loss_behind_http_200_is_found(stand_in, reviewed, fault, parts):
    server = stand_in(fault)

    outcome, _ = run_probe(server, reviewed)

    # The upload was accepted, and that alone says nothing.
    assert outcome["upload_status"] == 200
    assert outcome["accepted"] is True
    assert outcome["verdict"] == "accepted, but different"
    assert outcome["comparison"]["equivalent"] is False
    assert different(outcome["comparison"]) == parts


def test_a_set_returned_in_another_order_is_equivalent_and_not_exact(
    stand_in, reviewed
):
    outcome, _ = run_probe(stand_in("reorder-set"), reviewed)

    assert outcome["comparison"]["matches"] is False
    assert outcome["comparison"]["equivalent"] is True
    assert outcome["verdict"].startswith("equivalent")


def test_records_that_were_there_before_are_counted_apart(stand_in, reviewed):
    outcome, _ = run_probe(stand_in("preloaded"), reviewed)

    assert outcome["comparison"]["matches"] is True
    assert outcome["listed"]["submodels"]["of_this_product"] == 1
    assert outcome["listed"]["submodels"]["other"] == 1


def test_a_refusal_is_reported_and_nothing_is_fetched(stand_in, reviewed):
    server = stand_in("refuse")

    outcome, _ = run_probe(server, reviewed)

    assert outcome == {
        "upload_status": 500,
        "accepted": False,
        "verdict": "not accepted",
    }
    assert_preflight(server, reviewed)
    assert [method for method, _, _ in server.seen[37:]] == ["POST"]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_reported_and_not_followed(stand_in, reviewed, status):
    # urllib follows 301, 302 and 303 after a POST with a GET of its own.
    server = stand_in(f"redirect-upload-{status}")

    outcome, receiver = run_probe(server, reviewed, authorization="Bearer fictional")

    assert outcome["upload_status"] == status
    assert outcome["accepted"] is False
    assert_preflight(server, reviewed)
    assert [method for method, _, _ in server.seen[37:]] == ["POST"]
    assert len(receiver.log) == 38


def test_read_redirect_destination_is_independent_of_the_requested_path(stand_in):
    server = stand_in("redirect-reads")
    server.held["submodels:urn:example:held"] = {"id": "urn:example:held"}
    for path in ("/submodels", "/concept-descriptions?limit=10"):
        client = http.client.HTTPConnection(*server.server_address, timeout=2)
        try:
            client.request("GET", path)
            response = client.getresponse()
            assert response.status == 302
            assert response.getheader("Location") == server.url + "/shells?moved=1"
        finally:
            client.close()


def test_a_redirected_read_is_a_record_that_did_not_come_back(stand_in, reviewed):
    server = stand_in("redirect-reads")

    outcome, receiver = run_probe(server, reviewed, authorization="Bearer fictional")

    # The stand-in would answer the second address. It is never asked.
    assert all("moved=1" not in path for _, path, _ in server.seen)
    assert len(server.seen) == len(receiver.log)
    assert set(outcome["retrieval_statuses"]) == {"302"}
    assert outcome["verdict"] == "accepted, but different"
    assert outcome["comparison"]["model"]["missing"]
    assert all(pages["complete"] is False for pages in outcome["listed"].values())


def test_an_answer_longer_than_the_limit_is_not_read(stand_in, reviewed, monkeypatch):
    server = stand_in()
    faithful, _ = run_probe(server, reviewed)
    assert faithful["verdict"] == "matches exactly"
    # The upload is answered in four bytes. Every record is longer than this.
    server = stand_in()
    monkeypatch.setattr(interop, "MAX_RESPONSE", 40)

    outcome, receiver = run_probe(server, reviewed)

    assert outcome["accepted"] is True
    assert set(outcome["retrieval_statuses"]) == {"0"}
    assert outcome["verdict"] == "accepted, but different"
    assert all(entry["bytes"] <= 40 for entry in receiver.log if entry["status"])
    assert {entry["status"] for entry in receiver.log[38:]} == {0}
    assert all(
        entry["bytes"] == 41 and entry["error"] == "Response exceeds size limit"
        for entry in receiver.log[38:]
    )


def test_oversized_response_records_the_bytes_read_and_discards_the_content(
    monkeypatch,
):
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    r = interop.Receiver(target, authorization=None, timeout=30)
    monkeypatch.setattr(interop, "MAX_RESPONSE", 6)
    response = MagicMock(code=200, length=None)
    response.__enter__.return_value = response
    source = io.BytesIO(b"abcdefghij")
    response.read1.side_effect = source.read1
    r.opener.open = Mock(return_value=response)
    assert r.request("GET", "/shells") == (0, b"")
    assert source.tell() == r.log[0]["bytes"] == 7
    assert r.log[0]["error"] == "Response exceeds size limit"


def test_a_target_that_is_not_there_is_reported(reviewed, monkeypatch):
    target = interop.check_target(
        "http://127.0.0.1:9",
        "stock",
        authorized_disposable=True,
        allow_remote=False,
        patch_note="",
    )
    receiver = interop.Receiver(target, authorization=None, timeout=2)

    monkeypatch.setattr(receiver.opener, "open", Mock(side_effect=OSError("offline")))
    outcome = interop.probe(receiver, reviewed)
    assert outcome["verdict"] == "not comparable: absence unconfirmed"
    assert outcome["accepted"] is False
    assert all(item["method"] == "GET" for item in receiver.log)
    assert set(receiver.log[0]) >= {"method", "path", "error"}


def test_another_upload_route_and_field_can_be_named(stand_in, reviewed):
    server = stand_in()

    outcome, _ = run_probe(
        server, reviewed, upload_path="/packages", upload_field="aasx"
    )

    # The stand-in only takes /upload and the field "file".
    assert outcome["upload_status"] == 400
    assert_preflight(server, reviewed)
    assert server.seen[37][1] == "/packages"


def test_the_authorization_is_sent_and_never_written_down(stand_in, service, reviewed):
    server = stand_in()

    report = interop.receiver_report(
        server.url + "/",
        "patched",
        seed=SEED,
        formats=["aasx-json"],
        receiver_name="stand-in for the tests",
        authorized_disposable=True,
        patch_note="answers from memory",
        authorization="Bearer fictional-secret",
        service_factory=lambda: service,
    )

    text = json.dumps(report)
    assert all(
        headers.get("Authorization") == "Bearer fictional-secret"
        for *_, headers in server.seen
    )
    assert "fictional-secret" not in text
    assert report["receiver"] == {
        "tier": "patched-receiver",
        "name": "stand-in for the tests",
        "address": f"127.0.0.1:{server.server_address[1]}",
        "patch": "answers from memory",
        "authorization_sent": True,
    }
    [entry] = report["results"]
    assert entry["tier"] == "patched-receiver"
    assert entry["verdict"] == "matches exactly"
    assert entry["package_sha256"] == reviewed["sha256"]
    assert_preflight(server, reviewed)
    assert entry["requests"][37]["method"] == "POST"
    assert_private(report)
    assert interop.failed(report) is False


def test_the_report_of_a_loss_fails(stand_in, service):
    server = stand_in("drop-attachment")

    report = interop.receiver_report(
        server.url,
        "stock",
        seed=SEED,
        formats=["aasx-json"],
        receiver_name="stand-in for the tests",
        authorized_disposable=True,
        service_factory=lambda: service,
    )

    assert interop.failed(report) is True
    assert (
        "| stock-receiver | aasx-json | matches | matches | matches | matches | different |"
        in (interop.summary(report))
    )


def test_no_authorization_is_sent_unless_given(stand_in, reviewed):
    server = stand_in()

    run_probe(server, reviewed)

    assert all("Authorization" not in headers for *_, headers in server.seen)


# --------------------------------------------------------------------------
# A probe starts only when the target is named and allowed
# --------------------------------------------------------------------------

ALLOWED = {"authorized_disposable": True, "allow_remote": False, "patch_note": ""}


@pytest.mark.parametrize(
    ("url", "tier", "options", "reason"),
    [
        (
            "http://127.0.0.1:8081",
            "stock",
            {"authorized_disposable": False},
            "authorized",
        ),
        ("http://127.0.0.1:8081", "local", {}, "tier"),
        ("http://127.0.0.1:8081", "patched", {}, "patch-note"),
        ("http://127.0.0.1:8081", "patched", {"patch_note": "  "}, "patch-note"),
        ("http://127.0.0.1:8081", "live", {"allow_remote": True}, "not live"),
        ("http://receiver.example:8081", "stock", {}, "this machine"),
        (
            "http://receiver.example:8081",
            "patched",
            {"patch_note": "x"},
            "this machine",
        ),
        ("http://192.0.2.7:8081", "stock", {}, "this machine"),
        ("http://127.0.0.1.example:8081", "stock", {}, "this machine"),
        ("http://[2001:db8::1]:8081", "stock", {}, "this machine"),
        ("https://receiver.example", "live", {}, "allow-remote"),
        ("http://receiver.example", "live", {"allow_remote": True}, "https"),
        ("ftp://127.0.0.1/", "stock", {}, "http or https"),
        ("file:///etc/passwd", "stock", {}, "http or https"),
        ("127.0.0.1:8081", "stock", {}, "http or https"),
        ("http://user:secret@127.0.0.1:8081", "stock", {}, "without a user"),
        ("http://127.0.0.1:8081/?token=1", "stock", {}, "without a user"),
        ("http://127.0.0.1:8081/#x", "stock", {}, "without a user"),
        ("http://127.0.0.1:port", "stock", {}, "port"),
        ("http://", "stock", {}, "http or https"),
    ],
)
def test_a_probe_does_not_start(url, tier, options, reason):
    with pytest.raises(interop.Refused, match=reason):
        interop.check_target(url, tier, **(ALLOWED | options))


@pytest.mark.parametrize(
    ("url", "tier", "options"),
    [
        ("http://127.0.0.1:8081", "stock", {}),
        ("http://localhost:8081/base", "stock", {}),
        ("http://[::1]:8081", "stock", {}),
        ("https://127.0.0.1:8443", "patched", {"patch_note": "returns sets sorted"}),
        ("https://receiver.example/aas", "live", {"allow_remote": True}),
    ],
)
def test_a_probe_may_start(url, tier, options):
    target = interop.check_target(url, tier, **(ALLOWED | options))

    assert target.hostname


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("127.8.9.1", True),
        ("::1", True),
        ("localhost", True),
        ("LOCALHOST.example", False),
        ("0.0.0.0", False),
        ("10.0.0.1", False),
        ("169.254.169.254", False),
        ("example.com", False),
        ("", False),
        (None, False),
    ],
)
def test_only_this_machine_is_local(host, expected):
    assert interop.is_loopback(host) is expected


def test_the_command_refuses_before_anything_is_built(capsys):
    service = Mock(side_effect=AssertionError("service started without authorization"))
    with pytest.raises(interop.Refused, match="authorized-disposable"):
        interop.receiver_report(
            "http://127.0.0.1",
            "stock",
            seed=SEED,
            formats=["aasx-json"],
            receiver_name="example",
            service_factory=service,
        )
    service.assert_not_called()
    code = interop.main(
        [
            "receiver",
            "--url",
            "http://127.0.0.1:8081",
            "--tier",
            "stock",
            "--receiver",
            "x",
        ]
    )

    assert code == 2
    assert "Not started" in capsys.readouterr().err


def test_a_named_variable_without_a_value_stops_the_command(capsys, monkeypatch):
    monkeypatch.delenv("STUDIO_INTEROP_TEST_AUTHORIZATION", raising=False)

    code = interop.main(
        [
            "receiver",
            "--url",
            "http://127.0.0.1:8081",
            "--tier",
            "stock",
            "--receiver",
            "x",
            "--authorized-disposable",
            "--authorization-env",
            "STUDIO_INTEROP_TEST_AUTHORIZATION",
        ]
    )

    assert code == 2
    assert "is not set" in capsys.readouterr().err


def test_the_address_of_another_machine_is_not_written_down():
    target = interop.check_target(
        "https://receiver.example/aas", "live", **(ALLOWED | {"allow_remote": True})
    )

    assert interop.recorded_address(target) == "not recorded"


def test_an_identifier_is_written_as_the_interface_expects():
    step = interop.identifier_step("urn:example:benchmark:shell:1?x=ä/ö")

    assert "=" not in step and "/" not in step and "+" not in step
    assert _decode(step) == "urn:example:benchmark:shell:1?x=ä/ö"


def test_receiver_evidence_names_the_synthetic_input_even_on_refusal(stand_in):
    report = receiver_run(stand_in("refuse"))
    assert report["input"] == "synthetic"
    [attempt] = report["results"]
    assert attempt["tier"] == report["receiver"]["tier"] == "stock-receiver"
    assert not attempt["accepted"] and interop.failed(report)


def assert_private(report):
    text = json.dumps(report)
    assert set(report["environment"]) == {
        "commit",
        "uncommitted_changes",
        "python",
        "implementation",
        "packages",
        "system",
        "release",
        "machine",
        "cpu",
        "logical_cpus",
        "memory_total",
    }
    for value in (str(ROOT), str(Path.home()), socket.gethostname(), getpass.getuser()):
        if value != "/":
            assert value not in text


def check_sdk(comparison, identifier):
    model = comparison["model"]
    assert model["records"] == model["retrieved"] == 37
    assert model["exact"] == 36
    assert model["different"] == [f"submodels:{identifier}"]
    assert model["first_differences"] == [f"submodels:{identifier}.kind"]
    assert model["difference_count"] == 1
    assert different(comparison) == {"model"}
    assert all(comparison["as_the_metamodel_reads"].values())
    assert comparison["equivalent"] and not comparison["matches"]


def test_sdk_reports_are_identical_across_hash_seeds(tmp_path):
    results = []
    for seed in ("8", "52"):
        output = tmp_path / f"{seed}.json"
        done = subprocess.run(
            [
                sys.executable,
                "backend/scripts/studio_interop.py",
                "local",
                "--out",
                str(output),
            ],
            env=dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=str(ROOT / "backend")),
            cwd=ROOT,
            check=False,
            text=True,
            capture_output=True,
        )
        assert done.returncode == 0, done.stderr
        rows = json.loads(output.read_text())["results"]
        assert [(row["tier"], row["format"]) for row in rows] == [
            (tier, fmt)
            for fmt in ("aasx-json", "aasx-xml")
            for tier in ("local-api", "sdk-read-back")
        ]
        for row in rows[1::2]:
            check_sdk(row["comparison"], "urn:example:benchmark:submodel:20261218:0007")
        results.append(rows)
    assert results[0] == results[1]


def test_sdk_still_detects_a_changed_set_member(reviewed):
    claimed = copy.deepcopy(reviewed)
    concept = next(
        c for c in claimed["environment"]["conceptDescriptions"] if c.get("isCaseOf")
    )
    concept["isCaseOf"][0] = _reference("urn:example:altered")
    comparison = interop.through_sdk(claimed)
    assert not comparison["equivalent"]
    assert {"model", "references", "semantics"} <= different(comparison)


@pytest.mark.parametrize("kind", interop.ROOTS)
@pytest.mark.parametrize("fault", ["same", "earlier-change", "missing-id", "empty-id"])
def test_duplicate_or_missing_record_ids_are_never_silent(reviewed, kind, fault):
    right = copy.deepcopy(reviewed["environment"])
    extra = copy.deepcopy(right[kind][0])
    if fault == "earlier-change":
        extra["idShort"] = "Changed"
    if fault == "missing-id":
        del extra["id"]
    if fault == "empty-id":
        extra["id"] = ""
    right[kind].insert(0, extra)
    report = both(reviewed, right)
    assert not report["matches"] and not report["equivalent"]
    assert {"model", "identifiers"} <= different(report)
    assert report["model"]["retrieved"] == 38
    assert report["model"]["invalid_retrieved"] == 1
    assert not interop.compare_both(right, {}, right, {})["equivalent"]


@pytest.mark.parametrize("which", ["globalAssetId", "specificAssetIds"])
def test_entity_asset_ids_have_an_identifier_result(which):
    source = _small()
    entity = {
        "modelType": "Entity",
        "idShort": "Drive",
        "entityType": "SelfManagedEntity",
        "globalAssetId": "urn:example:gear",
        "specificAssetIds": [{"name": "serial", "value": "S-1"}],
    }
    nameplate(source)["submodelElements"].append(entity)
    other = copy.deepcopy(source)
    target = field(other, "Drive")
    if which == "globalAssetId":
        target[which] += "-2"
    else:
        target[which][0]["value"] = "S-2"
    result = interop.compare_both(source, {}, other, {})
    assert different(result) == {"model", "identifiers"}
    assert result["identifiers"]["expected"] == 7
    assert result["identifiers"]["counts"]["different"] == 1


@pytest.mark.parametrize("also_semantic", [True, False])
def test_value_reference_alone_is_semantic(also_semantic):
    left = _small()
    speed = field(left, "Speed")
    del speed["supplementalSemanticIds"]
    if also_semantic:
        speed["semanticId"] = _reference("urn:example:meaning")
    speed["valueId"] = _reference("urn:example:first")
    right = copy.deepcopy(left)
    field(right, "Speed")["valueId"] = _reference("urn:example:second")
    result = interop.compare_both(left, {}, right, {})
    assert different(result) == {"model", "references", "semantics"}
    assert not result["equivalent"]


def test_mixed_media_availability_is_checked_per_file():
    one = {"sha256": "a" * 64, "media": "image/svg+xml"}
    two = {"sha256": "b" * 64, "media": "application/pdf"}
    result = interop.compare_both(
        _small(),
        {"a": one, "b": two},
        _small(),
        {"a": one | {"media": "image/png"}, "b": {"sha256": two["sha256"]}},
    )
    assert result["attachments"]["different"] == ["a"] and not result["equivalent"]


def test_summary_distinguishes_equivalent_from_changed_and_exact(reviewed):
    copy_ = copy.deepcopy(reviewed["environment"])
    del nameplate(copy_)["kind"]
    result = both(reviewed, copy_)
    report = {
        "results": [{"tier": "local-api", "format": "aasx-json", "comparison": result}]
    }
    assert (
        "| local-api | aasx-json | equivalent | matches | matches | matches | matches |"
        in interop.summary(report)
    )
    assert not interop.failed(report) and interop.failed(report, exact=True)
    assert interop.failed({"results": []})


def assert_preflight(server, reviewed):
    expected = {
        f"/{interop.ROUTES[k]}/{interop.identifier_step(r['id'])}"
        for k in interop.ROOTS
        for r in reviewed["environment"].get(k, [])
    }
    assert len(expected) == 37
    assert [method for method, *_ in server.seen[:37]] == ["GET"] * 37
    assert {path for _, path, _ in server.seen[:37]} == expected
    assert server.seen[37][0] == "POST"


def receiver_run(server, **overrides):
    args = dict(
        seed=SEED,
        formats=["aasx-json"],
        receiver_name="fictional receiver",
        authorized_disposable=True,
    )
    return interop.receiver_report(server.url, "stock", **(args | overrides))


@pytest.mark.parametrize("kind", interop.ROOTS)
def test_preexisting_ids_prevent_upload(stand_in, reviewed, kind):
    server = stand_in()
    record = reviewed["environment"][kind][-1]
    server.held[f"{kind}:{record['id']}"] = record
    report = receiver_run(server)
    [result] = report["results"]
    assert result["verdict"] == "not comparable: pre-existing records"
    assert not result["accepted"] and "comparison" not in result
    assert server.seen and all(method == "GET" for method, *_ in server.seen)
    assert interop.failed(report)


@pytest.mark.parametrize("failure", ["no answer", "timeout", "budget", "server error"])
def test_uncertain_upload_stops_later_formats_even_if_all_lookups_return_404(
    stand_in, monkeypatch, failure
):
    server = stand_in()
    methods = []

    def request(self, method, path, *args):
        methods.append(method)
        if method == "GET":
            return 404, b""
        assert method == "POST"
        if failure == "timeout":
            raise TimeoutError("private diagnostic")
        if failure == "budget":
            raise interop.ResponseLimit
        return (500 if failure == "server error" else 0), b""

    monkeypatch.setattr(interop.Receiver, "request", request)
    formats = ["aasx-json", "aasx-xml", "aasx-json"]
    report = receiver_run(server, formats=formats)

    assert methods == ["GET"] * 37 + ["POST"]
    assert [row["format"] for row in report["results"]] == formats
    assert interop.failed(report)
    assert "private diagnostic" not in json.dumps(report)
    for row in report["results"][1:]:
        assert row["error"] == "Not attempted after a failed receiver check"
        assert "upload_status" not in row and "package_sha256" not in row
    assert interop.summary(report).count("Not attempted") == 2


def test_second_format_never_reuses_existing_records(stand_in):
    server = stand_in()
    report = receiver_run(server, formats=["aasx-json", "aasx-xml"])
    first, second = report["results"]
    assert first["comparison"]["matches"]
    assert second["verdict"] == "not comparable: pre-existing records"
    assert [method for method, *_ in server.seen].count("POST") == 1
    assert interop.failed(report)


def test_fresh_receiver_gets_the_requested_xml_package(stand_in, service, reviewed):
    xml = interop.reviewed_package(service, SEED, "aasx-xml")
    assert xml["sha256"] != reviewed["sha256"]
    server = stand_in(package=xml)
    report = receiver_run(server, formats=["aasx-xml"])
    [result] = report["results"]
    assert not interop.failed(report, exact=True)
    assert result["format"] == "aasx-xml"
    assert result["package_sha256"] == xml["sha256"]
    assert_preflight(server, xml)


def test_ambiguous_preflight_blocks_writes(stand_in):
    server = stand_in("preflight-refused")
    report = receiver_run(server)
    [result] = report["results"]
    assert result["verdict"] == "not comparable: absence unconfirmed"
    assert server.seen and all(method == "GET" for method, *_ in server.seen)
    assert interop.failed(report)


@pytest.mark.parametrize("fault", ["duplicate-key", "truncated", "wrong-lookup"])
def test_ambiguous_lookup_does_not_count_as_read_back(stand_in, fault):
    report = receiver_run(stand_in(fault))
    [result] = report["results"]
    assert result["accepted"] and interop.failed(report)
    model = result["comparison"]["model"]
    assert model["retrieved"] == 36 and len(model["missing"]) == 1
    assert "private-record" not in json.dumps(report)
    if fault == "truncated":
        assert any(
            row.get("error") and row["status"] == 200 for row in result["requests"]
        )


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_non_json_listing_fails_even_with_all_expected_ids(stand_in, constant):
    report = receiver_run(stand_in(constant))
    [result] = report["results"]
    assert result["comparison"]["matches"]
    assert interop.failed(report)
    assert result["verdict"] == "accepted, listings incomplete"
    assert all(not page["complete"] for page in result["listed"].values())


@pytest.mark.parametrize("fault", ["missing-list", "duplicate-list"])
def test_list_errors_are_visible_even_with_exact_records(stand_in, fault):
    report = receiver_run(stand_in(fault))
    [result] = report["results"]
    assert result["comparison"]["matches"] and interop.failed(report)
    assert "listings incomplete" in interop.summary(report)
    assert result["listed"]["shells"]["complete"] is (fault == "missing-list")


def test_receiver_supplied_names_and_values_are_not_repeated(stand_in):
    report = receiver_run(stand_in("unexpected-text"))
    assert interop.failed(report)
    [result] = report["results"]
    comparison = result["comparison"]
    assert comparison["model"]["difference_count"] == 2
    assert comparison["references"]["counts"]["unexpected"] == 1
    assert comparison["attachments"]["counts"]["unexpected"] == 1
    assert "private-" not in json.dumps(report)


def test_credentials_redact_labels_without_changing_computed_facts(stand_in, reviewed):
    report = receiver_run(
        stand_in(), authorization="Bearer a", receiver_name="Lab with Bearer a"
    )
    [result] = report["results"]
    assert "Bearer a" not in json.dumps(report)
    assert report["receiver"]["name"] == "<redacted>"
    assert not interop.failed(report)
    assert result["format"] == "aasx-json"
    assert result["package_sha256"] == reviewed["sha256"]
    assert result["verdict"] == "matches exactly"
    assert result["tier"] == "stock-receiver"


def test_unexpected_loopback_resolution_is_refused(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **kw: [(2, 1, 6, "", ("192.0.2.7", 80))]
    )
    with pytest.raises(interop.Refused):
        interop.check_target("http://localhost", "stock", **ALLOWED)


def test_probe_limits_total_response_bytes(stand_in, monkeypatch):
    monkeypatch.setattr(interop, "MAX_TOTAL_RESPONSE", 25)
    report = receiver_run(stand_in())
    [result] = report["results"]
    assert interop.failed(report)
    assert result["error"] == "Probe response budget exhausted"
    assert len(result["requests"]) == 39
    # The 37 absence checks have empty bodies. The upload returns b"true".
    # The first retrieval must stop at the remaining 21 bytes.
    assert [row["bytes"] for row in result["requests"]] == [0] * 37 + [4, 21]
    assert result["requests"][-1]["error"] == "Probe stopped"


def test_successful_reads_share_the_total_byte_budget(monkeypatch):
    monkeypatch.setattr(interop, "MAX_TOTAL_RESPONSE", 7)
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    receiver = interop.Receiver(target, authorization=None, timeout=30)
    first, second = MagicMock(code=200, length=0), MagicMock(code=200, length=0)
    first.read1.side_effect = io.BytesIO(b"true").read1
    second.read1.side_effect = io.BytesIO(b"123").read1
    receiver.opener.open = Mock(side_effect=[first, second])
    assert receiver.request("GET", "/shells") == (200, b"true")
    assert receiver.remaining_bytes == 3
    assert receiver.request("GET", "/submodels") == (200, b"123")
    assert receiver.remaining_bytes == 0
    assert [row["bytes"] for row in receiver.log] == [4, 3]
    with pytest.raises(interop.ResponseLimit):
        receiver.request("GET", "/shells")
    assert receiver.opener.open.call_count == 2


@pytest.mark.parametrize("owner", ["shell", "entity"])
@pytest.mark.parametrize("invalid", ["abc", {"id": 1}, "", {}, False])
def test_rejects_nonlist_specific_ids_before_iteration(owner, invalid):
    model = _small()
    if owner == "shell":
        asset = model["assetAdministrationShells"][0]["assetInformation"]
    else:
        asset = {"modelType": "Entity", "idShort": "Drive"}
        nameplate(model)["submodelElements"].append(asset)
    asset.pop("specificAssetIds", None)
    omitted = interop.identifiers(model)
    for valid in (None, []):
        asset["specificAssetIds"] = valid
        assert interop.identifiers(model) == omitted
    asset["specificAssetIds"] = invalid
    with pytest.raises(ValueError, match="specificAssetIds"):
        interop.identifiers(model)


@pytest.mark.parametrize("fault", ["shell-ids-string", "entity-ids-object"])
def test_receiver_refuses_malformed_specific_ids_without_echoing_them(stand_in, fault):
    report = receiver_run(stand_in(fault))
    [attempt] = report["results"]
    assert interop.failed(report) and "comparison" not in attempt
    assert attempt["error"] == "Receiver check could not be completed"
    assert "private-" not in json.dumps(report) + interop.summary(report)


def test_receiver_limits_repeated_paths_before_comparing(stand_in, monkeypatch):
    monkeypatch.setattr(interop, "MAX_PATH_CHARS", 500_000)
    assert not interop.failed(receiver_run(stand_in()))
    report = receiver_run(stand_in("long-parent"))
    [attempt] = report["results"]
    assert interop.failed(report) and "comparison" not in attempt
    assert attempt["error"] == "Receiver model exceeds comparison limits"
    assert "private-" not in json.dumps(report)
    assert "private-" not in interop.summary(report)


def test_json_budget_is_shared_across_successful_responses(monkeypatch):
    monkeypatch.setattr(interop, "MAX_JSON_BYTES", 4)
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    receiver = interop.Receiver(target, authorization=None, timeout=1)
    monkeypatch.setattr(receiver, "request", Mock(return_value=(200, b"{}")))
    for _ in range(2):
        assert receiver.json("/shells") == (200, {})
    with pytest.raises(interop.ResponseLimit):
        receiver.json("/submodels")


@pytest.mark.parametrize("limit", ["MAX_MODEL_VALUES", "MAX_MODEL_DEPTH"])
def test_receiver_limits_comparison_work_before_attachment_walk(
    stand_in, monkeypatch, limit
):
    walk = Mock(side_effect=AssertionError("walked an oversized response"))
    monkeypatch.setattr(interop, "retrieved_attachments", walk)
    monkeypatch.setattr(interop, limit, 2)
    report = receiver_run(stand_in())
    walk.assert_not_called()
    assert interop.failed(report)
    assert report["results"][0]["error"] == "Receiver model exceeds comparison limits"


@pytest.mark.parametrize(
    "failure", [http.client.IncompleteRead(b""), ConnectionResetError()]
)
def test_interrupted_reads_still_consume_the_budget(failure):
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    r = interop.Receiver(target, authorization=None, timeout=30)
    r.remaining_bytes = 8
    response = MagicMock(code=200)
    response.__enter__.return_value = response
    response.read1.side_effect = [b"a" * 7, failure, b"aa"]
    r.opener.open = Mock(return_value=response)
    assert r.request("GET", "/shells") == (0, b"")
    assert r.remaining_bytes == 1
    assert r.log[0]["bytes"] == 7
    with pytest.raises(interop.ResponseLimit):
        r.request("GET", "/shells")
    assert response.read1.call_args.args == (2,)
    assert r.remaining_bytes == 0


def test_a_connection_refusal_does_not_confirm_authentication():
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    receiver = interop.Receiver(target, authorization="Bearer example", timeout=1)
    receiver.opener.open = Mock(side_effect=ConnectionRefusedError())
    assert receiver.request("GET", "/shells") == (0, b"")
    assert receiver.authorization_sent is False


def test_partial_exception_exhausts_the_last_bytes_before_next_request():
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    receiver = interop.Receiver(target, authorization=None, timeout=1)
    receiver.remaining_bytes = 3
    response = MagicMock(code=200)
    response.__enter__.return_value = response
    response.read1.side_effect = http.client.IncompleteRead(b"abc")
    receiver.opener.open = Mock(return_value=response)
    assert receiver.request("GET", "/shells") == (0, b"")
    assert receiver.log[0]["bytes"] == 3
    assert receiver.remaining_bytes == 0
    with pytest.raises(interop.ResponseLimit):
        receiver.request("POST", "/upload")
    receiver.opener.open.assert_called_once()


def test_paging_never_repeats_a_cursor_or_reports_its_value(stand_in, monkeypatch):
    monkeypatch.setattr(interop, "MAX_PAGES", 5)
    server = stand_in("repeated-cursor")
    report = receiver_run(server)
    [result] = report["results"]
    assert result["accepted"] and interop.failed(report)
    assert all(not page["complete"] for page in result["listed"].values())
    assert all(page["records"] == 2 for page in result["listed"].values())
    assert sum(path.startswith("/shells?") for _, path, _ in server.seen) == 2
    assert "personal-marker" not in json.dumps(report)
    assert "urn:example:other" not in json.dumps(report)


def test_listing_page_cap_is_enforced_with_unique_cursors():
    def page(path):
        n = len(calls)
        calls.append(path)
        return 200, {
            "result": [{"id": f"record{n}"}],
            "paging_metadata": {"cursor": str(n + 1)},
        }

    calls = []
    assert interop.MAX_PAGES == 1000
    listing = interop._pages(Mock(json=page), "shells")
    assert len(calls) == listing["records"] == 1000
    assert not listing["complete"]


def cli_args(server):
    return [
        "receiver",
        "--url",
        server.url,
        "--tier",
        "stock",
        "--receiver",
        "fictional receiver",
        "--authorized-disposable",
    ]


@pytest.mark.parametrize("name", ["", " ", "name\nother", "not=a=name"])
def test_explicit_empty_or_invalid_auth_variable_never_starts_a_probe(
    name, monkeypatch, stand_in, capsys
):
    server = stand_in()
    start = Mock(side_effect=interop.Refused("unexpected start"))
    monkeypatch.setattr(interop, "receiver_report", start)
    rc = interop.main([*cli_args(server), "--authorization-env", name])
    assert rc == 2
    start.assert_not_called()
    assert not server.seen
    assert "variable name" in capsys.readouterr().err


@pytest.mark.parametrize("suffix", ["\r", "\n", "\t", "\x1b", "\x7f", "\x85", "λ"])
def test_invalid_credential_is_refused_without_contact_or_echo(
    suffix, monkeypatch, stand_in, tmp_path, capsys
):
    server = stand_in()
    out = tmp_path / "refused.json"
    monkeypatch.setenv(
        "STUDIO_TEST_HEADER", "Bearer fictional-secret" + suffix + "invalid"
    )
    rc = interop.main(
        [
            *cli_args(server),
            "--authorization-env",
            "STUDIO_TEST_HEADER",
            "--out",
            str(out),
        ]
    )
    captured = capsys.readouterr()
    assert "fictional-secret" not in captured.err + captured.out + (
        out.read_text() if out.exists() else ""
    )
    assert rc == 2 and "STUDIO_TEST_HEADER" in captured.err
    assert not server.seen and not out.exists()


@pytest.mark.parametrize("configured", [True, False])
def test_probe_command_reports_one_format_and_safe_auth_state(
    configured, monkeypatch, stand_in, tmp_path, capsys
):
    server = stand_in()
    args = cli_args(server)
    out = tmp_path / "receiver.json"
    if configured:
        monkeypatch.setenv("STUDIO_TEST_HEADER", "Bearer fictional-secret")
        args += ["--authorization-env", "STUDIO_TEST_HEADER", "--out", str(out)]
    code = interop.main(args)
    captured = capsys.readouterr()
    text = out.read_text() if out.exists() else captured.out
    assert "fictional-secret" not in captured.err + captured.out + text
    report = json.loads(text)
    assert code == 0
    assert report["receiver"]["authorization_sent"] is configured
    assert all(
        ("Authorization" in headers) == configured for _, _, headers in server.seen
    )
    assert [row["format"] for row in report["results"]] == ["aasx-json"]
    assert sum(method == "POST" for method, *_ in server.seen) == 1
    assert_private(report)


@pytest.mark.parametrize("command", ["local", "receiver"])
def test_missing_report_directory_keeps_summary_and_warns_after_upload(
    command, stand_in, tmp_path, capsys
):
    server = stand_in() if command == "receiver" else None
    args = cli_args(server) if server else ["local", "--format", "aasx-json"]
    out = tmp_path / "private-directory" / "report.json"
    code = interop.main([*args, "--out", str(out)])
    output = capsys.readouterr()

    assert code == 1 and not out.exists() and not output.out
    assert "private-directory" not in output.err
    assert "aasx-json" in output.err and "matches exactly" in output.err
    assert "Could not write" in output.err
    if server:
        assert sum(method == "POST" for method, *_ in server.seen) == 1
        assert "Inspect the disposable receiver before retrying" in output.err
    else:
        assert "receiver" not in output.err


def test_log_survives_a_failure_after_upload_without_exception_text(
    stand_in, monkeypatch, tmp_path, capsys
):
    server = stand_in()
    monkeypatch.setenv("STUDIO_TEST_HEADER", "Bearer fictional-secret")

    def fail(*args):
        raise ValueError(f"Bearer fictional-secret {tmp_path} detail")

    monkeypatch.setattr(interop, "_pages", fail)
    code = interop.main(
        [
            *cli_args(server),
            "--format",
            "aasx-json",
            "--authorization-env",
            "STUDIO_TEST_HEADER",
        ]
    )
    captured = capsys.readouterr()
    assert code == 1 and "fictional-secret" not in captured.err + captured.out
    assert str(tmp_path) not in captured.err + captured.out
    [entry] = json.loads(captured.out)["results"]
    assert entry["error"]
    assert any(r["method"] == "POST" and r["status"] == 200 for r in entry["requests"])


def test_controlled_local_failures_drop_exception_text(monkeypatch, tmp_path):
    def fail(*args):
        raise OSError(f"{tmp_path}/example-person")

    monkeypatch.setattr(interop, "reviewed_package", fail)
    report = interop.local(SEED, ["aasx-json"])
    assert interop.failed(report)
    assert all("error" in row for row in report["results"])
    assert "example-person" not in json.dumps(report)
    assert_private(report)


@pytest.mark.parametrize(
    "host",
    [
        "localhost.",
        "child.localhost",
        "LOCALHOST",
        "::",
        "127.0.0.1",
        "0.0.0.0",
        "169.254.10.11",
        "fe80::a",
        "::ffff:127.0.0.1",
        "::ffff:169.254.0.8",
        "::1",
        "127.1",
        "2130706433",
    ],
)
def test_live_never_labels_local_targets_as_remote(host, monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("127.0.0.1", 443))]
    )
    address = f"[{host}]" if ":" in host else host
    with pytest.raises(interop.Refused):
        interop.check_target(
            "https://" + address, "live", **(ALLOWED | {"allow_remote": True})
        )


@pytest.mark.parametrize(
    "answer",
    ["::1", "127.0.0.2", "::", "0.0.0.0", "fe80::1", "169.254.1.1", "::ffff:127.0.0.1"],
)
def test_resolution_must_exclude_all_local_addresses(answer, monkeypatch):
    answers = [(0, 0, 0, "", ("192.0.2.7", 443)), (0, 0, 0, "", (answer, 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: answers)
    with pytest.raises(interop.Refused):
        interop.check_target(
            "https://receiver.example", "live", **(ALLOWED | {"allow_remote": True})
        )


def test_unresolved_live_address_is_refused(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", Mock(side_effect=socket.gaierror("private"))
    )
    with pytest.raises(interop.Refused) as exc:
        interop.check_target(
            "https://receiver.example", "live", **(ALLOWED | {"allow_remote": True})
        )
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("host", ["224.0.0.1", "ff02::1", "::ffff:224.0.0.1"])
def test_multicast_is_not_an_external_receiver(host, monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (host, 443))]
    )
    sock = MagicMock()
    sock.return_value.__enter__.return_value.bind.side_effect = OSError(
        errno.EADDRNOTAVAIL, "unassigned"
    )
    monkeypatch.setattr(socket, "socket", sock)
    with pytest.raises(interop.Refused):
        interop.check_target(
            "https://receiver.example", "live", **(ALLOWED | {"allow_remote": True})
        )
    sock.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        "http://@127.0.0.1",
        "http://:@127.0.0.1",
        "http://127.0.0.1?",
        "http://127.0.0.1#",
        "http://127.0.0.1/\tbase",
        "http://127.0.0.1:0",
        "http://127.0.0.1/../base",
        "http://[::1",
        "http://[::1]other",
        "http://127.0.0.1:/",
        "http://127.0.0.1/%2e%2e",
        "http://127.0.0.1//upload",
    ],
)
def test_malformed_receiver_addresses_cannot_start(url):
    with pytest.raises(interop.Refused):
        interop.check_target(url, "stock", **ALLOWED)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "upload",
        "//receiver.example/upload",
        "https://receiver.example/upload",
        "/a?x",
        "/a#x",
        "/a@b",
        r"/a\b",
        "/a b",
        "/\r",
        "/\n",
        "/\0",
        "/a\t",
        "/a\x7f",
        "/../escape",
        "/%2e%2e/base",
        "/%2fother",
        "/x%3Fy",
        "/x%40y",
        "/x%23y",
        "/x%5cy",
        "/x%0ay",
    ],
)
def test_upload_requires_a_path_before_service_or_request(path):
    service = Mock(side_effect=AssertionError("service started"))
    with pytest.raises(interop.Refused):
        interop.receiver_report(
            "http://127.0.0.1",
            "stock",
            seed=0,
            formats=["aasx-json"],
            receiver_name="example",
            upload_path=path,
            authorized_disposable=True,
            service_factory=service,
        )
    service.assert_not_called()


@pytest.mark.parametrize("field", ["", 'a"\r\nExtra: x', "a b", "a/b", "x\x00", "aλ"])
def test_multipart_field_names_are_checked(field):
    with pytest.raises(interop.Refused):
        interop.multipart(field, "product.aasx", b"data", "application/octet-stream")


def test_request_cannot_switch_origin_or_leak_a_cursor(monkeypatch):
    target = interop.check_target("http://127.0.0.1/base", "stock", **ALLOWED)
    receiver = interop.Receiver(
        target, authorization="Bearer example-token", timeout=1.0
    )
    opener = Mock(side_effect=OSError("private"))
    monkeypatch.setattr(receiver.opener, "open", opener)
    with pytest.raises(interop.Refused):
        receiver.request("POST", "//receiver.example/upload")
    assert not opener.called
    receiver.request("GET", "/shells?limit=100&cursor=fictional-private")
    request = opener.call_args.args[0]
    assert (
        request.full_url
        == "http://127.0.0.1/base/shells?limit=100&cursor=fictional-private"
    )
    assert "fictional-private" not in json.dumps(receiver.log)
    assert "example-token" not in json.dumps(receiver.log)
    other = Mock(return_value=urllib.request.Request("https://receiver.example"))
    monkeypatch.setattr(interop.urllib.request, "Request", other)
    with pytest.raises(interop.Refused):
        receiver.request("GET", "/shells")
    assert opener.call_count == 1


def test_loopback_ignores_all_proxies(stand_in, monkeypatch):
    server = stand_in()
    # Reserve an unused ephemeral port, without starting a proxy.
    with socket.socket() as blocked:
        blocked.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{blocked.getsockname()[1]}"
        for key in ["HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"]:
            monkeypatch.setenv(key, url)
        for key in ["NO_PROXY", "no_proxy"]:
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setattr(urllib.request, "proxy_bypass", lambda *a: False)
        report = receiver_run(server)
    assert not interop.failed(report)
    assert len(server.seen) > 37


def test_live_proxy_is_available_and_remote_address_is_omitted(monkeypatch):
    # No DNS, TCP or proxy connections.
    created = []
    real = interop.Receiver.__init__

    def start(receiver, *args, **kwargs):
        real(receiver, *args, **kwargs)
        created.append(receiver)
        receiver.opener.open = Mock(
            side_effect=OSError("https://receiver.example/private")
        )

    monkeypatch.setattr(interop.Receiver, "__init__", start)
    monkeypatch.setattr(
        urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:9"}
    )
    report = interop.receiver_report(
        "https://receiver.example/aas",
        "live",
        seed=SEED,
        formats=["aasx-json"],
        receiver_name="example",
        authorized_disposable=True,
        allow_remote=True,
    )
    assert any(
        isinstance(handler, urllib.request.ProxyHandler)
        and handler.proxies.get("https") == "http://127.0.0.1:9"
        for handler in created[0].opener.handlers
    )
    assert report["receiver"]["address"] == "not recorded"
    assert report["receiver"]["tier"] == report["results"][0]["tier"] == "live-external"
    assert report["input"] == "synthetic"
    assert report["receiver"]["authorization_sent"] is False
    assert "receiver.example" not in json.dumps(report)
    assert_private(report)


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_timeout_must_be_finite_and_positive(timeout):
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    with pytest.raises(interop.Refused):
        interop.Receiver(target, authorization=None, timeout=timeout)


def test_deadline_is_shared_by_the_whole_probe(monkeypatch):
    clock = Mock(return_value=3.0)
    monkeypatch.setattr(interop.time, "monotonic", clock)
    target = interop.check_target("http://127.0.0.1", "stock", **ALLOWED)
    receiver = interop.Receiver(target, authorization=None, timeout=5)
    request = Mock(side_effect=OSError("private"))
    monkeypatch.setattr(receiver.opener, "open", request)
    clock.return_value = 6.0
    receiver.request("GET", "/shells")
    assert request.call_args.kwargs["timeout"] == 2
    clock.return_value = 9.0
    with pytest.raises(TimeoutError):
        receiver.request("GET", "/shells")
    assert request.call_count == 1


def test_blob_read_back_uses_embedded_bytes_without_attachment_request():
    model = _small()
    el = field(model, "Speed")
    el.update(
        modelType="Blob",
        contentType="text/plain",
        value=base64.b64encode(b"example").decode(),
    )
    del el["valueType"]
    retrieved = copy.deepcopy(model)
    part = next(iter(interop.attachments(model, [])))
    receiver = Mock()
    assert (
        interop.retrieved_attachments(receiver, model, [], retrieved, {})[part][
            "sha256"
        ]
        == hashlib.sha256(b"example").hexdigest()
    )
    field(retrieved, "Speed")["value"] = base64.b64encode(b"different").decode()
    assert (
        interop.retrieved_attachments(receiver, model, [], retrieved, {})[part][
            "sha256"
        ]
        != hashlib.sha256(b"example").hexdigest()
    )
    receiver.request.assert_not_called()


def test_opened_attachment_digest_is_checked_against_bytes(service, reviewed):
    def change(path, answer):
        if path == "/open":
            answer["files"][0]["data"] = base64.b64encode(b"different").decode()
        return answer

    result = interop.through_local_api(Changed(service, change), reviewed)
    assert not result["attachments"]["matches"] and not result["equivalent"]
