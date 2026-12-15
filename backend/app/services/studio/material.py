"""Known semantic ID differences between IDTA 02034 JSON 1.0.1 and PDF Tables 1–2.

Report only exact occurrences. These are comparison data, never aliases for
validation, lookup or export. See docs/features/supplier-studio.md for sources.
"""

from __future__ import annotations

_BASE = "https://admin-shell.io/idta/BackendSpecificMaterialInformation"
_GROUP = f"{_BASE}/MaterialSystemProperties"
_UNIT = f"{_GROUP}/BaseUnitOfMeasure/1/0"
_INDUSTRY = f"{_GROUP}/Industry/1/0"
_SUBMODEL = "BackendSpecificMaterialInformation"
_DIFFERENCES = {
    # Element: (published machine identifier, printed identifier)
    _SUBMODEL: (f"{_BASE}/1/0", f"{_BASE}/1/0/"),
    "BaseUnitOfMeasure": (_UNIT[1:], _UNIT),
    "Industry": (_INDUSTRY * 2, _INDUSTRY),
}


def _matches(node: dict, identifier: str) -> bool:
    return node.get("semanticId") == {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": identifier}],
    }


def material_id_differences(obj: dict) -> list[dict[str, str]]:
    """Summarize affected references once per element across the reviewed file."""
    found = set()
    for sm in obj.get("submodels", []):
        if not _matches(sm, _DIFFERENCES[_SUBMODEL][0]):
            continue
        found.add(_SUBMODEL)
        for group in sm.get("submodelElements", []):
            if (
                group.get("idShort") != "MaterialSystemProperties"
                or group.get("modelType") != "SubmodelElementCollection"
                or not _matches(group, f"{_GROUP}/1/0")
            ):
                continue
            for child in group.get("value", []):
                name = child.get("idShort")
                if name in {"BaseUnitOfMeasure", "Industry"} and _matches(
                    child, _DIFFERENCES[name][0]
                ):
                    found.add(name)
    return [
        {"element": name, "template": template, "pdf": pdf}
        for name, (template, pdf) in _DIFFERENCES.items()
        if name in found
    ]
