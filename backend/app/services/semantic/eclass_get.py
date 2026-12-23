# SPDX-License-Identifier: MPL-2.0
"""Narrow ECLASS single-GET record validation (supported subset only, not full conformance)."""

from __future__ import annotations

import re
from collections import Counter

from app.services.semantic.prepare import validate_details, EXTRA


_LANG = re.compile(
    r"[a-z]{2,3}(?:-[A-Za-z]{4})?(?:-(?:[A-Z]{2}|\d{3}))?", re.ASCII | re.IGNORECASE
)
_CODED = re.compile(r"[0-9]{8}", re.ASCII)
_COMMON = {"irdi", "release", "preferredName", "definition", "shortName", "documents"}
_LINK = {"irdi", "href", "isDeprecated"}
_LEVELS = {"MIN", "MAX", "NOM", "TYP"}
_PDT = {
    "Axis 1D",
    "Axis 2D",
    "Axis 3D",
    "Boolean",
    "Date",
    "Integer (count)",
    "Integer (currency)",
    "Integer (measure)",
    "Rational (count)",
    "Rational (measure)",
    "Real (count)",
    "Real (currency)",
    "Real (measure)",
    "Reference",
    "String",
    "String (translatable)",
    "Time",
    "Timestamp",
    "URL",
    "File",
    "Blob",
}
_VDT = {
    "Date",
    "Integer (count)",
    "Rational (count)",
    "Real (count)",
    "Real (measure)",
    "Reference",
    "String",
    "Time",
    "Timestamp",
}
_VLDT = (
    _PDT
    - {
        "Axis 1D",
        "Axis 2D",
        "Axis 3D",
        "Boolean",
        "String (translatable)",
        "URL",
        "File",
        "Blob",
    }
) | {"Boolean (yes/no)"}
_FIELDS = {
    "properties": {
        "propertyType",
        "propertyDataType",
        "isLevelType",
        "isMultivalent",
        "suggestedValueList",
        "definedLevels",
        "singeLevelProperties",
        "unit",
        "alternativeUnits",
        "quantity",
        "currency",
        "referencedClass",
        "conditionProperties",
        "dependentProperties",
        "levelProperty",
        "rangeConstraint",
        "valueList",
        "synonyms",
    },
    "applicationClasses": {
        "classType",
        "classifiedAs",
        "aspects",
        "properties",
        "propertyValueConstraints",
    },
    "units": {"conversions", "aspectOfConversion"},
    "values": {"value", "valueDataType", "unit", "referencedClass"},
    "valueLists": {
        "valueListDataType",
        "valueSpecification",
        "unit",
        "values",
        "quantities",
    },
}
_REQUIRED = {
    "properties": ("propertyType", "propertyDataType"),
    "values": ("value", "valueDataType"),
}


def _fail(field: str):
    raise ValueError(f"invalid field: {field}")


def _irdi(v, field: str) -> str:
    from app.services.semantic.prepare import IRDI  # local import, strict subset

    if not (
        isinstance(v, str)
        and v.startswith("0173-")
        and re.fullmatch(IRDI["eclass"], v, re.ASCII)
    ):
        _fail(field)
    return v


def _obj(v, field: str) -> dict:
    if not isinstance(v, dict):
        _fail(field)
    return v


def _list(v, field: str) -> list:
    if not isinstance(v, list):
        _fail(field)
    return v


def _str(v, field: str) -> str:
    if not isinstance(v, str):
        _fail(field)
    return v


def _bool(v, field: str) -> bool:
    if not isinstance(v, bool):
        _fail(field)
    return v


def _num(v, field: str):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _fail(field)
    return v


def _lang_map(v, field: str) -> None:
    seen = set()
    for k, s in _obj(v, field).items():
        if not (
            isinstance(k, str)
            and _LANG.fullmatch(k)
            and isinstance(s, str)
            and s.strip()
        ):
            _fail(field)
        if k.lower() in seen:
            _fail(field)
        seen.add(k.lower())


def link(item: dict, *, value: bool = False) -> str:
    """Validate a structure element link; return the linked IRDI."""
    _obj(item, "link")
    allowed = _LINK | ({"value"} if value else set())
    if set(item) - allowed:
        _fail("link")
    if "irdi" not in item:
        _fail("link.irdi")
    if "href" in item:
        _str(item["href"], "link.href")
    if "isDeprecated" in item:
        _bool(item["isDeprecated"], "link.isDeprecated")
    if value and "value" in item:
        _str(item["value"], "link.value")
    return _irdi(item["irdi"], "link.irdi")


def _coded_link(item, field: str) -> str:
    rest = dict(_obj(item, field))
    if "codedName" in rest:
        cn = rest.pop("codedName")
        if not (isinstance(cn, str) and _CODED.fullmatch(cn)):
            _fail(field)
    return link(rest)


def _links(v, field: str, **kw) -> None:
    for it in _list(v, field):
        link(it, **kw)


def _enum(v, allowed, field: str) -> None:
    if not (isinstance(v, str) and v in allowed):
        _fail(field)


def _check(k: str, v) -> None:
    if k in {"preferredName", "definition", "shortName"}:
        _lang_map(v, k)
    elif k in {
        "documents",
        "alternativeUnits",
        "conditionProperties",
        "dependentProperties",
        "synonyms",
        "aspects",
        "properties",
        "quantities",
    }:
        _links(v, k)
    elif k == "values" and isinstance(v, list):
        _links(v, k, value=True)
    elif k in {
        "unit",
        "quantity",
        "currency",
        "referencedClass",
        "levelProperty",
        "valueList",
        "aspectOfConversion",
    }:
        link(v)
    elif k == "classifiedAs":
        for it in _list(v, k):
            _coded_link(it, k)
    elif k in {"isLevelType", "isMultivalent", "suggestedValueList"}:
        _bool(v, k)
    elif k == "propertyType":
        _enum(v, {"non-dependent", "dependent", "condition"}, k)
    elif k == "propertyDataType":
        _enum(v, _PDT, k)
    elif k == "valueDataType":
        _enum(v, _VDT, k)
    elif k == "valueListDataType":
        _enum(v, _VLDT, k)
    elif k == "valueSpecification":
        _enum(v, {"CODED", "EXPLICIT"}, k)
    elif k == "classType":
        _enum(v, {"application class (basic)", "application class (advanced)"}, k)
    elif k == "value":
        _str(v, k)
    elif k == "definedLevels":
        for it in _list(v, k):
            _enum(it, _LEVELS, k)
    elif k == "singeLevelProperties":
        for it in _list(v, k):
            if set(_obj(it, k)) - {"type", "propertyReference"}:
                _fail(k)
            if "type" in it:
                _enum(it["type"], _LEVELS, k)
            if "propertyReference" in it:
                link(it["propertyReference"])
    elif k == "rangeConstraint":
        if set(_obj(v, k)) - {"minValue", "maxValue", "includeMin", "includeMax"}:
            _fail(k)
        for f in ("minValue", "maxValue"):
            if f in v:
                _num(v[f], k)
        for f in ("includeMin", "includeMax"):
            if f in v:
                _bool(v[f], k)
    elif k == "propertyValueConstraints":
        for it in _list(v, k):
            if set(_obj(it, k)) - {"property", "values"}:
                _fail(k)
            if "property" in it:
                _irdi(it["property"], k)
            for x in _list(it.get("values", []), k):
                _irdi(x, k)
    elif k == "conversions":
        if set(_obj(v, k)) - {"float64Conversions"}:
            _fail(k)
        for c in _list(v.get("float64Conversions", []), k):
            if set(_obj(c, k)) - {
                "id",
                "initialUnit",
                "multiplicand",
                "divisor",
                "initialAddent",
                "finalAddend",
            }:
                _fail(k)
            for f, x in c.items():
                (_str if f in {"id", "initialUnit"} else _num)(x, k)
    else:
        _fail(k)


def validate_record(endpoint: str, irdi: str, b: dict, release: str) -> dict:
    """Validate a single GET record against the narrow subset; return it unchanged."""
    if not isinstance(endpoint, str) or endpoint not in _FIELDS:
        _fail("endpoint")
    _obj(b, "record")
    if set(b) - (_COMMON | _FIELDS[endpoint]):
        _fail("record")
    for req in ("irdi", "release", *_REQUIRED.get(endpoint, ())):
        if req not in b:
            _fail(req)
    if _irdi(b["irdi"], "irdi") != irdi:
        _fail("irdi")
    if not (isinstance(release, str) and _str(b["release"], "release") == release):
        _fail("release")
    for k, v in b.items():
        if k not in {"irdi", "release"}:
            _check(k, v)
    _MEAS = {"Integer (measure)", "Rational (measure)", "Real (measure)"}
    _CUR = {"Integer (currency)", "Real (currency)"}
    pdt = b.get("propertyDataType", b.get("valueDataType", b.get("valueListDataType")))
    for f, ok in (
        ("unit", _MEAS),
        ("quantity", _MEAS),
        ("currency", _CUR),
        ("referencedClass", {"Reference"}),
    ):
        if f in b and pdt not in ok:
            _fail(f)
    if b.get("isLevelType") is True and pdt not in _MEAS | _CUR | {
        "Integer (count)",
        "Rational (count)",
        "Real (count)",
        "Date",
        "Time",
        "Timestamp",
    }:
        _fail("isLevelType")
    if b.get("propertyValueConstraints"):
        _fail("propertyValueConstraints")
    if "value" in b and not b["value"].strip():
        _fail("value")
    rc = b.get("rangeConstraint")
    if rc and "minValue" in rc and "maxValue" in rc and rc["minValue"] > rc["maxValue"]:
        _fail("rangeConstraint")
    return b


KIND = {
    "properties": "property",
    "applicationClasses": "class",
    "units": "unit",
    "values": "value",
    "valueLists": None,
}
USED = {
    "properties": {
        "irdi",
        "release",
        "preferredName",
        "definition",
        "propertyDataType",
        "unit",
        "valueList",
    },
    "applicationClasses": {
        "irdi",
        "release",
        "preferredName",
        "definition",
        "properties",
    },
    "units": {"irdi", "release", "preferredName", "definition"},
    "values": {
        "irdi",
        "release",
        "preferredName",
        "definition",
        "valueDataType",
        "unit",
    },
    "valueLists": {
        "irdi",
        "release",
        "valueListDataType",
        "valueSpecification",
        "unit",
        "values",
    },
}


def _populated(v) -> bool:
    return v not in (None, "", [], {})


def _lmap(rec, key, ep, diag):
    v = rec.get(key)
    if not _populated(v):
        return None
    if isinstance(v, dict) and all(
        isinstance(k, str) and isinstance(s, str) and s for k, s in v.items()
    ):
        return v
    diag[f"{ep}.{key}.invalid"] += 1
    return None


def _ulink(rec, ep, recs, diag):
    u = rec.get("unit")
    if not _populated(u):
        return None
    if u.get("isDeprecated"):
        diag[f"{ep}.unit.deprecated"] += 1
        return None
    uid = link(u)
    if recs.get(uid, ("",))[0] != "units":
        diag[f"{ep}.unit.missingTarget"] += 1
    return uid


def _allowed(prop, recs, diag):
    vl = prop.get("valueList")
    if not _populated(vl):
        return None, None
    if vl.get("isDeprecated"):
        diag["properties.valueList.deprecated"] += 1
        return None, None
    vlid = link(vl)
    if prop.get("suggestedValueList") is not False:
        diag["properties.allowedValues.notClosed"] += 1
        return None, vlid
    ep_rec = recs.get(vlid)
    if not ep_rec or ep_rec[0] != "valueLists":
        diag["properties.allowedValues.missingTarget"] += 1
        return None, vlid
    lst = ep_rec[1]
    if lst.get("valueSpecification") not in ("CODED", "EXPLICIT"):
        diag["properties.allowedValues.unsupportedSpecification"] += 1
        return None, vlid
    uc = Counter()
    punit = _ulink(prop, "properties", recs, uc)
    lunit = _ulink(lst, "valueLists", recs, uc)
    dt = prop["propertyDataType"]
    listed = "Boolean (yes/no)" if dt == "Boolean" else dt
    if lst.get("valueListDataType") != listed or lunit != punit or uc:
        diag["properties.allowedValues.datatypeOrUnitMismatch"] += 1
        return None, vlid
    out = []
    for item in lst.get("values") or []:
        if item.get("isDeprecated"):
            diag["valueLists.values.deprecated"] += 1
            continue
        vid = link(item, value=True)
        inline = item.get("value")
        target = recs.get(vid)
        body = target[1] if target and target[0] == "values" else None
        if body is not None:
            if inline is not None and inline != body.get("value"):
                raise ValueError("inline value differs from values body")
            bc = Counter()
            if (
                body.get("valueDataType") != dt
                or _ulink(body, "values", recs, bc) not in (None, punit)
                or bc
            ):
                diag["properties.allowedValues.datatypeOrUnitMismatch"] += 1
                return None, vlid
            inline = body.get("value")
        if not isinstance(inline, str):
            diag["properties.allowedValues.incompleteList"] += 1
            return None, vlid
        out.append({"value": inline, "id": vid})
    if not out:
        diag["properties.allowedValues.empty"] += 1
        return None, vlid
    return out, vlid


def project(envelope: dict, release: str) -> tuple[list[dict], dict[str, int]]:
    if not isinstance(envelope, dict) or set(envelope) != {
        "format",
        "release",
        "responses",
    }:
        raise ValueError("invalid envelope")
    if envelope["format"] != "eclass-json-get/1" or envelope["release"] != release:
        raise ValueError("unsupported format or release mismatch")
    resp = envelope["responses"]
    if not isinstance(resp, list) or not resp:
        raise ValueError("responses must be a non-empty list")
    recs: dict[str, tuple[str, dict]] = {}
    for r in resp:
        if (
            not isinstance(r, dict)
            or set(r) != {"endpoint", "irdi", "body"}
            or not isinstance(r["endpoint"], str)
            or r["endpoint"] not in KIND
        ):
            raise ValueError("invalid response item")
        rec = validate_record(r["endpoint"], r["irdi"], r["body"], release)
        if r["irdi"] in recs:
            raise ValueError("duplicate IRDI")
        recs[r["irdi"]] = (r["endpoint"], rec)

    diag: Counter = Counter()
    entries, used_lists = [], set()
    for cid, (ep, rec) in recs.items():
        for k, v in rec.items():
            if k not in USED[ep] and _populated(v):
                diag[f"{ep}.{k}.omitted"] += 1
        kind = KIND[ep]
        if kind is None:
            continue
        e = {"canonicalId": cid, "kind": kind}
        for key in ("preferredName", "definition"):
            m = _lmap(rec, key, ep, diag)
            if m is not None:
                e[key] = m
        if ep in ("properties", "values"):
            dt = rec.get("propertyDataType" if ep == "properties" else "valueDataType")
            if isinstance(dt, str) and dt:
                e["datatypeHint"] = dt
            uid = _ulink(rec, ep, recs, diag)
            if uid is not None:
                e["unitId"] = uid
        if ep == "properties":
            av, vlid = _allowed(rec, recs, diag)
            if vlid:
                used_lists.add(vlid)
            if av is not None:
                e["allowedValues"] = av
        if ep == "values" and _populated(rec.get("value")):
            diag["values.value.notStoredOnEntry"] += 1
        if ep == "applicationClasses":
            pids = []
            for p in rec.get("properties") or []:
                if p.get("isDeprecated"):
                    diag["applicationClasses.properties.deprecated"] += 1
                    continue
                pid = link(p)
                if recs.get(pid, ("",))[0] != "properties":
                    raise ValueError("incomplete class reference")
                if pid in pids:
                    raise ValueError("duplicate property")
                pids.append(pid)
            if pids:
                e["propertyIds"] = pids
        entries.append(e)
    for cid, (ep, _) in recs.items():
        if ep == "valueLists" and cid not in used_lists:
            diag["valueLists.unreferenced"] += 1
    if not entries:
        raise ValueError("no projectable entries")
    validate_details(
        entries,
        [
            (e["canonicalId"], {k: v for k, v in e.items() if k in EXTRA})
            for e in entries
        ],
    )
    return entries, dict(sorted(diag.items()))
