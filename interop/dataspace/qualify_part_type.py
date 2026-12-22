# SPDX-License-Identifier: MPL-2.0
"""Exchange a reviewed pump and its Catena-X part type through real connectors.

Usage: python qualify_part_type.py [--output FILE]

The buyer gets both under separate contracts. It checks the part type against the
published schema and against the product it received, not against the supplier's word.
The pump's type identifier is fictional: the original example has none.
"""

import argparse
import copy
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

import jsonschema

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

import agreements  # noqa: E402
import delivery  # noqa: E402
import offers  # noqa: E402
import part_type_twin as twins  # noqa: E402
import preflight  # noqa: E402
import registry as G  # noqa: E402
import repository  # noqa: E402
import runtime  # noqa: E402
import storage  # noqa: E402
import transfers  # noqa: E402
from app.services.studio.part_type import (  # noqa: E402
    READABLE,
    differences,
    part_type,
)
from qualification_pull import after_retire, exercise  # noqa: E402
from qualify_agreements import check_retired  # noqa: E402

FIX = HERE.parents[1] / "backend/tests/fixtures"
OFFICIAL = FIX / "part-type"
TYPE = "urn:uuid:5f2c1a34-9b0e-4d57-8a61-0c3d7e9f4b20"  # fictional
rb = repository.readback


def need(ok, message):
    if ok is not True:
        raise SystemExit(json.dumps({"ok": False, "fail": message}))


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(value) -> bytes:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return text.encode()


def pump():
    """The pump of the other runs, with the identifier of its type."""
    order = (FIX / "p402/json.request.json").read_bytes()
    raw = (FIX / "p402/five-json.aasx").read_bytes()
    target = rb.inspect_receipt(raw, "aasx", order)["target"]
    got = rb.read_product(raw, "aasx", target)
    bare = part_type(got.environment)
    need(bare["payload"] is None, "a part type without a type identifier")
    got.environment["assetAdministrationShells"][0]["assetInformation"]["assetType"] = (
        TYPE
    )
    product = rb.pack(rb.serialize(got.environment, "json", target), "json", got.parts)
    report = rb.inspect_receipt(product, "aasx", order)
    need(report["passed"], "pump refused")
    return order, product, target, bare["unresolved"]


def buyer_check(product: bytes, target: str, raw: bytes) -> list[str]:
    """What the buyer finds wrong, from the two files it received and the schema."""
    payload = json.loads(raw)
    schema = json.loads((OFFICIAL / "PartType-schema.json").read_text())
    checker = jsonschema.Draft4Validator(schema)
    found = [f"schema: {e.json_path}" for e in checker.iter_errors(payload)]
    environment = rb.read_product(product, "aasx", target).environment
    return found + differences(payload, environment)


def exchange(t, root, tmp, name, revision, raw):
    """Offer, refuse the stranger, agree, transfer and receive one file."""
    digest = sha(raw)
    delivery.stage(root, revision, digest, raw)
    offer = offers.offer(t, revision, digest)
    refused = agreements.reject_known(t, offer)
    need(refused["state"] == "TERMINATED", f"{name}: stranger")
    agreement = agreements.negotiate(t, offer, journal=tmp / f"{name}.agreement")
    moved, secret = transfers.authorize(t, agreement, journal=tmp / f"{name}.transfer")
    received, checks = exercise(t, root, secret, revision, digest, raw)
    return {
        "offer": offer,
        "agreement": agreement,
        "transfer": moved,
        "secret": secret,
        "received": received,
        "evidence": {
            "revision": revision,
            "sha256": digest,
            "size": len(raw),
            "stranger": refused["state"],
            "checks": checks["statuses"],
        },
    }


def close(t, root, revision, done):
    digest = done["evidence"]["sha256"]
    need(offers.withdraw(t, revision, digest) is True, "withdraw")
    after = after_retire(t, root, done["secret"], revision, digest)
    again = check_retired(t, done["offer"], agreed=2)  # the product and its type
    need(again == "retired:ok", again)
    stopped = transfers.stop(t, done["agreement"], done["transfer"])
    need(stopped["state"] == "TERMINATED", "transfer goes on")
    done["evidence"]["afterWithdrawal"] = after["statuses"]


def run():
    order, product, target, unresolved = pump()
    environment = rb.read_product(product, "aasx", target).environment
    before = copy.deepcopy(environment)
    mapping = part_type(environment)
    need(environment == before, "the mapping changed the product")
    raw = canonical(mapping["payload"])
    revision = sha(order + product)
    # Bound to the product it was made from: another product is another offer.
    typed = sha(canonical({"partTypeOf": sha(product), "payload": sha(raw)}))
    part = mapping["payload"]["partTypeInformation"]["manufacturerPartId"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        with storage.Storage(tmp / "storage") as st, runtime.Lab(tmp / "run") as lab:
            t, root = lab.t, lab.root
            need(preflight.verify(t).get("ok") is True, "preflight")
            entry = twins.twin(mapping, f"studio-{typed}")
            twins.register(st.t, entry)
            need(twins.find(st.t, part, G.DENIED) == [], "a stranger found the type")
            need(G._get(st.t, entry["id"], G.DENIED) is None, "a stranger read it")

            whole = exchange(t, root, tmp, "product", revision, product)
            # The buyer starts from the part number and learns the asset from the entry.
            need(twins.find(st.t, part, G.BUYER) == [entry["id"]], "not found")
            seen = G._get(st.t, entry["id"], G.BUYER)
            asset = twins.offered(seen, READABLE)
            small = exchange(t, root, tmp, "part-type", typed, raw)
            need(
                small["agreement"]["assetId"] == asset, "another asset than registered"
            )

            problems = buyer_check(whole["received"], target, small["received"])
            need(problems == [], f"buyer: {problems}")
            wrong = json.loads(raw)
            wrong["partTypeInformation"]["manufacturerPartId"] = "P-403"
            caught = buyer_check(whole["received"], target, canonical(wrong))
            need(caught == ["manufacturerPartId"], f"wrong part number: {caught}")
            wrong.pop("globalAssetId")
            missing = buyer_check(whole["received"], target, canonical(wrong))
            need(missing[0] == "schema: $", f"missing identifier: {missing}")

            twins.withdraw(st.t, entry)
            need(twins.find(st.t, part, G.BUYER) == [], "still found")
            close(t, root, typed, small)
            close(t, root, revision, whole)
    return {
        "standard": mapping["standard"],
        "semanticId": mapping["semanticId"],
        "officialFiles": {
            p.name: sha(p.read_bytes()) for p in sorted(OFFICIAL.glob("PartType*"))
        },
        "payload": mapping["payload"],
        "mapped": mapping["mapped"],
        "notCarried": len(mapping["notCarried"]),
        "notCarriedSha256": sha(canonical(mapping["notCarried"])),
        "withoutTypeIdentifier": unresolved,
        "registryEntry": entry,
        "product": whole["evidence"],
        "partType": small["evidence"],
        "buyer": {"problems": problems, "wrongPartNumber": caught, "damaged": missing},
    }


def main(output):
    started = time.monotonic()
    got = run()
    files = (
        HERE / "part_type_twin.py",
        Path(__file__),
        Path(part_type.__code__.co_filename),
    )
    got["sources"] = {p.name: sha(p.read_bytes()) for p in files}
    got.update(ok=True, seconds=round(time.monotonic() - started))
    text = json.dumps(got, ensure_ascii=False, sort_keys=True, indent=1)
    if output:
        with open(output, "x") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output")
    main(p.parse_args().output)
