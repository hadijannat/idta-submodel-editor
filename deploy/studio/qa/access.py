# SPDX-License-Identifier: MPL-2.0
"""Live access matrix for every managed route, file purpose and review mode."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from database_lab import POSTGRES, DatabaseLab
from lab import KEYCLOAK, ROLES
from rehearse import FRONTEND, ROOT, audit, image_id, is_sign_in_step, lab_config

ACCESS = Path(__file__).resolve().parents[1] / "access.json"
ACCOUNTS = ("anonymous", "denied", *ROLES, "full")
WORKSPACE = {"issue", "author", "inspect"}


def matrix():
    policy = json.loads(ACCESS.read_bytes())
    rows = policy["operations"]
    if policy["version"] != 1 or len(rows) != 22 or len({r["id"] for r in rows}) != 22:
        raise ValueError("Check every version 1 action once.")
    for row in rows:
        roles = row["roles"]
        if (
            set(row) != {"id", "method", "path", "roles"}
            or not re.fullmatch(r"[a-z][A-Za-z]{0,40}", row["id"])
            or row["method"] not in {"GET", "POST"}
            or not re.fullmatch(
                r"/(?:api/|ops/)[a-zA-Z0-9./@-]+(?:[?][a-zA-Z0-9=&]+)?", row["path"]
            )
            or ".." in row["path"]
            or not isinstance(roles, list)
            or not roles
            or len(set(roles)) != len(roles)
            or not set(roles) <= set(ROLES)
        ):
            raise ValueError("Invalid action or roles in the access policy.")
    return rows


def expected(account, row):
    if account == "anonymous":
        return 401
    assigned = WORKSPACE if account == "full" else {account}
    return 403 if assigned.isdisjoint(row["roles"]) else 200


def reconcile(checks, witness):
    actions = matrix()
    counts = Counter()
    seen = set()
    observed = {r["request"]: r for r in witness}
    if set(checks) != set(ACCOUNTS) or len(observed) != len(witness):
        raise ValueError("Missing or repeated browser evidence.")
    statuses = {}
    for account in ACCOUNTS:
        entries = checks[account]
        if set(entries) != {row["id"] for row in actions}:
            raise ValueError("A required action was missed.")
        statuses[account] = {}
        for row in actions:
            entry = entries[row["id"]]
            request = entry["request"]
            status = expected(account, row)
            path = row["path"].split("?")[0]
            route = re.sub(r"/(guides|requirements/fields)/[^/]+$", r"/\1/{code}", path)
            captured = observed.get(request, {})
            if (
                not re.fullmatch("[0-9a-f]{32}", request or "")
                or request in seen
                or entry.get("status") != status
                or captured.get("status") != status
                or captured.get("route") != route
                or captured.get("method") != row["method"]
            ):
                raise ValueError(
                    f"Access or observation mismatch for {account} / {row['id']}."
                )
            seen.add(request)
            counts[str(status)] += 1
            statuses[account][row["id"]] = status
    return {"byAccount": statuses, "statuses": dict(counts), "requests": len(seen)}


def fixtures():
    from app.routers import studio
    from app.services.studio.buyer_schema import BuyerV2
    from app.services.studio.models import compact
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from tests.studio_pilot import (
        CASES,
        FIXTURES,
        WRITER,
        agreement,
        build,
        delivery,
        unfinished,
    )

    # Generate only the synthetic upload bytes locally. Every permission and
    # every success postcondition is observed on the separate managed image.
    case = next(c for c in CASES if c.name == "P05")
    pins = json.loads((FIXTURES / "phase-a/expected.json").read_bytes())[case.name]
    data = build(case)
    service = FastAPI()
    service.include_router(studio.router)
    with TestClient(service) as client:
        product, archive = delivery(client, data)
    original = case.original()
    draft, _ = unfinished(case)
    terms = agreement(case)
    with ZipFile(FIXTURES / "p402/five-json.aasx") as package:
        environment = json.loads(package.read("aasx/data.json"))
    environment["assetAdministrationShells"][0]["assetInformation"]["assetType"] = (
        "urn:uuid:5f2c1a34-9b0e-4d57-8a61-0c3d7e9f4b20"
    )
    pump = json.dumps(environment).encode()
    if sha(product) != pins["product"] or sha(original) != pins["order"]:
        raise ValueError("The fixed P05 order or product changed.")
    attachment = data["files"][0]
    review = {**data, "writerProfile": WRITER}
    source = b"code,serial\nP402,0060\n"
    plant = (
        b'<CAEXFile xmlns="http://www.dke.de/CAEX" SchemaVersion="3.0" FileName="test.aml">'
        b'<InstanceHierarchy Name="Equipment"><InternalElement '
        b'ID="f490a7ef-d76c-42d1-891b-000000000001" Name="Device"/>'
        b"</InstanceHierarchy></CAEXFile>"
    )

    def file(name, raw):
        return [name, base64.b64encode(raw).decode()]

    compare = {
        "original": file("order.json", original),
        "file": file("delivery.zip", archive),
    }
    uploads = {
        "inspect": compare,
        "measure": {**compare, "agreement": file("terms.json", terms)},
        "partType": {"file": file("pump.json", pump)},
        "open": {"file": file("product.aasx", product)},
        "request": {"file": compare["original"]},
        "draft": {"file": file("draft.json", draft)},
        "delivery": {"file": compare["file"]},
        "attachment": {"file": [Path(attachment["path"]).name, attachment["data"]]},
        "source": {"file": file("source.csv", source)},
        "plant": {"file": file("test.aml", plant)},
    }
    bodies = {
        "issue": data["buyer"],
        "validate": data["buyer"],
        "product": review,
        "batch": {"rows": [review]},
        "send": {
            **review,
            "expectedSha256": pins["product"],
            # Send binds the reviewed model in schema field order. Inspection
            # separately verifies the untouched original file, including its order.
            "expectedBuyerSha256": sha(
                compact(BuyerV2.model_validate(data["buyer"]).model_dump())
            ),
        },
    }
    return {
        "actions": matrix(),
        "accounts": ACCOUNTS,
        "files": uploads,
        "bodies": bodies,
        "expected": {
            **pins,
            "terms": sha(terms),
            "pump": sha(pump),
            "file": attachment["sha256"],
            "csv": sha(source),
        },
    }


def sha(data):
    return hashlib.sha256(data).hexdigest()


_STAGES = {
    "openPage",
    "signInButton",
    "login",
    "sessionStatus",
    "catalogueReady",
    "startupTrace",
    "closePage",
    "requestTrace",
}


def _browser_failure(errors: str, actions: list[dict]) -> str:
    """Report one known operation or startup phase, without raw browser output."""
    operations = {item["id"] for item in actions}
    stage, detail, phase = "Access setup", "", ""
    for line in errors.splitlines():
        if line.startswith(("Access ", "Check ")):
            words = line.split(" ")
            if len(words) != 3 or words[1] not in ACCOUNTS:
                continue
            prefix, account, step = words
            if prefix == "Access" and step in _STAGES:
                stage, detail, phase = line, "", step
            elif prefix == "Check" and step in operations:
                stage, detail, phase = line, "", ""
        elif phase == "login" and is_sign_in_step(line):
            detail = " " + line + "."
        elif phase == "signInButton" and re.fullmatch(
            r"Session config (?:missing|multiple|[1-5][0-9]{2})", line
        ):
            detail = " " + line + "."
    return stage + " failed." + detail


def measure(image):
    app = image_id(image)
    data = fixtures()
    with DatabaseLab() as site:
        site.start_web(app)
        run = subprocess.run(
            ["node", FRONTEND / "scripts/studio-access.mjs"],
            cwd=ROOT,
            input=json.dumps({**lab_config(site), **data}) + "\n",
            text=True,
            capture_output=True,
            timeout=240,
            check=False,
        )
        if run.returncode:
            raise RuntimeError(_browser_failure(run.stderr, data["actions"]))
        result = json.loads(run.stdout)
        checks = reconcile(result["checks"], result["witness"])
        trace = audit(site, result["witness"])
    return {
        "image": app,
        "identityImage": KEYCLOAK,
        "databaseImage": POSTGRES,
        "browser": result["browser"],
        "policySha256": sha(ACCESS.read_bytes()),
        "operations": matrix(),
        **checks,
        "audit": trace,
        "scope": "Synthetic managed service with browser monitor role. Dedicated machine access has a separate rehearsal.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report path.")
    result = measure(args.image)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
