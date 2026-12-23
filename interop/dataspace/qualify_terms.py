# SPDX-License-Identifier: MPL-2.0
"""The end of access on two real connectors. Usage: python qualify_terms.py [--output F]

Until the approved time the buyer finds, agrees and receives the product, and a third
participant does not. After it the same requests are refused: the offer, a contract under
the old offer, a transfer under the existing agreement, and a download with access that
was granted before. A policy of any other form is never shown to anybody.
"""

import argparse
import copy
import hashlib
import json
import tempfile
import time
from pathlib import Path

import agreements
import delivery
import offers
import preflight
import pull_checks
import runtime
import transfers
from qualify_agreements import check_retired
from qualify_durable import need, sources

FIX = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"
OPEN = 60  # seconds for all steps before the end


def stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))


def strange(t, product):
    """Offers with rules the supplier's connector does not know. Nobody may see one."""
    later, seen = stamp(time.time() + 3600), {}
    who, end = offers.permission(later)["odrl:constraint"]

    def limit(**change):
        return dict(end, **{f"odrl:{k}": v for k, v in change.items()})

    cases = {
        "another operator": [who, limit(operator={"@id": "odrl:gteq"})],
        "another subject": [who, limit(leftOperand={"@id": "odrl:purpose"})],
        "a time zone": [who, limit(rightOperand=later[:-1] + "+01:00")],
        "a date only": [who, limit(rightOperand=later[:10])],
        "a third condition": [who, end, end],
        "the end alone": [end],
        "the end first": [end, who],
        "a past end": [who, limit(rightOperand=stamp(time.time() - 60))],
    }
    for name, limits in cases.items():
        revision = hashlib.sha256(name.encode()).hexdigest()
        spec = copy.deepcopy(offers.specifications(revision, product, later))
        spec["policydefinitions"]["policy"]["odrl:permission"][0]["odrl:constraint"] = (
            limits
        )
        t.management(
            "supplier", "POST", "/v3/assets", spec["assets"], expected=(200, 201)
        )
        got = t.management(
            "supplier",
            "POST",
            "/v3/policydefinitions",
            spec["policydefinitions"],
            expected=(200, 201, 400),
        )
        if not (isinstance(got, dict) and got.get("@type") == "IdResponse"):
            seen[name] = "refused when created"
            continue
        definition = spec["contractdefinitions"]
        path = "/v3/contractdefinitions"
        t.management("supplier", "POST", path, definition, expected=(200, 201))
        for role in ("buyer", "denied"):
            need(offers._catalog(t, role, revision, product) is None, f"{role}: {name}")
        path += f"/{definition['@id']}"
        t.management("supplier", "DELETE", path, expected=(200, 204))
        seen[name] = "shown to nobody"
    return seen


def run(lab, tmp):
    t, root = lab.t, lab.root
    body = (FIX / "one-json.aasx").read_bytes()
    order = (FIX / "json.request.json").read_bytes()
    product = hashlib.sha256(body).hexdigest()
    revision = hashlib.sha256(order + body).hexdigest()
    need(preflight.verify(t).get("ok") is True, "preflight")
    out = {"revision": revision, "strangeRules": strange(t, product)}

    end = int(time.time()) + OPEN
    until = stamp(end)
    delivery.stage(root, revision, product, body)
    offer = offers.offer(t, revision, product, until)
    need(offer["policy"]["permission"] == offers.offered(until), "offered")
    need(agreements.reject_known(t, offer)["state"] == "TERMINATED", "denied")
    agreement = agreements.negotiate(t, offer, journal=tmp / "buyer.intent")
    need(agreement["policy"]["odrl:permission"] == offers.permission(until), "agreed")
    _, secret = transfers.authorize(t, agreement, journal=tmp / "transfer.intent")

    def download():
        token = secret.reveal()
        proof = delivery.proof(root / "keys", token, revision, product)
        status, _, got = delivery.fetch(t, token, proof)
        return status, got

    got, _ = pull_checks.receive(t, root / "keys", secret, revision, product, len(body))
    need(got == body and download() == (200, body), "received")
    left = end - time.time()
    need(left > 0, "too slow for this test")
    out["before"] = {"until": until, "secondsLeft": round(left), "download": 200}

    time.sleep(left + 2)
    need(offers._catalog(t, "buyer", revision, product, until) is None, "still shown")
    need(check_retired(t, offer) == "retired:ok", "a new contract")
    status, got = download()
    need(status == 403 and body not in got, f"download {status}")
    before = {x["@id"] for x in agreements._list(t, "buyer", transfers._TP)}
    ack = agreements._m(t, "buyer", "POST", transfers._TP, transfers.request(agreement))

    def over():
        found = agreements._m(t, "buyer", "GET", f"{transfers._TP}/{ack['@id']}")
        return (
            found["state"] if found["state"] in (*agreements.OVER, "STARTED") else None
        )

    state = agreements._poll(time.monotonic() + 40, over)
    need(ack["@id"] not in before and state == "TERMINATED", f"transfer {state}")
    known = agreements._list(t, "buyer", "/v3/edrs")
    need(len(known) == 1, "the earlier access is not on record")
    need(ack["@id"] not in json.dumps(known), "new access")
    out["after"] = {
        "offer": "not shown",
        "contract": "TERMINATED",
        "transfer": state,
        "download": status,
    }
    delivery.retire(root, revision, product)
    need(offers.withdraw(t, revision, product, until) is True, "withdraw")
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output")
    a = p.parse_args()
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        with runtime.Lab(Path(tmp).resolve() / "run") as lab:
            result = run(lab, Path(tmp).resolve())
    result.update(
        ok=True,
        seconds=round(time.monotonic() - started),
        sources=sources(*runtime.TARGET.parent.glob("src/main/java/**/*.java")),
    )
    text = json.dumps(result, sort_keys=True, indent=1)
    if a.output:
        with open(a.output, "x") as f:
            f.write(text + "\n")
    print(text)
