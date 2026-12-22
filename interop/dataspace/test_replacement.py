# SPDX-License-Identifier: MPL-2.0
"""Replacing a revision in the repository and the registry, with simulated services.

The repository here behaves as BaSyx did in the lab: it refuses a package whose shell
or submodel exists already, and keeps its own version of a concept that exists.
"""

import copy
import json
import re
import urllib.parse

import pytest

import registry as G
import repository as R
from test_registry import ENV, REV1, REV2, FakeDTR
from test_repository import ORDER, PRODUCT, interop, rb
from transport import Transport, TransportError

TARGET = rb.inspect_receipt(PRODUCT, "aasx", ORDER)["target"]
FIRST = rb.read_product(PRODUCT, "aasx", TARGET)
MAIN = 1 + len(FIRST.environment["submodels"])


def package(change):
    env = copy.deepcopy(FIRST.environment)
    change(env)
    return rb.pack(rb.serialize(env, "json", TARGET), "json", FIRST.parts)


def postcode(value):
    def change(env):
        todo = [env["submodels"]]
        while todo:
            x = todo.pop()
            if isinstance(x, dict):
                if x.get("idShort") == "PostalCode":
                    x["value"] = value
                    return
                todo += x.values()
            elif isinstance(x, list):
                todo += x

    return change


def concept(env):
    text = [{"language": "en", "text": "Another meaning"}]
    env["conceptDescriptions"][0]["description"] = text


def renamed(env):
    shell, sub = env["assetAdministrationShells"][0], env["submodels"][0]
    shell["id"] += "-b"
    sub["id"] += "-b"
    shell["submodels"][0]["keys"][0]["value"] = sub["id"]


SECOND, FOREIGN = package(postcode("52070")), package(postcode("99999"))
CONCEPT, OTHER = package(concept), package(renamed)


class Killed(BaseException):
    pass


class FakeBasyx(Transport):
    def __init__(self):
        self.db, self.files, self.changes, self.kill, self.lose = {}, {}, [], None, None

    def request(self, method, url, body=b"", headers=None):
        path = url.removeprefix(R.BASE)
        status, head, data = self.answer(method, path, body, headers)
        if method != "GET":
            self.changes.append(method)
            if self.kill == len(self.changes):
                raise Killed
            if self.lose == len(self.changes):
                raise TransportError("reply lost")
        return status, head, data

    def answer(self, method, path, body, headers):
        if method == "POST":
            mark = b"--" + headers["Content-Type"].split("boundary=")[1].encode()
            raw = body.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n" + mark, 1)[0]
            return self.upload(raw), {}, b"true"
        if method == "DELETE":
            return (204 if self.db.pop(path, None) else 404), {}, b""
        if path.endswith("/attachment"):
            sub, _, rest = path.partition("/submodel-elements/")
            key = sub, urllib.parse.unquote(rest.removesuffix("/attachment"))
            data, media = self.files[key]
            return 200, {"Content-Type": media}, data
        if path not in self.db:
            return 404, {}, b""
        kind = {"Content-Type": "application/json"}
        return 200, kind, json.dumps(self.db[path]).encode()

    def upload(self, raw):
        got = rb.read_product(raw, "aasx", TARGET)
        routes = list(interop._routes(got.environment))
        if any(r in self.db for k, _, r in routes if k != R.CONCEPTS):
            return 409
        parts = {p.path: p for p in got.parts}
        for kind, ident, route in routes:
            record = next(x for x in got.environment[kind] if x["id"] == ident)
            self.db.setdefault(route, copy.deepcopy(record))
        for (ident, where), node in rb._file_nodes(got.environment).items():
            if node.get("value") in parts:
                p = parts[node["value"]]
                sub = f"/submodels/{interop.identifier_step(ident)}"
                self.files[sub, where] = p.content, p.media
        return 200


def store(t, product, *former, **more):
    return R.store(t, product, ORDER, former=[(f, TARGET) for f in former], **more)[0]


@pytest.fixture
def t():
    t = FakeBasyx()
    assert store(t, PRODUCT)["newlyStored"] is True
    t.changes.clear()
    return t


def holds(t, product):
    """The repository already has exactly this package."""
    n = len(t.changes)
    return store(t, product)["newlyStored"] is False and len(t.changes) == n


def test_a_named_revision_is_replaced_and_nothing_else(t):
    with pytest.raises(rb.ReadbackError):
        store(t, SECOND)
    with pytest.raises(rb.ReadbackError):
        store(t, SECOND, FOREIGN)
    assert t.changes == [] and holds(t, PRODUCT)
    got = store(t, SECOND, PRODUCT)
    assert got["replaced"] == R._sha(PRODUCT) and got["sha256"] == R._sha(SECOND)
    assert t.changes == ["DELETE"] * MAIN + ["POST"]
    assert holds(t, SECOND)


@pytest.mark.parametrize("fault", ["kill", "lose"])
@pytest.mark.parametrize("at", range(1, MAIN + 2))
def test_an_interrupted_replacement_goes_on(t, fault, at):
    setattr(t, fault, at)
    with pytest.raises((Killed, rb.ReadbackError)):
        store(t, SECOND, PRODUCT)
    t.kill = t.lose = None
    store(t, SECOND, PRODUCT)
    assert holds(t, SECOND)


@pytest.mark.parametrize("at", range(1, MAIN + 1))
def test_an_interrupted_replacement_can_be_given_up(t, at):
    t.kill = at
    with pytest.raises(Killed):
        store(t, SECOND, PRODUCT)
    t.kill = None
    store(t, PRODUCT, SECOND)  # a new decision for the former revision
    assert holds(t, PRODUCT)


def test_a_shell_goes_before_what_it_lists(t, monkeypatch):
    gone, real = [], t.answer

    def answer(method, path, *rest):
        if method == "DELETE":
            gone.append(path.split("/")[1])
        return real(method, path, *rest)

    monkeypatch.setattr(t, "answer", answer)
    store(t, SECOND, PRODUCT)
    assert gone == ["shells"] + ["submodels"] * (MAIN - 1)


def test_nothing_is_stored_before_the_removal_is_seen(t, monkeypatch):
    real = t.answer

    def answer(method, path, *rest):
        return (204, {}, b"") if method == "DELETE" else real(method, path, *rest)

    monkeypatch.setattr(t, "answer", answer)
    with pytest.raises(rb.ReadbackError, match="not removed"):
        store(t, SECOND, PRODUCT)
    assert "POST" not in t.changes


def test_a_record_that_only_another_revision_has_is_not_ignored(t):
    """The place holds the former revision and a submodel that somebody changed."""

    def more(env):
        extra = copy.deepcopy(env["submodels"][0])
        extra["id"] += "-more"
        env["submodels"].append(extra)
        key = {"type": "Submodel", "value": extra["id"]}
        shell = env["assetAdministrationShells"][0]
        shell["submodels"].append({"type": "ModelReference", "keys": [key]})

    wider = package(more)
    route = f"/submodels/{interop.identifier_step(FIRST.environment['submodels'][0]['id'] + '-more')}"
    t.db[route] = {"id": "x", "idShort": "theirs", "modelType": "Submodel"}
    before = copy.deepcopy(t.db)
    with pytest.raises(rb.ReadbackError, match="holds others"):
        store(t, SECOND, PRODUCT, wider)
    assert t.db == before and t.changes == []


def moved(env):
    """The same shell with its first submodel under a new identifier."""
    sub = env["submodels"][0]
    sub["id"] += "-new"
    env["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"] = sub["id"]


def test_what_another_product_took_in_the_meantime_is_not_deleted(t):
    """Only the former revision had this identifier, so the new one never asks for it."""
    ident = FIRST.environment["submodels"][0]["id"]
    route = next(r for _, i, r in interop._routes(FIRST.environment) if i == ident)
    state = {"writing": False}

    def taken():
        return {("submodels", ident)} if state["writing"] else set()

    more = {"taken": taken, "starting": lambda: state.update(writing=True)}
    assert store(t, package(moved), PRODUCT, **more)["newlyStored"] is True
    assert route in t.db and t.changes == ["DELETE"] * (MAIN - 1) + ["POST"]


def test_a_complete_package_is_stored_whoever_else_has_its_identifiers(t):
    """Two products from before the rule of one owner may share a submodel."""
    extra = FIRST.environment["submodels"][0]["id"]
    new = package(moved)
    kept = {k: r for k, r in t.db.items() if extra in str(r.get("id"))}
    t.db.clear()
    assert store(t, new)["newlyStored"] is True
    t.db.update(kept)
    t.changes.clear()
    theirs = {("submodels", extra), ("submodels", extra + "-new")}
    got = store(t, new, PRODUCT, taken=lambda: theirs)
    assert got["newlyStored"] is False and t.changes == []


def test_a_shared_concept_is_never_changed(t):
    before = copy.deepcopy(t.db)
    with pytest.raises(rb.ReadbackError, match="concept differs"):
        store(t, CONCEPT, PRODUCT)
    assert t.db == before and t.changes == []


def test_two_products_share_their_concepts(t):
    store(t, OTHER)
    assert t.changes == ["POST"] and holds(t, PRODUCT) and holds(t, OTHER)


def test_another_product_is_not_replaced_by_mistake(t):
    """The approval named a revision of a different product."""
    store(t, OTHER, PRODUCT)
    assert "DELETE" not in t.changes and holds(t, PRODUCT) and holds(t, OTHER)


def test_a_package_that_does_not_survive_is_taken_back(t, monkeypatch):
    real = rb.read_back

    def read_back(repo, product, *a, **k):
        if product == SECOND:
            raise rb.ReadbackError("differs")
        return real(repo, product, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(rb, "read_back", read_back)
        with pytest.raises(R.Unfaithful):
            store(t, SECOND, PRODUCT)
    assert holds(t, PRODUCT)


# --- registry -------------------------------------------------------------------

OLD, NEW = G.descriptor(ENV, REV1), G.descriptor(ENV, REV2)


class Registry(FakeDTR):
    def request(self, method, url, body=b"", headers=None):
        if method == "PUT" and "PUT" not in self.over:
            self.log.append((method, url, headers["Edc-Bpn"]))
            self.db[json.loads(body)["id"]] = json.loads(body)
            return 204, {}, b""
        return super().request(method, url, body, headers)


def test_the_registry_entry_is_replaced_in_one_step():
    t = Registry()
    G.register(t, OLD)
    with pytest.raises(G.RegistryError, match="refusing"):
        G.register(t, NEW)
    t.log.clear()
    G.register(t, NEW, [OLD])
    assert [m for m, *_ in t.log if m in ("POST", "PUT", "DELETE")][:1] == ["PUT"]
    assert not [m for m, *_ in t.log if m == "DELETE"]
    G.discover(t, NEW)
    with pytest.raises(G.RegistryError):
        G.discover(t, OLD)
    assert G._match(G.register(t, NEW, [OLD]), NEW)


def test_only_our_own_entry_is_replaced():
    t = Registry()
    foreign = G.descriptor(ENV, re.sub("a", "c", REV1))
    G.register(t, foreign)
    with pytest.raises(G.RegistryError, match="refusing"):
        G.register(t, NEW, [OLD])
    t.over["PUT"] = (500, {}, b"")
    with pytest.raises(G.RegistryError, match="HTTP 500"):
        G.register(t, NEW, [foreign])


def test_an_accepted_change_is_read_back():
    t = Registry()
    G.register(t, OLD)
    t.over["PUT"] = (204, {}, b"")  # says yes and does nothing
    with pytest.raises(G.RegistryError, match="read-back verification"):
        G.register(t, NEW, [OLD])


def test_the_replaced_revision_must_no_longer_be_found():
    t = Registry()
    G.register(t, OLD)
    real = t.request

    def stale(method, url, body=b"", headers=None):
        if url.endswith("/shellsByAssetLink") and REV1.encode() in body:
            return 200, {}, json.dumps({"result": [OLD["id"]]}).encode()
        return real(method, url, body, headers)

    t.request = stale
    with pytest.raises(G.RegistryError, match="replaced revision"):
        G.register(t, NEW, [OLD])


def test_every_former_revision_is_looked_up(monkeypatch):
    t, third = Registry(), G.descriptor(ENV, re.sub("a", "c", REV1))
    G.register(t, OLD)
    seen = []

    def lookup(t, rev, bpn):
        seen.append(rev)
        return [OLD["id"]] if rev == REV1 else []

    monkeypatch.setattr(G, "_lookup", lookup)
    with pytest.raises(G.RegistryError, match="replaced revision"):
        G.register(t, NEW, [third, OLD])
    assert len(seen) == 2


def test_a_repeated_registration_still_checks_the_old_revision(monkeypatch):
    t = Registry()
    G.register(t, OLD)
    G.register(t, NEW, [OLD])
    monkeypatch.setattr(G, "_lookup", lambda t, rev, bpn: [OLD["id"]])
    with pytest.raises(G.RegistryError, match="replaced revision"):
        G.register(t, NEW, [OLD])
