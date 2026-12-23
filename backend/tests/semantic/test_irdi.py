# SPDX-License-Identifier: MPL-2.0
import pytest

from app.services.semantic.normalize import normalize_identifier as n

BASE = "https://cdd.iec.ch/cdd/iec61360/iec61360.nsf/"
SUF = "61360_7#CAA000#001"
STD_S, PRJ_S = "0112/2///" + SUF, "0112//2///" + SUF
STD_A, PRJ_A = "0112/2///61987#ABA123#001", "0112//2///61987#ABA123#001"


@pytest.mark.parametrize("cid", [STD_S, PRJ_S, STD_A, PRJ_A])
def test_exact_form_kept_iri_and_bare(cid):
    iri = BASE + cid
    assert n(iri) == (cid, iri)
    assert n(cid) == (cid, None)


def test_slash_count_alone_distinguishes():
    assert n(BASE + STD_S)[0] != n(BASE + PRJ_S)[0]
    assert n(BASE + STD_A)[0] != n(BASE + PRJ_A)[0]


@pytest.mark.parametrize("cid", [STD_S, PRJ_S, STD_A, PRJ_A])
def test_wrong_version_stays_distinct(cid):
    bad = cid[:-3] + "002"
    got = n(BASE + bad)[0]
    assert got == bad and got != cid


@pytest.mark.parametrize(
    "bad",
    [
        STD_S + "1",
        PRJ_S + "1",
        STD_S[:-1],
        PRJ_S[:-1],
        STD_S + "A",
        "0112///2///" + SUF,
        STD_S[:-4],
        "0173-1#02-AAO677#0041",
    ],
)
def test_malformed_never_truncated(bad):
    iri = "https://x.example/" + bad
    cid, out_iri = n(iri)
    assert out_iri == iri
    # Either kept whole (raw IRI) or exact; never a shortened prefix/tail.
    assert cid in (bad, iri)
    tail = bad.rsplit("#", 1)[-1]
    assert cid.endswith(tail)


def test_legacy_and_eclass_unchanged():
    legacy = "https://x.example/0112/2///61360_4#AAA001"
    assert n(legacy) == ("0112/2///61360_4#AAA001", legacy)
    e = "https://x.example/0173-1#02-AAO677#004"
    assert n(e) == ("0173-1#02-AAO677#004", e)
