# SPDX-License-Identifier: MPL-2.0
"""A Catena-X part type (CX-0126, model 2.0.0) from a reviewed AAS product.

Only exact meanings at the product's own place are used, never names: a battery also
lists the part number of a spare cell module. What is missing stays missing.
"""

from __future__ import annotations

import re

from .model_data import nodes, semantic
from .safety import MAX_MODEL, StudioError

MODEL = "urn:samm:io.catenax.industry_core.part_type:2.0.0#"
SEMANTIC_ID = MODEL + "PartType"  # as the released model and schema have it
# CX-0126 3.0.1 still prints the former name. It is read, never written.
READABLE = (SEMANTIC_ID, MODEL + "PartTypeInformation")

# IDTA 02003 Technical Data 2.0: the submodel, its general information and two fields.
_SUBMODEL = "0173-1#01-AHX837#002"
_GENERAL = "0173-1#02-ABK161#002/0173-1#01-AHX838#002"
_FIELDS = {
    "nameAtManufacturer": "0173-1#02-AAW338#003",
    "manufacturerPartId": "0173-1#02-AAO676#005",
}
_TOO_LONG = "The names in this product are too long for a list."
_HEX = r"[0-9a-fA-F]"
_UUID = re.compile(rf"(urn:uuid:)?{_HEX}{{8}}-({_HEX}{{4}}-){{3}}{_HEX}{{12}}")


def part_type(environment: dict, language: str | None = None) -> dict:
    """The payload, where each value came from, and every value it leaves out.

    `payload` is None while a mandatory value is unresolved. `languages` are those a
    person can choose from. The environment comes from
    an inspected package. Descriptions, qualifiers and concepts are not listed.
    """
    shells = environment.get("assetAdministrationShells") or []
    if len(shells) != 1:
        raise StudioError("A part type needs a product with exactly one shell.")
    asset = shells[0].get("assetInformation") or {}
    refs = shells[0].get("submodels") or []
    own = {r["keys"][-1]["value"] for r in refs if r.get("keys")}
    mapped: list[dict] = []
    unresolved: list[dict] = []
    values: dict[str, str] = {}
    lost: list[dict] = []
    coded: list[str] = []  # fields whose text is mapped, but not its valueId
    languages: set[str] = set()

    # The identifier of one item is not that of its type.
    key = "globalAssetId" if asset.get("assetKind") == "Type" else "assetType"
    given, item = asset.get(key), asset.get("globalAssetId")
    where = f"assetAdministrationShells[0].assetInformation.{key}"
    if not given:
        unresolved.append({"target": "globalAssetId", "reason": f"{key} is missing"})
    elif not isinstance(given, str) or not _UUID.fullmatch(given):
        unresolved.append({"target": "globalAssetId", "reason": f"{key} is no UUID"})
    elif key == "assetType" and _same(given, item):
        reason = "assetType is the globalAssetId of the unit"
        unresolved.append({"target": "globalAssetId", "reason": reason})
    elif key == "globalAssetId" and not _same(given, asset.get("assetType") or given):
        reason = "globalAssetId and assetType differ"
        unresolved.append({"target": "globalAssetId", "reason": reason})
    else:
        values["globalAssetId"] = given
        mapped.append({"target": "globalAssetId", "path": where, "semanticId": ""})

    found = list(nodes(environment.get("submodels") or [], "submodels"))
    general = {
        f"submodels[{i}].submodelElements[{j}].value["
        for i, sm in enumerate(environment.get("submodels") or [])
        if semantic(sm) == _SUBMODEL and sm.get("id") in own
        for j, node in enumerate(sm.get("submodelElements") or [])
        if semantic(node) == _GENERAL
        and node.get("modelType") == "SubmodelElementCollection"
    }
    for target, meaning in _FIELDS.items():
        hits = [
            (path, node)
            for path, node in found
            if semantic(node) == meaning and path[: path.rfind("[") + 1] in general
        ]
        if len(hits) != 1 or len(general) != 1:
            # Two sections could describe two parts, even with one value in each.
            reason = "stated more than once" if len(hits) > 1 else "not stated"
            if len(general) > 1:
                reason = "more than one general section"
            unresolved.append({"target": target, "reason": reason})
            continue
        path, node = hits[0]
        if node.get("modelType") not in ("Property", "MultiLanguageProperty"):
            unresolved.append({"target": target, "reason": "wrong kind of field"})
            continue
        if node.get("modelType") == "MultiLanguageProperty":
            languages |= {v["language"] for v in node.get("value") or []}
        text, others = _text(node, language)
        if text is None:
            unresolved.append({"target": target, "reason": others})
            continue
        values[target] = text
        mapped.append({"target": target, "path": path, "semanticId": meaning})
        lost += [{"path": path, "language": name} for name in others]
        if node.get("valueId"):
            coded.append(path)

    used = {m["path"] for m in mapped}
    start = "assetAdministrationShells[0].assetInformation."
    links = asset.get("specificAssetIds") or []
    others = [
        k for k in ("globalAssetId", "assetType", "defaultThumbnail") if asset.get(k)
    ]
    others += [f"specificAssetIds[{i}]" for i in range(len(links))]
    lost += [{"path": start + k} for k in others if start + k not in used]
    lost += [
        {"path": path}
        for path, node in found
        if path not in used
        and _stated(node)
        and node["modelType"] != "Submodel"
        and "embeddedDataSpecifications" not in path  # it defines, it states nothing
    ]
    payload = None
    if not unresolved:
        payload = {
            "partTypeInformation": {t: values[t] for t in _FIELDS},
            "globalAssetId": values["globalAssetId"],
        }
    # A person knows the names of the fields, not their positions.
    names: dict[str, str] = {}
    room = (
        MAX_MODEL  # a name repeats all names above it, so few bytes could fill memory
    )
    for path, node in found:
        names[path] = _name(names, path, node.get("idShort"))
        room -= len(path) + len(names[path])
        if room < 0:
            raise StudioError(_TOO_LONG)
    # One field is listed once for each language that is left out.
    if sum(len(e["path"]) + len(names.get(e["path"], "")) for e in lost) > MAX_MODEL:
        raise StudioError(_TOO_LONG)
    for entry in lost:
        entry["name"] = names.get(entry["path"]) or entry["path"].removeprefix(start)
    lost += [{"path": p + ".valueId", "name": names[p] + " › valueId"} for p in coded]
    return {
        "standard": "CX-0126 3.0.1",
        "semanticId": SEMANTIC_ID,
        "payload": payload,
        "values": values,
        "languages": sorted(languages),
        "mapped": mapped,
        "unresolved": unresolved,
        "notCarried": lost,
    }


def _same(one: str, other: object) -> bool:
    """Whether two identifiers are one UUID, however it is written."""
    return isinstance(other, str) and (
        one.lower().removeprefix("urn:uuid:") == other.lower().removeprefix("urn:uuid:")
    )


def _name(names: dict[str, str], path: str, own: object) -> str:
    """The name of an element after that of the nearest element above it."""
    above, _, last = path.rpartition(".")
    own = own or last[max(last.find("["), 0) :]
    while above and above not in names:
        above = above.rpartition(".")[0]
    return f"{names[above]} › {own}" if above else own


def _text(node: dict, language: str | None):
    """The text and the languages it leaves behind, or None and the reason."""
    value = node.get("value")
    if node.get("modelType") == "Property":
        ok = isinstance(value, str) and value.strip()
        return (value, []) if ok else (None, "empty")
    texts = {v["language"]: v["text"] for v in value or []}
    if len(texts) != len(value or []):
        return None, "stated more than once in one language"
    if language is None and len(texts) == 1:
        (language,) = texts
    if language is None and texts:
        return None, "choose a language: " + ", ".join(sorted(texts))
    if not texts.get(language or "", "").strip():
        return None, f"not stated in {language}" if texts else "empty"
    return texts[language], sorted(set(texts) - {language})


def _stated(node: dict) -> bool:
    kind, value = node["modelType"], node.get("value")
    if kind in ("SubmodelElementCollection", "SubmodelElementList"):
        return False  # its elements are listed themselves
    if kind in ("Property", "MultiLanguageProperty", "File", "ReferenceElement"):
        return value not in (None, "", []) or bool(node.get("valueId"))
    return True  # any other kind says something by being there


def differences(payload: dict, environment: dict, language: str | None = None) -> list:
    """What a buyer finds when comparing a received part type with the product."""
    own = part_type(environment, language)
    if own["payload"] is None:
        return [u["target"] for u in own["unresolved"]]
    want, got = own["payload"], payload if isinstance(payload, dict) else {}
    inner = got.get("partTypeInformation")
    inner = inner if isinstance(inner, dict) else {}
    pairs = [(t, want["partTypeInformation"][t], inner.get(t)) for t in _FIELDS] + [
        ("globalAssetId", want["globalAssetId"], got.get("globalAssetId"))
    ]
    extra = sorted((set(got) - set(want)) | (set(inner) - set(_FIELDS)))
    return [name for name, a, b in pairs if a != b] + extra
