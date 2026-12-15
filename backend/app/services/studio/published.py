"""Read the bundled authoring plans. No paths or rules come from a submitted draft."""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from .safety import AML_TYPES, MAX_MODEL, StudioError, digest, media_type, read_json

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


def _protocol_matches(plan: dict, row: dict) -> bool:
    # Each protocol in an AID release has the same semanticId. Only the
    # binding URI distinguishes them. Extra semantic references are permitted.
    return plan["element"]["supplementalSemanticIds"][0] in row.get(
        "supplementalSemanticIds", []
    )


def _named_children(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
    """Bind each member once. In IDTA 02017 a scheme name is just a reference target."""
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
        if plan.get("schemes"):
            # A supplier can call a nosec definition basic_sc or basic_sc_01.
            # Bind by the declared concept, then validate the scheme property.
            # Unrecognised concepts must go through the custom scheme checks.
            for i, ref in semantic_bindings:
                if ref == row.get("semanticId"):
                    matches[i].append(pos)
                    break
            continue
        index = exact.get(name)
        if index is None and concepts:
            keys = row.get("semanticId", {}).get("keys", [])
            if len(keys) == 1:
                index = concepts.get(keys[0]["value"])
        if index is None:
            index = next((i for i, regex in repeated if regex.fullmatch(name)), None)
        if index is None:
            index = next(
                (
                    i
                    for i, ref in semantic_bindings
                    if ref == row.get("semanticId")
                    and (
                        not plan.get("protocols")
                        or _protocol_matches(plan["children"][i], row)
                    )
                ),
                None,
            )
        if index is not None:
            matches[index].append(pos)
    yield from zip(plan["children"], matches, strict=True)


def _members(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
    if plan["element"]["modelType"] != LIST:
        yield from _named_children(plan, rows)
    elif len(plan["children"]) == 1:
        yield plan["children"][0], list(range(len(rows)))
    else:
        # Anonymous 02075 members are identified by their property, independent
        # of position. A row containing two known properties cannot satisfy both.
        matched: dict[str, list[int]] = {c["memberKey"]: [] for c in plan["children"]}
        for pos, row in enumerate(rows):
            if row["modelType"] != COLLECTION:
                continue
            keys = [
                v.get("idShort")
                for v in row.get("value", [])
                if v.get("idShort") in matched
            ]
            if len(keys) == 1:
                matched[keys[0]].append(pos)
        for child in plan["children"]:
            yield child, matched[child["memberKey"]]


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
        return any(_nonblank(item["text"]) for item in row.get("value", []))
    return _nonblank(row.get("value", ""))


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


def _named(row: dict, name: str) -> dict:
    if row.get("modelType") != COLLECTION:
        return {}
    return next(
        (child for child in row.get("value", []) if child.get("idShort") == name), {}
    )


def _custom_scheme(entry: dict, plan: dict) -> bool:
    """02017 endpoint note 2 permits application-specific mechanisms.

    The common scheme property is still mandatory. A new semantic ID cannot
    substitute for the declared constraints of a built-in mechanism.
    """
    scheme = _named(entry, "scheme")
    if (
        entry.get("modelType") != COLLECTION
        or not entry.get("idShort")
        or not _complete_path(entry.get("semanticId", {}))
        or scheme.get("modelType") != "Property"
        or scheme.get("valueType") != "xs:string"
        or not populated(scheme)
    ):
        return False
    mechanisms = [
        field
        for child in plan["children"]
        for field in child["children"]
        if field["element"]["idShort"] == "scheme"
    ]
    return scheme.get("semanticId") == mechanisms[0]["element"]["semanticId"] and all(
        scheme["value"] not in field["choices"] for field in mechanisms
    )


def _scheme_paths(sm: dict, interface: dict) -> dict[str, dict]:
    definitions = _named(_named(interface, "EndpointMetadata"), "securityDefinitions")
    if definitions.get("modelType") != COLLECTION:
        return {}
    prefix = [
        {"type": "Submodel", "value": sm["id"]},
        {"type": COLLECTION, "value": interface.get("idShort", "")},
        {"type": COLLECTION, "value": "EndpointMetadata"},
        {"type": COLLECTION, "value": "securityDefinitions"},
    ]
    return {
        name: {
            "type": "ModelReference",
            "keys": [*prefix, {"type": COLLECTION, "value": name}],
        }
        for entry in definitions.get("value", [])
        if (name := entry.get("idShort"))
        and entry.get("semanticId")
        and _named(entry, "scheme").get("modelType") == "Property"
    }


def _cyclic_schemes(rows: list) -> bool:
    """An indirect cycle cannot describe a usable combination of schemes."""
    graph: TopologicalSorter[str] = TopologicalSorter()
    for entry in rows:
        name = entry.get("idShort")
        if not name:
            # Unnamed extensions cannot be a target of a model reference.
            continue
        for option in ("allOf", "oneOf"):
            links = _named(entry, option)
            if links.get("modelType") != LIST:
                continue
            for ref in links.get("value", []):
                if ref["modelType"] == "ReferenceElement" and populated(ref):
                    graph.add(name, ref["value"]["keys"][-1]["value"])
    try:
        graph.prepare()
        return False
    except CycleError:
        return True


def _non_negative(value: str) -> bool:
    if not re.fullmatch(
        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value
    ):
        return False
    try:
        # Unrounded sign even for negative values below floating point precision.
        number = Decimal(value)
        return number.is_finite() and number >= 0
    except InvalidOperation:
        return False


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
    members = _members(plan, rows)
    selected_schemes: set[str] = set()
    if plan.get("schemes") and _cyclic_schemes(rows):
        yield "Remove the cycle between security schemes on this interface.", path
    if plan.get("canForm"):
        fields = {e.get("idShort"): e for e in rows}
        direct = fields.keys() & {
            "canv_offset",
            "canv_length",
            "canv_valueOffset",
            "canv_enumeratedValues",
        }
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
        labels = [_named(row, "variableName").get("value") for row in rows]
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
        if plan.get("schemes"):
            known = {i for _, indices in bound_rows for i in indices}
            for i, entry in enumerate(rows):
                if i in known:
                    continue
                if _custom_scheme(entry, plan):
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
            elif child.get("protocol") and (
                not _protocol_matches(child, row)
                or any(
                    sibling is not child and _protocol_matches(sibling, row)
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
                    schemes=_scheme_paths(current, row)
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
                    or any(
                        reference[key] != schemes[target][key]
                        for key in ("type", "keys")
                    )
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
            elif child.get("nonNegative") and not _non_negative(row["value"]):
                yield f"Enter a non-negative number for {name}.", here
            elif child.get("canIdentifier") and not re.fullmatch(
                r"(?:can://)?0x(?:[01][0-9a-f]{7}|[0-9a-f]{1,7})",
                row["value"],
                re.IGNORECASE,
            ):
                yield (
                    "Enter a hexadecimal CAN identifier from 0x00000000 to 0x1fffffff.",
                    here,
                )
            elif bounds := child.get("bounds"):
                low, high = bounds
                if spec.get("valueType") in (
                    "xs:nonNegativeInteger",
                    "xs:unsignedShort",
                ) and not re.fullmatch(r"[+-]?[0-9]+", row["value"]):
                    yield f"Enter a whole number for {name}.", here
                    continue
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
