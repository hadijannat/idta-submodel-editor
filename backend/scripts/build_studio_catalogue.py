"""Build the offline Studio catalogue from a local submodel-templates Git checkout.

Run from backend with python -m scripts.build_studio_catalogue /path/to/checkout.
Reads Git objects, never the working tree or network. Probes use synthetic data.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import logging
import re
import subprocess
from collections import defaultdict
from itertools import groupby
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi import UploadFile

from app.errors import APIError
from app.routers.editor import upload_aasx
from app.routers.export import export_submodel
from app.schemas.form_data import SubmodelFormData
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.studio.delivery import inspect, review
from app.services.studio.handoff import deliver, open_delivery
from app.services.studio.models import RESOURCES, catalogue, verify_model
from app.services.studio.safety import StudioError, digest
from app.services.template_repo import RepoFile, TemplateRepoIndex
from scripts.audit_template_coverage import (
    compare_preservation,
    generate_default_form_data,
    generate_required_form_data,
    instance_export_problems,
)

UPSTREAM = "e629f8ecfa05253b0e3b3e9aa1e2307404855bdd"
OUTPUT = RESOURCES / "idta-catalogue.json"
SAMPLE = re.compile(r"(?<![a-z0-9])(?:example|sample|demo|filled)(?![a-z0-9])", re.I)


def repository(root: Path) -> dict[str, bytes]:
    """Use the exact commit, even if the checkout has moved or has local edits."""

    def git(*args: str, data: bytes = b"") -> bytes:
        return subprocess.check_output(["git", "-C", str(root), *args], input=data)

    tree = git(
        "ls-tree", "-r", "-z", UPSTREAM, "--", "published", "deprecated", "README.md"
    )
    paths = {}
    for entry in tree.split(b"\0")[:-1]:
        info, raw = entry.split(b"\t", 1)
        mode, kind, oid = info.split()
        name = raw.decode()
        if kind != b"blob" or not mode.startswith(b"100"):
            raise ValueError(f"Unexpected repository entry {name}")
        paths[name] = oid
    # Keep PDF paths for the source links without loading the PDF contents.
    files = dict.fromkeys(paths, b"")
    payloads = [
        p for p in paths if p == "README.md" or p.lower().endswith((".json", ".aasx"))
    ]
    batch = io.BytesIO(
        git("cat-file", "--batch", data=b"".join(paths[p] + b"\n" for p in payloads))
    )
    for path in payloads:
        sha, kind, size = batch.readline().split()
        if sha != paths[path] or kind != b"blob":
            raise ValueError(f"Missing {path}")
        files[path] = batch.read(int(size))
        if batch.read(1) != b"\n":
            raise ValueError(f"Incomplete {path}")
    return files


def release_table(readme: bytes) -> dict[str, tuple[str, str]]:
    """Match paths, not just numbers. One number may have several parts or versions."""
    result = {}
    for line in readme.decode().splitlines():
        if line.startswith(("| Published |", "| Deprecated |")):
            _, _, number, link, *_ = [cell.strip() for cell in line.split("|")]
            title, url = link[1:-1].split("](")
            folder = unquote(url.split("/tree/main/")[1])
            number = number.removeprefix("IDTA ") or "ZVEI"
            result[folder] = (
                number,
                re.sub(r"\s*\(Version [^)]+\)\s*$", "", title).strip(),
            )
    return result


def file_info(path: str, data: bytes) -> dict:
    name = Path(path).name
    fmt = name.rsplit(".", 1)[-1].lower()
    try:
        # Opening a template is deliberately separate from approval of a product.
        source = inspect(data, fmt)["source"]
        opened = source["sha256"] == digest(data)
    except StudioError:
        opened = False
    return dict(
        name=name,
        bytes=len(data),
        sha256=digest(data),
        opens=opened,
        sample=bool(SAMPLE.search(name)),
    )


def sample_values(schema: dict, form: dict) -> None:
    """Use a real text file for required files, and preserve declared identifiers."""
    kind = schema.get("modelType")
    # The required-value generator only fills business data. Like the classic
    # form, pass through semantic references. Explicit null would clear them.
    for key in ("semanticId", "semanticIdListElement"):
        if schema.get(key):
            form.setdefault(key, schema[key])
    if kind == "File" and form.get("value") == "file://example.txt":
        form["value"] = (
            f"https://raw.githubusercontent.com/admin-shell-io/submodel-templates/{UPSTREAM}/LICENSE.txt"
        )
    if (
        kind == "Property"
        and schema.get("valueType") in ("xs:long", "xs:unsignedLong")
        and form.get("value") == "Example"
    ):
        form["value"] = "1"
    if (
        kind == "ReferenceElement"
        and form.get("value") == "urn:example"
        and str(schema.get("value")).startswith(("urn:", "https://", "http://"))
    ):
        form["value"] = schema["value"]
    if (
        kind == "Entity"
        and "SELF_MANAGED" in str(schema.get("entityType")).upper()
        and schema.get("globalAssetId")
        and not form.get("globalAssetId")
    ):
        form["globalAssetId"] = schema["globalAssetId"]
    for key in ("statements", "elements", "annotations"):
        values = form.get(key) or {}
        for element in schema.get(key) or []:
            if element.get("idShort") in values:
                sample_values(element, values[element["idShort"]])
    for i, row in enumerate(form.get("items") or []):
        elements = schema.get("items") or []
        sample_values(
            elements[i] if i < len(elements) else schema.get("itemTemplate") or {}, row
        )


def transfer(data: bytes) -> tuple[str, list[str]]:
    """Check a reader-only request against the unedited output of the classic editor."""
    try:
        opened = inspect(data, "aasx")
    except StudioError:
        return "ineligible", []
    try:
        env = opened["environment"]
        if len(env.get("assetAdministrationShells", [])) > 1 or any(
            s.get("kind") == "Template" for s in env.get("submodels", [])
        ):
            return "ineligible", []
        buyer = dict(
            schemaVersion=1,
            name="Synthetic review",
            version="1",
            template="any",
            languages=[],
            target=opened["source"]["target"],
            format=opened["source"]["format"],
            require=["reader"],
        )
        payload = dict(environment=env, files=opened["files"], buyer=buyer)
        report, product = review(payload, set(), include_data=False)
        if not product or not report["ready"]:
            groups = {
                item["group"]
                for item in report["issues"]
                if item["severity"] == "error"
            }
            return "blocked", sorted(groups)
        bundle = deliver(dict(payload, expectedSha256=digest(product)), set())
        result = open_delivery(base64.b64decode(bundle["data"], validate=True))
        if (
            result["environment"] != env
            or result["source"]["sha256"] != digest(product)
            or result["delivery"]["buyer"] != buyer
        ):
            raise ValueError("Buyer ZIP changed on read-back")
        return "reopened", []
    except StudioError:
        return "blocked", ["package"]


class LocalTemplate:
    def __init__(self, data: bytes):
        self.data = data

    async def fetch_template_aasx(self, _path: str) -> bytes:
        return self.data


async def probe(data: bytes) -> dict:
    parser = ParserService()
    result = dict(
        schema=False,
        preserved=False,
        exported=False,
        reopened=False,
        reader=False,
        instance=False,
        model=False,
        transfer="ineligible",
        blockers=[],
    )
    try:
        schema = parser.parse_aasx_to_ui_schema(data)
        result["schema"] = True
        result["idShort"] = schema.get("idShort", "")
        result["semanticId"] = schema.get("semanticId") or ""
        result["readWarnings"] = len(schema.get("readWarnings", []))
        result["fields"] = [
            s.get("idShort") for s in schema.get("elements", []) if s.get("idShort")
        ]
        try:
            copy = HydratorService().hydrate_submodel(
                data, generate_default_form_data(schema), "template"
            )
            checked = compare_preservation(schema, parser.parse_aasx_to_ui_schema(copy))
            result["preserved"] = all(checked.values())
        except (ValueError, KeyError, TypeError):
            logging.warning("Template round trip failed for %s", result["idShort"])
        form = generate_required_form_data(schema)
        sample_values(schema, form)
        response = await export_submodel(
            "local",
            SubmodelFormData.model_validate(form),
            fetcher=LocalTemplate(data),
            hydrator=HydratorService(),
            parser=parser,
        )
    except (APIError, ValueError):
        return result
    output = bytes(response.body)
    result["exported"] = True
    uploaded = await upload_aasx(
        UploadFile(io.BytesIO(output), filename="probe.aasx"), parser
    )
    result["reopened"] = bool(
        uploaded.success
        and uploaded.schema_
        and uploaded.schema_.get("idShort") == schema.get("idShort")
    )
    store = model.DictIdentifiableStore()
    try:
        with aasx.AASXReader(io.BytesIO(output), failsafe=False) as reader:
            reader.read_into(store, aasx.DictSupplementaryFileContainer())
        result["reader"] = any(isinstance(item, model.Submodel) for item in store)
        result["instance"] = result["reader"] and not instance_export_problems(
            store, schema.get("submodelId")
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        logging.warning("Reader rejected %s: %s", result["idShort"], type(exc).__name__)
    with ZipFile(io.BytesIO(output)) as package:
        try:
            result["model"] = not verify_model(
                json.loads(package.read("aasx/data.json")), "3.1"
            )
        except StudioError:
            pass
    result["transfer"], result["blockers"] = transfer(output)
    return result


async def build(files: dict[str, bytes]) -> dict:
    index = TemplateRepoIndex(RepoFile(p) for p in files)
    table = release_table(files["README.md"])
    by_path: dict[str, list[str]] = defaultdict(list)
    for path in sorted(files):
        if path.lower().endswith((".aasx", ".json")):
            by_path[path.rsplit("/", 1)[0]].append(path)
    entries = []
    for status in ("published", "deprecated"):
        for family in index.entries(status):
            for _, group in groupby(family.versions, lambda v: v.version[:2]):
                versions = list(group)
                current = versions[0]
                # The Digital Product Passport release is present only in the Git tree.
                number, title = table.pop(
                    current.path, (family.idta_number, family.title)
                )
                if not number:
                    raise ValueError(f"No identifier for {current.path}")
                releases = []
                for v in versions:
                    if not v.aasx:
                        raise ValueError(f"No AASX for {v.path}")
                    sources = [file_info(p, files[p]) for p in by_path.pop(v.path)]
                    releases.append(
                        dict(
                            version=v.label,
                            path=v.path,
                            primary=v.aasx.name,
                            pdf=v.pdf.path if v.pdf else None,
                            files=sources,
                            checks=await probe(files[v.aasx.path]),
                        )
                    )
                entries.append(
                    dict(
                        number=number,
                        title=title,
                        name=family.name,
                        status=status,
                        releases=releases,
                    )
                )
    if table or by_path:
        raise ValueError(f"Unmatched releases: {list(table)} and {list(by_path)}")
    entries.sort(
        key=lambda e: (
            e["status"] != "published",
            e["number"],
            e["name"],
            e["releases"][0]["version"],
        )
    )
    for code, pin in catalogue().items():
        matches = [
            r
            for e in entries
            if e["number"] == code and e["status"] == "published"
            for r in e["releases"]
            if r["version"] == pin["version"]
            and r["checks"].get("semanticId") == pin["semanticId"]
            and any(
                f["sha256"] == pin["sha256"] and f["opens"] and not f["sample"]
                for f in r["files"]
            )
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one matching source for guided IDTA {code}")
    return dict(commit=UPSTREAM, entries=entries)


def render(result: dict) -> str:
    # Each release is one line, so a change to a patch is visible in a Git diff.
    rows = []
    for item in result["entries"]:
        entry = item.copy()
        releases = entry.pop("releases")
        lines = [
            json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in releases
        ]
        rows.append(
            json.dumps(entry, ensure_ascii=False)[:-1]
            + ', "releases": [\n'
            + ",\n".join(lines)
            + "\n]}"
        )
    return (
        '{"commit": "'
        + result["commit"]
        + '", "entries": [\n'
        + ",\n".join(rows)
        + "\n]}\n"
    )


def drift_report(current: bytes, regenerated: dict) -> str:
    """Identify changed releases even when the pass totals are unchanged."""

    def releases(document: dict) -> dict:
        return {
            release["path"]: (entry["number"], release)
            for entry in document["entries"]
            for release in entry["releases"]
        }

    before = releases(json.loads(current))
    after = releases(regenerated)
    changes = []
    for path in sorted(before.keys() | after.keys()):
        if before.get(path) == after.get(path):
            continue
        number, release = after[path] if path in after else before[path]
        if path not in before or path not in after:
            reason = "added" if path in after else "removed"
        else:
            old = before[path][1]["checks"]
            new = after[path][1]["checks"]
            fields = sorted(
                k for k in old.keys() | new.keys()
                if k not in old or k not in new or old[k] != new[k]
            )
            reason = ", ".join(fields) or "metadata"
        changes.append(f"{number}@{release['version']} ({reason})")
    return "Studio catalogue is out of date. " + (
        f"{len(changes)} changed releases: " + ", ".join(changes)
        if changes else "Check the upstream pin, ordering, metadata and formatting."
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("checkout", type=Path)
    cli.add_argument(
        "--check", action="store_true", help="Fail if the checked-in catalogue differs."
    )
    args = cli.parse_args()
    result = asyncio.run(build(repository(args.checkout)))
    output = render(result)
    if args.check:
        current = OUTPUT.read_bytes()
        if current != output.encode():
            raise SystemExit(drift_report(current, result))
    else:
        OUTPUT.write_bytes(output.encode())
    print(f"Verified {len(result['entries'])} release lines at {UPSTREAM}.")
