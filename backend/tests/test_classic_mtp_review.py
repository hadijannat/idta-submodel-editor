# SPDX-License-Identifier: MPL-2.0
"""A shared MTP source stays unchanged until both file references are reviewed."""

import json
from hashlib import sha256

import pytest
from app.services.classic_files import PackageFileError
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from scripts.classic_readback import read_output, strict_reopen

from tests.test_aasx_reader_templates import _package
from tests.test_concept_inventory import ref

SEMANTIC = "https://admin-shell.io/vdi/2658/1/0/MTPSUCLib/ModuleTypePackage"
PATH = "/aasx/Example.aml"
TARGET = "urn:sm:assembly"
LINK = "https://supplier.example.invalid/orders/pump.mtp"


def source(
    *,
    related=None,
    extra=(),
    qualifiers=(),
    companion_kind="Template",
    locked_primary=False,
    stored=None,
):
    file = {
        "modelType": "File",
        "idShort": "MTPFile",
        "contentType": "application/mtp",
        "value": PATH,
        "semanticId": ref(SEMANTIC),
    }
    template = {
        "modelType": "Submodel",
        "kind": "Template",
        "id": "urn:submodeltemplate:package",
        "idShort": "ModuleTypePackage",
        "submodelElements": [file],
    }
    if locked_primary:
        file["qualifiers"] = [READ_ONLY]
    secondary = {
        "modelType": "Submodel",
        "kind": companion_kind,
        "id": TARGET,
        "idShort": "ProcessEquipmentAssembly",
        "submodelElements": [{**file, **(related or {})}, *extra],
    }
    if qualifiers:
        secondary["qualifiers"] = list(qualifiers)
    raw = json.dumps({"submodels": [template, secondary]}).encode()
    package = _package(raw, part="aasx/data.json")
    if stored:
        from io import BytesIO
        from zipfile import ZipFile

        buf = BytesIO(package)
        with ZipFile(buf, "a") as archive:
            archive.writestr(stored, b"preserve the unrecognised source part")
        package = buf.getvalue()
    return package


def submission(data, link=LINK):
    return {
        "elements": {"MTPFile": {"value": link, "contentType": "application/mtp"}},
        "metadata": {
            "sharedMtpLink": {
                "templateSha256": sha256(data).hexdigest(),
                "companionId": TARGET,
                "href": link,
            },
        },
    }


def values(doc):
    return {
        item["idShort"]: (
            item["submodelElements"][0]["value"],
            item["submodelElements"][0]["contentType"],
        )
        for item in doc["submodels"]
    }


def test_without_a_decision_a_change_cannot_spread_to_another_submodel():
    data = source()
    form = submission(data)
    form["metadata"].clear()
    schema = ParserService().parse_aasx_to_ui_schema(data)
    assert schema["sharedMtpFile"] == {"path": PATH, "companionId": TARGET}
    assert schema["templateSha256"] == sha256(data).hexdigest()
    service = HydratorService()
    model = json.loads(service.hydrate_to_json(data, form))
    assert values(model) == {
        "ModuleTypePackage": (LINK, "application/mtp"),
        "ProcessEquipmentAssembly": (PATH, "application/mtp"),
    }
    with pytest.raises(PackageFileError, match="missing"):
        service.hydrate_submodel(data, form)


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_review_changes_only_the_two_named_references_and_keeps_source_bytes(fmt):
    data = source()
    form = submission(data)
    schema = ParserService().parse_aasx_to_ui_schema(data)
    errors, _ = validate_form_data(schema, form)
    assert not errors
    service = HydratorService()
    output = (
        service.hydrate_to_json(data, form, verify_json=True).encode()
        if fmt == "json"
        else service.hydrate_submodel(
            data, form, write_json=fmt == "aasx", verify_json=fmt == "aasx"
        )
    )
    doc, sdk, package = read_output(output, fmt)
    assert not sdk
    assert values(doc) == {
        "ModuleTypePackage": (LINK, "application/mtp"),
        "ProcessEquipmentAssembly": (LINK, "application/mtp"),
    }
    (companion,) = (m for m in doc["submodels"] if m["id"] == TARGET)
    assert companion["submodelElements"][0]["semanticId"] == ref(SEMANTIC)
    if package:
        assert not strict_reopen(package, doc)
    assert not form.get("attachments")
    assert sha256(data).hexdigest() == schema["templateSha256"]
    assert (
        values(json.loads(service.hydrate_to_json(data, {"elements": {}})))[
            "ProcessEquipmentAssembly"
        ][0]
        == PATH
    )


def assert_held(data, form):
    schema = ParserService().parse_aasx_to_ui_schema(data)
    errors, _ = validate_form_data(schema, form)
    assert "metadata.sharedMtpLink" in {error.field for error in errors}
    with pytest.raises(ValueError, match="MTP"):
        HydratorService().hydrate_to_json(data, form)


@pytest.mark.parametrize(
    "change",
    [
        {"templateSha256": "0" * 64},
        {"companionId": "urn:sm:other"},
        {"href": LINK.replace("pump", "other")},
        {"override": True},
    ],
)
def test_stale_and_extra_decision_fields_are_refused(change):
    data = source()
    form = submission(data)
    form["metadata"]["sharedMtpLink"].update(change)
    assert_held(data, form)


@pytest.mark.parametrize(
    "link",
    [
        "http://supplier.example.invalid/pump.mtp",
        "https://user:pass@vendor.example.invalid/pump.mtp",
        "https://supplier.example.invalid/pump.mtp?token=example",
        "https://supplier.example.invalid/pump.mtp#private",
        "https://supplier.example.invalid/../pump.mtp",
        "https://supplier.example.invalid/%2e%2e/pump.mtp",
        "https://supplier.example.invalid/a\\pump.mtp",
        "https://supplier.example.invalid/pack.aml",
        "/aasx/Example.aml",
        "https:///pump.mtp",
        "https://supplier.example.invalid/a\npump.mtp",
    ],
)
def test_approval_is_restricted_to_a_plain_https_mtp_location(link):
    data = source()
    assert_held(data, submission(data, link))


@pytest.mark.parametrize(
    "edit",
    [
        {"value": "https://vendor.example.invalid/other.mtp"},
        {"contentType": "text/plain"},
        {"semanticId": "urn:other"},
        {"occurrences": [{"value": LINK}]},
    ],
)
def test_recheck_the_edit_alongside_the_recorded_link(edit):
    data = source()
    form = submission(data)
    form["elements"]["MTPFile"].update(edit)
    assert_held(data, form)


READ_ONLY = {"type": "AccessMode", "valueType": "xs:string", "value": "ReadOnly"}


@pytest.mark.parametrize(
    "variant",
    [
        {"related": {"semanticId": ref("urn:other")}},
        {"related": {"value": "/aasx/different.aml"}},
        {"related": {"contentType": "text/xml"}},
        {"related": {"idShort": "AssemblyDocument"}},
        {"related": {"qualifiers": [READ_ONLY]}},
        {"qualifiers": [READ_ONLY]},
        {"locked_primary": True, "related": {"qualifiers": []}},
        {"companion_kind": "Instance"},
        {"stored": "aasx/Example.aml"},
        {"stored": "aasx/EXAMPLE.AML"},
        {"stored": "aasx/%45xample.aml"},
        {
            "extra": [
                {
                    "modelType": "File",
                    "idShort": "Extra",
                    "value": PATH,
                    "contentType": "application/mtp",
                }
            ]
        },
        {
            "extra": [
                {
                    "modelType": "File",
                    "idShort": "Alias",
                    "value": PATH.lower(),
                    "contentType": "application/mtp",
                }
            ]
        },
    ],
)
def test_unrelated_ambiguous_or_locked_references_never_offer_the_action(variant):
    data = source(**variant)
    assert not ParserService().parse_aasx_to_ui_schema(data).get("sharedMtpFile")
    assert_held(data, submission(data))
