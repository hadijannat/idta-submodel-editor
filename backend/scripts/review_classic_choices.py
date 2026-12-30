# SPDX-License-Identifier: MPL-2.0
"""Check a Classic concept receipt against a pinned source and a local download.

This is a digest comparison, separate from the six whole-source round trips.
It cannot establish who reviewed the choices or whether the buyer accepts them.
No network, modelling service or pilot records are needed.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from app.services.studio.package import unpack
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from scripts.build_studio_catalogue import OUTPUT, UPSTREAM
from scripts.classic_readback import canonical, read_output, read_source, sha

_MAX_FILE = 64 * 1024 * 1024
_MAX_RECEIPT = 256 * 1024
_MODEL_PARTS = {"aasx/data.json": "aasx", "aasx/data.xml": "aasx-xml"}


def _unique(items: list[tuple[str, object]]) -> dict:
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate JSON fields prevent a reliable comparison.")
    return obj


def _invalid_number(_text: str) -> None:
    raise ValueError("Non-finite numbers are not supported.")


def _document(data: bytes) -> dict:
    doc = json.loads(
        data.decode("utf-8-sig"),
        object_pairs_hook=_unique,
        parse_constant=_invalid_number,
    )
    if not isinstance(doc, dict):
        raise ValueError("Expected a JSON object.")
    return doc


def published_pins() -> dict[str, str]:
    """Only pass verified upstream bytes to the corpus XML reader."""
    catalogue = json.loads(OUTPUT.read_bytes())
    if catalogue["commit"] != UPSTREAM:
        raise ValueError("The catalogue does not match the upstream pin.")
    pins = {}
    for entry in catalogue["entries"]:
        if entry["status"] != "published":
            continue
        release = entry["releases"][0]
        (primary,) = (f for f in release["files"] if f["name"] == release["primary"])
        pins[primary["sha256"]] = entry["number"] + "@" + release["version"]
    return pins


def _inventory(document: dict) -> list[tuple[str, str]]:
    definitions = document.get("conceptDescriptions")
    if not isinstance(definitions, list) or not definitions:
        raise ValueError("Expected a non-empty inventory of concept descriptions.")
    result = []
    for definition in definitions:
        if (
            not isinstance(definition, dict)
            or definition.get("modelType") != "ConceptDescription"
            or not isinstance(definition.get("id"), str)
            or not definition["id"]
        ):
            raise ValueError("Malformed concept description.")
        result.append(
            (sha(definition["id"].encode("utf-8")), sha(canonical(definition)))
        )
    return result


def compare_choices(source: dict, output: dict, source_sha: str, receipt: dict) -> dict:
    """Derive every candidate from raw source occurrences, independent of the UI."""
    if (
        set(receipt) != {"schema", "templateSha256", "selections"}
        or receipt["schema"] != "classic-concept-receipt/v1"
        or receipt["templateSha256"] != source_sha
        or not isinstance(receipt["selections"], dict)
    ):
        raise ValueError("Check the receipt format and the original template digest.")
    selected = receipt["selections"]
    occurrences = _inventory(source)
    variants: dict[str, set[str]] = defaultdict(set)
    for key, digest in occurrences:
        variants[key].add(digest)
    conflicts = {key for key, options in variants.items() if len(options) > 1}
    if (
        not conflicts
        or set(selected) != conflicts
        or any(
            not isinstance(value, str) or value not in variants[key]
            for key, value in selected.items()
        )
    ):
        raise ValueError(
            "Supply exactly one original definition for each conflicting ID."
        )
    expected = {
        (key, selected[key] if key in conflicts else next(iter(options)))
        for key, options in variants.items()
    }
    # Keep multiplicity. A second delivery of an approved definition is also an error.
    if Counter(_inventory(output)) != Counter(expected):
        raise ValueError(
            "The delivered concepts do not exactly match the recorded choices."
        )
    seen = set()
    accounting = []
    for pair in occurrences:
        if pair in seen:
            accounting.append("repeat")
        elif pair in expected:
            accounting.append("delivered")
        else:
            accounting.append("unselected")
        seen.add(pair)
    return {
        "sourceOccurrences": len(occurrences),
        "delivered": len(expected),
        "conflicts": len(conflicts),
        "distinctAlternatives": accounting.count("unselected"),
        "repeatOccurrences": accounting.count("repeat"),
        "occurrences": [
            {"idSha256": key, "definitionSha256": value} for key, value in occurrences
        ],
        "accounting": accounting,
    }


def read_export(data: bytes) -> tuple[str, dict]:
    """Inspect just the generated model. Never extract or execute attachments."""
    if not data or len(data) > _MAX_FILE:
        raise ValueError("Empty or oversized download.")
    fmt = "json"
    raw = data
    if data.startswith(b"PK"):
        try:
            # Follow package relationships first. An unused model with the
            # expected filename must never prove the receiver's inventory.
            raw, encoding, _, warnings = unpack(data)
            fmt = "aasx-xml" if encoding == "xml" else "aasx"
            with ZipFile(BytesIO(data)) as archive:
                models = [
                    part
                    for part in archive.namelist()
                    if part.casefold() in _MODEL_PARTS
                ]
                if warnings or len(models) != 1 or _MODEL_PARTS.get(models[0]) != fmt:
                    raise ValueError("Expected one unambiguous Classic model part.")
                if archive.read(models[0]) != raw:
                    raise ValueError(
                        "The related model differs from the generated part."
                    )
        except (
            BadZipFile,
            ValueError,
            KeyError,
            NotImplementedError,
            RuntimeError,
        ) as exc:
            raise ValueError("Cannot verify the Classic model part.") from exc
    if fmt == "aasx-xml":
        ElementTree.fromstring(raw, forbid_dtd=True)
    else:
        _document(raw)
    document, issues, _ = read_output(data, fmt)
    if issues or not document.get("conceptDescriptions"):
        raise ValueError("The model failed AAS 3.1 checks or contains no definitions.")
    return fmt, document


def review(source: bytes, receipt: bytes, artifact: bytes) -> dict:
    source_sha = sha(source)
    line = published_pins().get(source_sha)
    if not line:
        raise ValueError("Use the original AASX from the pinned published catalogue.")
    if not receipt or len(receipt) > _MAX_RECEIPT:
        raise ValueError("Empty or oversized concept receipt.")
    choices = _document(receipt)
    original, _, issues, _ = read_source(source)
    if issues:
        raise ValueError("The source model needs review before comparing concepts.")
    fmt, delivered = read_export(artifact)
    return {
        "schema": "classic-concept-comparison/v1",
        "scope": "Concept inventory only. No package, identity or buyer approval.",
        "line": line,
        "upstream": UPSTREAM,
        "templateSha256": source_sha,
        "receiptSha256": sha(receipt),
        "artifactSha256": sha(artifact),
        "format": fmt,
        **compare_choices(original, delivered, source_sha, choices),
    }


def _read(path: Path, limit: int) -> bytes:
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Expected a local file within the size limit.")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--export", type=Path, required=True)
    args = parser.parse_args()
    try:
        proof = review(
            _read(args.source, _MAX_FILE),
            _read(args.receipt, _MAX_RECEIPT),
            _read(args.export, _MAX_FILE),
        )
    except (
        OSError,
        ValueError,
        LookupError,
        TypeError,
        RecursionError,
        OverflowError,
        DefusedXmlException,
        ElementTree.ParseError,
    ):
        parser.exit(
            1, "Hold. Check the pinned source, receipt and exact exported model.\n"
        )
    print(json.dumps(proof, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
