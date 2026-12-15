"""An integer datatype still applies when the template omits explicit limits."""

import pytest

from app.services.studio import delivery, published

from .studio_checks import _errors
from .test_studio_published import _item, product


@pytest.mark.parametrize(
    ("code", "name", "key", "good", "bad"),
    [
        (
            "02017@1.2.2",
            "iolv_byteOffset",
            "value",
            ["0", "-0", "+001", "900719925474099300001"],
            ["-1", "1.5", "3e2"],
        ),
        (
            "02011@1.0.3",
            "AspectNumber",
            "value",
            ["0", "+00065535"],
            ["-3", "1.5", "65536"],
        ),
        ("02076@1.0.3", "modulationNumber", "min", ["0", "1"], ["-1", "1.5"]),
        ("02076@1.0.3", "modulationNumber", "max", ["2", "3"], ["-1", "2.0"]),
    ],
)
def test_unbounded_integer_fields(code, name, key, good, bad):
    payload = product(code)
    env = payload["environment"]
    row = _item(env, name)
    for value in good:
        row[key] = value
        assert not _errors(env)
    for value in bad:
        row[key] = value
        assert any(name in msg and "whole number" in msg for msg in _errors(env))
        report, data = delivery.review(payload, set())
        assert not report["ready"] and data is None
        assert row[key] == value


@pytest.mark.parametrize(
    ("kind", "accepted", "rejected"),
    [
        ("integer", "99999999999999999999999999", "-1.0"),
        ("positiveInteger", "+0001", "0"),
        ("nonNegativeInteger", "-0", "-00"),
        ("long", "-9223372036854775808", "-9223372036854775809"),
        ("long", "9223372036854775807", "9223372036854775808"),
        ("unsignedLong", "18446744073709551615", "18446744073709551616"),
        ("int", "-2147483648", "2147483648"),
        ("unsignedInt", "4294967295", "4294967296"),
        ("short", "32767", "-32769"),
        ("unsignedShort", "+00065535", "65536"),
    ],
)
def test_guided_integer_limits_do_not_round_or_change_the_input(
    kind, accepted, rejected
):
    row = {"modelType": "Property", "valueType": f"xs:{kind}"}
    assert published._invalid_integer(row) is None
    for value in (rejected, "0.5", "2e3", "1_2", "+", " 1", "12\n", "٢", ""):
        row["value"] = value
        assert published._invalid_integer(row) == "value"
    row["value"] = accepted
    assert published._invalid_integer(row) is None
    assert row["value"] == accepted


def test_fixed_width_conversion_errors_become_field_issues(monkeypatch):
    def failed_conversion(value):
        raise ValueError("integer string exceeds the runtime limit")

    monkeypatch.setitem(
        published._INTEGER_CHECKS, "xs:unsignedShort", failed_conversion
    )
    row = {"modelType": "Range", "valueType": "xs:unsignedShort", "max": "0001"}
    assert published._invalid_integer(row) == "max"
