"""Delivery evidence describes the exact bytes returned to the caller."""

from __future__ import annotations

import io
import re
from collections import Counter
from collections.abc import Callable
from importlib.metadata import version
from itertools import islice
from typing import Any, Literal
from urllib.parse import urlsplit

from basyx.aas import model
from basyx.aas.adapter import aasx, json as basyx_json
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import plant, published, releases
from .material import material_id_differences
from .models import (
    ENGINES,
    FORMATS,
    catalogue,
    compact,
    definitions_for,
    field,
    has_guided_values,
    issue,
    legacy_iec_count,
    nodes,
    parse_model,
    present,
    serialize,
    source_for,
    template_checks,
    template_of,
    verify_model,
)
from .package import Part, archive, decode_files, pack, unpack
from .safety import (
    ARTWORK,
    AML_TYPES,
    MEDIA,
    MAX_MODEL,
    MAX_TOTAL,
    StudioError,
    b64,
    digest,
    media_type,
    read_json,
    safe_path,
)


class Buyer(BaseModel):
    """Portable, explicit buyer requirements. The template and metamodel are separate."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    schemaVersion: Literal[1]
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=30)
    template: Literal["02006-4.0", "any"]
    target: Literal["3.1", "3.0"]
    format: Literal["aasx-json", "aasx-xml", "json", "xml"]
    languages: list[str] = Field(max_length=12)
    require: list[
        Literal[
            "serial",
            "link",
            "logo",
            "marking",
            "embedded",
            "definitions",
            "technical",
            "handover",
            "materials",
            "manufacturing",
            "reader",
        ]
    ] = Field(max_length=11)

    @field_validator("languages")
    @classmethod
    def check_languages(cls, values: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", s) for s in values):
            raise ValueError("Use simple language codes such as en or de.")
        return values


def read_buyer(profile: Any) -> Buyer | None:
    if profile is None:
        return None
    try:
        return Buyer.model_validate(profile)
    except ValidationError as exc:
        raise StudioError(
            "Unsupported buyer request. Use a Supplier Studio v1 request with its original rules."
        ) from exc


def identities(obj: dict) -> list[str]:
    return (
        [s["id"] for s in obj.get("assetAdministrationShells", [])]
        + [
            s["assetInformation"].get("globalAssetId", "")
            for s in obj.get("assetAdministrationShells", [])
        ]
        + [sm["id"] for sm in obj.get("submodels", [])]
    )


def _identity_checks(obj: dict, peers: set[str]) -> list[dict]:
    shells = obj.get("assetAdministrationShells", [])
    subs = obj.get("submodels", [])
    if len(shells) != 1 or not subs:
        return [
            issue(
                "identity",
                "Product delivery needs one shell and at least one submodel.",
                "shell",
            )
        ]
    result = []
    ids = identities(obj)
    counts = Counter(ids)
    reserved = {
        value
        for entry in catalogue().values()
        for value in identities(entry["environment"])
    }
    reserved.update(t["sourceId"] for t in published.summaries().values())
    for index, value in enumerate(ids):
        path = ["shell", "asset"][index] if index < 2 else f"submodels[{index - 2}].id"
        if not value.strip() or value != value.strip():
            result.append(
                issue(
                    "identity",
                    "Provide a non-empty ID without surrounding spaces.",
                    path,
                )
            )
        elif value in reserved or "/SubmodelTemplate/" in value:
            result.append(
                issue(
                    "identity",
                    "Replace the inherited template ID with a product ID.",
                    path,
                )
            )
        elif counts[value] > 1 or value in peers:
            result.append(
                issue(
                    "identity", "This ID is already in use. Assign a distinct ID.", path
                )
            )
    linked = [ref.get("keys", []) for ref in shells[0].get("submodels", [])]
    links = [
        keys[0]["value"]
        for keys in linked
        if len(keys) == 1 and keys[0]["type"] == "Submodel"
    ]
    if len(linked) != len(links) or Counter(links) != Counter(sm["id"] for sm in subs):
        result.append(
            issue(
                "identity",
                "Each submodel must have one matching shell reference.",
                "shell",
            )
        )
    if any(sm.get("kind") == "Template" for sm in subs):
        result.append(
            issue("identity", "Create a product instance before delivery.", "shell")
        )
    return result


def _web_address(value: Any, *, https: bool = False) -> bool:
    if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return False
    try:
        url = urlsplit(value)
        return bool(
            url.scheme in (("https",) if https else ("https", "http"))
            and url.hostname
            and url.username is None
            and url.password is None
            and not url.netloc.endswith(":")
            and url.port != 0
        )
    except ValueError:
        return False


def _file_checks(obj: dict, parts: list[Part], embedded: bool) -> list[dict]:
    supplied = {p.path: p for p in parts if p.role != "metadata"}
    used = set()
    result = []
    for path, node in nodes(obj):
        if node["modelType"] == "File":
            value = node.get("value")
        elif node["modelType"] == "AssetAdministrationShell":
            node = node["assetInformation"].get("defaultThumbnail", {})
            value = node.get("path")
            path += ".assetInformation.defaultThumbnail"
        else:
            continue
        if not value:
            continue
        if value.startswith("/") or not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
            try:
                local = safe_path(value if value.startswith("/") else "/" + value)
            except (ValueError, UnicodeError):
                result.append(
                    issue(
                        "files",
                        "The package path is not a valid local reference.",
                        path,
                    )
                )
                continue
            used.add(local)
            if local not in supplied:
                result.append(issue("files", f"Select the missing file {value}.", path))
            elif (
                node.get("contentType")
                and supplied[local].media.lower() != node["contentType"].lower()
            ):
                result.append(
                    issue(
                        "files",
                        f"The media type of {value} differs from its AAS reference.",
                        path,
                    )
                )
        else:
            if _web_address(value):
                result.append(
                    issue(
                        "buyer" if embedded else "files",
                        "Embed this file for the buyer."
                        if embedded
                        else "External file link. Its content was not retrieved.",
                        path,
                        warning=not embedded,
                    )
                )
            else:
                result.append(
                    issue(
                        "files",
                        "Choose an attachment or use an absolute HTTP(S) URL.",
                        path,
                    )
                )
    projects: dict[str, plant.Project | None] = {}
    properties: set[str] = set()
    for i, sm in enumerate(obj.get("submodels", [])):
        if template_of(sm) != plant.GUIDE:
            continue
        if not properties:
            properties = plant.property_names()
        path = f"submodels[{i}]"
        project = None
        file = field(sm, "AutomationMLData")
        value = file.get("value")
        if file.get("modelType") == "File" and value and not _web_address(value):
            try:
                local = safe_path(value if value.startswith("/") else "/" + value)
            except StudioError:
                continue  # Reported by the package-path check above.
            if local in supplied:
                if local not in projects:
                    try:
                        if media_type(supplied[local].media) not in AML_TYPES:
                            raise StudioError(
                                "Select an AutomationML project for AutomationMLData."
                            )
                        projects[local] = plant.project(supplied[local].content)
                    except StudioError as exc:
                        projects[local] = None
                        result.append(issue("files", str(exc), path))
                project = projects[local]
        result.extend(
            issue("template", message, location)
            for message, location in islice(
                plant.check_links(sm, path, project, properties), 100
            )
        )
    for path, item in supplied.items():
        if media_type(item.media) not in MEDIA.values() and not projects.get(path):
            result.append(
                issue(
                    "files",
                    f"Preserved the bytes of {path}. This file type was not inspected.",
                    path,
                    warning=True,
                )
            )
        if path not in used and item.role == "file":
            result.append(
                issue(
                    "files",
                    f"Unreferenced supplementary file retained in the package · {path}",
                    warning=True,
                )
            )
    return result


def _requested_files(nameplate: dict, buyer: Buyer) -> list[dict]:
    """Only direct nameplate fields and each marking's own file satisfy a request."""
    files = []
    if "logo" in buyer.require:
        files.append(field(nameplate, "CompanyLogo"))
    markings = field(nameplate, "Markings")
    if (
        "marking" in buyer.require
        and markings.get("modelType") == "SubmodelElementList"
    ):
        for row in markings.get("value", []):
            if row.get("modelType") == "SubmodelElementCollection":
                files.extend(
                    child
                    for child in row.get("value", [])
                    if child.get("idShort") == "MarkingFile"
                )
    return files


def _buyer_checks(obj: dict, buyer: Buyer, parts: list[Part]) -> list[dict]:
    result = []
    templates = {template_of(sm): sm for sm in obj.get("submodels", [])}
    nameplate = templates.get("02006")
    if sum(template_of(sm) == "02006" for sm in obj.get("submodels", [])) > 1 and (
        buyer.template == "02006-4.0"
        or buyer.languages
        or {"serial", "link", "logo", "marking"}.intersection(buyer.require)
    ):
        result.append(
            issue(
                "buyer",
                "This request expects one Digital Nameplate. Separate the products or confirm the intended submodel with the buyer.",
                "",
            )
        )
        nameplate = None
    elif not nameplate and (
        buyer.template == "02006-4.0"
        or buyer.languages
        or {"serial", "link", "logo", "marking"}.intersection(buyer.require)
    ):
        result.append(issue("buyer", "Add Digital Nameplate v4.0.", "02006"))
    if nameplate:
        fallback = {
            "serial": "SerialNumber",
            "link": "UniqueProductIdentifier",
            "logo": "CompanyLogo",
            "marking": "Markings",
        }
        for rule, name in fallback.items():
            if rule not in buyer.require:
                continue
            el = field(nameplate, name)
            if not present(el):
                result.append(issue("buyer", f"{buyer.name} requires {name}.", name))
            elif rule == "link" and not _web_address(el.get("value"), https=True):
                result.append(issue("buyer", "Enter an HTTPS product link.", name))
        opaque = {
            part.path
            for part in parts
            if media_type(part.media) not in ARTWORK.values()
        }
        for requested in _requested_files(nameplate, buyer):
            value = requested.get("value")
            if not isinstance(value, str) or not value or _web_address(value):
                continue
            try:
                local = safe_path(value if value.startswith("/") else "/" + value)
            except (ValueError, UnicodeError):
                continue  # The file check already reports invalid package paths.
            if local in opaque:
                result.append(
                    issue(
                        "buyer",
                        "Choose a PNG, JPEG, static SVG or PDF so the requested file can be checked.",
                        requested["idShort"],
                    )
                )
        label = field(nameplate, "TypeNameOfProduct")
        values = (
            {
                row["language"].lower()
                for row in label.get("value", [])
                if row["text"].strip()
            }
            if label.get("modelType") == "MultiLanguageProperty"
            else set()
        )
        for locale in buyer.languages:
            if locale.lower() not in values:
                result.append(
                    issue(
                        "buyer",
                        f"Enter the product name in {locale.upper()}.",
                        "TypeNameOfProduct." + locale,
                    )
                )
    for flag, code in (
        ("technical", "02003"),
        ("handover", "02004"),
        ("materials", "02034"),
        ("manufacturing", "02066"),
    ):
        if flag not in buyer.require:
            continue
        if code == "02004" and any(
            key and source_for(key)["number"] == code for key in templates
        ):
            continue
        if code not in templates:
            result.append(issue("buyer", f"Add {catalogue()[code]['title']}.", code))
        elif code in {"02034", "02066"}:
            matches = [
                (i, sm)
                for i, sm in enumerate(obj.get("submodels", []))
                if template_of(sm) == code
            ]
            if not any(has_guided_values(sm, code) for _, sm in matches):
                result.append(
                    issue(
                        "buyer",
                        "Enter at least one material value."
                        if code == "02034"
                        else "Add at least one process variable with a value.",
                        f"submodels[{matches[0][0]}]",
                    )
                )
    if "definitions" in buyer.require:
        supplied = {cd["id"]: cd for cd in obj.get("conceptDescriptions", [])}
        for number in templates:
            if number is not None:
                definitions = definitions_for(number)
                # An omitted original cannot satisfy a buyer asking for
                # every unchanged definition, even when a replacement is valid.
                changed = len(source_for(number).get("omittedDefinitions", []))
                changed += sum(cd != supplied.get(cd["id"]) for cd in definitions)
                if changed:
                    result.append(
                        issue(
                            "buyer",
                            f"{changed} missing or changed definitions from IDTA {source_for(number)['number']}.",
                            "definitions",
                        )
                    )
    return result


def _comparison_view(value: Any, field_name: str = "") -> Any:
    """Compare two SDK views without rewriting either model or its exported bytes.

    Account for metamodel defaults and set-valued associations. Reference keys,
    ordinary values, list indices and the text of every definition remain exact.
    See IDTA 01001, HasKind, Qualifier and SubmodelElementList.
    """
    if isinstance(value, dict):
        item = {key: _comparison_view(v, key) for key, v in value.items()}
        if value.get("modelType") == "Submodel":
            item.setdefault("kind", "Instance")
        if value.get("modelType") == "SubmodelElementList":
            item.setdefault("orderRelevant", True)
        if field_name == "qualifiers":
            item.setdefault("kind", "ConceptQualifier")
        # Give each nested object a consistent key order for set comparison.
        return dict(sorted(item.items()))
    if isinstance(value, list):
        items = [_comparison_view(v, field_name) for v in value]
        if field_name in {
            "assetAdministrationShells",
            "submodels",
            "conceptDescriptions",
            "isCaseOf",
            "supplementalSemanticIds",
            # IDTA 01003-a v3.1.1, Value List Attributes. Compare the set of
            # complete pairs, preserving duplicates and value-to-ID bindings.
            "valueReferencePairs",
        } or (
            items
            and all(
                isinstance(v, dict) and "language" in v and "text" in v for v in items
            )
        ):
            return sorted(items, key=compact)
        return items
    return value


def _first_change(left: Any, right: Any, path: str = "environment") -> str | None:
    """Locate a difference without copying any supplier values into diagnostics."""
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(left.keys() | right.keys()):
            if key not in left or key not in right:
                return f"{path}.{key}"
            diff = _first_change(left[key], right[key], f"{path}.{key}")
            if diff:
                return diff
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return path
        for index, (a, b) in enumerate(zip(left, right)):
            diff = _first_change(a, b, f"{path}[{index}]")
            if diff:
                return diff
    elif left != right:
        return path
    return None


def _source_difference(obj: dict, independent: dict) -> str | None:
    """Compare as sets, then report root indices in the supplier's original order."""
    source = _comparison_view(obj)
    diff = _first_change(source, _comparison_view(independent))
    match = re.match(
        r"environment\.(submodels|assetAdministrationShells|conceptDescriptions)\[(\d+)\]",
        diff or "",
    )
    if diff and match:
        name, index = match.groups()
        identifier = source[name][int(index)]["id"]
        for i, item in enumerate(obj[name]):
            if item["id"] == identifier:
                return f"environment.{name}[{i}]" + diff[match.end() :]
    return diff


def _reader_message(reader: dict, obj: dict, target: str, fmt: str) -> str:
    if target == "3.0" and fmt == "aasx-xml" and reader.get("reason") == "KeyError":
        return (
            "BaSyx 2.1 requires the 3.1 XML namespace. "
            "For a second read of AAS 3.0, use an AASX with JSON."
        )
    diff = reader.get("firstDifference")
    if diff and ".qualifiers[" in diff and diff.endswith(".value"):
        return (
            "BaSyx returned a different qualifier value. It can omit an explicit false. "
            "Check the recipient's reader. The original model was kept."
        )
    if diff and diff.endswith(".specificAssetIds"):
        return (
            "BaSyx returned different entity asset identifiers. It can add an empty "
            "specificAssetIds array when the original has none. "
            "Check the recipient's reader. The original model was kept."
        )
    if diff and diff.endswith(".value"):
        row = next(
            (el for path, el in nodes(obj, "environment") if f"{path}.value" == diff),
            {},
        )
        if row.get("valueType") == "xs:duration":
            return (
                "BaSyx did not return this duration exactly. Check the original measurement. "
                "For zero use P0D. For exactly one hour use PT1H. No value was changed."
            )
        if row.get("valueType") in ("xs:float", "xs:double"):
            return (
                "BaSyx did not return this floating-point value exactly. Check precision "
                "and notation with the buyer. For example, 0 can return as 0.0. "
                "The original value was kept."
            )
        if row.get("valueType") == "xs:dateTime":
            return (
                "BaSyx did not return this timestamp exactly. Check the time zone and "
                "fractional seconds. For UTC, Z can return as +00:00. "
                "The original value was kept."
            )
    return "The independent reader could not confirm the entire model, identifiers and attachments."


def _independent(data: bytes, obj: dict, parts: list[Part]) -> dict:
    info = {
        "engine": "BaSyx Python " + version("basyx-python-sdk"),
        "status": "not-tested",
    }
    try:
        store: model.DictIdentifiableStore[model.Identifiable] = (
            model.DictIdentifiableStore()
        )
        files = aasx.DictSupplementaryFileContainer()
        with aasx.AASXReader(io.BytesIO(data), failsafe=False) as reader:
            reader.read_into(store, files)
        expected = {
            o["id"]
            for kind in (
                "assetAdministrationShells",
                "submodels",
                "conceptDescriptions",
            )
            for o in obj.get(kind, [])
        }
        observed = {o.id for o in store}
        wanted = {
            p.path: (digest(p.content), p.media) for p in parts if p.role == "file"
        }
        actual = {
            safe_path(name): (
                files.get_sha256(name).hex(),
                files.get_content_type(name),
            )
            for name in files
        }
        rendered = io.StringIO()
        basyx_json.write_aas_json_file(rendered, store)
        independent = read_json(rendered.getvalue().encode())
        first_change = _source_difference(obj, independent)
        model_match = first_change is None
        match = expected == observed and wanted == actual and model_match
        return {
            **info,
            "status": "passed" if match else "different",
            "modelMatches": model_match,
            "firstDifference": first_change,
            "identifiersMatch": expected == observed,
            "attachmentsMatch": wanted == actual,
            "identifiables": len(observed),
            "attachments": len(actual),
        }
    except Exception as exc:
        # A second reader is evidence, never a fallback for the normative model check.
        return {**info, "status": "unreadable", "reason": type(exc).__name__}


def inspect(data: bytes, fmt: str, target: str | None = None) -> dict:
    if fmt == "aasx":
        body, encoding, parts, notes = unpack(data)
        fmt += "-" + encoding
    else:
        body, encoding, parts, notes = data, fmt, [], []
    basis = (
        "xml-namespace"
        if encoding == "xml"
        else "delivery-report"
        if target
        else "default"
    )
    obj, target = parse_model(body, encoding, target or "3.1")
    if not obj.get("submodels") and not obj.get("assetAdministrationShells"):
        raise StudioError("This file has no shell or submodel to work on.")
    issues = [issue("files", message) for message in notes]
    issues += verify_model(obj, target)
    # Verify the registry before reading source IDs from the installed index.
    templates = template_checks(obj)
    issues += _identity_checks(obj, set()) + templates + _file_checks(obj, parts, False)
    try:
        decode_files([p.as_json() for p in parts])
    except StudioError as exc:
        raise StudioError(
            f"Unable to preserve the original attachment safely. {exc}"
        ) from exc
    return {
        "environment": obj,
        "files": [p.as_json() for p in parts],
        "source": {
            "sha256": digest(data),
            "size": len(data),
            "format": fmt,
            "target": target,
            "targetBasis": basis,
            "engine": ENGINES[target],
            "issues": issues[:150],
            "legacyIec61360": legacy_iec_count(obj, target),
            "materialIdDifferences": material_id_differences(obj),
        },
    }


def review(
    payload: dict, peers: set[str], *, include_data: bool = True
) -> tuple[dict, bytes | None]:
    obj = payload.get("environment")
    if not isinstance(obj, dict) or len(compact(obj)) > MAX_MODEL:
        raise StudioError("Provide one AAS environment under 6 MiB.")
    buyer = read_buyer(payload.get("buyer"))
    fmt = buyer.format if buyer else payload.get("format", "aasx-json")
    target = buyer.target if buyer else payload.get("target", "3.1")
    if target not in ENGINES or fmt not in FORMATS:
        raise StudioError("Select an AAS version and a supported serialization.")
    shell_format = fmt.startswith("aasx-")
    encoding = fmt.rsplit("-", 1)[-1]
    parts = decode_files(payload.get("files", []))
    report: dict[str, Any] = {
        "format": fmt,
        "target": target,
        "engine": ENGINES[target],
        "buyer": buyer.model_dump() if buyer else None,
        "parts": [part.as_json(include_data=False) for part in parts],
        "reader": {"status": "not-tested"},
        "issues": [],
        "roundtrip": False,
        "ready": False,
    }
    try:
        problems = verify_model(obj, target)
    except StudioError as exc:
        report["issues"] = [issue("model", str(exc), getattr(exc, "path", ""))]
        return report, None
    report["ids"] = identities(obj)
    report["definitions"] = len(obj.get("conceptDescriptions", []))
    report["legacyIec61360"] = legacy_iec_count(obj, target)
    report["materialIdDifferences"] = material_id_differences(obj)
    codes = [template_of(sm) for sm in obj.get("submodels", [])]
    report["templates"] = [source_for(c)["number"] if c else None for c in codes]
    report["templateSources"] = [
        {
            **{
                key: source_for(code)[key]
                for key in ("number", "title", "version", "semanticId", "sha256")
            },
            "submodel": i,
        }
        for i, code in enumerate(codes)
        if code
    ]
    problems += _identity_checks(obj, peers) + template_checks(obj)
    problems += _file_checks(
        obj, parts, buyer is not None and "embedded" in buyer.require
    )
    if buyer:
        problems += _buyer_checks(obj, buyer, parts)
    if payload.get("unresolvedInput"):
        problems.append(
            issue(
                "input",
                "Review the unresolved spreadsheet import notes before delivery.",
                "source",
            )
        )
    if not shell_format and parts:
        problems.append(
            issue(
                "files",
                "Standalone JSON and XML cannot include package files. Use AASX or replace attachments with external links.",
                "format",
            )
        )
    report["issues"] = sorted(
        problems, key=lambda problem: problem["severity"] != "error"
    )[:150]
    if any(p["severity"] == "error" for p in problems):
        return report, None
    serialized = serialize(obj, encoding, target)
    data = pack(serialized, encoding, parts) if shell_format else serialized
    if len(data) > MAX_TOTAL:
        raise StudioError("The resulting file exceeds 20 MiB.")
    if shell_format:
        model_bytes, read_format, read_parts, notes = unpack(data)
    else:
        model_bytes, read_format, read_parts, notes = data, encoding, [], []
    reopened, version_read = parse_model(model_bytes, read_format, target)
    if (
        notes
        or version_read != target
        or reopened != obj
        or sorted(read_parts, key=lambda p: p.path)
        != sorted(parts, key=lambda p: p.path)
        or verify_model(reopened, target)
    ):
        raise StudioError(
            "The delivered model or files changed during read-back. Download was blocked."
        )
    report.update(roundtrip=True, sha256=digest(data), size=len(data))
    if shell_format:
        report["reader"] = _independent(data, obj, parts)
    if report["reader"]["status"] != "passed" and (
        shell_format or (buyer and "reader" in buyer.require)
    ):
        required = bool(buyer and "reader" in buyer.require)
        report["issues"].append(
            issue(
                "buyer" if required else "reader",
                _reader_message(report["reader"], obj, target, fmt),
                report["reader"].get("firstDifference") or "",
                warning=not required,
            )
        )
        if required:
            return report, None
    report["ready"] = True
    if include_data:
        report["data"] = b64(data)
    return report, data


def batch(payload: dict, peers: set[str], check_connection: Callable[[], None]) -> dict:
    rows = payload.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise StudioError("Select between one and 100 products.")
    known: Counter[str] = Counter()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("environment"), dict):
            raise StudioError("Each row needs a named product and its environment.")
        try:
            known.update(identities(row["environment"]))
        except (KeyError, TypeError, AttributeError) as exc:
            raise StudioError("A product is missing its identity information.") from exc
    collisions = peers | {key for key, count in known.items() if count > 1}
    outcomes = []
    files = {}
    total = 0
    for i, row in enumerate(rows, start=1):
        check_connection()
        name = str(row.get("label") or f"Product {i}")[:120]
        entry: dict[str, Any] = {
            "index": i,
            "label": name,
            "sourceRow": row.get("sourceRow"),
        }
        try:
            report, data = review(row, collisions, include_data=False)
            entry["report"] = report
            if data is not None:
                ext = report["format"].split("-")[0]
                slug = (
                    re.sub(r"[^a-zA-Z0-9._-]+", "-", name).strip(".-")[:70] or "product"
                )
                key = f"{i:03d}-{slug}.{ext}"
                if total + len(data) > MAX_TOTAL:
                    raise StudioError(
                        "The combined download exceeds 20 MiB. Export this product separately."
                    )
                total += len(data)
                files[key] = data
                entry["file"] = key
        except releases.PlanUnavailable as exc:
            # Only rows using this plan fail. Preserve other files and the manifest.
            entry["report"] = {"ready": False, "issues": [issue("template", str(exc))]}
        except releases.ReleaseMismatch:
            # An inconsistent registry invalidates all matches in this batch.
            raise
        except StudioError as exc:
            entry["report"] = {"ready": False, "issues": [issue("input", str(exc))]}
        outcomes.append(entry)
    check_connection()
    files["manifest.json"] = compact({"products": outcomes})
    package = archive(files)
    return {
        "products": outcomes,
        "count": len(files) - 1,
        "sha256": digest(package),
        "data": b64(package),
    }
