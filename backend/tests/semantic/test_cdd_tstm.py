# SPDX-License-Identifier: MPL-2.0
import copy
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.services.semantic import cdd_tstm
from app.services.semantic.private_service import (
    PrivateLookup,
    PrivateLookupError,
    lookup,
)
from app.services.semantic.releases import ReleaseStore

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "cdd" / "fiction.cdd.zip"
REL, ORG, P = "lab-1", "org-1", "0112/2///99999_7#"
C1, C2 = P + "ZZZ001#001", P + "ZZZ002#001"
P1, P2, U = P + "ZZZ011#001", P + "ZZZ012#001", P + "ZZZ099#001"
EXP = datetime(2099, 1, 1, tzinfo=timezone.utc)
LOSS = {
    "comment_rows": 2,
    "ignored_fields": 1,
    "inheritance_flattened": 1,
    "superclass_links": 1,
}


def _q(**kw):
    return PrivateLookup(**{"op": "resolve", "provider": "iec_cdd", **kw})


def _ids(res):
    return [r["canonicalId"] for r in res["results"]]


def _publish(store, sha):
    return store.publish(
        ORG,
        "iec_cdd",
        FIX,
        version=REL,
        licence_id="LIC-1",
        rights="internal-use",
        expires_at=EXP,
        expected_sha256=sha,
    )


@pytest.fixture
def raw():
    return FIX.read_bytes()


@pytest.fixture
def rel(tmp_path, raw):
    root = tmp_path / "s"
    root.mkdir(mode=0o700)
    store = ReleaseStore(root)
    sha = hashlib.sha256(raw).hexdigest()
    meta = _publish(store, sha)
    store.activate(ORG, "iec_cdd", meta.release_id)
    return store, meta, sha


def test_projection(raw):
    entries, loss = cdd_tstm.project(raw, REL)
    by = {e["canonicalId"]: e for e in entries}
    assert set(by) == {C1, C2, P1, P2}
    assert by[C1] == {
        "canonicalId": C1,
        "kind": "class",
        "preferredName": {"en": "FictionBase", "de": "FiktionBasis"},
        "definition": {"en": "Synthetic base class."},
        "propertyIds": [P1],
    }
    assert by[C2]["preferredName"] == {"en": "FictionSub", "de": "FiktionUnter"}
    assert by[C2]["propertyIds"] == [P2, P1]
    assert by[P1] == {
        "canonicalId": P1,
        "kind": "property",
        "preferredName": {"de": "FiktionLaenge", "en": "FictionLength"},
        "definition": {"en": "Synthetic length.", "de": "Synthetische Laenge."},
        "datatypeHint": "REAL_MEASURE_TYPE",
        "unitHint": "mm",
        "unitId": U,
    }
    assert by[P2]["datatypeHint"] == "STRING_TYPE"
    assert "unitHint" not in by[P2] and "unitId" not in by[P2]
    assert loss == LOSS
    with pytest.raises(ValueError):
        cdd_tstm.project(raw, "lab-2")


def test_lookup(rel):
    store, meta, sha = rel
    s = lookup(store, ORG, _q(op="suggest", identifier=C2))
    assert _ids(s) == [P2, P1] and s["total"] == 2
    assert s["classification"]["details"] == {"propertyIds": [P2, P1]}
    assert s["sourceFormat"] == "cdd_tstm" and s["projectionLoss"] == LOSS
    assert s["sourceSha256"] == sha == meta.source_sha256
    assert s["indexSha256"] == meta.index_sha256 and s["internalUseOnly"]
    assert s["status"] == "active" and s["releaseId"] == meta.release_id
    b = lookup(store, ORG, _q(op="suggest", identifier=C1))
    assert _ids(b) == [P1]
    assert b["classification"]["details"] == {"propertyIds": [P1]}
    p1 = lookup(store, ORG, _q(op="suggest", identifier=P1))
    assert p1["classSuggestions"] == [C1, C2] and p1["results"] == []
    p2 = lookup(store, ORG, _q(op="suggest", identifier=P2))
    assert p2["classSuggestions"] == [C2]
    for ident in (C1, C2, P1, P2):
        assert _ids(lookup(store, ORG, _q(identifier=ident))) == [ident]
    assert P1 in _ids(lookup(store, ORG, _q(op="search", query="FictionLength")))
    assert P2 in _ids(lookup(store, ORG, _q(op="search", query="FictionColour")))
    with pytest.raises(PrivateLookupError):
        lookup(store, ORG, _q(identifier=P + "ZZZ777#001"))
    with pytest.raises(PrivateLookupError):
        lookup(store, ORG, _q(provider="eclass", identifier=C1))
    with pytest.raises(ValueError):
        _q(provider="cdd_tstm", identifier=C1)


def test_tampered_hash(tmp_path):
    root = tmp_path / "s"
    root.mkdir(mode=0o700)
    store = ReleaseStore(root)
    with pytest.raises(ValueError):
        _publish(store, "0" * 64)
    with pytest.raises(ValueError):
        store.activate(ORG, "iec_cdd", "missing")


def _set(t, kind, code, col, val):
    rows = t[kind]
    head = next(r for r in rows if r and r[0] == "#PROPERTY_ID")[1:]
    i = list(head).index(col) + 1
    for n, r in enumerate(rows):
        if r and r[0] == "" and len(r) > 1 and str(r[1]) == P + code:
            r = list(r) + [""] * max(0, i + 1 - len(r))
            r[i] = val
            rows[n] = r


def _dup(t, kind, code, ver):
    for r in list(t[kind]):
        if r and r[0] == "" and len(r) > 1 and str(r[1]) == P + code:
            r = list(r)
            r[2] = ver
            t[kind].append(r)
            return


def _ambig(t):
    _dup(t, "property", "ZZZ011", "002")


def _cycle(t):
    _set(t, "class", "ZZZ001", "MDC_P010", P + "ZZZ002")


def _mistyped(t):
    _set(t, "class", "ZZZ002", "MDC_P010", P1)


def _unk_cls(t):
    _set(t, "class", "ZZZ002", "MDC_P010", P + "ZZZ777")


def _unk_prop(t):
    _set(t, "class", "ZZZ002", "MDC_P090", "{" + P + "ZZZ777}")


def _multi(t):
    _dup(t, "class", "ZZZ001", "002")


def _reset(t):
    t["class"].append(list(next(r for r in t["class"] if r and r[0] == "#PROPERTY_ID")))


def _stray(t):
    t["property"].append(["note", P + "ZZZ013", "001"])


def _pre_data(t):
    t["property"].insert(0, ["note", P + "ZZZ013", "001"])


def _pre_invis(t):
    t["class"].insert(0, ["\u200b"])


def _pre_ws(t):
    t["class"].insert(0, [" "])


@pytest.mark.parametrize(
    "mut",
    [_ambig, _cycle, _mistyped, _unk_cls, _unk_prop, _multi, _reset, _stray]
    + [_pre_data, _pre_invis, _pre_ws],
)
def test_mutations(monkeypatch, raw, mut):
    orig = cdd_tstm.read_tables

    def fake(b, r):
        t = copy.deepcopy(orig(b, r))
        t = {k: [list(x) for x in v] for k, v in t.items()}
        mut(t)
        return t

    monkeypatch.setattr(cdd_tstm, "read_tables", fake)
    with pytest.raises(ValueError):
        cdd_tstm.project(raw, REL)


def test_passthrough_mutation_ok(monkeypatch, raw):
    orig = cdd_tstm.read_tables
    monkeypatch.setattr(cdd_tstm, "read_tables", lambda b, r: copy.deepcopy(orig(b, r)))
    entries, _ = cdd_tstm.project(raw, REL)
    assert len(entries) == 4


def test_plain_pre_header_comment_ok(monkeypatch, raw):
    orig = cdd_tstm.read_tables

    def fake(b, r):
        t = {k: [list(x) for x in v] for k, v in orig(b, r).items()}
        t["class"].insert(0, ["note", ""])
        return t

    monkeypatch.setattr(cdd_tstm, "read_tables", fake)
    _, loss = cdd_tstm.project(raw, REL)
    assert loss["comment_rows"] == LOSS["comment_rows"] + 1
