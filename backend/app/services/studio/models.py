"""Versioned AAS codecs, reference templates and field-level checks."""

from __future__ import annotations

import gzip
import json
import re
import zlib
from functools import lru_cache
from itertools import islice
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator, NamedTuple

import aas_core3
import aas_core3_1
from aas_core3 import jsonization as j30, verification as v30, xmlization as x30
from aas_core3_1 import jsonization as j31, verification as v31, xmlization as x31

from . import published, releases
from .guide_integers import excessive_digits, integer_length_hint
from .package import unpack
from .safety import MAX_MODEL, StudioError, digest, read_json, xml_root

RESOURCES = Path(__file__).with_name("resources")
TEMPLATES = {
    "02006": ("Digital Nameplate", "4.0", "02006-4.0.aasx"),
    "02003": ("Technical Data", "2.0.4", "02003-2.0.4.json.gz"),
    "02004": ("Handover Documentation", "2.0.3", "02004-2.0.3.json.gz"),
    "02034": (
        "Creation and Classification of Materials",
        "1.0.1",
        "02034-1.0.1.json.gz",
    ),
    "02066": (
        "Process Variables for Manufacturing KPIs",
        "1.0.1",
        "02066-1.0.1.json.gz",
    ),
}
ENGINES = {
    "3.1": f"aas-core3.1 {aas_core3_1.__version__}",
    "3.0": f"aas-core3.0 {aas_core3.__version__}",
}
FORMATS = {"aasx-json", "aasx-xml", "json", "xml"}


class ModelError(StudioError):
    def __init__(self, path: str, message: str):
        self.path = path
        super().__init__(message)


MODEL_ERRORS = (
    j30.DeserializationException,
    x30.DeserializationException,
    j31.DeserializationException,
    x31.DeserializationException,
)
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


def issue(group: str, message: str, path: str = "", *, warning: bool = False) -> dict:
    return {
        "group": group,
        "message": message[:600],
        "path": path[:500],
        "severity": "warning" if warning else "error",
    }


def compact(obj: Any) -> bytes:
    try:
        return json.dumps(
            obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise StudioError(
            "The submitted model contains characters or numbers that cannot be serialized."
        ) from exc


def model_from_json(obj: dict, target: str) -> Any:
    if not any(
        k in obj
        for k in ("assetAdministrationShells", "submodels", "conceptDescriptions")
    ):
        raise StudioError(
            "Expected an AAS environment with shells, submodels or concept descriptions."
        )
    codec = j31 if target == "3.1" else j30
    try:
        model = codec.environment_from_jsonable(obj)
        if codec.to_jsonable(model) != obj:
            raise StudioError(
                "Some fields would change on read-back. The environment was left untouched."
            )
        return model
    except MODEL_ERRORS as exc:
        path = str(exc.path).lstrip(".")
        if target == "3.0" and "contentType" in exc.cause:
            raise ModelError(
                path,
                "AAS 3.0 requires a media type here. Attach a real file, remove the optional element or choose AAS 3.1 if the buyer accepts it.",
            ) from exc
        raise ModelError(
            path, f"AAS {target} at {path or 'root'} · {exc.cause[:300]}"
        ) from exc
    except (
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        ValueError,
        OverflowError,
    ) as exc:
        if isinstance(exc, StudioError):
            raise
        raise StudioError(f"The model could not be decoded as AAS {target}.") from exc


def parse_model(data: bytes, fmt: str, target: str = "3.1") -> tuple[dict, str]:
    if len(data) > MAX_MODEL:
        raise StudioError("Choose an AAS environment under 6 MiB.")
    if fmt == "json":
        obj = read_json(data)
        if obj.get("modelType") == "Submodel":
            obj = {"submodels": [obj]}
        model_from_json(obj, target)
        return obj, target
    codec: ModuleType
    js: ModuleType
    root = xml_root(data)
    if root.tag.startswith("{" + x30.NAMESPACE + "}"):
        codec, js, target = x30, j30, "3.0"
    elif root.tag.startswith("{" + x31.NAMESPACE + "}"):
        codec, js, target = x31, j31, "3.1"
    else:
        raise StudioError("Choose AAS XML with the 3.0 or 3.1 namespace.")
    try:
        source = data.decode("utf-8-sig")
        if root.tag.endswith("}submodel"):
            obj = {"submodels": [js.to_jsonable(codec.submodel_from_str(source))]}
        else:
            obj = js.to_jsonable(codec.environment_from_str(source))
        return obj, target
    except MODEL_ERRORS as exc:
        raise StudioError(
            f"Unable to read XML at {exc.path} · {exc.cause[:300]}"
        ) from exc
    except (
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        ValueError,
        OverflowError,
    ) as exc:
        raise StudioError("The AAS XML structure could not be read.") from exc


def serialize(obj: dict, fmt: str, target: str) -> bytes:
    model = model_from_json(obj, target)
    if fmt == "json":
        return compact(obj)
    codec = x31 if target == "3.1" else x30
    return codec.to_str(model).encode()


def verify_model(obj: dict, target: str) -> list[dict]:
    model = model_from_json(obj, target)
    engine = v31 if target == "3.1" else v30
    try:
        errors = [
            issue("model", e.cause, str(e.path).lstrip("."))
            for e in islice(engine.verify(model), 101)
        ]
        if len(errors) > 100:
            errors[-1] = issue(
                "model",
                "More than 100 model errors. Fix these and run the checks again.",
            )
        return errors
    except (ValueError, TypeError, RecursionError, IndexError, OverflowError) as exc:
        if isinstance(exc, ValueError):
            # The SDK can raise before reporting a path. Locate the original
            # field only on failure, keeping the successful verification fast.
            for path, row in nodes(obj):
                if row["modelType"] not in ("Property", "Range"):
                    continue
                for key in (
                    ("min", "max") if row["modelType"] == "Range" else ("value",)
                ):
                    if excessive_digits(row, key):
                        name = row.get("idShort") or row["modelType"]
                        raise ModelError(
                            f"{path}.{key}", integer_length_hint(name)
                        ) from exc
        raise StudioError(
            "Model verification did not finish. Check typed values and numeric ranges."
        ) from exc


# IDTA-01003-a v3.1.1, "Data Specification IEC61360 Template Specification".
# Match the four published aliases only, never a prefix or an arbitrary semantic ID.
IEC61360_ID = (
    "https://admin-shell.io/DataSpecificationTemplates/DataSpecificationIec61360/3"
)
IEC61360_ALIASES = frozenset(
    f"{scheme}://admin-shell.io/DataSpecificationTemplates/DataSpecification{case}61360/3/0"
    for scheme in ("http", "https")
    for case in ("IEC", "Iec")
)


def legacy_iec_count(obj: dict, target: str) -> int:
    """A compatibility note for 3.1, independent of validation and original-CD matching."""
    if target != "3.1":
        return 0
    count = 0
    for cd in obj.get("conceptDescriptions", []):
        for entry in cd.get("embeddedDataSpecifications", []):
            ref = entry.get("dataSpecification", {})
            keys = ref.get("keys", [])
            if (
                entry.get("dataSpecificationContent", {}).get("modelType")
                == "DataSpecificationIec61360"
                and set(ref) == {"type", "keys"}
                and ref["type"] == "ExternalReference"
                and len(keys) == 1
                and keys[0].get("type") == "GlobalReference"
                and keys[0].get("value") in IEC61360_ALIASES
            ):
                count += 1
    return count


def semantic(node: dict) -> str:
    return next((k["value"] for k in node.get("semanticId", {}).get("keys", [])), "")


@lru_cache(maxsize=len(TEMPLATES))
def _quick_start(number: str) -> dict:
    title, version, source = TEMPLATES[number]
    try:
        data = (RESOURCES / source).read_bytes()
        if source.endswith(".gz"):
            raw = gzip.decompress(data)
            obj, _ = parse_model(raw, "json")
        else:
            raw = data
            model, fmt, _, _ = unpack(data)
            obj, _ = parse_model(model, fmt)
        semantic_id = semantic(obj["submodels"][0])
    except (OSError, EOFError, zlib.error, StudioError, KeyError, IndexError) as exc:
        raise releases.ReleaseMismatch(
            "An installed quick start cannot be read."
        ) from exc
    return {
        "number": number,
        "title": title,
        "version": version,
        "environment": obj,
        "semanticId": semantic_id,
        "sha256": digest(raw),
    }


def catalogue(version: releases.Version | None = None) -> dict[str, dict]:
    # A v1 client needs only its original three files, even during a v2 rollout.
    expected = releases.pins(version) if version is not None else TEMPLATES
    return {key: _quick_start(key) for key in TEMPLATES if key in expected}


@lru_cache(maxsize=1)
def _guide_index() -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    # Direct review, inspection and delivery need the same integrity checks as
    # discovery, even when the caller never requested the browser catalogue.
    current = releases.select(releases.CURRENT, catalogue(), published.summaries())
    for key, entry in current.items():
        index.setdefault(entry["semanticId"], []).append(key)
    return index


def _matches_reference(
    sm: dict, reference: dict, template_id: str | None, *, shared_release: bool = False
) -> bool:
    if sm.get("semanticId") != reference:
        return False
    declared = sm.get("administration", {}).get("templateId")
    # Match the browser's codeOf when choosing among released guides. A
    # declared ID must select an exact candidate. A sole guide may omit its
    # ID, and a staged guide without an ID still vetoes an ambiguous match.
    return (
        declared is None
        or template_id == declared
        or (template_id is None and not shared_release)
    )


def template_of(sm: dict) -> str | None:
    semantic_id = semantic(sm)
    matches = _guide_index().get(semantic_id, [])
    if not matches:
        return None
    staged = published.staged_identities(semantic_id)
    if len(matches) == 1 and not staged:
        return matches[0]
    # IDTA reuses semantic keys across the general and battery templates.
    # Handover 2.0.3 and 2.0.4 even share a templateId. Preserve case, key
    # type and key order, and refuse an ambiguous or contradictory claim.
    # A staged candidate can rule out a match but can never be selected.
    if any(not ref or _matches_reference(sm, ref, tid) for ref, tid in staged):
        return None

    found = []
    for code in matches:
        if code in TEMPLATES:
            template = _quick_start(code)["environment"]["submodels"][0]
            reference = template["semanticId"]
            template_id = template.get("administration", {}).get("templateId")
        else:
            guide = published.summaries()[code]
            reference, template_id = guide["reference"], guide["templateId"]
        if _matches_reference(
            sm, reference, template_id, shared_release=len(matches) > 1
        ):
            found.append(code)
    return found[0] if len(found) == 1 else None


def source_for(code: str) -> dict:
    return _quick_start(code) if code in TEMPLATES else published.summaries()[code]


def definitions_for(code: str) -> list:
    if code in TEMPLATES:
        return _quick_start(code)["environment"]["conceptDescriptions"]
    return published.guide(code)["conceptDescriptions"]


def nodes(obj: Any, path: str = "") -> Iterator[tuple[str, dict]]:
    """Walk the typed tree with human-readable paths, including list positions."""
    if isinstance(obj, dict):
        if "modelType" in obj:
            yield path, obj
        for key, child in obj.items():
            if isinstance(child, (list, dict)):
                yield from nodes(child, f"{path}.{key}" if path else key)
    elif isinstance(obj, list):
        for i, child in enumerate(obj):
            yield from nodes(child, f"{path}[{i}]")


def field(sm: dict, name: str) -> dict:
    """Resolve guided Digital Nameplate v4 fields only in their declared scope."""
    items = sm.get("submodelElements", [])
    if name in {"StreetName", "StreetNo", "PostalCode", "CityName", "CountryCode"}:
        address = field(sm, "AddressInformation")
        if address.get("modelType") != "SubmodelElementCollection":
            return {}
        items = address.get("value", [])
    return next((item for item in items if item.get("idShort") == name), {})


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
        # IDTA 02066, Table 1 limits fractional seconds beyond xs:duration.
        if (
            number == "02066"
            and name == "currentValue"
            and el.get("valueType") == "xs:duration"
            and isinstance(value.get("value"), str)
            and re.search(r"\.[0-9]{13,}S$", value["value"])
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
    expected = _quick_start(number)["environment"]["submodels"][0]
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
    index: int
    submodel: dict
    code: str | None


def match_guides(obj: dict) -> tuple[GuideMatch, ...]:
    """Resolve each occurrence once, in supplier order, for this request only."""
    return tuple(
        GuideMatch(index, sm, template_of(sm))
        for index, sm in enumerate(obj.get("submodels", []))
    )


def template_checks(obj: dict) -> list[dict]:
    return check_guides(match_guides(obj))


def check_guides(matches: tuple[GuideMatch, ...]) -> list[dict]:
    result = []
    for index, sm, number in matches:
        path = f"submodels[{index}]"
        if not number:
            if semantic(sm) in _guide_index():
                result.append(
                    issue(
                        "template",
                        "This semantic ID is shared. Check the full reference and the exact template ID.",
                        f"{path}.administration.templateId",
                    )
                )
                continue
            if published.staged_identities(semantic(sm)):
                result.append(
                    issue(
                        "template",
                        "This template is installed but unreleased. Its field rules and definitions cannot be checked.",
                        path,
                    )
                )
                continue
            result.append(
                issue(
                    "template",
                    f"No pinned template for {sm.get('idShort') or sm['id']}. Field rules were not checked.",
                    path,
                    warning=True,
                )
            )
            continue
        if number in published.summaries():
            meta = published.summaries()[number]
            if not _matches_reference(sm, meta["reference"], meta["templateId"]):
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
                for message, location in islice(
                    published.check_fields(plan, sm, path), 100
                )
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
            continue
        source = _quick_start(number)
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
        expected_id = template.get("administration", {}).get("templateId")
        if not _matches_reference(sm, template["semanticId"], expected_id):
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
