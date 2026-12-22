# SPDX-License-Identifier: MPL-2.0
"""Pinned releases and reviewed mappings; every dictionary entry here is fictional."""

import copy
import hashlib
import json
import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.dependencies import OIDCValidator, get_oidc_validator
from app.main import app
from app.services.exchange.store import Conflict
from app.services.semantic import mappings, release_check
from app.services.semantic.release_facts import Pinned
from app.services.semantic.release_meta import Expired
from app.services.semantic.releases import ReleaseStore
from tests.semantic.test_private_auth import AUD, HIST, ISS, JWK, READ, H, tok
from app.services.studio.product_checks import read_product
from tests.semantic.test_validate import FIX, cd, codes, el, env, prop, ref

LENGTH = "0173-1#02-ZZZ901#001"
OLD = "0173-1#02-ZZZ902#001"
NEW = "0173-1#02-ZZZ902#002"
COLOUR = "0173-1#02-ZZZ903#001"
MM, INCH = "0173-1#05-ZZZ904#001", "0173-1#05-ZZZ905#001"
RED, BLUE = "0173-1#07-ZZZ906#001", "0173-1#07-ZZZ907#001"
GREEN = "0173-1#07-ZZZ908#001"
NINE = "0173-1#02-ZZZ909#001"
TEXT = "0173-1#02-ZZZ910#001"
IEC = "0112/2///61360_4#ZZZ901#001"
OWN = "urn:example:fictional:own-length"
CANARY = "CANARY-licensed-text"
PROPOSE = "semantic:private:mapping:propose"
REVIEW = "semantic:private:mapping:review"
BASE = "/api/semantic/private"


def entry(identifier, kind="property", **more):
    text = f"{CANARY} {identifier}"
    return {
        "canonicalId": identifier,
        "kind": kind,
        "preferredName": text,
        "definition": text,
        "synonyms": [text],
        **more,
    }


ECLASS = [
    entry(LENGTH, datatypeHint="Real (measure)", unitId=MM, unitHint=CANARY),
    entry(OLD, datatypeHint="String", deprecated=True, replacementId=NEW),
    entry(NEW, datatypeHint="Axis 1D"),
    entry(
        COLOUR,
        datatypeHint="String",
        allowedValues=[
            {"value": f"{CANARY} red", "id": RED},
            {"value": f"{CANARY} blue", "id": BLUE},
        ],
    ),
    entry(INCH, "unit"),
    entry(GREEN, "value"),
]


def publish(root, tmp, org, provider="eclass", entries=ECLASS, version="1", **more):
    source = tmp / f"{org}-{provider}-{version}.json"
    source.write_text(json.dumps(entries))
    store = ReleaseStore(root)
    meta = store.publish(
        org,
        provider,
        source,
        version=version,
        licence_id="LIC-1",
        rights="internal-use",
        expires_at=more.get("expires", datetime(2099, 1, 1, tzinfo=timezone.utc)),
        expected_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    )
    store.activate(org, provider, meta.release_id)
    return meta


@pytest.fixture
def roots(tmp_path):
    for name in ("releases", "mappings"):
        (tmp_path / name).mkdir(mode=0o700)
    real = tmp_path.resolve()
    return real / "releases", real / "mappings", real


@pytest.fixture
def store(roots):
    return mappings.MappingStore(roots[1])


def pin(meta):
    return {"provider": meta.provider, "releaseId": meta.release_id}


def body(meta, **over):
    return {
        "from": OWN,
        "to": LENGTH,
        "relation": "exact",
        "fromRelease": None,
        "toRelease": pin(meta),
        "justification": "Compared both definitions.",
        **over,
    }


def approved(store, org, given):
    made = mappings.propose(store, org, given, by="ann", at=1)["mappingId"]
    for who in ("bob", "cem"):
        out = mappings.decide(store, org, made, "approved", "Checked.", by=who, at=2)
    assert out["state"] == "approved"
    return made


def run(roots, environment, store=None, org="org-a", wanted=None):
    before = copy.deepcopy(environment)
    known = mappings.listing(store, org) if store else []
    with release_check.pinned(ReleaseStore(roots[0]), org, wanted) as (found, bad):
        report = release_check.check(environment, found, known, bad)
    assert environment == before
    assert CANARY not in json.dumps(report)
    return report


def one(roots, element, cds=(), store=None):
    report = run(roots, env([element], cds), store)
    return codes(report["findings"]), codes(report["unknowns"]), report


# --- facts from a release -------------------------------------------------------


def test_a_release_decides_type_unit_and_deprecation(roots):
    meta = publish(roots[0], roots[2], "org-a")
    good = one(roots, prop("p", "xs:double", sid=LENGTH))
    assert good[:2] == ([], [])
    assert good[2]["verified"] is True
    assert good[2]["releases"][0]["releaseId"] == meta.release_id
    assert good[2]["releases"][0]["indexSha256"] == meta.index_sha256

    wrong = one(roots, prop("p", "xs:string", sid=LENGTH))
    assert wrong[0] == ["SEM-TYPE-INCOMPATIBLE"]
    finding = wrong[2]["findings"][0]
    assert finding["expected"] == "REAL_MEASURE"
    assert finding["releaseId"] == meta.release_id
    assert finding["semanticId"] == ref(LENGTH)

    old = one(roots, prop("p", sid=OLD))
    assert old[0] == ["SEM-DEPRECATED"]
    assert old[2]["findings"][0]["replaced"] is True
    assert NEW not in json.dumps(old[2])


def test_an_unknown_type_word_leaves_the_embedded_type_in_charge(roots):
    publish(roots[0], roots[2], "org-a")
    found = one(roots, prop("p", "xs:string", sid=NEW))
    assert found[:2] == ([], ["UNK-NO-DATA-TYPE"])
    assert found[2]["verified"] is False and found[2]["stats"]["released"] == 1
    found = one(roots, prop("p", "xs:string", sid=NEW), [cd(NEW, dataType="BOOLEAN")])
    assert found[0] == ["SEM-TYPE-INCOMPATIBLE"]


def test_an_embedded_definition_that_contradicts_the_release_is_reported(roots):
    publish(roots[0], roots[2], "org-a")
    concept = cd(LENGTH, dataType="STRING", unitId=ref(INCH))
    found = one(roots, prop("p", "xs:double", sid=LENGTH), [concept])
    assert found[0] == ["SEM-DATA-TYPE-MISMATCH", "SEM-UNIT-MISMATCH"]
    assert MM not in json.dumps(found[2])


@pytest.mark.parametrize(
    "more,expected",
    [
        ({"value": f"{CANARY} red"}, ([], [])),
        ({"value": "red", "valueId": ref(GREEN)}, (["SEM-VALUE-NOT-ALLOWED"], [])),
        # Another spelling of a listed identifier is unknown, not wrong.
        (
            {"value": "red", "valueId": ref(RED.replace("#", "/"))},
            ([], ["UNK-NO-VALUE-RULE"]),
        ),
        # The dictionary lists a code; the author may have written its text.
        ({"value": "red", "valueId": ref(RED)}, ([], ["UNK-NO-VALUE-RULE"])),
        ({"value": "red"}, ([], ["UNK-NO-VALUE-RULE"])),
    ],
)
def test_only_an_identifier_can_refute_a_dictionary_value(roots, more, expected):
    publish(roots[0], roots[2], "org-a")
    environment = env([prop("p", sid=COLOUR, **more)])
    with release_check.pinned(ReleaseStore(roots[0]), "org-a") as (found, bad):
        report = release_check.check(environment, found, [], bad)
    assert (codes(report["findings"]), codes(report["unknowns"])) == expected


def test_another_spelling_of_a_unit_is_unknown(roots):
    publish(roots[0], roots[2], "org-a")
    iri = "https://api.example/iri/0173-1-05-ZZZ904-001"
    concept = cd(LENGTH, dataType="REAL_MEASURE", unitId=ref(iri))
    found = one(roots, prop("p", "xs:double", sid=LENGTH), [concept])
    assert found[:2] == ([], ["UNK-UNIT-NOT-IN-RELEASE"])
    assert found[2]["verified"] is False


def test_text_with_and_without_languages_is_no_contradiction(roots):
    publish(roots[0], roots[2], "org-a", entries=[entry(LENGTH, datatypeHint="String")])
    concept = cd(LENGTH, dataType="STRING_TRANSLATABLE")
    assert one(roots, prop("p", sid=LENGTH), [concept])[:2] == ([], [])


def test_what_only_the_project_states_does_not_verify(roots):
    publish(roots[0], roots[2], "org-a")
    # The release leaves the list of OLD and the type of NEW open.
    pairs = {"valueReferencePairs": [{"value": "a", "valueId": ref("urn:a")}]}
    listed = cd(OLD, dataType="STRING", valueList=pairs)
    typed = cd(NEW, dataType="STRING")
    for element, concept, unknown in (
        (prop("p", sid=OLD, value="a"), listed, "UNK-LIST-NOT-IN-RELEASE"),
        (prop("p", sid=NEW), typed, "UNK-NO-DATA-TYPE"),
    ):
        found = one(roots, element, [concept])
        assert found[1] == [unknown] and found[2]["verified"] is False


def test_a_finding_from_the_project_does_not_name_the_release(roots):
    publish(roots[0], roots[2], "org-a")
    found = one(
        roots, prop("p", "xs:string", sid=NEW), [cd(NEW, dataType="INTEGER_COUNT")]
    )
    (finding,) = found[2]["findings"]
    assert finding["code"] == "SEM-TYPE-INCOMPATIBLE"
    assert finding.get("releaseId") is None


def test_a_value_identifier_that_nothing_confirms_is_open(roots):
    publish(roots[0], roots[2], "org-a")
    element = prop("p", "xs:double", sid=LENGTH, valueId=ref("urn:any"))
    found = one(roots, element)
    assert found[:2] == ([], ["UNK-NO-VALUE-ID"]) and not found[2]["verified"]


def test_a_value_list_the_project_states_is_still_decided_by_its_text(roots):
    publish(roots[0], roots[2], "org-a")
    pairs = {"valueReferencePairs": [{"value": "a", "valueId": ref("urn:a")}]}
    concept = cd(OLD, dataType="STRING", valueList=pairs)
    found = one(roots, prop("p", sid=OLD, value="b"), [concept])
    assert found[0] == ["SEM-DEPRECATED", "SEM-VALUE-NOT-ALLOWED"]


def test_a_listed_value_without_identifier_leaves_the_others_open(roots):
    listed = [{"value": "r", "id": RED}, {"value": "b"}]
    partly = entry(COLOUR, datatypeHint="String", allowedValues=listed)
    publish(roots[0], roots[2], "org-a", entries=[partly])
    element = prop("p", sid=COLOUR, value="blue", valueId=ref(BLUE))
    assert one(roots, element)[:2] == ([], ["UNK-NO-VALUE-RULE"])


def test_a_model_that_cites_nothing_is_not_verified(roots):
    publish(roots[0], roots[2], "org-a")
    assert run(roots, env([prop(sid=None)]))["verified"] is False


def test_unreadable_details_decide_nothing(roots):
    meta = publish(roots[0], roots[2], "org-a")
    path = roots[2] / "damaged.sqlite"
    path.write_bytes(
        ReleaseStore(roots[0]).load("org-a", "eclass", meta.release_id)[1].read_bytes()
    )
    raw = sqlite3.connect(path)
    raw.execute("UPDATE semantic_details SET details_json = '{\"deprecated\": 1}'")
    raw.commit()
    raw.close()
    release = Pinned(meta, path)
    report = release_check.check(env([prop(sid=OLD)]), [release], [])
    release.close()
    assert codes(report["findings"]) == []
    assert codes(report["unknowns"]) == ["UNK-CONCEPT-AMBIGUOUS"]


def test_a_release_that_expires_during_the_check_gives_no_report(roots):
    publish(roots[0], roots[2], "org-a")
    past = datetime(2000, 1, 1, tzinfo=timezone.utc)
    with release_check.pinned(ReleaseStore(roots[0]), "org-a") as (found, _):
        found[0].meta = found[0].meta.model_copy(update={"expires_at": past})
        with pytest.raises(Expired):
            release_check.check(env([]), found, [])


@pytest.mark.parametrize(
    "cited",
    [LENGTH + " ", LENGTH.lower(), f"https://x.invalid/{LENGTH}", "Fictional name"],
)
def test_release_identifiers_match_exactly(roots, cited):
    named = {**ECLASS[0], "canonicalIri": "u:x", "preferredName": "Fictional name"}
    publish(roots[0], roots[2], "org-a", entries=[named])
    assert one(roots, prop(sid=cited))[:2] == ([], ["UNK-CONCEPT-NOT-FOUND"])
    assert one(roots, prop(sid="u:x"))[:2] == ([], ["UNK-CONCEPT-NOT-FOUND"])


def test_what_only_the_project_defines_is_not_verified(roots):
    publish(roots[0], roots[2], "org-a")
    found = one(roots, prop(sid=OWN), [cd(OWN, dataType="STRING")])
    assert found[:2] == ([], ["UNK-NOT-IN-RELEASE"])
    assert found[2]["verified"] is False
    assert found[2]["stats"]["resolved"] == 1 and found[2]["stats"]["released"] == 0


def test_without_a_usable_release_nothing_is_verified(roots):
    soon = datetime.now(timezone.utc) + timedelta(seconds=1)
    publish(roots[0], roots[2], "org-a", expires=soon)
    time.sleep(1.1)
    report = run(roots, env([prop("p", "xs:double", sid=LENGTH)]))
    assert report["unavailable"] == ["eclass"]
    assert report["releases"] == [] and report["verified"] is False
    assert codes(report["unknowns"]) == ["UNK-CONCEPT-NOT-FOUND"]
    assert run(roots, env([]), org="org-b")["unavailable"] == []


# --- mappings -------------------------------------------------------------------


def test_only_an_approved_exact_mapping_for_these_releases_lends_facts(roots, store):
    first = publish(roots[0], roots[2], "org-a")
    element = prop("p", "xs:string", sid=OWN)
    made = mappings.propose(store, "org-a", body(first), by="ann", at=1)["mappingId"]

    def seen(reason):
        found = one(roots, element, store=store)
        assert found[:2] == ([], ["UNK-CONCEPT-NOT-FOUND"])
        assert found[2]["mappings"]["used"] == []
        assert found[2]["mappings"]["unused"] == (
            [{"mappingId": made, "reason": reason}] if reason else []
        )

    seen("unreviewed")
    mappings.decide(store, "org-a", made, "approved", "ok", by="bob", at=2)
    seen("unreviewed")
    mappings.decide(store, "org-a", made, "approved", "ok", by="cem", at=3)
    found = one(roots, element, store=store)
    assert found[0] == ["SEM-TYPE-INCOMPATIBLE"]
    finding = found[2]["findings"][0]
    assert finding["mappingId"] == made and finding["semanticId"] == ref(OWN)
    assert found[2]["mappings"] == {"used": [made], "unused": [], "stated": []}

    publish(roots[0], roots[2], "org-a", version="2")
    seen("other release")
    ReleaseStore(roots[0]).rollback("org-a", "eclass")
    assert one(roots, element, store=store)[0] == ["SEM-TYPE-INCOMPATIBLE"]
    mappings.decide(store, "org-a", made, "revoked", "wrong", by="bob", at=4)
    seen(None)


@pytest.mark.parametrize("relation", ["broader", "narrower"])
def test_a_related_concept_is_not_the_same_concept(roots, store, relation):
    meta = publish(roots[0], roots[2], "org-a")
    made = approved(store, "org-a", body(meta, relation=relation))
    found = one(roots, prop(sid=OWN), store=store)
    assert found[:2] == ([], ["UNK-CONCEPT-NOT-FOUND"])
    assert found[2]["mappings"]["unused"] == [
        {"mappingId": made, "reason": "not exact"}
    ]


def test_contradicting_mappings_lend_nothing_and_a_mapping_has_a_direction(
    roots, store
):
    meta = publish(roots[0], roots[2], "org-a")
    both = {approved(store, "org-a", body(meta, to=t)) for t in (LENGTH, COLOUR)}
    found = one(roots, prop(sid=OWN), store=store)
    assert found[:2] == ([], ["UNK-CONCEPT-NOT-FOUND"])
    assert {m["mappingId"] for m in found[2]["mappings"]["unused"]} == both
    backwards = body(meta, **{"from": IEC, "to": OLD})
    approved(store, "org-a", backwards)
    assert one(roots, prop(sid=OLD), store=store)[2]["mappings"]["used"] == []


def test_a_release_answers_before_a_mapping_and_both_ends_are_pinned(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    ends = {"from": LENGTH, "to": COLOUR, "fromRelease": pin(meta)}
    approved(store, "org-a", body(meta, **ends))
    found = one(roots, prop("p", "xs:double", sid=LENGTH), store=store)
    assert found[:2] == ([], []) and found[2]["mappings"]["used"] == []
    gone = {"provider": "iec_cdd", "releaseId": "0" * 64}
    made = approved(store, "org-a", body(meta, **{"from": IEC, "fromRelease": gone}))
    found = one(roots, prop(sid=IEC), store=store)
    assert found[2]["mappings"]["unused"] == [
        {"mappingId": made, "reason": "other release"}
    ]


def test_looking_up_a_value_uses_no_mapping(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    approved(store, "org-a", body(meta, **{"from": "urn:example:red"}))
    element = prop("p", sid=COLOUR, value="red", valueId=ref("urn:example:red"))
    report = one(roots, element, store=store)[2]
    assert codes(report["unknowns"]) == ["UNK-NO-VALUE-RULE"]
    assert report["mappings"]["used"] == []


def test_a_mapping_that_is_never_needed_says_so(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    ends = {"from": LENGTH, "to": COLOUR, "fromRelease": pin(meta)}
    made = approved(store, "org-a", body(meta, **ends))
    report = one(roots, prop("p", "xs:double", sid=LENGTH), store=store)[2]
    assert report["mappings"]["unused"] == [
        {"mappingId": made, "reason": "answered directly"}
    ]


def test_a_mapped_concept_never_contradicts_the_embedded_one(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    approved(store, "org-a", body(meta))
    own = cd(OWN, dataType="REAL_MEASURE", unitId=ref(INCH))
    found = one(roots, prop("p", "xs:double", sid=OWN), [own], store)
    # The other unit is no contradiction, but it is not confirmed either.
    assert found[:2] == ([], ["UNK-UNIT-NOT-IN-RELEASE"])
    assert found[2]["verified"] is False
    # Whether a number fits the project's own type is open with or without a mapping.
    own = cd(OWN, dataType="STRING", unitId=ref(MM))
    found = one(roots, prop("p", "xs:double", sid=OWN), [own], store)
    assert found[:2] == ([], ["UNK-NO-TYPE-RULE"])
    own = cd(OWN, dataType="REAL_MEASURE", unitId=ref(MM))
    found = one(roots, prop("p", "xs:double", sid=OWN), [own], store)
    assert found[:2] == ([], []) and found[2]["verified"] is True


@pytest.mark.parametrize("own", ["IRDI", "IRI", "FILE", "BLOB", "HTML", "NOPE"])
def test_a_mapping_does_not_hide_an_own_type_without_a_rule(roots, store, own):
    meta = publish(roots[0], roots[2], "org-a")
    approved(store, "org-a", body(meta))
    found = one(roots, prop("p", "xs:double", sid=OWN), [cd(OWN, dataType=own)], store)
    assert "UNK-NO-TYPE-RULE" in found[1] and found[2]["verified"] is False


@pytest.mark.parametrize(
    "concept, code", [(LENGTH, "UNK-NO-TYPE-RULE"), (COLOUR, "UNK-NO-VALUE-RULE")]
)
@pytest.mark.parametrize(
    "kind", ["SubmodelElementList", "SubmodelElementCollection", "File"]
)
def test_a_concept_for_one_value_is_open_on_a_container(roots, concept, code, kind):
    publish(roots[0], roots[2], "org-a")
    found = one(roots, el(kind, "e", sid=concept))
    assert found[0] == [] and code in found[1]
    assert found[2]["verified"] is False


def test_a_list_and_its_entries_are_matched_by_the_identifier(roots):
    publish(roots[0], roots[2], "org-a")
    model = {"type": "ModelReference", "keys": [{"type": "ConceptDescription"}]}
    model["keys"][0]["value"] = LENGTH
    both = {
        "typeValueListElement": "Property",
        "valueTypeListElement": "xs:double",
        "semanticIdListElement": model,
    }
    found = one(roots, el("SubmodelElementList", "l", sid=LENGTH, **both))
    assert found[:2] == ([], [])
    # Only a list may name a concept for its entries.
    stray = el("File", "f", sid=COLOUR, semanticIdListElement=ref(COLOUR))
    assert "UNK-NO-VALUE-RULE" in one(roots, stray)[1]


def test_a_concept_for_the_entries_is_no_open_point_of_the_list(roots):
    publish(roots[0], roots[2], "org-a")
    entry_ = {"modelType": "Property", "valueType": "xs:double", "value": "1"}
    listed = el("SubmodelElementList", "l", sid=None, typeValueListElement="Property")
    listed |= {"valueTypeListElement": "xs:double", "value": [entry_]}
    found = one(roots, listed | {"semanticIdListElement": ref(LENGTH)})
    assert found[:2] == ([], []) and found[2]["verified"] is True


def test_a_mapping_nothing_in_the_model_cites_is_not_used(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    made = approved(store, "org-a", body(meta))
    own = cd(OWN, dataType="REAL_MEASURE")
    report = one(roots, prop("p", "xs:double", sid=LENGTH), [own], store)[2]
    assert report["mappings"]["used"] == []
    assert report["mappings"]["unused"] == [{"mappingId": made, "reason": "not cited"}]
    assert "mapped" not in report


@pytest.mark.parametrize(
    "element,concept,unknown",
    [
        # The release has no unit, or the model names one only as text.
        (
            prop("p", "xs:double", sid=NINE),
            cd(NINE, dataType="REAL_MEASURE", unitId=ref(INCH)),
            "UNK-UNIT-NOT-IN-RELEASE",
        ),
        (
            prop("p", "xs:double", sid=LENGTH),
            cd(LENGTH, dataType="REAL_MEASURE", unit="inch"),
            "UNK-UNIT-NOT-IN-RELEASE",
        ),
        # A type without a rule on one side.
        (
            prop("p", "xs:double", sid=NINE),
            cd(NINE, dataType="RATIONAL_MEASURE"),
            "UNK-NO-TYPE-RULE",
        ),
        # A value identifier that nothing defines.
        (
            el("MultiLanguageProperty", "m", sid=TEXT, valueId=ref("urn:nowhere")),
            None,
            "UNK-NO-VALUE-ID",
        ),
        (
            {k: v for k, v in prop("p", sid=NINE).items() if k != "semanticId"}
            | {"valueId": ref("urn:nowhere")},
            None,
            "UNK-NO-VALUE-ID",
        ),
    ],
)
def test_what_nothing_confirms_is_never_verified(roots, element, concept, unknown):
    more = [
        entry(NINE, datatypeHint="Real (measure)"),
        entry(TEXT, datatypeHint="String"),
    ]
    publish(roots[0], roots[2], "org-a", entries=[*ECLASS, *more])
    sound = prop("sound", "xs:double", sid=NINE)
    assert run(roots, env([sound]))["verified"] is True
    report = run(roots, env([sound, element], [concept] if concept else []))
    assert codes(report["unknowns"]) == [unknown]
    assert not report["findings"] and report["verified"] is False


def test_the_entries_of_a_list_are_checked_against_the_release(roots):
    publish(roots[0], roots[2], "org-a")
    child = {"modelType": "Property", "valueType": "xs:boolean", "value": "true"}
    element = el(
        "SubmodelElementList",
        "l",
        typeValueListElement="Property",
        valueTypeListElement="xs:boolean",
        semanticIdListElement=ref(LENGTH),
        value=[child],
    )
    found, _, report = one(roots, element)
    assert found == ["SEM-TYPE-INCOMPATIBLE"]
    assert report["findings"][0]["path"] == "l[0]"


@pytest.mark.parametrize("target", [LENGTH, NEW, NINE])
def test_a_mapping_hides_no_contradiction_with_the_projects_own_concept(
    roots, store, target
):
    listed = entry(
        NINE, datatypeHint="String", allowedValues=[{"value": "9", "id": GREEN}]
    )
    meta = publish(roots[0], roots[2], "org-a", entries=[*ECLASS, listed])
    red = {"valueReferencePairs": [{"value": "1"}]}
    own = cd(OWN, dataType="INTEGER_COUNT", valueList=red)
    wrong = prop("p", "xs:double", sid=OWN, value="9")
    wanted = {"SEM-TYPE-INCOMPATIBLE", "SEM-VALUE-NOT-ALLOWED"}
    assert set(one(roots, wrong, [own])[0]) == wanted
    approved(store, "org-a", body(meta, to=target))
    found, _, report = one(roots, wrong, [own], store)
    assert set(found) == wanted and report["mappings"]["used"]
    assert not any("releaseId" in f for f in report["findings"])


def test_two_definitions_of_the_project_decide_nothing(roots):
    publish(roots[0], roots[2], "org-a")
    own = [cd(NEW, dataType=t) for t in ("INTEGER_COUNT", "STRING")]
    found, unknowns, _ = one(roots, prop("p", "xs:double", sid=NEW), own)
    assert found == ["SEM-CONCEPT-CONFLICT"] and unknowns == [
        "UNK-CONCEPT-AMBIGUOUS",
        "UNK-NO-DATA-TYPE",
    ]


def test_links_the_project_states_are_shown_and_never_used(roots, store):
    publish(roots[0], roots[2], "org-a")
    own = cd(OWN, dataType="STRING")
    part = ref(COLOUR)
    part["keys"].append({"type": "FragmentReference", "value": "part"})
    own["isCaseOf"] = [ref(LENGTH), ref("urn:example:elsewhere"), part]
    found = one(roots, prop("p", "xs:string", sid=OWN), [own], store)
    assert found[:2] == ([], ["UNK-NOT-IN-RELEASE"])
    assert found[2]["mappings"]["stated"] == [{"from": OWN, "to": [LENGTH]}]


# --- review rules -----------------------------------------------------------------


def refused(message, call, *args, **more):
    with pytest.raises(Conflict, match=f"^{message}$"):
        call(*args, **more)


def test_two_other_people_have_to_approve(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    made = mappings.propose(store, "org-a", body(meta), by="ann", at=1)["mappingId"]

    def decide(what, who, reason="ok", org="org-a"):
        return mappings.decide(store, org, made, what, reason, by=who, at=2)

    refused("own proposal", decide, "approved", "ann")
    refused("not open", decide, "revoked", "bob")
    assert decide("approved", "bob")["state"] == "proposed"
    refused("already approved", decide, "approved", "bob")
    refused(
        "already proposed", mappings.propose, store, "org-a", body(meta), by="x", at=3
    )
    refused("not found", decide, "approved", "cem", org="org-b")
    refused("invalid reason", decide, "approved", "cem", reason=" ")
    assert decide("approved", "cem")["state"] == "approved"
    refused("not open", decide, "approved", "dan")
    refused("not open", decide, "rejected", "dan")
    assert decide("revoked", "dan", "Definition differs.")["state"] == "revoked"
    refused("not open", decide, "approved", "eve")
    # A new proposal starts again without the old approvals.
    again = mappings.propose(store, "org-a", body(meta), by="bob", at=5)
    assert again["mappingId"] != made and again["approvals"] == []
    events = mappings.history(store, "org-a", made)
    assert [e["event"] for e in events] == [
        "proposed",
        "approved",
        "approved",
        "revoked",
    ]
    assert events[-1]["details"] == {"reason": "Definition differs."}
    assert mappings.listing(store, "org-b") == []
    refused("not found", mappings.history, store, "org-b", made)


@pytest.mark.parametrize(
    "over",
    [
        {"relation": "same"},
        {"to": OWN},
        {"from": " "},
        {"from": "urn:a\x00b"},
        {"to": "urn:a\n"},
        {"justification": ""},
        {"toRelease": None},
        {"toRelease": {"provider": "other", "releaseId": "0" * 64}},
        {"fromRelease": {"provider": "eclass"}},
        {"extra": 1},
    ],
)
def test_malformed_proposals_are_refused(roots, store, over):
    meta = publish(roots[0], roots[2], "org-a")
    with pytest.raises(Conflict):
        mappings.propose(store, "org-a", body(meta, **over), by="ann", at=1)
    assert mappings.listing(store, "org-a") == []


def test_a_person_has_one_spelling(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    for who in ("ann ", " ann"):
        refused(
            "invalid person", mappings.propose, store, "org-a", body(meta), by=who, at=1
        )
    made = mappings.propose(store, "org-a", body(meta), by="ann", at=1)["mappingId"]
    refused(
        "invalid person",
        mappings.decide,
        *(store, "org-a", made, "approved", "ok"),
        by="ann ",
        at=2,
    )


def test_open_proposals_are_limited_and_deciding_makes_room(roots, store, monkeypatch):
    monkeypatch.setattr(mappings, "MAX_OPEN", 2)
    meta = publish(roots[0], roots[2], "org-a")

    def propose(n, org="org-a"):
        given = body(meta, **{"from": f"urn:example:{n}"})
        return mappings.propose(store, org, given, by="ann", at=1)["mappingId"]

    first = propose(1)
    propose(2)
    refused("already proposed", propose, 2)
    refused("too many open proposals", propose, 3)
    propose(3, "org-b")
    mappings.decide(store, "org-a", first, "rejected", "no", by="bob", at=2)
    propose(1)  # a closed mapping does not block the same proposal


def test_racing_approvals_by_one_person_count_once(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    made = mappings.propose(store, "org-a", body(meta), by="ann", at=1)["mappingId"]
    outcomes, start = [], threading.Barrier(6)

    def go():
        own = mappings.MappingStore(roots[1])
        start.wait()
        try:
            mappings.decide(own, "org-a", made, "approved", "ok", by="bob", at=2)
            outcomes.append("ok")
        except Conflict as exc:
            outcomes.append(str(exc))

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes) == ["already approved"] * 5 + ["ok"]
    (item,) = mappings.listing(store, "org-a")
    assert item["state"] == "proposed" and len(item["approvals"]) == 1


def test_history_cannot_be_changed_unnoticed(roots, store):
    meta = publish(roots[0], roots[2], "org-a")
    approved(store, "org-a", body(meta))
    raw = sqlite3.connect(store.path)
    for statement in (
        "UPDATE mapping_events SET by = 'eve'",
        "DELETE FROM mapping_events",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(statement)
    trigger = raw.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'mapping_events_no_update'"
    ).fetchone()[0]
    raw.execute("DROP TRIGGER mapping_events_no_update")
    raw.execute("UPDATE mapping_events SET by = 'eve' WHERE seq = 2")
    raw.execute(trigger)
    raw.commit()
    raw.close()
    with pytest.raises(sqlite3.DatabaseError, match="damaged"):
        mappings.listing(store, "org-a")


# --- routes -------------------------------------------------------------------------


@pytest.fixture
def web(roots, monkeypatch):
    metas = {org: publish(roots[0], roots[2], org) for org in ("org-a", "org-b")}
    s = get_settings()
    for k, v in {
        "semantic_releases_enabled": True,
        "semantic_release_root": roots[0],
        "semantic_mapping_root": roots[1],
        "semantic_enabled": True,
        "oidc_enabled": True,
        "oidc_issuer_url": ISS,
        "oidc_audience": AUD,
    }.items():
        monkeypatch.setattr(s, k, v, raising=False)
    v = OIDCValidator(s)
    v._jwks_cache = {"keys": [JWK]}
    monkeypatch.setitem(app.dependency_overrides, get_oidc_validator, lambda: v)
    return TestClient(app), metas, monkeypatch


def who(sub, *permissions, org="org-a"):
    return H(tok(sub=sub, org=org, permissions=[READ, *permissions]))


def test_review_through_the_routes(web, caplog):
    c, metas, _ = web
    caplog.set_level(logging.DEBUG)
    model = {"environment": env([prop("p", "xs:string", sid=OWN)])}
    given = body(metas["org-a"])
    url = f"{BASE}/mappings"
    assert c.post(url, headers=who("ann"), json=given).status_code == 403
    assert c.post(url, headers=who("ann", REVIEW), json=given).status_code == 403
    made = c.post(url, headers=who("ann", PROPOSE), json=given)
    assert made.status_code == 200 and made.json()["proposedBy"] == "ann"
    decision = f"{url}/{made.json()['mappingId']}/decision"
    yes = {"decision": "approved", "reason": "Checked."}
    assert c.post(decision, headers=who("bob", PROPOSE), json=yes).status_code == 403
    assert c.post(decision, headers=who("ann", REVIEW), json=yes).status_code == 409
    assert (
        c.post(decision, headers=who("x", REVIEW, org="org-b"), json=yes).status_code
        == 404
    )
    for sub in ("bob", "cem"):
        assert c.post(decision, headers=who(sub, REVIEW), json=yes).status_code == 200

    out = c.post(f"{BASE}/validate", headers=who("dan"), json=model)
    assert out.status_code == 200 and "no-store" in out.headers["cache-control"]
    assert out.json()["mappings"]["used"] == [made.json()["mappingId"]]
    assert out.json()["internalUseOnly"] is True and out.json()["embeddable"] is False
    other = c.post(f"{BASE}/validate", headers=who("dan", org="org-b"), json=model)
    assert other.json()["mappings"] == {"used": [], "unused": [], "stated": []}
    assert c.get(url, headers=who("x", org="org-b")).json()["mappings"] == []
    history = f"{url}/{made.json()['mappingId']}/history"
    events = c.get(history, headers=who("dan")).json()["events"]
    assert len(events) == 3
    assert len(c.get(url, headers=who("dan")).json()["head"]) == 64
    assert c.get(history, headers=who("x", org="org-b")).status_code == 404
    for text in (out.text, other.text, caplog.text):
        assert CANARY not in text


@pytest.mark.parametrize("has", [(), (PROPOSE,), (REVIEW,), (PROPOSE, REVIEW)])
def test_the_list_says_who_asks_and_what_they_may_do(web, has):
    seen = web[0].get(f"{BASE}/mappings", headers=who("ann", *has)).json()
    assert seen["person"] == "ann"
    assert seen["may"] == {"propose": PROPOSE in has, "review": REVIEW in has}


def test_a_mapping_must_name_what_the_active_release_contains(web, roots):
    c, metas, _ = web
    url, head = f"{BASE}/mappings", who("ann", PROPOSE)
    for over in (
        {"to": "0173-1#02-ZZZ999#001"},
        {"toRelease": pin(metas["org-b"])},
        {"fromRelease": pin(metas["org-a"])},
    ):
        given = body(metas["org-a"], **over)
        assert c.post(url, headers=head, json=given).status_code == 409
    made = c.post(url, headers=head, json=body(metas["org-a"])).json()["mappingId"]
    publish(roots[0], roots[2], "org-a", version="2")
    decide, head = f"{url}/{made}/decision", who("bob", REVIEW)
    late = c.post(decide, headers=head, json={"decision": "approved", "reason": "ok"})
    assert late.status_code == 409 and "release not active" in late.text
    # Refusing needs no release.
    no = c.post(decide, headers=head, json={"decision": "rejected", "reason": "old"})
    assert no.status_code == 200 and no.json()["state"] == "rejected"


def test_an_older_release_needs_the_history_permission(web, roots):
    c, metas, _ = web
    publish(roots[0], roots[2], "org-a", version="2")
    old = metas["org-a"].release_id
    asked = {"environment": env([]), "releases": {"eclass": old}}
    url = f"{BASE}/validate"
    assert c.post(url, headers=who("a"), json=asked).status_code == 403
    got = c.post(url, headers=who("a", HIST), json=asked)
    assert got.json()["releases"][0]["releaseId"] == old
    # Naming the active release asks for nothing older.
    active, _ = ReleaseStore(roots[0]).active("org-a", "eclass")
    asked["releases"]["eclass"] = active.release_id
    assert c.post(url, headers=who("a"), json=asked).status_code == 200
    asked["releases"]["eclass"] = metas["org-b"].release_id
    assert c.post(url, headers=who("a", HIST), json=asked).status_code == 404


def test_a_release_that_expires_during_the_request_is_not_the_models_fault(web):
    c, _, monkeypatch = web

    def expired(*_):
        raise Expired("release SECRETX expired")

    monkeypatch.setattr(release_check, "check", expired)
    asked = {"environment": env([])}
    r = c.post(f"{BASE}/validate", headers=who("a"), json=asked)
    assert r.status_code == 409 and "SECRETX" not in r.text


def test_malformed_input_is_answered_without_echo(web):
    c, _, monkeypatch = web
    url, head = f"{BASE}/validate", who("a")
    for bad in (
        {"environment": {"submodels": [{"modelType": "SECRETX"}]}},
        {"environment": {"submodels": "SECRETX"}},
        {"environment": {"conceptDescriptions": [{"id": 1, "SECRETX": 1}]}},
        {"environment": {"conceptDescriptions": {"SECRETX": 5}}},
        {"environment": [], "SECRETX": 1},
    ):
        r = c.post(url, headers=head, json=bad)
        assert r.status_code == 422 and "SECRETX" not in r.text, bad
        if isinstance(bad["environment"], dict):
            r = c.post("/api/semantic/project/validate", json=bad)
            assert r.status_code == 422 and "SECRETX" not in r.text, bad
    assert c.post(url, json={"environment": {}}).status_code == 401
    monkeypatch.setattr(get_settings(), "semantic_mapping_root", None)
    assert c.get(f"{BASE}/mappings", headers=head).status_code == 404
    r = c.post(url, headers=head, json={"environment": env([])})
    assert r.status_code == 200 and r.json()["mappingReview"] is False


def test_half_a_character_is_refused_everywhere(web):
    c, metas, _ = web
    head = {**who("ann", PROPOSE), "content-type": "application/json"}
    for half in (b"\\ud800", b"\xed\xa0\x80"):
        model = json.dumps({"environment": env([prop("HERE")])}).encode()
        model = model.replace(b"HERE", half)
        given = json.dumps(body(metas["org-a"], to="HERE")).encode()
        for url, raw in (
            (f"{BASE}/validate", model),
            ("/api/semantic/project/validate", model),
            (f"{BASE}/mappings", given.replace(b"HERE", half)),
        ):
            assert c.post(url, headers=head, content=raw).status_code == 422, url


def test_the_project_check_needs_nothing_configured_and_reads_no_release(web):
    c, _, _ = web
    r = c.post(
        "/api/semantic/project/validate",
        json={"environment": env([prop("p", "xs:string", sid=LENGTH)])},
    )
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    assert codes(r.json()["unknowns"]) == ["UNK-CONCEPT-NOT-FOUND"]
    assert "releases" not in r.json()


# --- the pump file ------------------------------------------------------------------

NAME, LINE = "0173-1#02-AAO677#004", "0112//2///61360_7#CBA031#001"


def test_the_pump_keeps_its_identifiers_and_kinds(roots, store):
    """The identifiers are real; what the synthetic release says of them is not."""
    environment = read_product(
        (FIX / "five-json.aasx").read_bytes(), "aasx", "3.1"
    ).environment
    kinds = {}

    def collect(node):
        for child in node if isinstance(node, list) else node.values():
            if isinstance(child, dict | list):
                collect(child)
        if isinstance(node, dict) and isinstance(node.get("semanticId"), dict):
            for key in node["semanticId"]["keys"]:
                kinds.setdefault(key["value"], set()).add(node.get("modelType"))

    collect(environment["submodels"])
    assert kinds[NAME] == {"Property"} and kinds[LINE] == {"MultiLanguageProperty"}
    plain = run(roots, environment)
    assert plain["verified"] is False and plain["stats"]["released"] == 0

    names = publish(roots[0], roots[2], "org-a", entries=[entry(NAME), entry(LENGTH)])
    standard = LINE.replace("0112//2", "0112/2")
    lines = [entry(standard, datatypeHint="STRING_TYPE")]
    iec = publish(roots[0], roots[2], "org-a", "iec_cdd", lines)
    report = run(roots, environment, store)
    released = report["stats"]["released"]
    assert released > 0 and len(report["releases"]) == 2
    open_ids = {
        e["semanticId"]["keys"][0]["value"]
        for e in report["unknowns"]
        if e["code"] in ("UNK-NOT-IN-RELEASE", "UNK-CONCEPT-NOT-FOUND")
    }
    # Two spellings of one identifier are two identifiers until people say so.
    assert LINE in open_ids and NAME not in open_ids
    approved(store, "org-a", body(iec, **{"from": LINE, "to": standard}))
    after = run(roots, environment, store)
    assert after["stats"]["released"] > released
    assert after["stats"]["references"] == report["stats"]["references"]
    assert after["findings"] == report["findings"]
    assert names.release_id != iec.release_id
