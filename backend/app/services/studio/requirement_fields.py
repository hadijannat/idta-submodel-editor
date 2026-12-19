"""Release-bound buyer fields, shared by discovery and requirement checks."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal, get_args

from pydantic import BaseModel

from . import published, releases
from .guide_bindings import LIST
from .guide_integers import integer_type
from .models import catalogue, semantic
from .safety import AML_TYPES

Operator = Literal[
    "present", "equals", "oneOf", "between", "languages", "mediaTypes", "https"
]


class Alternative(BaseModel):
    group: str
    branch: str
    repeated: bool


class GuideField(BaseModel):
    field: str
    idShort: str | None
    labels: dict[str, str]
    modelType: str
    valueType: str | None
    semanticId: str
    unit: str | None
    minimum: int | None
    maximum: int | None
    repeated: bool
    choices: list[str]
    bounds: tuple[int, int] | None
    operators: list[Operator]
    unavailableReason: Literal["conflictingType"] | None
    alternatives: list[Alternative]
    mediaTypes: list[str]
    nonNegative: bool
    canIdentifier: bool
    durationPrecision: bool
    requiredNames: list[str]
    discriminator: str | None


class FieldCatalogue(BaseModel):
    guide: str
    version: str
    releaseHash: str
    sourceSha256: str
    fields: list[GuideField]


def installed() -> dict[str, dict]:
    return releases.select(releases.CURRENT, catalogue(), published.summaries())


def _quick(node: dict, code: str) -> dict:
    """Adapt the original quick starts without changing the source AAS."""
    spec: dict = {"element": node}
    children = published.CHILDREN.get(node["modelType"])
    if children:
        spec["children"] = [_quick(row, code) for row in node.get(children, [])]
    for q in node.get("qualifiers", []):
        if q["type"] == "SMT/Cardinality":
            spec["minimum"] = int(q["value"] in ("One", "OneToMany"))
            if q["value"] in ("One", "ZeroToOne"):
                spec["maximum"] = 1
    if code == "02066" and node["modelType"] == "SubmodelElementCollection":
        # The fixed key and comment alone do not supply a process measurement.
        spec["presenceMember"] = "currentValue"
    if code == "02066" and node.get("idShort") == "key":
        spec["choices"] = [node["value"]]
    if code == "02066" and node.get("valueType") == "xs:duration":
        spec["durationPrecision"] = True
    return spec


def guide_root(code: str, entry: dict) -> dict:
    """Use a verified registry entry. Never interpret a field path as a query."""
    if "environment" in entry:
        return _quick(entry["environment"]["submodels"][0], code)
    return published.guide(code)["root"]


def field_path(parent: dict, prefix: str, child: dict) -> str:
    if parent["element"]["modelType"] == LIST:
        return f"{prefix}[{child.get('memberKey', '')}]"
    name = child["element"]["idShort"]
    return f"{prefix}.{name}" if prefix else name


def _operators(spec: dict, typed_member: bool) -> list[Operator]:
    if spec.get("unavailable"):
        return []
    ops: list[Operator] = ["present"]
    # A variable list can specialise this placeholder to a different AAS type.
    if typed_member:
        return ops
    el = spec["element"]
    kind = el["modelType"]
    if kind == "Property":
        ops += ["equals", "oneOf"]
        value_type = el["valueType"]
        if integer_type(value_type) or value_type in (
            "xs:float",
            "xs:double",
            "xs:decimal",
        ):
            ops.append("between")
        if value_type == "xs:anyURI":
            ops.append("https")
    elif kind == "MultiLanguageProperty":
        ops.append("languages")
    elif kind in ("File", "Blob"):
        ops.append("mediaTypes")
        if kind == "File":
            ops.append("https")
    return ops


def _fields(
    parent: dict,
    prefix: str = "",
    repeated: bool = False,
    alternatives: tuple[Alternative, ...] = (),
) -> Iterator[GuideField]:
    for child in parent.get("children", []):
        element = child["element"]
        path = field_path(parent, prefix, child)
        many = (
            repeated
            or parent["element"]["modelType"] == LIST
            or child.get("maximum") != 1
        )
        exclusive = alternatives
        group, branch = child.get("exclusive"), path
        if parent.get("canForm"):
            name = element.get("idShort")
            if name in published.DIRECT_CAN_FIELDS:
                group, branch = "canForm", "direct"
            elif name == "canv_payloadMapping":
                group, branch = "canForm", "payload"
        if group:
            exclusive += (
                Alternative(
                    group=f"{prefix}:{group}", branch=branch, repeated=repeated
                ),
            )
        typed = bool(parent.get("itemTypes"))
        yield GuideField(
            field=path,
            idShort=element.get("idShort"),
            labels={
                item["language"]: item["text"]
                for item in element.get("displayName", [])
                if item["text"].strip()
            },
            modelType=element["modelType"] if not typed else "SubmodelElement",
            valueType=None if typed else element.get("valueType"),
            semanticId=semantic(element),
            unit=child.get("unit"),
            minimum=child.get("minimum"),
            maximum=child.get("maximum"),
            repeated=many,
            choices=list(dict.fromkeys(child.get("choices", []))),
            bounds=child.get("bounds"),
            operators=_operators(child, typed),
            unavailableReason="conflictingType" if child.get("unavailable") else None,
            alternatives=list(exclusive),
            mediaTypes=(
                [child["requiredMedia"]]
                if child.get("requiredMedia")
                else sorted(AML_TYPES)
                if child.get("plantFile")
                else []
            ),
            nonNegative=bool(child.get("nonNegative")),
            canIdentifier=bool(child.get("canIdentifier")),
            durationPrecision=bool(child.get("durationPrecision")),
            requiredNames=child.get("requiredNames", []),
            discriminator=child.get("discriminator"),
        )
        yield from _fields(child, path, many, exclusive)


def field_catalogue(code: str, entry: dict) -> FieldCatalogue:
    return fields_for_root(code, entry, guide_root(code, entry))


def fields_for_root(code: str, entry: dict, root: dict) -> FieldCatalogue:
    """Compile the same projection from an installed plan or a freshly built one."""
    return FieldCatalogue(
        guide=code,
        version=entry["version"],
        releaseHash=releases.pins(releases.CURRENT)[code],
        sourceSha256=entry["sha256"],
        fields=list(_fields(root)),
    )


def field_support(page: FieldCatalogue) -> dict:
    """
    Count what a buyer request can refer to in one release.

    Every position is either usable, with at least one operator, or excluded
    with the reason. A position without either would be a silent gap, so it
    is refused here and never counted.
    """
    operators: dict[str, int] = {}
    excluded = []
    for field in page.fields:
        if field.operators and field.unavailableReason is None:
            for operator in field.operators:
                operators[operator] = operators.get(operator, 0) + 1
        elif not field.operators and field.unavailableReason:
            excluded.append({"field": field.field, "reason": field.unavailableReason})
        else:
            raise releases.ReleaseMismatch(
                "A buyer field must have operators or a reason, never both or neither."
            )
    return {
        "fields": len(page.fields),
        "usable": len(page.fields) - len(excluded),
        "operators": {
            name: operators[name]
            for name in get_args(Operator)
            if name in operators
        },
        "excluded": excluded,
    }
