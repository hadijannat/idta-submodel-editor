# SPDX-License-Identifier: MPL-2.0
"""Rehearse the twelve Phase A orders using the public Studio API.

Run from backend with python -m tests.studio_pilot NEW_EMPTY_DIRECTORY.
Only synthetic orders are supplied. Keep the buyer's originals outside the ZIP.
"""

from __future__ import annotations

import base64
import json
import sys
from copy import deepcopy
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from zipfile import ZipFile

from app.services.studio import handoff, published, requirement_fields
from app.services.studio.models import compact, nodes
from app.services.studio.package import Part
from app.services.studio.quantities import check_quantities
from app.services.studio.safety import digest, verify_media
from app.services.studio.writer_profiles import prepare_for_writer

FIXTURES = Path(__file__).parent / "fixtures"
CODES = ("02006", "02003", "02004@2.0.4")
ENCODINGS = ("aasx-json", "aasx-xml")
WRITER = "basyx-java-explicit-order"
PRESSURE = "urn:example:p402:nominal-pressure"
BAR = "http://qudt.org/vocab/unit/BAR"


@dataclass(frozen=True)
class Case:
    name: str
    code: str
    fmt: str
    full: bool

    def original(self) -> bytes:
        path = FIXTURES / "phase-a" / f"{self.code}.request.json"
        order = json.loads(path.read_bytes())
        order["format"] = self.fmt
        return compact(order)


CASES = tuple(
    Case(f"P{i:02}", code, fmt, full)
    for i, (code, fmt, full) in enumerate(product(CODES, ENCODINGS, (False, True)), 1)
)


def _values(case: Case) -> dict:
    """The order specifies some optional template fields even in the small case."""
    count = 2 if case.full else 1
    if case.code == "02006":
        values = {
            "ManufacturerName": {"en": "Example Pumps"},
            "AddressInformation": {
                "CityName": {"en": "Aachen"},
                "PostalCode": "52062",
                "CountryCode": "DE",
            },
            "SerialNumber": "P402-0007",
            "Markings": [
                {
                    "TypeOfConformityRegulation": f"Fictional test marking {i + 1}",
                    "MarkingFile": "test-marking.svg",
                }
                for i in range(count)
            ],
        }
        if case.full:
            values.update(
                CompanyLogo="company-logo.svg",
                ModelNameOfProduct={"de": "Pumpe P-402", "en": "Pump P-402"},
                UniqueProductIdentifier="https://example.org/pumps/P402-0007",
                DateOfManufacture="2026-03-16",
            )
            values["AddressInformation"]["StreetName"] = {"en": "Test Street"}
        return values
    if case.code == "02003":
        info = {
            "ManufacturerName": "Example Pumps",
            "ManufacturerProductDesignation": {"en": "Pump P-402"},
            "ManufacturerArticleNumber": "P-402",
            "ManufacturerOrderCode": "PO-0402",
            "ProductImages": [{"ImageFile": "test-marking.svg"}],
        }
        if case.full:
            info["CompanyLogo"] = "company-logo.svg"
            info["ProductImages"][0]["ImageNote"] = {"en": "Synthetic marking"}
        return {
            "GeneralInformation": info,
            "ProductClassifications": [
                {
                    "ClassificationSystem": "Synthetic equipment register",
                    "ProductClassId": code,
                    "ProductClassCodedName": code.lower(),
                }
                for code in ("PUMP", "ROTATING")[:count]
            ],
            "TechnicalPropertyAreas": [{"ArbitraryProperty": "6"}],
        }
    documents = []
    for i in range(1, count + 1):
        version = {
            "Language": ["en"],
            "Version": "1.0",
            "Title": {"en": f"P-402 quality record {i}"},
            "Description": {"en": "Fictional pump inspection"},
            "StatusSetDate": "2026-03-16",
            "StatusValue": "Released",
            "OrganizationShortName": "EP",
            "OrganizationOfficialName": "Example Pumps",
            "DigitalFiles": ["p402-quality.pdf"],
        }
        if case.full:
            version["Title"]["de"] = f"P-402 Prüfbericht {i}"
            version["KeyWords"] = {"de": "Prüfung", "en": "inspection"}
            version["Subtitle"] = {"en": "Laboratory sample"}
        documents.append(
            {
                "DocumentIds": [
                    {
                        "DocumentDomainId": "urn:example:p402",
                        "DocumentIdentifier": f"P402-QA-{i:02}",
                    }
                ],
                "DocumentClassifications": [
                    {
                        "ClassId": "QA",
                        "ClassName": {"en": "Inspection"},
                        "ClassificationSystem": "Example quality register",
                    }
                ],
                "DocumentVersions": [version],
            }
        )
    return {"Documents": documents}


def _reference(value: str) -> dict:
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": value}],
    }


def _fill(spec: dict, value, files: dict) -> dict:
    node = deepcopy(spec["element"])
    node.pop("qualifiers", None)
    kind = node["modelType"]
    if kind == "SubmodelElementList":
        (child,) = spec["children"]
        node["value"] = [_fill(child, item, files) for item in value]
        # AASd-120. The 4.0 marking template has an example idShort.
        for item in node["value"]:
            item.pop("idShort", None)
    elif kind in ("Submodel", "SubmodelElementCollection"):
        children = {c["element"]["idShort"]: c for c in spec["children"]}
        assert not value.keys() - children.keys()
        node[published.CHILDREN[kind]] = [
            _fill(child, value[key], files)
            for key, child in children.items()
            if key in value
        ]
    elif kind == "MultiLanguageProperty":
        node["value"] = [{"language": k, "text": v} for k, v in value.items()]
    elif kind == "File":
        path = "/aasx/files/" + value
        with ZipFile(FIXTURES / "p402" / "five-json.aasx") as source:
            data = source.read(path[1:])
        mime = verify_media(data, value)
        assert mime
        node.update(value=path, contentType=mime)
        files[path] = Part(path, mime, data).as_json()
    else:
        assert kind == "Property"
        node["value"] = value
        if spec.get("valuePairs"):
            (pair,) = (p for p in spec["valuePairs"] if p["value"] == value)
            node["valueId"] = deepcopy(pair["valueId"])
        if node.get("idShort") == "ArbitraryProperty":
            # The open technical area accepts a supplier-defined property.
            node.update(
                idShort="NominalPressure",
                valueType="xs:decimal",
                semanticId=_reference(PRESSURE),
                supplementalSemanticIds=[_reference(BAR)],
            )
    return node


def build(case: Case) -> dict:
    entry = requirement_fields.installed()[case.code]
    root = requirement_fields.guide_root(case.code, entry)
    files = {}
    sm = _fill(root, _values(case), files)
    suffix = "p402:" + case.name.lower()
    sm.update(id="urn:example:submodel:" + suffix, kind="Instance")
    shell = {
        "modelType": "AssetAdministrationShell",
        "idShort": "P402",
        "id": "urn:example:shell:" + suffix,
        "assetInformation": {
            "assetKind": "Instance",
            "globalAssetId": "urn:example:asset:" + suffix,
        },
        "submodels": [
            {
                "type": "ModelReference",
                "keys": [{"type": "Submodel", "value": sm["id"]}],
            }
        ],
    }
    source = entry.get("environment") or published.guide(case.code)
    env = {"assetAdministrationShells": [shell], "submodels": [sm]}
    if source.get("conceptDescriptions"):
        env["conceptDescriptions"] = deepcopy(source["conceptDescriptions"])
    return {
        "label": "Synthetic pump " + case.name,
        "files": list(files.values()),
        "environment": env,
        "buyer": json.loads(case.original()),
    }


def agreement(case: Case) -> bytes:
    """The buyer sets the expected identities and values before receiving a product."""
    assert case.code == "02003"
    suffix = "p402:" + case.name.lower()
    return compact(
        {
            "quantityAgreement": 1,
            "requestSha256": digest(case.original()),
            "globalAssetId": "urn:example:asset:" + suffix,
            "quantities": [
                {
                    "submodelId": "urn:example:submodel:" + suffix,
                    "semanticId": PRESSURE,
                    "value": "6",
                    "unitId": BAR,
                }
            ],
        }
    )


def post(client, route: str, **kwargs) -> dict:
    response = client.post("/api/studio/" + route, **kwargs)
    assert response.status_code == 200, (
        route,
        response.status_code,
        response.text[:300],
    )
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def delivery(client, data: dict) -> tuple[bytes, bytes]:
    data = data | {"writerProfile": WRITER}
    review = post(client, "review", json=data)
    assert review["ready"] and review["roundtrip"], review["issues"][:4]
    assert review["reader"]["status"] == "passed"
    product_bytes = base64.b64decode(review["data"], validate=True)
    assert digest(product_bytes) == review["sha256"]
    result = post(
        client,
        "review?kind=delivery",
        json=data
        | {
            "expectedSha256": review["sha256"],
            "expectedBuyerSha256": review["buyerSha256"],
        },
    )
    archive = base64.b64decode(result["data"], validate=True)
    assert digest(archive) == result["sha256"]
    assert handoff.unwrap_delivery(archive).product == product_bytes
    return product_bytes, archive


def inspect(client, original: bytes, archive: bytes) -> dict:
    return post(
        client,
        "inspect",
        files={
            "original": ("request.json", original),
            "file": ("delivery.zip", archive),
        },
    )


def update(case: Case, payload: dict, new_value: str) -> str:
    """Edit the first selected field, including in an expanded repeated group."""
    path = {
        "02006": "PostalCode",
        "02003": "ManufacturerOrderCode",
        "02004@2.0.4": "Version",
    }[case.code]

    field = next(
        e
        for _, e in nodes(payload["environment"]["submodels"][0])
        if e.get("idShort") == path
    )
    old = field["value"]
    field["value"] = new_value
    return old


def unfinished(case: Case) -> tuple[bytes, str]:
    """Synthetic starting point shared by the API and actual browser checks."""
    before = build(case)
    final_value = update(case, before, "00000")
    backup = compact(
        before
        | {
            "studioDraft": 1,
            "format": case.fmt,
            "target": "3.1",
            "citations": [],
            "history": [],
        }
    )
    return backup, final_value


def exercise(client, case: Case) -> tuple[bytes, bytes, bytes, dict]:
    original = case.original()
    data = build(case)
    assert post(client, "requirements/issue", json=data["buyer"]) == data["buyer"]
    backup, final_value = unfinished(case)
    restored = post(
        client,
        "open?purpose=draft&buyerSchema=2",
        files={"file": ("draft.json", backup)},
    )
    assert restored["backupSha256"] == digest(backup)
    assert update(case, restored, final_value) == "00000"
    resumed = {k: restored[k] for k in data}
    assert resumed == data
    package, archive = delivery(client, resumed)
    opened = post(
        client,
        "open?purpose=delivery&buyerSchema=2",
        files={"file": ("delivery.zip", archive)},
    )
    expected, _ = prepare_for_writer(data["environment"], WRITER, case.fmt)
    assert opened["environment"] == expected
    assert opened["delivery"]["buyer"] == json.loads(original)
    assert {p["path"]: p for p in opened["files"]} == {
        p["path"]: p for p in data["files"]
    }
    if case.code == "02003":
        checked = check_quantities(original, archive, agreement(case))
        assert checked["passed"] and checked["productSha256"] == digest(package), (
            checked
        )
    result = inspect(client, original, archive)
    assert result["passed"] and result["requestMatch"] == "matched", result["issues"][
        :3
    ]
    assert result["original"]["sha256"] == digest(original)
    assert result["input"]["sha256"] == digest(archive)
    assert result["sha256"] == digest(package)
    return original, package, archive, result


def export_examples(folder: Path) -> None:
    if not __debug__:
        raise RuntimeError("Enable Python assertions for the delivery rehearsal.")
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise SystemExit("Choose an empty directory for the Phase A fixtures.")
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        for case in CASES:
            original, package, archive, result = exercise(client, case)
            (folder / f"{case.name}.request.json").write_bytes(original)
            (folder / f"{case.name}.aasx").write_bytes(package)
            (folder / f"{case.name}.buyer.zip").write_bytes(archive)
            (folder / f"{case.name}.inspection.json").write_bytes(compact(result))
            if case.code == "02003":
                (folder / f"{case.name}.quantities.json").write_bytes(agreement(case))
            print(
                case.name,
                case.code,
                case.fmt,
                "expanded" if case.full else "required",
                digest(package),
            )


if __name__ == "__main__":
    export_examples(Path(sys.argv[1]))
