# SPDX-License-Identifier: MPL-2.0
"""Distinguish unfilled browser controls from missing or extra translations."""

import pytest
from scripts.classic_readback import field_delta


def differences(given, received):
    field = {"modelType": "MultiLanguageProperty", "idShort": "Reason"}
    target = "urn:example:notification"
    return field_delta(
        {"elements": [field]},
        {"metadata": {"submodelId": target}, "elements": {"Reason": {"value": given}}},
        {
            "submodels": [
                {
                    "id": target,
                    "submodelElements": [
                        {
                            **field,
                            "value": [
                                {"language": language, "text": text}
                                for language, text in received
                            ],
                        }
                    ],
                }
            ]
        },
    )["differences"]


@pytest.mark.parametrize("blank", ["", " ", "\t\n", None])
def test_placeholder_languages_are_absent_in_the_package(blank):
    assert not differences({"en": "Change", "fr": blank}, [("en", "Change")])
    assert not differences({"fr": blank}, [])


@pytest.mark.parametrize(
    "received",
    [
        [],
        [("de", "Change")],
        [("en", "Change")],
        [("en", " Change "), ("de", "")],
        [("en", " Change "), ("de", "New")],
        [("en", " Change "), ("en", " Change ")],
        [("en", "Other"), ("en", " Change ")],
        [("EN", " Change "), ("en", " Change ")],
    ],
)
def test_complete_translation_content_is_still_checked(received):
    assert differences({"en": " Change "}, received)


def test_rows_can_be_reordered_without_trimming_text():
    assert not differences(
        {"en": " Change ", "de": "Änderung", "fr": ""},
        [("de", "Änderung"), ("en", " Change ")],
    )
