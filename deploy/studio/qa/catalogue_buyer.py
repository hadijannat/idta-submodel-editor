# SPDX-License-Identifier: MPL-2.0
"""Check only a synthetic lab download with a separate installed buyer package."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

# Keep the expected contract here, independently of the catalogue manifest.
BUYER = {
    "schemaVersion": 1,
    "name": "Buyer A",
    "version": "1.0",
    "template": "02006-4.0",
    "target": "3.1",
    "format": "aasx-json",
    "languages": ["en"],
    "require": ["serial", "link"],
}


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def contents(archive: zipfile.ZipFile, expected: dict):
    """Match by supplier row even if the display order changed after a reload."""
    names = archive.namelist()
    require(len(names) == len(set(names)), "Duplicate entry in the batch.")
    manifest = json.loads(archive.read("manifest.json"))
    entries = manifest["products"]
    require(len(entries) == len(expected), "Wrong number of manifest rows.")
    seen = set()
    members = {"manifest.json"}
    for index, row in enumerate(entries, start=1):
        number = row["sourceRow"]
        require(
            type(number) is int and number not in seen,
            "Duplicate or invalid source row.",
        )
        seen.add(number)
        source = expected[str(number)]
        require(
            row["index"] == index and row["label"] == source["unit"],
            "Unexpected product label or position.",
        )
        report = row["report"]
        errors = sorted(
            {i["group"] for i in report["issues"] if i["severity"] == "error"}
        )
        if source.get("blocked"):
            require(
                "file" not in row and report["ready"] is False,
                "Exported a blocked row.",
            )
            require(source["blocked"] in errors, "Expected row problem missing.")
            yield number, source, errors, None
            continue
        require(
            not errors and report["ready"] is True and report["roundtrip"] is True,
            "Missing a valid row.",
        )
        require(report["buyer"] == BUYER, "Unexpected batch buyer.")
        key = row["file"]
        require(
            key == f"{index:03d}-{source['unit']}.aasx" and key not in members,
            "Unexpected product file.",
        )
        members.add(key)
        data = archive.read(key)
        require(
            len(data) == report["size"] and digest(data) == report["sha256"],
            "Product hash or size changed.",
        )
        yield number, source, errors, data
    require(set(names) == members, "Unlisted file in the batch.")


def verify(plan: dict) -> dict:
    import idta_smt
    from idta_smt.model_data import nodes
    from idta_smt.product_checks import read_product
    from idta_smt.verifier import inspect_receipt

    require(
        Path(idta_smt.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()),
        "Use an installed verifier.",
    )
    raw = base64.b64decode(plan["archive"], validate=True)
    order = json.dumps(BUYER).encode()
    records = []
    attachments = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for number, source, errors, data in contents(archive, plan["expected"]):
            result = {"row": number, "errors": errors}
            records.append(result)
            if data is None:
                continue
            receipt = inspect_receipt(data, "aasx", order)
            require(
                receipt["passed"]
                and receipt["sha256"] == digest(data)
                and receipt["reader"]["status"] == "passed",
                "Independent buyer rejected a product.",
            )
            product = read_product(data, "aasx", "3.1")
            (shell,) = product.environment["assetAdministrationShells"]
            (model,) = product.environment["submodels"]
            require(
                shell["id"] == source["shell_id"]
                and model["id"] == source["submodel_id"]
                and shell["assetInformation"]["globalAssetId"]
                == source["global_asset_id"],
                "Product identity changed.",
            )
            require(
                shell["submodels"][0]["keys"][0]["value"] == model["id"],
                "Shell refers to a different submodel.",
            )
            values = {
                field.get("idShort"): field.get("value") for _, field in nodes(model)
            }
            for name, key in [
                ("SerialNumber", "serial_number"),
                ("UniqueProductIdentifier", "product_link"),
                ("PostalCode", "postal_code"),
                ("CountryCode", "country_code"),
            ]:
                require(values[name] == source[key], "Product value changed.")
            for name, key in [
                ("ManufacturerName", "manufacturer_en"),
                ("CityName", "city_en"),
                ("TypeNameOfProduct", "product_name_en"),
            ]:
                require(
                    {"language": "en", "text": source[key]} in values[name],
                    "Language or text changed.",
                )
            files = {part.path: digest(part.content) for part in product.parts}
            require(
                files == plan["parts"] and len(product.parts) == len(files),
                "Package attachment changed.",
            )
            for name, key in [
                ("CompanyLogo", "logo"),
                ("MarkingFile", "marking_image"),
            ]:
                require(
                    values[name] == "/aasx/files/" + source[key],
                    "Attachment points to the wrong product file.",
                )
            attachments += len(files)
            result["sha256"] = digest(data)
    sequence = [r["row"] for r in records]
    return {
        "zipSha256": digest(raw),
        "rowCount": len(records),
        "verified": sum("sha256" in r for r in records),
        "filesVerified": attachments,
        "sourceOrder": sequence == sorted(sequence),
        "rows": sorted(records, key=lambda r: r["row"]),
    }


if __name__ == "__main__":
    print(json.dumps(verify(json.load(sys.stdin))))
