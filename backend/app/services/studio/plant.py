"""IDTA 02075 and AR AMLinAAS sections 3.2 and 3.3, local CAEX data only."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from .published import guide
from .safety import StudioError, plant_root

GUIDE = "02075@1.0.2"
LIST = "AutomationMLAttributeAndInterfaceList"
LINK = "RelationBetweenPropertyAndAttribute"
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)


def _check_picker_size(count: int) -> None:
    if count > 2_000:
        raise StudioError("Use manual references for projects over 2,000 elements.")


def property_names() -> set[str]:
    fields = guide(GUIDE)["root"]["children"]
    members = next(f["children"] for f in fields if f["element"]["idShort"] == LIST)
    return {f["memberKey"] for f in members}


@dataclass
class Project:
    version: str
    elements: dict[str, dict[str, int]]
    labels: dict[str, str]

    def options(self) -> dict:
        """Expose only IDs and relevant, unambiguous directly declared names."""
        properties = property_names()
        _check_picker_size(len(self.elements))
        return {
            "version": self.version,
            "elements": [
                {
                    "id": eid,
                    "label": self.labels[eid],
                    "attributes": [
                        name
                        for name, count in attributes.items()
                        if count == 1 and name in properties
                    ],
                }
                for eid, attributes in self.elements.items()
            ],
        }


def project(data: bytes, *, for_picker: bool = False) -> Project:
    """Always validate the XML. Only the interactive picker can stop indexing early."""
    root = plant_root(data)
    prefix = root.tag.removesuffix("CAEXFile")
    elements: dict[str, dict[str, int]] = {}
    labels: dict[str, str] = {}
    seen = set()
    for element in root.iter():
        eid = element.get("ID", "")
        if not UUID.fullmatch(eid):
            continue
        if eid.lower() in seen:
            raise StudioError("Choose a project with unambiguous AutomationML IDs.")
        seen.add(eid.lower())
        if element.tag not in (
            prefix + "InternalElement",
            prefix + "ExternalInterface",
            prefix + "SystemUnitClass",
        ):
            continue
        if for_picker:
            _check_picker_size(len(elements) + 1)
        attributes: dict[str, int] = {}
        for attr in element.findall(prefix + "Attribute"):
            name = attr.get("Name", "")
            if name:
                attributes[name] = attributes.get(name, 0) + 1
        elements[eid] = attributes
        labels[eid] = element.get("Name", "")[:96]
    return Project(
        "1" if root.get("SchemaVersion") == "2.15" else "2", elements, labels
    )


def _path(ref: object) -> list[tuple[str, str]]:
    if not isinstance(ref, dict) or ref.get("type") != "ModelReference":
        return []
    return [(key["type"], key["value"]) for key in ref.get("keys", [])]


def _fragment(ref: object, sm_id: str) -> str:
    keys = _path(ref)
    if len(keys) != 3 or keys[:2] != [
        ("Submodel", sm_id),
        ("File", "AutomationMLData"),
    ]:
        return ""
    kind, fragment = keys[2]
    if kind != "FragmentReference" or not fragment.startswith("AML/"):
        return ""
    return fragment[4:]


def check_links(
    sm: dict, path: str, aml: Project | None, names: set[str]
) -> Iterator[tuple[str, str]]:
    """Check the actual list position, spelling, and declared source. Never follow links."""
    rows = {
        el.get("idShort"): (i, el)
        for i, el in enumerate(sm.get("submodelElements", []))
    }
    for key in ("AutomationMLVersion", "AutomationMLElementReference", LIST):
        if key not in rows:
            continue  # Required fields are reported by the generic guide.
        i, node = rows[key]
        here = f"{path}.submodelElements[{i}]"
        if key == "AutomationMLVersion":
            if aml and node.get("value") and node["value"] != aml.version:
                yield (
                    f"Use AutomationML version {aml.version} for this CAEX file.",
                    here,
                )
        elif key == "AutomationMLElementReference" and node.get("value"):
            eid = _fragment(node["value"], sm["id"])
            if not UUID.fullmatch(eid) or (aml and eid not in aml.elements):
                yield (
                    "Link the AutomationML element to its ID in AutomationMLData.",
                    here,
                )
        elif key == LIST and node.get("modelType") == "SubmodelElementList":
            for j, member in enumerate(node.get("value", [])):
                if member["modelType"] != "SubmodelElementCollection":
                    continue
                group = member.get("value", [])
                prop = next(
                    (e.get("idShort") for e in group if e.get("idShort") in names), None
                )
                if not prop:
                    continue
                for k, rel in enumerate(group):
                    if (
                        rel.get("idShort") != LINK
                        or rel["modelType"] != "RelationshipElement"
                    ):
                        continue
                    target = f"{here}.value[{j}].value[{k}]"
                    expected = [
                        ("Submodel", sm["id"]),
                        ("SubmodelElementList", LIST),
                        ("SubmodelElementCollection", str(j)),
                        ("Property", prop),
                    ]
                    a, b = rel.get("first"), rel.get("second")
                    # The first endpoint names the owner. Never change its direction.
                    if _path(a) == expected:
                        a, b = b, a
                    if _path(b) != expected:
                        yield (
                            f"Link {prop} to its actual property at list index {j}.",
                            target,
                        )
                    owner, _, name = _fragment(a, sm["id"]).partition(".")
                    if (
                        not UUID.fullmatch(owner)
                        or not name.strip()
                        or (aml and aml.elements.get(owner, {}).get(name) != 1)
                    ):
                        yield (
                            f"Link {prop} to a unique AutomationML attribute on its owner.",
                            target,
                        )
