# SPDX-License-Identifier: MPL-2.0
"""A code change must not leave the original coded value attached."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from basyx.aas import model

from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from tests.test_template_requirements import _build_aasx, _concept_description, _ref


def _model_code(code):
    return model.ModelReference(
        key=(model.Key(model.KeyTypes.SUBMODEL, code),),
        type_=model.Submodel,
    )


def _source(model_id=False, extra=(), suffix="", original="one", *, repeated=False):
    original_id = _model_code("urn:one") if model_id else _ref("urn:one")
    prop = model.Property(
        id_short="Event",
        value_type=model.datatypes.String,
        value=original,
        semantic_id=_ref("urn:events"),
        value_id=original_id,
    )
    pairs = [("one", _ref("urn:one")), ("two", _ref("urn:two" + suffix)), *extra]
    concept = _concept_description(
        "urn:events",
        value_list={model.ValueReferencePair(text, ref) for text, ref in pairs},
    )
    if repeated:
        rows = model.SubmodelElementList(
            id_short="Records",
            type_value_list_element=model.SubmodelElementCollection,
            value=[model.SubmodelElementCollection(id_short=None, value=[prop])],
        )
        return _build_aasx([rows], [concept])
    return _build_aasx([prop], [concept])


def _submitted(**edit):
    return {"elements": {"Event": edit}}


def _errors(blob, data):
    schema = ParserService().parse_aasx_to_ui_schema(blob)
    errors, _ = validate_form_data(schema, data)
    return [(e.field, e.code) for e in errors]


def _output(blob, data, service=None):
    service = service or HydratorService()
    objects, _ = service.hydrate_to_stores(blob, data, output_kind="template")
    sm, = (obj for obj in objects if isinstance(obj, model.Submodel))
    item, = sm.submodel_element
    return item.value, item.value_id


@pytest.mark.parametrize("model_id", [False, True])
def test_offer_only_codes_from_the_matching_concept(model_id):
    schema = ParserService().parse_aasx_to_ui_schema(_source(model_id))
    row, = schema["elements"]
    assert row["valueIdPairs"] == [
        {"value": "one", "valueId": "urn:one"},
        {"value": "two", "valueId": "urn:two"},
    ]
    assert row["valueId"] == "urn:one"


@pytest.mark.parametrize("model_id", [False, True])
@pytest.mark.parametrize(
    "change",
    [
        {"value": "two"},
        {"value": "two", "valueId": "urn:one"},
        {"value": "one", "valueId": "urn:two"},
        {"value": "two", "valueId": "urn:unlisted"},
        {"value": "Two", "valueId": "urn:two"},
        {"value": "two ", "valueId": "urn:two"},
        {"value": "external"},
        {"value": "two", "valueId": "urn:two", "semanticId": "urn:another-dictionary"},
    ],
)
def test_block_inconsistent_code_edits_and_replay_of_a_different_dictionary(model_id, change):
    data = _submitted(**change)
    blob = _source(model_id)
    assert ("Event.valueId", "value_id_mismatch") in _errors(blob, data)
    with pytest.raises(ValueError, match="value ID"):
        _output(blob, data)


@pytest.mark.parametrize("model_id", [False, True])
def test_adopt_explicit_pair_from_dictionary_with_its_own_reference_kind(model_id):
    blob = _source(model_id)
    data = _submitted(value="two", valueId="urn:two")
    assert not _errors(blob, data)
    assert _output(blob, data) == ("two", _ref("urn:two"))
    assert data == _submitted(value="two", valueId="urn:two")
    assert _output(blob, _submitted(value="one")) == (
        "one", _model_code("urn:one") if model_id else _ref("urn:one")
    )


@pytest.mark.parametrize("model_id", [False, True])
@pytest.mark.parametrize("value", ["two", "external"])
@pytest.mark.parametrize("cleared", [None, ""])
def test_allow_an_explicit_removal_without_reassigning_a_code(model_id, value, cleared):
    blob = _source(model_id)
    data = _submitted(value=value, valueId=cleared)
    assert not _errors(blob, data)
    assert _output(blob, data) == (value, None)


@pytest.mark.parametrize(
    "extra",
    [
        ("other", _ref("urn:one")),
        ("two", _ref("urn:another")),
        ("other", _model_code("urn:three")),
        (" third", _ref("urn:third")),
    ],
)
def test_do_not_offer_an_ambiguous_or_mixed_dictionary(extra):
    schema = ParserService().parse_aasx_to_ui_schema(_source(extra=[extra]))
    assert not schema["elements"][0].get("valueIdPairs")


def test_a_preexisting_disagreement_never_rewrites_the_template():
    blob = _source(original="two")
    schema = ParserService().parse_aasx_to_ui_schema(blob)
    assert not schema["elements"][0].get("valueIdPairs")
    assert "different value identifiers" in " ".join(schema["elements"][0]["notes"])
    assert _output(blob, _submitted(value="two")) == ("two", _ref("urn:one"))


def test_separate_sources_do_not_share_their_dictionary():
    service = HydratorService()
    inputs = [(_source(model_id=True, suffix=suffix), suffix) for suffix in ("-a", "-b")]

    def exercise(entry):
        blob, suffix = entry
        chosen = "urn:two" + suffix
        return _output(blob, _submitted(value="two", valueId=chosen), service)

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert list(workers.map(exercise, inputs)) == [
            ("two", _ref("urn:two-a")),
            ("two", _ref("urn:two-b")),
        ]
    assert not getattr(service, "_code_source", None)


@pytest.mark.parametrize("position", [0, 1])
def test_new_record_uses_its_own_code_and_keeps_the_source_row(position):
    blob = _source(model_id=True, repeated=True)
    original = {"sourceItem": 0, **_submitted(value="one")}
    extra = {"sourceItem": "new", **_submitted(value="two")}
    items = [original]
    items.insert(position, extra)
    draft = {"elements": {"Records": {"items": items}}}

    assert _errors(blob, draft) == [
        (f"Records[{position}].Event.valueId", "value_id_mismatch")
    ]
    engine = HydratorService()
    with pytest.raises(ValueError, match="value ID"):
        engine.hydrate_to_stores(blob, draft, output_kind="template")

    for selected, expected in (("urn:two", _ref("urn:two")), (None, None)):
        extra["elements"]["Event"]["valueId"] = selected
        assert not _errors(blob, draft)
        objects, _ = engine.hydrate_to_stores(blob, draft, output_kind="template")
        submodel, = (obj for obj in objects if isinstance(obj, model.Submodel))
        records, = submodel.submodel_element
        result = []
        for record in records.value:
            event, = record.value
            result.append((event.value, event.value_id))
        assert result.pop(position) == ("two", expected)
        assert result == [("one", _model_code("urn:one"))]


def test_original_disagreement_is_flagged_without_offering_either_id():
    schema = ParserService().parse_aasx_to_ui_schema(_source(original="two"))
    row, = schema["elements"]
    assert row["sourceValueIdConflict"] is True
    assert row.get("valueIdPairs") is None
    assert row["valueId"] == "urn:one"
    valid = ParserService().parse_aasx_to_ui_schema(_source())
    assert not valid["elements"][0].get("sourceValueIdConflict")


@pytest.mark.parametrize("submitted", [{}, {"valueId": "urn:one"}])
@pytest.mark.parametrize("text", ["three", "Two", "two "])
def test_prevent_reuse_of_disputed_identifier_on_edited_text(submitted, text):
    blob = _source(original="two")
    data = _submitted(value=text, **submitted)
    assert ("Event.valueId", "disputed_value_id") in _errors(blob, data)
    with pytest.raises(ValueError, match="source disagrees"):
        _output(blob, data)


@pytest.mark.parametrize("identifier", [None, "", "urn:reviewed"])
def test_accept_explicit_decision_without_resolving_the_disagreement(identifier):
    blob = _source(original="two")
    data = _submitted(value="three", valueId=identifier)
    assert not _errors(blob, data)
    assert _output(blob, data) == ("three", _ref(identifier) if identifier else None)


@pytest.mark.parametrize("position", [0, 1])
def test_check_disputed_language_on_copies_after_template_values_are_cleared(position):
    blob = _source(original="two", repeated=True)
    original = {"sourceItem": 0, **_submitted(value="two")}
    changed = {"sourceItem": "new", **_submitted(value="three")}
    items = [original]
    items.insert(position, changed)
    data = {"elements": {"Records": {"items": items}}}
    assert _errors(blob, data) == [
        (f"Records[{position}].Event.valueId", "disputed_value_id")
    ]
    engine = HydratorService()
    with pytest.raises(ValueError, match="source disagrees"):
        engine.hydrate_to_stores(blob, data, output_kind="template")
    for choice, expected in [
        ({"value": "three", "valueId": None}, ("three", None)),
        ({"value": "two"}, ("two", _ref("urn:one"))),
    ]:
        changed["elements"]["Event"] = choice
        assert not _errors(blob, data)
        store, _ = engine.hydrate_to_stores(blob, data, output_kind="template")
        sm, = (obj for obj in store if isinstance(obj, model.Submodel))
        rows, = sm.submodel_element
        result = []
        for record in rows.value:
            event, = record.value
            result.append((event.value, event.value_id))
        assert result.pop(position) == expected
        assert result == [("two", _ref("urn:one"))]
    assert engine._disputed_codes is None
