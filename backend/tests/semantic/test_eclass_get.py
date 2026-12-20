# SPDX-License-Identifier: MPL-2.0
"""Offline ECLASS single-GET -> digest-bound private release -> authenticated lookup."""

import hashlib
import json
from datetime import datetime, timezone

import pytest

from app.services.semantic.eclass_get import project, validate_record
from app.services.semantic.private_service import (
    PrivateLookup,
    PrivateLookupError,
    lookup,
)
from app.services.semantic.releases import ReleaseStore

C, P1, P2 = "0173-1#01-ZZZ990#001", "0173-1#02-ZZZ991#001", "0173-1#02-ZZZ992#001"
U, VL, V = "0173-1#05-ZZZ993#001", "0173-1#09-ZZZ994#001", "0173-1#07-ZZZ995#001"
ORG = "org-c"


def _n(s):
    return {"en": s}


def _env(rel, cname="FictionClass"):
    b = lambda i, **k: {"irdi": i, "release": rel, **k}  # noqa: E731
    r = [
        (
            "applicationClasses",
            C,
            b(
                C,
                preferredName=_n(cname),
                definition=_n("Fiction only."),
                classType="application class (basic)",
                properties=[{"irdi": P1}, {"irdi": P2}],
            ),
        ),
        (
            "properties",
            P1,
            b(
                P1,
                preferredName=_n("FictionLength"),
                definition=_n("Fiction only."),
                propertyType="non-dependent",
                propertyDataType="Real (measure)",
                unit={"irdi": U},
            ),
        ),
        (
            "properties",
            P2,
            b(
                P2,
                preferredName=_n("FictionColour"),
                propertyType="non-dependent",
                propertyDataType="String",
                suggestedValueList=False,
                valueList={"irdi": VL},
            ),
        ),
        ("units", U, b(U, preferredName=_n("FictionUnit"))),
        (
            "valueLists",
            VL,
            b(
                VL,
                valueListDataType="String",
                valueSpecification="EXPLICIT",
                values=[{"irdi": V, "value": "FictionRed"}],
            ),
        ),
        (
            "values",
            V,
            b(
                V,
                preferredName=_n("FictionRed"),
                value="FictionRed",
                valueDataType="String",
            ),
        ),
    ]
    return {
        "format": "eclass-json-get/1",
        "release": rel,
        "responses": [{"endpoint": e, "irdi": i, "body": x} for e, i, x in r],
    }


LOSS = {
    "properties.propertyType.omitted": 2,
    "applicationClasses.classType.omitted": 1,
    "properties.suggestedValueList.omitted": 1,
    "values.value.notStoredOnEntry": 1,
    "values.value.omitted": 1,
}


def _pub(store, tmp_path, rel, **kw):
    raw = json.dumps(_env(rel, **kw)).encode()
    src = tmp_path / f"{rel}-{len(raw)}.eclass.json"
    src.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    meta = store.publish(
        ORG,
        "eclass",
        src,
        version=rel,
        licence_id="LIC-1",
        rights="internal-use",
        expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
        expected_sha256=sha,
    )
    return meta, sha


def _q(**kw):
    return PrivateLookup(**{"op": "resolve", "provider": "eclass", **kw})


@pytest.fixture
def rel(tmp_path):
    root = tmp_path / "s"
    root.mkdir(mode=0o700)
    store = ReleaseStore(root)
    meta, sha = _pub(store, tmp_path, "16.0")
    store.activate(ORG, "eclass", meta.release_id)
    return store, meta, sha


def test_record_to_normalized_equality():
    env = _env("16.0")
    for r in env["responses"]:
        assert validate_record(r["endpoint"], r["irdi"], r["body"], "16.0") is r["body"]
    entries, loss = project(env, "16.0")
    by = {e["canonicalId"]: e for e in entries}
    assert by[P1] == {
        "canonicalId": P1,
        "kind": "property",
        "preferredName": _n("FictionLength"),
        "definition": _n("Fiction only."),
        "datatypeHint": "Real (measure)",
        "unitId": U,
    }
    assert by[P2]["allowedValues"] == [{"value": "FictionRed", "id": V}]
    assert by[C]["propertyIds"] == [P1, P2] and VL not in by and loss == LOSS
    with pytest.raises(ValueError):
        project(env, "15.0")


def test_lookup_paths(rel):
    store, meta, sha = rel
    cls = lookup(store, ORG, _q(op="suggest", identifier=C))
    assert [r["canonicalId"] for r in cls["results"]] == [P1, P2]
    assert cls["classification"]["details"] == {"propertyIds": [P1, P2]}
    assert cls["sourceFormat"] == "eclass_get" and cls["projectionLoss"] == LOSS
    assert cls["sourceSha256"] == sha == meta.source_sha256
    assert cls["indexSha256"] == meta.index_sha256 and cls["internalUseOnly"]
    d = cls["semantic_details"]
    assert d[P1] == {"unitId": U}
    assert d[P2] == {"allowedValues": [{"value": "FictionRed", "id": V}]}
    for ident in (C, P1, P2, U, V):
        out = lookup(store, ORG, _q(identifier=ident))
        assert [r["canonicalId"] for r in out["results"]] == [ident]
    assert (
        lookup(store, ORG, _q(identifier=P1))["results"][0]["datatypeHint"]
        == "Real (measure)"
    )
    assert lookup(store, ORG, _q(identifier=V))["results"][0]["kind"] == "value"
    s = lookup(store, ORG, _q(op="search", query="FictionLength"))
    assert P1 in [r["canonicalId"] for r in s["results"]]
    rev = lookup(store, ORG, _q(op="suggest", identifier=P2))
    assert rev["classSuggestions"] == [C]
    with pytest.raises(PrivateLookupError):
        lookup(store, ORG, _q(identifier=VL))


def test_version_refusal_and_iec_rejection(rel, tmp_path):
    store, meta, _ = rel
    raw = json.dumps(_env("16.0")).encode()
    src = tmp_path / "x.eclass.json"
    src.write_bytes(raw)
    kw = dict(
        licence_id="LIC-1",
        rights="internal-use",
        expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError):
        store.publish(
            ORG,
            "eclass",
            src,
            version="15.0",
            expected_sha256=hashlib.sha256(raw).hexdigest(),
            **kw,
        )
    with pytest.raises(ValueError):
        store.publish(
            ORG, "eclass", src, version="16.0", expected_sha256="0" * 64, **kw
        )
    assert store.active(ORG, "eclass")[0].release_id == meta.release_id
    for ident in ("0112//2///61987#ABA827#001", "0112//2///61360_4#AAA001#001"):
        with pytest.raises(PrivateLookupError):
            lookup(store, ORG, _q(identifier=ident))


def _mut(fn, rel="16.0"):
    env = _env(rel)
    by = {r["irdi"]: r for r in env["responses"]}
    fn(env, by)
    return env


def test_mixed_ids_types_and_duplicates():
    iec = "0112//2///61987#ABA827#001"
    bad = [
        lambda e, b: b[P1]["body"].update(irdi=iec) or b[P1].update(irdi=iec),
        lambda e, b: b[C].update(endpoint="classes"),
        lambda e, b: b[U].update(endpoint="properties"),
        lambda e, b: b[C]["body"].update(properties=[{"irdi": P1}, {"irdi": P1}]),
        lambda e, b: e["responses"].append(dict(b[V])),
        lambda e, b: b[C]["body"].update(properties=[{"irdi": iec}]),
        lambda e, b: e.update(format="eclass-json-get/2"),
    ]
    for f in bad:
        with pytest.raises(ValueError):
            project(_mut(f), "16.0")


def test_non_binding_lists():
    cases = [
        lambda e, b: b[P2]["body"].pop("suggestedValueList"),
        lambda e, b: b[P2]["body"].update(suggestedValueList=True),
        lambda e, b: b[VL]["body"].pop("valueSpecification"),
    ]
    for f in cases:
        entries, loss = project(_mut(f), "16.0")
        by = {x["canonicalId"]: x for x in entries}
        assert "allowedValues" not in by[P2]
        assert by[P2]["canonicalId"] == P2
    entries, _ = project(
        _mut(lambda e, b: b[P1]["body"].update(unit={"irdi": U, "isDeprecated": True})),
        "16.0",
    )
    by = {x["canonicalId"]: x for x in entries}
    assert "unitId" not in by[P1] and "allowedValues" not in by[P1]


def test_strict_language_and_properties():
    bad = [
        lambda e, b: b[P1]["body"].update(preferredName={"english": "X"}),
        lambda e, b: b[P1]["body"].update(preferredName={"en": 3}),
        lambda e, b: b[P1]["body"].update(preferredName=["en", "X"]),
        lambda e, b: b[P1]["body"].update(unexpectedField=1),
        lambda e, b: b[C]["body"].update(release="15.0"),
        lambda e, b: b[C]["body"].update(properties=[{"irdi": P1, "x": 1}]),
    ]
    for f in bad:
        env = _mut(f)
        with pytest.raises(ValueError):
            project(env, "16.0")


def test_atomic_update_rollback_and_entitlements(rel, tmp_path):
    store, meta, sha = rel
    name = lambda: lookup(store, ORG, _q(identifier=C))["results"][0][  # noqa: E731
        "preferredName"
    ]
    assert name() == "FictionClass"
    with pytest.raises((ValueError, FileNotFoundError)):
        store.activate(ORG, "eclass", "does-not-exist")
    assert name() == "FictionClass"
    m2, sha2 = _pub(store, tmp_path, "16.0", cname="FictionClassTwo")
    assert m2.release_id != meta.release_id and sha2 != sha
    assert name() == "FictionClass"  # publish alone does not switch
    store.activate(ORG, "eclass", m2.release_id)
    out = lookup(store, ORG, _q(identifier=C))
    assert out["results"][0]["preferredName"] == "FictionClassTwo"
    assert out["sourceSha256"] == sha2
    store.activate(ORG, "eclass", m2.release_id)  # no-op keeps history
    assert store.rollback(ORG, "eclass").release_id == meta.release_id
    assert lookup(store, ORG, _q(identifier=C))["sourceSha256"] == sha
    assert name() == "FictionClass"
    assert store.rollback(ORG, "eclass").release_id == m2.release_id
    assert name() == "FictionClassTwo"
    assert store.health(ORG, "eclass") == "ready"
    for org in ("org-d", "other"):
        with pytest.raises(PrivateLookupError):
            lookup(store, org, _q(identifier=C))
        assert store.health(org, "eclass") == "missing"
    with pytest.raises(PrivateLookupError):
        lookup(store, ORG, _q(identifier=C, provider="iec_cdd"))


def _proj(f):
    entries, loss = project(_mut(f), "16.0")
    return {x["canonicalId"]: x for x in entries}, loss


def test_conflicting_unit_datatype_and_source_keys():
    bad = [
        lambda e, b: b[P2]["body"].update(unit={"irdi": U}),
        lambda e, b: b[V]["body"].update(unit={"irdi": U}),
        lambda e, b: b[P1]["body"].update(propertyDataType="Float"),
        lambda e, b: b[V]["body"].update(valueDataType="Boolean"),
        lambda e, b: b[C]["body"].update(
            classifiedAs=[{"irdi": C, "codedName": "12AB"}]
        ),
        lambda e, b: b[P1]["body"].update(unit={"irdi": U, "isDeprecated": "yes"}),
        lambda e, b: b[P1]["body"].update(unit={"irdi": U, "href": 1}),
        lambda e, b: b[V]["body"].update(release="15.0"),
        lambda e, b: e.update(release="15.0"),
    ]
    for f in bad:
        with pytest.raises(ValueError):
            project(_mut(f), "16.0")
    by, loss = _proj(
        lambda e, b: b[P2]["body"].update(propertyDataType="Real (measure)")
    )
    assert "allowedValues" not in by[P2]
    assert loss["properties.allowedValues.datatypeOrUnitMismatch"] == 1
    by, loss = _proj(lambda e, b: b[V]["body"].update(valueDataType="Date"))
    assert "allowedValues" not in by[P2]


def test_malformed_class_references_and_restrictions():
    bad = [
        lambda e, b: b[C]["body"].update(properties=[{"irdi": U}]),
        lambda e, b: b[C]["body"].update(properties={"irdi": P1}),
        lambda e, b: b[C]["body"].update(properties=[{"href": "x"}]),
        lambda e, b: b[C]["body"].update(classType="class"),
        lambda e, b: b[C]["body"].update(
            propertyValueConstraints=[{"property": P2, "values": [V]}]
        ),
        lambda e, b: b[P2]["body"].update(isLevelType=True),
        lambda e, b: b[P1]["body"].update(
            rangeConstraint={"minValue": 5, "maxValue": 1}
        ),
        lambda e, b: b[P1]["body"].update(rangeConstraint={"minValue": True}),
        lambda e, b: b[P1]["body"].update(rangeConstraint={"step": 1}),
    ]
    for f in bad:
        with pytest.raises(ValueError):
            project(_mut(f), "16.0")
    by, loss = _proj(
        lambda e, b: b[C]["body"].update(
            properties=[{"irdi": P1}, {"irdi": P2, "isDeprecated": True}]
        )
    )
    assert by[C]["propertyIds"] == [P1]
    assert loss["applicationClasses.properties.deprecated"] == 1


def test_language_casing_and_preserved_names():
    for m in ({"en": "A", "EN": "B"}, {"en": " "}, {"e": "A"}):
        with pytest.raises(ValueError):
            project(
                _mut(lambda e, b, m=m: b[P1]["body"].update(preferredName=m)), "16.0"
            )
    names = {"en": "FictionLength", "de": "FiktionLaenge"}
    by, _ = _proj(lambda e, b: b[P1]["body"].update(preferredName=dict(names)))
    assert by[P1]["preferredName"] == names


def test_coded_explicit_missing_and_retired_lists():
    by, _ = _proj(lambda e, b: b[VL]["body"].update(valueSpecification="CODED"))
    assert by[P2]["allowedValues"] == [{"value": "FictionRed", "id": V}]
    by, _ = _proj(lambda e, b: e["responses"].remove(b[V]))
    assert by[P2]["allowedValues"] == [{"value": "FictionRed", "id": V}]
    with pytest.raises(ValueError):
        project(
            _mut(lambda e, b: b[VL]["body"]["values"][0].update(value="Blue")), "16.0"
        )
    missing = "0173-1#09-ZZZ999#001"
    by, loss = _proj(lambda e, b: b[P2]["body"].update(valueList={"irdi": missing}))
    assert "allowedValues" not in by[P2]
    assert loss["properties.allowedValues.missingTarget"] == 1
    assert loss["valueLists.unreferenced"] == 1
    by, loss = _proj(lambda e, b: b[P2]["body"]["valueList"].update(isDeprecated=True))
    assert "allowedValues" not in by[P2]
    assert loss["properties.valueList.deprecated"] == 1
    by, loss = _proj(lambda e, b: b[VL]["body"]["values"][0].update(isDeprecated=True))
    assert loss["valueLists.values.deprecated"] == 1
    assert loss["properties.allowedValues.empty"] == 1


def test_resolution_counts():
    by, loss = _proj(lambda e, b: b[P1]["body"].update(unit={"irdi": V}))
    assert by[P1]["unitId"] == V and loss["properties.unit.missingTarget"] == 1
    _, loss = _proj(
        lambda e, b: b[P1]["body"].update(unit={"irdi": U, "isDeprecated": True})
    )
    assert loss["properties.unit.deprecated"] == 1
    _, loss = project(_env("16.0"), "16.0")
    assert loss == LOSS and "valueLists.unreferenced" not in loss


def test_iec_publish_of_eclass_json_rejected(rel, tmp_path):
    store, meta, _ = rel
    raw = json.dumps(_env("16.0")).encode()
    src = tmp_path / "iec.eclass.json"
    src.write_bytes(raw)
    with pytest.raises(ValueError):
        store.publish(
            ORG,
            "iec_cdd",
            src,
            version="16.0",
            licence_id="LIC-1",
            rights="internal-use",
            expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            expected_sha256=hashlib.sha256(raw).hexdigest(),
        )
    assert store.active(ORG, "eclass")[0].release_id == meta.release_id
