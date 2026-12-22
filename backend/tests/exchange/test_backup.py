# SPDX-License-Identifier: MPL-2.0
"""A backup has to bring back the same history, or say that it cannot."""

import fcntl
import json
import os
import sqlite3

import pytest

from app.services.exchange import backup, operations, proposals
from app.services.exchange.backup import BackupError
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict, canonical, sha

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


@pytest.fixture
def series(tmp_path, monkeypatch):
    """A folder for a series and a clock that the test moves."""
    now = [1_800_000_000]
    monkeypatch.setattr(backup.time, "time", lambda: now[0])
    real = backup.time.gmtime
    monkeypatch.setattr(backup.time, "gmtime", lambda: real(now[0]))
    return empty(tmp_path, "series"), now


def names(folder):
    return sorted(p.name for p in folder.iterdir() if p.name != ".lock")


def test_a_series_keeps_the_newest_backups(filled, series, tmp_path):
    folder, now = series
    (folder / "20200101T000000Z").mkdir()  # not complete, so not ours to remove
    (folder / "notes").mkdir()
    made = []
    for n in range(4):
        now[0] += 600
        told = backup.add(filled, folder, 2)
        made.append(told["backup"])
        assert told["removed"] == (1 if n >= 2 else 0)
    assert names(folder) == ["20200101T000000Z", *made[-2:], "notes"]
    new = empty(tmp_path)
    backup.restore(folder / made[-1], new)
    assert dump(new) == dump(filled)


def test_an_exchange_that_lost_records_does_not_push_out_good_backups(
    filled, series, tmp_path
):
    folder, now = series
    good = backup.add(filled, folder, 1)["backup"]
    fresh = empty(tmp_path, "fresh")
    main, _ = backup.stores(fresh)
    now[0] += 600
    with pytest.raises(BackupError, match="lacks revisions"):
        backup.add(fresh, folder, 1)
    # The same products with another history are another exchange.
    operations.open_epoch(main, "alpha", EPOCH, {"by": "x"}, 900)
    for case in ("one-json", "five-json", "five-xml"):
        make(fresh, case=case, store=main, blobs=Blobs(fresh))
    with pytest.raises(BackupError, match="lacks events"):
        backup.add(fresh, folder, 1)
    assert names(folder) == [good]
    backup.check(folder / good)


@pytest.mark.parametrize("table", backup.LASTING)
def test_each_lasting_table_is_compared(filled, series, table):
    folder, now = series
    last = folder / backup.add(filled, folder, 3)["backup"]
    raw = (last / f"{table}.jsonl").read_bytes() + b"{}\n"
    (last / f"{table}.jsonl").write_bytes(raw)
    now[0] += 600
    with pytest.raises(BackupError, match=f"{last.name} is damaged"):
        backup.add(filled, folder, 3)
    listed = json.loads((last / backup.MANIFEST).read_text())
    listed["tables"][table] = sha(raw)
    (last / backup.MANIFEST).write_text(canonical(listed))
    with pytest.raises(BackupError, match=f"lacks {table}"):
        backup.add(filled, folder, 3)
    assert names(folder) == [last.name]


def test_a_missing_file_is_noticed_against_the_last_backup(filled, series):
    folder, now = series
    last = folder / backup.add(filled, folder, 3)["backup"]
    listed = json.loads((last / backup.MANIFEST).read_text())
    listed["files"].append(["alpha", "0" * 64])
    (last / backup.MANIFEST).write_text(canonical(listed))
    now[0] += 600
    with pytest.raises(BackupError, match="lacks files"):
        backup.add(filled, folder, 3)
    assert names(folder) == [last.name]


@pytest.mark.parametrize("text", ["", "{}", "[]", '{"files":[1]}'])
def test_a_last_backup_without_a_usable_list_is_named(filled, series, text, capsys):
    folder, now = series
    last = folder / backup.add(filled, folder, 3)["backup"]
    (last / backup.MANIFEST).write_text(text)
    now[0] += 600
    args = ["add", "--root", str(filled), "--folder", str(folder), "--keep", "3"]
    assert backup.main(args) == 1
    assert f"{last.name} is damaged" in json.loads(capsys.readouterr().err)["error"]


def test_the_newest_backup_is_the_one_to_continue(filled, series, tmp_path):
    folder, now = series
    old = empty(tmp_path, "old")
    backup.restore(folder / backup.add(filled, folder, 3)["backup"], old)
    main, _ = backup.stores(filled)
    (due, *_) = operations.due(main, "alpha", EPOCH, 5000)
    C.claim(main, "alpha", due["id"], "w2", EPOCH, 5000)
    now[0] += 600
    newest = backup.add(filled, folder, 3)["backup"]
    now[0] += 600
    with pytest.raises(BackupError, match=f"lacks events of the backup {newest}"):
        backup.add(old, folder, 3)


def test_a_backup_that_cannot_be_removed_stops_no_later_one(
    filled, series, monkeypatch
):
    folder, now = series
    first = backup.add(filled, folder, 1)["backup"]
    real = backup.shutil.rmtree

    def stuck(path, ignore_errors=False, **other):
        if not str(path).endswith(f".part-{first}"):
            real(path, ignore_errors, **other)
        elif not ignore_errors:
            raise PermissionError(13, "Permission denied")

    with monkeypatch.context() as m:
        m.setattr(backup.shutil, "rmtree", stuck)
        for _ in range(2):
            now[0] += 600
            with pytest.raises(BackupError, match=f"complete, but .part-{first} stays"):
                backup.add(filled, folder, 1)
            (kept,) = backup._series(folder)  # the half removed one does not count
            assert backup.age(folder, 0)["backup"] == kept.name
    now[0] += 600
    last = backup.add(filled, folder, 1)["backup"]
    assert names(folder) == [last]


def test_the_name_is_the_time_before_the_first_read(filled, series, monkeypatch):
    folder, now = series
    begun, real = now[0], backup.save

    def slow(*args):
        now[0] += 120
        return real(*args)

    monkeypatch.setattr(backup, "save", slow)
    backup.add(filled, folder, 1)
    assert backup.age(folder, 120)["seconds"] == now[0] - begun == 120


def test_old_backups_go_only_after_the_new_one_is_on_disk(filled, series, monkeypatch):
    folder, now = series
    for _ in range(3):
        backup.add(filled, folder, 3)
        now[0] += 600
    done, sync, rename = [], backup._sync, backup.os.rename
    monkeypatch.setattr(backup, "_sync", lambda p: (sync(p), done.append(p.name)))
    monkeypatch.setattr(
        backup.os, "rename", lambda a, b: (rename(a, b), done.append(b.name))
    )
    told = backup.add(filled, folder, 1)
    assert told["removed"] == 3
    end = done.index(told["backup"])
    assert done[end + 1] == folder.name
    assert [n[:6] for n in done[end + 2 :]] == [".part-"] * 3
    assert names(folder) == [told["backup"]]


def test_other_folders_are_left_alone(filled, series):
    folder, now = series
    for name in ("manual", ".part-mine", ".old-20260101T000000Z"):
        (folder / name).mkdir()
        (folder / name / backup.MANIFEST).write_text("{}")
    for _ in range(2):
        now[0] += 600
        last = backup.add(filled, folder, 1)["backup"]
    assert names(folder) == [".old-20260101T000000Z", ".part-mine", last, "manual"]


def test_a_series_needs_a_private_folder_and_a_lock_of_its_own(
    filled, series, tmp_path
):
    folder, _ = series
    folder.chmod(0o750)
    with pytest.raises(BackupError, match="private"):
        backup.add(filled, folder, 1)
    folder.chmod(0o700)
    (folder / ".lock").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError):
        backup.add(filled, folder, 1)
    assert not (tmp_path / "elsewhere").exists()


def test_a_killed_run_leaves_no_records_outside_the_folder(
    filled, series, tmp_path, monkeypatch
):
    """The check of a new backup works on a copy of the records."""
    folder, _ = series
    seen, real = [], backup._fill

    def fill(tables, main, asked):
        seen.append(next(folder.glob(".part-*/*/exchange.db"), None))
        real(tables, main, asked)

    monkeypatch.setattr(backup, "_fill", fill)
    backup.add(filled, folder, 1)
    assert len(seen) == 1 and seen[0] is not None


@pytest.mark.parametrize("fault", [OSError(28, "No space left"), KeyboardInterrupt()])
def test_a_failed_or_killed_run_leaves_nothing_behind(
    filled, series, monkeypatch, fault
):
    folder, now = series
    first = backup.add(filled, folder, 1)["backup"]
    killed = folder / ".part-20260101T000000Z"
    killed.mkdir()
    (killed / "events.jsonl").write_text("half")
    now[0] += 600

    def full(*_):
        raise fault

    with monkeypatch.context() as m:
        m.setattr(backup, "_load", full)
        with pytest.raises(type(fault)):
            backup.add(filled, folder, 1)
    assert names(folder) == [first]
    second = backup.add(filled, folder, 1)["backup"]
    assert names(folder) == [second]


def test_only_one_run_at_a_time_and_only_forward(filled, series):
    folder, now = series
    first = backup.add(filled, folder, 5)["backup"]
    with pytest.raises(BackupError, match="clock"):
        backup.add(filled, folder, 5)
    now[0] += 600
    with (folder / ".lock").open() as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        part = folder / ".part-20260101T000000Z"
        part.mkdir()  # the other run is writing this
        with pytest.raises(BackupError, match="still running"):
            backup.add(filled, folder, 5)
        assert names(folder) == [part.name, first]
    with pytest.raises(BackupError, match="at least one"):
        backup.add(filled, folder, 0)


def test_the_age_of_a_series_is_an_alarm(filled, series, capsys, monkeypatch):
    folder, now = series
    monkeypatch.chdir(folder.parent)

    def ask():
        code = backup.main(["age", "--folder", str(folder), "--limit", "900"])
        said = capsys.readouterr()
        return code, json.loads(said.out or said.err)

    assert ask() == (1, {"ok": False, "error": "no complete backup in this folder"})
    args = ["add", "--root", str(filled), "--folder", folder.name, "--keep", "3"]
    assert backup.main(args) == 0  # a relative folder too
    capsys.readouterr()
    now[0] += 900
    code, told = ask()
    assert code == 0 and told["seconds"] == 900 and told["backups"] == 1
    now[0] += 1
    code, told = ask()
    assert code == 1 and "901 s old" in told["error"]
    now[0] -= 902
    code, told = ask()
    assert code == 1 and "future" in told["error"]
