# SPDX-License-Identifier: MPL-2.0
"""Fail-closed tests for registry.py. Uses a synthetic in-memory DTR only; no live claim."""

import base64
import copy
import json
import pathlib
import sys
import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import registry as G  # noqa: E402
import repository as R  # noqa: E402
from transport import Transport  # noqa: E402

FIX = pathlib.Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"
PRODUCT = (FIX / "five-json.aasx").read_bytes()
ORDER = (FIX / "json.request.json").read_bytes()
rb = R.readback
REV1, REV2 = "a" * 64, "b" * 64


def _env():
    rec = rb.inspect_receipt(PRODUCT, "aasx", ORDER)
    return rb.read_product(PRODUCT, "aasx", rec["target"]).environment


ENV = _env()
W = G.descriptor(ENV, REV1)


class FakeDTR(Transport):
    """Synthetic DTR stub: Edc-Bpn decides visibility, as the isolated lab does."""

    def __init__(self):
        self.db, self.log, self.over = {}, [], {}

    def request(self, method, url, body=b"", headers=None):
        bpn = (headers or {}).get("Edc-Bpn")
        self.log.append((method, url, bpn))
        if method in self.over:
            return self.over[method]
        if method == "POST" and url.endswith("/shell-descriptors"):
            d = json.loads(body)
            self.db[d["id"]] = d
            return 201, {}, b""
        if url.endswith("/shellsByAssetLink"):
            q = json.loads(body)[0]
            ids = [
                i
                for i, d in self.db.items()
                if bpn in (G.OWNER, G.BUYER)
                and any(
                    x["name"] == q["name"] and x["value"] == q["value"]
                    for x in d["specificAssetIds"]
                )
            ]
            return 200, {}, json.dumps({"result": ids}).encode()
        seg = url.rsplit("/", 1)[-1]
        sid = base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)).decode()
        if method == "DELETE":
            return (204 if self.db.pop(sid, None) else 404), {}, b""
        d = self.db.get(sid)
        if d is None or bpn not in (G.OWNER, G.BUYER):
            return 404, {}, b""
        if bpn == G.BUYER:
            d = {k: v for k, v in d.items() if k not in ("idShort", "assetKind")}
            d["specificAssetIds"] = [
                x for x in d["specificAssetIds"] if x["name"] == G.REV
            ]
        return 200, {}, json.dumps(d).encode()


def bpns(t):
    return [b for *_, b in t.log]


def methods(t):
    return [m for m, *_ in t.log]


def registered():
    t = FakeDTR()
    G.register(t, W)
    t.log.clear()
    return t


def test_owner_register_and_readback():
    t = FakeDTR()
    assert G.register(t, W) == W
    assert methods(t) == ["GET", "POST", "GET"] and bpns(t) == [G.OWNER] * 3


def test_buyer_lookup_and_read():
    t = registered()
    got = G.discover(t, W)
    assert [x["name"] for x in got["specificAssetIds"]] == [G.REV]
    assert methods(t) == ["POST", "GET"] and bpns(t) == [G.BUYER] * 2


def test_denied_lookup_and_get():
    t = registered()
    assert G.verify_denied(t, W) is True
    assert methods(t) == ["POST", "GET"] and bpns(t) == [G.DENIED] * 2


def _sem(d):
    sd = next(s for s in d["submodelDescriptors"] if s.get("semanticId"))
    sd["semanticId"]["type"] = (
        "ExternalReference"
        if sd["semanticId"]["type"] == "ModelReference"
        else "ModelReference"
    )


def _stale(d):
    next(x for x in d["specificAssetIds"] if x["name"] == G.REV)["value"] = REV2


def _ep(d):
    d["submodelDescriptors"][0]["endpoints"][0]["protocolInformation"]["href"] = (
        "http://evil"
    )


@pytest.mark.parametrize(
    "mutate",
    [
        _stale,
        _ep,
        lambda d: d["submodelDescriptors"].pop(),
        _sem,
        lambda d: d["submodelDescriptors"].append(
            copy.deepcopy(d["submodelDescriptors"][0]) | {"id": "urn:x"}
        ),
    ],
    ids=["stale-rev", "wrong-endpoint", "missing-sm", "ref-type", "extra-sm"],
)
def test_conflict_never_replaced(mutate):
    t = FakeDTR()
    bad = copy.deepcopy(W)
    mutate(bad)
    t.db[W["id"]] = copy.deepcopy(bad)
    with pytest.raises(G.RegistryError, match="conflicting"):
        G.register(t, W)
    assert methods(t) == ["GET"] and bpns(t) == [G.OWNER] and t.db[W["id"]] == bad


def test_reserved_and_bad_revision():
    env = copy.deepcopy(ENV)
    env["assetAdministrationShells"][0]["assetInformation"].setdefault(
        "specificAssetIds", []
    ).append({"name": G.REV, "value": REV1})
    with pytest.raises(G.RegistryError, match="reserved"):
        G.descriptor(env, REV1)
    with pytest.raises(G.RegistryError):
        G.descriptor(ENV, "A" * 64)
    with pytest.raises(G.RegistryError):
        G.descriptor(ENV, "a" * 63)


def _pi(d):
    return d["submodelDescriptors"][0]["endpoints"][0]["protocolInformation"]


def _subj(d):
    x = next(x for x in d["specificAssetIds"] if x["name"] == G.REV)
    x["externalSubjectId"]["keys"][0]["value"] = G.DENIED


def _body(d):
    _pi(d)["subprotocolBody"] = f"assetId=studio-{REV2}"


def _iface(d):
    d["submodelDescriptors"][0]["endpoints"][0]["interface"] = "AAS-3.0"


@pytest.mark.parametrize(
    "mutate",
    [_body, _iface, _subj],
    ids=["wrong-body", "wrong-interface", "wrong-subject"],
)
def test_body_endpoint_subject_conflict(mutate):
    t = FakeDTR()
    bad = copy.deepcopy(W)
    mutate(bad)
    t.db[W["id"]] = copy.deepcopy(bad)
    with pytest.raises(G.RegistryError, match="conflicting"):
        G.register(t, W)
    assert methods(t) == ["GET"] and t.db[W["id"]] == bad


def test_bad_subject_wanted_rejected_before_io():
    t = FakeDTR()
    bad = copy.deepcopy(W)
    _subj(bad)
    with pytest.raises(G.RegistryError, match="binding"):
        G.register(t, bad)
    assert t.log == []


def _dupsd(d):
    d["submodelDescriptors"].append(copy.deepcopy(d["submodelDescriptors"][0]))


def _dupsa(d):
    d["specificAssetIds"].append(copy.deepcopy(d["specificAssetIds"][-1]))


def _badowner(d):
    x = next(x for x in d["specificAssetIds"] if x["name"] == G.REV)
    x["externalSubjectId"] = {"type": "ExternalReference", "keys": "BPN"}


@pytest.mark.parametrize(
    "mutate",
    [_dupsd, _ep, _dupsa, _badowner],
    ids=["dup-descriptor", "endpoint-mutation", "dup-asset", "bad-owner"],
)
def test_bad_wanted_rejected_before_io(mutate):
    t = FakeDTR()
    bad = copy.deepcopy(W)
    mutate(bad)
    with pytest.raises(G.RegistryError, match="binding"):
        G.register(t, bad)
    assert t.log == [] and t.db == {}


def test_bridge_duplicate_content_type(monkeypatch):
    import io
    import bridge

    class Resp:
        status = 200

        def getheaders(self):
            return [("Content-Type", "application/json"), ("content-type", "text/html")]

        def read(self, n):
            return b"{}"

    class Conn:
        def __init__(self, *a, **k):
            pass

        def request(self, *a, **k):
            pass

        def getresponse(self):
            return Resp()

        def close(self):
            pass

    req = json.dumps({"url": "http://dtr:8080/api/v3/x", "method": "GET"}).encode()
    stdin = type("S", (), {"buffer": io.BytesIO(req)})()
    out = io.StringIO()
    monkeypatch.setattr(bridge.sys, "stdin", stdin)
    monkeypatch.setattr(bridge.sys, "stdout", out)
    monkeypatch.setattr(bridge.http.client, "HTTPConnection", Conn)
    with pytest.raises(SystemExit) as e:
        bridge.main()
    assert e.value.code == 1
    assert json.loads(out.getvalue()) == {"status": 0, "headers": {}, "body": ""}


@pytest.mark.parametrize(
    "entry",
    [
        {
            "name": "x",
            "value": "y",
            "externalSubjectId": {
                "type": "ExternalReference",
                "keys": [{"type": "GlobalReference", "value": "PUBLIC_READABLE"}],
            },
        },
        {
            "name": "x",
            "value": "y",
            "externalSubjectId": {
                "type": "ExternalReference",
                "keys": [{"type": "GlobalReference", "value": G.DENIED}],
            },
        },
        "not-a-dict",
    ],
    ids=["public", "other-bpn", "malformed"],
)
def test_input_subject_or_malformed_rejected(entry):
    env = copy.deepcopy(ENV)
    env["assetAdministrationShells"][0]["assetInformation"].setdefault(
        "specificAssetIds", []
    ).append(entry)
    with pytest.raises(G.RegistryError, match="externalSubjectId"):
        G.descriptor(env, REV1)


def test_valid_rejects_shared_non_rev_bypass():
    t = FakeDTR()
    bad = copy.deepcopy(W)
    bad["specificAssetIds"].append(
        {
            "name": "x",
            "value": "y",
            "externalSubjectId": {
                "type": "ExternalReference",
                "keys": [{"type": "GlobalReference", "value": "PUBLIC_READABLE"}],
            },
        }
    )
    assert not G._valid(bad)
    with pytest.raises(G.RegistryError, match="binding"):
        G.register(t, bad)
    assert t.log == []


def test_owner_submodel_idshort_conflict():
    t = FakeDTR()
    bad = copy.deepcopy(W)
    bad["submodelDescriptors"][0]["idShort"] = "tampered"
    t.db[W["id"]] = copy.deepcopy(bad)
    with pytest.raises(G.RegistryError, match="conflicting"):
        G.register(t, W)
    assert t.db[W["id"]] == bad


class PagedDTR(FakeDTR):
    def request(self, method, url, body=b"", headers=None):
        if "shellsByAssetLink" in url:
            self.log.append((method, url, (headers or {}).get("Edc-Bpn")))
            if "cursor=" not in url:
                r = {"result": [], "paging_metadata": {"cursor": "c1"}}
            else:
                r = {"result": list(self.db)}
            return 200, {}, json.dumps(r).encode()
        return super().request(method, url, body, headers)


def test_lookup_follows_cursor():
    t = PagedDTR()
    G.register(t, W)
    t.log.clear()
    assert G.discover(t, W)["id"] == W["id"]
    assert methods(t) == ["POST", "POST", "GET"]
    assert "cursor=c1" in t.log[1][1]


def test_minimal_projection_env_unchanged():
    env = copy.deepcopy(ENV)
    d = G.descriptor(env, REV1)
    assert env == ENV
    keep = {"id", "idShort", "semanticId", "supplementalSemanticId", "endpoints"}
    assert all(set(s) <= keep for s in d["submodelDescriptors"])
    bad = copy.deepcopy(d)
    bad["submodelDescriptors"][0]["administration"] = {"version": "1"}
    assert not G._match(bad, d)


def _more(*names):
    env = copy.deepcopy(ENV)
    env["submodels"][0]["supplementalSemanticIds"] = [
        {"type": "ExternalReference", "keys": [{"type": "GlobalReference", "value": n}]}
        for n in names
    ]
    return G.descriptor(env, REV1)


class ShufflingDTR(FakeDTR):
    """The real registry keeps additional semantic ids as a set, in its own order."""

    def request(self, method, url, body=b"", headers=None):
        status, head, raw = super().request(method, url, body, headers)
        if method == "GET" and status == 200:
            d = json.loads(raw)
            for s in d["submodelDescriptors"]:
                if "supplementalSemanticId" in s:
                    s["supplementalSemanticId"].reverse()
            raw = json.dumps(d).encode()
        return status, head, raw


def test_additional_semantic_ids_may_come_back_in_another_order():
    t, wanted = ShufflingDTR(), _more("urn:x:1", "urn:x:2", "urn:x:3")
    G.register(t, wanted)
    G.discover(t, wanted)
    G.register(t, wanted)  # again: nothing to do
    assert methods(t).count("POST") == 2  # the entry and the buyer's lookup
    G.withdraw(t, wanted)
    assert t.db == {}


@pytest.mark.parametrize(
    "names",
    [
        ("urn:x:1",),
        ("urn:x:1", "urn:x:2", "urn:x:3"),
        ("urn:x:1",) * 2,
        ("urn:x:1", "urn:x:2", "urn:x:2"),
    ],
)
def test_other_additional_semantic_ids_are_another_entry(names):
    assert G._match(_more("urn:x:2", "urn:x:1"), _more("urn:x:1", "urn:x:2"))
    assert not G._match(_more(*names), _more("urn:x:1", "urn:x:2"))
    assert not G._match(_more("urn:x:1", "urn:x:2"), _more(*names))


def test_the_order_of_the_keys_in_one_reference_counts():
    keys = [{"type": "Submodel", "value": "a"}, {"type": "Property", "value": "b"}]
    ref = {"type": "ModelReference", "keys": keys}
    assert G._keys(ref) != G._keys(ref | {"keys": keys[::-1]})
