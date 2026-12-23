# SPDX-License-Identifier: MPL-2.0
"""The library's text patterns need little memory and accept the same texts."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.services.studio.aas_verification import v30, v31, without_groups

APP = Path(__file__).resolve().parents[1] / "app"

PEAK = """
import resource, sys
from app.services.semantic.validate import validate
from app.services.studio.models import verify_model

def peak():
    size = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return size / (1 << 20 if sys.platform == "darwin" else 1 << 10)

def use(text):
    entry = {"modelType": "Property", "idShort": "p", "valueType": "xs:anyURI"}
    bounds = {"modelType": "Range", "idShort": "r", "valueType": "xs:anyURI"}
    submodel = {
        "id": "urn:s",
        "modelType": "Submodel",
        "submodelElements": [entry | {"value": text}, bounds | {"min": text}],
    }
    {check}

use("a")
before = peak()
use("a" * 200_000)
print(peak() - before)
"""


@pytest.mark.parametrize(
    "check",
    [
        'validate({"submodels": [submodel]})',
        'verify_model({"submodels": [submodel]}, "3.0")',
        'verify_model({"submodels": [submodel]}, "3.1")',
    ],
)
def test_a_long_address_needs_little_memory(check):
    done = subprocess.run(
        [sys.executable, "-c", PEAK.replace("{check}", check)],
        cwd=APP.parent,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    # It took more than 1,000 MB before.
    assert float(done.stdout) < 200


@pytest.mark.parametrize("library", [v30, v31])
def test_only_the_date_pattern_captures(library):
    patterns = {n: p for n, p in vars(library).items() if isinstance(p, re.Pattern)}
    assert len(patterns) > 30
    captures = [name for name, p in patterns.items() if p.groups]
    assert captures == ["_DATE_PREFIX_RE"]
    assert library.is_xs_date("2024-02-29")
    assert not library.is_xs_date("2023-02-29")


def test_both_copies_are_equal():
    copies = [APP / "services/studio", APP / "utils"]
    one, two = ((folder / "aas_verification.py").read_bytes() for folder in copies)
    assert one == two


def test_only_groups_change():
    before = re.compile(r"^(a|x[(\](]+|y\(|(?:b)|z[^](]\\(c))*$", re.IGNORECASE)
    after = without_groups(before)
    assert after.pattern == r"^(?:a|x[(\](]+|y\(|(?:b)|z[^](]\\(?:c))*$"
    assert after.flags == before.flags


TEXTS = [
    "",
    "https://user@example.com:8080/a/b;c=(d)?q=1/?#f",
    "urn:example:pump:402",
    "0173-1#02-AAO677#004",
    "http://[2001:db8::1]/x",
    "http://[2001:db8:::1]/",
    "http://[v7.a:b]/",
    "http://1.2.3.4abc/",
    "http://exämple.de/ü",
    "../relative/path",
    "file:///a/b%20c",
    "//host",
    "%4",
    "a b",
    "a#b#c",
    "a?b(c",
    "text/plain",
    'text/plain; charset="utf-8"',
    "text/plain;",
    "de-CH-1996",
    "en-",
    "x-a-b",
    "AAAA AA==",
    "AAAA A",
    "0aFF",
    "P1Y2M3DT4H5M6.7S",
    "2024-02-29T00:00:00Z",
]


@pytest.mark.parametrize("library", [v30, v31])
def test_every_pattern_judges_as_the_original(library):
    compared, accepted = 0, 0
    for name, build in vars(library).items():
        now = getattr(library, "_REGEX" + name.removeprefix("_construct").upper(), None)
        if not name.startswith("_construct_") or now is None:
            continue
        original = build()
        for text in TEXTS:
            fits = original.match(text) is not None
            assert (now.match(text) is not None) is fits, (name, text)
            accepted += fits
        compared += 1
    assert compared > 20 and accepted > 40


def test_nothing_else_checks_through_the_library():
    direct = re.compile(r"aas_core3(_1)?(\.verification| import .*verification)")
    found = {path.name for path in APP.rglob("*.py") if direct.search(path.read_text())}
    # guide_integers takes only integer patterns, which repeat no group.
    assert found == {"aas_verification.py", "guide_integers.py"}
