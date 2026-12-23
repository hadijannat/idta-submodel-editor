# SPDX-License-Identifier: MPL-2.0
"""The registry entry of a part type, as CX-0002 2.4.0 and CX-0126 3.0.1 describe it.

It is the entry of a type, beside the one of the single product. The participant
numbers and the way they are proven are those of this lab, see `registry`. So this
follows the published rules for the entry. It is no certified Catena-X service.
"""

import uuid

import registry as G
from delivery import AUD

DSP = "http://supplier:8184/protocol/2025-1"
_NAMES = ("manufacturerId", "manufacturerPartId", "digitalTwinType")


def _external(value: str) -> dict:
    keys = [{"type": "GlobalReference", "value": value}]
    return {"type": "ExternalReference", "keys": keys}


def twin(mapping: dict, offered: str) -> dict:
    """The entry for a complete mapping whose payload is the connector asset `offered`."""
    payload = mapping["payload"]
    if payload is None:
        raise G.RegistryError("the part type is incomplete")
    kind = payload["globalAssetId"].removeprefix("urn:uuid:")
    values = (
        G.OWNER,
        payload["partTypeInformation"]["manufacturerPartId"],
        "PartType",
    )
    return {
        # The same type always has the same entry, whoever writes it.
        "id": f"urn:uuid:{uuid.uuid5(uuid.UUID(kind), 'twin')}",
        "globalAssetId": payload["globalAssetId"],
        "assetKind": "Type",
        "specificAssetIds": [
            {"name": n, "value": v, "externalSubjectId": _external(G.BUYER)}
            for n, v in zip(_NAMES, values)
        ],
        "submodelDescriptors": [
            {
                "id": f"urn:uuid:{uuid.uuid5(uuid.UUID(kind), 'part-type')}",
                "semanticId": _external(mapping["semanticId"]),
                "endpoints": [
                    {
                        # The address gives the values themselves, not a submodel.
                        "interface": "SUBMODEL-VALUE-3.2",
                        "protocolInformation": {
                            "href": AUD,
                            "endpointProtocol": "HTTP",
                            "endpointProtocolVersion": ["1.1"],
                            "subprotocol": "DSP",
                            "subprotocolBody": f"id={offered};dspEndpoint={DSP}",
                            "subprotocolBodyEncoding": "plain",
                            "securityAttributes": [
                                {"type": "NONE", "key": "NONE", "value": "NONE"}
                            ],
                        },
                    }
                ],
            }
        ],
    }


def register(t, wanted: dict) -> None:
    if G._get(t, wanted["id"], G.OWNER) is not None:
        raise G.RegistryError("this type already has an entry")
    url = f"{G.BASE}/shell-descriptors"
    status, _, _ = t.request("POST", url, G._dump(wanted), G._hd(G.OWNER))
    if not 200 <= status < 300:
        raise G.RegistryError(f"the part type was not registered -> HTTP {status}")
    try:
        if _same(G._get(t, wanted["id"], G.OWNER), wanted):
            return
    except G.RegistryError:
        pass  # what is stored is unknown
    # It could be readable for everyone, so it must not stay.
    _delete(t, wanted["id"])
    raise G.RegistryError("the part type was not registered as sent, so it was removed")


def _same(got, wanted) -> bool:
    if not isinstance(got, dict):
        return False
    order = {n: i for i, n in enumerate(_NAMES)}
    ids = got.get("specificAssetIds") or []
    if not isinstance(ids, list) or not all(isinstance(x, dict) for x in ids):
        return False
    got = {k: v for k, v in got.items() if k != "createdAt"}  # the registry's own
    got["specificAssetIds"] = sorted(ids, key=lambda x: order.get(x.get("name"), 9))
    return _plain(got) == _plain(wanted)


def _plain(value):
    """Without the empty fields that the registry adds to its answers."""
    if isinstance(value, dict):
        out = {k: _plain(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, [], "", {})}
    return [_plain(v) for v in value] if isinstance(value, list) else value


def find(t, part: str, who: str) -> list[str]:
    """The entries a participant finds for this part number of this manufacturer."""
    asked = [
        {"name": n, "value": v} for n, v in zip(_NAMES, (G.OWNER, part, "PartType"))
    ]
    url = f"{G.BASE}/lookup/shellsByAssetLink"
    status, _, raw = t.request("POST", url, G._dump(asked), G._hd(who))
    found = G._load(raw) if status == 200 else None
    if not isinstance(found, dict) or not isinstance(found.get("result"), list):
        raise G.RegistryError(f"lookup -> HTTP {status}")
    if (found.get("paging_metadata") or {}).get("cursor"):
        raise G.RegistryError("more entries than one part type can have")
    return found["result"]


def offered(entry: dict, readable) -> str:
    """What a buyer reads from an entry: the asset to ask the connector for."""
    hits = [
        s
        for s in entry.get("submodelDescriptors") or []
        if G._keys(s.get("semanticId"))
        in [("ExternalReference", [("GlobalReference", r)]) for r in readable]
    ]
    if len(hits) != 1 or len(hits[0].get("endpoints") or []) != 1:
        raise G.RegistryError("no single part type in this entry")
    info = hits[0]["endpoints"][0]["protocolInformation"]
    parts = [p.partition("=")[::2] for p in str(info["subprotocolBody"]).split(";")]
    asset = dict(parts).get("id", "").strip()
    # This lab has one supplier. A buyer with more has to choose the connector by it.
    if info["subprotocol"] != "DSP" or not asset or len(parts) != 2:
        raise G.RegistryError("the part type is not offered by a connector")
    if ("dspEndpoint", DSP) not in parts:
        raise G.RegistryError("the part type is offered by another connector")
    return asset


def withdraw(t, wanted: dict) -> None:
    if not _same(G._get(t, wanted["id"], G.OWNER), wanted):
        raise G.RegistryError("identity mismatch; refusing to delete")
    _delete(t, wanted["id"])


def _delete(t, entry: str) -> None:
    url = f"{G.BASE}/shell-descriptors/{G._b64(entry)}"
    status, _, _ = t.request("DELETE", url, b"", G._hd(G.OWNER))
    if status not in (204, 404) or G._get(t, entry, G.OWNER) is not None:
        raise G.RegistryError("the part type is still registered")
