# SPDX-License-Identifier: MPL-2.0
import copy

import pytest
from app.services.studio import writer_profiles as wp
from app.services.studio.writer_profiles import BASYX_JAVA, prepare_for_writer

Err = wp.StudioError
S = type("S", (str,), {})


def sml(*items, **extra):
    return {"modelType": "SubmodelElementList", "value": list(items), **extra}


def model():
    inner = sml({"modelType": "Property", "value": "1"})
    els = [sml(inner, sml()), sml(orderRelevant=False), sml(orderRelevant=True)]
    return {
        "submodels": [{"submodelElements": els}],
        "other": {"k": [1, 2.0, None, True]},
    }


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_nested_repeated_unordered_no_mutation_and_idempotent(fmt):
    obj = model()
    before = copy.deepcopy(obj)
    out, n = prepare_for_writer(obj, BASYX_JAVA, fmt)
    assert n == 3 and obj == before
    src, els = (
        obj["submodels"][0]["submodelElements"],
        out["submodels"][0]["submodelElements"],
    )
    assert list(els[0]) == ["modelType", "value", "orderRelevant"]
    assert els[0]["orderRelevant"] is True
    assert [e["orderRelevant"] for e in els[0]["value"]] == [True, True]
    assert els[0]["value"][0]["value"][0] == {"modelType": "Property", "value": "1"}
    assert els[1]["orderRelevant"] is False and els[2]["orderRelevant"] is True
    assert els[1] is src[1] and els[2] is src[2] and out["other"] is obj["other"]
    again, m = prepare_for_writer(out, BASYX_JAVA, fmt)
    assert again is out and m == 0


def test_no_profile_returns_input_untouched():
    obj = model()
    assert prepare_for_writer(obj, None, "json") == (obj, 0)
    assert prepare_for_writer(obj, None, "json")[0] is obj


@pytest.mark.parametrize("profile", ["", "basyx", 1, b"x", [BASYX_JAVA], S(BASYX_JAVA)])
def test_unknown_profile(profile):
    with pytest.raises(Err, match="Unknown writer profile"):
        prepare_for_writer(model(), profile, "aasx-json")


@pytest.mark.parametrize(
    "fmt", ["json", "xml", "aasx", "AASX-JSON", None, S("aasx-json")]
)
def test_unsupported_format(fmt):
    with pytest.raises(Err, match="does not support"):
        prepare_for_writer(model(), BASYX_JAVA, fmt)


@pytest.mark.parametrize("obj", [[], None, "x", [sml()]])
def test_non_dict_model(obj):
    with pytest.raises(Err, match="needs a model object"):
        prepare_for_writer(obj, BASYX_JAVA, "aasx-json")


FLAGGED = {**sml(), "orderRelevant": True}


@pytest.mark.parametrize(
    "orig, derived, msg",
    [
        ({"a": 1}, {"a": 2}, "changed a value"),
        ({"a": 1}, {"a": 1.0}, "value type"),
        ({"a": True}, {"a": 1}, "value type"),
        ({"a": [1]}, {"a": (1,)}, "value type"),
        ([1, 2], [1], "changed a list"),
        ({"a": 1, "b": 2}, {"b": 2, "a": 1}, "changed an object"),
        ({"a": 1}, {"a": 1, "orderRelevant": True}, "changed an object"),
        (sml(), {**sml(), "orderRelevant": False}, "changed an object"),
        (sml(), {**sml(), "orderRelevant": 1}, "changed an object"),
        (sml(), {"orderRelevant": True, **sml()}, "changed an object"),
        (sml(orderRelevant=False), sml(orderRelevant=True), "changed a value"),
        ([sml()], [FLAGGED, sml()], "changed a list"),
    ],
)
def test_delta_rejects(orig, derived, msg):
    with pytest.raises(Err, match=msg):
        wp._delta(orig, derived)


def test_delta_counts_only_valid_defaults():
    assert wp._delta(sml(sml()), {**sml(FLAGGED), "orderRelevant": True}) == 2
    assert wp._delta(model(), model()) == 0


def test_count_and_size_crosschecks(monkeypatch):
    monkeypatch.setattr(wp, "_GROWTH", wp._GROWTH + 1)
    with pytest.raises(Err, match="size did not match"):
        prepare_for_writer(model(), BASYX_JAVA, "aasx-json")
    monkeypatch.setattr(wp, "_explicit", lambda o: (o, 1))
    with pytest.raises(Err, match="count did not match"):
        prepare_for_writer(model(), BASYX_JAVA, "aasx-json")


def test_max_bytes_guard(monkeypatch):
    out, _ = prepare_for_writer(model(), BASYX_JAVA, "aasx-json")
    size = len(wp.compact(out))
    monkeypatch.setattr(wp, "MAX_MODEL", size)
    prepare_for_writer(model(), BASYX_JAVA, "aasx-json")
    monkeypatch.setattr(wp, "MAX_MODEL", size - 1)
    with pytest.raises(Err):
        prepare_for_writer(model(), BASYX_JAVA, "aasx-json")
