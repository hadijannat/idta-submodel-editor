# SPDX-License-Identifier: MPL-2.0
"""A backup has to bring back the same history, or say that it cannot."""

import json
import os
import sqlite3

import pytest

from app.services.exchange import backup, operations, proposals
from app.services.exchange.backup import BackupError
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict, sha

from .test_claims import C
from .test_operations import EPOCH, approve, make, parts
from .test_revisions import variant

# A text that other tools would cut into several lines.
ODD = "Zwei\u2028Zeilen\x85und\u2029mehr"


@pytest.fixture
def filled(tmp_path):
    """Two products, one of them replaced, one step in work and one open proposal."""
    root = tmp_path.resolve() / "live"
    root.mkdir(mode=0o700)
    main, asked = backup.stores(root)
    operations.open_epoch(main, "alpha", EPOCH, {"by": ODD}, 900)
    make(root, store=main, blobs=Blobs(root))
    _, _, oid, _ = make(root, case="five-json", store=main, blobs=Blobs(root))
    C.claim(main, "alpha", oid, "w1", EPOCH, 1000).finish({"note": ODD}, 1001)
    order, product, pins = parts("one-xml")
    terms = {"provider": "supplier", "recipient": "buyer", "policy": "p"}
    args = main, Blobs(root), "alpha", order, product, pins, "urn:shell:x", terms
    proposals.propose(asked, *args, by="ann", at=1002)
    return root


def dump(root, database=None):
    main, asked = backup.stores(root, database)
    with main.tx(False) as c, asked.tx(False) as d:
        return {
            t: backup._rows(d if t in backup.PROPOSALS else c, t) for t in backup.TABLES
        }


def empty(tmp_path, name="new"):
    root = tmp_path.resolve() / name
    root.mkdir(mode=0o700)
    return root


def test_a_restored_exchange_is_the_same_and_goes_on(filled, tmp_path):
    saved, new = tmp_path / "b", empty(tmp_path)
    told = backup.save(filled, saved)
    assert told["rows"]["revisions"] == 2 and told["rows"]["proposal_events"] == 1
    assert told["files"] == 4 and told["lastEventAt"] == 1001
    assert backup.restore(saved, new) == told
    assert dump(new) == dump(filled)
    assert backup._files(new) == backup._files(filled)
    main, _ = backup.stores(new)
    (due, *_) = operations.due(main, "alpha", EPOCH, 5000)
    C.claim(main, "alpha", due["id"], "w2", EPOCH, 5000)
    with main.tx(False) as c:
        seqs = [r[0] for r in c.execute("SELECT seq FROM events ORDER BY seq")]
    assert seqs == sorted(set(seqs)) and len(seqs) == told["rows"]["events"] + 1


def test_a_running_exchange_can_be_saved(filled, tmp_path, monkeypatch):
    """What is added while the backup runs is missing as a whole, never in part."""
    real = backup._files

    def later(root):
        make(root, case="five-xml", store=backup.stores(root)[0], blobs=Blobs(root))
        return real(root)

    monkeypatch.setattr(backup, "_files", later)
    told = backup.save(filled, tmp_path / "b")
    assert told["rows"]["revisions"] == 2 and told["files"] > 4
    backup.restore(tmp_path / "b", empty(tmp_path))


def test_a_backup_is_private_and_never_overwritten(filled, tmp_path):
    saved = tmp_path / "b"
    backup.save(filled, saved)
    for path in [saved, *saved.rglob("*")]:
        assert path.stat().st_mode & 0o077 == 0, path
    with pytest.raises(FileExistsError):
        backup.save(filled, saved)


def test_an_unfinished_backup_is_none(filled, tmp_path, monkeypatch):
    def full(*a):
        raise OSError("disk full")

    monkeypatch.setattr(backup.os, "rename", full)
    with pytest.raises(OSError):
        backup.save(filled, tmp_path / "b")
    with pytest.raises(BackupError, match="no complete backup"):
        backup.check(tmp_path / "b")


def test_a_target_in_use_is_left_alone(filled, tmp_path):
    backup.save(filled, tmp_path / "b")
    before = dump(filled)
    with pytest.raises(BackupError, match="already holds"):
        backup.restore(tmp_path / "b", filled)
    assert dump(filled) == before


def spoil_table(saved):
    with open(saved / "events.jsonl", "ab") as f:
        f.write(b"{}\n")


def spoil_file(saved):
    path = next(p for p in (saved / "material").rglob("*") if p.is_file())
    path.write_bytes(b"x" + path.read_bytes()[1:])


def drop_file(saved):
    next(p for p in (saved / "material").rglob("*") if p.is_file()).unlink()


def unlist_files(saved):
    listed = json.loads((saved / "manifest.json").read_text())
    listed["files"] = []
    (saved / "manifest.json").write_text(backup.canonical(listed))


def other_format(saved):
    listed = json.loads((saved / "manifest.json").read_text())
    listed["format"] = 2
    (saved / "manifest.json").write_text(backup.canonical(listed))


@pytest.mark.parametrize(
    "spoil", [spoil_table, spoil_file, drop_file, unlist_files, other_format]
)
def test_a_damaged_backup_changes_nothing(filled, tmp_path, spoil):
    saved, new = tmp_path / "b", empty(tmp_path)
    backup.save(filled, saved)
    spoil(saved)
    with pytest.raises((BackupError, Conflict)):
        backup.check(saved)
    with pytest.raises((BackupError, Conflict)):
        backup.restore(saved, new)
    assert list(new.iterdir()) == []


def test_a_forged_history_is_not_restored_quietly(filled, tmp_path):
    """The digests fit, but the events do not lead to the recorded state."""
    saved, new = tmp_path / "b", empty(tmp_path)
    backup.save(filled, saved)
    table = saved / "operations.jsonl"
    raw = table.read_bytes().replace(b'"state":"requested"', b'"state":"confirmed"')
    table.write_bytes(raw)
    listed = json.loads((saved / "manifest.json").read_text())
    listed["tables"]["operations"] = sha(raw)
    (saved / "manifest.json").write_text(backup.canonical(listed))
    with pytest.raises(Conflict):
        backup.check(saved)
    with pytest.raises(Conflict):
        backup.restore(saved, new)
    assert list(new.iterdir()) == []


def test_predecessors_come_first(tmp_path):
    root = empty(tmp_path, "live")
    main, _ = backup.stores(root)
    blobs = Blobs(root)
    parent = None
    for n in range(3):  # all created in the same second
        order, product, pins = variant(n)
        approval = approve(pins, parent)
        operations.submit(
            main, blobs, "alpha", order, product, pins, approval, EPOCH, 1000
        )
        parent = pins["revision"]
    backup.save(root, tmp_path / "b")
    backup.restore(tmp_path / "b", empty(tmp_path))
    assert dump(tmp_path.resolve() / "new") == dump(root)


def test_a_target_with_only_one_kind_of_record_is_left_alone(filled, tmp_path):
    """An exchange without proposals would otherwise get those of the backup."""
    backup.save(filled, tmp_path / "b")
    one, two = empty(tmp_path, "one"), empty(tmp_path, "two")
    make(one, store=backup.stores(one)[0], blobs=Blobs(one))
    order, product, pins = parts("one-xml")
    terms = {"provider": "supplier", "recipient": "buyer", "policy": "p"}
    main, asked = backup.stores(two)
    args = main, Blobs(two), "alpha", order, product, pins, "urn:shell:x", terms
    proposals.propose(asked, *args, by="ann", at=1002)
    for target in (one, two):
        before = dump(target), backup._files(target)
        with pytest.raises(BackupError, match="already holds"):
            backup.restore(tmp_path / "b", target)
        assert (dump(target), backup._files(target)) == before


def test_a_folder_without_an_exchange_gives_no_backup(filled, tmp_path):
    other = empty(tmp_path, "other")
    with pytest.raises(BackupError, match="no exchange in this folder"):
        backup.save(other, tmp_path / "b")
    assert list(other.iterdir()) == []
    backup.stores(other)
    os.rename(filled / "material", other / "material")
    with pytest.raises(BackupError, match="files but no records"):
        backup.save(other, tmp_path / "b")
    assert not (tmp_path / "b").exists()


@pytest.mark.parametrize("which", ["revisions", "proposal_events"])
def test_a_missing_file_is_noticed_while_saving(filled, tmp_path, which):
    main, asked = backup.stores(filled)
    with main.tx(False) as c, asked.tx(False) as d:
        if which == "revisions":
            pins = json.loads(c.execute("SELECT pins FROM revisions").fetchone()[0])
        else:
            details = d.execute("SELECT details FROM proposal_events").fetchone()[0]
            pins = json.loads(details)["pins"]
    (filled / "material" / "alpha" / pins["productSha256"]).unlink()
    with pytest.raises(
        BackupError, match="without its files: alpha " + pins["productSha256"]
    ):
        backup.save(filled, tmp_path / "b")
    with pytest.raises(BackupError, match="no complete backup"):
        backup.check(tmp_path / "b")


def test_a_damaged_file_or_history_is_named(filled, tmp_path):
    (org,) = (filled / "material").iterdir()
    file = sorted(org.iterdir())[0]
    raw = file.read_bytes()
    file.write_bytes(raw[:-1] + b"?")
    with pytest.raises(Conflict, match=f"stored file {org.name} {file.name}"):
        backup.save(filled, tmp_path / "b1")
    file.write_bytes(raw)
    with sqlite3.connect(filled / "exchange.db") as c:
        (revision,) = c.execute("SELECT revision FROM operations").fetchone()
        c.execute("DELETE FROM outbox")
    c.close()
    with pytest.raises(Conflict, match=f"history of {org.name} {revision}"):
        backup.save(filled, tmp_path / "b2")


def test_a_file_that_is_still_being_written_is_left_out(filled, tmp_path):
    told = backup.save(filled, tmp_path / "b1")
    (org,) = (filled / "material").iterdir()
    (org / ".tmp-1").write_bytes(b"half")
    assert backup.save(filled, tmp_path / "b2") == told


def test_reading_creates_nothing(filled, tmp_path):
    for f in filled.glob("proposals.*"):
        f.unlink()
    before = sorted(p.name for p in filled.iterdir())
    with sqlite3.connect(filled / "exchange.db") as c:
        (revision,) = c.execute("SELECT revision FROM revisions").fetchone()
    c.close()
    backup.follow(filled, "alpha", revision)
    assert backup.save(filled, tmp_path / "b")["rows"]["proposal_events"] == 0
    assert sorted(p.name for p in filled.iterdir()) == before


def test_a_folder_of_a_former_exchange_is_not_reused(filled, tmp_path):
    backup.save(filled, tmp_path / "b")
    with pytest.raises(BackupError, match="without PostgreSQL"):
        backup.restore(tmp_path / "b", filled, tmp_path / "never read.json")


def test_every_file_of_a_backup_is_on_the_disk(filled, tmp_path, monkeypatch):
    synced, sync = set(), os.fsync
    monkeypatch.setattr(
        backup.os, "fsync", lambda fd: (synced.add(os.fstat(fd).st_ino), sync(fd))
    )
    backup.save(filled, tmp_path / "b")
    files = [f for f in (tmp_path / "b").rglob("*") if f.is_file()]
    kept = [
        f for f in files if f.suffix in (".jsonl", ".json") or f.parent.name == "alpha"
    ]
    assert len(kept) > 7 and {f.stat().st_ino for f in kept} <= synced


def test_a_backup_is_on_the_disk_before_it_counts(filled, tmp_path, monkeypatch):
    seen, sync, rename = [], os.fsync, os.rename
    monkeypatch.setattr(backup.os, "fsync", lambda fd: (seen.append("s"), sync(fd)))
    monkeypatch.setattr(
        backup.os, "rename", lambda *a: (seen.append("name"), rename(*a))
    )
    backup.save(filled, tmp_path / "b")
    at = len(seen) - 1 - seen[::-1].index("name")
    # Six tables and the list before it, the folder and the one above after it.
    assert seen[:at].count("s") >= 7 and seen[at + 1 :] == ["s", "s"]


def test_the_command_takes_short_paths_and_links(filled, tmp_path, monkeypatch, capsys):
    empty(tmp_path)
    (tmp_path / "link").symlink_to(filled)
    monkeypatch.chdir(tmp_path)
    assert backup.main(["save", "--root", "link", "--backup", "b"]) == 0
    assert backup.main(["check", "--backup", "b"]) == 0
    assert backup.main(["restore", "--root", "new", "--backup", "b"]) == 0
    assert dump(tmp_path.resolve() / "new") == dump(filled)


def test_one_exchange_can_be_followed(filled, tmp_path, capsys):
    rows = dump(filled)["revisions"].splitlines()
    known = [json.loads(row)["revision"] for row in rows]
    ask = ["history", "--root", str(filled), "--org", "alpha", "--revision"]
    assert backup.main([*ask, known[0][:12]]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["revision"] == known[0]
    assert {e["id"] for e in said["events"]} == {o["id"] for o in said["operations"]}
    for wrong in ("", "nothing"):  # more than one, and none
        assert backup.main([*ask, wrong]) == 1
        assert "revisions start like this" in capsys.readouterr().err
    other = empty(tmp_path, "other")
    ask[2] = str(other)
    assert backup.main([*ask, known[0]]) == 1 and list(other.iterdir()) == []


def test_the_command_says_what_happened(filled, tmp_path, capsys):
    b, new = str(tmp_path / "b"), str(empty(tmp_path))
    root = str(filled)
    assert backup.main(["save", "--root", root, "--backup", b]) == 0
    assert backup.main(["check", "--backup", b]) == 0
    assert backup.main(["restore", "--root", new, "--backup", b]) == 0
    said = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [s["ok"] for s in said] == [True] * 3 and said[0] == said[1] == said[2]
    assert backup.main(["restore", "--root", new, "--backup", b]) == 1
    assert "already holds" in capsys.readouterr().err
    os.remove(tmp_path / "b" / "manifest.json")
    assert backup.main(["check", "--backup", b]) == 1
