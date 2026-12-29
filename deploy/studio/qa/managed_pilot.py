# SPDX-License-Identifier: MPL-2.0
"""Drive all twelve synthetic Phase A handoffs against a local managed image."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from database_lab import POSTGRES, DatabaseLab
from lab import KEYCLOAK
from rehearse import AXE, FRONTEND, ROOT, audit, image_id, is_sign_in_step, lab_config


def digest(data):
    return hashlib.sha256(data).hexdigest()


def substitute_unit(draft):
    from app.services.studio.models import compact, nodes

    payload = json.loads(draft)
    (pressure,) = (
        e
        for _, e in nodes(payload["environment"])
        if e.get("idShort") == "NominalPressure"
    )
    (unit,) = pressure["supplementalSemanticIds"]
    (key,) = unit["keys"]
    if key["value"] != "http://qudt.org/vocab/unit/BAR" or pressure["value"] != "6":
        raise ValueError("The pressure control has changed.")
    key["value"] = "http://qudt.org/vocab/unit/PA"
    return compact(payload)


def cases():
    from tests.studio_pilot import CASES, FIXTURES, agreement, unfinished

    pins = json.loads((FIXTURES / "phase-a/expected.json").read_text())
    if list(pins) != [case.name for case in CASES] or len(pins) != 12:
        raise ValueError("Expected all twelve Phase A controls.")
    inputs = []
    contracts = []
    for case in CASES:
        draft, value = unfinished(case)
        original = case.original()
        expected = pins[case.name]
        if digest(original) != expected["order"]:
            raise ValueError("The original buyer order changed.")
        parts = {
            p["path"]: [p["media"], p["size"], p["sha256"]]
            for p in json.loads(draft)["files"]
        }
        if len(parts) != expected["files"]:
            raise ValueError("Unexpected draft attachments.")
        record = {
            "name": case.name,
            "expected": expected,
            "agreement": base64.b64encode(agreement(case)).decode()
            if case.code == "02003"
            else None,
            "original": base64.b64encode(original).decode(),
        }
        inputs.append(
            {
                **record,
                "draft": base64.b64encode(draft).decode(),
                "changedUnitDraft": base64.b64encode(substitute_unit(draft)).decode()
                if record["agreement"]
                else None,
                "code": case.code,
                "value": value,
            }
        )
        contracts.append(
            {
                **record,
                "parts": parts,
            }
        )
    return inputs, contracts


_SETUP = {
    "Checking pilot denied page",
    "Checking pilot denied sign-in",
    "Checking pilot denied response",
    "Checking pilot issuer login",
    "Checking pilot issuer ready",
}
_CASE_STEP = re.compile(
    r"Checking P(?:0[1-9]|1[0-2]) (?:prepare buyer agreement|issue synthetic order through API|"
    r"restore draft|edit required business field|review original draft|review explicit order flags|"
    r"download delivery and receipt|inspect in fresh buyer profile|block changed product unit|"
    r"verify separate agreement)"
)
_DIALOG = re.compile(
    r"(Dialog check P(?:0[1-9]|1[0-2])-(?:en|de)-"
    r"(?:issuer-(?:select|entered|invalid|review|download)|(?:original|changed)-(?:select|selected|result))"
    r"-(?:320|1440)-overflow-[0-9]{1,6})-[A-Za-z0-9-]*"
)


def _browser_failure(errors: str) -> str:
    """Keep the last known stage and only a recognised sign-in detail."""
    stage, sign_in = "Browser setup", ""
    for line in errors.splitlines():
        if line in _SETUP or _CASE_STEP.fullmatch(line):
            stage, sign_in = line, ""
        elif dialog := _DIALOG.fullmatch(line):
            # The suffix contains arbitrary audit output.
            stage, sign_in = dialog[1], ""
        elif is_sign_in_step(line):
            sign_in = " " + line + "."
    return stage + " failed." + sign_in


def run_browser(lab, inputs):
    p = subprocess.run(
        ["node", str(FRONTEND / "scripts/managed-pilot.mjs")],
        cwd=ROOT,
        input=json.dumps(dict(lab_config(lab), cases=inputs, axe=str(AXE))) + "\n",
        text=True,
        capture_output=True,
        check=False,
        timeout=360,
    )
    if p.returncode:
        # Never pass OAuth callback URLs or unfiltered diagnostics to CI.
        raise RuntimeError(_browser_failure(p.stderr))
    result = json.loads(p.stdout)
    if result["orders"] != 6 or len(result["deliveries"]) != 12:
        raise ValueError("The browser run omitted an order or delivery.")
    check_screens(result["screens"])
    check_roles(result["quantityRoles"])
    check_issued_terms(result["issuedTerms"], inputs)
    return result


def check_roles(roles):
    if roles != {"issue": 403, "author": 403, "inspect": 415}:
        raise ValueError("Missing or incorrect quantity role checks.")


def check_issued_terms(proof, inputs):
    expected = [
        {
            "name": row["name"],
            "agreementSha256": digest(
                base64.b64decode(row["agreement"], validate=True)
            ),
            "requestsWhileEditing": 0,
        }
        for row in inputs
        if row["agreement"]
    ]
    if (
        len(expected) != 4
        or proof != expected
        or any(type(row["requestsWhileEditing"]) is not int for row in proof)
    ):
        raise ValueError("Check all four private agreement downloads.")


def check_screens(screens):
    expected = {
        (f"{case}-{language}-{variant}-{state}", width, height)
        for case, language in (
            ("P05", "en"),
            ("P06", "de"),
            ("P07", "en"),
            ("P08", "de"),
        )
        for variant in ("original", "changed")
        for state in ("select", "selected", "result")
        for width, height in ((1440, 900), (320, 225))
    }
    expected.update(
        (f"{case}-{language}-issuer-{state}", width, height)
        for case, language in (
            ("P05", "en"),
            ("P06", "de"),
            ("P07", "en"),
            ("P08", "de"),
        )
        for state in ("select", "entered", "invalid", "review", "download")
        for width, height in ((1440, 900), (320, 225))
    )
    observed = {(row["label"], row["width"], row["height"]) for row in screens}
    if (
        len(screens) != len(expected)
        or observed != expected
        or any(
            type(row["overflow"]) is not int
            or row["overflow"] not in (0, 1)
            or row["violations"] != []
            for row in screens
        )
    ):
        raise ValueError("Incomplete quantity inspection accessibility checks.")


def match_downloads(deliveries, contracts):
    if not contracts:
        raise ValueError("Missing pilot contracts.")
    matched = []
    for item, plan in zip(deliveries, contracts, strict=True):
        check = item["inspection"]
        if (
            item["name"] != plan["name"]
            or type(item["explicit"]) is not int
            or item["explicit"] < 0
            or not re.fullmatch(r"[a-f0-9]{64}", item["ordinary"])
            or (item["ordinary"] == check["sha256"]) != (item["explicit"] == 0)
            or check["originalSource"] != "file"
            or check["passed"] is not True
            or check["requestMatch"] != "matched"
            or check["reader"]["status"] != "passed"
            or check["original"]["sha256"] != plan["expected"]["order"]
            or check["sha256"] != plan["expected"]["product"]
            or digest(base64.b64decode(item["archive"], validate=True))
            != check["input"]["sha256"]
        ):
            raise ValueError("Mismatched or incomplete browser inspection.")
        matched.append(
            dict(
                plan,
                archive=item["archive"],
                deliverySha256=check["input"]["sha256"],
                inspection=check,
                combined=item.get("combined"),
                changedUnit=item.get("changedUnit"),
            )
        )
    return matched


def compare(deliveries, contracts, buyer):
    output = subprocess.run(
        [str(buyer), "-I", str(Path(__file__).with_name("pilot_buyer.py"))],
        input=json.dumps(contracts),
        text=True,
        capture_output=True,
        check=True,
        timeout=180,
    )
    return check_buyer(json.loads(output.stdout), deliveries, contracts)


def check_buyer(checks, deliveries, contracts):
    for result, item, plan in zip(checks, deliveries, contracts, strict=True):
        if (
            result["name"] != item["name"]
            or result["productSha256"] != plan["expected"]["product"]
            or result["zipSha256"] != plan["deliverySha256"]
            or result["attachments"] != plan["expected"]["files"]
            or result["buyerZip"] != "matched"
            or result["sharedInspectionFields"] != "matched"
            or result["barePackage"] != "passed"
            or result["differentOrder"] != "refused"
            or (
                plan["agreement"]
                and (
                    result["measurement"] != "matched"
                    or result["combinedReports"] != "matched"
                    or result["changedDeliveryUnit"] != "refused"
                    or result["differentUnit"] != "refused"
                    or result["agreementSha256"]
                    != digest(base64.b64decode(plan["agreement"], validate=True))
                )
            )
        ):
            raise ValueError("An independent buyer check is missing or changed.")
        result.update(
            orderSha256=plan["expected"]["order"],
            initialProductSha256=item["ordinary"],
            explicitOrderDefaults=item["explicit"],
            browserInspection="matched",
        )
    return checks


def save_synthetic(folder, reports, plans):
    from app.services.studio.received import unwrap_delivery

    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    for report, plan in zip(reports, plans, strict=True):
        name = plan["name"]
        order = base64.b64decode(plan["original"], validate=True)
        raw = base64.b64decode(plan["archive"], validate=True)
        (folder / f"{name}.request.json").write_bytes(order)
        (folder / f"{name}.buyer.zip").write_bytes(raw)
        (folder / f"{name}.aasx").write_bytes(unwrap_delivery(raw).product)
        (folder / f"{name}.inspection.json").write_text(
            json.dumps(report["inspection"]) + "\n"
        )
        if plan["agreement"]:
            (folder / f"{name}.quantities.inspection.json").write_text(
                json.dumps(report["combined"]) + "\n"
            )
            (folder / f"{name}.quantities.json").write_bytes(
                base64.b64decode(plan["agreement"], validate=True)
            )


def receipt_inputs(python, wheel, contracts):
    """Cross-check the separately installed verifier used for signed file receipts."""
    from file_receipt import installed_check

    if not contracts:
        raise ValueError("Missing pilot contracts.")
    payload = wheel.read_bytes()
    reports = []
    for plan in contracts:
        files = {
            "verifier.whl": payload,
            "order.json": base64.b64decode(plan["original"], validate=True),
            "delivery.zip": base64.b64decode(plan["archive"], validate=True),
        }
        if plan["agreement"]:
            files["agreement.json"] = base64.b64decode(plan["agreement"], validate=True)
        proof = installed_check(python, files)
        if (
            proof["originalSha256"] != plan["expected"]["order"]
            or proof["deliverySha256"] != plan["deliverySha256"]
            or proof["productSha256"] != plan["expected"]["product"]
            or type(proof["attachments"]) is not int
            or proof["attachments"] != plan["expected"]["files"]
            or proof["agreementSha256"]
            != (digest(files["agreement.json"]) if plan["agreement"] else None)
        ):
            raise ValueError("The receipt verifier disagreed with a browser delivery.")
        reports.append({"name": plan["name"], **proof})
    return {"wheelSha256": digest(payload), "checks": reports}


def measure(
    image: str, buyer: Path, save: Path | None = None, wheel: Path | None = None
):
    inputs, contracts = cases()
    current = image_id(image)
    proof = {
        "started": datetime.now(UTC).isoformat(),
        "scope": "Synthetic v2 orders submitted through the issue API. Agreement creation from the exact retained file, author edits, profile selection, download and buyer inspection use the managed UI. Separate installed wheel rechecks the exact bytes.",
        "image": current,
        "identityImage": KEYCLOAK,
        "databaseImage": POSTGRES,
    }
    with DatabaseLab() as lab:
        lab.start_web(current)
        result = run_browser(lab, inputs)
        proof.update(
            browser=result["browser"],
            orders=result["orders"],
            quantityRoles=result["quantityRoles"],
            issuedTerms=result["issuedTerms"],
            screens=result["screens"],
            audit=audit(lab, result["witness"]),
        )
    downloads = result["deliveries"]
    contracts = match_downloads(downloads, contracts)
    proof["cases"] = compare(downloads, contracts, buyer)
    if wheel is not None:
        proof["receiptInputs"] = receipt_inputs(buyer, wheel, contracts)
    if save is not None:
        save_synthetic(save, downloads, contracts)
    proof["finished"] = datetime.now(UTC).isoformat()
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--buyer-python", required=True, type=Path)
    parser.add_argument(
        "--buyer-wheel",
        type=Path,
        help="Recheck the installed package against this approved project wheel.",
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--save-synthetic",
        type=Path,
        help="New directory for these test deliveries, e.g. for local receiver checks.",
    )
    args = parser.parse_args()
    if args.output.exists() or (args.save_synthetic and args.save_synthetic.exists()):
        parser.error("Choose new output locations.")
    result = measure(
        args.image, args.buyer_python.absolute(), args.save_synthetic, args.buyer_wheel
    )
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
