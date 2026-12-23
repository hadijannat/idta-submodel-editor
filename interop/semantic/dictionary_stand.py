# SPDX-License-Identifier: MPL-2.0
"""Both editors with licensed dictionaries, on this computer only.

The releases are synthetic. Their names and definitions are made up for this stand and
say nothing about ECLASS or IEC CDD. Only the shape of the identifiers is real.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import threading
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "interop/dataspace")]
from studio_stand import (  # noqa: E402
    AUDIENCE,
    CLIENT,
    HOST,
    sign_in_service,
    studio_app,
)

ORG = "supplier"
CANARY = "SYNTHETIC-CANARY"  # in every licensed text: must never leave the lookup
PROPERTY, TEXT = "0173-1#02-AAO677#004", "0112/2///61360_7#CBA031#001"
P = "semantic:private:"
READ, REVIEW = P + "read", P + "mapping:review"
PEOPLE = {
    "ann.engineer": [READ],
    "mia.manager": [READ, P + "history", P + "release", P + "mapping:propose"],
    "ben.reviewer": [READ, REVIEW],
    "cem.reviewer": [READ, REVIEW],
    "eve.outsider": [],
}


def entry(identifier, datatype, name, **more):
    return {
        "canonicalId": identifier,
        "canonicalIri": "https://example.com/synthetic/" + identifier.split("#")[-2],
        "kind": "property",
        "preferredName": f"{name} {CANARY}-NAME",
        "definition": f"{CANARY}-DEFINITION {name}. Made up for a test.",
        "datatypeHint": datatype,
        "unitHint": f"{CANARY}-UNIT",
        "synonyms": [f"{CANARY}-SYNONYM"],
        **more,
    }


def publish(store, folder, provider, version, entries):
    from scripts.semantic_release import main as command

    source = folder / f"{provider}-{version}.json"
    source.write_text(json.dumps(entries))
    base = ["--root", str(store), "--org", ORG, "--provider", provider]
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    given = ["--source", str(source), "--sha256", digest, "--version", version]
    given += ["--rights", "internal-use", "--licence", "SYNTHETIC"]
    given += ["--expires-at", "2099-01-01T00:00:00+00:00"]
    out = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()):
        if command(["publish", *base, *given]):
            raise SystemExit("the synthetic release was refused")
    with contextlib.redirect_stdout(out):
        command(["list", *base])
    found = json.loads(out.getvalue())["releases"]
    chosen = next(r["release_id"] for r in found if r["version"] == version)
    with contextlib.redirect_stdout(io.StringIO()):
        command(["activate", *base, "--release-id", chosen])


def template(path):
    """A template with a text, a number and a field without an identifier."""
    from basyx.aas import model
    from basyx.aas.adapter import aasx

    def cites(value):
        key = model.Key(model.KeyTypes.GLOBAL_REFERENCE, value)
        return model.ExternalReference((key,))

    count, name = "https://example.com/count", "https://example.com/name"
    fields = [
        model.Property("Power", model.datatypes.Double, 1.5),
        model.Property("Count", model.datatypes.Int, 2, semantic_id=cites(count)),
        model.MultiLanguageProperty(
            "Name",
            model.MultiLanguageTextType({"en": "Pump", "de": "Pumpe"}),
            semantic_id=cites(name),
        ),
    ]
    sub = model.Submodel(
        "https://example.com/template/1/0",
        fields,
        id_short="DictionaryTemplate",
        kind=model.ModellingKind.TEMPLATE,
        semantic_id=cites("https://example.com/template/1/0"),
    )
    shell = model.AssetAdministrationShell(
        model.AssetInformation(model.AssetKind.TYPE, "https://example.com/asset"),
        "https://example.com/shell",
        submodel={model.ModelReference.from_referable(sub)},
    )
    with aasx.AASXWriter(path) as writer:
        writer.write_aas(
            shell.id,
            model.DictObjectStore([shell, sub]),
            aasx.DictSupplementaryFileContainer(),
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True, help="a new, empty folder")
    p.add_argument("--dist", type=Path, default=ROOT / "frontend/dist")
    p.add_argument("--port", type=int, default=18082)
    a = p.parse_args()
    a.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = a.root.resolve()
    if any(root.iterdir()):
        p.error("the stand needs an empty folder")
    names = ("releases", "mappings", "local", "repository")
    store, mappings, local, repository = (root / name for name in names)
    for folder in (store, mappings, local, repository):
        folder.mkdir(mode=0o700)
    # A mirror of the template repository, so that the stand never asks GitHub.
    release = repository / "published/DictionaryTemplate/1/0"
    release.mkdir(parents=True)
    template(release / "DictionaryTemplate.aasx")
    power = entry(
        PROPERTY,
        "REAL_MEASURE",
        "Synthetic power",
        allowedValues=[{"value": "1.5", "label": f"{CANARY}-VALUE"}],
    )
    publish(store, root, "eclass", "2.0-synthetic", [power])
    publish(store, root, "eclass", "1.0-synthetic", [power])
    text = entry(TEXT, "STRING_TRANSLATABLE", "Synthetic designation")
    publish(store, root, "iec_cdd", "1.0-synthetic", [text])
    studio, issuer = f"http://{HOST}:{a.port}", f"http://{HOST}:{a.port + 1}"
    os.environ.update(
        SEMANTIC_RELEASES_ENABLED="true",
        SEMANTIC_RELEASE_ROOT=str(store),
        SEMANTIC_MAPPING_ROOT=str(mappings),
        TEMPLATE_REPO_DIR=str(repository),
        LOCAL_TEMPLATES_DIR=str(local),
        CACHE_DIR=str(root / "cache"),
        OIDC_ENABLED="true",
        OIDC_ISSUER_URL=issuer,
        OIDC_CLIENT_ID=CLIENT,
        OIDC_AUDIENCE=AUDIENCE,
    )
    from app.main import app as application

    people = sign_in_service(issuer, studio, ORG, PEOPLE)
    config = uvicorn.Config(people, HOST, a.port + 1, log_level="warning")
    threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()
    print(json.dumps({"studio": studio, "releases": "synthetic"}), flush=True)
    served = studio_app(application, a.dist, root / "unused")
    uvicorn.run(served, host=HOST, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
