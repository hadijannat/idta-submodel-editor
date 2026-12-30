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


PART = "/aasx/mtp/package.mtp"
CAEX = b'<CAEXFile SchemaVersion="2.15"><InstanceHierarchy Name="Test"/></CAEXFile>'


def _transport(name="Manifest.aml", body=CAEX, *, method=8, extra=False, link=False):
    from io import BytesIO
    from zipfile import ZipFile, ZipInfo

    out = BytesIO()
    with ZipFile(out, "w") as archive:
        entry = ZipInfo(name)
        if link:
            entry.external_attr = 0o120777 << 16
        archive.writestr(entry, body, compress_type=method)
        if extra:
            archive.writestr("Notes.txt", "Separate evidence")
    return out.getvalue()


def _embedded(data, package):
    from tests.test_classic_files import _file

    return {**submission(data, PART), "attachments": [_file(PART, "application/mtp", package)]}


@pytest.mark.parametrize("as_json", [True, False])
@pytest.mark.parametrize("method, name", [(0, "manifest.aml"), (8, "Manifest.aml")])
def test_review_embeds_the_original_mtp_once_for_both_submodels(as_json, method, name):
    from io import BytesIO
    from zipfile import ZipFile

    from app.services.classic_uploads import source_file_issues

    data = source()
    blob = _transport(name, method=method)
    form = _embedded(data, blob)
    service = HydratorService()
    errors, _ = validate_form_data(ParserService().parse_aasx_to_ui_schema(data), form)
    assert not errors
    objects, files = service.hydrate_to_stores(data, submission(data, PART))
    issue, = source_file_issues(objects, files, reviewed_mtp=True)
    assert issue["path"] == PART and issue["referenceCount"] == 2 and "uploadBlock" not in issue
    assert source_file_issues(objects, files)[0]["uploadBlock"] == "extension"

    output = service.hydrate_submodel(data, form, write_json=as_json, verify_json=as_json)
    doc, sdk, package = read_output(output, "aasx" if as_json else "aasx-xml")
    assert not sdk and package and not strict_reopen(package, doc)
    assert values(doc) == {
        "ModuleTypePackage": (PART, "application/mtp"),
        "ProcessEquipmentAssembly": (PART, "application/mtp"),
    }
    with ZipFile(BytesIO(output)) as archive:
        assert archive.namelist().count(PART[1:]) == 1
        assert archive.read(PART[1:]) == blob
    assert sha256(data).hexdigest() == form["metadata"]["sharedMtpLink"]["templateSha256"]


def test_a_model_reference_does_not_supply_a_file_or_permit_general_archives():
    from app.services.classic_uploads import verify_media

    data = source()
    form = submission(data, PART)
    model = json.loads(HydratorService().hydrate_to_json(data, form, verify_json=True))
    assert set(values(model).values()) == {(PART, "application/mtp")}
    with pytest.raises(PackageFileError, match="missing"):
        HydratorService().hydrate_submodel(data, form)
    with pytest.raises(PackageFileError):
        verify_media(_transport(), ".mtp", "application/mtp")
    unreviewed = _embedded(data, _transport())
    del unreviewed["metadata"]["sharedMtpLink"]
    with pytest.raises(PackageFileError):
        HydratorService().hydrate_submodel(data, unreviewed)


@pytest.mark.parametrize(
    "change",
    ["aml", "name", "extra", "type", "empty", "large", "directory", "comment", "trailing",
     "linked", "crc", "prefix", "xml", "schema", "method", "local-name", "header",
     "damaged-signature", "extra-volume", "disallowed-option"],
)
def test_embedded_mtp_requires_an_intact_bounded_single_manifest(change):
    blob = _transport()
    if change == "aml":
        blob = CAEX
    elif change == "name":
        blob = _transport("Example.aml")
    elif change == "extra":
        blob = _transport(extra=True)
    elif change == "type":
        blob = _transport(body=b"<Drawing/>")
    elif change == "empty":
        blob = _transport(body=b"")
    elif change == "large":
        blob = _transport(body=b" " * (8 * 1024**2 + 1))
    elif change == "directory":
        blob = _transport("folder/Manifest.aml")
    elif change == "comment":
        blob = blob[:-2] + bytes([1, 0, 65])
    elif change == "trailing":
        blob += b"extra"
    elif change == "linked":
        blob = _transport(link=True)
    elif change == "crc":
        blob = _transport(method=0).replace(b"Test", b"Best")
    elif change == "prefix":
        blob = b"extra" + blob
    elif change == "xml":
        blob = _transport(body=b"<CAEXFile")
    elif change == "schema":
        blob = _transport(body=CAEX.replace(b"2.15", b"1.99"))
    elif change == "method":
        blob = _transport(method=12)
    elif change == "damaged-signature":
        blob = b"XX" + blob[2:]
    elif change == "extra-volume":
        start = blob.index(b"PK\x01\x02") + 34
        blob = blob[:start] + b"\x01" + blob[start + 1:]
    elif change == "disallowed-option":
        blob = _transport(method=0)
        start = blob.index(b"PK\x01\x02") + 8
        blob = blob[:start] + b"\x02" + blob[start + 1:]
        blob = blob[:6] + b"\x02" + blob[7:]
    elif change == "local-name":
        blob = blob.replace(b"Manifest.aml", b"Different.xx", 1)
    elif change == "header":
        blob = blob[:22] + bytes(4) + blob[26:]
    data = source()
    with pytest.raises(PackageFileError):
        HydratorService().hydrate_submodel(data, _embedded(data, blob))


@pytest.mark.parametrize("collision", ["stored", "alias", "reference"])
def test_embedded_mtp_cannot_take_over_an_existing_part_or_reference(collision):
    if collision == "reference":
        other = {"idShort": "Other", "modelType": "File", "contentType": "application/mtp"}
        data = source(extra=[{**other, "value": PART}])
    else:
        data = source(stored=PART[1:] if collision == "stored" else PART[1:].upper())
    with pytest.raises(ValueError, match="MTP package path"):
        HydratorService().hydrate_submodel(data, _embedded(data, _transport()))
