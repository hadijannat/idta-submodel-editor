"""Buyer profile parsing and checks against the supplied, unmodified product."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .attachments import package_path, web_address
from .models import (
    GuideMatch,
    definitions_for,
    field,
    has_guided_values,
    issue,
    present,
    source_for,
)
from .package import Part
from .safety import ARTWORK, StudioError, media_type

NAMEPLATE_FIELDS = {
    "serial": "SerialNumber",
    "link": "UniqueProductIdentifier",
    "logo": "CompanyLogo",
    "marking": "Markings",
}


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


def _requested_files(match: GuideMatch, buyer: Buyer) -> Iterator[tuple[str, dict]]:
    """Retain the model location even when several markings share one file."""
    if "logo" in buyer.require:
        yield "CompanyLogo", field(match.submodel, "CompanyLogo")
    if "marking" not in buyer.require:
        return
    markings = field(match.submodel, "Markings")
    if markings.get("modelType") != "SubmodelElementList":
        return
    for index, row in enumerate(markings.get("value", [])):
        if row.get("modelType") != "SubmodelElementCollection":
            continue
        for child in row.get("value", []):
            if child.get("idShort") == "MarkingFile":
                yield f"submodels[{match.index}].Markings[{index}].MarkingFile", child


def _nameplate_checks(match: GuideMatch, buyer: Buyer, parts: list[Part]) -> list[dict]:
    nameplate = match.submodel
    result = []
    for rule, name in NAMEPLATE_FIELDS.items():
        if rule not in buyer.require:
            continue
        el = field(nameplate, name)
        if not present(el):
            result.append(issue("buyer", f"{buyer.name} requires {name}.", name))
        elif rule == "link" and not web_address(el.get("value"), https=True):
            result.append(issue("buyer", "Enter an HTTPS product link.", name))
    opaque = {
        part.path for part in parts if media_type(part.media) not in ARTWORK.values()
    }
    for path, requested in _requested_files(match, buyer):
        value = requested.get("value")
        if not isinstance(value, str) or not value or web_address(value):
            continue
        try:
            local = package_path(value)
        except (ValueError, UnicodeError):
            continue  # The file check already reports invalid package paths.
        if local in opaque:
            result.append(
                issue(
                    "buyer",
                    "Choose a PNG, JPEG, static SVG or PDF so the requested file can be checked.",
                    path,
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
    return result


def _required_guides(buyer: Buyer, by_code: dict[str, list[GuideMatch]]) -> list[dict]:
    result = []
    for flag, code in (
        ("technical", "02003"),
        ("handover", "02004"),
        ("materials", "02034"),
        ("manufacturing", "02066"),
    ):
        if flag not in buyer.require:
            continue
        if code == "02004" and any(
            source_for(key)["number"] == code for key in by_code
        ):
            continue
        if code not in by_code:
            result.append(issue("buyer", f"Add {source_for(code)['title']}.", code))
        elif code in {"02034", "02066"}:
            matches = by_code[code]
            if not any(has_guided_values(m.submodel, code) for m in matches):
                result.append(
                    issue(
                        "buyer",
                        "Enter at least one material value."
                        if code == "02034"
                        else "Add at least one process variable with a value.",
                        f"submodels[{matches[0].index}]",
                    )
                )
    return result


def _definition_checks(obj: dict, by_code: dict[str, list[GuideMatch]]) -> list[dict]:
    supplied = {cd["id"]: cd for cd in obj.get("conceptDescriptions", [])}
    result = []
    for code in by_code:
        source = source_for(code)
        # Omitted originals cannot satisfy a buyer asking for unchanged definitions.
        changed = len(source.get("omittedDefinitions", []))
        changed += sum(cd != supplied.get(cd["id"]) for cd in definitions_for(code))
        if changed:
            result.append(
                issue(
                    "buyer",
                    f"{changed} missing or changed definitions from IDTA {source['number']}.",
                    "definitions",
                )
            )
    return result


def buyer_checks(
    obj: dict, buyer: Buyer, parts: list[Part], matches: tuple[GuideMatch, ...]
) -> list[dict]:
    by_code: dict[str, list[GuideMatch]] = {}
    for match in matches:
        if match.code is not None:
            by_code.setdefault(match.code, []).append(match)

    plates = by_code.get("02006", [])
    needs_plate = (
        buyer.template == "02006-4.0"
        or bool(buyer.languages)
        or any(rule in NAMEPLATE_FIELDS for rule in buyer.require)
    )
    result = []
    if needs_plate and len(plates) > 1:
        result.append(
            issue(
                "buyer",
                "This request expects one Digital Nameplate. Separate the products or confirm the intended submodel with the buyer.",
                "",
            )
        )
    elif needs_plate and not plates:
        result.append(issue("buyer", "Add Digital Nameplate v4.0.", "02006"))
    elif needs_plate:
        result.extend(_nameplate_checks(plates[0], buyer, parts))

    result.extend(_required_guides(buyer, by_code))
    if "definitions" in buyer.require:
        result.extend(_definition_checks(obj, by_code))
    return result
