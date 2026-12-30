"""Match submitted AAS elements to declared fields and resolve local scheme references."""

from __future__ import annotations

import re
from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter

LIST = "SubmodelElementList"
COLLECTION = "SubmodelElementCollection"
_PCN_MANUFACTURER = {
    "type": "ExternalReference",
    "keys": [
        {
            "type": "GlobalReference",
            "value": "0173-1#02-ABI295#003/0173-1#01-AHE584#003",
        }
    ],
}


def same_target(actual: dict | None, expected: dict) -> bool:
    """Match a field binding by reference type and ordered keys.

    Keep optional referredSemanticId metadata on the model. It is not a
    protocol selector and must never suppress checks on the target.
    """
    return (
        actual is not None
        and actual.get("type") == expected["type"]
        and bool(expected["keys"])
        and actual.get("keys") == expected["keys"]
    )


def protocol_matches(plan: dict, row: dict) -> bool:
    # Each protocol in an AID release has the same semanticId. Only the
    # binding URI distinguishes them. Extra semantic references are permitted.
    binding = plan["element"]["supplementalSemanticIds"][0]
    return any(
        same_target(ref, binding) for ref in row.get("supplementalSemanticIds", [])
    )


def incomplete_protocol(plan: dict, row: dict) -> bool:
    """Check unmatched 02017 rows without treating a vendor URI as a known protocol."""
    fields = plan["children"]
    if any(protocol_matches(field, row) for field in fields):
        # A known protocol URI was supplied without its interface semantic ID.
        return True
    example = fields[0]["element"]
    if not same_target(row.get("semanticId"), example["semanticId"]):
        return False
    # The WoT term shared by all examples does not identify a protocol.
    common = example["supplementalSemanticIds"][1:]
    return row.get("modelType") != COLLECTION or not any(
        _complete_path(ref) and not any(same_target(ref, base) for base in common)
        for ref in row.get("supplementalSemanticIds", [])
    )


def _classic_repeat(
    name: str, exact: dict[str, int], children: list[dict]
) -> int | None:
    """Recognize the two-digit counters emitted by Classic, including overflow."""
    # The first member keeps its source name (e.g. Run__00__ or CapabilitySet).
    # Classic repeats items within a list, never the list container itself.
    if not name.endswith("__"):
        return None
    match = re.fullmatch(r"(.+)__(?:0[1-9]|[1-9][0-9]+)__", name)
    if not match or match[1].endswith("__00__"):
        return None
    base = match[1]
    for key in (base, base + "__00__"):
        i = exact.get(key)
        if i is not None:
            field = children[i]
            if (
                "stem" in field
                and not field.get("numbered")
                and field.get("maximum") != 1
                and field["element"].get("modelType") != LIST
            ):
                return i
    return None


def _named_children(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
    """Bind each member once. The plan determines how a member is identified."""
    exact = {child["element"]["idShort"]: i for i, child in enumerate(plan["children"])}
    # The 02036 guide shortens two fixed names from the published template.
    # Bind the original spellings too, preserving the submitted names and indices.
    parent = plan["element"]
    if parent.get("idShort") == "Manufacturer" and same_target(
        parent.get("semanticId"), _PCN_MANUFACTURER
    ):
        for suffix in ("0", "1"):
            name = f"PhysicalAddress{suffix}"
            if name in exact:
                exact.setdefault(f"PhysicalAddress__{suffix}__", exact[name])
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
        if plan.get("schemes") or plan.get("protocols"):
            # IDTA 02017 Tables 2–3 and endpoint note 2 allow arbitrary
            # interface and scheme names. Use concepts and protocol URIs.
            for i, ref in semantic_bindings:
                child = plan["children"][i]
                if same_target(row.get("semanticId"), ref) and (
                    not plan.get("protocols") or protocol_matches(child, row)
                ):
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
            index = _classic_repeat(name, exact, plan["children"])
        if index is None:
            index = next(
                (
                    i
                    for i, ref in semantic_bindings
                    if same_target(row.get("semanticId"), ref)
                ),
                None,
            )
        if index is not None:
            matches[index].append(pos)
    yield from zip(plan["children"], matches, strict=True)


def bound_members(plan: dict, rows: list) -> Iterator[tuple[dict, list[int]]]:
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


def named(row: dict, name: str) -> dict:
    if row.get("modelType") != COLLECTION:
        return {}
    return next(
        (child for child in row.get("value", []) if child.get("idShort") == name), {}
    )


def custom_scheme(entry: dict, plan: dict) -> bool:
    """02017 endpoint note 2 permits application-specific mechanisms.

    The common scheme property is still mandatory. A new semantic ID cannot
    substitute for the declared constraints of a built-in mechanism.
    """
    scheme = named(entry, "scheme")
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
    return same_target(
        scheme.get("semanticId"), mechanisms[0]["element"]["semanticId"]
    ) and all(scheme["value"] not in field["choices"] for field in mechanisms)


def scheme_paths(sm: dict, interface: dict) -> dict[str, dict]:
    definitions = named(named(interface, "EndpointMetadata"), "securityDefinitions")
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
        and named(entry, "scheme").get("modelType") == "Property"
    }


def cyclic_schemes(rows: list, schemes: dict[str, dict]) -> bool:
    """Only edges resolving to this endpoint can form a local scheme cycle."""
    graph: TopologicalSorter[str] = TopologicalSorter()
    for entry in rows:
        name = entry.get("idShort")
        if not name:
            # Unnamed extensions cannot be a target of a model reference.
            continue
        for option in ("allOf", "oneOf"):
            links = named(entry, option)
            if links.get("modelType") != LIST:
                continue
            for ref in links.get("value", []):
                if ref["modelType"] != "ReferenceElement" or not populated(ref):
                    continue
                target = ref["value"]["keys"][-1]["value"]
                # A vendor extension may use a global or foreign path ending
                # with the same name as a local definition.
                if target in schemes and same_target(ref["value"], schemes[target]):
                    graph.add(name, target)
    try:
        graph.prepare()
        return False
    except CycleError:
        return True
