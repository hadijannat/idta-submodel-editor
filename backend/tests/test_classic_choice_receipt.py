# SPDX-License-Identifier: MPL-2.0
"""A selection is reviewed separately from strict whole-source conservation."""

import json
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from scripts.classic_readback import canonical, concept_delta, read_source, sha
from scripts.review_classic_choices import compare_choices, read_export, review

from tests.test_concept_inventory import chosen, definition, package

SOURCE = "d" * 64
KEY = sha(b"urn:test:concept")
LEFT = definition("Original")
RIGHT = definition("Alternative")
UNIQUE = definition("Single", "urn:test:single")
RECEIPT = {
    "schema": "classic-concept-receipt/v1",
    "templateSha256": SOURCE,
    "selections": {KEY: sha(canonical(RIGHT))},
}


def env(*definitions):
    return {"conceptDescriptions": list(definitions)}


def test_every_occurrence_has_a_disposition_even_when_the_selected_value_repeats():
    original = env(LEFT, RIGHT, RIGHT, UNIQUE, UNIQUE)
    actual = env(UNIQUE, RIGHT)
    proof = compare_choices(original, actual, SOURCE, RECEIPT)
    assert proof["sourceOccurrences"] == 5
    assert proof["delivered"] == 2
    assert proof["conflicts"] == 1
    assert proof["distinctAlternatives"] == 1
    assert proof["repeatOccurrences"] == 2
    assert proof["accounting"] == [
        "unselected",
        "delivered",
        "repeat",
        "delivered",
        "repeat",
    ]
    assert len(proof["occurrences"]) == 5
    assert proof["occurrences"][0] == {
        "idSha256": KEY,
        "definitionSha256": sha(canonical(LEFT)),
    }
    assert "urn:test:" not in json.dumps(proof)
    assert concept_delta(original, actual)["missing"]  # The raw audit still holds.
    assert original == env(LEFT, RIGHT, RIGHT, UNIQUE, UNIQUE)


@pytest.mark.parametrize(
    "change",
    [
        {"templateSha256": "0" * 64},
        {"schema": "classic-concept-receipt/v2"},
        {"freeText": "ignored"},
        {"selections": {KEY: "a" * 64}},
        {"selections": {}},
        {"selections": []},
        {"selections": {KEY: None}},
        {"selections": {**RECEIPT["selections"], "f" * 64: "0" * 64}},
    ],
)
def test_mismatched_receipt_never_proves_the_selection(change):
    with pytest.raises(ValueError):
        compare_choices(env(LEFT, RIGHT), env(RIGHT), SOURCE, {**RECEIPT, **change})


@pytest.mark.parametrize(
    "delivered",
    [
        env(RIGHT),
        env(RIGHT, UNIQUE, UNIQUE),
        env(LEFT, UNIQUE),
        env(RIGHT, UNIQUE, definition("Extra", "urn:extra")),
        env({**RIGHT, "idShort": "Renamed"}, UNIQUE),
        env({**RIGHT, "isCaseOf": list(reversed(RIGHT["isCaseOf"]))}, UNIQUE),
    ],
)
def test_missing_changed_unselected_extra_or_repeated_deliveries_are_rejected(
    delivered,
):
    with pytest.raises(ValueError):
        compare_choices(env(LEFT, RIGHT, UNIQUE), delivered, SOURCE, RECEIPT)


def test_same_definitions_under_a_second_id_require_a_separate_choice():
    original = env(
        LEFT, RIGHT, {**LEFT, "id": "urn:second"}, {**RIGHT, "id": "urn:second"}
    )
    with pytest.raises(ValueError):
        compare_choices(
            original, env(RIGHT, {**RIGHT, "id": "urn:second"}), SOURCE, RECEIPT
        )


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_verify_an_actual_download_from_the_exact_source_and_a_matching_receipt(
    fmt, monkeypatch
):
    data = package(LEFT, RIGHT, UNIQUE, xml=True)
    parsed = ParserService().parse_aasx_to_ui_schema(data)
    form = chosen(parsed["conceptChoices"], 1)
    original, _, _, _ = read_source(data)
    selected = form["metadata"]["conceptSelections"]
    receipt = {**RECEIPT, "templateSha256": sha(data), "selections": selected}
    service = HydratorService()
    output = (
        service.hydrate_to_json(data, form).encode()
        if fmt == "json"
        else service.hydrate_submodel(data, form, write_json=fmt == "aasx")
    )
    before = deepcopy(original)
    monkeypatch.setattr(
        "scripts.review_classic_choices.published_pins", lambda: {sha(data): "99999@1"}
    )
    proof = review(data, canonical(receipt), output)
    assert proof["format"] == fmt
    assert proof["line"] == "99999@1"
    assert proof["artifactSha256"] == sha(output)
    assert proof["receiptSha256"] == sha(canonical(receipt))
    assert proof["templateSha256"] == sha(data)
    assert proof["delivered"] == 2 and proof["distinctAlternatives"] == 1
    assert before == original
    with pytest.raises(ValueError):
        review(
            data,
            canonical(
                {
                    **receipt,
                    "selections": chosen(parsed["conceptChoices"], 0)["metadata"][
                        "conceptSelections"
                    ],
                }
            ),
            output,
        )
    with pytest.raises(ValueError):
        review(data, b'{"schema":"unused",' + canonical(receipt)[1:], output)


def test_refuse_an_unknown_source_before_trying_to_open_it():
    with pytest.raises(ValueError, match="pinned"):
        review(b"not an upstream package", b"{}", b"{}")


@pytest.mark.parametrize(
    "payload",
    [
        b"{}",
        b"[]",
        b'{"conceptDescriptions":[],"conceptDescriptions":[]}',
        b'{"conceptDescriptions":[],"extra":NaN}',
        b"PK\x03\x04truncated",
    ],
)
def test_invalid_or_ambiguous_documents_are_rejected(payload):
    with pytest.raises(ValueError):
        read_export(payload)


def test_refuse_ambiguous_model_parts_even_if_one_part_can_be_read():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("aasx/data.json", canonical(env(LEFT)))
        archive.writestr("aasx/data.xml", b"unrelated")
    with pytest.raises(ValueError, match="model part"):
        read_export(stream.getvalue())


def test_a_loose_model_at_the_usual_path_cannot_substitute_for_an_aasx():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("aasx/data.json", canonical(env(LEFT)))
    with pytest.raises(ValueError, match="model part"):
        read_export(stream.getvalue())


def test_refuse_an_oversized_download_and_oversized_receipt(monkeypatch):
    module = "scripts.review_classic_choices."
    monkeypatch.setattr(module + "_MAX_FILE", 1)
    with pytest.raises(ValueError, match="oversized download"):
        read_export(canonical(env(LEFT)))
    monkeypatch.setattr(module + "published_pins", lambda: {sha(b"x"): "99999@1"})
    monkeypatch.setattr(module + "_MAX_RECEIPT", 8)
    with pytest.raises(ValueError, match="oversized concept receipt"):
        review(b"x", canonical(RECEIPT), b"")
