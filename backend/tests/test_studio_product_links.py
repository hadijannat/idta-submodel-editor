"""One corpus for list, editor, delivery and buyer-side inspection."""

import json
from pathlib import Path

import pytest

from app.services.studio import delivery, inspection
from app.services.studio.models import compact, field
from app.services.studio.package import pack
from .studio_buyer import guide, request_v2, rule
from .test_studio import buyer, unit

CASES = Path(__file__).resolve().parents[2] / "frontend/tests/contracts/product-links.json"


@pytest.mark.parametrize("case", json.loads(CASES.read_text(encoding="utf-8")))
def test_required_nameplate_link_in_delivery_and_inspection(case):
    payload = unit()
    obj = payload["environment"]
    link = field(obj["submodels"][0], "UniqueProductIdentifier")
    link["value"] = case["value"]
    # Build the received package separately, even when delivery would block it.
    received = pack(compact(obj), "json", [])
    terms = request_v2(
        guide("02006", rule("UniqueProductIdentifier", "https")), require=[]
    )
    for order in (buyer("link"), terms):
        report, data = delivery.review({**payload, "buyer": order}, set())
        assert report["ready"] is case["valid"], report["issues"]
        assert (data is not None) is case["valid"]
        result = inspection.inspect_receipt(received, "aasx", compact(order))
        assert result["passed"] is case["valid"], result["issues"]
        if not case["valid"]:
            # Some links are web addresses but invalid xs:anyURI values.
            # Unrelated errors must never make this negative control pass.
            for review in (report, result):
                assert case["blockedBy"] in {
                    issue["group"]
                    for issue in review["issues"]
                    if issue["severity"] == "error"
                }
        assert link["value"] == case["value"]
