# SPDX-License-Identifier: MPL-2.0
"""Exchange the Loopline battery: eight guides, four attachments, JSON and then XML.

The XML package is a revision with a changed title. With equal content the repository
would keep what it has, and nothing would be proven about the XML.

Usage: python qualify_battery.py --kit KIT [--output FILE]

The battery, its maker and its buyer are fictional. Durable workers race for each step.
The buyer inspects each package in its own container, against its own order.
"""

import argparse
import json
import time
from pathlib import Path

import qualify_durable as Q
from app.services.studio import writer_profiles
from app.services.studio.model_data import nodes
from app.services.studio.part_type import part_type
from inspection.box import Buyer

BASYX = writer_profiles.BASYX_JAVA
GUIDES = [f"02035-{n}" for n in range(1, 8)] + ["02099-1"]
MEDIA = ["application/pdf"] + ["image/svg+xml"] * 3
REMOVED = "Read-back failed. The package was removed again."
TITLE = "Loopline L48 handover record"
MAIN = 1 + len(GUIDES)  # the shell and its submodels
ONCE = dict.fromkeys(("upload", "publish", "negotiate", "transfer"), 1)
FIRST = ONCE | {"register": 1}
SECOND = ONCE | {"remove": MAIN, "replace entry": 1}
SECOND |= dict.fromkeys(("terminate", "unpublish", "unregister"), 1)


def packages():
    """(order, product) by writer and format, reviewed and delivered by the product."""
    from app.main import app
    from fastapi.testclient import TestClient
    from tests import studio_battery as battery

    made = {}
    with TestClient(app) as client:
        for kind in ("aasx-json", "aasx-xml"):
            for profile in (None, BASYX):
                sent = battery.build("3.1", kind)
                if kind == "aasx-xml":
                    texts = [
                        text
                        for _, node in nodes(sent["environment"]["submodels"])
                        if node.get("idShort") == "Title"
                        for text in node["value"]
                        if text["text"] == TITLE
                    ]
                    Q.need(len(texts) == 1, "the title to change")
                    texts[0]["text"] = TITLE + ", second issue"
                # The profile writes down 15 defaults that the author left out.
                written, _ = writer_profiles.prepare_for_writer(
                    sent["environment"], profile, kind
                )
                if profile:
                    sent["writerProfile"] = profile
                made[kind, profile] = battery.exercise(
                    client, "3.1", kind, payload=sent, expected_environment=written
                )[:2]
    return made


def refused(b, files):
    """This BaSyx release states `orderRelevant` where the package leaves it out."""
    with Buyer(b.kit, files[0]) as b.buyer:
        b.begin("battery-default", None, files)
        (step,) = b.tick()
        got = step["kind"], step["outcome"], step.get("error")
        Q.need(got == ("store", "conflict", REMOVED), f"other end: {step}")
        sent = b.sent()
        Q.need(sent == {"upload": 1, "remove": MAIN}, f"sent: {sent}")
        Q.need(b.tick() == [None], "a step is left")
        Q.need(b.listed() is False, "the registry names it")
        rev, prod = b.revision, b.pins["productSha256"]
        Q.need(Q.offers._catalog(b.lab.t, "buyer", rev, prod) is None, "an offer")
        Q.need(not any(b.remote().values()), "a contract or transfer")
        _, routes = Q.repository._package(files[1], b.pins["target"])
        main = {k: r for k, r in routes.items() if k[0] != Q.repository.CONCEPTS}
        left = Q.repository._present(b.services.t, main)
        Q.need(left == set(), f"{len(left)} records were left behind")
        kept = {k: b.pins[k] for k in ("productSha256", "revision")}
        return kept | {"step": got, "sent": sent}


def exchange(b, case, files, replaces, last=None):
    """`last` is the digest of the package it replaces. This one is withdrawn then."""
    with Buyer(b.kit, files[0]) as b.buyer:
        b.begin(case, replaces, files)
        guides = sorted(t["number"] for t in b.pins["templates"])
        Q.need(guides == GUIDES, f"guides: {guides}")
        media = sorted(a["media"] for a in b.pins["attachments"])
        Q.need(media == MEDIA, f"attachments: {media}")
        b.together("inspect")
        Q.need(b.shared() == (True, True), "not in the shared places")
        Q.need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")
        Q.need(b.closed() is False, "the offer should be live")
        got = {k: b.pins[k] for k in ("orderSha256", "productSha256", "format")}
        got |= {"templates": b.pins["templates"], "attachments": b.pins["attachments"]}
        got |= {"exceptions": b.pins["exceptions"], "revision": b.revision}
        if last:
            former = Q.offers._catalog(b.lab.t, "buyer", replaces, last)
            Q.need(former is not None, "replacing ended the former offer")
            got["formerOffer"] = "still open"
            b.withdraw()
            b.together("withdraw")
            Q.need(b.closed(), "still reachable after withdrawal")
            former = Q.offers._catalog(b.lab.t, "buyer", replaces, last)
            Q.need(former is not None, "the withdrawal ended the former offer")
        want = dict(SECOND if last else FIRST)
        for kind in ("negotiate", "transfer"):
            want[kind] += Q.asked_again(b, kind)
        Q.need(b.sent() == want, f"sent: {b.sent()}")
        return got | b.summary()


def battery(b):
    made = packages()
    no = refused(b, made["aasx-json", None])
    one, two = made["aasx-json", BASYX], made["aasx-xml", BASYX]
    first = exchange(b, "battery-json", one, no["revision"])
    former = first["productSha256"]
    second = exchange(b, "battery-xml", two, first["revision"], last=former)
    rb = Q.repository.readback
    kind = part_type(rb.read_product(one[1], "aasx", "3.1").environment)
    Q.need(kind["payload"] is None, "a part type the battery does not state")
    return {
        "refusedDefaultWriter": no,
        "json": first,
        "xml": second,
        # Said and not guessed: the only part number in it is that of a spare module.
        "partType": {
            "unresolved": kind["unresolved"],
            "notCarried": len(kind["notCarried"]),
        },
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--kit", type=Path, required=True)
    p.add_argument("--output")
    a = p.parse_args()
    started = time.monotonic()
    ev = Q.bench(battery, a.kit.resolve())
    fixtures = Q.HERE.parents[1] / "backend/tests"
    ev["sources"] = Q.sources(
        fixtures / "studio_battery.py",
        fixtures / "fixtures/battery/values.json",
        fixtures / "fixtures/battery/buyer.request.json",
    )
    ev.update(ok=True, seconds=round(time.monotonic() - started))
    text = json.dumps(ev, ensure_ascii=False, sort_keys=True, indent=1)
    if a.output:
        with open(a.output, "x") as f:
            f.write(text + "\n")
    print(text)
