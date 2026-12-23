# SPDX-License-Identifier: MPL-2.0
"""Two companies for the worker tests: a supplier and a buyer, each with its own store,
keys and worker, and between them a simulated pair of connectors and a registry.

The clients are the real ones. Each company sees the rest through a `View`. It fails the
test as soon as one of them calls the other's management interface, uses the other's
name in the registry or, as the buyer, reaches the supplier's repository.

The connectors behave as EDC 0.18.2 did in the lab, odd states included: a buyer whose
supplier was silent sends its request again, and the supplier starts one item for each.
"""

import base64
import copy
import json
import re
import sys
import time
import uuid
from dataclasses import replace
from functools import cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import agreements  # noqa: E402
import buyer as B  # noqa: E402
import delivery  # noqa: E402
import lifetime  # noqa: E402
import offers  # noqa: E402
import registry  # noqa: E402
import repository  # noqa: E402
import supplier as S  # noqa: E402
import transfers  # noqa: E402
import worker as W  # noqa: E402
from app.services.exchange import operations  # noqa: E402
from app.services.exchange.material import Blobs  # noqa: E402
from app.services.exchange.store import Store, sha  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)
from inspection import claims as evidence  # noqa: E402
from inspection import signature  # noqa: E402
from inspection.ledger import Ledger  # noqa: E402
from jwt.algorithms import RSAAlgorithm  # noqa: E402
from receipts import Desk  # noqa: E402
from test_receipt import _load, pins  # noqa: E402
from test_replacement import Registry  # noqa: E402
from transport import Transport, TransportError  # noqa: E402

HERE = Path(__file__).resolve().parent
LIFE, NEXT = sha(b"life"), sha(b"next life")
TOKEN = "eyJhbGciOi.secretsecret.signature"
AGREED = json.loads((HERE / "agreement-wire.json").read_text())
PULLED = (HERE / "pull-wire.json").read_text()
CONTEXT = AGREED["buyer"]["@context"]
SIDES = ("supplier", "buyer")
OTHER = dict(zip(SIDES, reversed(SIDES)))
NAMES = {"supplier": registry.OWNER, "buyer": registry.BUYER}
SHELL = repository.readback.read_product(
    _load("one-json")[1], "aasx", "3.1"
).environment["assetAdministrationShells"][0]["id"]


def new():
    return str(uuid.uuid4())


def b64(text):
    return base64.b64encode(text.encode()).decode()


@cache
def private_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return RSAAlgorithm.to_jwk(key)


class Clock:
    """Polling costs no time in a test."""

    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    time = staticmethod(time.time)


KEY = "abcdefgh1234"  # the management key of the simulated connectors


class View(Transport):
    """What one company can reach."""

    def __init__(self, far, role):
        self.far, self.role, self.down = far, role, False

    def _key(self, role):
        return KEY

    def request(self, method, url, body=b"", headers=None):
        if self.down:
            raise TransportError("no answer")
        return self.far.request(self.role, method, url, body, headers or {})


class Connectors:
    """Both connectors: what is offered, negotiated and transferred, and the download."""

    def __init__(self, now, files):
        self.now, self.files = now, files
        self.sent, self.before, self.after = [], None, None
        self.apart = False  # neither hears when the other ends something
        self.offered = {k: {} for k in offers._KINDS}
        self.buyers = {k: {} for k in offers._KINDS}  # a buyer offers nothing
        self.neg, self.tp, self.agr = ({r: {} for r in SIDES} for _ in range(3))
        self.edr, self.tokens = {}, {}

    def lose(self, role):
        """This connector starts again without its state."""
        for table in (self.neg, self.tp, self.agr):
            table[role] = {}
        if role == "buyer":
            self.edr = {}
            self.buyers = {k: {} for k in offers._KINDS}
        else:
            self.offered = {k: {} for k in offers._KINDS}

    def request(self, who, method, url, body, headers):
        if url == delivery.AUD:
            assert who == "buyer"
            return self.download(headers)
        found = re.fullmatch(r"http://(\w+):8188/management(/v3/.*)", url)
        role, path = found.groups()
        assert role == who, f"{who} reached the connector of the {role}"
        if self.before:
            self.before(method, path)
        if method != "GET" and not path.endswith("/request"):
            self.sent.append((method, role, path))
        status, out = self.do(role, method, path, json.loads(body) if body else None)
        if self.after:
            self.after(method, path)
        return status, {}, b"" if out is None else json.dumps(out).encode()

    def do(self, role, method, path, data):
        kind, *rest = path.split("/")[2:]
        if kind == "catalog":
            assert role == "buyer"
            return 200, self.catalogue()
        if kind in self.offered:
            own = self.offered if role == "supplier" else self.buyers
            return self.offer(role, method, own[kind], kind, rest, data)
        if kind == "contractagreements":
            return 200, self.agr[role][rest[0]]
        if kind == "edrs":
            assert role == "buyer"
            if rest == ["request"]:
                return 200, list(self.edr.values())
            if method == "DELETE":
                return (204 if self.edr.pop(rest[0], None) else 404), None
            return 200, json.loads(PULLED.replace("PLACEHOLDER", self.tokens[rest[0]]))[
                "edr"
            ]
        table = self.neg if kind == "contractnegotiations" else self.tp
        if method == "POST" and not rest:
            assert role == "buyer"  # a supplier begins nothing
            made = self.negotiate(data) if table is self.neg else self.start(data)
            return 200, {"@type": "IdResponse", "@id": made}
        if rest == ["request"]:
            return 200, list(table[role].values())
        item = table[role].get(rest[0])
        if item is None:
            return 404, None
        if rest[1:] == ["agreement"]:
            return 200, self.agr[role][item["contractAgreementId"]]
        if rest[1:] == ["terminate"]:
            if item["state"] in W.OVER:  # as in EDC
                return 409, None
            over = {"state": "TERMINATED"}
            if table is self.tp:  # it always shows the time of the last change
                over["stateTimestamp"] = self.now() * 1000
            item.update(over)
            peer = table[OTHER[role]].get(item["correlationId"])
            heard = peer and not self.apart and peer["correlationId"] == item["@id"]
            if heard and peer["state"] not in W.OVER:
                peer.update(over)
            return 204, None
        return 200, item

    # --- offers ---

    def offer(self, role, method, table, kind, rest, data):
        if rest == ["request"]:
            return 200, list(table.values())
        assert role == "supplier" or rest in ([], [lifetime.ID])
        if method == "POST":
            if data["@id"] in table:
                return 409, None
            table[data["@id"]] = self.readback(kind, data)
            return 200, {"@type": "IdResponse", "@id": data["@id"]}
        if method == "DELETE":
            return (204 if table.pop(rest[0], None) else 404), None
        return (200, table[rest[0]]) if rest[0] in table else (404, None)

    def readback(self, kind, posted):
        w = dict(copy.deepcopy(posted), **{"@context": CONTEXT})
        if kind == "assets":
            w["properties"]["id"] = w["@id"]
            w["dataAddress"]["@type"] = "edc:DataAddress"
        elif kind == "policydefinitions":
            w["createdAt"] = self.now() * 1000
            policy = w["policy"]
            (rule,) = policy["odrl:permission"]
            more = {"odrl:prohibition": [], "odrl:obligation": []}
            policy.update({"@id": new(), "odrl:permission": rule}, **more)
        else:
            (w["assetsSelector"],) = w["assetsSelector"]
        return w

    def catalogue(self):
        service = {
            "@id": new(),
            "@type": "DataService",
            "endpointDescription": "dspace:connector",
            "endpointURL": offers.DSP,
        }
        listed = {
            "@id": new(),
            "@type": "Catalog",
            "service": [service],
            "participantId": "supplier",
            "@context": CONTEXT[:2],
        }
        found = [self.dataset(d, service) for d in self.offered[offers._KINDS[2]]]
        return dict(listed, dataset=found) if found else listed

    def dataset(self, name, service):
        rev = name.removeprefix("offer-")
        asset = f"studio-{rev}"
        props = self.offered["assets"][asset]["properties"]
        rule = {"action": "use", "constraint": []}
        kept = self.rule(rev)["odrl:constraint"]
        for c in kept if isinstance(kept, list) else [kept]:
            rule["constraint"].append(
                {
                    "leftOperand": c["odrl:leftOperand"]["@id"],
                    "operator": c["odrl:operator"]["@id"].removeprefix("odrl:"),
                    "rightOperand": c["odrl:rightOperand"],
                }
            )
        policy = {
            "@id": ":".join(map(b64, (name, asset, new()))),
            "@type": "Offer",
            "permission": [rule],
        }
        pull = {"@type": "Distribution", "format": "HttpData-PULL"}
        return {
            "@id": asset,
            "@type": "Dataset",
            "id": asset,
            "hasPolicy": [policy],
            "distribution": [dict(pull, accessService=service)],
            "edc:sha256": props["sha256"],
            "edc:revision": props["revision"],
            "edc:name": props["name"],
        }

    def rule(self, rev):
        kept = self.offered["policydefinitions"][f"recipient-{rev}"]
        return kept["policy"]["odrl:permission"]

    # --- contracts and transfers ---

    def negotiate(self, data):
        ids, own = {r: new() for r in SIDES}, {r: new() for r in SIDES}
        asset, now = data["policy"]["odrl:target"]["@id"], self.now()
        shared, rev = new(), asset.removeprefix("studio-")
        on = f"offer-{rev}" in self.offered["contractdefinitions"]
        for role in SIDES if on else ["buyer"]:
            item = dict(
                AGREED[role],
                assetId=asset,
                createdAt=now * 1000,
                correlationId=ids[OTHER[role]],
                contractAgreementId=own[role],
                **{"@id": ids[role]},
            )
            self.neg[role][ids[role]] = item
            if not on:  # nobody agrees to what is not offered
                item["state"] = "TERMINATED"
                break
            agreed = copy.deepcopy(AGREED[role + "ById"])
            agreed.update({"@id": own[role], "agreementId": shared, "assetId": asset})
            agreed["contractSigningDate"] = now
            agreed["policy"]["odrl:target"] = {"@id": asset}
            agreed["policy"]["odrl:permission"] = copy.deepcopy(self.rule(rev))
            self.agr[role][own[role]] = agreed
        return ids["buyer"]

    def start(self, data):
        ids = {r: new() for r in SIDES}
        (mine,) = (
            n
            for n in self.neg["buyer"].values()
            if n["contractAgreementId"] == data["contractId"]
        )
        theirs = self.neg["supplier"].get(mine["correlationId"])
        contract = {"buyer": data["contractId"]}
        if theirs is not None:
            contract["supplier"] = theirs["contractAgreementId"]
        at, b = self.now() * 1000, ids["buyer"]
        token = self.tokens[b] = f"{TOKEN}-{b}"
        shape = json.loads(PULLED.replace("PLACEHOLDER", token))
        for role in contract:
            self.tp[role][ids[role]] = dict(
                shape[role],
                assetId=mine["assetId"],
                contractId=contract[role],
                correlationId=ids[OTHER[role]],
                stateTimestamp=at,
                **{"@id": ids[role]},
            )
        if theirs is None:  # a supplier that lost the contract refuses
            self.tp["buyer"][b]["state"] = "TERMINATED"
            return b
        self.edr[b] = dict(
            shape["entry"],
            transferProcessId=b,
            assetId=mine["assetId"],
            agreementId=data["contractId"],
            contractNegotiationId=mine["@id"],
            createdAt=at + 5,
            **{"@id": b},
        )
        return b

    def download(self, headers):
        """The supplier's data plane: its own transfer runs and the file is enabled."""
        for item in self.tp["supplier"].values():
            token = item["dataDestination"]["authorization"]
            if item["state"] == "STARTED" and token == headers["Authorization"]:
                rev = item["assetId"].removeprefix("studio-")
                place = self.files / "files" / rev
                if (place / delivery.MARK).exists():
                    body = (
                        place / f"{(place / delivery.MARK).read_text()}.aasx"
                    ).read_bytes()
                    kind = {
                        "content-type": "application/octet-stream",
                        "cache-control": "no-store",
                        "x-content-type-options": "nosniff",
                        "content-length": str(len(body)),
                    }
                    return 200, kind, body
        return 403, {}, b""

    # --- what a test can do to them ---

    def copy_of(self, table, state):
        """A second supplier item for the same request."""
        first, ident = next(reversed(table["supplier"].values())), new()
        table["supplier"][ident] = dict(first, state=state, **{"@id": ident})
        return ident

    def states(self, table):
        return {r: sorted(x["state"] for x in table[r].values()) for r in SIDES}


class Services:
    """The registry, and the repository when a test needs a real one."""

    def __init__(self, repo=None):
        self.registry, self.repository = Registry(), repo

    def request(self, who, method, url, body, headers):
        if url.startswith(repository.BASE):
            assert who == "supplier", "the repository belongs to the supplier"
            return self.repository.request(method, url, body, headers)
        assert headers["Edc-Bpn"] == NAMES[who], "another name in the registry"
        return self.registry.request(method, url, body, headers)


class Signer:
    """The buyer's container: it holds the key and never gives it out."""

    def __init__(self):
        self.key = Ed25519PrivateKey.generate()
        self.public_pem = signature.public(self.key)
        self.trusted, self.runs = sha(self.public_pem), 0
        self.known = {_load("one-json")[1]: pins()}  # what each package contains

    def candidate(self, product, order):
        assert order == self.known[product]["orderSha256"]
        return self.known[product]

    def inspect(self, product, binding):
        self.runs += 1
        raw = signature.sign(
            self.key, binding, self.known[product], now=int(time.time())
        )
        return {"envelope": evidence.parse(raw), "inspection": {}}


def approve(pins, replaces=None, at=1000, shell=SHELL, **more):
    named = dict(revision=pins["revision"], replaces=replaces, shell=shell)
    return dict(by="qa", at=at, **named, **more)


class Company:
    """One side: its worker, its store and what only it knows."""

    def __init__(self, lab, role, store, **parts):
        self.lab, self.role = lab, role
        root = lab.tmp / role
        keys = root / "keys" / role
        keys.mkdir(parents=True)
        (root / "x").mkdir(mode=0o700)
        self.store, self.blobs = store(root / "x"), Blobs(root / "x")
        self.site = W.Site(
            side={"supplier": S, "buyer": B}[role].SIDE,
            store=self.store,
            blobs=self.blobs,
            org=role,
            services=View(lab.services, role),
            connector=View(lab.edc, role),
            root=root,
            now=lambda: lab.clock,
            **parts,
        )
        self.life = LIFE  # as if its worker had just marked it

    @property
    def assets(self):
        edc = self.lab.edc
        return (edc.offered if self.role == "supplier" else edc.buyers)["assets"]

    @property
    def life(self):
        return W.life(self.site)

    @life.setter
    def life(self, value):
        """Its records are of another lifetime."""
        self.assets[lifetime.ID] = {
            "@id": lifetime.ID,
            "properties": {"id": lifetime.ID, "name": lifetime.ID, "value": value},
        }

    def use(self, **parts):
        self.site = replace(self.site, **parts)

    def tick(self, wait=0):
        self.lab.clock += wait
        return W.tick(self.site, "w")

    def ops(self):
        rev = self.lab.revision
        return operations.history(self.store, self.role, rev)["operations"]

    def states(self):
        return {o["kind"]: o["state"] for o in self.ops()}

    def last(self, kind):
        return [o for o in self.ops() if o["kind"] == kind][-1]

    def reasons(self):
        h = operations.history(self.store, self.role, self.lab.revision)
        return [
            e["details"].get("reason") for e in h["events"] if e["event"] == "released"
        ]

    def do(self, kind, outcome="confirmed", wait=0):
        out = self.tick(wait)
        assert out and (out["kind"], out["outcome"]) == (kind, outcome), out
        return out

    def ask_again(self, kind):
        ident, now = self.last(kind)["id"], self.lab.clock
        return operations.retry(self.store, self.role, ident, {"by": "qa"}, now)

    def withdraw(self, wait=W.SETTLE):
        self.lab.clock += wait
        with self.store.tx() as c:
            args = self.lab.revision, "withdraw", {"why": "qa"}, self.life
            return operations.enqueue(c, self.role, *args, self.lab.clock)

    def finish(self, goal="withdraw", wait=16, tries=60, state="confirmed"):
        """Go on until this step has reached this state."""
        seen = []
        while self.states().get(goal) != state:
            seen.append(self.tick(wait=wait))
            assert len(seen) < tries, seen[-1]
        return [s for s in seen if s]


class Lab:
    """Both companies, and one revision that the supplier's person approved."""

    # What happens in which order when nothing goes wrong.
    COURSE = [
        *[("supplier", k) for k in ("store", "discover", "offer")],
        *[("buyer", k) for k in ("store", "discover", "offer", "negotiate")],
        ("supplier", "negotiate"),
        ("buyer", "transfer"),
        ("supplier", "transfer"),
        ("buyer", "receive"),
        ("buyer", "inspect"),  # the receipt is sent and not accepted yet
        ("supplier", "receive"),
        ("supplier", "inspect"),
        ("buyer", "accepted"),
        ("both", "withdraw"),
    ]

    def __init__(self, tmp, patch, repo=None, stores=None):
        self.tmp, self.patch = tmp.resolve(), patch
        # Receipts are signed by the real clock, and the leases use this one.
        self.clock = int(time.time()) - 50_000
        self.calls, self.fail = [], {}
        if repo is None:
            patch.setattr(repository, "store", self.kept)
        clock = Clock()
        patch.setattr(agreements, "time", clock)
        patch.setattr(transfers, "time", clock)
        self.edc = Connectors(lambda: self.clock, self.tmp / "supplier")
        self.services = Services(repo)
        self.signer = Signer()
        stores = stores or dict.fromkeys(SIDES, Store)
        desk = Desk(
            Ledger(self.tmp / "in"),
            self.signer.public_pem,
            self.signer.trusted,
            frozenset({sha(b"supplier key")}),
            now=lambda: int(time.time()),
        )
        self.supplier = Company(self, "supplier", stores["supplier"], desk=desk)
        self.inbox, self.outbox = desk.ledger, Ledger(self.tmp / "out")
        self.buyer = Company(
            self,
            "buyer",
            stores["buyer"],
            box=self.signer,
            outbox=self.outbox,
            partner=desk,
        )
        key = self.tmp / "buyer" / "keys" / "buyer" / "private.json"
        key.write_text(private_key())
        self.order, self.product, _ = _load("one-json")
        self.pins, self.place = pins(), 0
        self.revision = self.pins["revision"]
        for company in (self.supplier, self.buyer):
            W.adopt(company.site)
        self.approve()

    def kept(self, *args, **kwargs):
        self.calls.append("store")
        if "store" in self.fail:
            raise self.fail["store"]
        return {"passed": True}, b""

    def approve(self, pins=None, product=None, replaces=None, **more):
        """The supplier's person approves a revision."""
        pins = pins or self.pins
        args = self.order, product or self.product, pins
        approval = approve(pins, replaces, at=self.clock, **more)
        s = self.supplier
        args = *args, approval, s.life, self.clock
        return operations.submit(s.store, s.blobs, "supplier", *args)

    def obtain(self, replaces=None):
        """The buyer's person decides to take what is on offer."""
        seen = B.on_offer(self.buyer.site, SHELL)
        assert seen, "nothing on offer"
        return B.obtain(self.buyer.site, self.order, seen, "qa", replaces)

    def upto(self, role, kind):
        """Run everything that comes before this step."""
        goal = self.COURSE.index((role, kind))
        for who, step in self.COURSE[self.place : goal]:
            company = getattr(self, who)
            if (who, step) == ("buyer", "store"):
                self.obtain()
            if step == "inspect" and who == "buyer":
                assert company.do("inspect", "waiting")["reason"] == "receipt-held"
            elif step == "accepted":
                company.do("inspect", wait=15)
            else:
                company.do(step)
        self.place = max(self.place, goal)

    def exchange(self):
        """The whole course, up to the accepted receipt on both sides."""
        self.upto("both", "withdraw")
