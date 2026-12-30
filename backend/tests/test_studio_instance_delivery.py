# SPDX-License-Identifier: MPL-2.0
"""AASX JSON with explicit instance kinds stays a separate reviewed product."""

import io
import json
import zipfile
from copy import deepcopy

import pytest
from app.services.studio import delivery
from app.services.studio import writer_profiles as profiles
from app.services.studio.model_data import compact
from app.services.studio.safety import StudioError

from tests.studio_battery import TestClient, app, build, exercise, post
from tests.test_studio_basyx_delivery import issue, rejected

PROFILE = "aasx-json-explicit-instance"
FORMAT = "aasx-json"


def fixture():
    return {
        "submodels": [
            {
                "modelType": "Submodel",
                "id": "urn:example:one",
                "submodelElements": [{"modelType": "SubmodelElementList", "value": []}],
            },
            {"modelType": "Submodel", "kind": "Template", "id": "urn:example:two"},
            {"modelType": "Submodel", "kind": "Instance", "id": "urn:example:three"},
        ],
        "conceptDescriptions": [{"modelType": "ConceptDescription"}],
    }


def test_only_absent_submodel_kinds_change_without_mutating_the_draft():
    obj = fixture()
    before = compact(obj)
    expected = deepcopy(obj)
    expected["submodels"][0]["kind"] = "Instance"
    generated, count = profiles.prepare_for_writer(obj, PROFILE, FORMAT, target="3.1")
    assert type(count) is int and count == 1
    assert compact(obj) == before
    assert compact(generated) == compact(expected)
    again, count = profiles.prepare_for_writer(generated, PROFILE, FORMAT, target="3.1")
    assert count == 0 and again is generated


@pytest.mark.parametrize("env", [{}, {"submodels": []}])
def test_no_added_submodels(env):
    result, count = profiles.prepare_for_writer(env, PROFILE, FORMAT, target="3.1")
    assert result is env and count == 0


@pytest.mark.parametrize("submodels", [None, {}, [None], [{"modelType": "Property"}]])
def test_wrong_shape_cannot_receive_an_instance_kind(submodels):
    with pytest.raises(StudioError):
        profiles.prepare_for_writer(
            {"submodels": submodels}, PROFILE, FORMAT, target="3.1"
        )


@pytest.mark.parametrize(
    ("target", "fmt"),
    [
        ("3.1", "json"),
        ("3.1", "aasx-xml"),
        ("3.1", "xml"),
        ("3.0", FORMAT),
        (None, FORMAT),
    ],
)
def test_requires_aas31_and_aasx_json(target, fmt):
    with pytest.raises(StudioError):
        profiles.prepare_for_writer(fixture(), PROFILE, fmt, target=target)


def test_checks_size_after_expansion(monkeypatch):
    obj = fixture()
    generated, _ = profiles.prepare_for_writer(obj, PROFILE, FORMAT, target="3.1")
    size = len(compact(generated))
    monkeypatch.setattr(profiles, "MAX_MODEL", size)
    assert profiles.prepare_for_writer(obj, PROFILE, FORMAT, target="3.1")[1] == 1
    monkeypatch.setattr(profiles, "MAX_MODEL", size - 1)
    with pytest.raises(StudioError, match="too large"):
        profiles.prepare_for_writer(obj, PROFILE, FORMAT, target="3.1")


def missing_instance():
    payload = build()
    submodels = payload["environment"]["submodels"]
    assert len(submodels) >= 2
    for sm in submodels:
        sm["kind"] = "Instance"
    submodels[0].pop("kind")
    return payload


def test_delivery_keeps_buyer_terms_files_list_flags_and_reports_the_new_count():
    payload = missing_instance()
    untouched = compact(payload)
    expected = deepcopy(payload["environment"])
    expected["submodels"][0]["kind"] = "Instance"
    with TestClient(app) as client:
        original, package, archive, report, _ = exercise(
            client,
            "3.1",
            FORMAT,
            payload=payload | {"writerProfile": PROFILE},
            expected_environment=expected,
        )
    assert compact(payload) == untouched
    assert report["writerProfile"] == PROFILE
    assert type(report["explicitInstanceDefaults"]) is int
    assert report["explicitInstanceDefaults"] == 1
    assert "explicitOrderDefaults" not in report
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        assert json.loads(zf.read("buyer.request.json")) == json.loads(original)
        assert zf.read("product.aasx") == package
        assert b"Instance kinds made explicit" in zf.read("Review.txt")
        assert b"BaSyx Java" not in zf.read("Review.txt")
        receipt = json.loads(zf.read("checks.json"))["report"]
        assert receipt["writerProfile"] == PROFILE
        assert receipt["explicitInstanceDefaults"] == 1
        assert "explicitOrderDefaults" not in receipt


@pytest.mark.parametrize("selected", [False, True])
def test_changing_the_output_after_review_requires_fresh_approval(selected):
    payload = missing_instance()
    alternate = payload | {"writerProfile": PROFILE}
    reviewed, changed = (alternate, payload) if selected else (payload, alternate)
    with TestClient(app) as client:
        issue(client, "3.1", FORMAT)
        report = post(client, "review", reviewed)
        assert report["ready"]
        response = client.post(
            "/api/studio/review?kind=delivery",
            json=changed
            | {
                "expectedSha256": report["sha256"],
                "expectedBuyerSha256": report["buyerSha256"],
            },
        )
    rejected(response, "reviewed file has changed")


def test_no_change_keeps_the_same_product_and_does_not_change_default_reports():
    payload = missing_instance()
    payload["environment"]["submodels"][0]["kind"] = "Instance"
    plain, data = delivery.review(payload, set())
    result, again = delivery.review(payload | {"writerProfile": PROFILE}, set())
    assert result["ready"] and data == again
    assert plain["sha256"] == result["sha256"]
    assert result["explicitInstanceDefaults"] == 0
    assert "writerProfile" not in plain and "explicitInstanceDefaults" not in plain


def test_invalid_input_is_not_repaired_by_the_profile():
    payload = missing_instance()
    payload["environment"]["submodels"][0]["kind"] = "Unknown"
    report, data = delivery.review(payload | {"writerProfile": PROFILE}, set())
    assert not report["ready"] and data is None
    assert "explicitInstanceDefaults" not in report


def test_batch_keeps_the_choice_local_to_one_row():
    payload = missing_instance()
    product = payload | {"writerProfile": PROFILE}
    with TestClient(app) as client:
        issue(client, "3.1", FORMAT)
        rejected(
            client.post(
                "/api/studio/review?kind=batch",
                json={"rows": [payload], "writerProfile": PROFILE},
            ),
            "Set writerProfile on each row",
        )
        result = post(client, "review?kind=batch", {"rows": [product]})
    row = result["products"][0]["report"]
    assert row["ready"] and row["explicitInstanceDefaults"] == 1
    assert row["writerProfile"] == PROFILE and "explicitOrderDefaults" not in row


def test_buyer_format_takes_priority_over_a_conflicting_local_setting():
    payload = build("3.1", "aasx-xml")
    payload.update(target="3.1", format=FORMAT, writerProfile=PROFILE)
    with TestClient(app) as client:
        issue(client, "3.1", "aasx-xml")
        response = client.post("/api/studio/review", json=payload)
    rejected(response, "does not support this format")


def test_buyer_version_takes_priority_over_a_conflicting_local_setting():
    payload = build("3.0", FORMAT)
    payload.update(target="3.1", format=FORMAT, writerProfile=PROFILE)
    with TestClient(app) as client:
        issue(client, "3.0", FORMAT)
        response = client.post("/api/studio/review", json=payload)
    rejected(response, "require AAS 3.1")
