# SPDX-License-Identifier: MPL-2.0
import contextlib
import io
import json
import os
import re
import secrets
import subprocess
import tarfile
import time
from pathlib import Path

import build
import pytest
from app.services.studio.package import unpack, pack

from scripts import studio_interop as interop, studio_readback as rb

FIXTURES = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"


def docker(context, *args):
    return subprocess.check_output(
        ["docker", "--context", context, *args], text=True, timeout=120
    ).strip()


@pytest.fixture(scope="session")
def image():
    value = os.environ.get("STUDIO_AASX_TEST_IMAGE")
    if not value:
        pytest.skip("STUDIO_AASX_TEST_IMAGE is not set.")
    return value


def install(context: str, cid: str, package: bytes) -> None:
    buf = io.BytesIO()
    now = int(time.time())
    with tarfile.open(fileobj=buf, mode="w") as tar:
        d = tarfile.TarInfo("studio-data")
        d.type, d.mode = tarfile.DIRTYPE, 0o700
        d.uid = d.gid = 0
        d.uname = d.gname = "root"
        d.mtime = now
        tar.addfile(d)

        f = tarfile.TarInfo("studio-data/reviewed.aasx")
        f.mode, f.size = 0o600, len(package)
        f.uid = f.gid = 0
        f.uname = f.gname = "root"
        f.mtime = now
        tar.addfile(f, io.BytesIO(package))

    subprocess.run(
        ["docker", "--context", context, "cp", "-", f"{cid}:/tmp"],
        input=buf.getvalue(),
        check=True,
        capture_output=True,
        timeout=60,
    )


@contextlib.contextmanager
def receiver(image: str, package: bytes):
    if "DOCKER_HOST" in os.environ:
        raise SystemExit("Unset DOCKER_HOST; use a pinned local context.")
    context = subprocess.check_output(
        ["docker", "context", "show"], text=True, timeout=10
    ).strip()
    if not context:
        raise SystemExit("Empty Docker context.")
    host = subprocess.check_output(
        [
            "docker",
            "context",
            "inspect",
            context,
            "--format",
            "{{.Endpoints.docker.Host}}",
        ],
        text=True,
        timeout=10,
    ).strip()
    if not host.startswith("unix://"):
        raise SystemExit("Use a local Docker context with a Unix socket.")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise SystemExit("Image must be a local sha256:<64 hex> ID.")
    revision = docker(
        context,
        "image",
        "inspect",
        "--format",
        '{{index .Config.Labels "org.opencontainers.image.revision"}}',
        image,
    ).strip()
    if not revision or revision != build.REVISION:
        raise SystemExit(f"Image revision {revision!r} != {build.REVISION!r}")

    data = "/tmp/studio-data"
    name = "studio-synthetic-" + secrets.token_hex(8)
    cid = docker(
        context,
        "create",
        "--pull=never",
        "--name",
        name,
        "--publish",
        "127.0.0.1::5001",
        "--memory=2g",
        "--pids-limit=256",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--label",
        "purpose=supplier-studio-synthetic-check",
        "--entrypoint",
        "dotnet",
        image,
        "AasxServerBlazor.dll",
        "--no-security",
        "--data-path",
        data,
        "--external-blazor",
        "http://localhost:5001",
        "--with-db",
        "--start-index",
        "0",
    ).strip()
    try:
        install(context, cid, package)
        docker(context, "start", cid)
        address = docker(context, "port", cid, "5001/tcp").splitlines()[0].strip()
        if not re.fullmatch(r"127\.0\.0\.1:\d{1,5}", address):
            raise RuntimeError(f"Unexpected binding {address!r}")
        url = "http://" + address
        target = interop.loopback_target(url)
        need = (
            "Servers successfully started",
            "[SQLite] provider: embedded (e_sqlite3), libversion: 3.55.0",
            "Import to DB (1/1): reviewed.aasx",
        )
        deadline = time.monotonic() + 90
        while True:
            state = docker(context, "inspect", "-f", "{{.State.Status}}", cid).strip()
            if state != "running":
                raise RuntimeError(f"container {cid} is {state}")

            log = subprocess.run(
                ["docker", "--context", context, "logs", cid],
                capture_output=True,
                text=True,
                timeout=12,
            )
            text = log.stdout + log.stderr
            for line in text.splitlines():
                low = line.lower()
                if (
                    "error parsing" in low
                    or "error loading" in low
                    or "import" in low
                    and any(w in low for w in ("error", "exception", "fail"))
                ):
                    raise RuntimeError("SQLite startup import failed.")
            code = None
            try:
                code, _ = interop.Receiver(target, authorization=None, timeout=4).json(
                    "/shells"
                )
            except (TimeoutError, OSError):
                pass
            if code == 200 and all(n in text for n in need):
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f"{name} not ready at {url}")
            time.sleep(1)
        docker(context, "exec", cid, "rm", "--", data + "/reviewed.aasx")
        yield target
    finally:
        docker(context, "rm", "-f", cid)


def admin_fixture(original: bytes) -> bytes:
    src, serialization, parts, _ = unpack(original)
    env = json.loads(src)
    env["assetAdministrationShells"][0]["administration"] = {}
    env["submodels"][0]["administration"] = {
        "creator": {
            "type": "ExternalReference",
            "keys": [{"type": "GlobalReference", "value": "urn:example:creator:1"}],
        }
    }
    cds = env["conceptDescriptions"]
    cds[0].pop("administration", None)
    cds[1]["administration"] = {}
    cds[2]["administration"] = {
        "version": "1",
        "revision": "0",
        "templateId": "urn:example:template:1",
    }
    return pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )


def test_admin(image):
    original = (FIXTURES / "one-json.aasx").read_bytes()
    package = admin_fixture(original)
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )
    ids = [(k, r["id"]) for k in interop.ROOTS for r in expected.get(k) or []]
    assert len(ids) == len(set(ids)) == 37
    assert ids == [(k, r["id"]) for k in interop.ROOTS for r in got.get(k) or []]
    for kind in interop.ROOTS:
        for want, have in zip(expected.get(kind) or [], got.get(kind) or []):
            assert ("administration" in want) == ("administration" in have), want["id"]
            assert want.get("administration") == have.get("administration"), want["id"]
    creator = got["submodels"][0]["administration"]["creator"]
    assert creator["keys"][0]["value"] == "urn:example:creator:1"
    cd = got["conceptDescriptions"][2]["administration"]
    assert (cd["version"], cd["revision"], cd["templateId"]) == (
        "1",
        "0",
        "urn:example:template:1",
    )
    assert "administration" not in got["conceptDescriptions"][0]


def test_lists(image):
    src, serialization, parts, _ = unpack((FIXTURES / "five-json.aasx").read_bytes())
    env = json.loads(src)

    def lists(e):
        return {
            (sm["id"], p): x
            for sm in e.get("submodels") or []
            for p, x in interop.elements(sm)
            if x.get("modelType") == "SubmodelElementList"
        }

    found = lists(env)
    marks = next(x for x in found.values() if x.get("idShort") == "Markings")
    marks.pop("orderRelevant", None)
    next(x for (_, p), x in found.items() if x is not marks and ("." in p or "[" in p))[
        "orderRelevant"
    ] = False
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )
    want = lists(expected)
    have = {
        (sm["id"], p): x
        for sm in got.get("submodels") or []
        for p, x in interop.elements(sm)
    }
    fields = (
        "orderRelevant",
        "typeValueListElement",
        "valueTypeListElement",
        "semanticIdListElement",
    )
    for k, w in want.items():
        h = have.get(k)
        assert h is not None and h.get("modelType") == w["modelType"], k
        for f in fields:
            assert (f in w, type(w.get(f)), w.get(f)) == (
                f in h,
                type(h.get(f)),
                h.get(f),
            ), (k, f)
    assert lists(got).keys() == want.keys()

    def seen(f):
        return {w.get(f, "absent") for w in want.values()}

    assert {"absent", False, True} <= seen("orderRelevant")
    assert {"absent", "xs:string"} <= seen("valueTypeListElement")
    assert any(
        w.get("idShort") == "Language" and w.get("valueTypeListElement") == "xs:string"
        for w in want.values()
    )


def test_ranges(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = next(s for s in env["submodels"] if s.get("submodelElements"))
    cases = {
        "PulseRange": (
            "xs:dateTime",
            "2026-03-16T08:30:00+00:00",
            "2026-03-17T08:30:00+00:00",
        ),
        "OffsetRange": (
            "xs:dateTime",
            "2026-03-16T08:30:00Z",
            "2026-03-16T14:00:00+05:30",
        ),
        "DecimalRange": (
            "xs:decimal",
            "-0.000000000000000000000000000001",
            "12345678901234567890.123456789012345678901",
        ),
        "HugeRange": (
            "xs:integer",
            "-9007199254740993",
            "123456789012345678901234567890",
        ),
        "SignedRange": ("xs:integer", "-007", "+0042"),
        "BinaryBounds": ("xs:hexBinary", "000A", "ffFF"),
        "NoMinRange": ("xs:int", None, "10"),
        "NoMaxRange": ("xs:int", "-1", None),
        "OpenRange": ("xs:double", None, None),
        "EmptyRange": ("xs:string", "", None),
        "MissingRange": ("xs:string", None, None),
    }
    assert not {x.get("idShort") for x in sm["submodelElements"]} & cases.keys()
    for name, (vt, lo, hi) in cases.items():
        r = {"modelType": "Range", "idShort": name, "valueType": vt}
        r.update({k: v for k, v in (("min", lo), ("max", hi)) if v is not None})
        sm["submodelElements"].append(r)
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def ranges(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return {
            x["idShort"]: x
            for x in s.get("submodelElements") or []
            if x.get("idShort") in cases
        }

    want, have = ranges(expected), ranges(got)
    assert want.keys() == have.keys() == cases.keys()
    for name in cases:
        assert want[name] == have[name], name
    assert have["EmptyRange"]["min"] == "" and "max" not in have["EmptyRange"]
    assert not {"min", "max"} & (have["MissingRange"].keys() | have["OpenRange"].keys())


def test_properties(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = next(s for s in env["submodels"] if s.get("submodelElements"))
    ext = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": "urn:example:unit:mm"}],
    }
    cases = {
        "HugeProp": ("xs:integer", "-9007199254740993", None),
        "BigProp": ("xs:integer", "123456789012345678901234567890", None),
        "SignedProp": ("xs:integer", "+0042", None),
        "NegLeadProp": ("xs:long", "-007", None),
        "TrueProp": ("xs:boolean", "true", None),
        "OneProp": ("xs:boolean", "1", None),
        "DecimalProp": (
            "xs:decimal",
            "12345678901234567890.123456789012345678901",
            None,
        ),
        "TinyProp": ("xs:decimal", "-0.000000000000000000000000000001", None),
        "OffsetProp": ("xs:dateTime", "2026-03-16T14:00:00+05:30", None),
        "ZuluProp": ("xs:dateTime", "2026-03-16T08:30:00Z", None),
        "DateProp": ("xs:date", "2026-03-16", None),
        "BinaryProp": ("xs:hexBinary", "00aFFf", None),
        "EmptyProp": ("xs:string", "", None),
        "MissingProp": ("xs:string", None, None),
        "AbsentNumProp": ("xs:int", None, None),
        "ValueIdProp": ("xs:string", "mm", ext),
    }
    assert not {x.get("idShort") for x in sm["submodelElements"]} & cases.keys()
    built = {}
    for name, (vt, val, vid) in cases.items():
        p = {"modelType": "Property", "idShort": name, "valueType": vt}
        if val is not None:
            p["value"] = val
        if vid is not None:
            p["valueId"] = vid
        built[name] = p
        sm["submodelElements"].append(dict(p))
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def props(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return {
            x["idShort"]: x
            for x in s.get("submodelElements") or []
            if x.get("idShort") in cases
        }

    want, have = props(expected), props(got)
    assert want.keys() == have.keys() == cases.keys()
    for name in cases:
        assert want[name] == have[name], name
        assert have[name] == built[name], name
    assert have["EmptyProp"]["value"] == ""
    assert "value" not in have["MissingProp"]
    assert "value" not in have["AbsentNumProp"]
    assert have["OneProp"]["value"] == "1"
    assert have["ValueIdProp"]["valueId"] == ext


def test_translations(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = next(s for s in env["submodels"] if s.get("submodelElements"))
    ext = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": "urn:example:term:color"}],
    }

    def translations(*p):
        return [{"language": a, "text": t} for a, t in p]

    cases = {
        "NoValueMlp": (None, None),
        "NoValueIdMlp": (None, ext),
        "EmptyMlp": (translations(("en", "")), None),
        "OrderedMlp": (
            translations(
                ("fr", "Température"),
                ("zh", "温度"),
                ("ar", "درجة الحرارة"),
                ("de", "  Maß\tGröße  "),
                ("en", ""),
            ),
            None,
        ),
        "AccentMlp": (
            translations(
                ("el", "Θερμοκρασία ά"),
                ("vi", "Nhiệt độ"),
                ("ru", "Ёмкость"),
                ("es", "e\u0301ñ"),
            ),
            None,
        ),
    }
    assert not {x.get("idShort") for x in sm["submodelElements"]} & cases.keys()
    built = {}
    for name, (val, vid) in cases.items():
        p = {"modelType": "MultiLanguageProperty", "idShort": name}
        if val is not None:
            p["value"] = val
        if vid is not None:
            p["valueId"] = vid
        built[name] = p
        sm["submodelElements"].append(json.loads(json.dumps(p)))
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def mlps(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return {
            x["idShort"]: x
            for x in s.get("submodelElements") or []
            if x.get("idShort") in cases
        }

    want, have = mlps(expected), mlps(got)
    assert want.keys() == have.keys() == cases.keys()
    for name in cases:
        assert want[name] == have[name], name
        assert have[name] == built[name], name
    assert "value" not in have["NoValueMlp"]
    assert "value" not in have["NoValueIdMlp"]
    assert have["NoValueIdMlp"]["valueId"] == ext
    assert have["EmptyMlp"]["value"] == [{"language": "en", "text": ""}]
    assert [x["language"] for x in have["OrderedMlp"]["value"]] == [
        "fr",
        "zh",
        "ar",
        "de",
        "en",
    ]
    assert have["OrderedMlp"]["value"][3]["text"] == "  Maß\tGröße  "
    assert have["OrderedMlp"]["value"][4]["text"] == ""
    assert have["AccentMlp"]["value"][3]["text"] == "e\u0301ñ"


def test_media(image):
    import base64
    import socket
    from unittest import mock

    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = next(s for s in env["submodels"] if s.get("submodelElements"))
    url = "https://example.invalid/manual.pdf"
    raw = bytes(range(256)) + b"\x00a\x00\x00b\x00"
    b64 = base64.b64encode(raw).decode("ascii")
    cases = {
        "EmptyUntypedFile": ("File", "", None),
        "EmptyUntypedBlob": ("Blob", "", None),
        "BareFile": ("File", None, None),
        "BareBlob": ("Blob", None, None),
        "UntypedFile": ("File", "docs/manual.pdf", None),
        "UntypedBlob": ("Blob", b64, None),
        "NoValueFile": ("File", None, "application/vnd.example.none"),
        "EmptyFile": ("File", "", "text/plain; charset=utf-8"),
        "UrlFile": ("File", url, "application/pdf"),
        "NoValueBlob": ("Blob", None, "application/octet-stream"),
        "EmptyBlob": ("Blob", "", "image/png"),
        "BytesBlob": ("Blob", b64, "application/x-raw; v=1"),
    }
    assert not {x.get("idShort") for x in sm["submodelElements"]} & cases.keys()
    built = {}
    for name, (kind, val, ctype) in cases.items():
        p = {"modelType": kind, "idShort": name}
        if ctype is not None:
            p["contentType"] = ctype
        if val is not None:
            p["value"] = val
        built[name] = p
        sm["submodelElements"].append(json.loads(json.dumps(p)))
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )

    lookups = []
    real = socket.getaddrinfo

    def spy(host, *a, **k):
        lookups.append(str(host))
        return real(host, *a, **k)

    with mock.patch("socket.getaddrinfo", spy):
        expected = rb.read_product(package, "aasx", "3.1").environment
        with receiver(image, package) as target:
            got = rb.retrieve(
                rb.Repository(target, authorization=None, timeout=90), expected
            )
    assert not [h for h in lookups if "example.invalid" in h], lookups

    def media(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return {
            x["idShort"]: x
            for x in s.get("submodelElements") or []
            if x.get("idShort") in cases
        }

    want, have = media(expected), media(got)
    assert want.keys() == have.keys() == cases.keys()
    for name, (kind, _, ctype) in cases.items():
        assert want[name] == have[name], name
        assert have[name] == built[name], name
        assert have[name]["modelType"] == kind, name
        assert have[name].get("contentType") == ctype, name
    assert "value" not in have["NoValueFile"]
    assert "value" not in have["NoValueBlob"]
    assert have["EmptyFile"]["value"] == ""
    assert have["EmptyBlob"]["value"] == ""
    assert base64.b64decode(have["EmptyBlob"]["value"], validate=True) == b""
    assert have["UrlFile"]["value"] == url
    data = base64.b64decode(have["BytesBlob"]["value"], validate=True)
    assert data == raw
    assert data[:256] == bytes(range(256))
    assert data.count(b"\x00") == 5
    for name in ("BareFile", "BareBlob", "UntypedFile", "UntypedBlob"):
        assert "contentType" not in want[name], name
        assert "contentType" not in have[name], name
    assert "value" not in have["BareFile"]
    assert "value" not in have["BareBlob"]
    assert have["UntypedFile"]["value"] == "docs/manual.pdf"
    assert base64.b64decode(have["UntypedBlob"]["value"], validate=True) == raw


def test_element_semantics(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = next(s for s in env["submodels"] if s.get("submodelElements"))
    iri = "urn:Example:Sem:Length#1"
    ext = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": iri}],
    }
    cd = {
        "type": "ModelReference",
        "keys": [{"type": "ConceptDescription", "value": iri}],
    }
    nested = {
        "type": "ModelReference",
        "referredSemanticId": ext,
        "keys": [
            {"type": "Submodel", "value": sm["id"]},
            {"type": "Property", "value": "NoSemProp"},
        ],
    }
    cases = {
        "NoSemProp": {},
        "ExtSemProp": {"semanticId": ext},
        "CdSemProp": {"semanticId": cd},
        "NestedSemProp": {"semanticId": nested},
        "SupplSemProp": {"semanticId": cd, "supplementalSemanticIds": [nested, ext]},
    }
    assert not {x.get("idShort") for x in sm["submodelElements"]} & cases.keys()
    built = {}
    for name, extra in cases.items():
        p = {"modelType": "Property", "idShort": name, "valueType": "xs:string"}
        p.update(json.loads(json.dumps(extra)))
        built[name] = p
        sm["submodelElements"].append(json.loads(json.dumps(p)))
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def props(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return {
            x["idShort"]: x
            for x in s.get("submodelElements") or []
            if x.get("idShort") in cases
        }

    want, have = props(expected), props(got)
    assert want.keys() == have.keys() == cases.keys()
    for name in cases:
        assert want[name] == have[name], name
        assert have[name] == built[name], name
    assert "semanticId" not in have["NoSemProp"]
    assert "supplementalSemanticIds" not in have["NoSemProp"]
    assert have["ExtSemProp"]["semanticId"]["keys"][0]["value"] == iri
    assert have["CdSemProp"]["semanticId"]["keys"][0]["value"] == iri
    assert [k["type"] for k in have["NestedSemProp"]["semanticId"]["keys"]] == [
        "Submodel",
        "Property",
    ]
    assert have["NestedSemProp"]["semanticId"]["referredSemanticId"] == ext
    assert have["SupplSemProp"]["supplementalSemanticIds"] == [nested, ext]


def test_submodel_semantics(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    cds = env.get("conceptDescriptions") or []
    assert cds and env["submodels"] and env["assetAdministrationShells"]
    iri = cds[0]["id"]
    cd = {
        "type": "ModelReference",
        "keys": [{"type": "ConceptDescription", "value": iri}],
    }
    ext = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": iri}],
    }
    sm = env["submodels"][0]
    sm["semanticId"] = json.loads(json.dumps(cd))
    ids = [f"urn:example:aasx-sm-test:sm:{i}" for i in range(3)]
    nested = {
        "type": "ModelReference",
        "referredSemanticId": ext,
        "keys": [
            {"type": "Submodel", "value": ids[0]},
            {"type": "Property", "value": "P"},
        ],
    }

    def sem(s):
        return {k: s[k] for k in ("semanticId", "supplementalSemanticIds") if k in s}

    cases = {sm["id"]: json.loads(json.dumps(sem(sm)))}
    shell = env["assetAdministrationShells"][0]
    extras = (
        {"semanticId": ext},
        {"semanticId": nested, "supplementalSemanticIds": [ext, cd]},
        {},
    )
    for i, extra in enumerate(extras):
        sid = ids[i]
        assert sid not in cases
        s = {"modelType": "Submodel", "id": sid, "idShort": f"Sm{i}"}
        s.update(json.loads(json.dumps(extra)))
        if i == 0:
            s["submodelElements"] = [
                {"modelType": "Property", "idShort": "P", "valueType": "xs:string"}
            ]
        env["submodels"].append(s)
        shell.setdefault("submodels", []).append(
            {"type": "ModelReference", "keys": [{"type": "Submodel", "value": sid}]}
        )
        cases[sid] = json.loads(json.dumps(extra))
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def sems(e):
        return {s["id"]: sem(s) for s in e.get("submodels") or [] if s["id"] in cases}

    want, have = sems(expected), sems(got)
    assert want.keys() == have.keys() == cases.keys()
    for sid in cases:
        assert want[sid] == have[sid] == cases[sid], sid
    assert have[sm["id"]]["semanticId"] == cd
    assert have[ids[0]] == {"semanticId": ext}
    assert have[ids[1]]["semanticId"]["referredSemanticId"] == ext
    assert [k["type"] for k in have[ids[1]]["semanticId"]["keys"]] == [
        "Submodel",
        "Property",
    ]
    assert have[ids[1]]["supplementalSemanticIds"] == [ext, cd]
    assert "semanticId" not in have[ids[2]]
    assert "supplementalSemanticIds" not in have[ids[2]]


def test_child_order(image):
    # P402 fixture as base; its first submodel's elements are replaced.
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = env["submodels"][0]

    def prop(v=None, name=None, t="xs:string"):
        p = {"modelType": "Property", "valueType": t}
        if name:
            p["idShort"] = name
        if v is not None:
            p["value"] = v
        return p

    items = ["delta", "alpha", None, "delta", "beta", None, None, "alpha"]
    sm["submodelElements"] = [
        prop("z", "Zulu"),
        prop(None, "alpha", "xs:int"),
        {
            "modelType": "SubmodelElementCollection",
            "idShort": "Mike",
            "value": [
                prop("1", "yank"),
                {"modelType": "SubmodelElementCollection", "idShort": "echo"},
                prop(None, "Bravo", "xs:boolean"),
                {
                    "modelType": "SubmodelElementList",
                    "idShort": "Charlie",
                    "orderRelevant": True,
                    "typeValueListElement": "Property",
                    "valueTypeListElement": "xs:string",
                    "value": [prop(v) for v in items],
                },
                prop("a", "Able"),
            ],
        },
        {
            "modelType": "Entity",
            "idShort": "Golf",
            "entityType": "SelfManagedEntity",
            "globalAssetId": "urn:example:qualify:golf",
            "statements": [prop("s", "zz"), prop(None, "aa"), prop("m", "Mm")],
        },
        prop("1.5", "Echo", "xs:double"),
    ]
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def walk(xs, path=()):
        out = []
        for i, x in enumerate(xs or []):
            p, t = path + (i,), x.get("modelType")
            out.append(
                (
                    p,
                    t,
                    x.get("idShort"),
                    x.get("valueType"),
                    x.get("value", "<absent>") if t == "Property" else None,
                )
            )
            if t == "Entity":
                out += walk(x.get("statements"), p)
            elif t in ("SubmodelElementCollection", "SubmodelElementList"):
                out += walk(x.get("value"), p)
        return out

    def seq(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return walk(s.get("submodelElements"))

    want = walk(sm["submodelElements"])
    assert [t[4] for t in want if len(t[0]) == 3 and t[0][:2] == (2, 3)] == [
        "<absent>" if v is None else v for v in items
    ]
    assert seq(expected) == want
    assert seq(got) == want


def test_absent_children(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    assert env["submodels"] and env["assetAdministrationShells"]
    sm = env["submodels"][0]
    shell = env["assetAdministrationShells"][0]
    elements = sm.setdefault("submodelElements", [])
    sid = "urn:example:aasx-absent-test:sm:0"
    assert sid not in {s["id"] for s in env["submodels"]}
    first = {
        "type": "ModelReference",
        "keys": [{"type": "Submodel", "value": sm["id"]}],
    }
    second = {
        "type": "ModelReference",
        "keys": [
            {"type": "Submodel", "value": sm["id"]},
            {"type": "SubmodelElementCollection", "value": "AbsentColl"},
        ],
    }
    absent = {
        "AbsentColl": ("value",),
        "AbsentList": ("value",),
        "AbsentEntity": ("statements",),
        "AbsentOp": ("inputVariables", "outputVariables", "inoutputVariables"),
        "AbsentRel": ("annotations",),
    }
    assert not {e.get("idShort") for e in elements} & absent.keys()
    new = [
        {"modelType": "SubmodelElementCollection", "idShort": "AbsentColl"},
        {
            "modelType": "SubmodelElementList",
            "idShort": "AbsentList",
            "typeValueListElement": "Property",
            "valueTypeListElement": "xs:string",
        },
        {
            "modelType": "Entity",
            "idShort": "AbsentEntity",
            "entityType": "CoManagedEntity",
        },
        {"modelType": "Operation", "idShort": "AbsentOp"},
        {
            "modelType": "AnnotatedRelationshipElement",
            "idShort": "AbsentRel",
            "first": first,
            "second": second,
        },
    ]
    elements.extend(json.loads(json.dumps(new)))
    env["submodels"].append({"modelType": "Submodel", "id": sid, "idShort": "AbsentSm"})
    shell.setdefault("submodels", []).append(
        {"type": "ModelReference", "keys": [{"type": "Submodel", "value": sid}]}
    )
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def view(e):
        subs = {s["id"]: s for s in e.get("submodels") or []}
        assert sm["id"] in subs and sid in subs
        els = {
            x.get("idShort"): x for x in subs[sm["id"]].get("submodelElements") or []
        }
        assert absent.keys() <= els.keys()
        return subs[sid], els

    for e in (expected, got):
        extra, els = view(e)
        assert "submodelElements" not in extra
        for name, keys in absent.items():
            for k in keys:
                assert k not in els[name], (name, k)
        assert els["AbsentColl"]["modelType"] == "SubmodelElementCollection"
        assert els["AbsentList"]["typeValueListElement"] == "Property"
        assert els["AbsentList"]["valueTypeListElement"] == "xs:string"
        assert els["AbsentEntity"]["entityType"] == "CoManagedEntity"
        assert els["AbsentOp"]["modelType"] == "Operation"
        assert els["AbsentRel"]["first"] == first
        assert els["AbsentRel"]["second"] == second


CASES = [
    (n, f, r, v)
    for n, r, v in (("one", 37, 2), ("five", 136, 3))
    for f in ("json", "xml")
]


@pytest.mark.parametrize(("name", "fmt", "records", "files"), CASES)
def test_p402_read_back_exact(image, monkeypatch, name, fmt, records, files):
    reference = (FIXTURES / f"{name}-{fmt}.aasx").read_bytes()
    order = (FIXTURES / f"{fmt}.request.json").read_bytes()
    inspected, real = [], rb.inspect_receipt

    def spy(data, *args, **kwargs):
        receipt = real(data, *args, **kwargs)
        reader = receipt.get("reader") if isinstance(receipt, dict) else None
        status = reader.get("status") if isinstance(reader, dict) else None
        inspected.append((data == reference, status))
        return receipt

    monkeypatch.setattr(rb, "inspect_receipt", spy)
    with receiver(image, reference) as target:
        report, rebuilt = rb.read_back(
            rb.Repository(target, authorization=None, timeout=90), reference, order
        )

    same = rebuilt is not None and rebuilt == reference
    assert same, "returned bytes differ from reference"
    assert inspected == [(True, "passed"), (True, "passed")]
    assert report["passed"] is True
    assert report["rawExact"] is True
    assert report["restoredExact"] is True
    assert report["rawExactRecords"] == records
    assert report["restoredExactRecords"] == records
    assert report["records"] == records
    assert report["verifiedFiles"] == files
    assert report["restoredQualifierDefaults"] == 0
    assert report["movedFiles"] == 0
    assert report["alignedNamedArrays"] == 0
    assert "reason" not in report
    assert report["referenceSha256"] == rb.digest(reference)
    assert report["orderSha256"] == rb.digest(order)
    assert report["rebuiltSha256"] == report["referenceSha256"]


def test_entity_ids(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    sm = env["submodels"][0]
    U, C = "urn:example:qualify:entity", "urn:example:qualify:child"

    def prop(v, name):
        return {
            "modelType": "Property",
            "idShort": name,
            "valueType": "xs:string",
            "value": v,
        }

    def ent(name, kind, stmts=(), gid=None, spec=()):
        e = {"modelType": "Entity", "idShort": name, "entityType": kind}
        if gid:
            e["globalAssetId"] = gid
        if spec:
            e["specificAssetIds"] = [{"name": n, "value": v} for n, v in spec]
        if stmts:
            e["statements"] = list(stmts)
        return e

    sm["submodelElements"] = [
        ent("CoMan", "CoManagedEntity", [prop("c", "Cp")]),
        ent("UrnEnt", "SelfManagedEntity", gid=U),
        ent("SpecEnt", "SelfManagedEntity", spec=[("serialNumber", "SN-42")]),
        ent(
            "Parent",
            "CoManagedEntity",
            [
                prop("p", "Pp"),
                ent("Child", "SelfManagedEntity", [prop("k", "Kp")], gid=C),
            ],
        ),
    ]
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def walk(xs, path=()):
        out = []
        for i, x in enumerate(xs or []):
            p, t = path + (i,), x.get("modelType")
            if t == "Entity":
                out.append(
                    (
                        p,
                        t,
                        x.get("idShort"),
                        x.get("entityType"),
                        x.get("globalAssetId", "<absent>"),
                        [
                            (s.get("name"), s.get("value"))
                            for s in x.get("specificAssetIds") or []
                        ],
                    )
                )
                out += walk(x.get("statements"), p)
            else:
                out.append(
                    (
                        p,
                        t,
                        x.get("idShort"),
                        x.get("valueType"),
                        x.get("value", "<absent>"),
                    )
                )
        return out

    def seq(e):
        s = next(s for s in e.get("submodels") or [] if s["id"] == sm["id"])
        return walk(s.get("submodelElements"))

    want = walk(sm["submodelElements"])
    assert [w[4] for w in want if w[1] == "Entity"] == [
        "<absent>",
        U,
        "<absent>",
        "<absent>",
        C,
    ]
    assert [w[5] for w in want if w[2] == "SpecEnt"] == [[("serialNumber", "SN-42")]]
    assert [w[2] for w in want if len(w[0]) > 1] == ["Cp", "Pp", "Child", "Kp"]
    assert seq(expected) == want
    assert seq(got) == want


def test_submodel_kind(image):
    src, serialization, parts, _ = unpack((FIXTURES / "one-json.aasx").read_bytes())
    env = json.loads(src)
    shell = env["assetAdministrationShells"][0]
    sm = env["submodels"][0]
    sm["kind"] = "Instance"
    cases = {sm["id"]: "Instance"}
    ids = [f"urn:example:aasx-sm-test:kind:{i}" for i in range(2)]
    for i, kind in enumerate((None, "Template")):
        sid = ids[i]
        assert sid not in cases
        s = {"modelType": "Submodel", "id": sid, "idShort": f"Kind{i}"}
        if kind is not None:
            s["kind"] = kind
        env["submodels"].append(s)
        shell.setdefault("submodels", []).append(
            {"type": "ModelReference", "keys": [{"type": "Submodel", "value": sid}]}
        )
        cases[sid] = kind
    package = pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )

    def subs(e):
        return {s["id"]: s for s in e.get("submodels") or [] if s["id"] in cases}

    want, have = subs(expected), subs(got)
    assert want.keys() == have.keys() == cases.keys()
    for sid, kind in cases.items():
        for side in (want, have):
            s = side[sid]
            if kind is None:
                assert "kind" not in s, (sid, s.get("kind"))
            else:
                assert "kind" in s, sid
                assert isinstance(s["kind"], str)
                assert s["kind"] == kind, (sid, s["kind"])
