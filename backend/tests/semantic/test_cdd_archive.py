# SPDX-License-Identifier: MPL-2.0
import io
import zipfile
from pathlib import Path

import pytest

from app.services.semantic.cdd_archive import CddArchiveError, read_tables

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "cdd"
REL, CLS, PROP = (
    "release.json",
    "export_class_TSTM-LAB.xls",
    "export_property_TSTM-LAB.xls",
)


def load(name="fiction.cdd.zip"):
    return (FIX / name).read_bytes()


def entries(raw=None):
    with zipfile.ZipFile(io.BytesIO(raw or load())) as zf:
        return {zi.filename: zf.read(zi) for zi in zf.infolist()}


def build(members, compress=zipfile.ZIP_DEFLATED, modes=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = compress
            zi.external_attr = (modes or {}).get(name, 0o644) << 16
            zf.writestr(zi, data)
    return buf.getvalue()


def renamed(cls, prop):
    m = entries()
    return {REL: m[REL], cls: m[CLS], prop: m[PROP]}


def test_fixture_reads():
    t = read_tables(load(), "lab-1")
    assert set(t) == {"class", "property"}
    c = t["class"]
    assert c[0] == ["synthetic comment row"]
    assert c[1][:2] == ["#PROPERTY_ID", "MDC_P001_5"]
    assert c[2][1].endswith("ZZZ001") and c[2][2] == "001" and c[2][3] == "7"
    assert c[3][2] == "1"
    assert t["property"][2][8] == "REAL_MEASURE_TYPE"


@pytest.mark.parametrize("compress", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_rebuilt_plain_members_ok(compress):
    assert read_tables(build(entries(), compress), "lab-1") == read_tables(
        load(), "lab-1"
    )


def test_changed_matching_suffix_ok():
    raw = build(
        renamed("export_class_TSTM-Other.2.xls", "export_property_TSTM-Other.2.xls")
    )
    assert read_tables(raw, "lab-1")["class"][2][2] == "001"


BAD = {
    "suffix_mismatch": lambda: build(renamed(CLS, "export_property_TSTM-LAB2.xls")),
    "caps_name": lambda: build(renamed(CLS.upper(), PROP)),
    "caps_release": lambda: build(
        {k.replace(REL, "Release.json"): v for k, v in entries().items()}
    ),
    "dir_name": lambda: build(renamed("x/" + CLS, PROP)),
    "two_class": lambda: build(renamed(CLS, "export_class_TSTM-LAB2.xls")),
    "symlink": lambda: build(entries(), modes={CLS: 0o120777}),
    "extra": lambda: build({**entries(), "extra.txt": b"x"}),
    "missing": lambda: build({k: v for k, v in entries().items() if k != PROP}),
    "missing_release": lambda: build(
        {**{k: v for k, v in entries().items() if k != REL}, "r.json": b"{}"}
    ),
    "bzip2": lambda: build(entries(), zipfile.ZIP_BZIP2),
    "lzma": lambda: build(entries(), zipfile.ZIP_LZMA),
    "corrupt_xls": lambda: build(
        {**entries(), CLS: b"\xd0\xcf\x11\xe0" + b"\x00" * 600}
    ),
    "truncated_xls": lambda: build({**entries(), PROP: entries()[PROP][:700]}),
    "formula": lambda: load("formula.cdd.zip"),
    "dup_json": lambda: build(
        {
            **entries(),
            REL: b'{"format":"iec-cdd-tstm/1","release":"lab-1","release":"lab-1"}',
        }
    ),
    "extra_key": lambda: build(
        {**entries(), REL: b'{"format":"iec-cdd-tstm/1","release":"lab-1","x":1}'}
    ),
    "wrong_format": lambda: build(
        {**entries(), REL: b'{"format":"other","release":"lab-1"}'}
    ),
    "manifest_cap": lambda: build({**entries(), REL: entries()[REL] + b" " * 5000}),
    "truncated_zip": lambda: load()[: len(load()) // 2],
    "garbage": lambda: b"not a zip",
    "empty": lambda: b"",
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_rejects(name):
    with pytest.raises(CddArchiveError) as e:
        read_tables(BAD[name](), "lab-1")
    assert str(e.value) == "invalid CDD archive"


@pytest.mark.parametrize("release", ["lab-2", "LAB-1", "", "x" * 300])
def test_wrong_release(release):
    with pytest.raises(CddArchiveError):
        read_tables(load(), release)


def patched(name, rec, delta, val):
    m = entries()
    b = bytearray(m[name])
    b[b.index(rec) + delta] = val
    m[name] = bytes(b)
    return build(m)


@pytest.mark.parametrize(
    "rec,delta,val",
    [
        (b"\x85\x00", 8, 1),
        (b"\x85\x00", 8, 2),
        (b"\x85\x00", 9, 2),
        (b"\x85\x00", 4, 0x41),
        (b"\x09\x08", 6, 0x10),
    ],
)
def test_raw_workbook_mutation_rejected(rec, delta, val):
    with pytest.raises(CddArchiveError):
        read_tables(patched(CLS, rec, delta, val), "lab-1")


def test_non_bytes_rejected():
    with pytest.raises(CddArchiveError):
        read_tables("text", "lab-1")
