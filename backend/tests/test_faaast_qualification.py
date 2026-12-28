# SPDX-License-Identifier: MPL-2.0
"""The opt-in receiver lab must reject an incomplete or changed exchange."""

import base64
import copy
import json

import pytest
from app.services.studio import handoff
from app.services.studio.delivery import review
from scripts import studio_interop as interop
from scripts import studio_readback as rb

from . import faaast_lab as lab
from . import faaast_probe as probe
from . import studio_pilot as pilot
from .pilot_reference import reference


def delivery(case, *, change_order=False):
    body = pilot.build(case) | {"writerProfile": pilot.WRITER}
    if change_order:
        rule = body["buyer"]["guides"][0]["rules"][0]
        rule["operator"] = "oneOf"
        rule["values"].append("P402-0008")
    report, data = review(body, set())
    assert report["ready"] and data
    signed = body | {
        "expectedSha256": report["sha256"],
        "expectedBuyerSha256": report["buyerSha256"],
    }
    return data, handoff.deliver(signed, set())["data"]


def download(folder, case, *, change_order=False):
    package, archive = delivery(case, change_order=change_order)
    (folder / f"{case.name}.request.json").write_bytes(case.original())
    (folder / f"{case.name}.aasx").write_bytes(package)
    (folder / f"{case.name}.buyer.zip").write_bytes(
        base64.b64decode(archive, validate=True)
    )
    return package


@pytest.mark.parametrize("case", pilot.CASES, ids=lambda c: c.name)
def test_pinned_download_and_generated_file_match(case, tmp_path):
    data = download(tmp_path, case)
    assert reference(case, tmp_path) == reference(case) == (data, case.original())


@pytest.mark.parametrize("extension", ["request.json", "aasx", "buyer.zip"])
def test_other_download_is_refused(tmp_path, extension):
    first, other = pilot.CASES[0], pilot.CASES[6]
    for case in (first, other):
        download(tmp_path, case)
    (tmp_path / f"{first.name}.{extension}").write_bytes(
        (tmp_path / f"{other.name}.{extension}").read_bytes()
    )
    with pytest.raises(ValueError):
        reference(first, tmp_path)


def test_same_product_valid_alternate_enclosed_order_is_refused(tmp_path):
    case = pilot.CASES[0]
    assert download(tmp_path, case, change_order=True) == reference(case)[0]
    with pytest.raises(ValueError, match="order"):
        reference(case, tmp_path)


class Records(rb.Repository):
    """Serve the actual product, with named changes made explicitly by each test."""

    def __init__(self, data):
        product = rb.read_product(data, "aasx", "3.1")
        self.env = product.environment
        self.parts = {p.path: p for p in product.parts}
        self.calls = []
        self.inventory = {
            f"/{route}?limit=100": {
                "result": [{"id": item["id"]} for item in self.env.get(k, [])]
            }
            for k, route in interop.ROUTES.items()
        }

    def json(self, path):
        self.calls.append(path)
        if path in self.inventory:
            return 200, self.inventory[path]
        for kind, identifier, route in interop._routes(self.env):
            if kind == "submodels":
                route += "?extent=withBlobValue"
            if route == path:
                return 200, next(x for x in self.env[kind] if x["id"] == identifier)
        return 404, None

    def attachment(self, identifier, path):
        node = rb._file_nodes(self.env)[identifier, path]
        part = self.parts[node["value"]]
        return part.content, part.media


@pytest.mark.parametrize("num", [0, 3])
def test_inventory_and_readback_match(num):
    data, order = reference(pilot.CASES[num])
    receiver = Records(data)
    before = copy.deepcopy(receiver.env)
    result = probe.verify(receiver, data, order)
    assert result["inventory"] == {k: len(v) for k, v in before.items()}
    assert result["report"]["rawExact"] and result["report"]["passed"]
    assert receiver.env == before


@pytest.mark.parametrize(
    "change", ["absent", "extra", "duplicate", "other", "unfinished"]
)
def test_wrong_inventory_is_rejected_before_fetching_attachments(change):
    data, order = reference(pilot.CASES[0])
    receiver = Records(data)
    page = receiver.inventory["/shells?limit=100"]
    ids = page["result"]
    if change == "absent":
        ids.pop()
    elif change == "extra":
        ids.append({"id": "urn:example:extra"})
    elif change == "duplicate":
        ids.append(ids[0])
    elif change == "other":
        ids[0] = {"id": "urn:example:other"}
    else:
        page["paging_metadata"] = {"cursor": "next"}
    with pytest.raises(ValueError, match="inventory"):
        probe.verify(receiver, data, order)
    assert not any(path.startswith("/shells/") for path in receiver.calls)


def test_inventory_alone_cannot_hide_a_changed_record():
    data, order = reference(pilot.CASES[1])
    receiver = Records(data)
    receiver.env["assetAdministrationShells"][0]["idShort"] = "AnotherPump"
    with pytest.raises(ValueError, match="read-back"):
        probe.verify(receiver, data, order)


def test_invalid_order_never_reaches_receiver():
    data, _ = reference(pilot.CASES[0])
    receiver = Records(data)
    with pytest.raises(ValueError):
        probe.verify(receiver, data, pilot.CASES[6].original())
    assert receiver.calls == []


@pytest.mark.parametrize(
    "name", ["latest", "x:1", "sha256:1", "sha256:" + "g" * 64, ""]
)
def test_verifier_must_be_named_by_local_digest(name):
    with pytest.raises(ValueError, match="digest"):
        lab.require_verifier(name)


def test_wrong_image_class_is_rejected():
    with pytest.raises(ValueError, match="Studio"):
        lab.require_verifier("sha256:" + "a" * 64, labels={})


@pytest.mark.parametrize(
    "title", ["Supplier Studio Web", "IDTA Submodel Editor studio"]
)
def test_accept_regular_and_candidate_builds_only_from_the_expected_source(title):
    labels = {
        "org.opencontainers.image.title": title,
        "org.opencontainers.image.source": "https://github.com/hadijannat/idta-submodel-editor",
    }
    lab.require_verifier("sha256:" + "a" * 64, labels=labels)
    labels["org.opencontainers.image.source"] = "https://example.invalid/another"
    with pytest.raises(ValueError, match="Studio"):
        lab.require_verifier("sha256:" + "a" * 64, labels=labels)


def test_check_uses_only_the_services_isolated_network(tmp_path):
    ident = "a" * 64
    args = lab.service_options(tmp_path)
    assert "--network=none" in args
    assert "--user=1001:1001" in args
    verifier = lab.verifier_options(tmp_path, ident)
    assert "--network=container:" + ident in verifier
    assert "--user=10001:10001" in verifier
    for cmd in (args, verifier):
        assert {"--read-only", "--cap-drop=ALL", "--pull=never"} <= set(cmd)
        assert not any(arg.startswith(("-p", "--publish")) for arg in cmd)
        assert all(
            arg.endswith(",readonly") for arg in cmd if arg.startswith("type=bind,")
        )
        assert not any("docker.sock" in arg for arg in cmd)


def test_changed_attachment_cannot_be_substituted(monkeypatch):
    data, order = reference(pilot.CASES[0])
    receiver = Records(data)
    original = receiver.attachment

    def change(identifier, path):
        content, media = original(identifier, path)
        return bytes([content[0] ^ 1]) + content[1:], media

    monkeypatch.setattr(receiver, "attachment", change)
    with pytest.raises(rb.ReadbackError, match="files"):
        probe.verify(receiver, data, order)


def test_refuse_nonlocal_context_before_startup(monkeypatch):
    calls = []

    def remote(*args):
        calls.append(args[0])
        return "tcp://example.invalid:2376"

    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setattr(lab, "_docker", remote)
    with pytest.raises(ValueError, match="local Docker"):
        lab.exercise("", b"", b"")
    assert calls == ["context"]
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid:2376")
    with pytest.raises(ValueError, match="local Docker"):
        lab.exercise("", b"", b"")
    assert calls == ["context"]


@pytest.mark.parametrize("failure", ["network", "port", "timeout"])
def test_failed_checks_clean_up_only_the_two_labelled_containers(monkeypatch, failure):
    service, verifier = "a" * 64, "b" * 64
    calls = []

    def execute(*args, **kwargs):
        calls.append(args)
        if args[0] == "context":
            return "unix:///var/run/docker.sock"
        if args[0] == "run":
            if "--detach" in args:
                return service
            assert failure == "timeout"
            raise TimeoutError
        if args[0] == "inspect":
            if failure == "network":
                return '{"NetworkMode":"bridge"}'
            if failure == "port":
                return '{"NetworkMode":"none","PortBindings":{"8082/tcp":[{}]}}'
            return '{"NetworkMode":"none","PortBindings":{}}'
        if args[0] == "ps":
            assert args[-1].startswith("label=studio-test-faaast=")
            assert "--" + args[-1] in calls[1]
            return f"{service}\n{verifier}\nignore-me"
        assert args[0] == "rm"
        return ""

    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setattr(lab, "_docker", execute)
    monkeypatch.setattr(lab, "require_verifier", lambda image: None)
    with pytest.raises(TimeoutError if failure == "timeout" else ValueError):
        lab.exercise("sha256:" + "c" * 64, b"a", b"b")
    assert [a[2] for a in calls if a[0] == "rm"] == [service, verifier]


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("returned", ["identical", "changed", "omitted"])
def test_embedded_blob_uses_full_extent_and_must_match(fmt, returned):
    from tests.qualify_basyx import _delivered
    from tests.test_studio_published import product

    body = product("02008@1.1.3", fmt)
    data = _delivered(body)
    order = json.dumps(body["buyer"]).encode()
    receiver = Records(data)
    (submodel,) = receiver.env["submodels"]
    (blob,) = [e for _, e in interop.elements(submodel) if e["modelType"] == "Blob"]
    assert blob["value"]
    if returned == "changed":
        blob["value"] = "YWJj"
    if returned == "omitted":
        del blob["value"]
    if returned == "identical":
        assert probe.verify(receiver, data, order)["report"]["rawExact"]
    else:
        with pytest.raises(ValueError, match="read-back"):
            probe.verify(receiver, data, order)
    requested = [p for p in receiver.calls if p.startswith("/submodels/")]
    assert len(requested) == 1 and requested[0].endswith("?extent=withBlobValue")
