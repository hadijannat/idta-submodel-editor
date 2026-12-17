"""File schemas shared by request authoring and the supplier review pipeline."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_REQUEST = 64 * 1024
MAX_RULES = 256
LANGUAGE = r"[a-z]{2,3}(-[A-Z]{2})?"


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


class BuyerV1(BuyerTerms):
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
    def whole_version(cls, value: object) -> int:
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


Buyer = BuyerV1 | BuyerV2
