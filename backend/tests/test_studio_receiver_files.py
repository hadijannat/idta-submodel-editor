# SPDX-License-Identifier: MPL-2.0
import copy

import pytest
from app.services.studio.package import Part, StudioError
from scripts.studio_readback import recover_files

SM = "urn:example:sm:1"
PDF = "application/pdf"
DATA = b"%PDF-1.7 manual"
ORIG = "/aasx/files/manual.pdf"
ORIG2 = "/aasx/files/other.pdf"
LINK = "https://example.com/datasheet.pdf"
# Shape actually observed from BaSyx: /tmp/basyx-temp<digits>/<lowercase uuid>.<ext>
GUID = "/tmp/basyx-temp7731845210/8c1f6a2e-3b4d-4e5f-9a6b-1c2d3e4f5a6b.pdf"


def model(*values):
    return {
        "submodels": [
            {
                "modelType": "Submodel",
                "id": SM,
                "submodelElements": [
                    {
                        "modelType": "SubmodelElementList",
                        "idShort": "Manual",
                        "value": [
                            {"modelType": "File", "contentType": PDF, "value": v}
                            for v in values
                        ],
                    }
                ],
            }
        ]
    }


class Fetch:
    def __init__(self):
        self.calls = []

    def attachment(self, owner, path):
        self.calls.append((owner, path))
        return DATA, PDF


def test_recover_files_restores_each_occurrence():
    fetch, readback = Fetch(), model(GUID, GUID, LINK)
    before = copy.deepcopy(readback)
    env, parts, moved = recover_files(
        fetch, model(ORIG, ORIG, LINK), readback, [Part(ORIG, PDF, DATA)]
    )
    assert env == model(ORIG, ORIG, LINK)
    assert parts == [Part(ORIG, PDF, DATA)]
    assert moved == 2
    assert fetch.calls == [(SM, "Manual[0]"), (SM, "Manual[1]")]
    assert all(LINK not in call for call in fetch.calls)
    assert readback == before


@pytest.mark.parametrize(
    "bad",
    [
        "https:" + GUID,
        GUID.replace("/", "%2F"),
        GUID.replace("/tmp/", "/tmp/../"),
        GUID[:-4] + ".exe",
        GUID.replace("-", "", 1),
    ],
)
def test_recover_files_rejects_invalid_replacement(bad):
    with pytest.raises(StudioError):
        recover_files(Fetch(), model(ORIG), model(bad), [Part(ORIG, PDF, DATA)])


TMP = "/tmp/basyx-temp4821/0d5c9a1e-7b3f-4c2a-9e8d-1f2a3b4c5d6e.pdf"


def _els(m):
    return m["submodels"][0]["submodelElements"][0]["value"]


def _fetch(data=DATA, mime=PDF):
    f = Fetch()
    f.got = []
    seq = list(data) if isinstance(data, list) else None

    def attachment(owner, path):
        f.calls.append((owner, path))
        b = bytes(bytearray(seq.pop(0) if seq is not None else data))
        f.got.append(b)
        return b, mime

    f.attachment = attachment
    return f


def _sub(m):
    return m["submodels"][0]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m["submodels"].append(
            dict(
                copy.deepcopy(_sub(m)),
                submodelElements=[
                    dict(copy.deepcopy(_sub(m)["submodelElements"][0]), idShort="Other")
                ],
            )
        ),
        lambda m: _sub(m)["submodelElements"].append(
            copy.deepcopy(_sub(m)["submodelElements"][0])
        ),
        lambda m: _els(m)[0].update(contentType=PDF + "\n"),
        lambda m: _els(m)[0].update(value=""),
        lambda m: _sub(m).update(id="urn:\nbad"),
    ],
    ids=["dup-owner", "dup-path", "ctype-newline", "empty-name", "bad-owner"],
)
def test_recover_files_rejects_malformed(mutate):
    orig, rb = model(ORIG), model(GUID)
    mutate(orig)
    mutate(rb)
    with pytest.raises(StudioError):
        recover_files(_fetch(), orig, rb, [Part(ORIG, PDF, DATA)])


def test_recover_files_equal_bytes_two_guids():
    parts = [Part(ORIG, PDF, DATA), Part(ORIG2, PDF, DATA)]
    f = _fetch()
    env, out, moved = recover_files(f, model(ORIG, ORIG2), model(GUID, TMP), parts)
    assert env == model(ORIG, ORIG2)
    assert moved == 2
    assert out == parts
    assert all(p.content == DATA and p.content is not DATA for p in out)
    assert any(p.content is g for p in out for g in f.got)
    with pytest.raises(StudioError):
        recover_files(
            _fetch([DATA, DATA + b"x"]), model(ORIG, ORIG2), model(GUID, TMP), parts
        )


def _ct(m):
    _els(m)[0]["contentType"] = "text/plain"


def _owner(m):
    m["submodels"][0]["id"] = "urn:example:sm:2"


def _blob(m):
    _els(m)[0]["modelType"] = "Blob"


ORIGINAL, TEMPORARY = (ORIG,), (TMP,)


@pytest.mark.parametrize(
    "rv,rt,parts,data,mime,edit",
    [
        pytest.param(
            ORIGINAL, TEMPORARY, ORIGINAL, b"%PDF-1.7 other", PDF, None, id="digest"
        ),
        pytest.param(
            ORIGINAL, TEMPORARY, ORIGINAL, DATA, "text/plain", None, id="mime"
        ),
        pytest.param(ORIGINAL, TEMPORARY, ORIGINAL, DATA, PDF, _ct, id="content-type"),
        pytest.param(
            (ORIG, ORIG2), (TMP, TMP), (ORIG, ORIG2), DATA, PDF, None, id="aliased"
        ),
        pytest.param(ORIGINAL, TEMPORARY, ORIGINAL, DATA, PDF, _owner, id="owner"),
        pytest.param(ORIGINAL, (), ORIGINAL, DATA, PDF, None, id="missing"),
        pytest.param(ORIGINAL, TEMPORARY, ORIGINAL, DATA, PDF, _blob, id="blob"),
        pytest.param(
            ORIGINAL, TEMPORARY, (ORIG, ORIG2), DATA, PDF, None, id="unbound-part"
        ),
        pytest.param(
            ORIGINAL, TEMPORARY, (ORIG, ORIG), DATA, PDF, None, id="duplicate-part"
        ),
        pytest.param(
            (ORIG, LINK),
            (TMP, "https://evil.example/x.pdf"),
            ORIGINAL,
            DATA,
            PDF,
            None,
            id="url-changed",
        ),
    ],
)
def test_recover_files_refuses(rv, rt, parts, data, mime, edit):
    reviewed, retrieved = model(*rv), model(*rt)
    if edit:
        edit(retrieved)
    with pytest.raises(StudioError):
        recover_files(
            _fetch(data, mime), reviewed, retrieved, [Part(p, PDF, DATA) for p in parts]
        )
