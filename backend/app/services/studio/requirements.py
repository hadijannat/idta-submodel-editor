"""Portable buyer request schemas and release-specific authoring checks."""

from __future__ import annotations

import re

from aas_core3 import types as t30
from aas_core3_1 import types as t31
from pydantic import ValidationError

from . import published, releases
from .aas_verification import v30, v31
from .attachments import web_address
from .buyer_schema import MAX_REQUEST, BuyerV2, GuideTerms, Rule
from .guide_integers import invalid_integer
from .models import compact, definitions_for, excessive_duration_precision
from .package import can_read_package
from .published import can_identifier, non_negative, numeric
from .requirement_fields import GuideField, field_catalogue, installed
from .safety import StudioError

MEDIA = r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}"


def _property(value: str, field: GuideField, target: str) -> bool:
    if field.valueType is None:
        return False
    if invalid_integer(
        {"modelType": "Property", "valueType": field.valueType, "value": value}
    ):
        return False
    if (
        (field.nonNegative and not non_negative(value))
        or (field.canIdentifier and not can_identifier(value))
        or (field.durationPrecision and excessive_duration_precision(value))
    ):
        return False
    if field.bounds:
        number = numeric(value)
        if number is None or not field.bounds[0] <= number <= field.bounds[1]:
            return False
    if target == "3.1":
        return v31.value_consistent_with_xsd_type(
            value, t31.DataTypeDefXSD(field.valueType)
        )
    return v30.value_consistent_with_xsd_type(
        value, t30.DataTypeDefXSD(field.valueType)
    )


def _rule_error(rule: Rule, field: GuideField, profile: BuyerV2) -> str | None:
    op, values = rule.operator, rule.values
    if op not in field.operators:
        return "Choose an operator supported by this field."
    if op == "https" and field.modelType == "File" and "embedded" in profile.require:
        return "A file cannot be both an HTTPS link and embedded in the package."
    if any(not re.search(r"[^\s\ufeff]", v) for v in values):
        return "Supply nonblank values."
    if op != "between" and len(set(values)) != len(values):
        return "Remove duplicate values."
    if op == "mediaTypes":
        if not all(re.fullmatch(MEDIA, v) for v in values):
            return "Use exact lowercase media types without parameters."
        if field.mediaTypes and not set(values).issubset(field.mediaTypes):
            return "Select media types permitted by the template."
    if op in ("equals", "oneOf", "between"):
        if not all(_property(v, field, profile.target) for v in values):
            return "Use values within the field type and template bounds."
        if op == "between":
            low, high = map(numeric, values)
            if low is None or high is None or low > high:
                return "Use finite limits in ascending order."
            if field.choices and not any(
                n is not None and low <= n <= high for n in map(numeric, field.choices)
            ):
                return "Include at least one permitted value within the limits."
        elif field.choices and not set(values).issubset(field.choices):
            return "Use the choices listed for this field."
    return None


def _dependent_values(terms: GuideTerms, fields: dict[str, GuideField]) -> None:
    """Check cross-field constraints declared by the installed guide."""
    required = {rule.field: rule for rule in terms.rules if rule.severity == "required"}
    for field in fields.values():
        if field.requiredNames:
            names = required.get(f"{field.field}[].variableName")
            if (
                names
                and names.scope == "every"
                and names.values
                and not set(field.requiredNames).issubset(names.values)
            ):
                raise StudioError(
                    f"{terms.guide}. Include all required calendar variable names."
                )
        if field.discriminator:
            selector = required.get(f"{field.field}.{field.discriminator}")
            if not selector or not selector.values:
                continue
            for name in fields[selector.field].choices:
                branch = required.get(f"{field.field}.{name}")
                if (
                    branch
                    and name not in selector.values
                    and "every" in (selector.scope, branch.scope)
                ):
                    raise StudioError(
                        f"{terms.guide}. Match the constraint type to the required branch."
                    )


def _bind(terms: GuideTerms, profile: BuyerV2, entry: dict) -> None:
    if not terms.rules:
        # Keep the integrity check even when no field descriptors are needed.
        if "environment" not in entry:
            published.plan_bytes(terms.guide)
        return
    fields = {f.field: f for f in field_catalogue(terms.guide, entry).fields}
    seen: set[str] = set()
    selected: dict[str, set[str]] = {}
    fixed: set[str] = set()
    for i, rule in enumerate(terms.rules, 1):
        where = f"{terms.guide}, rule {i}"
        field = fields.get(rule.field)
        if field is None or not field.operators:
            raise StudioError(f"{where}. Choose an available field in this release.")
        if rule.field in seen:
            raise StudioError(f"{where}. Use one rule per field.")
        seen.add(rule.field)
        if message := _rule_error(rule, field, profile):
            raise StudioError(f"{where}. {message}")
        if rule.severity == "recommended":
            continue
        if (
            terms.guide == "02006"
            and rule.field == "UniqueProductIdentifier"
            and "link" in profile.require
            and rule.values
            and not any(web_address(v, https=True) for v in rule.values)
        ):
            raise StudioError(
                f"{where}. Include an HTTPS address for the required product link."
            )
        for choice in field.alternatives:
            branches = selected.setdefault(choice.group, set())
            branches.add(choice.branch)
            # Each submodel must satisfy its own rules. Only separate occurrences
            # of a repeated parent can satisfy two different existential choices.
            if rule.scope == "every" or not choice.repeated:
                fixed.add(choice.group)
            if choice.group in fixed and len(branches) > 1:
                raise StudioError(
                    f"{where}. Choose one of the mutually exclusive branches."
                )

    _dependent_values(terms, fields)


def _definitions(profile: BuyerV2, entries: dict[str, dict]) -> None:
    """A buyer can only require originals that can coexist in one environment."""
    originals: dict[str, dict] = {}
    codes = [terms.guide for terms in profile.guides]
    # The v1 technical flag pins 02003. Handover permits either installed release.
    if "technical" in profile.require and "02003" not in codes:
        codes.append("02003")
    for code in codes:
        if entries[code].get("omittedDefinitions"):
            raise StudioError(
                f"{code} has omitted definitions. Original definitions are unavailable."
            )
        for cd in definitions_for(code):
            if originals.setdefault(cd["id"], cd) != cd:
                raise StudioError(
                    f"{code} has conflicting original definitions with another selected guide."
                )
    if "handover" in profile.require and not any(
        entries[k]["number"] == "02004" for k in codes
    ):
        if not any(
            not entry.get("omittedDefinitions")
            and all(originals.get(cd["id"], cd) == cd for cd in definitions_for(key))
            for key, entry in entries.items()
            if entry["number"] == "02004"
        ):
            raise StudioError(
                "The handover guides have conflicting original definitions."
            )


def validate_requirements(data: dict) -> BuyerV2:
    """Validate all pins before decompressing plans or using any submitted field."""
    if len(compact(data)) > MAX_REQUEST:
        raise StudioError("Keep the buyer request within 64 KiB.")
    try:
        profile = BuyerV2.model_validate(data)
    except ValidationError as exc:
        # Never include unknown keys, buyer data or Pydantic's input in errors.
        error = exc.errors(include_input=False, include_url=False)[0]
        if error["type"] == "value_error" and not error["loc"]:
            raise StudioError(str(error["ctx"]["error"])) from exc
        loc = error["loc"]
        at = ""
        if len(loc) > 1 and loc[0] == "guides" and isinstance(loc[1], int):
            at = f" at guide {loc[1] + 1}"
            if len(loc) > 3 and loc[2] == "rules" and isinstance(loc[3], int):
                at += f", rule {loc[3] + 1}"
        raise StudioError(f"Check the v2 buyer request structure{at}.") from exc
    entries = installed()
    pins = releases.pins(releases.CURRENT)
    for i, terms in enumerate(profile.guides, 1):
        if (
            pins.get(terms.guide) != terms.releaseHash
            or entries[terms.guide]["version"] != terms.version
        ):
            raise StudioError(
                f"Guide {i} does not match an installed release. Check its version and hash."
            )
    if "definitions" in profile.require:
        _definitions(profile, entries)
    for terms in profile.guides:
        _bind(terms, profile, entries[terms.guide])
    return profile


def validate_for_issue(data: dict) -> BuyerV2:
    """Validate a new order against the installed independent reader."""
    profile = validate_requirements(data)
    if "reader" in profile.require and not can_read_package(
        profile.target, profile.format
    ):
        raise StudioError(
            "AAS 3.0 XML in AASX cannot be issued with required BaSyx 2.1 read-back. "
            "Choose 3.1 or AASX JSON."
        )
    return profile
