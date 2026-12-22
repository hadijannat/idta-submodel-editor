# SPDX-License-Identifier: MPL-2.0
"""One meaning through the whole chain: dictionary, author, package, two repositories,
dataspace, buyer and receipt. What each receiver returns is compared field by field.

Usage: python qualify_chain.py --kit KIT --aasx-server IMAGE [--output FILE]

All products, participants and dictionary releases are fictional. The releases use real
identifiers with made-up texts, so this shows how the chain treats an identifier and not
what ECLASS or the IEC say about it.
"""

import argparse
import base64
import copy
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("interop/aasx-server", "interop/dataspace")]

# First: the connector lab has a `qualify.py` too, and the next import looks there.
import qualify as aasx_server  # noqa: E402
import dictionary_stand as stand  # noqa: E402
import meaning  # noqa: E402
import bench as Q  # noqa: E402
from app.services.semantic import private_service, release_check  # noqa: E402
from app.services.semantic.releases import ReleaseStore  # noqa: E402
from app.services.studio import writer_profiles  # noqa: E402

BASYX = writer_profiles.BASYX_JAVA
PROPERTY, TEXT = "0173-1#02-AAO677#004", "0112/2///61360_7#CBA031#001"
SPELLED = TEXT.replace("0112/", "0112//")
# Made up altogether, to have a concept that only fits a number.
MEASURE = "0173-1#02-ZZZ999#001"
BUILDERS = ("studio_battery.py", "test_studio_published.py")
need, rb = Q.need, Q.repository.readback
# Guides of the catalogue for each class. The values are placeholders of the right type.
CLASSES = {
    "drive": ("02006@3.0.3", "02021@1.0.3"),
    "valve": ("02006@3.0.3", "02014@1.0.3"),
    "controller": ("02006@3.0.3", "02013@1.0.3", "02053@1.0.3"),
}


# --- the dictionary and the author ----------------------------------------------


def releases(folder):
    """Two synthetic releases that hold the identifiers under test."""
    store = folder / "releases"
    store.mkdir(mode=0o700)
    number = stand.entry(PROPERTY, "STRING", "Synthetic maker")
    measure = stand.entry(MEASURE, "REAL_MEASURE", "Synthetic length")
    text = stand.entry(TEXT, "STRING_TRANSLATABLE", "Synthetic designation")
    stand.publish(store, folder, "eclass", "1.0-synthetic", [number, measure])
    stand.publish(store, folder, "iec_cdd", "1.0-synthetic", [text])
    return ReleaseStore(store)


def look(store, provider, identifier, element, value_type=None):
    """What the lookup says about this identifier for this kind of field."""
    asked = private_service.PrivateLookup(
        op="preview",
        provider=provider,
        identifier=identifier,
        elementType=element,
        valueType=value_type,
    )
    try:
        got = private_service.lookup(store, stand.ORG, asked)
    except private_service.PrivateLookupError as exc:
        return str(exc)
    need(got["results"][0]["canonicalId"] == identifier, "another identifier")
    need(got["embeddable"] is False, "licensed text may not leave the lookup")
    return got["preview"]["warnings"]


def lookups(store):
    """Both identifiers fit their own kind of field and no other. No spelling is guessed."""
    fits = {
        PROPERTY: look(store, "eclass", PROPERTY, "Property", "xs:string"),
        TEXT: look(store, "iec_cdd", TEXT, "MultiLanguageProperty"),
    }
    need(fits == {PROPERTY: [], TEXT: []}, f"warned: {fits}")
    wrong = {
        "a number": look(store, "eclass", PROPERTY, "Property", "xs:double"),
        "a plain text": look(store, "iec_cdd", TEXT, "Property", "xs:double"),
    }
    need(all(isinstance(w, list) and w for w in wrong.values()), f"silent: {wrong}")
    other = {
        "another version": look(store, "eclass", PROPERTY[:-1] + "5", "Property"),
        "another spelling": look(store, "iec_cdd", SPELLED, "MultiLanguageProperty"),
    }
    need(set(other.values()) == {"not found"}, f"guessed: {other}")
    return {"fits": list(fits), "warned": wrong, "notFound": list(other)}


def origins(store, report):
    """The active release of each dictionary, which the product check has to use."""
    out = {}
    for provider, identifier in (("eclass", PROPERTY), ("iec_cdd", TEXT)):
        asked = private_service.PrivateLookup(
            op="resolve", provider=provider, identifier=identifier
        )
        found = private_service.lookup(store, stand.ORG, asked)
        out[identifier] = {k: found[k] for k in ("provider", "releaseId", "version")}
    used = {r["releaseId"] for r in report["releases"]}
    need(used == {r["releaseId"] for r in out.values()}, f"other releases: {used}")
    return out


def unknown(report, identifier):
    """Whether the check says that no release holds this identifier."""
    return any(
        f["code"] in ("UNK-NOT-IN-RELEASE", "UNK-CONCEPT-NOT-FOUND")
        and any(k["value"] == identifier for k in f["semanticId"]["keys"])
        for f in report["unknowns"]
    )


def misused(store, environment):
    """The check before approval names each misused field, its place and the reason."""
    wrong = {
        "ChainMaker": ({"semanticId": reference(MEASURE)}, "SEM-TYPE-INCOMPATIBLE"),
        "ChainDesignation": (
            {"modelType": "Property", "valueType": "xs:string", "value": "One"},
            "SEM-ELEMENT-KIND",
        ),
    }
    place, out = environment["submodels"][0]["id"], {}
    for name, (change, code) in wrong.items():
        env = copy.deepcopy(environment)
        fields = {e["idShort"]: e for e in env["submodels"][0]["submodelElements"]}
        fields[name].update(change)
        before, after = (
            [
                f
                for f in checked(store, e)["findings"]
                if (f["submodelId"], f["path"]) == (place, name)
            ]
            for e in (environment, env)
        )
        need(before == [], f"{name} was reported before: {before}")
        need([f["code"] for f in after] == [code], f"{name}: {after}")
        out[name] = {"code": code, "severity": after[0]["severity"]}
    env, other = copy.deepcopy(environment), PROPERTY[:-1] + "5"
    fields = {e["idShort"]: e for e in env["submodels"][0]["submodelElements"]}
    fields["ChainMaker"]["semanticId"] = reference(other)
    need(unknown(checked(store, env), other), "another version was found")
    return out | {"another version": "in no release"}


def cite(environment):
    """Two fields that cite the dictionary, in every product."""
    environment["submodels"][0]["submodelElements"] += [
        {
            "modelType": "Property",
            "idShort": "ChainMaker",
            "semanticId": reference(PROPERTY),
            "valueType": "xs:string",
            "value": "Example Works GmbH",
        },
        {
            "modelType": "MultiLanguageProperty",
            "idShort": "ChainDesignation",
            "semanticId": reference(TEXT),
            "value": [
                {"language": "en", "text": "Example product"},
                {"language": "de", "text": "Beispielprodukt für Prüfungen"},
            ],
        },
    ]


def reference(identifier):
    keys = [{"type": "GlobalReference", "value": identifier}]
    return {"type": "ExternalReference", "keys": keys}


def checked(store, environment):
    with release_check.pinned(store, stand.ORG) as (pinned, unusable):
        need(unusable == [] and len(pinned) == 2, "releases")
        return release_check.check(environment, pinned, [])


def pump(store, kind):
    """The reviewed pump of all other runs, byte for byte."""
    kind = kind.removeprefix("aasx-")
    order = (Q.FIX / f"{kind}.request.json").read_bytes()
    product = (Q.FIX / f"five-{kind}.aasx").read_bytes()
    env = rb.read_product(product, "aasx", "3.1").environment
    report = checked(store, env)
    # The template spells the IEC identifier in its own way, so no release knows it.
    need(unknown(report, SPELLED) and not unknown(report, PROPERTY), "pump: releases")
    return order, product, env, report | {"misused": None}


def own(payload, name):
    """The guides' example gives every product the same identifiers. Here each has its own."""
    text = json.dumps(payload)
    for part in ("shell", "asset", "submodel"):
        for end in ('"', ":0"):  # `:0…` is a further guide, `:Pump` an example value
            text = text.replace(
                f'"urn:example:{part}{end}', f'"urn:example:{name}:{part}{end}'
            )
    return json.loads(text)


def authored(client, store, name, kind):
    """The package and the buyer's order, reviewed and delivered by the product."""
    from tests import studio_battery, test_studio_published

    if name == "battery":
        payload = studio_battery.build("3.1", kind)
    else:
        payload, clashes = test_studio_published.combined_product(CLASSES[name], kind)
        need(not clashes, f"{name}: definitions differ: {clashes}")
        payload = own(payload, name)
    env = payload["environment"]
    cite(env)
    report = checked(store, env) | {"misused": misused(store, env)}
    need(not any(unknown(report, i) for i in (PROPERTY, TEXT)), f"{name}: releases")
    payload["writerProfile"] = BASYX
    answer = client.post("/api/studio/review", json=payload)
    need(answer.status_code == 200, f"{name}: {answer.text[:300]}")
    got = answer.json()
    need(
        got["ready"] is True and got["roundtrip"] is True,
        f"{name}: {got['issues'][:3]}",
    )
    order = json.dumps(payload["buyer"], ensure_ascii=False).encode()
    written, _ = writer_profiles.prepare_for_writer(env, BASYX, kind)
    return order, base64.b64decode(got["data"]), written, report


# --- the hops --------------------------------------------------------------------


def emptied(b, product):
    """Take the former package out of BaSyx, so that all of this one has to be written.

    Both formats say the same. The exchange would find that and send nothing. Definitions
    go as well, which is only allowed because this lab holds a single product.
    """
    t, repository = b.services.t, Q.repository
    _, routes = repository._package(product, "3.1")
    repository._remove(t, routes, repository._present(t, routes))
    need(repository._present(t, routes) == set(), "BaSyx is not empty")


def in_basyx(b, product, wanted, kind):
    """BaSyx may write out a default, reorder named fields and rename a file's place.

    Each is counted, and undone by the same narrow rules that the exchange uses. The
    bytes of the files are compared too. Anything else ends the run.
    """
    repo = Q.repository._Repository(b.services.t)
    parts = [
        p for p in rb.read_product(product, "aasx", "3.1").parts if p.role == "file"
    ]
    got = rb.retrieve(repo, wanted)
    got, _, files = rb.recover_files(repo, wanted, got, parts, mongodb_files=True)
    reordered = rb.align_named_children(wanted, got) if kind == "aasx-xml" else 0
    defaults = rb.restore_qualifier_defaults(wanted, got)
    same("BaSyx", wanted, got)
    return {
        "attachmentPaths": files,
        "qualifierKindWrittenOut": defaults,
        "groupsReordered": reordered,
    }


def same(where, wanted, got):
    """Named differences first, then every record as a whole, its order included."""
    changed = meaning.changes(wanted, got)
    need(changed == [], f"{where} changed: {changed[:5]}")
    need(rb.exact_counts(wanted, got)[2], f"{where} changed the order of something")


def in_aasx_server(image, product, wanted):
    with aasx_server.receiver(image, product) as target:
        repo = rb.Repository(target, authorization=None, timeout=90)
        got = rb.retrieve(repo, wanted)
    same("the AASX Server", wanted, got)
    return "the same"


def chain(b, image, name, kind, made, replaces):
    order, product, wanted, report = made
    opened = rb.read_product(product, "aasx", "3.1").environment
    same(f"{name}: the package", wanted, opened)
    if replaces:
        emptied(b, product)
    b.begin(f"{name}-{kind}", replaces, (order, product))
    b.together("store", sides=("supplier",))
    hops = {"basyx": in_basyx(b, product, wanted, kind)}
    hops["aasxServer"] = in_aasx_server(image, product, wanted)
    b.deal("inspect", replaces)
    need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")
    b.paired()
    sent = b.sent()
    # Connectors may start a transfer twice. The supplier then ends the spare one, and
    # `paired` has just shown that only the one in use is open.
    spare = sent.pop("terminate", 0)
    # A new entry each time, because the former revision was withdrawn before.
    want = {"upload": 1, "register": 1, "publish": 1}
    for step in ("negotiate", "transfer"):
        want[step] = 1 + b.asked_again(step)
    need(sent == want, f"sent: {sent}")
    # The bytes the buyer's worker downloaded, not the ones we sent. They come from
    # the buyer's own store, which no process of the supplier can reach.
    delivered = b.buyer.blobs.get(b.buyer.role, b.pins["productSha256"])
    need(delivered == product, "the buyer got something else")
    got = rb.read_product(delivered, "aasx", "3.1").environment
    same("the way to the buyer", wanted, got)
    receipts = {c.ops("inspect")[-1]["result"]["receiptSha256"] for c in b.companies}
    need(len(receipts) == 1, f"receipts differ: {receipts}")
    for company in b.companies:
        company.withdraw()
    b.together("withdraw")
    need(b.shut() and b.tidy(), "still reachable after withdrawal")
    b.summary()  # The next package counts its repeated requests from zero.
    # The template of the pump spells the IEC identifier differently. It stays as it is.
    text = SPELLED if name == "pump" else TEXT
    uses = {i: meaning.uses(got, i) for i in (PROPERTY, text)}
    kinds = [{(u["element"], u["reference"]) for u in found} for found in uses.values()]
    wanted_kinds = [
        {(element, "ExternalReference")}
        for element in ("Property", "MultiLanguageProperty")
    ]
    need(kinds == wanted_kinds, f"{name}: {kinds}")
    facts = meaning.facts(wanted)
    units = sum(
        k.startswith("unit")
        for place, f in facts.items()
        for k in f
        if place.startswith("concept ")
    )
    need((units > 0) == (name != "pump"), f"{name}: {units} units")
    return {
        "product": name,
        "format": kind,
        "revision": b.revision,
        "productSha256": b.pins["productSha256"],
        "orderSha256": b.pins["orderSha256"],
        "templates": b.pins["templates"],
        "origins": report["origins"],
        "misuseFound": report["misused"],
        "places": len(facts),
        "statements": sum(map(len, facts.values())),
        "units": units,
        "uses": uses,
        "meaning": meaning.digest(facts),
        "hops": hops,
        "sent": sent,
        "spareTransfersEnded": spare,
        "receiptSha256": receipts.pop(),
    }


def products(store):
    """All packages, made before any lab starts."""
    from app.main import app
    from fastapi.testclient import TestClient

    out = {}
    with TestClient(app) as client:
        for name in ("pump", "battery", *CLASSES):
            for kind in ("aasx-json", "aasx-xml"):
                made = (
                    pump(store, kind)
                    if name == "pump"
                    else authored(client, store, name, kind)
                )
                made[3]["origins"] = origins(store, made[3])
                out.setdefault(name, {})[kind] = made
    # The author's own words are not at hand for the pump. Its two packages, written
    # separately, at least have to say the same.
    first, second = (m[2] for m in out["pump"].values())
    same("the pump's second package", first, second)
    shells = {
        m["aasx-json"][2]["assetAdministrationShells"][0]["id"] for m in out.values()
    }
    need(len(shells) == len(out), f"products share an identity: {shells}")
    return out


def plan(image, name, made):
    """One product per lab, because BaSyx keeps one definition for each identifier."""

    def run(b):
        got, last = [], None
        for kind, one in made.items():
            got.append(chain(b, image, name, kind, one, last))
            last = b.revision
        return {"products": got}

    return run


def qualify(image, kit):
    with tempfile.TemporaryDirectory() as tmp:
        store = releases(Path(tmp).resolve())
        out, made = {"lookup": lookups(store)}, products(store)
    with ThreadPoolExecutor(2) as pool:
        runs = [pool.submit(Q.bench, plan(image, n, m), kit) for n, m in made.items()]
        done = [r.result() for r in runs]
    out["products"] = [one for d in done for one in d["products"]]
    refused = [d["refusedByTheFront"] for d in done]
    need(not any(any(r.values()) for r in refused), f"refused: {refused}")
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--kit", type=Path, required=True)
    p.add_argument("--aasx-server", required=True, help="sha256: id of the lab image")
    p.add_argument("--output")
    a = p.parse_args()
    started = time.monotonic()
    got = qualify(a.aasx_server, a.kit.resolve())
    got["aasxServer"] = a.aasx_server
    got["sources"] = Q.sources(
        *(p for p in HERE.glob("*.py") if not p.name.startswith("test_")),
        *(ROOT / "interop/aasx-server" / f for f in ("qualify.py", "build.py")),
        *(ROOT / "backend/scripts" / f"studio_{n}.py" for n in ("readback", "interop")),
        *(ROOT / "backend/tests" / f for f in BUILDERS),
    )
    got.update(ok=True, seconds=round(time.monotonic() - started))
    text = json.dumps(got, ensure_ascii=False, sort_keys=True, indent=1)
    if a.output:
        with open(a.output, "x") as f:
            f.write(text + "\n")
    print(text)
