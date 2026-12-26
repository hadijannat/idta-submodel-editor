# SPDX-License-Identifier: MPL-2.0
"""Exercise the documented Classic ZIP route through the actual API router."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from aas_test_engines import file as aas_file
from app.dependencies import get_fetcher, get_hydrator, get_pdf_service
from app.errors import APIError, ErrorCode
from app.main import app
from app.routers import export
from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi.testclient import TestClient

PATH = "/api/export/batch"


def example():
    field = model.Property(
        id_short="Serial",
        value_type=model.datatypes.UnsignedLong,
        qualifier=[
            model.Qualifier(
                type_="SMT/Cardinality",
                value_type=str,
                value="One",
                kind=model.QualifierKind.TEMPLATE_QUALIFIER,
            )
        ],
    )
    template = model.Submodel(
        id_="urn:test:part",
        id_short="Part",
        kind=model.ModellingKind.TEMPLATE,
        submodel_element=[field],
    )
    shell = model.AssetAdministrationShell(
        id_="urn:test:template-shell",
        id_short="PartShell",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE,
            global_asset_id="urn:test:template-asset",
        ),
        submodel={model.ModelReference.from_referable(template)},
    )
    data = BytesIO()
    with aasx.AASXWriter(data) as writer:
        writer.write_all_aas_objects(
            "/aasx/data.json",
            model.DictObjectStore([shell, template]),
            aasx.DictSupplementaryFileContainer(),
            write_json=True,
        )
    return data.getvalue()


@pytest.fixture
def endpoint(monkeypatch):
    package = example()
    calls = []

    class Fetcher:
        async def fetch_template_aasx(self, path):
            calls.append(path)
            if path == "published/Unavailable":
                raise APIError(
                    ErrorCode.UPSTREAM_UNAVAILABLE, "Catalogue is unavailable."
                )
            return package

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Fetcher)
    return TestClient(app), calls


def item(number=1, **overrides):
    return {
        "template_name": "Drive",
        "form_data": {
            "elements": {"Serial": {"value": str(2**53 + number)}},
            "metadata": {"submodelId": f"urn:test:drive:{number}"},
        },
        **overrides,
    }


def test_static_path_reaches_batch_and_every_instance_roundtrips(endpoint):
    client, calls = endpoint
    entries = [item(i, format="json" if i % 2 else "aasx") for i in range(1, 101)]
    response = client.post(PATH + "?status=deprecated&version=2.0", json=entries)
    assert response.status_code == 200, response.text[:300]
    assert response.headers["content-type"] == "application/zip"
    assert calls == ["deprecated/Drive/2.0"]
    with ZipFile(BytesIO(response.content)) as archive:
        assert len(archive.namelist()) == 100
        for number, name in enumerate(archive.namelist(), 1):
            assert name == f"Drive_{number - 1}." + ("json" if number % 2 else "aasx")
            raw = archive.read(name)
            if name.endswith(".aasx"):
                with ZipFile(BytesIO(raw)) as product:
                    raw = product.read("aasx/data.json")
            data = json.loads(raw)
            result = aas_file.check_json_data(data, version="3.0")
            assert result.ok(), "\n".join(result.to_lines())
            (model_data,) = data["submodels"]
            assert model_data["id"] == f"urn:test:drive:{number}"
            assert int(model_data["submodelElements"][0]["value"]) == 2**53 + number
            assert (
                data["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"]
                == model_data["id"]
            )
    assert (
        client.post(
            "/api/export/Drive?format=json", json=item()["form_data"]
        ).status_code
        == 200
    )


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " bad.aasx",
        "A/a.aasx",
        r"A\a.aasx",
        "Example.pdf",
        "Aux.aasx",
        ".hidden.aasx",
        "x" * 251 + ".aasx",
        "label\n.aasx",
        "folder:a.aasx",
    ],
)
def test_nonportable_name_is_refused_before_any_row_is_built(endpoint, bad):
    client, calls = endpoint
    response = client.post(PATH, json=[item(), item(2, filename=bad)])
    assert response.status_code == 422
    assert response.json()["detail"]["row"] == 2
    assert calls == []


def test_conflicting_unicode_names_do_not_replace_a_product(endpoint):
    client, calls = endpoint
    entries = [item(filename="MöTOR.aasx"), item(2, filename="mo\u0308tor.AASX")]
    response = client.post(PATH, json=entries)
    assert response.status_code == 422
    assert response.json()["detail"] == {"row": 2, "conflicts_with": 1}
    assert not calls


def test_names_and_formats_are_not_silently_discarded(endpoint):
    client, calls = endpoint
    for entries in [
        [],
        [item()] * 101,
        [item(), item(format="xlsx")],
        [item(template_name="folder/template")],
    ]:
        assert client.post(PATH, json=entries).status_code == 422
    assert not calls
    response = client.post(PATH, json=[item(filename="Mötör.AASX")])
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["Mötör.AASX"]


def test_validation_never_returns_a_partial_zip(endpoint):
    client, _ = endpoint
    bad = item(2)
    bad["form_data"]["elements"]["Serial"]["value"] = "-1"
    response = client.post(PATH, json=[item(), bad, item(3)])
    assert response.status_code == 422, response.text[:300]
    assert response.headers["content-type"] == "application/json"
    detail = response.json()["detail"]
    assert detail["row"] == 2 and detail["template_name"] == "Drive"
    assert "Serial" in str(detail["errors"])


def test_service_status_and_row_are_preserved(endpoint):
    client, _ = endpoint
    response = client.post(PATH, json=[item(), item(2, template_name="Unavailable")])
    assert response.status_code == 503
    assert response.json()["detail"]["row"] == 2
    assert response.json()["code"] == "UPSTREAM_UNAVAILABLE"


def test_aggregate_limit_counts_output_before_zip_compression(endpoint, monkeypatch):
    client, _ = endpoint

    class Tiny:
        def hydrate_to_json(self, template, data):
            return "üü"

    monkeypatch.setitem(app.dependency_overrides, get_hydrator, Tiny)
    monkeypatch.setattr(export, "MAX_BATCH_BYTES", 7)
    response = client.post(PATH, json=[item(i, format="json") for i in range(2)])
    assert response.status_code == 413
    assert response.json()["detail"]["row"] == 2


def test_pdf_is_included_or_refused_instead_of_skipped(endpoint, monkeypatch):
    client, _ = endpoint
    monkeypatch.setitem(app.dependency_overrides, get_pdf_service, lambda: None)
    entries = [item(), item(2, format="pdf")]
    response = client.post(PATH, json=entries)
    assert response.status_code == 503 and response.json()["detail"]["row"] == 2

    class Report:
        def generate_pdf_from_form(self, template, data, **options):
            assert options["display_template_name"] == "Drive"
            assert options["include_conformance"] and not options["errors"]
            return b"%PDF-checked"

    monkeypatch.setitem(app.dependency_overrides, get_pdf_service, Report)
    monkeypatch.setattr(export.get_settings(), "pdf_enabled", True)
    response = client.post(PATH, json=entries)
    assert response.status_code == 200, response.text[:150]
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["Drive_0.aasx", "Drive_1.pdf"]
        assert archive.read("Drive_1.pdf") == b"%PDF-checked"


def test_single_export_unicode_filename_can_be_downloaded(endpoint):
    client, _ = endpoint
    response = client.post("/api/export/制御器?format=json", json=item()["form_data"])
    assert response.status_code == 200
    assert (
        response.headers["content-disposition"]
        == "attachment; filename*=UTF-8''%E5%88%B6%E5%BE%A1%E5%99%A8.json"
    )
