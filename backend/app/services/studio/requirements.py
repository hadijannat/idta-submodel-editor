"""Portable buyer request schemas and release-specific authoring checks."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from aas_core3 import types as t30, verification as v30
from aas_core3_1 import types as t31, verification as v31
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from . import published, releases
from .attachments import web_address
from .guide_integers import invalid_integer
from .models import compact, definitions_for, excessive_duration_precision
from .published import can_identifier, non_negative, numeric
from .requirement_fields import GuideField, field_catalogue, installed
from .safety import StudioError

MAX_REQUEST = 64 * 1024
MAX_RULES = 256
LANGUAGE = r"[a-z]{2,3}(-[A-Z]{2})?"
MEDIA = r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}"


class BuyerTerms(BaseModel):
    """Portable, explicit buyer requirements. The template and metamodel are separate."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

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
        if any(not re.fullmatch(LANGUAGE, s) for s in values):
            raise ValueError("Use simple language codes such as en or de.")
        return values


class Buyer(BuyerTerms):
    schemaVersion: Literal[1]


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FieldRule(StrictRecord):
    field: str = Field(min_length=1, max_length=256)
    severity: Literal["required", "recommended"]
    scope: Literal["every", "any"]
    note: str = Field(max_length=280)


Operand = Annotated[str, Field(min_length=1, max_length=512)]


class PresenceRule(FieldRule):
    operator: Literal["present", "https"]
    values: list[Operand] = Field(max_length=0)


class ExactRule(FieldRule):
    operator: Literal["equals"]
    values: list[Operand] = Field(min_length=1, max_length=1)


class ChoiceRule(FieldRule):
    operator: Literal["oneOf", "mediaTypes"]
    values: list[Operand] = Field(min_length=1, max_length=128)


class LanguageRule(FieldRule):
    operator: Literal["languages"]
    values: list[Annotated[str, Field(pattern=f"^{LANGUAGE}$")]] = Field(
        min_length=1, max_length=12
    )


class IntervalRule(FieldRule):
    operator: Literal["between"]
    values: list[Operand] = Field(min_length=2, max_length=2)


Rule = Annotated[
    PresenceRule | ExactRule | ChoiceRule | LanguageRule | IntervalRule,
    Field(discriminator="operator"),
]


class GuideTerms(StrictRecord):
    guide: str = Field(min_length=1, max_length=48)
    version: str = Field(min_length=1, max_length=30)
    releaseHash: str = Field(pattern=r"^[a-f0-9]{64}$")
    rules: list[Rule] = Field(max_length=MAX_RULES)


class BuyerV2(BuyerTerms):
    """The file schema. Binding to the installed guides is a separate, mandatory step."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=False)
    schemaVersion: Literal[2]
    guides: list[GuideTerms] = Field(min_length=1, max_length=77)

    @field_validator("schemaVersion", mode="before")
    @classmethod
    def whole_version(cls, value: Any) -> Any:
        if type(value) is not int:
            raise ValueError("Use an integer schema version.")
        return value

    @model_validator(mode="after")
    def check_package(self) -> BuyerV2:
        if any(
            not re.search(r"[^\s\ufeff]", s) or s.strip() != s or not s.isprintable()
            for s in (self.name, self.version)
        ):
            raise ValueError("Check the buyer name and version.")
        for items in (self.languages, self.require, [g.guide for g in self.guides]):
            if len(set(items)) != len(items):
                raise ValueError("Remove duplicate package requirements or guides.")
        if self.format in ("json", "xml") and {"reader", "embedded"} & set(
            self.require
        ):
            raise ValueError("An independent reader or embedded files require AASX.")
        if sum(len(g.rules) for g in self.guides) > MAX_RULES:
            raise ValueError(f"Use at most {MAX_RULES} field rules in one request.")
        return self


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
