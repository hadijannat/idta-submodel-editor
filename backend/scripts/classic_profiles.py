# SPDX-License-Identifier: MPL-2.0
"""Deterministic synthetic Classic inputs for the pinned IDTA release audit."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field

from app.services.template_constraints import list_item_bounds
from scripts.audit_template_coverage import (
    build_required_element,
    generate_default_form_data,
    generate_required_form_data,
    parse_cardinality,
    sample_count,
)
from scripts.build_studio_catalogue import sample_values

PROFILES = ("required", "full", "examples")
FORMATS = ("json", "aasx", "aasx-xml")


@dataclass
class FullProfile:
    """Visit optional structure, both occurrences and independent file bytes."""

    seed: str
    files: list[dict] = field(default_factory=list)
    exclusive: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)

    def children(self, schema: list[dict], parent: str = "") -> dict:
        result = {}
        selected = set()
        for item in schema:
            name = item["idShort"]
            path = f"{parent}.{name}" if parent else name
            group = item.get("eitherOr")
            if group:
                if group in selected:
                    self.exclusive.append(path)
                    continue
                selected.add(group)
            entry = self.element(item, path)
            if item.get("repeatable"):
                minimum, _ = parse_cardinality(item.get("cardinality"))
                total = max(2, sample_count(minimum))
                entry["occurrences"] = [
                    self.element(item, f"{path}#{i}") for i in range(2, total + 1)
                ]
            result[name] = entry
        return result

    def element(self, item: dict, path: str) -> dict:
        kind = item.get("modelType")
        if kind == "SubmodelElementCollection":
            value = {"elements": self.children(item.get("elements") or [], path)}
        elif kind == "SubmodelElementList":
            template = item.get("itemTemplate")
            existing = item.get("items") or []
            _, high = parse_cardinality(item.get("cardinality"))
            minimum, _ = list_item_bounds(item, populated=True)
            count = max(sample_count(minimum), len(existing), 2 if high is None or high > 1 else 1)
            if not template:
                self.unsupported.append(path + " (missing item schema)")
                return {"items": []}
            value = {
                "items": [
                    self.element(
                        existing[i] if i < len(existing) else template, f"{path}[{i}]"
                    )
                    for i in range(count)
                ]
            }
        elif kind == "Entity":
            value = {"statements": self.children(item.get("statements") or [], path)}
            if "self" in str(item.get("entityType")).lower():
                suffix = hashlib.sha256(path.encode()).hexdigest()[:16]
                value["globalAssetId"] = f"{self.seed}:entity:{suffix}"
        elif kind in {"Capability", "BasicEventElement"} and item.get("readOnly"):
            self.unsupported.append(f"{path} (read-only {kind})")
            value = {}
        elif kind == "Capability":
            value = {
                "capability": {
                    "displayName": {
                        "en": "Example part handling",
                        "de": "Beispiel für Teilehandhabung",
                    },
                    "description": {
                        "en": "Synthetic declaration for a round-trip check."
                    },
                }
            }
        elif kind == "BasicEventElement":
            value = {
                "event": {
                    "direction": "output",
                    "state": "on" if item.get("state") == "off" else "off",
                    "messageTopic": "example/round-trip",
                    "minInterval": "PT5S",
                    "maxInterval": "PT1M",
                }
            }
        elif kind == "File":
            index = len(self.files) + 1
            data = f"Synthetic text attachment {self.seed} {index} {path}\n".encode()
            part = f"/aasx/files/Review-{index:04d}.txt"
            self.files.append(
                {
                    "path": part,
                    "contentType": "text/plain",
                    "dataBase64": base64.b64encode(data).decode(),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
            value = {"value": part, "contentType": "text/plain"}
        elif kind == "SubmodelElement":
            # The abstract item placeholder has no concrete element for the editor
            # to clone. Exercise the missing capability, never count it as filled.
            self.unsupported.append(path + " (abstract list item)")
            value = {
                "modelType": "Property",
                "valueType": "xs:string",
                "value": "Example",
            }
        else:
            value = build_required_element(item, force=True) or {}
            for key, target in (item.get("referenceTargets") or {}).items():
                if target["kind"] == "id-short" and isinstance(value.get(key), str):
                    value[key] = value[key].strip()
            if kind == "AnnotatedRelationshipElement":
                value["annotations"] = [
                    self.element(child, f"{path}.{child['idShort']}")
                    for child in item.get("annotations") or []
                ]
            if kind == "Operation":
                self.unsupported.append(f"{path} (read-only {kind})")
        for key in ("semanticId", "semanticIdListElement"):
            if item.get(key):
                value.setdefault(key, item[key])
        return value


def build_profile(schema: dict, line: str, profile: str) -> tuple[dict, dict]:
    """Return one form and its coverage exclusions. Leave business examples alone."""
    seed = f"urn:example:idta:{line.replace('@', ':')}:{profile}"
    details: dict = {"exclusiveAlternatives": [], "unsupported": []}
    if profile == "examples":
        form = generate_default_form_data(schema)
    elif profile == "required":
        form = generate_required_form_data(schema)
        sample_values(schema, form)
    elif profile == "full":
        generator = FullProfile(seed)
        form = {"elements": generator.children(schema["elements"])}
        sample_values(schema, form)
        if generator.files:
            form["attachments"] = generator.files
        details = {
            "exclusiveAlternatives": generator.exclusive,
            "unsupported": generator.unsupported,
        }
    else:
        raise ValueError(f"Unknown profile {profile}")
    form["metadata"] = {
        "aasId": seed + ":shell",
        "globalAssetId": seed + ":asset",
        "assetKind": "Instance",
        "submodelId": seed + ":model",
    }
    return form, details
