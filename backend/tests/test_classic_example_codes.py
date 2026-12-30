# SPDX-License-Identifier: MPL-2.0
"""Keep source codes and country examples in laboratory samples only."""

from copy import deepcopy

import pytest

from scripts.audit_template_coverage import sample_property_value
from scripts.classic_profiles import build_profile


def _country(**changes):
    return {
        "idShort": "Origin",
        "modelType": "Property",
        "valueType": "xs:string",
        "formatHint": {"id": "iso3166-1-alpha2"},
        "exampleValues": ["ZZ", "de", "DE"],
        **changes,
    }


def _listed(**changes):
    return _country(
        **{
            "idShort": "Language",
            "value": "en",
            "exampleValues": ["en"],
            "valueId": "urn:test:english",
            "formatHint": None,
            **changes,
        }
    )


@pytest.mark.parametrize("profile", ["required", "full"])
def test_use_declared_codes_in_synthetic_profiles_without_touching_source(profile):
    shape = {"elements": [_listed(), _country()]}
    before = deepcopy(shape)
    data, _ = build_profile(shape, "demo@1.2", profile)
    assert data["elements"]["Origin"]["value"] == "DE"
    assert data["elements"]["Language"]["value"] == "en"
    assert before == shape


@pytest.mark.parametrize(
    "item",
    [
        _country(exampleValues=["ZZ", "de", " DE", "Germany", None, True, 1]),
        _country(valueId="urn:test:it", value="IT"),
        _country(pattern=r"^other$"),
        _country(formatHint=None),
        _listed(valueId=None),
        _listed(exampleValues=["fr"]),
        _listed(value="free text", exampleValues=["free text"]),
        _listed(allowedValues=[{"value": "fr"}], allowedValuesStrict=False),
        _listed(formatHint={"id": "other"}),
    ],
)
def test_do_not_guess_a_code(item):
    assert sample_property_value(item) == "Example"


def test_restrictions_take_precedence_over_a_hint():
    item = _country(allowedValues=[{"value": "IT"}], allowedValuesStrict=True)
    assert sample_property_value(item) == "IT"
    assert sample_property_value(_country(pattern=r"^ZZ$")) == "ZZ"
