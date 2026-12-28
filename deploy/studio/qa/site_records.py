# SPDX-License-Identifier: MPL-2.0
"""Load evidence from four independently signed, bounded local exports.

A trusted digest for each plan arrives separately. No embedded key or actor
label inside an export grants authority. The plan pins the four public keys.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROLES = ("register", "supplier", "buyer", "operator")
NAMESPACE = "idta-smt-site-window-v1"
FILE_NAMESPACES = {
    "buyer": "idta-smt-file-buyer-v1",
    "operator": "idta-smt-file-operator-v1",
}
REFUSAL_NAMESPACES = {
    "buyer": "idta-smt-pilot-refusals-buyer-v1",
    "operator": "idta-smt-pilot-refusals-operator-v1",
}
MIB = 1024 * 1024


class EvidenceProblem(ValueError):
    """Fixed diagnostic only. Never include a field value or external exception."""


def require(condition, reason):
    if not condition:
        raise EvidenceProblem(reason)


def fields(record, names):
    require(
        isinstance(record, dict) and set(record) == set(names.split()),
        "Missing or unexpected field.",
    )


def counter(value, minimum=0):
    require(type(value) is int and value >= minimum, "Invalid counter.")
    return value


def digest(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value),
        "Use lowercase SHA-256 or an opaque 32-byte identifier.",
    )
    return value


def utc(value):
    require(
        isinstance(value, str)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
        ),
        "Use UTC with whole seconds and a final Z.",
    )
    return datetime.fromisoformat(value)


def hash_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def _load(raw):
    def pairs(items):
        data = dict(items)
        require(len(data) == len(items), "Duplicate JSON field.")
        return data

    def reject(_):
        raise EvidenceProblem("Only integer numbers are allowed.")

    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=pairs,
        parse_float=reject,
        parse_constant=reject,
    )


def _read(path, limit):
    require(
        not path.is_symlink() and path.is_file(), "Expected an ordinary evidence file."
    )
    with path.open("rb") as source:
        raw = source.read(limit + 1)
    require(0 < len(raw) <= limit, "Empty or oversized evidence.")
    return raw


def public_signer(public_key):
    require(
        isinstance(public_key, str)
        and re.fullmatch(r"ssh-ed25519 [0-9A-Za-z+/]{68}", public_key),
        "Expected one Ed25519 public key without a comment.",
    )


def verify(
    role, public_key, raw, signature, *, file_receipt=False, pilot_refusals=False
):
    """Use only the signature and input bytes already read from the bundle."""
    require(role in ROLES, "Unknown export role.")
    require(not (file_receipt and pilot_refusals), "Choose one signature purpose.")
    if pilot_refusals:
        require(role in REFUSAL_NAMESPACES, "Unknown refusal witness.")
        namespace = REFUSAL_NAMESPACES[role]
    elif file_receipt:
        require(role in FILE_NAMESPACES, "Unknown file receipt role.")
        namespace = FILE_NAMESPACES[role]
    else:
        namespace = NAMESPACE
    public_signer(public_key)
    with tempfile.TemporaryDirectory() as work:
        signers, sig = Path(work) / "allowed", Path(work) / "signature"
        signers.write_text(
            f'{role} namespaces="{namespace}" {public_key}\n', encoding="ascii"
        )
        sig.write_bytes(signature)
        check = subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "verify",
                "-f",
                signers,
                "-I",
                role,
                "-n",
                namespace,
                "-s",
                sig,
            ],
            check=False,
            input=raw,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        require(check.returncode == 0, "A required export signature failed.")


def plan_bounds(plan: dict, phase: str, synthetic: bool):
    """Validate a pre-approved plan without reading or accepting any results."""
    fields(
        plan,
        "siteWindow evidenceClass phase site releaseSha256 profileSha256 deploymentSha256 "
        "configurationSha256 startUTC endUTC receiptSeconds minimumOrders scheduled maintenance "
        "restoreDrills publicKeys qualification",
    )
    require(counter(plan["siteWindow"]) == 1, "Unknown plan version.")
    require(
        plan["evidenceClass"] == ("synthetic" if synthetic else "field"),
        "Unexpected evidence class.",
    )
    require(
        phase in ("pilot", "routine") and plan["phase"] == phase,
        "Wrong observation phase.",
    )
    require(
        isinstance(plan["site"], str) and re.fullmatch(r"S[0-9]{2,6}", plan["site"]),
        "Use a site code.",
    )
    for key in ("release", "profile", "deployment", "configuration"):
        digest(plan[key + "Sha256"])
    start, end = utc(plan["startUTC"]), utc(plan["endUTC"])
    require(
        start.second == end.second == 0 and start < end,
        "Use a nonempty interval of whole UTC minutes.",
    )
    require(
        (end - start) <= timedelta(days=1096), "An export spans more than three years."
    )
    cutoff = end + timedelta(seconds=counter(plan["receiptSeconds"], 1))
    counter(plan["minimumOrders"], 200)
    drills = plan["restoreDrills"]
    require(
        isinstance(drills, list)
        and drills
        and all(
            isinstance(item, str) and re.fullmatch(r"D[0-9]{2,6}", item)
            for item in drills
        )
        and len(drills) == len(set(drills)),
        "Name every scheduled restore drill once.",
    )
    keys = plan["publicKeys"]
    fields(keys, " ".join(ROLES))
    require(len(set(keys.values())) == len(ROLES), "Assign one key per authority.")
    if phase == "pilot":
        require(
            plan["qualification"] is None,
            "A pilot cannot include a later release decision.",
        )
    else:
        decision = plan["qualification"]
        fields(decision, "qualifiedUTC decisionSha256 pilotPlanSha256")
        digest(decision["decisionSha256"])
        digest(decision["pilotPlanSha256"])
        require(
            utc(decision["qualifiedUTC"]) <= start,
            "Routine observation must follow qualification.",
        )
    return start, end, cutoff


def window(plan: dict, phase: str, synthetic: bool, now: datetime):
    start, end, cutoff = plan_bounds(plan, phase, synthetic)
    require(cutoff <= now, "Wait until the last receipt deadline has elapsed.")
    return start, end, cutoff


def read_plan(directory: Path, expected: str):
    raw = _read(directory / "plan.json", 2 * MIB)
    expected = digest(expected)
    require(hash_bytes(raw) == expected, "The plan does not match the independent pin.")
    return _load(raw)


def load(directory: Path, expected: str, phase: str, synthetic: bool):
    plan = read_plan(directory, expected)
    start, end, cutoff = window(plan, phase, synthetic, datetime.now(UTC))
    records, hashes = {}, {}
    for role in ROLES:
        try:
            data = _read(directory / (role + ".json"), 32 * MIB)
            signature = _read(directory / (role + ".json.sig"), 8192)
            verify(role, plan["publicKeys"][role], data, signature)
            export = _load(data)
        except EvidenceProblem as error:
            raise EvidenceProblem(f"Check the {role} export. {error}") from None
        fields(export, "planSha256 role cutoffUTC records")
        require(
            export["role"] == role
            and export["planSha256"] == expected
            and utc(export["cutoffUTC"]) == cutoff,
            "An export uses a different role, plan or cutoff.",
        )
        records[role] = export["records"]
        hashes[role] = hash_bytes(data)
    return plan, expected, start, end, cutoff, records, hashes
