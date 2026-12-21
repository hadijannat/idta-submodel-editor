# SPDX-License-Identifier: MPL-2.0
"""Pure extraction of embedded ConceptDescriptions into offline semantic entries."""

from __future__ import annotations

import hashlib
import json

_IEC = "DataSpecificationIec61360"
_KINDS = {"VALUE": "value", "CLASS": "class", "UNIT": "unit"}


def _canon(o) -> str:
    return json.dumps(
        o, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _lst(x) -> list:
    if isinstance(x, dict):
        return list(x.values())
    if x is None:
        return []
    if isinstance(x, list):
        return list(x)
    raise ValueError("conceptDescriptions must be a list or dict")


def _langmap(value, where: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, list):
        raise ValueError(f"{where}: malformed language map")
    out: dict[str, str] = {}
    for item in value:
        if not isinstance(item, dict):
            raise ValueError(f"{where}: malformed language entry")
        lang, text = item.get("language"), item.get("text")
        if not isinstance(lang, str) or not isinstance(text, str):
            raise ValueError(f"{where}: malformed language entry")
        if lang in out and out[lang] != text:
            raise ValueError(f"{where}: conflicting texts for language {lang!r}")
        out[lang] = text
    return out


def _ref(r, where: str) -> dict | None:
    if r is None:
        return None
    if not isinstance(r, dict) or not isinstance(r.get("keys"), list):
        raise ValueError(f"{where}: malformed reference")
    keys = []
    for k in r["keys"]:
        if not isinstance(k, dict) or not isinstance(k.get("value"), str):
            raise ValueError(f"{where}: malformed reference key")
        keys.append({"type": k.get("type"), "value": k["value"]})
    return {"type": r.get("type"), "keys": keys}


def _iec(cd: dict, warnings: list[str]) -> dict | None:
    found = []
    specs = cd.get("embeddedDataSpecifications")
    if specs is None:
        specs = []
    if not isinstance(specs, list):
        raise ValueError("malformed embeddedDataSpecifications")
    for eds in specs:
        content = eds.get("dataSpecificationContent") if isinstance(eds, dict) else None
        if not isinstance(content, dict):
            raise ValueError("malformed embeddedDataSpecification")
        if content.get("modelType") == _IEC:
            found.append(content)
    if not found:
        warnings.append("no IEC 61360 data specification content")
        return None
    if len(found) > 1:
        warnings.append("multiple IEC 61360 contents; not merged")
        return None
    return found[0]


def _one(cd: dict) -> dict:
    cid = cd.get("id")
    # Published templates carry identifiers with stray spaces. They are kept as
    # they are: trimming would change an identifier that elements cite exactly.
    if not isinstance(cid, str) or not cid.strip():
        raise ValueError(f"concept description without valid id: {cid!r:.80}")
    mt = cd.get("modelType")
    if mt is not None and mt != "ConceptDescription":
        raise ValueError("unexpected modelType")
    w = f"conceptDescription {cid!r}"
    warnings: list[str] = ["embedded definition not verified against a dictionary"]
    iec = _iec(cd, warnings) or {}

    names = _langmap(iec.get("preferredName"), f"{w} preferredName")
    if not names:
        names = _langmap(cd.get("displayName"), f"{w} displayName")
        if names:
            warnings.append("preferredName taken from displayName")
        elif isinstance(cd.get("idShort"), str) and cd["idShort"]:
            names = {"und": cd["idShort"]}
            warnings.append("preferredName taken from idShort")
        else:
            warnings.append("no preferredName")
    definition = _langmap(iec.get("definition"), f"{w} definition")
    if not definition:
        definition = _langmap(cd.get("description"), f"{w} description")
        if definition:
            warnings.append("definition taken from description")
    synonyms = sorted(set(_langmap(iec.get("shortName"), f"{w} shortName").values()))

    data_type = iec.get("dataType")
    if not isinstance(data_type, str) or not data_type:
        data_type = None
        warnings.append("dataType missing")
    unit = (
        iec.get("unit")
        if isinstance(iec.get("unit"), str) and iec.get("unit")
        else None
    )

    allowed = []
    vl = iec.get("valueList")
    if vl is not None:
        if not isinstance(vl, dict) or not isinstance(
            vl.get("valueReferencePairs"), list
        ):
            raise ValueError(f"{w}: malformed valueList")
        for p in vl["valueReferencePairs"]:
            if not isinstance(p, dict) or not isinstance(p.get("value"), str):
                raise ValueError(f"{w}: malformed valueReferencePair")
            allowed.append(
                {"value": p["value"], "valueId": _ref(p.get("valueId"), f"{w} valueId")}
            )
    case_of = cd.get("isCaseOf") or []
    if not isinstance(case_of, list):
        raise ValueError(f"{w}: malformed isCaseOf")

    cat = cd.get("category")
    kind = _KINDS.get(cat.upper(), "property") if isinstance(cat, str) else "property"
    if cid.startswith("0173-"):
        dictionary = "ECLASS"
    elif cid.startswith("0112/"):
        dictionary = "IEC CDD"
    else:
        dictionary = "other"

    entry = {
        "kind": kind,
        "canonicalId": cid,
        "canonicalIri": None,
        "preferredName": names,
        "definition": definition,
        "synonyms": synonyms,
        "unitId": _ref(iec.get("unitId"), f"{w} unitId"),
        "allowedValues": allowed,
        "isCaseOf": [_ref(r, f"{w} isCaseOf") for r in case_of],
        "sourceKind": "embedded",
        "dictionary": dictionary,
        "conceptDigest": hashlib.sha256(_canon(cd).encode("utf-8")).hexdigest(),
        "warnings": warnings,
    }
    if data_type is not None:
        entry["datatypeHint"] = data_type
    if unit is not None:
        entry["unitHint"] = unit
    return entry


def extract(environment: dict) -> list[dict]:
    """Return normalized entries for all embedded ConceptDescriptions; raises ValueError."""
    if not isinstance(environment, dict):
        raise ValueError("environment must be a dict")
    out: list[dict] = []
    seen: set[str] = set()
    for cd in _lst(environment.get("conceptDescriptions")):
        if not isinstance(cd, dict):
            raise ValueError("malformed concept description")
        entry = _one(cd)
        if entry["canonicalId"] in seen:
            raise ValueError(
                f"duplicate concept description id {entry['canonicalId']!r}"
            )
        seen.add(entry["canonicalId"])
        out.append(entry)
    return out
