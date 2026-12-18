# SPDX-License-Identifier: MPL-2.0
"""Field-level checks of a submodel against its quick start or released guide."""

from __future__ import annotations

import re
from itertools import islice
from typing import Iterator, NamedTuple

from . import published
from .model_data import field, issue, nodes, semantic
from .model_sources import has_guide, matches_source, quick_start, template_of

FIELD_NAMES = {
    "ManufacturerName": "manufacturer name",
    "PostalCode": "postal code",
    "CountryCode": "country code",
    "CityName": "city",
    "CompanyLogo": "company logo",
    "TypeNameOfProduct": "product name",
    "SerialNumber": "serial number",
    "UniqueProductIdentifier": "product link",
    "MarkingFile": "marking file",
    "TypeOfConformityRegulation": "marking description",
}


def present(el: dict) -> bool:
    value = el.get("value")
    if el.get("modelType") == "MultiLanguageProperty":
        return any(item["text"].strip() for item in value or [])
    if el.get("modelType") == "Range":
        return bool(el.get("min") or el.get("max"))
    if el.get("modelType") in {
        "RelationshipElement",
        "Capability",
        "BasicEventElement",
    }:
        return published.populated(el)
    if el.get("modelType") == "Entity":
        return bool(el.get("entityType") or el.get("statements"))
    return bool(value.strip()) if isinstance(value, str) else bool(value)


def _required(el: dict) -> bool:
    return any(
        q.get("type") == "SMT/Cardinality" and q.get("value") in {"One", "OneToMany"}
        for q in el.get("qualifiers", [])
    )


def excessive_duration_precision(value: str) -> bool:
    """IDTA 02066 Table 1 limits fractional seconds beyond xs:duration."""
    return re.search(r"\.[0-9]{13,}S$", value) is not None


def _compare_fields(
    expected: list, actual: list, prefix: str, is_list: bool = False, *, number: str
) -> Iterator[dict]:
    if is_list and expected:
        # A list template gives one example of its element type, not a fixed item count.
        pairs = [
            (expected[0], row, f"{prefix}[{index}]") for index, row in enumerate(actual)
        ]
    else:
        lookup = {item.get("idShort"): item for item in actual}
        pairs = [
            (el, lookup.get(el.get("idShort")), f"{prefix}.{el.get('idShort')}")
            for el in expected
        ]
    for el, value, path in pairs:
        name = el.get("idShort") or prefix.split(".")[-1]
        label = FIELD_NAMES.get(name, name)
        if number == "02066" and name in {"key", "currentValue", "comment"}:
            group = prefix.rsplit(".", 1)[-1]
            label = {
                "key": "the key",
                "currentValue": "a value",
                "comment": "a comment",
            }[name]
            label += f" for {group}"
        # 02034 requires the collection itself. Its eight properties are optional.
        container = number == "02034" and name == "MaterialSystemProperties"
        if _required(el) and (not value or (not container and not present(value))):
            yield issue("template", f"Enter {label}.", path)
            continue
        if not value:
            continue
        if el["modelType"] != value["modelType"] or (
            el.get("semanticId") and value.get("semanticId") != el["semanticId"]
        ):
            yield issue(
                "template",
                f"Check the element type and semantic reference for {label}.",
                path,
            )
            continue
        if number == "02066" and name == "key" and value.get("value") != el["value"]:
            yield issue(
                "template",
                f"Use the key {el['value']} for {prefix.rsplit('.', 1)[-1]}.",
                path,
            )
        if (
            number == "02066"
            and name == "currentValue"
            and el.get("valueType") == "xs:duration"
            and isinstance(value.get("value"), str)
            and excessive_duration_precision(value["value"])
        ):
            yield issue(
                "template",
                f"Use at most 12 fractional digits for seconds in {prefix.rsplit('.', 1)[-1]}.",
                path,
            )
        if el.get("valueType") and el["valueType"] != value.get("valueType"):
            yield issue(
                "template", f"{label} needs the value type {el['valueType']}.", path
            )
        if el["modelType"] in ("SubmodelElementCollection", "SubmodelElementList"):
            yield from _compare_fields(
                el.get("value", []),
                value.get("value", []),
                path,
                el["modelType"] == "SubmodelElementList",
                number=number,
            )


def has_guided_values(sm: dict, number: str) -> bool:
    """Check only the declared fields in their own collection, including zero values."""
    expected = quick_start(number)["environment"]["submodels"][0]
    for group in expected["submodelElements"]:
        item = field(sm, group["idShort"])
        if item.get("modelType") != group["modelType"] or item.get(
            "semanticId"
        ) != group.get("semanticId"):
            continue
        members = {child.get("idShort"): child for child in item.get("value", [])}
        for spec in group["value"]:
            if number == "02066" and spec["idShort"] != "currentValue":
                continue
            actual = members.get(spec["idShort"], {})
            if (
                actual.get("modelType") == spec["modelType"]
                and actual.get("semanticId") == spec.get("semanticId")
                and present(actual)
            ):
                return True
    return False


class GuideMatch(NamedTuple):
    position: int
    submodel: dict
    code: str | None


def match_guides(obj: dict) -> tuple[GuideMatch, ...]:
    """Resolve each occurrence once, in supplier order, for this request only."""
    return tuple(
        GuideMatch(index, sm, template_of(sm))
        for index, sm in enumerate(obj.get("submodels", []))
    )


def template_checks(obj: dict) -> list[dict]:
    return [item for match in match_guides(obj) for item in check_guide(match)]


def check_guide(match: GuideMatch) -> list[dict]:
    index, sm, number = match
    result = []
    path = f"submodels[{index}]"
    if not number:
        if has_guide(semantic(sm)):
            result.append(
                issue(
                    "template",
                    "This semantic ID is shared. Check the full reference and the exact template ID.",
                    f"{path}.administration.templateId",
                )
            )
            return result
        if published.staged_identities(semantic(sm)):
            result.append(
                issue(
                    "template",
                    "This template is installed but unreleased. Its field rules and definitions cannot be checked.",
                    path,
                )
            )
            return result
        result.append(
            issue(
                "template",
                f"No pinned template for {sm.get('idShort') or sm['id']}. Field rules were not checked.",
                path,
                warning=True,
            )
        )
        return result
    if number in published.summaries():
        meta = published.summaries()[number]
        if not matches_source(sm, number):
            result.append(
                issue(
                    "template",
                    f"Check the semantic reference and declared template ID against IDTA {meta['number']} v{meta['version']}.",
                    f"{path}.administration.templateId",
                )
            )
        if omitted := meta.get("omittedDefinitions"):
            result.append(
                issue(
                    "template",
                    f"IDTA {meta['number']} has invalid or conflicting definitions. The guide excludes: "
                    + ", ".join(omitted),
                    path,
                    warning=True,
                )
            )
        plan = published.guide(number)["root"]
        result.extend(
            issue("template", message, location)
            for message, location in islice(published.check_fields(plan, sm, path), 100)
        )
        if not any(
            n["modelType"]
            in {
                "Property",
                "MultiLanguageProperty",
                "Range",
                "File",
                "Blob",
                "ReferenceElement",
                "RelationshipElement",
                "BasicEventElement",
                "Capability",
            }
            and present(n)
            for _, n in nodes(sm)
        ):
            result.append(
                issue("template", "No product values entered.", path, warning=True)
            )
        return result
    source = quick_start(number)
    template = source["environment"]["submodels"][0]
    # Table 1 of IDTA 02034 fixes this idShort in addition to the semantic ID.
    if number == "02034" and sm.get("idShort") != template["idShort"]:
        result.append(
            issue(
                "template",
                f"Use the IDTA 02034 submodel name {template['idShort']}.",
                f"{path}.idShort",
            )
        )
    if not matches_source(sm, number):
        result.append(
            issue(
                "template",
                f"Check the semantic reference and declared template ID against IDTA {number} v{source['version']}.",
                f"{path}.administration.templateId",
            )
        )
    result.extend(
        _compare_fields(
            template["submodelElements"],
            sm.get("submodelElements", []),
            path,
            number=number,
        )
    )
    if number in {"02034", "02066"} and not has_guided_values(sm, number):
        result.append(
            issue(
                "template",
                "No material values entered."
                if number == "02034"
                else "No process values entered.",
                path,
                warning=True,
            )
        )
    if number == "02006":
        for key in ("CountryCode", "CountryOfOrigin"):
            value = field(sm, key).get("value", "")
            if value and not (
                isinstance(value, str)
                and len(value) == 2
                and value.isascii()
                and value.isalpha()
                and value.isupper()
            ):
                result.append(
                    issue(
                        "template",
                        "Use a two-letter uppercase country code.",
                        f"{path}.{key}",
                    )
                )
    return result
