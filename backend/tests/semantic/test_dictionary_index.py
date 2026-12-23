# SPDX-License-Identifier: MPL-2.0
import csv
import os
import stat as _stat
import json
import sqlite3

import pytest

from app.services.semantic.sqlite_provider import SQLiteSemanticProvider
from scripts.semantic_import import build_index, load_entries

IRDI = "DEMO-1#02-ZZZ001#002"
ENTRIES = [
    {
        "canonicalId": IRDI,
        "canonicalIri": "https://example.invalid/p/weight",
        "kind": "property",
        "preferredName": {"en": "Net weight", "de": "Nettogewicht"},
        "definition": {"en": "Weight without packaging"},
        "synonyms": ["mass"],
    },
    {
        "canonicalId": "DEMO-1#01-ABC123#001",
        "kind": "class",
        "preferredName": {"en": "Weight sensor"},
        "synonyms": ["scale"],
    },
] + [
    {"canonicalId": f"X-{i}", "kind": "value", "preferredName": {"en": f"Widget {i}"}}
    for i in range(5)
]


def provider(db):
    return SQLiteSemanticProvider("custom", "Custom", db)


@pytest.fixture
def db(tmp_path):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"entries": ENTRIES}), encoding="utf-8")
    out = tmp_path / "idx.db"
    build_index(out, load_entries(src))
    return out


@pytest.mark.asyncio
async def test_json_roundtrip(db):
    e = await provider(db).resolve(IRDI, "en")
    assert e.preferredName == "Net weight" and e.synonyms == ["mass"]


@pytest.mark.asyncio
async def test_csv_roundtrip(tmp_path):
    src = tmp_path / "in.csv"
    with src.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["canonicalId", "kind", "preferredName", "synonyms"])
        w.writeheader()
        w.writerow(
            {
                "canonicalId": "C-1",
                "kind": "unit",
                "preferredName": '{"en": "Metre", "de": "Meter"}',
                "synonyms": "m, meter",
            }
        )
    out = tmp_path / "c.db"
    build_index(out, load_entries(src))
    e = await provider(out).resolve("C-1", "de")
    assert e.preferredName == "Meter" and e.synonyms == ["m", "meter"]


@pytest.mark.asyncio
async def test_phrase_irdi_with_punctuation(db):
    res, total = await provider(db).search(IRDI, None, "en", 10, 0)
    assert total >= 1 and res[0].canonicalId == IRDI


@pytest.mark.asyncio
@pytest.mark.parametrize("q", ['weight "net', "AND OR (", '"', "net-weight*"])
async def test_literal_and_unbalanced_queries_do_not_raise(db, q):
    res, total = await provider(db).search(q, None, "en", 10, 0)
    assert isinstance(res, list) and total >= 0


@pytest.mark.asyncio
async def test_multilingual_german(db):
    res, _ = await provider(db).search("Nettogewicht", None, "de", 10, 0)
    assert res[0].canonicalId == IRDI and res[0].preferredName == "Nettogewicht"


@pytest.mark.asyncio
async def test_synonym(db):
    res, _ = await provider(db).search("scale", None, "en", 10, 0)
    assert [r.canonicalId for r in res] == ["DEMO-1#01-ABC123#001"]


@pytest.mark.asyncio
async def test_class_filter(db):
    res, total = await provider(db).search("weight", "class", "en", 10, 0)
    assert total == 1 and all(r.kind == "class" for r in res)


@pytest.mark.asyncio
async def test_pagination(db):
    p = provider(db)
    a, total = await p.search("widget", None, "en", 2, 0)
    b, _ = await p.search("widget", None, "en", 2, 2)
    assert total == 5 and len(a) == len(b) == 2
    assert not {r.canonicalId for r in a} & {r.canonicalId for r in b}


@pytest.mark.asyncio
async def test_exact_id_and_iri(db):
    p = provider(db)
    assert (await p.resolve(IRDI, "en")).canonicalId == IRDI
    assert (
        await p.resolve("https://example.invalid/p/weight", "en")
    ).canonicalId == IRDI
    assert await p.resolve("nope", "en") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    [
        [{"kind": "class", "preferredName": "No id"}],
        [{"canonicalId": "D"}, {"canonicalId": "D"}],
    ],
)
async def test_invalid_rejected_and_previous_db_unchanged(db, bad):
    before = db.read_bytes()
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        build_index(db, bad)
    assert db.read_bytes() == before
    assert (await provider(db).resolve(IRDI, "en")) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "q", ["net weight", "weight net", "packaging, weight!", "Net  (weight)"]
)
async def test_multiword_terms_anded(db, q):
    res, total = await provider(db).search(q, None, "en", 10, 0)
    assert total == 1 and res[0].canonicalId == IRDI


@pytest.mark.asyncio
async def test_multiword_no_match_and_irdi_exact(db):
    _, total = await provider(db).search("net sensor", None, "en", 10, 0)
    assert total == 0
    res, _ = await provider(db).search(IRDI, None, "en", 10, 0)
    assert res[0].canonicalId == IRDI


@pytest.mark.skipif(os.name != "posix", reason="POSIX only")
def test_first_creation_mode_0600(db):
    assert _stat.S_IMODE(os.stat(db).st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX only")
def test_rebuild_preserves_mode_and_owner(db):
    os.chmod(db, 0o640)
    before = os.stat(db)
    build_index(db, ENTRIES)
    after = os.stat(db)
    assert _stat.S_IMODE(after.st_mode) == 0o640
    assert (after.st_uid, after.st_gid) == (before.st_uid, before.st_gid)


@pytest.mark.skipif(os.name != "posix", reason="POSIX only")
def test_refuses_symlink_and_non_regular(db, tmp_path):
    link = tmp_path / "link.db"
    link.symlink_to(db)
    with pytest.raises(ValueError):
        build_index(link, ENTRIES)
    assert link.is_symlink()
    d = tmp_path / "dir.db"
    d.mkdir()
    with pytest.raises(ValueError):
        build_index(d, ENTRIES)
    assert not list(tmp_path.glob("*.tmp"))
