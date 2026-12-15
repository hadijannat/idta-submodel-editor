"""Read the bundled authoring plans. No paths or rules come from a submitted draft."""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from .safety import MAX_MODEL, StudioError, digest, read_json

DIRECTORY = Path(__file__).with_name("resources") / "guides"
LIST = "SubmodelElementList"
COLLECTION = "SubmodelElementCollection"
CHILDREN = {
    "Submodel": "submodelElements",
    LIST: "value",
    COLLECTION: "value",
    "Entity": "statements",
}


@lru_cache(maxsize=1)
def summaries() -> dict[str, dict]:
    return read_json((DIRECTORY / "index.json").read_bytes())


@lru_cache(maxsize=8)
def plan_bytes(code: str) -> bytes:
    # Only the bundled registry can select a file. The API never accepts a path.
    meta = summaries()[code]
    with gzip.open(DIRECTORY / (meta["key"] + ".json.gz")) as stream:
        raw = stream.read(MAX_MODEL + 1)
    if len(raw) > MAX_MODEL or digest(raw) != meta["planSha256"]:
        raise StudioError("The installed guide does not match the release index.")
    return raw


@lru_cache(maxsize=8)
def guide(code: str) -> dict:
    return json.loads(plan_bytes(code))


def _named_children(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
    """Bind each member once within its own namespace. Exact names take precedence."""
    exact = {child["element"]["idShort"]: i for i, child in enumerate(plan["children"])}
    matches: list[list[int]] = [[] for _ in plan["children"]]
    repeated = [
        (i, re.compile(re.escape(child["stem"]) + r"[0-9]+"))
        for i, child in enumerate(plan["children"])
        if "stem" in child
    ]
    for pos, row in enumerate(rows):
        name = row.get("idShort", "")
        index = exact.get(name)
        if index is None:
            index = next((i for i, regex in repeated if regex.fullmatch(name)), None)
        if index is not None:
            matches[index].append(pos)
    yield from zip(plan["children"], matches, strict=True)


def _members(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
    if plan["element"]["modelType"] == LIST:
        yield plan["children"][0], list(range(len(rows)))
    else:
        yield from _named_children(plan, rows)


def populated(row: dict) -> bool:
    kind = row["modelType"]
    if kind == "Capability":
        # The declaration itself is the capability. No scalar is defined.
        return True
    if kind == "Entity":
        ids = row.get("specificAssetIds", [])
        return (bool(row.get("globalAssetId", "").strip()) and not ids) or (
            not row.get("globalAssetId")
            and bool(ids)
            and all(a["name"].strip() and a["value"].strip() for a in ids)
        )
    if kind == "BasicEventElement":
        ref = row.get("observed", {})
        return bool(
            ref.get("type") == "ModelReference"
            and ref.get("keys")
            and row.get("direction")
            and row.get("state")
        )
    if kind in {"ReferenceElement", "RelationshipElement"}:
        ends = ("value",) if kind == "ReferenceElement" else ("first", "second")
        return all(
            bool(row.get(end, {}).get("keys"))
            and all(key["value"].strip() for key in row[end]["keys"])
            for end in ends
        )
    if row["modelType"] == "Range":
        return bool(row.get("min") or row.get("max"))
    if row["modelType"] == "MultiLanguageProperty":
        return any(item["text"].strip() for item in row.get("value", []))
    return bool(row.get("value", "").strip())


def _typed_list(child: dict, row: dict) -> dict | None:
    """Specialise a flat capability property list without mutating its plan."""
    kind = row.get("typeValueListElement")
    if kind not in child["itemTypes"]:
        return None
    spec = {**child["element"], "typeValueListElement": kind}
    member = {"modelType": kind}
    if kind == "MultiLanguageProperty":
        spec.pop("valueTypeListElement", None)
        if "valueTypeListElement" in row:
            return None
    else:
        member["valueType"] = spec["valueTypeListElement"]
    return {**child, "element": spec, "children": [{"minimum": 1, "element": member}]}


def check_fields(plan: dict, current: dict, path: str) -> Iterator[tuple[str, str]]:
    """Check declared members, including repeats. Keep vendor extensions intact."""
    field = CHILDREN[current["modelType"]]
    rows = current.get(field, [])
    active: dict[str, str] = {}
    for child, indices in _members(plan, rows):
        spec = child["element"]
        name = spec.get("idShort", "list item")
        if indices and (group := child.get("exclusive")):
            if group in active:
                yield (
                    f"Choose only one of {active[group]} and {name}.",
                    f"{path}.{field}[{indices[0]}]",
                )
            else:
                active[group] = name
        if len(indices) < child["minimum"]:
            yield f"Add {name} (minimum {child['minimum']}).", f"{path}.{name}"
        if len(indices) > child.get("maximum", len(indices)):
            yield f"Check the number of entries for {name}.", path
        for i in indices:
            row = rows[i]
            here = f"{path}.{field}[{i}]"
            if child.get("unavailable"):
                yield (
                    f"Omit {name}. Its numeric type conflicts with the published text values.",
                    here,
                )
                continue
            if child.get("numbered") and not re.fullmatch(
                r"Policy[0-9]{2,3}", row.get("idShort", "")
            ):
                yield "Use Policy followed by two or three digits.", here
            bound = _typed_list(child, row) if child.get("itemTypes") else child
            if bound is None:
                yield f"Choose a supported list item type for {name}.", here
                continue
            spec = bound["element"]
            if any(
                key in spec and spec[key] != row.get(key)
                for key in (
                    "modelType",
                    "entityType",
                    "semanticId",
                    "valueType",
                    "typeValueListElement",
                    "valueTypeListElement",
                    "semanticIdListElement",
                )
            ):
                yield f"Check the type and semantic reference for {name}.", here
            elif row["modelType"] == LIST and row.get(
                "orderRelevant", True
            ) != spec.get("orderRelevant", True):
                # IDTA 01001 v3.1.2 SubmodelElementList defaults to True.
                yield (
                    f"Check orderRelevant for {name} against the published list.",
                    here,
                )
            elif row["modelType"] in CHILDREN:
                if row.get("entityType") == "SelfManagedEntity" and not populated(row):
                    yield f"Enter the asset identity for {name}.", here
                yield from check_fields(bound, row, here)
            elif not populated(row):
                if row["modelType"] == "RelationshipElement":
                    yield f"Enter both ends of {name} or remove the relationship.", here
                elif row["modelType"] == "BasicEventElement":
                    yield (
                        f"Enter the observed model path, direction and state for {name}.",
                        here,
                    )
                elif child["minimum"] or current["modelType"] == LIST:
                    yield f"Enter {name}.", here
            elif bounds := child.get("bounds"):
                low, high = bounds
                try:
                    value = Decimal(row["value"])
                    within = value.is_finite() and low <= value <= high
                except InvalidOperation:
                    within = False
                if not within:
                    yield f"Enter {name} between {low} and {high}, inclusive.", here
            elif child.get("choices") and row["value"] not in child["choices"]:
                yield f"Choose a listed value for {name}.", here
            elif "valueId" in row and child.get("valuePairs"):
                if not any(
                    p["value"] == row["value"] and p["valueId"] == row["valueId"]
                    for p in child["valuePairs"]
                ):
                    yield f"Check the coded value reference for {name}.", here
