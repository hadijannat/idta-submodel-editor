# SPDX-License-Identifier: MPL-2.0
"""Flag conflicting source codes without editing or constraining the data."""

import pytest
from app.services.parser import ParserService
from basyx.aas import model

from tests.test_template_requirements import _build_aasx, _concept_description, _ref


def _parse(text, identifier, pairs, kind=model.ModellingKind.TEMPLATE):
    source = model.Property(
        id_short="Language",
        value_type=model.datatypes.String,
        value=text,
        semantic_id=_ref("urn:language"),
        value_id=identifier,
    )
    concept = _concept_description(
        "urn:language",
        value_list={model.ValueReferencePair(value, ref) for value, ref in pairs},
    )
    package = _build_aasx([source], [concept], kind=kind)
    schema = ParserService().parse_aasx_to_ui_schema(package)
    assert not schema.get("incompleteSource")
    return schema["elements"][0]


@pytest.mark.parametrize("kind", [model.ModellingKind.TEMPLATE, model.ModellingKind.INSTANCE])
@pytest.mark.parametrize("multi", [False, True])
def test_report_original_code_disagreement_without_replacing_either_side(kind, multi):
    pairs = [("en", _ref("urn:listed"))]
    if multi:
        pairs.append(("fr", _ref("urn:french")))
    row = _parse("en", _ref("urn:original"), pairs, kind)
    assert row["value"] == "en"
    assert row["valueId"] == "urn:original"
    assert "different value identifiers" in " ".join(row.get("notes") or [])
    assert not row.get("formatHint")
    assert not row.get("allowedValuesStrict")
    if multi:
        assert any(p["valueId"] == "urn:listed" for p in row["allowedValues"])
    else:
        assert row["exampleValues"] == ["en"]
        assert not row.get("allowedValues")


def _qualified():
    return model.ExternalReference(
        key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:original"),),
        referred_semantic_id=_ref("urn:scheme"),
    )


def _chain():
    return model.ExternalReference(
        key=(
            model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:parent"),
            model.Key(model.KeyTypes.FRAGMENT_REFERENCE, "urn:original"),
        )
    )


@pytest.mark.parametrize(
    ("text", "identifier", "pairs"),
    [
        ("en", _ref("urn:listed"), [("en", _ref("urn:listed"))]),
        ("en", None, [("en", _ref("urn:listed"))]),
        ("fr", _ref("urn:original"), [("en", _ref("urn:listed"))]),
        ("EN", _ref("urn:original"), [("en", _ref("urn:listed"))]),
        (" en", _ref("urn:original"), [("en", _ref("urn:listed"))]),
        ("en", _chain(), [("en", _ref("urn:listed"))]),
        ("en", _qualified(), [("en", _ref("urn:listed"))]),
        ("en", _ref("urn:listed"), [("en", _chain())]),
        ("en", _ref("urn:listed"), [("en", _qualified())]),
        ("en", _ref("urn:original"), [("en", _ref("urn:x")), ("en", _ref("urn:y"))]),
    ],
)
def test_do_not_simplify_or_infer_ambiguous_pairs(text, identifier, pairs):
    row = _parse(text, identifier, pairs)
    assert "different value identifiers" not in " ".join(row.get("notes") or [])
