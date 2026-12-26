# SPDX-License-Identifier: MPL-2.0
"""
Numbers in the classic editor keep every digit.

A browser reads a JSON number as a double, which holds integers exactly only
up to 2**53. These tests send a template through the parser, through JSON as
a browser reads it, back through validation and the hydrator, and read the
written package with BaSyx.
"""

import json
import math
import re
import time
import zipfile
from decimal import Decimal
from io import BytesIO

import pytest
from pydantic import ValidationError
from basyx.aas import model
from basyx.aas.adapter import aasx

from fastapi.testclient import TestClient

from app.config import get_settings
from app.dependencies import get_fetcher
from app.main import app
from app.schemas.ui_schema import AllowedRangeSchema, ElementSchema
from app.services.hydrator import HydratorService
from app.services.parser import ParserService, serialize_xsd_value
from app.services.template_constraints import extract_constraints, parse_allowed_range
from app.services.validation import validate_form_data

D = model.datatypes
ABOVE_SAFE = 9007199254740993  # 2**53 + 1: the first integer a double cannot hold
LONG_MIN, LONG_MAX = -(2**63), 2**63 - 1
UNSIGNED_LONG_MAX = 2**64 - 1
TEMPLATE_ID = "https://example.org/SubmodelTemplate/Exact/1/0"
SHELL_ID = "urn:test:exact:aas"
DEFINITION_ID = "0173-1#02-AAA001#001"
SUPPLEMENT = b"%PDF-1.4 exact values"


def _ref(value: str) -> model.ExternalReference:
    return model.ExternalReference(
        key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, value),)
    )


def _qualifier(type_: str, value: str) -> model.Qualifier:
    return model.Qualifier(type_=type_, value_type=D.String, value=value)


def _property(id_short, value_type, value=None, *qualifiers, semantic_id=None):
    return model.Property(
        id_short=id_short,
        value_type=value_type,
        value=value,
        semantic_id=_ref(semantic_id or f"urn:test:exact:{id_short}"),
        qualifier=list(qualifiers),
    )


def _elements():
    def optional():
        return _qualifier("SMT/Cardinality", "ZeroToOne")

    return [
        _property("Serial", D.Long, D.Long(ABOVE_SAFE), semantic_id=DEFINITION_ID),
        _property("Counter", D.UnsignedLong, D.UnsignedLong(UNSIGNED_LONG_MAX)),
        _property("Lowest", D.Long, D.Long(LONG_MIN)),
        _property("Whole", D.Integer, 12345678901234567890123),
        _property("Small", D.Int, 42),
        _property(
            "Limited",
            D.UnsignedLong,
            None,
            _qualifier("SMT/AllowedRange", f"[{ABOVE_SAFE - 1}, {ABOVE_SAFE}]"),
            optional(),
        ),
        _property("Ratio", D.Decimal, Decimal("0.1000000000000000055511151231257827")),
        _property("Reading", D.Double, 2.5),
        _property("Short", D.Short, None, optional()),
        _property("Byte", D.Byte, None, optional()),
        _property("Positive", D.PositiveInteger, None, optional()),
        _property("Factor", D.Decimal, None, optional()),
        _property("Level", D.Double, None, optional()),
        _property("Note", D.String, None, optional()),
        model.Range(
            id_short="Window",
            value_type=D.Long,
            min=D.Long(ABOVE_SAFE),
            max=D.Long(LONG_MAX),
            semantic_id=_ref("urn:test:exact:Window"),
        ),
        model.Range(
            id_short="Span",
            value_type=D.UnsignedLong,
            semantic_id=_ref("urn:test:exact:Span"),
            qualifier=[_qualifier("SMT/Cardinality", "ZeroToMany")],
        ),
        model.File(
            id_short="Manual",
            content_type="application/pdf",
            value="/aasx/files/manual.pdf",
            semantic_id=_ref("urn:test:exact:Manual"),
        ),
    ]


def _template() -> bytes:
    submodel = model.Submodel(
        id_=TEMPLATE_ID,
        id_short="ExactValues",
        kind=model.ModellingKind.TEMPLATE,
        semantic_id=_ref("urn:test:exact:submodel"),
        submodel_element=_elements(),
    )
    shell = model.AssetAdministrationShell(
        id_=SHELL_ID,
        id_short="ExactShell",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.TYPE, global_asset_id="urn:test:exact:asset"
        ),
        submodel={model.ModelReference.from_referable(submodel)},
    )
    definition = model.ConceptDescription(
        id_=DEFINITION_ID,
        id_short="SerialDefinition",
        embedded_data_specifications=[
            model.EmbeddedDataSpecification(
                data_specification=_ref(
                    "https://admin-shell.io/DataSpecificationTemplates/DataSpecificationIEC61360/3"
                ),
                data_specification_content=model.DataSpecificationIEC61360(
                    preferred_name=model.PreferredNameTypeIEC61360({"en": "Serial"}),
                    definition=model.DefinitionTypeIEC61360(
                        {"en": "The serial number."}
                    ),
                ),
            )
        ],
    )
    files = aasx.DictSupplementaryFileContainer()
    files.add_file("/aasx/files/manual.pdf", BytesIO(SUPPLEMENT), "application/pdf")
    output = BytesIO()
    with aasx.AASXWriter(output) as writer:
        writer.write_all_aas_objects(
            "/aasx/data.xml",
            model.DictObjectStore([shell, submodel, definition]),
            files,
            write_json=False,
        )
    return output.getvalue()


def _as_a_browser_reads(data):
    """JSON.parse keeps a number as a double. Text is left alone."""

    def rounded(digits: str) -> int:
        number = int(digits)
        return number if abs(number) <= 2**53 else int(float(digits))

    return json.loads(json.dumps(data, allow_nan=False), parse_int=rounded)


def _schema(package: bytes | None = None) -> dict:
    return ParserService().parse_aasx_to_ui_schema(package or _template())


def _by_id(schema: dict) -> dict:
    return {element["idShort"]: element for element in schema["elements"]}


def _form(schema: dict) -> dict:
    """The values the editor holds after it loads a schema and nothing is typed."""
    elements = {}
    for element in schema["elements"]:
        if element["modelType"] == "Range":
            elements[element["idShort"]] = {
                "min": element.get("min"),
                "max": element.get("max"),
            }
        elif element["modelType"] == "File":
            elements[element["idShort"]] = {
                "value": element.get("value"),
                "contentType": element.get("contentType"),
            }
        else:
            elements[element["idShort"]] = {"value": element.get("value")}
    return {"elements": elements}


def _read_back(package: bytes):
    """Read a written package with BaSyx, failing on anything it cannot read."""
    store: model.DictObjectStore = model.DictObjectStore()
    files = aasx.DictSupplementaryFileContainer()
    with aasx.AASXReader(BytesIO(package), failsafe=False) as reader:
        reader.read_into(store, files)
    submodel = next(item for item in store if isinstance(item, model.Submodel))
    return (
        store,
        files,
        {element.id_short: element for element in submodel.submodel_element},
    )


def _save(form: dict, kind="template") -> bytes:
    return HydratorService().hydrate_submodel(_template(), form, kind)


def _codes(form: dict, schema: dict | None = None) -> set[tuple[str, str]]:
    errors, _ = validate_form_data(schema or _schema(), form)
    return {(error.field, error.code) for error in errors}


def _with(**values) -> dict:
    form = _form(_as_a_browser_reads(_schema()))
    for id_short, value in values.items():
        form["elements"][id_short] = (
            value if isinstance(value, dict) else {"value": value}
        )
    return form


class TestTheSchemaABrowserReads:
    def test_a_wide_integer_is_sent_as_its_digits(self):
        elements = _by_id(_schema())

        assert elements["Serial"]["value"] == str(ABOVE_SAFE)
        assert elements["Counter"]["value"] == str(UNSIGNED_LONG_MAX)
        assert elements["Lowest"]["value"] == str(LONG_MIN)
        assert elements["Whole"]["value"] == "12345678901234567890123"
        assert elements["Window"]["min"] == str(ABOVE_SAFE)
        assert elements["Window"]["max"] == str(LONG_MAX)

    def test_an_ordinary_number_is_still_a_number(self):
        elements = _by_id(_schema())

        assert elements["Small"]["value"] == 42
        assert elements["Small"]["inputType"] == "number"
        assert elements["Small"]["constraints"] == {"min": -(2**31), "max": 2**31 - 1}
        assert elements["Reading"]["value"] == 2.5
        assert elements["Serial"]["inputType"] == "number"
        assert elements["Serial"]["step"] == "1"

    @pytest.mark.parametrize("number", [2**53 - 1, -(2**53) + 1, 0, -1])
    def test_the_largest_safe_integers_stay_numbers(self, number):
        package = _save(_with(Whole=str(number)))

        assert _by_id(_schema(package))["Whole"]["value"] == number

    @pytest.mark.parametrize("number", [2**53, -(2**53), 2**53 + 1])
    def test_the_first_unsafe_integers_become_digits(self, number):
        package = _save(_with(Whole=str(number)))

        assert _by_id(_schema(package))["Whole"]["value"] == str(number)

    def test_nothing_in_the_schema_is_rounded_by_a_browser(self):
        schema = _schema()

        assert _as_a_browser_reads(schema) == json.loads(json.dumps(schema))

    def test_the_allowed_range_keeps_every_digit(self):
        limited = _by_id(_schema())["Limited"]

        assert limited["allowedRange"] == {
            "min": str(ABOVE_SAFE - 1),
            "max": str(ABOVE_SAFE),
        }

    def test_the_api_model_carries_the_range_as_text(self):
        limited = _by_id(_schema())["Limited"]

        sent = ElementSchema.model_validate(limited).model_dump(mode="json")

        assert sent["allowedRange"] == {
            "min": str(ABOVE_SAFE - 1),
            "max": str(ABOVE_SAFE),
        }

    def test_the_api_model_reads_a_range_that_was_stored_as_numbers(self):
        assert AllowedRangeSchema(min=0, max=63).model_dump() == {
            "min": "0",
            "max": "63",
        }
        assert AllowedRangeSchema(min=0.5, max=None).model_dump() == {
            "min": "0.5",
            "max": None,
        }
        # Plain digits, not the way Python prints the number.
        assert AllowedRangeSchema(min=2.0, max=1e22).model_dump() == {
            "min": "2",
            "max": "10000000000000000000000",
        }
        assert AllowedRangeSchema(min=Decimal("1E+2"), max=2**64 - 1).model_dump() == {
            "min": "100",
            "max": "18446744073709551615",
        }
        assert AllowedRangeSchema(min=float("inf"), max=None).min is None
        assert AllowedRangeSchema(min=UNSIGNED_LONG_MAX).min == str(UNSIGNED_LONG_MAX)
        assert AllowedRangeSchema(min="0", max="63").model_dump() == {
            "min": "0",
            "max": "63",
        }

    def test_true_and_false_are_not_limits(self):
        for flag in (True, False):
            with pytest.raises(ValidationError):
                AllowedRangeSchema(min=flag)
            with pytest.raises(ValidationError):
                AllowedRangeSchema(max=flag)

    def test_true_and_false_stay_what_they_are(self):
        assert serialize_xsd_value(True) is True
        assert serialize_xsd_value(False) is False
        # A whole number that happens to be 1 or 0 is still a number.
        assert serialize_xsd_value(D.Long(1)) == 1
        assert type(serialize_xsd_value(D.Long(1))) is int
        assert serialize_xsd_value(D.UnsignedLong(UNSIGNED_LONG_MAX)) == str(
            UNSIGNED_LONG_MAX
        )
        assert serialize_xsd_value(2.5) == 2.5
        assert serialize_xsd_value(None) is None


class TestSavingWithoutTyping:
    def test_wide_integers_are_written_unchanged(self):
        form = _form(_as_a_browser_reads(_schema()))

        assert _codes(form) == set()
        _, _, written = _read_back(_save(form))

        assert written["Serial"].value == ABOVE_SAFE
        assert written["Counter"].value == UNSIGNED_LONG_MAX
        assert written["Lowest"].value == LONG_MIN
        assert written["Whole"].value == 12345678901234567890123
        assert written["Small"].value == 42
        assert written["Reading"].value == 2.5
        assert (written["Window"].min, written["Window"].max) == (ABOVE_SAFE, LONG_MAX)
        assert written["Ratio"].value == Decimal("0.1000000000000000055511151231257827")

    def test_the_written_types_are_the_template_types(self):
        _, _, written = _read_back(_save(_form(_as_a_browser_reads(_schema()))))

        assert written["Serial"].value_type is D.Long
        assert written["Counter"].value_type is D.UnsignedLong
        assert written["Whole"].value_type is D.Integer
        assert written["Window"].value_type is D.Long

    def test_identity_definitions_and_files_are_kept(self):
        store, files, written = _read_back(_save(_form(_as_a_browser_reads(_schema()))))

        submodel = next(item for item in store if isinstance(item, model.Submodel))
        shell = next(
            item for item in store if isinstance(item, model.AssetAdministrationShell)
        )
        definition = store.get_identifiable(DEFINITION_ID)
        assert submodel.id == TEMPLATE_ID
        assert shell.id == SHELL_ID
        assert [reference.key[-1].value for reference in shell.submodel] == [
            TEMPLATE_ID
        ]
        assert written["Serial"].semantic_id == _ref(DEFINITION_ID)
        assert written["Window"].semantic_id == _ref("urn:test:exact:Window")
        content = definition.embedded_data_specifications[0].data_specification_content
        assert dict(content.definition) == {"en": "The serial number."}
        assert written["Manual"].value == "/aasx/files/manual.pdf"
        manual = BytesIO()
        files.write_file("/aasx/files/manual.pdf", manual)
        assert manual.getvalue() == SUPPLEMENT

    def test_an_instance_keeps_the_values_too(self):
        store, files, written = _read_back(
            _save(_form(_as_a_browser_reads(_schema())), "instance")
        )

        assert written["Serial"].value == ABOVE_SAFE
        assert written["Counter"].value == UNSIGNED_LONG_MAX
        assert (written["Window"].min, written["Window"].max) == (ABOVE_SAFE, LONG_MAX)
        # The instance gets an identifier of its own, names the template it
        # was made from, and the shell points at the instance.
        submodel = next(item for item in store if isinstance(item, model.Submodel))
        shell = next(
            item for item in store if isinstance(item, model.AssetAdministrationShell)
        )
        assert submodel.id != TEMPLATE_ID
        assert submodel.administration.template_id == TEMPLATE_ID
        assert submodel.kind is model.ModellingKind.INSTANCE
        assert [reference.key[-1].value for reference in shell.submodel] == [
            submodel.id
        ]
        assert written["Serial"].semantic_id == _ref(DEFINITION_ID)
        manual = BytesIO()
        files.write_file("/aasx/files/manual.pdf", manual)
        assert manual.getvalue() == SUPPLEMENT

    def test_a_second_save_changes_nothing(self):
        first = _save(_form(_as_a_browser_reads(_schema())))
        second_schema = _as_a_browser_reads(_schema(first))

        _, _, written = _read_back(
            HydratorService().hydrate_submodel(first, _form(second_schema), "template")
        )

        assert written["Serial"].value == ABOVE_SAFE
        assert written["Counter"].value == UNSIGNED_LONG_MAX
        assert written["Lowest"].value == LONG_MIN


class TestTypedValues:
    @pytest.mark.parametrize(
        ("id_short", "typed", "expected"),
        [
            ("Serial", str(ABOVE_SAFE + 2), ABOVE_SAFE + 2),
            ("Serial", str(LONG_MAX), LONG_MAX),
            ("Serial", str(LONG_MIN), LONG_MIN),
            ("Counter", "0", 0),
            ("Counter", str(UNSIGNED_LONG_MAX), UNSIGNED_LONG_MAX),
            ("Counter", str(LONG_MAX + 1), LONG_MAX + 1),
            ("Whole", "-" + "9" * 40, -int("9" * 40)),
            ("Small", 7, 7),
            ("Small", "7", 7),
            ("Small", " 7 ", 7),
            ("Small", "7.0", 7),
            ("Small", "1e3", 1000),
            ("Short", "-32768", -32768),
            ("Byte", "127", 127),
            ("Positive", "1", 1),
            ("Limited", str(ABOVE_SAFE), ABOVE_SAFE),
            ("Limited", str(ABOVE_SAFE - 1), ABOVE_SAFE - 1),
            ("Ratio", "0.30000000000000000001", Decimal("0.30000000000000000001")),
            ("Ratio", 0.1, Decimal("0.1")),
            ("Reading", "1e3", 1000.0),
        ],
    )
    def test_a_value_within_the_limits_is_written_exactly(
        self, id_short, typed, expected
    ):
        form = _with(**{id_short: typed})

        assert _codes(form) == set()
        _, _, written = _read_back(_save(form))

        assert written[id_short].value == expected
        declared = _read_back(_template())[2][id_short].value_type
        assert written[id_short].value_type is declared
        assert type(written[id_short].value) is declared

    @pytest.mark.parametrize(
        ("id_short", "typed", "code"),
        [
            ("Serial", str(LONG_MAX + 1), "out_of_range"),
            ("Serial", str(LONG_MIN - 1), "out_of_range"),
            ("Serial", str(UNSIGNED_LONG_MAX), "out_of_range"),
            ("Counter", "-1", "out_of_range"),
            ("Counter", str(UNSIGNED_LONG_MAX + 1), "out_of_range"),
            ("Small", str(2**31), "out_of_range"),
            ("Small", str(-(2**31) - 1), "out_of_range"),
            ("Short", "32768", "out_of_range"),
            ("Short", "-32769", "out_of_range"),
            ("Byte", "128", "out_of_range"),
            ("Byte", "-129", "out_of_range"),
            ("Positive", "0", "out_of_range"),
            ("Serial", f"{ABOVE_SAFE}.5", "type_mismatch"),
            ("Serial", "abc", "type_mismatch"),
            ("Serial", "Infinity", "type_mismatch"),
            ("Serial", "NaN", "type_mismatch"),
            ("Counter", "12.5", "type_mismatch"),
            ("Short", "1.5", "type_mismatch"),
            ("Byte", "x", "type_mismatch"),
            ("Small", "0x10", "type_mismatch"),
            ("Ratio", "NaN", "type_mismatch"),
            ("Ratio", "Infinity", "type_mismatch"),
            ("Ratio", "abc", "type_mismatch"),
        ],
    )
    def test_a_value_outside_the_limits_is_refused(self, id_short, typed, code):
        form = _with(**{id_short: typed})

        assert _codes(form) == {(id_short, code)}
        with pytest.raises(ValueError, match=f"Invalid value for property {id_short}:"):
            _save(form)

    @pytest.mark.parametrize(
        "typed", [ABOVE_SAFE + 1, ABOVE_SAFE - 2, 0, UNSIGNED_LONG_MAX]
    )
    def test_a_value_outside_the_declared_range_is_refused(self, typed):
        assert _codes(_with(Limited=str(typed))) == {("Limited", "out_of_range")}

    def test_the_refusal_names_the_exact_limit(self):
        errors, _ = validate_form_data(_schema(), _with(Serial=str(LONG_MAX + 1)))
        assert [error.message for error in errors] == [
            f"Value must be at most {LONG_MAX} (range of the value type)"
        ]

        errors, _ = validate_form_data(_schema(), _with(Limited=str(ABOVE_SAFE + 1)))
        assert [error.message for error in errors] == [
            f"Value must be at most {ABOVE_SAFE} (allowed range)"
        ]

        errors, _ = validate_form_data(_schema(), _with(Small=str(2**31)))
        assert [error.message for error in errors] == [
            f"Value must be at most {2**31 - 1} (range of the value type)"
        ]

    def test_a_double_may_still_be_infinite_and_is_checked_against_a_range(self):
        schema = _schema()
        _by_id(schema)["Reading"]["allowedRange"] = {"min": "0", "max": "63"}

        assert _codes(_with(Reading="INF"), schema) == {("Reading", "out_of_range")}
        assert _codes(_with(Reading="-INF"), schema) == {("Reading", "out_of_range")}
        assert _codes(_with(Reading="1e5000"), schema) == {("Reading", "out_of_range")}
        assert _codes(_with(Reading="63.5"), schema) == {("Reading", "out_of_range")}
        # Too small for a double to hold: it is zero, and zero is below the range.
        assert _codes(_with(Reading="1e-5000"), schema) == set()
        _by_id(schema)["Reading"]["allowedRange"] = {"min": "1", "max": "63"}
        assert _codes(_with(Reading="1e-5000"), schema) == {("Reading", "out_of_range")}
        assert _codes(_with(Reading="-INF"), schema) == {("Reading", "out_of_range")}
        _by_id(schema)["Reading"]["allowedRange"] = {"min": "0", "max": "63"}
        assert _codes(_with(Reading="63"), schema) == set()
        assert _codes(_with(Reading="NaN"), schema) == set()

    def test_a_range_stored_as_numbers_is_still_enforced(self):
        schema = _schema()
        _by_id(schema)["Small"]["allowedRange"] = {"min": 0, "max": 63}

        assert _codes(_with(Small=64), schema) == {("Small", "out_of_range")}
        assert _codes(_with(Small=63), schema) == set()


class TestOptionalBlanks:
    @pytest.mark.parametrize("blank", [None, "", "   "])
    def test_a_blank_optional_value_is_not_checked_and_stays_empty(self, blank):
        form = _with(
            Limited=blank,
            Short=blank,
            Byte=blank,
            Positive=blank,
            Note=blank,
            Factor=blank,
            Level=blank,
            Span={"min": blank, "max": blank},
        )

        assert _codes(form) == set()
        _, _, written = _read_back(_save(form))

        for id_short in ("Limited", "Short", "Byte", "Positive", "Factor", "Level"):
            assert written[id_short].value is None, id_short
        assert (written["Span"].min, written["Span"].max) == (None, None)
        # Text is written as typed.
        assert written["Note"].value in (None, blank)

    def test_a_wide_value_can_be_cleared(self):
        _, _, written = _read_back(
            _save(_with(Serial="", Window={"min": "", "max": ""}))
        )

        assert written["Serial"].value is None
        assert (written["Window"].min, written["Window"].max) == (None, None)

    def test_a_range_may_have_one_blank_end(self):
        form = _with(Span={"min": str(ABOVE_SAFE), "max": ""})

        assert _codes(form) == set()
        _, _, written = _read_back(_save(form))

        assert (written["Span"].min, written["Span"].max) == (ABOVE_SAFE, None)


class TestRanges:
    def test_the_order_of_wide_ends_is_checked_exactly(self):
        swapped = _with(Window={"min": str(ABOVE_SAFE), "max": str(ABOVE_SAFE - 1)})
        equal = _with(Window={"min": str(ABOVE_SAFE), "max": str(ABOVE_SAFE)})
        ordered = _with(Window={"min": str(ABOVE_SAFE - 1), "max": str(ABOVE_SAFE)})

        assert _codes(swapped) == {("Window", "range_order")}
        assert _codes(equal) == set()
        assert _codes(ordered) == set()

    def test_each_end_is_checked_against_the_type(self):
        form = _with(Window={"min": str(LONG_MIN - 1), "max": str(LONG_MAX + 1)})

        assert _codes(form) == {
            ("Window.min", "out_of_range"),
            ("Window.max", "out_of_range"),
        }

    def test_an_end_that_is_not_a_whole_number_is_refused(self):
        form = _with(Window={"min": f"{ABOVE_SAFE}.5", "max": "abc"})

        assert _codes(form) == {
            ("Window.min", "type_mismatch"),
            ("Window.max", "type_mismatch"),
        }

    def test_repeated_ranges_each_keep_their_ends(self):
        form = _with(
            Span={
                "min": "0",
                "max": str(UNSIGNED_LONG_MAX),
                "occurrences": [
                    {"min": str(ABOVE_SAFE), "max": str(ABOVE_SAFE + 2)},
                    {"min": str(LONG_MAX), "max": str(LONG_MAX + 1)},
                ],
            }
        )

        assert _codes(form) == set()
        package = _save(form)
        _, _, written = _read_back(package)

        spans = [
            (element.min, element.max)
            for id_short, element in written.items()
            if id_short.startswith("Span")
        ]
        # In the order they were entered, not sorted.
        assert spans == [
            (0, UNSIGNED_LONG_MAX),
            (ABOVE_SAFE, ABOVE_SAFE + 2),
            (LONG_MAX, LONG_MAX + 1),
        ]

    def test_repeated_ranges_come_back_exactly_and_save_again(self):
        package = _save(
            _with(
                Span={
                    "min": str(LONG_MAX),
                    "max": str(UNSIGNED_LONG_MAX),
                    "occurrences": [
                        {"min": str(ABOVE_SAFE + 2), "max": str(ABOVE_SAFE + 4)},
                        {"min": str(ABOVE_SAFE), "max": str(ABOVE_SAFE + 1)},
                    ],
                }
            )
        )
        schema = _as_a_browser_reads(_schema(package))
        spans = [e for e in schema["elements"] if e["idShort"].startswith("Span")]

        # The first is the largest, so a sorted list would differ.
        entered = [
            (str(LONG_MAX), str(UNSIGNED_LONG_MAX)),
            (str(ABOVE_SAFE + 2), str(ABOVE_SAFE + 4)),
            (str(ABOVE_SAFE), str(ABOVE_SAFE + 1)),
        ]
        assert [(span["min"], span["max"]) for span in spans] == entered

        # Saved again from what the browser read, the ends are the same.
        again = _form(schema)
        _, _, written = _read_back(
            HydratorService().hydrate_submodel(package, again, "template")
        )
        assert [
            (str(element.min), str(element.max))
            for id_short, element in written.items()
            if id_short.startswith("Span")
        ] == entered

    def test_a_swapped_repeated_range_is_refused_where_it_is(self):
        form = _with(
            Span={
                "min": "0",
                "max": "1",
                "occurrences": [{"min": str(ABOVE_SAFE), "max": str(ABOVE_SAFE - 1)}],
            }
        )

        assert {code for _, code in _codes(form)} == {"range_order"}

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (f"[0, {UNSIGNED_LONG_MAX}]", {"min": "0", "max": str(UNSIGNED_LONG_MAX)}),
            (f"[{LONG_MIN}, {LONG_MAX}]", {"min": str(LONG_MIN), "max": str(LONG_MAX)}),
            (f">= {ABOVE_SAFE}", {"min": str(ABOVE_SAFE), "max": None}),
            (f"<= {ABOVE_SAFE}", {"min": None, "max": str(ABOVE_SAFE)}),
            ("[0x0, 0xffffffffffffffff]", {"min": "0", "max": str(UNSIGNED_LONG_MAX)}),
            ("[0.1, 0.3]", {"min": "0.1", "max": "0.3"}),
            ("[0.50; 2.500]", {"min": "0.5", "max": "2.5"}),
            ("[1.0, 64.0]", {"min": "1", "max": "64"}),
            ("1e2..1E3", {"min": "100", "max": "1000"}),
            ("[-0, 5]", {"min": "0", "max": "5"}),
            ("[0,]", {"min": "0", "max": None}),
            ("[,5]", {"min": None, "max": "5"}),
        ],
    )
    def test_a_declared_range_is_read_exactly(self, text, expected):
        assert parse_allowed_range(text) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "[0, 1e400000]",
            "[0, inf]",
            "nan..5",
            "[0, 1e-400000]",
            f"[0, {'9' * 5000}]",
            "[0, 0x" + "f" * 5000 + "]",
        ],
    )
    def test_a_limit_that_cannot_be_read_exactly_bounds_nothing(self, text):
        declared = parse_allowed_range(text)

        assert declared == {"min": "0", "max": None} or declared == {
            "min": None,
            "max": "5",
        }
        json.dumps(declared, allow_nan=False)

    @pytest.mark.parametrize("text", ["inf..nan", "[1e400000, 1e500000]"])
    def test_a_range_without_a_readable_limit_becomes_a_note(self, text):
        declared = extract_constraints(
            [
                {
                    "type": "SMT/AllowedRange",
                    "value": text,
                    "valueType": "xs:string",
                    "kind": None,
                }
            ]
        )

        assert "allowedRange" not in declared
        assert declared["notes"] == [f"Allowed range: {text}"]


def expected_codes(rules: dict, value_type: str) -> list[str]:
    """The findings a set of text rules must produce for at least one value."""
    codes = []
    if "allowedValues" in rules:
        codes.append(
            "not_allowed" if rules.get("allowedValuesStrict") else "not_in_value_list"
        )
    elif "exampleValues" in rules:
        codes.append("example_value")
    if "pattern" in rules:
        codes.append("pattern_mismatch")
    if value_type == "xs:integer":
        codes.append("type_mismatch")
    return codes


def _list_of(item: dict) -> dict:
    """A schema with one list, ``Values``, of the given item."""
    return {
        "elements": [
            {
                "idShort": "Values",
                "modelType": "SubmodelElementList",
                "cardinality": "[0..1]",
                "itemTemplate": item,
            }
        ]
    }


class TestLongInput:
    @pytest.mark.parametrize(
        "typed", ["1e300000", "1e2000000", "9" * 5000, "1e-300000", "1" + "0" * 4300]
    )
    def test_an_integer_that_would_expand_is_refused_at_once(self, typed):
        form = _with(Whole=typed)
        started = time.perf_counter()

        assert _codes(form) == {("Whole", "type_mismatch")}
        with pytest.raises(ValueError, match="Invalid value for property Whole:"):
            _save(form)

        # On the old code 1e300000 took over a second and 1e2000000 over 40.
        assert time.perf_counter() - started < 5

    @pytest.mark.parametrize("typed", ["9" * 4300, "-" + "9" * 4300, "1e400"])
    def test_the_longest_integer_that_can_be_written_is_accepted(self, typed):
        form = _with(Whole=typed)

        assert _codes(form) == set()
        _, _, written = _read_back(_save(form))

        assert written["Whole"].value == int(Decimal(typed))

    @pytest.mark.parametrize("typed", ["1e4299", "-1E+4299", "1e401", "1E+401"])
    @pytest.mark.parametrize("field", ["Whole", "Counter", "Serial"])
    def test_a_short_text_is_not_expanded_to_a_long_integer(self, field, typed):
        form = _with(**{field: typed})

        assert _codes(form) == {(field, "type_mismatch")}
        with pytest.raises(ValueError, match=f"Invalid value for property {field}:"):
            _save(form)

    def test_many_short_exponents_cost_no_more_than_plain_values(self):
        # Each of these six characters was expanded to 4300 digits. A list
        # of 50,000 took nine seconds, against a quarter second before.
        item = {"idShort": "Item", "modelType": "Property", "valueType": "xs:integer"}
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        form = {"elements": {"Values": {"items": [{"value": "1e4299"}] * 20_000}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        elapsed = time.perf_counter() - started
        assert {error.code for error in errors} == {"type_mismatch"}
        assert len(errors) == 20_000
        assert elapsed < 3

    @pytest.mark.parametrize(
        ("value_type", "codes"),
        [("xs:integer", set()), ("xs:long", {"out_of_range"}), ("xs:string", set())],
    )
    def test_many_long_json_numbers_cost_no_more_than_their_text(
        self, value_type, codes
    ):
        # A JSON number arrives as an integer. Each was converted to a decimal
        # twice and written out as text once: 20,000 took fourteen seconds,
        # ten times what the same digits took as text. The clock is a coarse
        # guard for the 10,000 here: one such conversion alone stays under
        # it, so the number is also checked to stay the integer it is.
        from app.services import validation

        item = {"idShort": "Item", "modelType": "Property", "valueType": value_type}
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        longest = 10**4300 - 1
        form = {"elements": {"Values": {"items": [{"value": longest}] * 10_000}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        elapsed = time.perf_counter() - started
        assert {error.code for error in errors} == codes
        assert len(errors) == (10_000 if codes else 0)
        assert validation._as_number(longest, True) is longest
        assert validation._as_number(-longest, True) == -longest
        assert elapsed < 3

    @pytest.mark.parametrize(
        "limits",
        [
            {"min": "3", "max": "7"},
            {"min": "2.5", "max": "7.5"},
            {"min": "-2.5", "max": "2.5"},
            {"min": "3.0", "max": "7.00"},
            {"min": "25e-1", "max": "0.7e1"},
            {"min": 3, "max": 7},
            {"min": 2.5, "max": 7.5},
            {"min": None, "max": "-2.5"},
            {"min": "7.000001", "max": None},
            {"min": "-3", "max": "-3"},
        ],
    )
    def test_a_json_number_meets_a_limit_as_its_text_does(self, limits):
        # An integer is compared with the limit rounded towards it, without
        # being turned into a decimal. The answers must be those for its text
        # and those of plain decimal arithmetic.
        schema = _schema()
        _by_id(schema)["Whole"]["allowedRange"] = limits
        low, high = (
            None if limit is None else Decimal(str(limit))
            for limit in (limits["min"], limits["max"])
        )
        outcomes = set()

        for value in (-4, -3, -2, 2, 3, 7, 8):
            outside = (low is not None and value < low) or (
                high is not None and value > high
            )
            as_number = _codes(_with(Whole=value), schema)

            assert as_number == _codes(_with(Whole=str(value)), schema), value
            assert as_number == ({("Whole", "out_of_range")} if outside else set()), (
                value
            )
            outcomes.add(outside)

        assert outcomes == {True, False}

    @pytest.mark.parametrize("field", ["Whole", "Factor", "Serial", "Counter", "Short"])
    def test_a_json_number_with_too_many_digits_is_refused_as_its_text_is(self, field):
        # Decided by two comparisons, without writing the integer out.
        for value, text in (
            (10**4300, "1" + "0" * 4300),
            (-(10**4300), "-1" + "0" * 4300),
        ):
            assert _codes(_with(**{field: value})) == {(field, "type_mismatch")}
            assert _codes(_with(**{field: text})) == {(field, "type_mismatch")}
            # The export refuses it too. The message is Python's own, because
            # the value cannot be written into one.
            with pytest.raises(ValueError):
                _save(_with(**{field: value}))

        longest = 10**4300 - 1
        accepted = set() if field in ("Whole", "Factor") else {(field, "out_of_range")}
        assert _codes(_with(**{field: longest})) == accepted
        assert _codes(_with(**{field: str(longest)})) == accepted

    def test_a_json_number_meets_the_limits_of_its_type_as_its_text_does(self):
        for field, low, high in (
            ("Serial", -(2**63), 2**63 - 1),
            ("Counter", 0, 2**64 - 1),
        ):
            for value in (low - 1, low, high, high + 1):
                as_number = _codes(_with(**{field: value}))

                assert as_number == _codes(_with(**{field: str(value)})), value
                assert (as_number == set()) is (low <= value <= high), value

    def test_the_ends_of_a_range_are_ordered_whichever_way_each_is_written(self):
        wide = 9007199254740993
        for low, high, swapped in (
            (wide, wide + 1, False),
            (wide + 1, wide, True),
            (str(wide + 1), wide, True),
            (wide + 1, str(wide), True),
            (wide, str(wide + 1), False),
            (wide, str(wide), False),
        ):
            codes = _codes(_with(Window={"min": low, "max": high}))

            assert (("Window", "range_order") in codes) is swapped, (low, high)

    @pytest.mark.parametrize("as_text", [False, True], ids=["numbers", "text"])
    def test_many_long_range_ends_meet_long_limits_at_once(self, as_text, monkeypatch):
        # Both limits were read again for each end of each Range, and each
        # JSON number was turned into a decimal to be compared: 20,000 Ranges
        # took twenty-four seconds. The limits read are counted. The clock is
        # a coarse guard: reading the limits again costs about two seconds
        # for the 5,000 Ranges here, and comparing as decimals about five.
        from app.services import validation

        read = []
        read_limit = validation._read_limit
        monkeypatch.setattr(
            validation,
            "_read_limit",
            lambda limit: read.append(limit) or read_limit(limit),
        )
        longest = 10**4300 - 1
        item = {
            "idShort": "Item",
            "modelType": "Range",
            "valueType": "xs:integer",
            "allowedRange": {"min": "-" + "9" * 4300, "max": "9" * 4299},
        }
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        low, high = (
            (-longest, longest) if not as_text else (str(-longest), str(longest))
        )
        count = 2_000 if as_text else 5_000
        form = {"elements": {"Values": {"items": [{"min": low, "max": high}] * count}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        elapsed = time.perf_counter() - started
        # The lower end is the lower limit itself. The upper end is ten times
        # the upper limit.
        assert {error.code for error in errors} == {"out_of_range"}
        assert len(errors) == count
        assert all("at most" in error.message for error in errors)
        assert sorted(read) == ["-" + "9" * 4300, "9" * 4299]
        assert elapsed < 3

    @pytest.mark.parametrize(
        "limit",
        [
            [3],
            {"min": 3},
            ("3",),
            "9" * 4303,
            10**5000,
            float("inf"),
            float("nan"),
            True,
            "",
        ],
        ids=[
            "list",
            "dict",
            "tuple",
            "long-text",
            "long-integer",
            "inf",
            "nan",
            "true",
            "empty",
        ],
    )
    def test_a_limit_that_is_no_number_bounds_nothing(self, limit):
        # A limit is kept once read, and a list or a dictionary cannot be
        # kept. None of these may raise, and none is a limit.
        schema = _schema()
        _by_id(schema)["Whole"]["allowedRange"] = {"min": limit, "max": limit}

        for value in (-(10**30), 0, "5", 10**30):
            assert _codes(_with(Whole=value), schema) == set(), value

    def test_a_limit_is_read_once_in_a_call_and_only_a_short_one_is_kept(
        self, monkeypatch
    ):
        from app.services import validation

        read = []
        reader = validation._read_limit
        monkeypatch.setattr(
            validation, "_read_limit", lambda limit: read.append(limit) or reader(limit)
        )
        item = {
            "idShort": "Item",
            "modelType": "Property",
            "valueType": "xs:integer",
            "allowedRange": {"min": "3", "max": "9" * 4303},
        }
        schema = _list_of(item)
        form = {"elements": {"Values": {"items": [{"value": 2}, {"value": "4"}] * 50}}}

        errors, _ = validate_form_data(schema, form)

        assert len(errors) == 50
        # The limit that is a number is read once for a hundred values. The
        # text too long for a number is read each time, which costs nothing.
        assert read.count("3") == 1
        assert read.count("9" * 4303) == 100
        # Nothing is kept once the call has returned.
        assert validation._LIMITS.get() is None

        # Outside a call nothing is kept either. A text too long for a
        # number, a number behind more blanks than a number has digits, an
        # integer too long, a list and a float that is no number are limits
        # of nothing.
        for text, number, up, down in (
            ("3", Decimal(3), 3, 3),
            ("2.5", Decimal("2.5"), 3, 2),
            ("-2.5", Decimal("-2.5"), -2, -3),
            (" " * 5000 + "7", Decimal(7), 7, 7),
            (2.5, Decimal("2.5"), 3, 2),
            (7, Decimal(7), 7, 7),
        ):
            limit = validation._limit(text)
            assert (limit.number, limit.up, limit.down) == (number, up, down)
        for none in ("9" * 4303, 10**5000, -(10**5000), [3], float("nan"), True):
            assert validation._limit(none) is None
        assert validation._LIMITS.get() is None

    def test_nothing_is_kept_when_a_call_fails(self, monkeypatch):
        from app.services import validation

        def fail(*_):
            validation._limit("3")
            assert list(validation._LIMITS.get()) == [(str, "3")]
            raise RuntimeError("stopped")

        monkeypatch.setattr(validation, "_validate_elements", fail)

        with pytest.raises(RuntimeError, match="stopped"):
            validate_form_data({"elements": []}, {"elements": {}})

        assert validation._LIMITS.get() is None

    @staticmethod
    def _many_limits(fields=70):
        """A schema of integer fields, each with two long limits of its own."""
        return {
            "elements": [
                {
                    "idShort": f"F{index}",
                    "modelType": "Property",
                    "valueType": "xs:integer",
                    "cardinality": "[0..1]",
                    "allowedRange": {
                        "min": "-" + "9" * 4290 + str(1000 + index),
                        "max": "9" * 4290 + str(1000 + index),
                    },
                }
                for index in range(fields)
            ]
        }

    def test_a_batch_of_rows_has_each_limit_of_the_schema_read_once(self, monkeypatch):
        from app.schemas.mapper import MapperRunResponse
        from app.services import validation
        from app.services.mapper.service import MapperService

        # The batch export checks each row with a call of its own. Each call
        # read every limit again: 1,000 rows against 140 long limits took
        # 5.6 s, and a quarter of a second before limits were read exactly.
        schema = self._many_limits()
        rows = [
            {"elements": {f"F{index}": {"value": row} for index in range(70)}}
            for row in range(150)
        ]
        rows[7]["elements"]["F3"]["value"] = "1" + "0" * 4299
        read = []
        read_limit = validation._read_limit
        monkeypatch.setattr(
            validation,
            "_read_limit",
            lambda limit: read.append(limit) or read_limit(limit),
        )
        service = object.__new__(MapperService)
        exported = []
        service._export_single = lambda name, package, form, kind: (
            exported.append(form) or (b"{}", "application/json", f"{name}.json")
        )
        response = MapperRunResponse(
            mode={"type": "row-per-submodel"}, form_data_batch=rows
        )
        started = time.perf_counter()

        content, media_type, _ = MapperService._export_batch(
            service, "Template", b"", schema, response, "json"
        )

        elapsed = time.perf_counter() - started
        assert media_type == "application/zip"
        assert len(read) == len(set(read)) == 140
        assert len(exported) == 149
        with zipfile.ZipFile(BytesIO(content)) as archive:
            report = json.loads(archive.read("errors.json"))
        assert [
            (entry["row"], entry["errors"][0]["field"])
            for entry in report["validation"]
        ] == [(8, "F3")]
        assert validation._LIMITS.get() is None
        assert elapsed < 3

    def test_limits_are_kept_for_a_block_and_not_after_it(self, monkeypatch):
        from app.services import validation

        schema = self._many_limits(3)
        form = {
            "elements": {"F0": {"value": 1}, "F1": {"value": 2}, "F2": {"value": 3}}
        }
        read = []
        read_limit = validation._read_limit
        monkeypatch.setattr(
            validation,
            "_read_limit",
            lambda limit: read.append(limit) or read_limit(limit),
        )

        # Each call on its own reads the six limits.
        for _ in range(2):
            assert validate_form_data(schema, form) == ([], [])
        assert len(read) == 12
        assert validation._LIMITS.get() is None

        del read[:]
        with validation.limits_kept():
            outer = validation._LIMITS.get()
            for _ in range(5):
                assert validate_form_data(schema, form) == ([], [])
                # A call inside the block adds to what is kept and ends nothing.
                assert validation._LIMITS.get() is outer
            with validation.limits_kept():
                assert validation._LIMITS.get() is outer
            assert validation._LIMITS.get() is outer
            assert len(outer) == 6
        assert len(read) == 6
        assert validation._LIMITS.get() is None

        # Nothing is kept when the block fails either.
        with pytest.raises(RuntimeError, match="stopped"):
            with validation.limits_kept():
                validation._limit("3")
                raise RuntimeError("stopped")
        assert validation._LIMITS.get() is None

    @pytest.mark.parametrize(
        "value", [5, "5", 10**4299 + 7], ids=["number", "text", "long"]
    )
    def test_a_template_with_many_different_limits_has_each_read_once(
        self, value, monkeypatch
    ):
        # A fixed number of kept limits was used up by a template with more
        # limits than that: every value then had both of its limits read
        # and rounded again, and 20,000 ordinary values took sixteen seconds.
        # What is read and rounded is counted; the clock is a coarse guard.
        from app.services import validation

        read, rounded = [], []
        reader, whole = validation._read_limit, validation._whole
        monkeypatch.setattr(
            validation, "_read_limit", lambda limit: read.append(1) or reader(limit)
        )
        monkeypatch.setattr(
            validation, "_whole", lambda *given: rounded.append(1) or whole(*given)
        )
        fields = [
            {
                "idShort": f"Field{index}",
                "modelType": "Property",
                "valueType": "xs:integer",
                "allowedRange": {
                    "min": "-" + str(10**4299 + index),
                    "max": str(10**4299 + index + 70),
                },
            }
            for index in range(70)
        ]
        schema = _list_of(
            {
                "idShort": "Item",
                "modelType": "SubmodelElementCollection",
                "elements": fields,
            }
        )
        one = {"elements": {field["idShort"]: {"value": value} for field in fields}}
        form = {"elements": {"Values": {"items": [one] * 150}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        elapsed = time.perf_counter() - started
        assert errors == []
        # 140 different limits and 10,500 values.
        assert len(read) == 140
        # Only a long integer has its limits rounded, each of them once.
        assert len(rounded) == (140 if isinstance(value, int) and value > 5 else 0)
        assert elapsed < 3

    @pytest.mark.parametrize("as_text", [False, True], ids=["number", "text"])
    def test_a_long_integer_meets_a_limit_between_two_whole_numbers(self, as_text):
        # Beside a long integer the limit is rounded: up where the integer
        # must not be below it, down where it must not be above it.
        from fractions import Fraction

        below = 10**4000
        limit = f"{below}.5"
        values = [below - 1, below, below + 1, below + 2]
        values += [-value for value in values]
        sent = [{"value": str(value) if as_text else value} for value in values]
        for low, high in (
            (limit, None),
            (None, limit),
            ("-" + limit, None),
            (None, "-" + limit),
            ("-" + limit, limit),
        ):
            item = {
                "idShort": "Item",
                "modelType": "Property",
                "valueType": "xs:integer",
                "allowedRange": {"min": low, "max": high},
            }

            errors, _ = validate_form_data(
                _list_of(item), {"elements": {"Values": {"items": sent}}}
            )

            assert {error.code for error in errors} == {"out_of_range"}
            refused = [
                index
                for index, value in enumerate(values)
                if (low is not None and value < Fraction(low))
                or (high is not None and value > Fraction(high))
            ]
            assert 0 < len(refused) < len(values)
            assert [
                int(error.field.split("[")[1].split("]")[0]) for error in errors
            ] == refused

    def test_limits_that_equal_each_other_are_kept_apart_within_a_call(self):
        # 1 and 1.0 are one limit, "1.5" is another, and true is none at all
        # although it equals 1. One call must not answer for true with 1.
        fields = [
            {
                "idShort": f"Field{index}",
                "modelType": "Property",
                "valueType": "xs:integer",
                "allowedRange": {"min": None, "max": limit},
            }
            for index, limit in enumerate((1, True, 1.0, "1", "1.5", True, 1))
        ]
        schema = {"elements": fields}
        form = {"elements": {field["idShort"]: {"value": 2} for field in fields}}

        errors, _ = validate_form_data(schema, form)

        assert sorted(error.field for error in errors) == [
            "Field0",
            "Field2",
            "Field3",
            "Field4",
            "Field6",
        ]

    def test_a_kept_limit_answers_for_its_own_spelling_only(self):
        # 3, 3.0 and "3.5" are different limits, and true is none at all
        # although it equals 1.
        schema = _schema()
        answers = []
        for limit in (1, True, 1.0, "1.5", 1, True):
            _by_id(schema)["Whole"]["allowedRange"] = {"min": None, "max": limit}
            answers.append(_codes(_with(Whole=2), schema) == set())
            assert _codes(_with(Whole=1), schema) == set()

        assert answers == [False, True, False, False, False, True]

    @pytest.mark.parametrize(
        "rules",
        [
            {"exampleValues": ["42", " 77 ", "-5", "0", "1"]},
            {"allowedValues": [{"value": "42"}, {"value": "-5"}, {"value": 77}]},
            {
                "allowedValues": [{"value": "42"}, {"value": "-5"}],
                "allowedValuesStrict": True,
            },
            {"pattern": "[0-9]{2}"},
            {"pattern": "-?[0-9]{1,1000}"},
            {"pattern": "4.*", "exampleValues": ["42"]},
            {"maxLength": 1},
            {},
        ],
        ids=["examples", "list", "strict", "digits", "any", "both", "length", "none"],
    )
    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:string"])
    def test_a_json_number_meets_the_text_rules_as_before(self, rules, value_type):
        # An integer is written out only when it can match what it is compared
        # with. The answers must be those of writing every integer out, which
        # is what the checks did before.
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "valueType": value_type,
            "cardinality": "[0..1]",
            **rules,
        }
        answers = set()
        for value in (
            0,
            1,
            -5,
            5,
            42,
            43,
            77,
            -42,
            420,
            10**15,
            10**1999,
            10**2000,
            -(10**2399),
            10**4299,
            3.5,
        ):
            errors, warnings = validate_form_data(
                {"elements": [element]}, {"elements": {"Value": {"value": value}}}
            )
            found = {problem.code for problem in errors + warnings}
            text = str(value)
            allowed = [str(o["value"]) for o in rules.get("allowedValues", [])]
            expected = set()
            if allowed and text not in allowed:
                expected.add(
                    "not_allowed"
                    if rules.get("allowedValuesStrict")
                    else "not_in_value_list"
                )
            if (
                "pattern" in rules
                and len(text) <= 2000
                and not re.fullmatch(rules["pattern"], text)
            ):
                expected.add("pattern_mismatch")
            if (
                not allowed
                and text not in ("0", "1")
                and text
                in {example.strip() for example in rules.get("exampleValues", [])}
            ):
                expected.add("example_value")
            if value_type == "xs:integer" and isinstance(value, float):
                # A value of the wrong type is not checked any further.
                expected = {"type_mismatch"}

            assert found == expected, value
            answers |= found

        assert answers >= set(expected_codes(rules, value_type))

    def test_a_boolean_meets_the_text_rules_as_the_text_the_model_writes(self):
        # true and false, in lower case, as before.
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "valueType": "xs:boolean",
            "cardinality": "[0..1]",
            "pattern": "true|false",
            "exampleValues": ["true"],
        }

        for value in (True, False):
            errors, warnings = validate_form_data(
                {"elements": [element]}, {"elements": {"Value": {"value": value}}}
            )

            assert errors == [] and warnings == [], value

        errors, _ = validate_form_data(
            {"elements": [element | {"pattern": "True|False"}]},
            {"elements": {"Value": {"value": True}}},
        )
        assert [error.code for error in errors] == ["pattern_mismatch"]

    def test_many_long_json_numbers_meet_the_text_rules_at_once(self, monkeypatch):
        # With a pattern, a value list or examples, each integer was written
        # out to be compared: eight seconds for 20,000, on `main` as well.
        # What is written out is counted. The clock is a coarse guard: the
        # 14,000 here would take about three seconds, which is the bound.
        from app.services import validation

        written = []
        as_text = validation._as_text
        monkeypatch.setattr(
            validation,
            "_as_text",
            lambda value, longest: (
                written.append(as_text(value, longest)) or written[-1]
            ),
        )
        item = {
            "idShort": "Item",
            "modelType": "Property",
            "valueType": "xs:integer",
            "pattern": "[0-9]{1,40}",
            "exampleValues": ["9" * 60],
        }
        listed = {**item, "idShort": "Listed", "allowedValues": [{"value": "9" * 80}]}
        schema = {
            "elements": [
                {
                    "idShort": name,
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": template,
                }
                for name, template in (("Values", item), ("Choices", listed))
            ]
        }
        longest = 10**4300 - 1
        items = {"items": [{"value": longest}] * 7_000}
        started = time.perf_counter()

        errors, warnings = validate_form_data(
            schema, {"elements": {"Values": items, "Choices": items}}
        )

        elapsed = time.perf_counter() - started
        # A text of 4300 digits is too long for the pattern to be tried, and
        # so is the integer.
        assert errors == []
        assert {warning.code for warning in warnings} == {"not_in_value_list"}
        assert len(warnings) == 7_000
        assert len(written) >= 14_000 and set(written) == {None}
        assert elapsed < 3

    def test_many_long_doubles_in_a_form_a_float_reads_are_checked_at_once(self):
        # float() reads seven exponent digits and digits of other scripts, so
        # these pass as xs:double. They are still tried as exact numbers.
        item = {"idShort": "Item", "modelType": "Property", "valueType": "xs:double"}
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        values = ["1" * 4294 + "e0000001", "1" * 4299 + "\u0661"]
        form = {
            "elements": {"Values": {"items": [{"value": v} for v in values] * 1_000}}
        }
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        assert errors == []
        assert time.perf_counter() - started < 3

    @pytest.mark.parametrize(
        "value_type", ["xs:string", "xs:long", "xs:decimal", "xs:double"]
    )
    def test_many_long_values_that_are_not_numbers_are_checked_at_once(
        self, value_type
    ):
        # Every value is tried as a number, text included, to compare it with
        # limits. 2,000 of these took seven minutes when a run of digits could
        # be split anywhere.
        item = {"idShort": "Item", "modelType": "Property", "valueType": value_type}
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        text = "1" * 4301 + "x"
        form = {"elements": {"Values": {"items": [{"value": text}] * 2_000}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        elapsed = time.perf_counter() - started
        expected = set() if value_type == "xs:string" else {"type_mismatch"}
        assert {error.code for error in errors} == expected
        assert elapsed < 3

    @pytest.mark.parametrize("value_type", ["xs:long", "xs:decimal", "xs:double"])
    def test_range_ends_that_are_not_numbers_are_checked_at_once(self, value_type):
        item = {"idShort": "Item", "modelType": "Range", "valueType": value_type}
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        text = "1" * 4301 + "x"
        form = {"elements": {"Values": {"items": [{"min": text, "max": text}] * 1_000}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(schema, form)

        assert errors
        assert time.perf_counter() - started < 3

    @pytest.mark.parametrize(
        ("typed", "expected"),
        [
            ("9" * 5000, float("inf")),
            ("-" + "9" * 5000, float("-inf")),
            ("1e5000", float("inf")),
            ("0." + "0" * 5000 + "1", 0.0),
            ("1e-5000", 0.0),
            ("1" + "0" * 300 + ".5", 1e300),
        ],
    )
    def test_a_double_is_read_as_a_double_whatever_its_length(self, typed, expected):
        # xs:double and xs:float have no digit limit: a double rounds the
        # text, to infinity or to zero where it must, as it did before.
        form = _with(Reading=typed)

        assert _codes(form) == set()
        _, _, written = _read_back(_save(form))

        assert written["Reading"].value == expected
        assert type(written["Reading"].value) is D.Double

    @pytest.mark.parametrize(
        "typed", ["1e999999999", "9" * 5000, "0." + "0" * 5000 + "1"]
    )
    def test_a_decimal_that_cannot_be_written_in_digits_is_refused(self, typed):
        form = _with(Ratio=typed)

        assert _codes(form) == {("Ratio", "type_mismatch")}
        with pytest.raises(ValueError, match="Invalid value for property Ratio:"):
            _save(form)


class TestANumberBesideItsText:
    """One end of a Range as a JSON number and the other as text, and the bounds of the shortcuts."""

    @staticmethod
    def _numbers():
        for digits in (0, 1, 2, 17, 76, 77, 78, 79, 100, 4299):
            for whole in (10**digits - 1, 10**digits, 10**digits + 1, 3 * 10**digits):
                yield from (whole, -whole)
        yield from (2**256 - 1, 2**256, -(2**256), 10**4300 - 1, -(10**4300) + 1)

    def test_an_integer_and_a_decimal_are_ordered_exactly(self):
        from app.services import validation

        compared = 0
        for whole in self._numbers():
            for other in self._numbers():
                for places in ("", ".5", ".0", "e0"):
                    text = str(other) + places
                    if len(text) > 4302:
                        continue
                    number = validation._as_number(text, True)
                    if isinstance(number, int):
                        continue
                    assert isinstance(number, Decimal)
                    exact = Decimal(whole)
                    assert validation._exceeds(whole, number) is (exact > number)
                    assert validation._exceeds(number, whole) is (number > exact)
                    compared += 2
        assert compared > 10_000

    def test_random_integers_and_decimals_are_ordered_as_fractions_are(self):
        import random
        from fractions import Fraction

        from app.services import validation

        chosen = random.Random(20261219)

        def digits(most):
            lengths = (1, 2, 17, 76, 77, 78, 300, 2000, most)
            length = chosen.choice([length for length in lengths if length <= most])
            return str(chosen.randrange(10 ** (length - 1), 10**length))

        wrong = []
        for index in range(1_500):
            # A text of at most 4302 characters is read exactly.
            whole = int(digits(4290)) * chosen.choice((1, -1))
            near = whole + chosen.choice((-1, 0, 0, 1))
            for text in (
                f"{near}.{chosen.choice(('0', '5', '000', '0001', '9999'))}",
                f"{chosen.choice(('', '-'))}{digits(4200)}.{digits(40)}",
            ):
                number = validation._as_number(text, True)
                exact = Fraction(text)
                if (
                    not isinstance(number, Decimal)
                    or not number.is_finite()
                    or validation._exceeds(whole, number) is not (whole > exact)
                    or validation._exceeds(number, whole) is not (exact > whole)
                ):
                    # The numbers are too long to print.
                    wrong.append(index)
        assert wrong == []

    @pytest.mark.parametrize("whole", [0, 5, -5, 2**300, -(2**300)])
    def test_an_integer_beside_a_number_beyond_every_number(self, whole):
        from app.services import validation

        beyond, below = (
            validation._as_number("1e5000", True),
            validation._as_number("-1e5000", True),
        )

        assert (beyond, below) == (Decimal("Infinity"), Decimal("-Infinity"))
        assert validation._exceeds(whole, beyond) is False
        assert validation._exceeds(beyond, whole) is True
        assert validation._exceeds(whole, below) is True
        assert validation._exceeds(below, whole) is False

    def test_a_decimal_is_rounded_to_a_whole_number_through_its_digits(self):
        import math
        from decimal import ROUND_CEILING, ROUND_FLOOR

        from app.services import validation

        for text in (
            "0",
            "-0",
            "0.5",
            "-0.5",
            "0.000",
            "2.5",
            "-2.5",
            "7",
            "-7.00",
            "1E+400",
            "-1E+400",
            "1E-400",
            "-1E-400",
            "9" * 4299 + ".5",
            "-" + "9" * 4299 + ".5",
            "9" * 4300,
            "1" * 2000 + "." + "9" * 2000,
        ):
            number = Decimal(text)
            assert validation._whole(number, ROUND_FLOOR) == math.floor(number), text
            assert validation._whole(number, ROUND_CEILING) == math.ceil(number), text

        # Rounded to 4301 digits, which Python would not read from text.
        above = Decimal("9" * 4300 + ".5")
        assert validation._whole(above, ROUND_CEILING) == 10**4300
        assert validation._whole(above, ROUND_FLOOR) == 10**4300 - 1
        # ``-above`` would round to the precision of the context.
        below = above.copy_negate()
        assert validation._whole(below, ROUND_FLOOR) == -(10**4300)
        assert validation._whole(below, ROUND_CEILING) == -(10**4300) + 1

    def test_a_decimal_rounded_to_one_digit_more_is_still_ordered(self):
        from app.services import validation

        # The longest integer and the half above it, which rounds up to a
        # number of 4301 digits.
        longest = 10**4300 - 1
        above = validation._as_number("9" * 4300 + ".5", True)

        assert isinstance(above, Decimal)
        assert validation._exceeds(above, longest) is True
        assert validation._exceeds(longest, above) is False
        assert validation._exceeds(above, -longest) is True
        assert validation._exceeds(-longest, above) is False

    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:decimal"])
    def test_a_range_of_a_number_and_a_text_is_decided_as_two_texts_are(
        self, value_type
    ):
        element = {
            "idShort": "Span",
            "modelType": "Range",
            "valueType": value_type,
            "cardinality": "[0..1]",
        }
        ends = [ABOVE_SAFE, ABOVE_SAFE + 1, 2**300, 2**300 + 1, 10**4300 - 2, 5, -5]
        decided = set()
        for low in ends:
            for high in ends:
                answers = []
                for sent in (
                    {"min": low, "max": high},
                    {"min": str(low), "max": high},
                    {"min": low, "max": str(high)},
                    {"min": str(low), "max": str(high)},
                ):
                    errors, _ = validate_form_data(
                        {"elements": [element]}, {"elements": {"Span": sent}}
                    )
                    answers.append([error.code for error in errors])
                assert answers == [["range_order"] if low > high else []] * 4
                decided.add(low > high)
        assert decided == {True, False}

    def test_only_a_long_integer_has_the_decimal_beside_it_rounded(self, monkeypatch):
        from app.services import validation

        rounded = []
        whole = validation._whole
        monkeypatch.setattr(
            validation,
            "_whole",
            lambda number, rounding: (
                rounded.append(rounding) or whole(number, rounding)
            ),
        )
        long, text = 10**4300 - 2, "9" * 4300

        assert validation._exceeds(long, validation._as_number(text, True)) is False
        assert validation._exceeds(validation._as_number(text, True), long) is True
        assert rounded == ["ROUND_FLOOR", "ROUND_CEILING"]

        del rounded[:]
        assert (
            validation._exceeds(2**256 - 1, validation._as_number(text, True)) is False
        )
        assert (
            validation._exceeds(validation._as_number("0.5", True), 2**256 - 1) is False
        )
        assert validation._exceeds(long, long - 1) is True
        assert validation._exceeds(Decimal("2.5"), Decimal("2.25")) is True
        assert rounded == []

        assert validation._exceeds(2**256, validation._as_number("0.5", True)) is True
        assert rounded == ["ROUND_FLOOR"]

    @pytest.mark.parametrize("number_first", [True, False], ids=["number", "text"])
    @pytest.mark.parametrize("limits", [False, True], ids=["free", "limited"])
    def test_many_ranges_of_a_long_number_and_a_long_text_at_once(
        self, number_first, limits
    ):
        # The number became a decimal for each comparison: 20,000 such Ranges
        # took six seconds, twice what two texts take.
        item = {"idShort": "Item", "modelType": "Range", "valueType": "xs:integer"}
        if limits:
            item["allowedRange"] = {"min": "-" + "9" * 4300, "max": "9" * 4300}
        schema = {
            "elements": [
                {
                    "idShort": "Values",
                    "modelType": "SubmodelElementList",
                    "cardinality": "[0..1]",
                    "itemTemplate": item,
                }
            ]
        }
        low, high = 10**4300 - 2, 10**4300 - 1
        one = (
            {"min": low, "max": str(high)}
            if number_first
            else {"min": str(low), "max": high}
        )
        started = time.perf_counter()

        errors, _ = validate_form_data(
            schema, {"elements": {"Values": {"items": [one] * 2_000}}}
        )

        assert errors == []
        assert time.perf_counter() - started < 3

    @pytest.mark.parametrize("digits", [*range(1, 40), 100, 1999, 2000, 2001, 4299])
    def test_an_integer_is_written_out_exactly_when_it_may_be_short_enough(
        self, digits
    ):
        from app.services import validation

        # The longest integer of that many digits, and the first that is
        # longer by a factor the estimate must not miss.
        for sign in (1, -1):
            fits = sign * (10**digits - 1)
            assert validation._as_text(fits, digits) == str(fits)
            assert validation._as_text(sign * 3 * 10**digits, digits) is None
            assert validation._as_text(sign * 10 ** (digits + 1), digits) is None

    def test_an_integer_as_long_as_a_pattern_reads_is_not_written_out(self):
        from app.services import validation

        # A pattern is applied to 2000 characters at most. An estimate of
        # four bits a digit wrote out integers of up to 2408 digits.
        assert validation._as_text(10**2001, 2000) is None
        assert validation._as_text(10**2400, 2000) is None
        assert validation._as_text(10**2000 - 1, 2000) == "9" * 2000

    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:string"])
    @pytest.mark.parametrize(
        ("rules", "refusal"),
        [
            (
                {
                    "allowedValues": [{"value": "8"}, {"value": "9"}],
                    "allowedValuesStrict": True,
                },
                "not_allowed",
            ),
            (
                {"allowedValues": [{"value": "8"}, {"value": "9"}]},
                "not_in_value_list",
            ),
            ({"exampleValues": ["8", "9"]}, None),
            ({"pattern": "[89]"}, "pattern_mismatch"),
        ],
        ids=["strict", "list", "examples", "pattern"],
    )
    def test_a_one_digit_number_meets_one_character_texts(
        self, value_type, rules, refusal
    ):
        # Eight and nine are the largest numbers of four bits and of one digit.
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "valueType": value_type,
            "cardinality": "[0..1]",
            **rules,
        }

        def codes(value):
            errors, warnings = validate_form_data(
                {"elements": [element]}, {"elements": {"Value": {"value": value}}}
            )
            return [problem.code for problem in errors + warnings]

        for value in (8, 9, "8", "9"):
            assert codes(value) == ([] if refusal else ["example_value"]), value
        for value in (7, -9, 10, 15, 16, 99, 10**20, "7", "10"):
            assert codes(value) == ([refusal] if refusal else []), value

    def test_a_value_without_limits_is_not_read_as_a_number(self, monkeypatch):
        from app.services import validation

        read = []
        as_number = validation._as_number
        monkeypatch.setattr(
            validation,
            "_as_number",
            lambda value, exact: read.append(value) or as_number(value, exact),
        )

        def check(value_type, value, **rules):
            del read[:]
            element = {
                "idShort": "Value",
                "modelType": "Property",
                "valueType": value_type,
                "cardinality": "[0..1]",
                **rules,
            }
            errors, _ = validate_form_data(
                {"elements": [element]}, {"elements": {"Value": {"value": value}}}
            )
            return [error.code for error in errors], len(read)

        assert check("xs:string", "9" * 4300) == ([], 0)
        assert check("xs:double", "9" * 4300) == ([], 0)
        assert check("xs:integer", "9" * 4300) == ([], 0)
        assert check("xs:dateTime", "2026-12-18T00:00:00Z") == ([], 0)
        # A schema built from a template has limits with nothing in them.
        for empty in ({"min": None, "max": None}, {}):
            for value_type in ("xs:string", "xs:double", "xs:integer"):
                assert check(value_type, "9" * 4300, constraints=empty) == ([], 0)
                assert check(value_type, "9" * 4300, allowedRange=empty) == ([], 0)
        assert check("xs:double", "7", constraints={"min": None, "max": "6"}) == (
            ["out_of_range"],
            1,
        )
        assert check("xs:double", "7", constraints={"min": "8", "max": None}) == (
            ["out_of_range"],
            1,
        )
        # A limit of the type, of the template or of the schema asks for one.
        assert check("xs:byte", "128") == (["out_of_range"], 1)
        assert check("xs:long", str(LONG_MIN - 1)) == (["out_of_range"], 1)
        assert check("xs:double", "7", allowedRange={"min": "8", "max": None}) == (
            ["out_of_range"],
            1,
        )
        assert check("xs:integer", "7", constraints={"min": 8}) == (
            ["out_of_range"],
            1,
        )

    def test_a_length_is_counted_without_the_space_around_a_value(self):
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "valueType": "xs:string",
            "cardinality": "[0..1]",
            "maxLength": 3,
        }

        def warned(value):
            _, warnings = validate_form_data(
                {"elements": [element]}, {"elements": {"Value": {"value": value}}}
            )
            return [warning.code for warning in warnings]

        assert warned("  abc  ") == []
        assert warned("abc") == []
        assert warned("abcd") == ["value_format"]
        assert warned("  abcd  ") == ["value_format"]

    @pytest.mark.parametrize("kind", ["Property", "Range"])
    @pytest.mark.parametrize(
        "value_type", ["xs:integer", "xs:long", "xs:decimal", "xs:double", "xs:string"]
    )
    @pytest.mark.parametrize("shape", ["list", "object"])
    def test_long_integers_inside_a_list_or_an_object_are_not_written_out(
        self, kind, value_type, shape
    ):
        # A value is whatever the JSON of a request holds. A list was written
        # out to learn that it is no number, with every long integer in it,
        # up to three times for each end of a Range.
        written = []

        class Listed(list):
            def __repr__(self):
                written.append(1)
                return super().__repr__()

        class Named(dict):
            def __repr__(self):
                written.append(1)
                return super().__repr__()

        longest = 10**4300 - 1
        value = Listed([longest]) if shape == "list" else Named(a=longest)
        item = {
            "idShort": "Item",
            "modelType": kind,
            "valueType": value_type,
            "allowedRange": {"min": "0", "max": "9" * 4300},
        }
        one = {"value": value} if kind == "Property" else {"min": value, "max": value}

        errors, _ = validate_form_data(
            _list_of(item), {"elements": {"Values": {"items": [one] * 3}}}
        )

        codes = {error.code for error in errors}
        assert codes == (set() if value_type == "xs:string" else {"type_mismatch"})
        assert written == []
        # A value list, a pattern or an example value compares a value of
        # the type as text. Only then is it written out, as before.
        if kind == "Property" and value_type == "xs:string":
            validate_form_data(
                _list_of(item | {"exampleValues": ["x"]}),
                {"elements": {"Values": {"items": [one] * 3}}},
            )
            assert len(written) == 3

    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:long", "xs:decimal"])
    @pytest.mark.parametrize("sign", [1, -1])
    def test_an_integer_too_long_to_read_is_no_number_and_has_no_limits_to_keep(
        self, value_type, sign
    ):
        # Text too long to read exactly is held to its limits as the double it
        # rounds to, so that ``1e5000`` exceeds every maximum. An integer of
        # that length is no value of the type at all: it is told so once and
        # is not rounded to a double to be held to limits as well.
        from app.services import validation

        too_long = sign * 10**4300
        schema = {
            "elements": [
                {
                    "idShort": "Count",
                    "modelType": "Property",
                    "valueType": value_type,
                    "allowedRange": {"min": "0", "max": "10"},
                }
            ]
        }

        assert validation._as_number(too_long, True) is None
        errors, _ = validate_form_data(
            schema, {"elements": {"Count": {"value": too_long}}}
        )

        assert [error.code for error in errors] == ["type_mismatch"]

    def test_a_list_or_an_object_is_no_number(self):
        from app.services import validation
        from app.utils.exact_numbers import exact_integer, exact_number, is_whole

        class Loud:
            def __str__(self):
                raise AssertionError("written out")

            __repr__ = __str__

        for value in ([5], {"a": 5}, (5,), {5}, b"5", bytearray(b"5"), Loud()):
            assert exact_number(value) is None
            assert exact_integer(value) is None
            assert is_whole(value) is False
            assert validation._as_number(value, True) is None
        # Text and the number types are read as before.
        assert exact_number(" 5 ") == exact_number(Decimal(5)) == exact_number(5.0) == 5
        assert validation._as_number("1e5000", True) == Decimal("Infinity")
        assert validation._as_number(float("inf"), True) == Decimal("Infinity")
        assert validation._as_number(Decimal("1e5000"), True) == Decimal("Infinity")

    def test_a_schema_built_from_a_template_has_few_values_read_as_numbers(
        self, monkeypatch
    ):
        from app.services import validation

        # The parser gives every Property "constraints", empty for a type
        # without limits. Reading each value as a number for them cost eight
        # times as much for a long text in a text field as it did before.
        schema = _schema()
        by_id = _by_id(schema)
        assert by_id["Note"]["constraints"] == {"min": None, "max": None}
        assert by_id["Level"]["constraints"] == {"min": None, "max": None}
        read = []
        as_number = validation._as_number
        monkeypatch.setattr(
            validation,
            "_as_number",
            lambda value, exact: read.append(value) or as_number(value, exact),
        )
        form = _with(Note="9" * 4300, Level="9" * 300, Whole="9" * 4300, Small="7")

        errors, _ = validate_form_data(schema, form)

        assert errors == []
        # The ends of the two Ranges are always read, and "7" is Small.
        assert "9" * 4300 not in read and "9" * 300 not in read
        assert read.count("7") == 1
        # Each Property with its own value: only those with a limit that
        # has an end have it read.
        marks = {
            id_short: str(100 + place)
            for place, (id_short, element) in enumerate(by_id.items())
            if element["modelType"] == "Property"
        }
        read.clear()
        validate_form_data(schema, _with(**marks))
        assert {id_short for id_short, mark in marks.items() if mark in read} == {
            "Serial",
            "Counter",
            "Lowest",
            "Small",
            "Limited",
            "Short",
            "Byte",
            "Positive",
        }
        assert len(marks) > 8

    def test_long_texts_in_a_field_without_limits_are_not_read_at_all(
        self, monkeypatch
    ):
        from app.services import validation

        # Counted, not timed: neither the exact reader nor the reader of
        # doubles is called for a field of a parsed schema that has no limit.
        schema = _schema()
        calls = []
        for name in ("exact_number", "_as_double"):
            reader = getattr(validation, name)
            monkeypatch.setattr(
                validation,
                name,
                lambda value, reader=reader, name=name: (
                    calls.append(name) or reader(value)
                ),
            )
        form = {"elements": {"Values": {"items": [{"value": "9" * 4300}] * 50}}}

        for id_short, expected in (("Note", 0), ("Level", 0), ("Whole", 0)):
            del calls[:]
            item = dict(_by_id(schema)[id_short], idShort="Item")
            errors, _ = validate_form_data(_list_of(item), form)
            assert errors == []
            assert len(calls) == expected, (id_short, calls[:3])
        # A field with limits has each value read once, and each limit once.
        del calls[:]
        item = dict(_by_id(schema)["Counter"], idShort="Item")
        errors, _ = validate_form_data(_list_of(item), form)
        assert len(errors) == 50
        assert calls == ["exact_number"] * 52

    @pytest.mark.parametrize("value_type", ["xs:double", "xs:float", "xs:string", None])
    @pytest.mark.parametrize(
        ("limits", "value", "refused"),
        [
            # Both are the double 0.3, which is what is written.
            ({"min": "0", "max": "0.3"}, "0.30000000000000001", False),
            ({"min": "0.30000000000000001", "max": "1"}, "0.3", False),
            ({"min": "0", "max": "0.3"}, "0.30000000000000004", True),
            # The double 0.1 is a little more than 0.1, and 0.3 a little less.
            ({"min": "0", "max": "0.1"}, "0.1", False),
            ({"min": "0", "max": "0.1"}, 0.1, False),
            ({"min": "0.3", "max": None}, "0.3", False),
            ({"min": "0.3", "max": None}, 0.3, False),
            # 2**53 + 1 is written as 2**53.
            ({"min": "0", "max": "9007199254740992"}, "9007199254740993", False),
            ({"min": "0", "max": "9007199254740992"}, 9007199254740993, False),
            ({"min": "9007199254740993", "max": None}, "9007199254740992", False),
            ({"min": "0", "max": "9007199254740992"}, "9007199254740994", True),
            ({"min": "0", "max": "9007199254740992"}, 9007199254740994, True),
            # Beyond every double, as text, as a number and with an exponent.
            ({"min": None, "max": "1e308"}, "1e5000", True),
            ({"min": None, "max": "1e308"}, "9" * 400, True),
            ({"min": None, "max": "1e308"}, 10**400, True),
            ({"min": "-1e308", "max": None}, -(10**400), True),
            ({"min": "-1e308", "max": None}, "-1e5000", True),
            # A limit beyond every double holds nothing back, as before.
            ({"min": None, "max": "1" + "0" * 400}, "1e5000", False),
            ({"min": None, "max": "1e308"}, "1e308", False),
            ({"min": "5", "max": None}, 4.999999999999999, True),
            ({"min": "5", "max": None}, 5.0, False),
            ({"min": "5", "max": None}, "nan", False),
            ({"min": "5", "max": None}, True, False),
        ],
    )
    def test_a_double_is_held_to_its_limits_as_the_double_it_is_written_as(
        self, value_type, limits, value, refused
    ):
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "cardinality": "[0..1]",
            "allowedRange": limits,
            **({"valueType": value_type} if value_type else {}),
        }

        errors, _ = validate_form_data(
            {"elements": [element]}, {"elements": {"Value": {"value": value}}}
        )

        # A JSON integer beyond every double is no double at all, as before.
        beyond = isinstance(value, int) and abs(value) > 10**308
        code = (
            "type_mismatch"
            if beyond and value_type in ("xs:double", "xs:float")
            else "out_of_range"
        )
        assert [error.code for error in errors] == ([code] if refused else [])

    @pytest.mark.parametrize(
        ("value_type", "exact"),
        [
            ("xs:double", False),
            ("xs:float", False),
            ("xs:string", False),
            (None, False),
            ("xs:decimal", True),
            ("xs:integer", True),
            ("xs:unsignedLong", True),
            ("xsd:long", True),
            ("xs:short", True),
            ("xs:byte", True),
            ("bigint", True),
            ("Int64", True),
        ],
    )
    def test_only_an_integer_or_a_decimal_is_held_to_its_limits_digit_for_digit(
        self, value_type, exact
    ):
        from app.services import validation

        assert validation._keeps_every_digit(value_type) is exact
        # 2**53 + 1 against a maximum of 2**53.
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "valueType": value_type,
            "cardinality": "[0..1]",
            "allowedRange": {"min": None, "max": str(ABOVE_SAFE - 1)},
        }
        for value in (str(ABOVE_SAFE), ABOVE_SAFE):
            errors, _ = validate_form_data(
                {"elements": [element]}, {"elements": {"Value": {"value": value}}}
            )
            assert ("out_of_range" in [error.code for error in errors]) is exact

    @pytest.mark.parametrize("value_type", ["xs:double", "xs:float", "xs:string", None])
    @pytest.mark.parametrize(
        ("qualifier", "declared", "value", "refused"),
        [
            # A limit beyond every double is infinity for a double. As a
            # maximum it bounds nothing, as a minimum it refuses every finite
            # value, and the other way round below zero. This is as before.
            (">= 1e400", {"min": "1" + "0" * 400, "max": None}, "5", True),
            (">= 1e400", {"min": "1" + "0" * 400, "max": None}, "1e308", True),
            (">= 1e400", {"min": "1" + "0" * 400, "max": None}, "inf", False),
            ("<= 1e400", {"min": None, "max": "1" + "0" * 400}, "1e308", False),
            ("<= -1e400", {"min": None, "max": "-1" + "0" * 400}, "-5", True),
            (">= -1e400", {"min": "-1" + "0" * 400, "max": None}, "-1e308", False),
            # A limit written in hexadecimal is rounded to a double like one
            # written in decimal: 2**53 + 3 is the double 2**53 + 4. It used
            # to be compared as the integer it is, which refused 2**53 + 4.
            (
                "[0, 0x20000000000003]",
                {"min": "0", "max": "9007199254740995"},
                "9007199254740996",
                False,
            ),
            (
                "[0, 9007199254740995]",
                {"min": "0", "max": "9007199254740995"},
                "9007199254740996",
                False,
            ),
            (
                "[0, 0x20000000000003]",
                {"min": "0", "max": "9007199254740995"},
                "9007199254740998",
                True,
            ),
            # A limit that is not read as an exact number is left out for
            # every type. A float used to round it to infinity or to zero,
            # and a double was held to that.
            ("[1e401, 1e402]", None, "5", False),
            ("[1e-401, 1]", {"min": None, "max": "1"}, "-0.5", False),
            ("[1e-401, 1]", {"min": None, "max": "1"}, "1.5", True),
            ("[0, 1e0000001]", {"min": "0", "max": None}, "50", False),
            ("[0, 1e0000001]", {"min": "0", "max": None}, "-1", True),
            ("[" + "9" * 4301 + ", 5]", {"min": None, "max": "5"}, "1", False),
            ("[0." + "0" * 4300 + "1, 5]", {"min": None, "max": "5"}, "-1", False),
            ("[0x1" + "0" * 3572 + ", 5]", {"min": None, "max": "5"}, "1", False),
        ],
    )
    def test_a_double_is_held_to_what_is_read_of_a_limit_beyond_every_double_or_every_number(
        self, value_type, qualifier, declared, value, refused
    ):
        assert parse_allowed_range(qualifier) == declared
        element = {
            "idShort": "Value",
            "modelType": "Property",
            "cardinality": "[0..1]",
            **({"valueType": value_type} if value_type else {}),
            **({"allowedRange": declared} if declared else {}),
        }

        errors, _ = validate_form_data(
            {"elements": [element]}, {"elements": {"Value": {"value": value}}}
        )

        assert [error.code for error in errors] == (["out_of_range"] if refused else [])

    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:long", "xs:decimal"])
    @pytest.mark.parametrize(
        ("low", "high", "out_of_order"),
        [
            # An end that only a float reads is no value of the type. It is
            # still put in order with the other end as that float, as before.
            ("1_000", "5", True),
            ("5", "1_000", False),
            ("\u0661\u0662\u0663", "5", True),
            ("5", "1e-500", True),
            ("1e5000", "5", True),
            ("5", "1e5000", False),
        ],
    )
    def test_an_end_that_only_a_float_reads_is_still_put_in_order(
        self, value_type, low, high, out_of_order
    ):
        element = {
            "idShort": "Span",
            "modelType": "Range",
            "valueType": value_type,
            "cardinality": "[0..1]",
        }

        errors, _ = validate_form_data(
            {"elements": [element]}, {"elements": {"Span": {"min": low, "max": high}}}
        )

        codes = {error.code for error in errors}
        assert "type_mismatch" in codes
        assert ("range_order" in codes) is out_of_order

    @pytest.mark.parametrize("value_type", ["xs:double", "xs:float", None])
    def test_the_ends_of_a_range_of_doubles_are_ordered_as_doubles(self, value_type):
        element = {
            "idShort": "Span",
            "modelType": "Range",
            "cardinality": "[0..1]",
            **({"valueType": value_type} if value_type else {}),
        }

        def in_order(low, high):
            errors, _ = validate_form_data(
                {"elements": [element]},
                {"elements": {"Span": {"min": low, "max": high}}},
            )
            return "range_order" not in [error.code for error in errors]

        # Both ends are the same double.
        assert in_order("0.30000000000000001", "0.3")
        assert in_order(str(ABOVE_SAFE), str(ABOVE_SAFE - 1))
        assert in_order(ABOVE_SAFE, float(ABOVE_SAFE - 1))
        assert not in_order("0.30000000000000004", "0.3")
        assert not in_order(str(ABOVE_SAFE + 1), str(ABOVE_SAFE - 1))
        assert not in_order("1e5000", "1e308")
        assert not in_order(10**400, "1e308")
        assert not in_order("-1e308", -(10**400))
        assert in_order("1e5000", 10**400)
        assert not in_order("2", "1")
        assert in_order("1", "2")

    def test_the_ends_of_a_range_of_decimals_are_ordered_digit_for_digit(self):
        element = {
            "idShort": "Span",
            "modelType": "Range",
            "valueType": "xs:decimal",
            "cardinality": "[0..1]",
        }
        errors, _ = validate_form_data(
            {"elements": [element]},
            {"elements": {"Span": {"min": "0.30000000000000001", "max": "0.3"}}},
        )

        assert [error.code for error in errors] == ["range_order"]

    def test_a_double_is_what_text_of_any_form_rounds_to(self):
        from app.services import validation

        as_double = validation._as_double
        assert as_double(" 2.5 ") == as_double(2.5) == as_double(Decimal("2.5")) == 2.5
        assert as_double(7) == 7.0 and type(as_double(7)) is float
        assert as_double(2**70) == 2.0**70
        assert as_double(10**400) == math.inf
        assert as_double(-(10**400)) == -math.inf
        assert as_double("1e5000") == math.inf
        assert as_double("-inf") == -math.inf
        assert as_double(Decimal("1e5000")) == math.inf
        for value in (None, True, False, "", " ", "x", "nan", float("nan"), "0x10"):
            assert as_double(value) is None, value
        for value in ([5], {"a": 5}, (5,), b"5", Decimal("NaN"), Decimal("sNaN")):
            assert as_double(value) is None, value
        assert validation._as_number("x", False) is None
        assert validation._as_number(" 7 ", False) == 7.0
        assert type(validation._as_number("7", False)) is float
        assert type(validation._as_number("7.0", True)) is Decimal

    def test_an_ordinary_integer_is_the_number_its_digits_are_read_as(self):
        # Short text of nothing but digits is taken as the integer at once.
        # It is the number that reading it exactly gives, and no other text
        # is taken that way.
        from app.services import validation
        from app.utils.exact_numbers import exact_number

        texts = [
            "0",
            "7",
            "42",
            "007",
            "-0",
            "+0",
            "-5",
            "+5",
            "9" * 18,
            "-" + "9" * 17,
        ]
        for text in texts:
            number = validation._as_number(text, True)
            assert type(number) is int, text
            assert number == exact_number(text) == int(text), text
        others = [
            "9" * 19,
            "-" + "9" * 18,
            " 7",
            "7 ",
            "7.",
            "7.0",
            "1e1",
            "0x7",
            "1_0",
        ]
        others += [
            "",
            " ",
            "+",
            "-",
            "+-7",
            "--7",
            "7-",
            "\u0664\u0662",
            "4\u00b2",
            "\uff17",
        ]
        others += ["9" * 4300, "9" * 4301, "-" + "9" * 4301, "1" + "0" * 5000]
        for text in others:
            number = validation._as_number(text, True)
            assert type(number) is not int, text[:20]
            exact = exact_number(text)
            if exact is not None:
                assert number == exact, text[:20]
        assert validation._as_number("\u0664\u0662", True) == 42.0
        assert validation._as_number("9" * 4301, True) == Decimal("Infinity")
        for text in ("", " ", "+", "-", "+-7", "--7", "7-", "4\u00b2"):
            assert validation._as_number(text, True) is None, text
        # A JSON integer is taken as it stands, and measured only when it is
        # long.
        for number in (0, -1, 2**64, -(2**64), 2**64 + 1, 10**4300 - 1):
            assert validation._as_number(number, True) is number
        assert validation._as_number(True, True) is None

    def test_an_integer_beside_the_limits_of_its_type_is_compared_as_it_stands(
        self, monkeypatch
    ):
        from app.services import validation

        limits = [None, 0, -1, 255, -(2**63), 2**63 - 1, 2**64 - 1, 2**64, -(2**64)]
        numbers = [0, -1, 1, 255, 256, 2**63, -(2**63) - 1, 2**64, 2**64 + 1, 10**400]
        for low in limits:
            for high in limits:
                for number in numbers + [-number for number in numbers]:
                    # The same limits as text are read and kept as before.
                    as_text = validation._outside(
                        number,
                        None if low is None else str(low),
                        None if high is None else str(high),
                        "range",
                    )
                    assert validation._outside(number, low, high, "range") == as_text
        assert (
            validation._outside(5, 6, None, "range")
            == "Value must be at least 6 (range)"
        )
        assert (
            validation._outside(5, None, 4, "range")
            == "Value must be at most 4 (range)"
        )
        # What is no limit when it is read is none here either: true and
        # false, and an integer too long to be a number.
        assert validation._outside(0, True, None, "range") is None
        assert validation._outside(2, None, True, "range") is None
        assert validation._outside(5, 10**4300, None, "range") is None
        assert validation._outside(5, None, -(10**4300), "range") is None
        # A limit beyond the limits of every integer type is read as before.
        assert validation._outside(5, 2**64 + 1, None, "range") == (
            f"Value must be at least {2**64 + 1} (range)"
        )

        # Most values are such integers. None of them has a limit looked up
        # or a number read from text.
        calls = []
        for name in ("_limit", "exact_number", "_as_double"):
            original = getattr(validation, name)
            monkeypatch.setattr(
                validation,
                name,
                lambda *args, _name=name, _original=original: (
                    calls.append(_name) or _original(*args)
                ),
            )
        for value_type, low, high in (
            ("xs:int", -(2**31), 2**31 - 1),
            ("xs:unsignedByte", 0, 255),
            ("xs:long", None, None),
            ("xs:unsignedLong", None, None),
            ("xs:nonNegativeInteger", 0, None),
        ):
            item = {
                "idShort": "Item",
                "modelType": "Property",
                "valueType": value_type,
                "constraints": {"min": low, "max": high},
            }
            span = {"idShort": "Item", "modelType": "Range", "valueType": value_type}
            for template, one in (
                (item, {"value": 42}),
                (item, {"value": "42"}),
                (span, {"min": 1, "max": 2}),
                (span, {"min": "1", "max": "2"}),
            ):
                errors, _ = validate_form_data(
                    _list_of(template), {"elements": {"Values": {"items": [one] * 5}}}
                )
                assert errors == []
        assert calls == []
        # The limits still hold.
        errors, _ = validate_form_data(
            _list_of(
                item
                | {
                    "valueType": "xs:unsignedByte",
                    "constraints": {"min": 0, "max": 255},
                }
            ),
            {
                "elements": {
                    "Values": {
                        "items": [{"value": 256}, {"value": "256"}, {"value": -1}]
                    }
                }
            },
        )
        assert [error.code for error in errors] == ["out_of_range"] * 3

    def test_an_ordinary_integer_is_decided_alike_the_short_way_and_the_long(
        self, monkeypatch
    ):
        from app.services import validation

        class Whole(int):
            pass

        values = [
            *(0, 1, -1, 5, 255, 256, True, Whole(7), 2**63, -(2**63) - 1),
            *(2**64, -(2**64), 2**64 + 1, -(2**64) - 1, 2**64 + 2**63, 1.0, 1.5),
            *("0", "-0", "+5", "007", "5", " 5 ", "256", "-1", "1.0", "1e2"),
            *("9" * 18, "9" * 19, "-" + "9" * 18, "+" + "9" * 17, "5 5", "", "+"),
            *("\u0665", "\uff15", "0x10", "1_0", "abc", None, [5], {"a": 5}),
            *(Decimal("5"), Decimal("5.5"), "+-5", "-+5", "--5", "x5"),
        ]
        lows = [None, 0, "0", -(2**64) - 1]
        highs = [None, 10, "10", 2**64, 2**64 + 1]
        limits = [{"min": low, "max": high} for low in lows for high in highs]
        limits += [{"min": True, "max": "abc"}, {"min": "-1", "max": "2.5"}]
        limits += [{"min": True, "max": None}, {"min": True, "max": 10}]
        limits += [{"min": None, "max": True}, {"min": 0, "max": True}]
        limits += [{"min": 2.5, "max": Decimal("7.5")}, {"min": 5, "max": "1e400"}]
        limits += [{"min": 2**64 + 2**63, "max": 2**65}]
        types = ["xs:int", "xs:unsignedLong", "xs:integer", "xs:decimal", "xs:double"]

        def decisions():
            decided = []
            for value_type in types:
                for held_in in ("constraints", "allowedRange"):
                    for limit in limits:
                        item = {"idShort": "Item", "modelType": "Property"}
                        item |= {"valueType": value_type, held_in: limit}
                        form = {"items": [{"value": value} for value in values]}
                        errors, _ = validate_form_data(
                            _list_of(item), {"elements": {"Values": form}}
                        )
                        decided.append([(e.field, e.code, e.message) for e in errors])
                        span = item | {"modelType": "Range"}
                        form = {"items": [{"min": v, "max": 5} for v in values]}
                        form["items"] += [{"min": 5, "max": v} for v in values]
                        errors, _ = validate_form_data(
                            _list_of(span), {"elements": {"Values": form}}
                        )
                        decided.append([(e.field, e.code, e.message) for e in errors])
            return decided

        short = decisions()
        assert validation._plain_integer(5) == 5
        # No integer lies within these, so every value goes the long way.
        monkeypatch.setattr(validation, "_PLAIN", -1)
        monkeypatch.setattr(validation, "_PLAIN_TEXT", 0)
        assert validation._plain_integer(5) is None
        assert validation._plain_integer("5") is None
        long = decisions()
        assert len(short) == 2 * 2 * len(types) * len(limits)
        assert sum(map(len, short)) > 5000
        assert short == long

    def test_a_value_outside_both_ranges_is_refused_for_the_allowed_range(self):
        item = {
            "idShort": "Item",
            "modelType": "Property",
            "valueType": "xs:unsignedByte",
            "constraints": {"min": 0, "max": 255},
            "allowedRange": {"min": "1", "max": "64"},
        }
        form = {"items": [{"value": 300}, {"value": "-5"}, {"value": 200}]}
        errors, _ = validate_form_data(_list_of(item), {"elements": {"Values": form}})
        assert [error.message for error in errors] == [
            "Value must be at most 64 (allowed range)",
            "Value must be at least 1 (allowed range)",
            "Value must be at most 64 (allowed range)",
        ]
        # Without an allowed range the limits of the type are the ones named.
        del item["allowedRange"]
        errors, _ = validate_form_data(_list_of(item), {"elements": {"Values": form}})
        assert [error.message for error in errors] == [
            "Value must be at most 255 (range of the value type)",
            "Value must be at least 0 (range of the value type)",
        ]

    @pytest.mark.parametrize(
        ("value_type", "allowed", "value"),
        [
            ("xs:unsignedByte", {"min": "0", "max": "1000"}, 300),
            ("xs:unsignedByte", {"min": "0", "max": "1000"}, "300"),
            ("xs:long", {"min": "0", "max": "1e30"}, 2**63),
            ("xs:long", {"min": "-1e30", "max": None}, str(-(2**63) - 1)),
            ("xs:nonNegativeInteger", {"min": "-10", "max": "10"}, -5),
            ("xs:negativeInteger", {"min": None, "max": "10"}, "0"),
        ],
    )
    @pytest.mark.parametrize("declared", ["declared", "empty", "known"])
    def test_a_value_within_its_allowed_range_is_still_held_to_its_type(
        self, value_type, allowed, value, declared
    ):
        # A template may allow more than the type holds. The limits of the
        # type are in the schema as the parser gives it, which leaves them
        # empty for the 64-bit types, and they are known for an integer type
        # where a schema does not carry them.
        from app.utils.xsd_mapping import get_integer_bounds

        low, high = get_integer_bounds(value_type)
        item = {"idShort": "Item", "valueType": value_type, "allowedRange": allowed}
        item["cardinality"] = "[0..1]"
        if declared == "declared":
            item["constraints"] = {"min": low, "max": high}
        elif declared == "empty":
            item["constraints"] = {"min": None, "max": None}
        inside = 5 if high is None or high >= 5 else -5
        for model_type, forms in (
            ("Property", [{"value": value}, {"value": inside}]),
            ("Range", [{"min": value, "max": None}, {"min": None, "max": value}]),
            ("Range", [{"min": inside, "max": inside}]),
        ):
            errors, _ = validate_form_data(
                _list_of(item | {"modelType": model_type}),
                {"elements": {"Values": {"items": forms}}},
            )
            refused = [form for form in forms if value in form.values()]
            assert [error.code for error in errors] == ["out_of_range"] * len(refused)
            for error in errors:
                assert error.message.endswith("(range of the value type)")
                assert str(low if low is not None and int(value) < low else high) in (
                    error.message
                )

    def test_an_empty_allowed_range_leaves_the_limits_of_the_schema_in_force(self):
        # The limits of the schema are the limits of the type today. Were
        # they ever narrower, an allowed range without an end must not end
        # the check before they are met.
        item = {
            "idShort": "Item",
            "modelType": "Property",
            "valueType": "xs:int",
            "allowedRange": {"min": None, "max": None},
            "constraints": {"min": 0, "max": 100},
        }
        form = {"items": [{"value": 150}, {"value": "-1"}, {"value": 100}]}
        errors, _ = validate_form_data(_list_of(item), {"elements": {"Values": form}})
        assert [error.message for error in errors] == [
            "Value must be at most 100 (range of the value type)",
            "Value must be at least 0 (range of the value type)",
        ]

    def test_what_is_learned_of_a_type_is_kept_for_a_name_of_ordinary_length_only(self):
        from app.services import validation

        assert validation._numbers_of("xs:int") == (True, (-(2**31), 2**31 - 1))
        assert validation._numbers_of("xsd:unsignedByte") == (True, (0, 255))
        assert validation._numbers_of("xs:decimal") == (True, None)
        assert validation._numbers_of("bigint") == (True, None)
        for value_type in ("xs:double", "xs:string", "", None, 0, 5, [], {}):
            assert validation._numbers_of(value_type) == (False, None)
        # A schema may name any type. What is kept is bounded in number and
        # in length, so a request cannot leave megabytes behind.
        assert validation._numbers_of_name.cache_info().maxsize == 256
        kept = validation._numbers_of_name.cache_info().currsize
        long_name = "xs:int" + " " * 64
        assert validation._numbers_of(long_name) == (True, (-(2**31), 2**31 - 1))
        assert validation._numbers_of("x" * 65) == (False, None)
        assert validation._numbers_of("int" * 30) == (True, None)
        assert validation._numbers_of_name.cache_info().currsize == kept

    def test_a_limit_is_rounded_down_before_it_is_rounded_up(self):
        from app.services import validation

        # The same limit between two whole numbers is the most of one field
        # and the least of the next, so it is rounded down first and up after.
        limit = "1" + "0" * 300 + ".5"
        below, above = 10**300, 10**300 + 1

        def field(id_short, **limits):
            return {
                "idShort": id_short,
                "modelType": "Property",
                "valueType": "xs:integer",
                "cardinality": "[0..1]",
                "allowedRange": {"min": None, "max": None, **limits},
            }

        schema = {"elements": [field("Most", max=limit), field("Least", min=limit)]}

        def refused(value):
            errors, _ = validate_form_data(
                schema,
                {"elements": {"Most": {"value": value}, "Least": {"value": value}}},
            )
            return [(error.field, error.code) for error in errors]

        assert refused(below) == [("Least", "out_of_range")]
        assert refused(above) == [("Most", "out_of_range")]
        number = validation._read_limit("2.5")
        assert (number.down, number.up, number.double) == (2, 3, 2.5)
        number = validation._read_limit("-2.5")
        assert (number.up, number.down, number.double) == (-2, -3, -2.5)

    @pytest.mark.parametrize("first", ["number", "double"])
    def test_an_integer_limit_and_an_equal_double_are_kept_apart(
        self, first, monkeypatch
    ):
        from app.services import validation

        # 2**70 == 2.0**70, and the double is read as the digits it is
        # written with, which is another number.
        limits = [2**70, 2.0**70] if first == "number" else [2.0**70, 2**70]
        seen = []

        def look(*_):
            seen.extend(validation._limit(limit).number for limit in limits)
            assert len(validation._LIMITS.get()) == 2

        monkeypatch.setattr(validation, "_validate_elements", look)
        validate_form_data({"elements": []}, {"elements": {}})

        assert sorted(seen) == sorted([Decimal(2**70), Decimal(repr(2.0**70))])
        assert seen[0] != seen[1]
        assert seen == [validation._limit(limit).number for limit in limits]

    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:double"])
    def test_a_long_range_end_that_is_no_number_is_refused_in_good_time(
        self, value_type
    ):
        # An end of a Range that is not a number is still tried as a float,
        # as before, which reads it from end to end.
        item = {"idShort": "Item", "modelType": "Range", "valueType": value_type}
        end = "7" * 1_000_000 + "x"
        form = {"elements": {"Values": {"items": [{"min": end, "max": "1"}] * 20}}}
        started = time.perf_counter()

        errors, _ = validate_form_data(_list_of(item), form)

        elapsed = time.perf_counter() - started
        assert {error.code for error in errors} == {"type_mismatch"}
        assert len(errors) == 20
        assert elapsed < 2


class TestKeptFromBefore:
    """Behaviour this change leaves as it was, and that nothing checked."""

    @pytest.mark.parametrize(("value", "written"), [(True, 1), (False, 0)])
    def test_true_and_false_in_an_integer_field_are_one_and_zero(self, value, written):
        form = _with(Small=value)

        assert _codes(form) == set()
        _, _, elements = _read_back(_save(form))
        assert elements["Small"].value == written

    @pytest.mark.parametrize("value_type", ["bigint", "Int64", "xs:integer32"])
    @pytest.mark.parametrize(
        ("value", "accepted"),
        [
            ("7", True),
            (str(ABOVE_SAFE), True),
            ("7.5", False),
            ("seven", False),
            ("1e401", False),
        ],
    )
    def test_a_type_name_outside_the_table_is_still_checked_as_an_integer(
        self, value_type, value, accepted
    ):
        schema = {
            "elements": [
                {"idShort": "Count", "modelType": "Property", "valueType": value_type}
            ]
        }

        errors, _ = validate_form_data(
            schema, {"elements": {"Count": {"value": value}}}
        )

        assert ({error.code for error in errors} == set()) is accepted
        assert accepted or {error.code for error in errors} == {"type_mismatch"}


class _Fetcher:
    async def fetch_template_aasx(self, template_path: str) -> bytes:
        return _template()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    get_settings.cache_clear()
    app.dependency_overrides[get_fetcher] = lambda: _Fetcher()
    yield TestClient(app)
    app.dependency_overrides.clear()
    get_settings.cache_clear()


class TestOverHttp:
    """The same path through the routes the editor calls, read as a browser reads JSON."""

    def _uploaded(self, client) -> dict:
        response = client.post(
            "/api/editor/upload",
            files={"file": ("wide.aasx", _template(), "application/octet-stream")},
        )
        assert response.status_code == 200
        body = _as_a_browser_reads(json.loads(response.text))
        assert body["success"] is True, body
        return body["schema"]

    def test_an_uploaded_package_is_exported_with_every_digit(self, client):
        schema = self._uploaded(client)
        elements = _by_id(schema)
        assert elements["Serial"]["value"] == str(ABOVE_SAFE)
        assert elements["Counter"]["value"] == str(UNSIGNED_LONG_MAX)
        assert elements["Limited"]["allowedRange"] == {
            "min": str(ABOVE_SAFE - 1),
            "max": str(ABOVE_SAFE),
        }

        response = client.post("/api/export/wide?format=aasx", json=_form(schema))

        assert response.status_code == 200, response.text
        _, files, written = _read_back(response.content)
        assert written["Serial"].value == ABOVE_SAFE
        assert written["Counter"].value == UNSIGNED_LONG_MAX
        assert written["Lowest"].value == LONG_MIN
        assert written["Whole"].value == 12345678901234567890123
        assert (written["Window"].min, written["Window"].max) == (ABOVE_SAFE, LONG_MAX)
        assert written["Ratio"].value == Decimal("0.1000000000000000055511151231257827")
        assert type(written["Counter"].value) is D.UnsignedLong
        assert "/aasx/files/manual.pdf" in files

    def test_typed_digits_reach_the_package_through_the_export_route(self, client):
        form = _form(self._uploaded(client))
        form["elements"]["Limited"] = {"value": str(ABOVE_SAFE)}
        form["elements"]["Counter"] = {"value": "18446744073709551614"}

        response = client.post("/api/export/wide?format=aasx", json=form)

        assert response.status_code == 200, response.text
        _, _, written = _read_back(response.content)
        assert written["Limited"].value == ABOVE_SAFE
        assert written["Counter"].value == UNSIGNED_LONG_MAX - 1

    @pytest.mark.parametrize(
        ("id_short", "value"),
        [
            ("Counter", "18446744073709551616"),
            ("Limited", str(ABOVE_SAFE + 1)),
            ("Serial", "9007199254740993.5"),
            ("Whole", "1e401"),
            ("Whole", "1" * 4301 + "x"),
        ],
        ids=[
            "beyond-the-type",
            "beyond-the-range",
            "a-fraction",
            "exponent",
            "not-a-number",
        ],
    )
    def test_the_export_route_refuses_what_validation_refuses(
        self, client, id_short, value
    ):
        form = _form(self._uploaded(client))
        form["elements"][id_short] = {"value": value}
        started = time.perf_counter()

        response = client.post("/api/export/wide?format=aasx", json=form)

        assert response.status_code in (400, 422), response.text
        assert id_short in response.text
        assert response.headers["content-type"].startswith("application/json")
        assert time.perf_counter() - started < 3

    def test_the_validate_route_decides_many_long_values_at_once(self, client):
        form = _form(self._uploaded(client))
        end = {"min": "1" * 4301 + "x", "max": "1" * 4300 + "e"}
        form["elements"]["Span"] = end | {"occurrences": [end] * 500}
        started = time.perf_counter()

        response = client.post("/api/editor/validate/wide", json=form)

        assert response.status_code == 200, response.text
        assert response.json()["valid"] is False
        assert time.perf_counter() - started < 3

    @pytest.mark.parametrize(
        "route", ["/api/editor/validate/wide", "/api/export/wide?format=aasx"]
    )
    def test_a_json_number_too_long_to_write_does_not_reach_the_checks(
        self, client, route
    ):
        # Python does not read an integer of more than 4300 digits from JSON,
        # so the request is refused before it is validated or exported.
        body = json.dumps(_form(self._uploaded(client))).replace(
            json.dumps(str(ABOVE_SAFE)), "1" + "0" * 4300, 1
        )
        assert "1" + "0" * 4300 in body

        response = client.post(
            route, content=body, headers={"Content-Type": "application/json"}
        )

        assert 400 <= response.status_code < 500, response.text[:200]

    def test_the_conformance_check_of_a_form_refuses_it_too(self, client):
        form = json.dumps(_form(self._uploaded(client)))
        long = form.replace(json.dumps(str(ABOVE_SAFE)), "1" + "0" * 4300, 1)
        assert long != form

        def post(body):
            return client.post(
                "/api/conformance/check/form",
                content='{"template_name": "wide", "form_data": %s}' % body,
                headers={"Content-Type": "application/json"},
            )

        # The same request with its own value is taken, so the refusal is
        # of the number and not of the shape of the request.
        assert post(form).status_code == 200, post(form).text[:200]
        assert 400 <= post(long).status_code < 500

        def batch(body):
            return client.post(
                "/api/export/batch",
                content='[{"template_name": "wide", "form_data": %s}]' % body,
                headers={"Content-Type": "application/json"},
            )

        valid = batch(form)
        assert valid.status_code == 200 and valid.headers["content-type"] == "application/zip"
        assert 400 <= batch(long).status_code < 500

    @pytest.mark.parametrize("value_type", ["xs:integer", "xs:long", "xs:string"])
    def test_the_longest_json_number_is_decided_by_the_validate_route(
        self, client, value_type
    ):
        form = _form(self._uploaded(client))
        field = {"xs:integer": "Whole", "xs:long": "Serial", "xs:string": "Note"}[
            value_type
        ]
        form["elements"][field] = {"value": 10**4300 - 1}

        response = client.post("/api/editor/validate/wide", json=form)

        assert response.status_code == 200, response.text[:200]
        assert response.json()["valid"] is (value_type != "xs:long")
