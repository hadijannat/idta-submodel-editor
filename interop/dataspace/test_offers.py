# SPDX-License-Identifier: MPL-2.0
"""Fail-closed tests for offers.py spec readback and catalog validation. Synthetic captured trace only; no credentials."""

import base64
import json
import copy
import pathlib
import sys
import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import offers as O  # noqa: E402
from transport import strict_loads  # noqa: E402

REV = "d1bacde9189035758aa2b1138855f27d2aad7c68f2b405965ff6a8531044f0a7"
PRD = "2ff987490f5787052135debddcaaeaf34c30e048fd4e6bfe882e9891039da0f4"
UID = "0fb44139-f6ac-4d0d-aa75-b715f89b4153"
CAT_CTX = [
    "https://w3id.org/dspace/2025/1/context.jsonld",
    "https://w3id.org/edc/dspace/v0.0.1",
]
RES_CTX = CAT_CTX + [
    {
        "@vocab": "https://w3id.org/edc/v0.0.1/ns/",
        "edc": "https://w3id.org/edc/v0.0.1/ns/",
        "odrl": "http://www.w3.org/ns/odrl/2/",
    }
]


def b64(s):
    return base64.b64encode(s.encode()).decode()


def offer_id(c=f"offer-{REV}", a=f"studio-{REV}", u=UID):
    return ":".join(map(b64, (c, a, u)))


def spec():
    return O.specifications(REV, PRD)


def readback(kind):
    w = copy.deepcopy(spec()[kind])
    w["@context"] = copy.deepcopy(RES_CTX)
    if kind == "assets":
        w["properties"]["id"] = w["@id"]
        w["dataAddress"]["@type"] = "edc:DataAddress"
    elif kind == "policydefinitions":
        w["createdAt"] = 1797802385328
        p = w["policy"]
        p.update(
            {
                "@id": "4527c7a7-c37d-450e-b5af-9e1eaa3bcab3",
                "odrl:permission": p["odrl:permission"][0],
                "odrl:prohibition": [],
                "odrl:obligation": [],
            }
        )
    else:
        w["assetsSelector"] = w["assetsSelector"][0]
    return w


def denied():
    return {
        "@id": "d5f4fca2-1df7-4559-ba45-3193203add25",
        "@type": "Catalog",
        "service": [
            {
                "@id": "14a3fed1-e2d3-4ffe-8c43-3ca102b96059",
                "@type": "DataService",
                "endpointDescription": "dspace:connector",
                "endpointURL": O.DSP,
            }
        ],
        "participantId": "supplier",
        "@context": copy.deepcopy(CAT_CTX),
    }


PULL_ID = "51066801-de3e-4a79-a4d1-8f5470b44fec"
PUSH_ID = "6f4040d7-64e2-466b-a52b-108cfcc4ffa6"


def dist(f, u=PULL_ID):
    return {
        "@type": "Distribution",
        "format": f,
        "accessService": {
            "@id": u,
            "@type": "DataService",
            "endpointDescription": "dspace:connector",
            "endpointURL": O.DSP,
        },
    }


def catalog():
    c = denied()
    c["dataset"] = [
        {
            "@id": f"studio-{REV}",
            "@type": "Dataset",
            "id": f"studio-{REV}",
            "hasPolicy": [
                {
                    "@id": offer_id(),
                    "@type": "Offer",
                    "permission": [
                        {
                            "action": "use",
                            "constraint": [
                                {
                                    "leftOperand": "urn:studio:recipient",
                                    "operator": "eq",
                                    "rightOperand": "buyer",
                                }
                            ],
                        }
                    ],
                }
            ],
            "distribution": [dist("HttpData-PULL")],
            "edc:sha256": PRD,
            "edc:revision": REV,
            "edc:name": f"studio-{REV}",
        }
    ]
    return c


def test_trace_endpoint_matches_dsp():
    assert O.DSP == "http://supplier:8184/protocol/2025-1"


@pytest.mark.parametrize("kind", O._KINDS)
def test_readback_accepts_captured(kind):
    assert O.match(kind, spec()[kind], readback(kind)) is True


def test_catalog_accepts_captured():
    got = O.catalog_offer(catalog(), REV, PRD)
    assert got["offerId"] == offer_id() and got["assetId"] == f"studio-{REV}"


def test_catalog_rejects_extra_push():
    c = catalog()
    _ds(c)["distribution"].append(dist("HttpData-PUSH", PUSH_ID))
    with pytest.raises(O.OfferError):
        O.catalog_offer(c, REV, PRD)


def test_denied_catalog_has_no_offer():
    assert O.catalog_offer(denied(), REV, PRD) is None


def _pd(d):
    return d["policy"]["odrl:permission"]["odrl:constraint"]


READ_BAD = {
    "asset_absent_context": ("assets", lambda d: d.pop("@context")),
    "asset_extra_nested_context": (
        "assets",
        lambda d: d["dataAddress"].__setitem__("@context", copy.deepcopy(RES_CTX)),
    ),
    "asset_wrong_baseurl": (
        "assets",
        lambda d: d["dataAddress"].__setitem__("baseUrl", "http://evil/"),
    ),
    "asset_extra_property": ("assets", lambda d: d["properties"].__setitem__("x", 1)),
    "policy_wrong_left_operand": (
        "policydefinitions",
        lambda d: _pd(d).__setitem__("odrl:leftOperand", {"@id": "urn:x"}),
    ),
    "policy_wrong_right_operand": (
        "policydefinitions",
        lambda d: _pd(d).__setitem__("odrl:rightOperand", "denied"),
    ),
    "policy_target": (
        "policydefinitions",
        lambda d: d["policy"].__setitem__("odrl:target", f"studio-{REV}"),
    ),
    "policy_prohibition": (
        "policydefinitions",
        lambda d: d["policy"].__setitem__("odrl:prohibition", [{}]),
    ),
    "policy_createdat_bool": (
        "policydefinitions",
        lambda d: d.__setitem__("createdAt", True),
    ),
    "policy_nested_context": (
        "policydefinitions",
        lambda d: d["policy"].__setitem__("@context", {}),
    ),
    "cdef_wrong_selector": (
        "contractdefinitions",
        lambda d: d["assetsSelector"].__setitem__("operandRight", "studio-x"),
    ),
    "cdef_two_selectors": (
        "contractdefinitions",
        lambda d: d.__setitem__("assetsSelector", [d["assetsSelector"]] * 2),
    ),
    "cdef_empty_selector": (
        "contractdefinitions",
        lambda d: d.__setitem__("assetsSelector", []),
    ),
    "cdef_wrong_policy": (
        "contractdefinitions",
        lambda d: d.__setitem__("accessPolicyId", "open"),
    ),
}


@pytest.mark.parametrize("name", sorted(READ_BAD))
def test_readback_rejects(name):
    kind, mut = READ_BAD[name]
    d = readback(kind)
    mut(d)
    with pytest.raises(O.OfferError):
        O.match(kind, spec()[kind], d)


def _ds(c):
    return c["dataset"][0]


def _con(c):
    return _ds(c)["hasPolicy"][0]["permission"][0]["constraint"][0]


def _oid(c, v):
    _ds(c)["hasPolicy"][0]["@id"] = v


CAT_BAD = {
    "absent_context": lambda c: c.pop("@context"),
    "resource_context_on_catalog": lambda c: c.__setitem__(
        "@context", copy.deepcopy(RES_CTX)
    ),
    "extra_nested_context": lambda c: _ds(c).__setitem__(
        "@context", copy.deepcopy(CAT_CTX)
    ),
    "wrong_left_operand": lambda c: _con(c).__setitem__("leftOperand", "urn:x"),
    "policy_target": lambda c: _ds(c)["hasPolicy"][0].__setitem__(
        "target", f"studio-{REV}"
    ),
    "two_policies": lambda c: _ds(c).__setitem__("hasPolicy", _ds(c)["hasPolicy"] * 2),
    "two_datasets": lambda c: c.__setitem__("dataset", c["dataset"] * 2),
    "wrong_sha": lambda c: _ds(c).__setitem__("edc:sha256", "0" * 64),
    "distribution_not_list": lambda c: _ds(c).__setitem__("distribution", {}),
    "distribution_wrong_format": lambda c: _ds(c).__setitem__(
        "distribution",
        [{"@type": "Distribution", "format": "HttpData-PUSH", "accessService": {}}],
    ),
    "distribution_extra_key": lambda c: _ds(c).__setitem__(
        "distribution",
        [
            {
                "@type": "Distribution",
                "format": "HttpData-PULL",
                "accessService": "s",
                "x": 1,
            }
        ],
    ),
    "distribution_empty": lambda c: _ds(c).__setitem__("distribution", []),
    "distribution_push_only": lambda c: _ds(c).__setitem__(
        "distribution", [dist("HttpData-PUSH", PUSH_ID)]
    ),
    "distribution_dup_pull": lambda c: _ds(c).__setitem__(
        "distribution", [dist("HttpData-PULL"), dist("HttpData-PULL", PUSH_ID)]
    ),
    "distribution_wrong_url": lambda c: _ds(c)["distribution"][0][
        "accessService"
    ].__setitem__("endpointURL", "http://evil/"),
    "distribution_bad_uuid": lambda c: _ds(c)["distribution"][0][
        "accessService"
    ].__setitem__("@id", "x"),
    "distribution_service_str": lambda c: _ds(c)["distribution"][0].__setitem__(
        "accessService", "s"
    ),
    "oid_noncanonical_b64": lambda c: _oid(c, offer_id().replace("=", "")),
    "oid_wrong_definition": lambda c: _oid(c, offer_id(c="offer-x")),
    "oid_upper_uuid": lambda c: _oid(c, offer_id(u=UID.upper())),
    "oid_two_parts": lambda c: _oid(c, offer_id().rsplit(":", 1)[0]),
    "wrong_participant": lambda c: c.__setitem__("participantId", "buyer"),
    "wrong_endpoint": lambda c: c["service"][0].__setitem__(
        "endpointURL", "http://evil/"
    ),
}


@pytest.mark.parametrize("name", sorted(CAT_BAD))
def test_catalog_rejects(name):
    c = catalog()
    CAT_BAD[name](c)
    with pytest.raises(O.OfferError):
        O.catalog_offer(c, REV, PRD)


@pytest.mark.parametrize(
    "raw",
    [
        '{"a":1,"a":2}',
        '{"x":[{"b":1,"b":1}]}',
        "NaN",
        "[Infinity]",
        '{"a":{"b":-Infinity}}',
        "1e999",
        '[[{"v":-1e400}]]',
    ],
)
def test_strict_rejects(raw):
    with pytest.raises(ValueError):
        strict_loads(raw)


def test_strict_accepts():
    assert strict_loads(b'{"a":[1.5,{"b":2}]}') == {"a": [1.5, {"b": 2}]}


CD = "contractdefinitions"


class Fake:
    def __init__(s, store=None, leak=None, lose=None, cut=False):
        s.store, s.leak, s.lose, s.cut = store or {}, leak, lose, cut
        s.reads, s.calls = [], []

    def _key(s, role):
        return "k"

    def request(s, m, url, body, h):
        assert m == "GET" and url.startswith("http://supplier:8188/management/v3/")
        kind, i = url.split("/v3/")[1].split("/")
        s.reads.append((kind, i))
        if s.cut and s.calls:
            raise OSError("management down")
        d = s.store.get(kind)
        if d and d["@id"] == i:
            return 200, {}, json.dumps(d).encode()
        return 404, {}, b""

    def management(s, role, m, path, body=None, expected=()):
        s.calls.append((role, m, path))
        if path == "/v3/catalog/request":
            live = CD in s.store
            vis = s.leak == "always" or (live and (role == "buyer" or s.leak))
            return catalog() if vis else denied()
        k = path.split("/")[2]
        if m == "DELETE":
            s.store.pop(k, None)
            return None
        assert m == "POST" and body == spec()[k]
        s.store[k] = readback(k)
        if k == s.lose:
            raise OSError("lost ack")
        return {}

    def posts(s):
        return [c for c in s.calls if c[1] == "POST" and "catalog" not in c[2]]

    def deletes(s):
        return [c for c in s.calls if c[1] == "DELETE"]


def test_denied_visible_after_post_retires():
    t = Fake(leak=True)
    with pytest.raises(O.OfferError, match="denied sees offer"):
        O.offer(t, REV, PRD)
    assert [p[2] for p in t.posts()] == [f"/v3/{k}" for k in O._KINDS]
    assert t.deletes() == [("supplier", "DELETE", f"/v3/{CD}/offer-{REV}")]
    assert CD not in t.store and t.reads[-2:] == [(CD, f"offer-{REV}")] * 2


def test_conflicting_selector_untouched():
    st = {k: readback(k) for k in O._KINDS}
    st[CD]["assetsSelector"]["operandRight"] = "studio-x"
    t = Fake(store=copy.deepcopy(st))
    with pytest.raises(O.OfferError, match="selector"):
        O.offer(t, REV, PRD)
    assert t.calls == [] and t.store == st


def test_lost_ack_definition_verified_absent():
    t = Fake(lose=CD)
    with pytest.raises(OSError, match="lost ack"):
        O.offer(t, REV, PRD)
    assert len(t.deletes()) == 1 and CD not in t.store
    assert t.reads[-2:] == [(CD, f"offer-{REV}")] * 2


def test_partial_policy_without_asset_refuses():
    t = Fake(store={"policydefinitions": readback("policydefinitions")})
    with pytest.raises(O.OfferError, match="inconsistent"):
        O.offer(t, REV, PRD)
    assert t.calls == []


def test_foreign_asset_url_refused_preflight():
    a = readback("assets")
    a["dataAddress"]["baseUrl"] = "http://evil/"
    t = Fake(store={"assets": a})
    with pytest.raises(O.OfferError, match="dataAddress"):
        O.offer(t, REV, PRD)
    assert t.calls == [] and t.store["assets"] is a


def test_cleanup_transport_failure_surfaced():
    t = Fake(leak="always", cut=True)
    with pytest.raises(O.OfferError, match="manual withdrawal") as e:
        O.offer(t, REV, PRD)
    assert isinstance(e.value.__cause__, OSError)
    assert t.posts() == [] and t.deletes() == []


# --- beside other offers --------------------------------------------------------


def neighbour(n=0, **change):
    asset = f"studio-{n:064x}"
    named = {"@id": asset, "id": asset, "edc:revision": f"{n:064x}"}
    return _ds(catalog()) | named | change


def test_the_offer_is_found_among_others():
    c = catalog()
    c["dataset"] = [neighbour(1), _ds(c), neighbour(2, distribution=None)]
    assert O.catalog_offer(c, REV, PRD) == O.catalog_offer(catalog(), REV, PRD)
    c["dataset"] = [neighbour(1), neighbour(2)]
    assert O.catalog_offer(c, REV, PRD) is None


@pytest.mark.parametrize(
    "others",
    [
        [neighbour(n) for n in range(O._PAGE)],  # there may be more
        [{"@type": "Dataset"}],
        [neighbour(1, **{"@id": 7})],
        ["studio"],
        # entries that contradict themselves
        [neighbour(1, id=f"studio-{REV}")],
        [neighbour(1, **{"edc:revision": REV})],
        [neighbour(1, **{"@id": f"studio-{REV}"})],
        [_ds(catalog()) | {"@id": neighbour(1)["@id"]}],
    ],
)
def test_an_unreadable_or_full_catalog_proves_nothing(others):
    c = catalog()
    c["dataset"] = others
    with pytest.raises(O.OfferError):
        O.catalog_offer(c, REV, PRD)


def test_the_other_participant_may_see_no_offer_at_all():
    class Leaky(Fake):
        def management(s, role, m, path, body=None, expected=()):
            if path == "/v3/catalog/request":
                assert body["querySpec"]["limit"] == O._PAGE
                return dict(catalog(), dataset=[neighbour(1)])
            return super().management(role, m, path, body, expected)

    with pytest.raises(O.OfferError, match="denied sees offer"):
        O._catalog(Leaky(), "denied", REV, PRD)
    assert O._catalog(Leaky(), "buyer", REV, PRD) is None


# --- the end of access -------------------------------------------------------

UNTIL = "2027-01-31T12:00:00Z"
ENDS = {"leftOperand": "odrl:dateTime", "operator": "lteq", "rightOperand": UNTIL}


def limited():
    """The catalogue as the supplier's connector wrote it in the lab."""
    c = catalog()
    _ds(c)["hasPolicy"][0]["permission"][0]["constraint"].append(dict(ENDS))
    return c


def test_an_offer_with_an_end_is_the_one_that_was_approved():
    got = O.catalog_offer(limited(), REV, PRD, UNTIL)
    assert got["policy"]["permission"] == O.offered(UNTIL)
    for cat, until in (
        (limited(), None),
        (catalog(), UNTIL),
        (limited(), "2027-01-31T12:00:01Z"),
    ):
        with pytest.raises(O.OfferError, match="offer permission"):
            O.catalog_offer(cat, REV, PRD, until)


@pytest.mark.parametrize(
    "change", [{"operator": "gteq"}, {"leftOperand": "dateTime"}, {"rightOperand": ""}]
)
def test_an_end_in_other_words_is_refused(change):
    c = limited()
    _ds(c)["hasPolicy"][0]["permission"][0]["constraint"][1].update(change)
    with pytest.raises(O.OfferError):
        O.catalog_offer(c, REV, PRD, UNTIL)


def test_the_address_of_the_file_ends_with_the_offer():
    base = spec()["assets"]["dataAddress"]["baseUrl"]
    got = O.specifications(REV, PRD, UNTIL)["assets"]["dataAddress"]["baseUrl"]
    assert got == f"{base}/1801396800"


@pytest.mark.parametrize(
    "until",
    [
        "",
        "2027-01-31",
        "2027-01-31T12:00:00",
        "2027-01-31T12:00:00+01:00",
        "2027-01-31T12:00:00.000Z",
        "2027-02-30T12:00:00Z",
        "2027-01-31T12:00:00Z\n",
        "٢٠٢٧-01-31T12:00:00Z",
        1801396800,
    ],
)
def test_an_end_has_one_spelling(until):
    for refuse in (O.ends, O.offered, lambda u: O.specifications(REV, PRD, u)):
        with pytest.raises(O.OfferError, match="end of access"):
            refuse(until)
