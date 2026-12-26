# SPDX-License-Identifier: MPL-2.0
"""Read only the isolated receiver. Run this in the verifier container."""

import json
import time
from pathlib import Path

from scripts import studio_interop as interop
from scripts import studio_readback as rb

TARGET = "http://127.0.0.1:8082/api/v3.1"


def verify(receiver: rb.Repository, data: bytes, order: bytes) -> dict:
    receipt = rb.inspect_receipt(data, "aasx", order)
    if receipt.get("passed") is not True or receipt["reader"]["status"] != "passed":
        raise ValueError("The synthetic package did not pass the independent reader.")
    product = rb.read_product(data, "aasx", receipt["target"])
    inventory = {}
    for kind, route in interop.ROUTES.items():
        listing = interop._pages(receiver, route)
        wanted = [r["id"] for r in product.environment.get(kind, [])]
        if (
            not listing["complete"]
            or listing["ids"] != set(wanted)
            or listing["records"] != len(wanted)
        ):
            raise ValueError("The receiver inventory differs from the reference.")
        inventory[kind] = len(wanted)
    report, rebuilt = rb.read_back(receiver, data, order, with_blob_values=True)
    if (
        report.get("passed") is not True
        or rebuilt != data
        or report["verifiedFiles"] != len(product.parts)
        or report["records"] != sum(inventory.values())
    ):
        raise ValueError("The receiver read-back did not reproduce the original.")
    return {"inventory": inventory, "report": report}


def main():
    deadline = time.monotonic() + 60
    target = interop.loopback_target(TARGET)
    while time.monotonic() < deadline:
        try:
            client = rb.Repository(target, authorization=None, timeout=2)
            if client.json("/shells")[0] == 200:
                break
        except TimeoutError:
            pass
        time.sleep(0.25)
    else:
        raise TimeoutError("The isolated FA³ST service did not start.")
    result = verify(
        rb.Repository(target, authorization=None, timeout=120),
        Path("/proof/reference.aasx").read_bytes(),
        Path("/proof/request.json").read_bytes(),
    )
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
