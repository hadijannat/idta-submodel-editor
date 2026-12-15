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
    concepts = {
        concept: i
        for i, child in enumerate(plan["children"])
        for concept in child.get("matchConcepts", ())
    }
    semantic_bindings = [
        (i, child["element"]["semanticId"])
        for i, child in enumerate(plan["children"])
        if child.get("numbered")
        or child["element"].get("idShort") in plan.get("requireAny", ())
    ]
    for pos, row in enumerate(rows):
        name = row.get("idShort", "")
        index = exact.get(name)
        if index is None and concepts:
            keys = row.get("semanticId", {}).get("keys", [])
            if len(keys) == 1:
                index = concepts.get(keys[0]["value"])
        if index is None:
            index = next((i for i, regex in repeated if regex.fullmatch(name)), None)
        if index is None:
            index = next(
                (i for i, ref in semantic_bindings if ref == row.get("semanticId")),
                None,
            )
        if index is not None:
            matches[index].append(pos)
    yield from zip(plan["children"], matches, strict=True)


def _members(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
    if plan["element"]["modelType"] == LIST:
        yield plan["children"][0], list(range(len(rows)))
    else:
        yield from _named_children(plan, rows)


def _nonblank(value: str) -> bool:
    # JS trim() includes the byte order mark often pasted from spreadsheets.
    # Check presence without changing a supplier's text or identifier.
    return re.search(r"[^\s\ufeff]", value) is not None


def _complete_path(ref: dict) -> bool:
    return bool(ref.get("keys")) and all(_nonblank(key["value"]) for key in ref["keys"])


def populated(row: dict) -> bool:
    kind = row["modelType"]
    if kind == "Capability":
        # The declaration itself is the capability. No scalar is defined.
        return True
    if kind == "Entity":
        ids = row.get("specificAssetIds", [])
        return (_nonblank(row.get("globalAssetId", "")) and not ids) or (
            not row.get("globalAssetId")
            and bool(ids)
            and all(_nonblank(a["name"]) and _nonblank(a["value"]) for a in ids)
        )
    if kind == "BasicEventElement":
        ref = row.get("observed", {})
        return bool(
            ref.get("type") == "ModelReference"
            and _complete_path(ref)
            and row.get("direction")
            and row.get("state")
        )
    if kind in {"ReferenceElement", "RelationshipElement"}:
        ends = ("value",) if kind == "ReferenceElement" else ("first", "second")
        return all(_complete_path(row.get(end, {})) for end in ends)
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
    # IDTA 02020 SM-CapabilityDescription-1 requires a list value type
    # even for multilingual text. The member itself has no valueType attribute.
    if kind != "MultiLanguageProperty":
        member["valueType"] = spec["valueTypeListElement"]
    return {**child, "element": spec, "children": [{"minimum": 1, "element": member}]}


def _valid_role(child: dict, row: dict) -> bool:
    """IDTA 02020 Table 8. An absent role means NotAssigned."""
    refs = {role["type"]: role["semanticId"] for role in child["roles"]}
    roles = [
        q
        for q in row.get("qualifiers", [])
        if q["type"] in refs or q.get("semanticId") in refs.values()
    ]
    return not roles or (
        len({q["type"] for q in roles}) == len(roles)
        and all(
            q["type"] in refs
            and q.get("semanticId") == refs[q["type"]]
            and q.get("kind") == "ValueQualifier"
            and q.get("valueType") == "xs:boolean"
            and q.get("value") in ("true", "1", "false", "0")
            for q in roles
        )
        and sum(q["value"] in ("true", "1") for q in roles) == 1
    )


def check_fields(plan: dict, current: dict, path: str) -> Iterator[tuple[str, str]]:
    """Check declared members, including repeats. Keep vendor extensions intact."""
    field = CHILDREN[current["modelType"]]
    rows = current.get(field, [])
    active: dict[str, str] = {}
    members = _members(plan, rows)
    if variants := plan.get("requireAny"):
        bound_rows = list(members)
        members = iter(bound_rows)
        present = {
            child["element"]["idShort"]: rows[indices[0]]
            for child, indices in bound_rows
            if indices
        }
        chosen = present.keys() & set(variants)
        if not chosen:
            yield f"Choose at least one of {', '.join(variants)}.", path
        elif (tag := plan.get("discriminator")) and not any(
            present.get(tag, {}).get("value") == name for name in chosen
        ):
            yield f"Match {tag} to the selected constraint.", f"{path}.{tag}"
    for child, indices in members:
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
            elif child.get("roles") and not _valid_role(child, row):
                yield f"Choose one boolean role for {name} or omit the role.", here
            # Omitting an optional choice is different from supplying a value
            # outside its code list, even when it contains only whitespace.
            elif (
                child.get("choices")
                and "value" in row
                and row["value"] not in child["choices"]
            ):
                yield f"Choose a listed value for {name}.", here
            elif not populated(row):
                if row["modelType"] == "RelationshipElement":
                    yield f"Enter both ends of {name} or remove the relationship.", here
                elif row["modelType"] == "ReferenceElement" and row.get("value"):
                    yield f"Complete each key for {name} or clear the reference.", here
                elif row["modelType"] == "BasicEventElement":
                    yield (
                        f"Enter the observed model path, direction and state for {name}.",
                        here,
                    )
                elif (
                    child["minimum"]
                    or current["modelType"] == LIST
                    or name in plan.get("requireAny", ())
                ):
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
            elif "valueId" in row and child.get("valuePairs"):
                if not any(
                    p["value"] == row["value"] and p["valueId"] == row["valueId"]
                    for p in child["valuePairs"]
                ):
                    yield f"Check the coded value reference for {name}.", here
