# SPDX-License-Identifier: MPL-2.0
"""The registry entry of a part type, against a registry kept in memory."""

import copy
import json

import pytest

import part_type_twin as T
import qualify_part_type as Q
import registry as G

ASSET = "studio-" + "a" * 64


class Registry:
    """Answers like the registry of the lab: it adds fields and sorts in its own way."""

    def __init__(self):
        self.held, self.change = {}, lambda d: None

    def request(self, method, url, body=b"", headers=None):
        who, path = headers["Edc-Bpn"], url.removeprefix(G.BASE)
        if path == "/shell-descriptors":
            entry = json.loads(body)
            self.change(entry)
            self.held[G._b64(entry["id"])] = entry
            return 201, {}, body
        if path == "/lookup/shellsByAssetLink":
            asked = {(x["name"], x["value"]) for x in json.loads(body)}
            hits = [
                e["id"]
                for e in self.held.values()
                if asked <= {(x["name"], x["value"]) for x in self.seen(e, who)}
            ]
            out = {"paging_metadata": {}, "result": hits}
            return 200, {}, json.dumps(out).encode()
        key = path.rsplit("/", 1)[1]
        entry = self.held.get(key)
        if entry is None or not self.seen(entry, who):
            return 404, {}, b""
        if method == "DELETE":
            del self.held[key]
            return 204, {}, b""
        out = copy.deepcopy(entry) | {"description": [], "displayName": []}
        out["createdAt"] = "2026-12-22T11:26:09.725083Z"
        for link in out["specificAssetIds"]:
            link["supplementalSemanticIds"] = []
        out["specificAssetIds"] = self.seen(out, who)[::-1]
        return 200, {}, json.dumps(out).encode()

    @staticmethod
    def seen(entry, who):
        return [
            x
            for x in entry["specificAssetIds"]
            if who == G.OWNER or x["externalSubjectId"]["keys"][0]["value"] == who
        ]


@pytest.fixture(scope="module")
def pump():
    order, product, target, _ = Q.pump()
    environment = Q.rb.read_product(product, "aasx", target).environment
    return product, target, Q.part_type(environment)


@pytest.fixture
def entry(pump):
    return T.twin(pump[2], ASSET)


def test_the_entry_follows_the_published_rules(entry):
    names = {x["name"]: x["value"] for x in entry["specificAssetIds"]}
    assert names == {
        "manufacturerId": G.OWNER,
        "manufacturerPartId": "P-402",
        "digitalTwinType": "PartType",
    }
    (part,) = entry["submodelDescriptors"]
    assert part["semanticId"] == {
        "type": "ExternalReference",
        "keys": [
            {
                "type": "GlobalReference",
                "value": "urn:samm:io.catenax.industry_core.part_type:2.0.0#PartType",
            }
        ],
    }
    info = part["endpoints"][0]["protocolInformation"]
    assert info["subprotocol"] == "DSP"
    assert info["subprotocolBody"] == f"id={ASSET};dspEndpoint={T.DSP}"
    assert part["endpoints"][0]["interface"] == "SUBMODEL-VALUE-3.2"
    assert info["href"] == T.AUD
    assert entry["globalAssetId"] == Q.TYPE != entry["id"]
    assert entry["assetKind"] == "Type"


def test_an_incomplete_part_type_gets_no_entry(pump):
    with pytest.raises(G.RegistryError):
        T.twin(pump[2] | {"payload": None}, ASSET)


def test_only_the_buyer_finds_it_and_learns_what_to_ask_for(entry):
    t = Registry()
    T.register(t, entry)
    assert T.find(t, "P-402", G.BUYER) == [entry["id"]]
    assert T.find(t, "P-403", G.BUYER) == T.find(t, "P-402", G.DENIED) == []
    assert G._get(t, entry["id"], G.DENIED) is None
    assert T.offered(G._get(t, entry["id"], G.BUYER), Q.READABLE) == ASSET
    with pytest.raises(G.RegistryError):
        T.register(t, entry)  # never replaced silently
    T.withdraw(t, entry)
    assert T.find(t, "P-402", G.BUYER) == []


def test_the_former_name_of_the_aspect_is_read(entry):
    key = entry["submodelDescriptors"][0]["semanticId"]["keys"][0]
    key["value"] += "Information"
    assert T.offered(entry, Q.READABLE) == ASSET
    key["value"] = "urn:samm:io.catenax.industry_core.part_type:1.0.0#PartType"
    with pytest.raises(G.RegistryError):
        T.offered(entry, Q.READABLE)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(globalAssetId="urn:uuid:" + "0" * 8),
        lambda d: d["specificAssetIds"][1].update(value="P-403"),
        lambda d: d["specificAssetIds"][1].pop("externalSubjectId"),
        lambda d: d["submodelDescriptors"][0].pop("semanticId"),
        lambda d: d.update(endpoints=[{"interface": "AAS-3.0"}]),
    ],
)
def test_an_entry_that_was_stored_differently_is_reported(entry, change):
    t = Registry()
    t.change = change
    t.seen = lambda e, who: e["specificAssetIds"]
    with pytest.raises(G.RegistryError):
        T.register(t, entry)
    assert t.held == {}  # it could have been readable for everyone
    t.request("POST", G.BASE + "/shell-descriptors", G._dump(entry), G._hd(G.OWNER))
    with pytest.raises(G.RegistryError):
        T.withdraw(t, entry)
    assert len(t.held) == 1


@pytest.mark.parametrize("change", ["other protocol", "two part types"])
def test_an_ambiguous_entry_is_refused(entry, change):
    parts = entry["submodelDescriptors"]
    if change == "two part types":
        parts.append(copy.deepcopy(parts[0]))
    else:
        parts[0]["endpoints"][0]["protocolInformation"]["subprotocol"] = "OTHER"
    with pytest.raises(G.RegistryError):
        T.offered(entry, Q.READABLE)


def test_a_long_answer_is_not_taken_for_all_of_it(entry):
    t = Registry()
    page = json.dumps({"paging_metadata": {"cursor": "x"}, "result": []}).encode()
    t.request = lambda *a: (200, {}, page)
    with pytest.raises(G.RegistryError):
        T.find(t, "P-402", G.BUYER)


def test_an_entry_that_cannot_be_read_back_does_not_stay(entry):
    t = Registry()
    real, reads = t.request, []

    def broken(method, url, body=b"", headers=None):
        if method == "GET":
            reads.append(url)
            if len(reads) == 2:  # the first read finds nothing, the second checks
                return 503, {}, b""
        return real(method, url, body, headers)

    t.request = broken
    with pytest.raises(G.RegistryError):
        T.register(t, entry)
    assert t.held == {} and len(reads) == 3


def test_an_entry_made_by_someone_else_a_moment_ago_stays(entry):
    t = Registry()
    real = t.request

    def late(method, url, body=b"", headers=None):
        if url.endswith("/shell-descriptors"):
            t.held[G._b64(entry["id"])] = entry | {"idShort": "other"}
            return 409, {}, b""
        return real(method, url, body, headers)

    t.request = late
    with pytest.raises(G.RegistryError):
        T.register(t, entry)
    assert len(t.held) == 1


def test_a_delete_that_did_nothing_is_no_withdrawal(entry):
    t = Registry()
    T.register(t, entry)
    real = t.request
    t.request = lambda m, *a: (204, {}, b"") if m == "DELETE" else real(m, *a)
    with pytest.raises(G.RegistryError):
        T.withdraw(t, entry)


@pytest.mark.parametrize("ids", [5, "x", [None]])
def test_an_unreadable_entry_is_not_the_same(entry, ids):
    assert T._same(entry, entry)
    assert not T._same(entry | {"specificAssetIds": ids}, entry)


@pytest.mark.parametrize(
    "body",
    [
        f"id=a;id=b;dspEndpoint={T.DSP}",
        f"id=;dspEndpoint={T.DSP}",
        f"id= ;dspEndpoint={T.DSP}",
        None,
        "id=a;dspEndpoint=http://elsewhere:8184/protocol/2025-1",
        "id=a",
        "",
    ],
)
def test_an_unclear_address_is_refused(entry, body):
    info = entry["submodelDescriptors"][0]["endpoints"][0]["protocolInformation"]
    info["subprotocolBody"] = body
    with pytest.raises(G.RegistryError):
        T.offered(entry, Q.READABLE)


def test_the_buyer_checks_against_the_product_it_received(pump):
    product, target, mapping = pump
    raw = Q.canonical(mapping["payload"])
    assert Q.buyer_check(product, target, raw) == []
    for damaged, found in (
        (raw.replace(b"P-402", b"P-403", 1), "manufacturerPartId"),
        (raw.replace(b"globalAssetId", b"assetId"), "schema: $"),
        (raw.replace(b'"urn:uuid:', b'"urn:other:'), "schema: $.globalAssetId"),
    ):
        assert damaged != raw
        assert found in Q.buyer_check(product, target, damaged)
