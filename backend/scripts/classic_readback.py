# SPDX-License-Identifier: MPL-2.0
"""Compare pinned input, request fields and downloaded bytes independently of hydration."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any
from zipfile import ZipFile

from aas_core3 import jsonization as j30
from aas_core3 import xmlization as x30
from aas_core3_1 import jsonization as j31
from aas_core3_1 import xmlization as x31
from app.services.occurrences import occurrence_id_shorts
from app.services.template_constraints import normalize_cardinality, qualifier_family
from app.utils.aas_verification import v30, v31
from basyx.aas import model as basyx_model
from basyx.aas.adapter import aasx
from defusedxml import ElementTree

_NUMERIC = re.compile(
    r"^xs:(?:decimal|float|double|byte|short|int|long|unsigned(?:Byte|Short|Int|Long)"
    r"|integer|(?:positive|negative|nonNegative|nonPositive)Integer)$"
)


def _declared_count(shape: dict) -> str | None:
    """A default in the UI is insufficient evidence for dropping a list."""
    counts = {
        normalize_cardinality(q.get("value"))
        for q in shape.get("qualifiers") or []
        if qualifier_family(q.get("type")) in ("cardinality", "multiplicity")
    }
    value = shape.get("cardinality")
    return value if counts == {value} else None


def _requires_rows(shape: dict) -> bool:
    match = re.fullmatch(r"\[([1-9]\d*)(?:\.\.([1-9]\d*|\*))?\]", _declared_count(shape) or "")
    if not match:
        return False
    lower, upper = match.groups()
    return upper in (None, "*") or int(upper) >= int(lower)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj: object) -> bytes:
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()


def read_source(package: bytes) -> tuple[dict, str, list[str], dict[str, str]]:
    """Only for the verified Git corpus. Every pin has one XML environment.

    Reading the XML directly preserves duplicate concept descriptions and works
    even if the package origin relationship is broken. OPC acceptance is tested
    separately on the entire unmodified package through the conformance API.
    """
    with ZipFile(BytesIO(package)) as archive:
        parts = [
            (name, archive.read(name))
            for name in archive.namelist()
            if name.lower().endswith(".xml")
        ]
        candidates = [
            (name, data)
            for name, data in parts
            if b"environment" in data[:2100]
            and ElementTree.fromstring(data, forbid_dtd=True).tag.endswith(
                "}environment"
            )
        ]
        if len(candidates) != 1:
            raise ValueError(f"Expected one XML model, found {len(candidates)}")
        name, raw = candidates[0]
        signature = ElementTree.fromstring(raw, forbid_dtd=True).tag
        if signature == "{https://admin-shell.io/aas/3/1}environment":
            version, reader, writer, sdk = "3.1", x31, j31, v31
        elif signature == "{https://admin-shell.io/aas/3/0}environment":
            version, reader, writer, sdk = "3.0", x30, j30, v30
        else:
            raise ValueError(f"Unsupported namespace {signature}")
        model = reader.environment_from_str(raw.decode("utf-8-sig"))
        original = {
            "/" + part: sha(archive.read(part))
            for part in archive.namelist()
            if part != name and not part.endswith(("/", ".rels"))
        }
        issues = [f"{issue.path} {issue.cause}" for issue in sdk.verify(model)]
        return writer.to_jsonable(model), version, issues, original


def read_output(data: bytes, fmt: str) -> tuple[dict, list[str], bytes | None]:
    """Read the exact downloaded part, keeping JSON values even if SDK verification fails."""
    raw, attachment = data, None
    if fmt != "json":
        name = "aasx/data.xml" if fmt == "aasx-xml" else "aasx/data.json"
        with ZipFile(BytesIO(data)) as archive:
            raw = archive.read(name)
        attachment = data
    document = None if fmt == "aasx-xml" else json.loads(raw)
    try:
        model = (
            x31.environment_from_str(raw.decode("utf-8-sig"))
            if document is None
            else j31.environment_from_jsonable(document)
        )
        if document is None:
            document = j31.to_jsonable(model)
        errors = [f"{issue.path} {issue.cause}" for issue in v31.verify(model)]
    except (
        ValueError,
        KeyError,
        TypeError,
        j31.DeserializationException,
        x31.DeserializationException,
    ) as exc:
        if document is None:
            raise
        errors = [f"{type(exc).__name__} {exc}"]
    for sm in document.get("submodels", []):
        sm.setdefault("kind", "Instance")
    return document, errors, attachment


def _keys(ref: dict | None) -> list:
    return [entry.get("value") for entry in (ref or {}).get("keys", [])]


def identity_issues(source: dict, doc: dict, metadata: dict) -> list[str]:
    aas_id, sm_id = metadata["aasId"], metadata["submodelId"]
    asset_id = metadata["globalAssetId"]
    owners = [s for s in doc.get("assetAdministrationShells", []) if s["id"] == aas_id]
    models = [sm for sm in doc.get("submodels", []) if sm["id"] == sm_id]
    issues = []
    original = {
        record["id"]
        for key in ("assetAdministrationShells", "submodels", "conceptDescriptions")
        for record in source.get(key, [])
    }
    original.update(
        owner["assetInformation"].get("globalAssetId")
        for owner in source.get("assetAdministrationShells", [])
    )
    if (
        original.intersection((aas_id, sm_id, asset_id))
        or len({aas_id, sm_id, asset_id}) != 3
    ):
        issues.append("reused identifier")
    if len(owners) != 1:
        issues.append("shell ID")
    else:
        info = owners[0].get("assetInformation", {})
        if (
            info.get("globalAssetId") != asset_id
            or info.get("assetKind") != metadata["assetKind"]
        ):
            issues.append("asset ID or kind")
        if not any(
            ref.get("type") == "ModelReference"
            and _keys(ref) == [sm_id]
            and ref["keys"][0].get("type") == "Submodel"
            for ref in owners[0].get("submodels", [])
        ):
            issues.append("shell reference")
    if len(models) != 1 or models[0].get("kind", "Instance") != "Instance":
        issues.append("submodel ID or kind")
    return issues


def concept_delta(source: dict, doc: dict) -> dict:
    """Compare every occurrence, even if a source repeats a concept identifier."""

    def counts(data):
        return Counter(
            (obj["id"], sha(canonical(obj)))
            for obj in data.get("conceptDescriptions", [])
        )

    before, after = counts(source), counts(doc)
    lost, new = before - after, after - before
    missing = Counter(key for key, _ in lost.elements())
    added = Counter(key for key, _ in new.elements())
    changed = missing & added
    return {
        "source": before.total(),
        "returned": after.total(),
        "exact": (before & after).total(),
        "missing": sorted((missing - changed).elements()),
        "added": sorted((added - changed).elements()),
        "changed": sorted(changed.elements()),
    }


def _declared_files(doc: dict) -> dict[str, set[str]]:
    """Read model-local parts independently from OPC relationships."""
    found: dict[str, set[str]] = {}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("modelType") == "File":
                add(node.get("value"), node.get("contentType"))
            thumb = node.get("defaultThumbnail")
            if thumb:
                add(thumb.get("path"), thumb.get("contentType"))
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    def add(path: str | None, media: str | None) -> None:
        if path and not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", path):
            found.setdefault(path, set()).add((media or "").lower())

    visit(doc)
    return found


def strict_reopen(package: bytes, doc: dict) -> list[str]:
    """Exercise the stock AASX reader without the editor's repair path."""
    objects = basyx_model.DictIdentifiableStore()
    files = aasx.DictSupplementaryFileContainer()
    try:
        with aasx.AASXReader(BytesIO(package), failsafe=False) as reader:
            reader.read_into(objects, files)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        LookupError,
    ) as exc:
        return [type(exc).__name__ + " during strict import"]
    wanted = Counter(
        obj["id"]
        for group in ("assetAdministrationShells", "submodels", "conceptDescriptions")
        for obj in doc.get(group) or []
    )
    issues = []
    if wanted != Counter(obj.id for obj in objects):
        issues.append("object inventory differs after strict import")
    declared = _declared_files(doc)
    if set(files) != set(declared):
        issues.append("attachment inventory differs after strict import")
    with ZipFile(BytesIO(package)) as archive:
        for path in sorted(set(files) & set(declared)):
            if declared[path] != {
                files.get_content_type(path).lower()
            } or files.get_sha256(path).hex() != sha(archive.read(path.lstrip("/"))):
                issues.append(f"file type or bytes differ after strict import {path}")
    return issues


def file_delta(
    data: bytes, source: dict[str, str], form: dict, fmt: str, doc: dict
) -> dict:
    """Check all relationships and uploaded parts directly against the ZIP, case included."""
    provided = {item["path"]: item["sha256"] for item in form.get("attachments", [])}
    expected = {**source, **provided}
    errors = []
    extension = "xml" if fmt == "aasx-xml" else "json"
    with ZipFile(BytesIO(data)) as archive:
        model = f"aasx/data.{extension}"
        relationships = f"aasx/_rels/data.{extension}.rels"
        names = archive.namelist()
        rels = (
            ElementTree.fromstring(archive.read(relationships))
            if relationships in names
            else []
        )
        targets = [
            r.attrib["Target"] for r in rels if r.attrib["Type"].endswith("/aas-suppl")
        ]
        declared = _declared_files(doc)
        if len(targets) != len(set(targets)):
            errors.append("duplicate supplemental relationships")
        for missing in sorted(set(declared) - set(targets)):
            errors.append(f"model file not related {missing}")
        for extra in sorted(set(targets) - set(declared)):
            errors.append(f"related file absent from model {extra}")
        for path in targets:
            if (
                names.count(path.lstrip("/")) != 1
                or path not in expected
                or sha(archive.read(path.lstrip("/"))) != expected[path]
            ):
                errors.append(f"changed or missing {path}")
        for path in sorted(set(provided) - set(targets)):
            errors.append(f"upload omitted {path}")
        extraneous = sorted(
            name
            for name in names
            if name not in {model, "aasx/aasx-origin", "[Content_Types].xml"}
            and not name.endswith(".rels")
            and "/" + name not in targets
        )
        if extraneous:
            errors.append("unlinked parts " + ", ".join(extraneous))
        return {
            "requested": len(provided),
            "targets": len(targets),
            "declared": len(declared),
            "issues": errors,
        }


def _equivalent(expected: Any, actual: Any, value_type: str | None) -> bool:
    if expected in (None, ""):
        return actual in (None, "")
    if _NUMERIC.fullmatch(value_type or ""):
        try:
            return Decimal(str(expected)) == Decimal(str(actual))
        except InvalidOperation:
            return False
    if value_type == "xs:boolean":
        return str(expected).lower() == str(actual).lower()
    return expected == actual


def _has_answer(data: Any) -> bool:
    """Distinguish an explicit clear from an answer, independently of the editor."""
    if not isinstance(data, dict):
        return False
    if data.get("items") or data.get("occurrences") or data.get("event") or data.get("capability"):
        return True
    for key in ("elements", "statements"):
        if any(_has_answer(child) for child in (data.get(key) or {}).values()):
            return True
    for key in ("value", "min", "max", "first", "second", "globalAssetId"):
        value = data.get(key)
        parts = value.values() if isinstance(value, dict) else [value]
        if any(part is not None and str(part).strip() for part in parts):
            return True
    return False


@dataclass
class DescriptionPlan:
    """Map source notes to requested output paths without consulting the download."""

    omitted: set[str] = field(default_factory=set)
    copies: dict[str, list[str]] = field(default_factory=dict)
    origins: dict[str, list[int]] = field(default_factory=dict)

    def members(self, elements: list, parent: str, positional: bool):
        if positional:
            positions = self.origins.get(parent, range(len(elements)))
            for index, source in enumerate(positions):
                # New list rows use the first source row as their prototype.
                if elements:
                    yield (
                        f"{parent}[{index}]",
                        elements[source if 0 <= source < len(elements) else 0],
                    )
            return
        for item in elements:
            path = f"{parent}.{item.get('idShort')}"
            if path not in self.omitted:
                yield path, item
                for extra in self.copies.get(path, []):
                    yield extra, item


@dataclass
class FieldComparison:
    """Walk the submitted shape, comparing every addressed field in the exported model."""

    source_id: str = ""
    instance_id: str = ""
    checked: int = 0
    issues: list[str] = field(default_factory=list)
    creating_instance: bool = False
    descriptions: DescriptionPlan = field(default_factory=DescriptionPlan)

    def compare(
        self, name: str, expected: Any, actual: Any, value_type: str | None = None
    ):
        self.checked += 1
        if not _equivalent(expected, actual, value_type):
            self.issues.append(name)

    def named(self, path: str, schema: list, values: dict, output: list):
        stencils = {item.get("idShort"): item for item in schema}
        by_name = {item.get("idShort"): item for item in output}
        if len(by_name) != len(output):
            self.issues.append(path + " (duplicate idShort)")
        groups: dict[str, list[str]] = {}
        for shape in schema:
            if shape.get("eitherOr"):
                groups.setdefault(shape["eitherOr"], []).append(shape["idShort"])
        cleared = set()
        for group, members in groups.items():
            if len(members) < 2:
                continue
            # Also check unsubmitted siblings. An untouched placeholder in
            # the download violates exclusivity even when every value matches.
            selected = [name for name in members if _has_answer(values.get(name))]
            actual = [name for name in members if name in by_name]
            self.checked += 1
            if len(selected) != 1 or actual != selected:
                self.issues.append(f"{path} (SMT/EitherOr {group})")
            cleared.update(set(members).difference(selected, actual))
            if self.creating_instance and len(selected) == 1:
                self.descriptions.omitted.update(
                    f"{path}.{key}" for key in members if key not in selected
                )
        reserved = set(stencils)
        for key, value in values.items():
            if key in cleared:
                continue
            shape = stencils.get(key, {})
            # Independently check the container and its row declaration.
            rows = shape.get("items") or []
            if (
                self.creating_instance
                and shape.get("modelType") == "SubmodelElementList"
                and value.get("items") == []
                and len(rows) == 1
                and _declared_count(shape) == "[0..1]"
                and _requires_rows(rows[0])
            ):
                self.descriptions.omitted.add(f"{path}.{key}")
                self.compare(
                    f"{path}.{key} (cleared optional list)", False, key in by_name
                )
                continue
            more = value.get("occurrences") or []
            names = [key, *occurrence_id_shorts(key, len(more), reserved)]
            reserved.update(names)
            if more:
                self.descriptions.copies[f"{path}.{key}"] = [
                    f"{path}.{name}" for name in names[1:]
                ]
            for name, submitted in zip(names, [value, *more], strict=True):
                self.element(f"{path}.{name}", shape, submitted, by_name.get(name))

    def element(self, path: str, shape: dict, submitted: dict, node: dict | None):
        kind = shape.get("modelType")
        if not node:
            self.issues.append(path + " (missing)")
            return
        expected_kind = submitted.get("modelType", kind)
        self.compare(path + ".modelType", expected_kind, node.get("modelType"))
        for key in ("semanticId", "semanticIdListElement", "valueId"):
            if submitted.get(key):
                self.compare(
                    path + "." + key, [submitted[key]], _keys(node.get(key))[-1:]
                )
        if kind == "Capability":
            originals = shape.get("capabilityMetadata") or {}
            for key, edits in (submitted.get("capability") or {}).items():
                expected = dict(originals.get(key, {}))
                for language, text in edits.items():
                    if text:
                        expected[language] = text
                    else:
                        expected.pop(language, None)
                translations = node.get(key) or []
                actual = {v["language"]: v["text"] for v in translations}
                if len(actual) != len(translations):
                    self.issues.append(path + "." + key + " (repeated language)")
                self.compare(path + "." + key, expected, actual)
        elif kind == "BasicEventElement":
            for key, text in (submitted.get("event") or {}).items():
                self.compare(path + "." + key, text or None, node.get(key))
        elif kind in {"SubmodelElementCollection", "Entity"}:
            group = "elements" if kind == "SubmodelElementCollection" else "statements"
            children = "value" if group == "elements" else group
            if submitted.get("globalAssetId"):
                self.compare(
                    path + ".globalAssetId",
                    submitted["globalAssetId"],
                    node.get("globalAssetId"),
                )
            self.named(
                path,
                shape.get(group) or [],
                submitted.get(group) or {},
                node.get(children) or [],
            )
        elif kind == "SubmodelElementList":
            actual = node.get("value") or []
            examples = shape.get("items") or []
            if not isinstance(submitted.get("items"), list):
                self.compare(path + ".count", len(examples), len(actual))
                return
            items = submitted["items"]
            self.compare(path + ".count", len(items), len(actual))
            origins: list[int] = []
            self.descriptions.origins[path] = origins
            if (
                not examples
                and items
                and shape.get("typeValueListElement")
                in {"SubmodelElement", "DataElement"}
            ):
                self.compare(
                    path + ".typeValueListElement",
                    "Property",
                    node.get("typeValueListElement"),
                )
                self.compare(
                    path + ".valueTypeListElement",
                    "xs:string",
                    node.get("valueTypeListElement"),
                )
            for n, value in enumerate(items):
                position = value.get("sourceItem", n)
                origins.append(position if type(position) is int else 0)
                self.element(
                    f"{path}[{n}]",
                    examples[position]
                    if type(position) is int and 0 <= position < len(examples)
                    else shape.get("itemTemplate") or {},
                    value,
                    actual[n] if n < len(actual) else None,
                )
        elif kind == "MultiLanguageProperty":
            # Browser forms carry empty controls for unfilled languages.
            # Only the input can have placeholders. Inspect every output row.
            translations = node.get("value") or []
            actual = {v["language"]: v["text"] for v in translations}
            if len({tag.casefold() for tag in actual}) != len(translations):
                self.issues.append(path + ".value (repeated language)")
            expected = {
                tag: text
                for tag, text in (submitted.get("value") or {}).items()
                if text is not None and str(text).strip()
            }
            self.compare(path + ".value", expected, actual)
        elif kind in {
            "RelationshipElement",
            "AnnotatedRelationshipElement",
            "ReferenceElement",
        }:
            for key in (
                ("value",) if kind == "ReferenceElement" else ("first", "second")
            ):
                if key in submitted:
                    actual = _keys(node.get(key))
                    wanted = submitted[key]
                    self.compare(
                        path + "." + key, wanted, actual[-1] if actual else None
                    )
                    target = (shape.get("referenceTargets") or {}).get(key)
                    if wanted and target:
                        prefix = list(target["prefix"])
                        if (
                            prefix
                            and prefix[0] == self.source_id
                            and node[key]["type"] == "ModelReference"
                        ):
                            prefix[0] = self.instance_id
                        self.compare(path + "." + key + ".prefix", prefix, actual[:-1])
            if "annotations" in submitted:
                children = node.get("annotations") or []
                definitions = shape.get("annotations") or []
                self.compare(
                    path + ".annotations", len(submitted["annotations"]), len(children)
                )
                for index, value in enumerate(submitted["annotations"]):
                    self.element(
                        f"{path}.annotations[{index}]",
                        definitions[index] if index < len(definitions) else {},
                        value,
                        children[index] if index < len(children) else None,
                    )
        elif kind in {"Property", "SubmodelElement", "Range", "File", "Blob"}:
            value_type = submitted.get("valueType") or shape.get("valueType")
            if value_type:
                self.compare(path + ".valueType", value_type, node.get("valueType"))
            for key in ("min", "max", "value", "contentType"):
                if key in submitted:
                    expected = submitted[key]
                    if (
                        kind == "Blob"
                        and key == "value"
                        and expected
                        and submitted.get("valueEncoding") != "base64"
                    ):
                        expected = base64.b64encode(expected.encode()).decode()
                    self.compare(
                        path + "." + key,
                        expected,
                        node.get(key),
                        value_type if key != "contentType" else None,
                    )


def _description_positions(
    elements: list,
    plan: DescriptionPlan,
    parent: str = "model",
    *,
    positional: bool = False,
):
    for path, item in plan.members(elements, parent, positional):
        if notes := item.get("description"):
            yield path, notes
        kind = item.get("modelType")
        if kind in {"SubmodelElementCollection", "SubmodelElementList"}:
            yield from _description_positions(
                item.get("value") or [],
                plan,
                path,
                positional=kind == "SubmodelElementList",
            )
        elif kind == "Entity":
            yield from _description_positions(item.get("statements") or [], plan, path)


def _check_description_lines(
    comparison: FieldComparison, source: dict, output: dict
) -> None:
    """Compare notes against the raw source before a reader can collapse languages."""
    delivered = None
    for path, notes in _description_positions(
        source.get("submodelElements") or [], comparison.descriptions
    ):
        languages = [note["language"] for note in notes]
        if len(set(languages)) == len(languages):
            continue
        if delivered is None:
            delivered = dict(
                _description_positions(
                    output.get("submodelElements") or [], DescriptionPlan()
                )
            )
        expected: dict[str, list[str]] = {}
        for note in notes:
            expected.setdefault(note["language"], []).append(note["text"])
        observed = delivered.get(path, [])
        actual = {note["language"]: note["text"] for note in observed}
        comparison.checked += len(notes)
        if len(observed) != len(actual) or actual != {
            lang: "\n".join(lines) for lang, lines in expected.items()
        }:
            comparison.issues.append(path + " (source description lines)")


def field_delta(
    schema: dict, form: dict, doc: dict, *, source: dict | None = None
) -> dict:
    target = form["metadata"]["submodelId"]
    sm = next((sm for sm in doc.get("submodels", []) if sm.get("id") == target), {})
    comparison = FieldComparison(
        schema.get("submodelId", ""),
        target,
        creating_instance=(
            schema.get("kind") == "Template"
            and sm.get("kind", "Instance") == "Instance"
        ),
    )
    comparison.named(
        "model", schema["elements"], form["elements"], sm.get("submodelElements") or []
    )
    if source:
        for original in source.get("submodels") or []:
            if original.get("id") == schema.get("submodelId"):
                _check_description_lines(comparison, original, sm)
    return {"checked": comparison.checked, "differences": comparison.issues}
