"""Read the bundled authoring plans. No paths or rules come from a submitted draft."""

from __future__ import annotations

import gzip
import json
import re
import zlib
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from . import releases
from .guide_bindings import (
    COLLECTION,
    LIST,
    bound_members,
    custom_scheme,
    cyclic_schemes,
    incomplete_protocol,
    named,
    populated,
    protocol_matches,
    same_target,
    scheme_paths,
)
from .guide_integers import excessive_digits, integer_length_hint, invalid_integer
from .safety import AML_TYPES, MAX_MODEL, digest, media_type, read_json

DIRECTORY = Path(__file__).with_name("resources") / "guides"
DIRECT_CAN_FIELDS = frozenset(
    {"canv_offset", "canv_length", "canv_valueOffset", "canv_enumeratedValues"}
)
CHILDREN = {
    "Submodel": "submodelElements",
    LIST: "value",
    COLLECTION: "value",
    "Entity": "statements",
}


# Retain only the identity of staged guides. They must take part in
# disambiguation without becoming downloadable or loading a plan.
Identity = tuple[dict | None, str | None]


@lru_cache(maxsize=1)
def _index() -> tuple[dict[str, dict], dict[str, tuple[Identity, ...]]]:
    try:
        entries = read_json((DIRECTORY / "index.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise releases.ReleaseMismatch("The guide index cannot be read.") from exc
    allowed = releases.pins(releases.CURRENT)
    released = {k: v for k, v in entries.items() if k in allowed and "@" in k}
    staged: dict[str, list[Identity]] = {}
    for key, entry in entries.items():
        if key in released or not isinstance(entry, dict):
            continue
        semantic_id = entry.get("semanticId")
        if isinstance(semantic_id, str) and semantic_id:
            staged.setdefault(semantic_id, []).append(
                (entry.get("reference"), entry.get("templateId"))
            )
    return released, {key: tuple(group) for key, group in staged.items()}


def summaries() -> dict[str, dict]:
    return _index()[0]


def staged_identities(semantic_id: str) -> tuple[Identity, ...]:
    return _index()[1].get(semantic_id, ())


@lru_cache(maxsize=8)
def plan_bytes(code: str) -> bytes:
    # Only the bundled registry can select a file. The API never accepts a path.
    meta = summaries()[code]
    releases.check_plan(code, meta, releases.pins(releases.CURRENT))
    try:
        with gzip.open(DIRECTORY / (code + ".json.gz")) as stream:
            raw = stream.read(MAX_MODEL + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise releases.PlanUnavailable(
            code, "The installed guide cannot be read."
        ) from exc
    if len(raw) > MAX_MODEL or digest(raw) != meta["planSha256"]:
        raise releases.PlanUnavailable(
            code, "The installed guide does not match the release index."
        )
    return raw


@lru_cache(maxsize=8)
def guide(code: str) -> dict:
    return json.loads(plan_bytes(code))


def typed_list(child: dict, row: dict) -> dict | None:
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
        if q["type"] in refs
        or any(same_target(q.get("semanticId"), ref) for ref in refs.values())
    ]
    return not roles or (
        len({q["type"] for q in roles}) == len(roles)
        and all(
            q["type"] in refs
            and same_target(q.get("semanticId"), refs[q["type"]])
            and q.get("kind") == "ValueQualifier"
            and q.get("valueType") == "xs:boolean"
            and q.get("value") in ("true", "1", "false", "0")
            for q in roles
        )
        and sum(q["value"] in ("true", "1") for q in roles) == 1
    )


def numeric(value: str) -> Decimal | None:
    """Parse a finite lexical number without rounding or normalizing the input."""
    if not re.fullmatch(
        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value
    ):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def non_negative(value: str) -> bool:
    number = numeric(value)
    return number is not None and number >= 0


def can_identifier(value: str) -> bool:
    return (
        re.fullmatch(
            r"(?:can://)?0x(?:[01][0-9a-f]{7}|[0-9a-f]{1,7})", value, re.IGNORECASE
        )
        is not None
    )


def matches_spec(spec: dict, row: dict, *, parent: dict | None = None) -> bool:
    # AASd-115 applies only to a direct list member that omits its semantic ID.
    # Compare against the submitted list, never a guide default or a grandparent.
    if "semanticId" in spec and "semanticId" not in row:
        if (
            parent is None
            or parent.get("modelType") != LIST
            or parent.get("typeValueListElement") != row.get("modelType")
        ):
            return False
        if row.get("modelType") in ("Property", "Range") and (
            "valueType" not in row
            or row["valueType"] != parent.get("valueTypeListElement")
        ):
            return False
        row = {**row, "semanticId": parent.get("semanticIdListElement")}
    return all(
        key not in spec or spec[key] == row.get(key)
        for key in (
            "modelType",
            "entityType",
            "valueType",
            "typeValueListElement",
            "valueTypeListElement",
        )
    ) and all(
        key not in spec or same_target(row.get(key), spec[key])
        for key in ("semanticId", "semanticIdListElement")
    )


def check_fields(
    plan: dict,
    current: dict,
    path: str,
    *,
    schemes: dict[str, dict] | None = None,
    combination: str | None = None,
) -> Iterator[tuple[str, str]]:
    """Check declared members, including repeats. Keep vendor extensions intact."""
    field = CHILDREN[current["modelType"]]
    rows = current.get(field, [])
    active: dict[str, str] = {}
    members = bound_members(plan, rows)
    selected_schemes: set[str] = set()
    if plan.get("schemes") and cyclic_schemes(rows, schemes or {}):
        yield "Remove the cycle between security schemes on this interface.", path
    if plan.get("canForm"):
        fields = {e.get("idShort"): e for e in rows}
        direct = fields.keys() & DIRECT_CAN_FIELDS
        if direct and "canv_payloadMapping" in fields:
            yield "Use a CAN payload mapping or direct CAN fields, not both.", path
        elif direct and not all(
            fields.get(name, {}).get("modelType") == "Property"
            and populated(fields[name])
            for name in ("canv_offset", "canv_length")
        ):
            yield "Specify both CAN offset and length for a direct mapping.", path
    if plan.get("combination"):
        combination = current.get("idShort")
    if names := plan.get("requiredNames"):
        labels = [named(row, "variableName").get("value") for row in rows]
        assigned = [
            label for label in labels if isinstance(label, str) and label.strip()
        ]
        missing = [name for name in names if name not in assigned]
        if missing:
            yield f"Add the calendar variables {', '.join(missing)}.", path
        if len(set(assigned)) != len(assigned):
            yield "Use each calendar variable name only once.", path
    if current["modelType"] == LIST and len(plan["children"]) > 1:
        bound_rows = list(members)
        members = iter(bound_rows)
        if sum(len(positions) for _, positions in bound_rows) != len(rows):
            yield "Each AutomationML row needs exactly one recognised attribute.", path
    if variants := plan.get("requireAny"):
        bound_rows = list(members)
        members = iter(bound_rows)
        present = {
            child["element"]["idShort"]: rows[indices[0]]
            for child, indices in bound_rows
            if indices
        }
        chosen = present.keys() & set(variants)
        has_custom = False
        if plan.get("schemes") or plan.get("protocols"):
            known = {i for _, indices in bound_rows for i in indices}
            for i, entry in enumerate(rows):
                if i in known:
                    continue
                if plan.get("protocols"):
                    if incomplete_protocol(plan, entry):
                        yield (
                            "Check the interface semantic ID and protocol binding.",
                            f"{path}.{field}[{i}]",
                        )
                elif custom_scheme(entry, plan):
                    has_custom = True
                else:
                    yield (
                        "Check the semantic ID and required scheme property of this custom definition.",
                        f"{path}.{field}[{i}]",
                    )
        if not chosen and not has_custom:
            yield f"Choose at least one of {', '.join(variants)}.", path
        elif (tag := plan.get("discriminator")) and not any(
            present.get(tag, {}).get("value") == name for name in chosen
        ):
            yield f"Match {tag} to the selected constraint.", f"{path}.{tag}"
    for child, indices in members:
        spec = child["element"]
        name = spec.get("idShort", child.get("memberKey", "list item"))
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
            bound = typed_list(child, row) if child.get("itemTypes") else child
            if bound is None:
                yield f"Choose a supported list item type for {name}.", here
                continue
            spec = bound["element"]
            if not matches_spec(spec, row, parent=current):
                yield f"Check the type and semantic reference for {name}.", here
            elif child.get("protocol") and (
                not protocol_matches(child, row)
                or any(
                    sibling is not child and protocol_matches(sibling, row)
                    for sibling in plan["children"]
                )
            ):
                yield f"Check the protocol binding for {name}.", here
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
                yield from check_fields(
                    bound,
                    row,
                    here,
                    schemes=scheme_paths(current, row)
                    if child.get("protocol")
                    else schemes,
                    combination=combination,
                )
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
            elif invalid_key := invalid_integer(row):
                yield (
                    integer_length_hint(name)
                    if excessive_digits(row, invalid_key)
                    else f"Enter a whole number of type {spec['valueType']} for {name}.",
                    f"{here}.{invalid_key}",
                )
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
            elif child.get("schemeReference"):
                reference = row["value"]
                target = reference["keys"][-1]["value"]
                if (
                    not schemes
                    or target == combination
                    or target not in schemes
                    or not same_target(reference, schemes[target])
                ):
                    yield "Select a different scheme defined on this interface.", here
                elif target in selected_schemes:
                    yield "Reference each scheme only once in this list.", here
                selected_schemes.add(target)
            elif (
                child.get("requiredMedia")
                and media_type(row.get("contentType", "")) != child["requiredMedia"]
            ):
                yield f"Supply a {child['requiredMedia']} file for {name}.", here
            elif (
                child.get("plantFile")
                and row.get("contentType")
                and media_type(row["contentType"]) not in AML_TYPES
            ):
                yield "Check the declared media type of the AutomationML project.", here
            elif child.get("nonNegative") and not non_negative(row["value"]):
                yield f"Enter a non-negative number for {name}.", here
            elif child.get("canIdentifier") and not can_identifier(row["value"]):
                yield (
                    "Enter a hexadecimal CAN identifier from 0x00000000 to 0x1fffffff.",
                    here,
                )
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
