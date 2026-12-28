# SPDX-License-Identifier: MPL-2.0
"""Real read-only CLI tests against a pytest-controlled loopback receiver."""

import base64
import copy
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from scripts import studio_interop as interop
from scripts import studio_readback as rb
from scripts.studio_benchmark import Service, basic_request

TEMP_LOGO = "/tmp/basyx-temp100/1d49440f-26ea-4cb0-a763-fab94818fdee.svg"
JSON = ["application/json"]


@pytest.fixture(scope="module")
def reviewed(request):
    fmt = getattr(request, "param", "aasx-json")
    return interop.reviewed_package(Service(), 20261218, fmt)


@pytest.fixture
def server(reviewed, tmp_path):
    env = copy.deepcopy(reviewed["environment"])
    parts = {part["path"]: part for part in reviewed["files"]}
    listing = list(interop._routes(env))
    records = {
        (k, r["id"]): r for k, v in env.items() if isinstance(v, list) for r in v
    }
    routes, seen, attachment = {}, [], None

    for kind, ident, route in listing:
        if kind != "submodels":
            continue
        for path, element in interop.elements(records[kind, ident]):
            if element.get("modelType") != "File":
                continue
            part = parts.get(element.get("value"))
            if part is None:
                continue
            attachment = (
                f"{route}/submodel-elements/"
                f"{urllib.parse.quote(path, safe='')}/attachment"
            )
            routes[attachment] = (200, [part["media"]], base64.b64decode(part["data"]))
            element["value"] = TEMP_LOGO
    assert attachment, "the reviewed product has no logo attachment"
    for kind, ident, route in listing:
        routes[route] = (200, JSON, json.dumps(records[kind, ident]).encode())

    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # only do_GET exists; other methods get 501

        def do_GET(self):
            seen.append(self.path)
            status, types, body = routes.get(self.path, (404, JSON, b"{}"))
            self.send_response(status)
            for value in types:
                self.send_header("Content-Type", value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
    thread.start()

    order = tmp_path / "order.json"
    order.write_text(json.dumps(basic_request(reviewed["format"])))
    reference = tmp_path / "reviewed.aasx"
    reference.write_bytes(reviewed["package"])
    out = tmp_path / "out.aasx"
    try:
        yield SimpleNamespace(
            routes=routes,
            seen=seen,
            args=[
                "--url",
                f"http://127.0.0.1:{httpd.server_port}",
                "--order",
                str(order),
                "--reference",
                str(reference),
                "--out",
                str(out),
            ],
            attachment=attachment,
            out=out,
        )
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _run(server, capsys, args=None):
    code = rb.main(args or server.args)
    cap = capsys.readouterr()
    return code, json.loads(cap.out), cap.out + cap.err


def _attachment(server):
    return next(p for p in server.routes if p.endswith("/attachment"))


def _patch(server, change):
    for path, (status, types, body) in list(server.routes.items()):
        if types == JSON:
            record = json.loads(body)
            if change(record):
                server.routes[path] = (200, JSON, json.dumps(record).encode())
                return
    raise AssertionError("no record patched")


def _files(record):
    if "submodelElements" not in record:
        return []
    return [e for _, e in interop.elements(record)]


def test_success_exact_once_no_temp(server, reviewed, tmp_path, capsys):
    code, doc, text = _run(server, capsys)
    rep = doc["report"]
    assert code == 0 and doc["status"] == "passed" and rep["passed"]
    assert rep["restoredExact"] and not rep["rawExact"]
    assert rep["bareUuidFiles"] == 0
    assert rep["movedFiles"] == rep["verifiedFiles"] == 1
    assert (tmp_path / "out.aasx").read_bytes() == reviewed["package"]
    assert sorted(server.seen) == sorted(server.routes)
    assert len(server.seen) == len(set(server.seen))
    assert "basyx-temp" not in text and TEMP_LOGO not in text
    assert not any("tmp" in p for p in server.seen)


def test_rerun_no_clobber(server, reviewed, tmp_path, capsys):
    assert _run(server, capsys)[0] == 0
    before = len(server.seen)
    code, doc, _ = _run(server, capsys)
    assert code == 2 and doc["status"] != "passed"
    assert len(server.seen) == before
    assert (tmp_path / "out.aasx").read_bytes() == reviewed["package"]


def _swap(record):
    els = record.get("submodelElements") or []
    named = [i for i, e in enumerate(els) if e.get("idShort")]
    if len(named) < 2:
        return False
    i, j = named[:2]
    els[i], els[j] = els[j], els[i]
    return True


@pytest.mark.parametrize("reviewed", ["aasx-xml", "aasx-json"], indirect=True)
def test_swapped_named_elements(server, reviewed, capsys):
    _patch(server, _swap)
    code, doc, _ = _run(server, capsys)
    rep = doc.get("report") or {}
    if reviewed["format"] == "aasx-json":
        assert code == 1 and not server.out.exists()
        assert rep.get("alignedNamedArrays", 0) == 0
        return
    assert code == 0 and rep["alignedNamedArrays"] == 1
    assert not rep["rawExact"] and rep["restoredExact"]
    assert server.out.read_bytes() == reviewed["package"]


def _corrupt(field):
    def change(record):
        for e in _files(record):
            if e.get("modelType") != "File" and field in e:
                e[field] = (
                    {
                        "type": "ExternalReference",
                        "keys": [{"type": "GlobalReference", "value": "urn:x"}],
                    }
                    if field == "semanticId"
                    else [{"language": "en", "text": "corrupt"}]
                )
                return True
        return False

    return change


@pytest.mark.parametrize("reviewed", ["aasx-xml"], indirect=True)
@pytest.mark.parametrize("field", ["semanticId", "description"])
def test_xml_corrupt_refused(server, reviewed, field, capsys):
    _patch(server, _corrupt(field))
    code, _, _ = _run(server, capsys)
    assert code == 1 and not server.out.exists()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m, b: (200, ["text/plain"], b),
        lambda m, b: (200, [m, m], b),
        lambda m, b: (200, [], b),
        lambda m, b: (404, JSON, b"{}"),
        lambda m, b: (302, JSON, b""),
        lambda m, b: (200, [m], b + b"x"),
    ],
)
def test_attachment_rejected(server, tmp_path, capsys, mutate):
    key = _attachment(server)
    _, (media,), body = server.routes[key]
    server.routes[key] = mutate(media, body)
    code, doc, _ = _run(server, capsys)
    assert code in (1, 2) and doc["status"] != "passed"
    assert not (tmp_path / "out.aasx").exists()


def _wrong_id(r):
    r["id"] += "-x"
    return True


def _changed_value(r):
    for e in _files(r):
        if e.get("modelType") == "Property" and isinstance(e.get("value"), str):
            e["value"] += "x"
            return True


def _missing(server):
    del server.routes[next(p for p, v in server.routes.items() if v[1] == JSON)]


@pytest.mark.parametrize(
    "case,codes",
    [
        (lambda s: _patch(s, _wrong_id), (1, 2)),
        (_missing, (2,)),
        (lambda s: _patch(s, _changed_value), (1,)),
    ],
)
def test_record_rejected(server, tmp_path, capsys, case, codes):
    case(server)
    code, doc, _ = _run(server, capsys)
    assert code in codes and doc["status"] != "passed"
    assert not (tmp_path / "out.aasx").exists()


def test_wrong_order_before_network(server, tmp_path, capsys):
    (tmp_path / "order.json").write_text(json.dumps(basic_request("aasx-xml")))
    assert _run(server, capsys)[0] == 2 and server.seen == []


def test_remote_refused_quietly(server, capsys):
    args = list(server.args)
    args[1] = "http://10.1.2.3:8081"
    code, doc, text = _run(server, capsys, args)
    assert code == 2 and doc["status"] == "refused" and server.seen == []
    assert "10.1.2.3" not in text and "Traceback" not in text


def test_untrusted_url_not_fetched(server, capsys):
    url = server.args[1] + "/untrusted"

    def poison(r):
        for e in _files(r):
            if e.get("value") == TEMP_LOGO:
                e["value"] = url
                return True

    _patch(server, poison)
    assert _run(server, capsys)[0] in (1, 2)
    assert "/untrusted" not in server.seen and not server.out.exists()


def _leftovers(server):
    return list(server.out.parent.glob(".partial-*"))


def test_refuses_existing_symlink_before_requests(server, capsys, tmp_path):
    target = tmp_path / "target.aasx"
    target.write_bytes(b"keep")
    server.out.symlink_to(target)
    code, _, text = _run(server, capsys)
    assert code == 2 and "refused" in text
    assert server.seen == [] and target.read_bytes() == b"keep"


def test_refuses_broken_symlink_before_requests(server, capsys):
    server.out.symlink_to(server.out.parent / "missing.aasx")
    code, _, text = _run(server, capsys)
    assert code == 2 and "refused" in text
    assert server.seen == [] and not server.out.exists()


def test_late_race_no_clobber_no_partial(server, capsys, monkeypatch):
    real_link = rb.os.link

    def racing_link(src, dst):
        server.out.write_bytes(b"other")
        return real_link(src, dst)

    monkeypatch.setattr(rb.os, "link", racing_link)
    code, _, text = _run(server, capsys)
    assert code == 2 and "already exists" in text
    assert server.out.read_bytes() == b"other"
    assert _leftovers(server) == []


def test_fsync_failure_leaves_no_file(server, capsys, monkeypatch):
    def boom(fd):
        raise OSError("fsync failed")

    monkeypatch.setattr(rb.os, "fsync", boom)
    code, _, text = _run(server, capsys)
    assert code == 2 and "could not be written" in text
    assert not server.out.exists() and _leftovers(server) == []


def test_help_exits_zero(capsys):
    assert rb.main(["--help"]) == 0


def test_invalid_args_do_not_leak_values(capsys):
    secret = "s3cr3t-token-value"
    assert rb.main(["--url", secret, "--bogus", secret]) == 2
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err


def test_repository_refuses_non_get_before_network(server):
    url = server.args[server.args.index("--url") + 1]
    target = rb.interop.loopback_target(url)
    repo = rb.Repository(target, authorization=None, timeout=5)
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        with pytest.raises(rb.StudioError):
            repo.request(method, "/shells")
    assert server.seen == []


def test_tempfile_oserror_fixed_code(server, capsys, monkeypatch):
    def boom(*a, **k):
        raise OSError("SECRET /private/tmp/x")

    monkeypatch.setattr(rb.tempfile, "NamedTemporaryFile", boom)
    code, _, text = _run(server, capsys)
    assert code == 2 and "SECRET" not in text
    assert not server.out.exists() and _leftovers(server) == []


@pytest.mark.parametrize("exc", [OverflowError, MemoryError])
def test_read_back_internal_error_fixed_code(server, capsys, monkeypatch, exc):
    def boom(*a, **k):
        raise exc("SECRET token=abc")

    monkeypatch.setattr(rb, "read_back", boom)
    code, _, text = _run(server, capsys)
    assert code == 2 and "SECRET" not in text and "token" not in text
    assert not server.out.exists() and _leftovers(server) == []


BARE = TEMP_LOGO.rsplit("/", 1)[1]
UUID = BARE.rsplit(".", 1)[0]


@pytest.fixture
def direct(server, monkeypatch, capsys):
    got, real = {}, rb.read_back

    def spy(receiver, reference, order, **kw):
        got["args"] = (receiver, reference, order)
        return real(receiver, reference, order, **kw)

    monkeypatch.setattr(rb, "read_back", spy)
    assert _run(server, capsys)[0] == 0
    monkeypatch.setattr(rb, "read_back", real)
    server.seen.clear()
    return lambda **kw: real(*got["args"], **kw)


def _bare(server, value):
    def change(r):
        for e in _files(r):
            if e.get("modelType") == "File" and e.get("value") == TEMP_LOGO:
                e["value"] = value
                return True

    _patch(server, change)


def test_mongo_bare_opt_in(server, reviewed, direct):
    _bare(server, BARE)
    rep, rebuilt = direct(mongodb_files=True)
    assert rep["passed"] and rep["restoredExact"] and not rep["rawExact"]
    assert rep["bareUuidFiles"] == rep["movedFiles"] == rep["verifiedFiles"] == 1
    assert rebuilt == reviewed["package"]
    assert server.attachment in server.seen
    assert BARE not in json.dumps(rep)


def test_mongo_bare_default_rejected(server, direct):
    _bare(server, BARE)
    with pytest.raises(rb.ReadbackError):
        direct()
    with pytest.raises(rb.ReadbackError):
        direct(mongodb_files=False)


@pytest.mark.parametrize(
    "value",
    [
        f"/tmp/x/{BARE}",
        f"mongo/{BARE}",
        f"./{BARE}",
        f".{BARE}",
        f"{UUID}.png",
        f"{UUID}.SVG",
        f"{UUID}.svg.svg",
        UUID,
        f"{UUID.upper()}.svg",
        f"{UUID[:19]}c{UUID[20:]}.svg",
        f"{UUID[:14]}1{UUID[15:]}.svg",
        f"{UUID}x.svg",
    ],
)
def test_mongo_bare_refused(server, direct, value):
    _bare(server, value)
    with pytest.raises(rb.ReadbackError):
        direct(mongodb_files=True)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m, b: (200, [m], b + b"x"),
        lambda m, b: (200, [m], b[:-1]),
        lambda m, b: (200, ["text/plain"], b),
        lambda m, b: (200, ["image/png"], b),
    ],
)
def test_mongo_bare_attachment_refused(server, direct, mutate):
    _bare(server, BARE)
    _, (media,), body = server.routes[server.attachment]
    server.routes[server.attachment] = mutate(media, body)
    with pytest.raises(rb.ReadbackError):
        direct(mongodb_files=True)


def test_explicit_blob_extent_is_sent_only_on_submodel_gets(server, reviewed, capsys):
    requested = set()
    for path in list(server.routes):
        if path.startswith("/submodels/") and path.count("/") == 2:
            extended = path + "?extent=withBlobValue"
            server.routes[extended] = server.routes.pop(path)
            requested.add(extended)
    assert requested
    code, result, _ = _run(server, capsys, [*server.args, "--with-blob-values"])
    assert code == 0 and result["status"] == "passed"
    assert server.out.read_bytes() == reviewed["package"]
    assert {route for route in server.seen if "?" in route} == requested
    assert all(server.seen.count(route) == 1 for route in requested)


def test_refused_blob_extent_has_no_fallback_to_an_incomplete_get(server, capsys):
    code, _, _ = _run(server, capsys, [*server.args, "--with-blob-values"])
    assert code != 0 and not server.out.exists()
    calls = [s for s in server.seen if s.startswith("/submodels/")]
    assert len(calls) == 1 and calls[0].endswith("?extent=withBlobValue")
