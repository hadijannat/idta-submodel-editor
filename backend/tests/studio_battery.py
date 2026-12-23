# SPDX-License-Identifier: MPL-2.0
"""Build a fictional battery from pinned Studio guides and a separate buyer order."""

from __future__ import annotations

import base64
import json
import sys
from copy import deepcopy
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import handoff, published
from app.services.studio.inspection import inspect_receipt
from app.services.studio.models import compact, definitions_for
from app.services.studio.package import Part
from app.services.studio.safety import digest, verify_media

from .test_studio_published import combined_product

FIXTURES = Path(__file__).parent / "fixtures" / "battery"
ORIGINAL = (FIXTURES / "buyer.request.json").read_bytes()
CASES = [("3.1", "aasx-json"), ("3.1", "aasx-xml"), ("3.0", "aasx-json")]


def order_bytes(target: str, fmt: str) -> bytes:
    """Retain the original bytes for the main case. Vary the target or encoding for controls."""
    if (target, fmt) == CASES[0]:
        return ORIGINAL
    return compact(dict(json.loads(ORIGINAL), target=target, format=fmt))


def _pairs(spec, path):
    for pair in spec.get("valuePairs", []):
        yield (path, pair["value"]), pair["valueId"]
    for i, child in enumerate(spec.get("children", [])):
        name = child["element"].get("idShort")
        sub = f"{path}.{name}" if name else f"{path}[{i}]"
        yield from _pairs(child, sub)


def populate(node, path, values, files, pairs):
    kind = node.get("modelType")
    if kind in published.CHILDREN:
        for i, child in enumerate(node.get(published.CHILDREN[kind], [])):
            name = child.get("idShort")
            sub = f"{path}.{name}" if name else f"{path}[{i}]"
            populate(child, sub, values, files, pairs)
        return
    value = values.pop(path)
    if kind == "File":
        raw = (FIXTURES / value).read_bytes()
        media = verify_media(raw, value)
        assert media is not None
        part = Part("/aasx/files/" + value, media, raw)
        node["value"] = part.path
        node["contentType"] = media
        files.append(part.as_json())
    elif kind == "MultiLanguageProperty":
        node["value"] = [{"language": k, "text": v} for k, v in value.items()]
    else:
        node["value"] = value
    if "valueId" in node:
        node["valueId"] = deepcopy(pairs[(path, value)])


def select_definitions(environment, conflicts):
    """Resolve the two competing definitions explicitly, independent of merge order."""
    choices = json.loads((FIXTURES / "definition-choices.json").read_bytes())
    assert choices.keys() == conflicts
    descriptions = environment["conceptDescriptions"]
    for i, cd in enumerate(descriptions):
        choice = choices.get(cd["id"])
        if choice:
            (selected,) = (
                c for c in definitions_for(choice["guide"]) if c["id"] == cd["id"]
            )
            assert digest(compact(selected)) == choice["sha256"]
            descriptions[i] = deepcopy(selected)


def build(target="3.1", fmt="aasx-json", *, reverse=False):
    order = json.loads(order_bytes(target, fmt))
    codes = [item["guide"] for item in order["guides"]]
    field_group = {code: str(i) for i, code in enumerate(codes, 1)}
    if reverse:
        codes.reverse()
    payload, conflicts = combined_product(codes, fmt)
    payload.update(buyer=order, files=[], label="Loopline L48 · LL48-0007")
    env = payload["environment"]
    select_definitions(env, conflicts)
    (shell,) = env["assetAdministrationShells"]
    shell["assetInformation"]["globalAssetId"] = "urn:example:asset:ll48-0007"
    shell["id"] = "urn:example:shell:ll48-0007"
    values = json.loads((FIXTURES / "values.json").read_bytes())
    for i, (code, sm) in enumerate(zip(codes, env["submodels"], strict=True), 1):
        sm["id"] = f"urn:example:ll48-0007:submodel:{code.split('@')[0]}"
        shell["submodels"][i - 1]["keys"][0]["value"] = sm["id"]
        key = field_group[code]
        pairs = dict(_pairs(published.guide(code)["root"], key))
        populate(sm, key, values, payload["files"], pairs)
    assert not values, f"Unexpected example fields: {list(values)}"
    return payload


def post(client, path: str, body: dict) -> dict:
    r = client.post(f"/api/studio/{path}", json=body)
    assert r.status_code == 200, (path, r.status_code, r.text[:240])
    return r.json()


def exercise(client, target, fmt, *, payload=None, expected_environment=None):
    original = order_bytes(target, fmt)
    buyer = json.loads(original)
    if payload is None:
        payload = build(target, fmt)
    assert post(client, "requirements/issue", buyer) == buyer
    report = post(client, "review", payload)
    assert report["ready"] and report["roundtrip"], report["issues"][:4]
    assert report["reader"]["status"] == "passed"
    package = base64.b64decode(report.pop("data"))
    assert digest(package) == report["sha256"]
    delivered = post(
        client,
        "review?kind=delivery",
        payload
        | {
            "expectedSha256": report["sha256"],
            "expectedBuyerSha256": report["buyerSha256"],
        },
    )
    archive = base64.b64decode(delivered["data"])
    assert digest(archive) == delivered["sha256"]
    assert handoff.unwrap_delivery(archive).product == package
    opened = handoff.open_delivery(archive)
    expected = (
        payload["environment"] if expected_environment is None else expected_environment
    )
    assert opened["environment"] == expected
    assert opened["delivery"]["buyer"] == buyer
    assert {p["path"]: p for p in opened["files"]} == {
        p["path"]: p for p in payload["files"]
    }
    inspected = inspect_receipt(archive, "zip", original)
    assert inspected["passed"] and inspected["requestMatch"] == "matched", inspected[
        "issues"
    ][:4]
    assert inspected["original"]["sha256"] == digest(original)
    assert inspected["sha256"] == digest(package)
    return original, package, archive, report, inspected


def export_examples(folder: Path) -> None:
    """Emit the buyer's own order separately from the supplier's ZIP."""
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise SystemExit("Choose an empty directory for the battery examples.")
    with TestClient(app) as client:
        for target, fmt in CASES:
            order, product, archive, _, result = exercise(client, target, fmt)
            slug = f"aas-{target}-{fmt.removeprefix('aasx-')}"
            (folder / f"{slug}.request.json").write_bytes(order)
            (folder / f"{slug}.aasx").write_bytes(product)
            (folder / f"{slug}.buyer.zip").write_bytes(archive)
            (folder / f"{slug}.inspection.json").write_bytes(compact(result))
            print(
                slug,
                digest(product),
                "passed with",
                len(result["issues"]),
                "advisories",
            )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m tests.studio_battery OUTPUT_DIRECTORY")
    export_examples(Path(sys.argv[1]))
