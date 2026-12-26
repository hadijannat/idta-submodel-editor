# SPDX-License-Identifier: MPL-2.0
"""Compare a clean verifier installation to the HTTP API on the battery and pilot fixtures."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from app.main import app
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

PROBE = """
import importlib.util
import importlib.resources
import sys
from pathlib import Path
import idta_smt.verifier
if not Path(idta_smt.verifier.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
    raise SystemExit('verifier did not come from the clean virtual environment')
excluded = ('app', 'fastapi', 'starlette', 'uvicorn', 'celery', 'redis', 'openpyxl',
            'anthropic', 'openai', 'idta_smt.delivery', 'idta_smt.sources',
            'idta_smt.backup', 'idta_smt.handoff')
for name in excluded:
    if name in sys.modules or importlib.util.find_spec(name) is not None:
        raise SystemExit('unexpected installed module: ' + name)
print(importlib.resources.files('idta_smt').joinpath('inspection.schema.json').read_text())
"""

NO_READER = """
import runpy
import sys
sys.modules['basyx'] = None
sys.argv[0] = 'idta-smt'
runpy.run_module('idta_smt', run_name='__main__')
"""


def stable(report: dict) -> dict:
    return {k: v for k, v in report.items() if k != "checkedAt"}


def main() -> None:
    if not __debug__:
        raise RuntimeError(
            "The comparison requires Python assertions. Remove -O and PYTHONOPTIMIZE."
        )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "environment", type=Path, help="clean venv containing the installed wheel"
    )
    parser.add_argument(
        "examples", nargs="+", type=Path, help="directories from tests.studio_battery"
    )
    parser.add_argument(
        "--pilot",
        type=Path,
        help="directory from tests.studio_pilot or managed_pilot.py --save-synthetic",
    )
    args = parser.parse_args()
    binaries = args.environment.resolve() / ("Scripts" if os.name == "nt" else "bin")
    python = binaries / ("python.exe" if os.name == "nt" else "python")
    command = binaries / ("idta-smt.exe" if os.name == "nt" else "idta-smt")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    results = []
    with tempfile.TemporaryDirectory() as working, TestClient(app) as client:
        folder = Path(working)

        def run(*cmd, expect: int = 0) -> dict:
            child = subprocess.run(
                cmd, cwd=folder, env=env, capture_output=True, timeout=120, check=False
            )
            if child.returncode != expect:
                raise RuntimeError(
                    f"Verifier exited {child.returncode}, expected {expect}. "
                    f"{child.stderr.decode(errors='replace')[:240]}"
                )
            return json.loads(child.stdout)

        schema = run(python, "-I", "-c", PROBE)
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        battery = ("aas-3.1-json", "aas-3.1-xml", "aas-3.0-json")
        groups = [(directory, battery) for directory in args.examples]
        if args.pilot:
            groups.append((args.pilot, tuple(f"P{i:02}" for i in range(1, 13))))
        for group, slugs in groups:
            for slug in slugs:
                order = (group / f"{slug}.request.json").read_bytes()
                archive = group / f"{slug}.buyer.zip"
                original = folder / "original.json"
                original.write_bytes(order)

                def compare(
                    path: Path, expected: int, *, group=group, original=original
                ) -> dict:
                    response = client.post(
                        "/api/studio/inspect",
                        files={
                            "original": (original.name, original.read_bytes()),
                            "file": (path.name, path.read_bytes()),
                        },
                    )
                    result = run(
                        command, "inspect", original, path.resolve(), expect=expected
                    )
                    validator.validate(result)
                    if expected != 2:
                        assert (
                            datetime.fromisoformat(result["checkedAt"])
                            .utcoffset()
                            .total_seconds()
                            == 0
                        )
                    if expected == 2:
                        assert (
                            response.status_code == 422
                            and result["inspection"] == "refused"
                        )
                        assert result["message"] == response.json()["message"]
                    else:
                        assert response.status_code == 200 and result["passed"] == (
                            expected == 0
                        )
                        assert stable(result) == stable(response.json()), (
                            group,
                            path.name,
                        )
                    return result

                wrapped = compare(archive, 0)
                assert wrapped["requestMatch"] == "matched"
                saved = json.loads((group / f"{slug}.inspection.json").read_bytes())
                validator.validate(saved)
                from_browser = "originalSource" in saved
                if from_browser:
                    # managed_pilot uploads the buyer original in an empty profile.
                    assert group == args.pilot and saved.pop("originalSource") == "file"
                assert stable(wrapped) == stable(saved), (group, slug)
                bare = compare(group / f"{slug}.aasx", 0)
                assert (
                    bare["requestMatch"] == "bare"
                    and wrapped["sha256"] == bare["sha256"]
                )
                assert (
                    wrapped["sha256"]
                    == hashlib.sha256((group / f"{slug}.aasx").read_bytes()).hexdigest()
                )

                if group == args.pilot and slug in {"P05", "P06", "P07", "P08"}:
                    terms = (group / f"{slug}.quantities.json").resolve()

                    def quantities(
                        path: Path, expected: int, *, original=original, archive=archive
                    ) -> dict:
                        return run(
                            command,
                            "check-quantities",
                            original,
                            archive.resolve(),
                            path,
                            expect=expected,
                        )

                    verified = quantities(terms, 0)
                    assert (
                        verified["passed"]
                        and verified["productSha256"] == wrapped["sha256"]
                    )
                    assert (
                        verified["agreementSha256"]
                        == hashlib.sha256(terms.read_bytes()).hexdigest()
                    )
                    if from_browser:
                        combined = json.loads(
                            (group / f"{slug}.quantities.inspection.json").read_bytes()
                        )
                        assert combined["originalSource"] == "file"
                        assert combined["studioQuantityInspection"] == 1
                        assert combined["passed"] is True
                        assert (
                            combined["inspection"]["checkedAt"]
                            == combined["quantity"]["checkedAt"]
                        )
                        validator.validate(combined["inspection"])
                        assert stable(combined["inspection"]) == stable(wrapped)
                        assert stable(combined["quantity"]) == stable(verified)
                    different = json.loads(terms.read_bytes())
                    different["quantities"][0]["unitId"] = (
                        "http://qudt.org/vocab/unit/PA"
                    )
                    wrong = folder / "wrong-unit.json"
                    wrong.write_text(json.dumps(different))
                    refused = quantities(wrong, 1)
                    assert not refused["passed"]
                    assert refused["failures"] == [
                        {"index": 0, "reason": "unit-mismatch"}
                    ]

                changed = json.loads(order)
                changed["guides"][-1]["rules"][0]["values"] = ["urn:example:dpp:other"]
                original.write_text(json.dumps(changed))
                assert compare(archive, 1)["requestMatch"] == "different"
                incompatible = json.loads(order)
                incompatible["require"].append(
                    "unknown-term" if group == args.pilot else "definitions"
                )
                original.write_text(json.dumps(incompatible))
                assert compare(archive, 2)["code"] == "invalid-input"
                original.write_bytes(order)
                missing = run(
                    python,
                    "-I",
                    "-c",
                    NO_READER,
                    "inspect",
                    original,
                    archive.resolve(),
                    expect=1,
                )
                validator.validate(missing)
                assert (
                    not missing["passed"]
                    and missing["reader"]["reason"] == "ReaderUnavailable"
                )
                assert any(
                    i["severity"] == "error" and i["group"] == "buyer"
                    for i in missing["issues"]
                )
                results.append(
                    {
                        "fixture": group.name,
                        "case": slug,
                        "productSha256": wrapped["sha256"],
                        "reportsEqualExceptCheckedAt": [
                            "buyer.zip",
                            "aasx",
                            "different-order",
                        ],
                        "incompatibleOriginals": "refused",
                        "missingReader": "failed inspection",
                    }
                )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
