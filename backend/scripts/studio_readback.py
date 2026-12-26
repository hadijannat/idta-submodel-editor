# SPDX-License-Identifier: MPL-2.0
"""Verify a local AAS repository against a reviewed AASX and the buyer's order.

Use only the identifiers and attachment bindings from the inspected reference.
The receiver is read-only. Report raw differences even when recovery succeeds.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import NoReturn

from app.services.studio.buyer_schema import MAX_REQUEST
from app.services.studio.inspection import inspect_receipt
from app.services.studio.model_codecs import serialize
from app.services.studio.package import MEDIA_TYPE, Part, pack
from app.services.studio.product_checks import read_product
from app.services.studio.safety import MAX_FILE, MAX_TOTAL, StudioError, digest
from app.services.studio.verifier import _read
from scripts import studio_interop as interop


class ReadbackError(StudioError):
    """Refusal carrying a fixed, public-safe message."""


def _bound(env, *, max_total: int | None = None) -> int:
    """Budget a GET response before comparing it; absent roots count as empty."""
    if not isinstance(env, dict):
        raise ReadbackError("The response is not a model environment.")
    mix = {k: env.get(k, []) for k in interop.ROOTS}
    for records in mix.values():
        if not isinstance(records, list) or not all(
            isinstance(record, dict) and isinstance(record.get("id"), str)
            for record in records
        ):
            raise ReadbackError("The response has a malformed model list.")
    try:
        if max_total is None:
            return interop._path_budget(mix)
        return interop._bound_model(mix, max_total=max_total)
    except interop.ComparisonLimit:
        raise
    except ValueError:
        raise ReadbackError("The response has a malformed model value.") from None


def exact_counts(expected, actual):
    wanted = interop._records(expected)
    found = interop._records(actual)
    exact = sum(
        1
        for key, record in wanted.items()
        if not key.startswith("!invalid:")
        and key in found
        and next(interop._differences(record, found[key], ""), None) is None
    )
    return exact, len(wanted), (exact == len(wanted) == len(found))


class Repository(interop.Receiver):
    """GET-only read-back receiver that records the latest response's Content-Type."""

    _content_types: list[str] | None = None

    def request(self, method, path, *args, **kwargs):
        if method != "GET":
            raise ReadbackError("Read-back permits GET only.")
        self._content_types = None
        return super().request(method, path, *args, **kwargs)

    def _read(self, response):
        self._content_types = list(response.headers.get_all("Content-Type") or [])
        return super()._read(response)

    def attachment(self, identifier: str, path: str) -> tuple[bytes, str]:
        code, content = self.request(
            "GET",
            f"/submodels/{interop.identifier_step(identifier)}/submodel-elements/"
            f"{urllib.parse.quote(path, safe='')}/attachment",
        )
        if code != 200:
            raise ReadbackError("Attachment was not returned.")
        types = self._content_types
        if not types or len(types) != 1:
            raise ReadbackError("Attachment needs exactly one Content-Type.")
        value = types[0]
        if len(value) > 128 or not MEDIA_TYPE.fullmatch(value):
            raise ReadbackError("Attachment Content-Type is invalid.")
        return content, value


def retrieve(receiver, expected: dict, *, with_blob_values: bool = False) -> dict:
    if not isinstance(with_blob_values, bool):
        raise ReadbackError("with_blob_values must be a bool.")
    if not isinstance(receiver, Repository) or not isinstance(expected, dict):
        raise ReadbackError("Read-back input is invalid.")
    budget = _bound(expected)
    present = [kind for kind in interop.ROOTS if kind in expected]
    environment: dict = {kind: [] for kind in present}
    try:
        routes = list(interop._routes(expected))
    except (KeyError, TypeError, AttributeError, UnicodeError):
        raise ReadbackError("Expected records are incomplete.") from None
    seen = set()
    for kind, identifier, route in routes:
        if not isinstance(identifier, str) or (kind, identifier) in seen:
            raise ReadbackError("Expected records are incomplete or duplicated.")
        seen.add((kind, identifier))
        # AAS Part 2 permits a response without embedded values by default.
        # Never retry with less data when the caller requires the full extent.
        if with_blob_values and kind == "submodels":
            route += "?extent=withBlobValue"
        status, body = receiver.json(route)
        if status != 200 or not isinstance(body, dict) or body.get("id") != identifier:
            raise ReadbackError("Read-back record did not match.")
        environment[kind].append(body)
    for kind in present:
        if len(environment[kind]) != len(expected.get(kind) or []):
            raise ReadbackError("Read-back is incomplete.")
    _bound(environment, max_total=budget)
    return environment


_NAME = r"[A-Za-z](?:[A-Za-z0-9_-]*[A-Za-z0-9_])?"
_ID_SHORT = re.compile(_NAME, re.ASCII)
_SEG = rf"{_NAME}(?:\[(?:0|[1-9][0-9]*)\])*"
_PATH = re.compile(rf"{_SEG}(?:\.{_SEG})*", re.ASCII)


def _file_nodes(env: dict) -> dict[tuple[str, str], dict]:
    subs = env.get("submodels", []) if isinstance(env, dict) else None
    if not isinstance(subs, list):
        raise ReadbackError("invalid environment")
    out: dict[tuple[str, str], dict] = {}
    seen: set[tuple[str, str]] = set()
    owners: set[str] = set()
    for sm in subs:
        owner = sm.get("id") if isinstance(sm, dict) else None
        if (
            not isinstance(owner, str)
            or not owner.strip()
            or owner in owners
            or any(ord(char) < 32 or ord(char) == 127 for char in owner)
        ):
            raise ReadbackError("Submodel identifiers are invalid or repeated.")
        owners.add(owner)
        for path, node in interop.elements(sm):
            key, raw = (owner, path), node.get("idShort")
            if (
                key in seen
                or not isinstance(path, str)
                or not _PATH.fullmatch(path)
                or (
                    "idShort" in node
                    if path.endswith("]")
                    else not (
                        isinstance(raw, str)
                        and len(raw) <= 128
                        and _ID_SHORT.fullmatch(raw)
                    )
                )
            ):
                raise ReadbackError("invalid element path")
            seen.add(key)
            if node.get("modelType") != "File":
                continue
            value = node.get("value")
            if value is not None and not isinstance(value, str):
                raise ReadbackError("invalid file value")
            media = node.get("contentType")
            if media is not None and (
                not isinstance(media, str)
                or not media.strip()
                or any(ord(c) < 32 or ord(c) == 127 for c in media)
            ):
                raise ReadbackError("invalid file media")
            out[key] = node
    return out


def recover_files(
    receiver,
    expected: dict,
    retrieved: dict,
    parts: list[Part],
    *,
    mongodb_files: bool = False,
) -> tuple[dict, list[Part], int]:
    def fail() -> NoReturn:
        raise ReadbackError("Recovered files did not match the original package.")

    restored = copy.deepcopy(retrieved)
    exp, got, res = _file_nodes(expected), _file_nodes(retrieved), _file_nodes(restored)
    if set(exp) != set(got) or set(got) != set(res):
        fail()

    by_path = {}
    for p in parts:
        if p.role != "file" or not isinstance(p.path, str) or p.path in by_path:
            fail()
        by_path[p.path] = p

    pat = re.compile(
        r"/tmp/basyx-temp[0-9]{1,20}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}"
        r"-[0-9a-f]{4}-[0-9a-f]{12}\.([A-Za-z0-9]{1,16})"
    )
    if not isinstance(mongodb_files, bool):
        fail()
    bare = re.compile(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}"
        r"-[0-9a-f]{12}\.([A-Za-z0-9]{1,16})"
    )
    aliases: dict[str, str]
    rebuilt, aliases, seen, moved = {}, {}, set(), 0

    for key in exp:
        ev, rv = exp[key].get("value"), got[key].get("value")
        if not isinstance(ev, str) or ev not in by_path:
            if rv != ev:
                fail()
            continue
        part = by_path[ev]
        if not isinstance(rv, str):
            fail()
        if rv != ev:
            m = pat.fullmatch(rv)
            if m is None and mongodb_files:
                m = bare.fullmatch(rv)
            last = ev.rsplit("/", 1)[-1]
            ext = last.rsplit(".", 1)[1] if "." in last else None
            if not m or m.group(1) != ext:
                fail()
        if aliases.setdefault(rv, ev) != ev:
            fail()
        if not (
            got[key].get("contentType") == exp[key].get("contentType") == part.media
        ):
            fail()
        content, media = receiver.attachment(*key)
        if not isinstance(content, (bytes, bytearray)) or not isinstance(media, str):
            fail()
        if (
            len(content) > MAX_FILE
            or media.lower() != part.media.lower()
            or content != part.content
        ):
            fail()
        rebuilt[ev] = Part(part.path, part.media, bytes(content))
        seen.add(ev)
        if rv != ev:
            res[key]["value"] = ev
            moved += 1

    if seen != set(by_path):
        fail()
    return restored, [rebuilt[p.path] for p in parts], moved


def align_named_children(expected: dict, restored: dict) -> int:
    """Restore uniquely named children within their parent and count changed groups."""
    count = 0

    def keyed(items):
        if not isinstance(items, list):
            return None
        out = {}
        for item in items:
            if not isinstance(item, dict):
                return None
            short, kind = item.get("idShort"), item.get("modelType")
            if (
                not isinstance(short, str)
                or len(short) > 128
                or not _ID_SHORT.fullmatch(short)
                or short in out
                or not isinstance(kind, str)
                or not kind
            ):
                return None
            out[short] = item
        return out

    def named(e_items, r_items):
        nonlocal count
        e_map, r_map = keyed(e_items), keyed(r_items)
        if e_map is None or r_map is None or e_map.keys() != r_map.keys():
            return
        if any(e_map[k]["modelType"] != r_map[k]["modelType"] for k in e_map):
            return
        ordered = [r_map[k] for k in e_map]
        if any(a is not b for a, b in zip(ordered, r_items)):
            r_items[:] = ordered
            count += 1
        for k in e_map:
            element(e_map[k], r_map[k])

    def element(e, r):
        kind = e.get("modelType")
        if kind != r.get("modelType"):
            return
        if kind == "SubmodelElementCollection":
            named(e.get("value"), r.get("value"))
        elif kind == "Entity":
            named(e.get("statements"), r.get("statements"))
        elif kind == "SubmodelElementList":
            ev, rv = e.get("value"), r.get("value")
            if isinstance(ev, list) and isinstance(rv, list) and len(ev) == len(rv):
                for a, b in zip(ev, rv):
                    if isinstance(a, dict) and isinstance(b, dict):
                        element(a, b)

    def ids(env):
        subs = env.get("submodels") if isinstance(env, dict) else None
        if not isinstance(subs, list):
            return None
        out = {}
        for sm in subs:
            ident = sm.get("id") if isinstance(sm, dict) else None
            if not isinstance(ident, str) or not ident.strip() or ident in out:
                return None
            out[ident] = sm
        return out

    e_subs, r_subs = ids(expected), ids(restored)
    if e_subs is None or r_subs is None or e_subs.keys() != r_subs.keys():
        return 0
    for ident, sm in e_subs.items():
        named(sm.get("submodelElements"), r_subs[ident].get("submodelElements"))
    return count


def restore_qualifier_defaults(expected: dict, restored: dict) -> int:
    count = 0

    def walk(e, r):
        nonlocal count
        if isinstance(e, dict) and isinstance(r, dict):
            if e.keys() != r.keys():
                return
            for key in e:
                q, rq = e[key], r[key]
                if (
                    key == "qualifiers"
                    and isinstance(q, list)
                    and isinstance(rq, list)
                    and len(q) == len(rq)
                ):
                    for a, b in zip(q, rq):
                        if (
                            isinstance(a, dict)
                            and isinstance(b, dict)
                            and "kind" not in a
                            and type(b.get("kind")) is str
                            and b["kind"] == "ConceptQualifier"
                        ):
                            rest = {k: v for k, v in b.items() if k != "kind"}
                            if (
                                a == rest
                                and next(interop._differences(a, rest, "$"), None)
                                is None
                            ):
                                del b["kind"]
                                count += 1
                walk(q, rq)
        elif isinstance(e, list) and isinstance(r, list) and len(e) == len(r):
            for a, b in zip(e, r):
                walk(a, b)

    walk(expected, restored)
    return count


def wire_order(expected, actual):
    if type(expected) is not type(actual):
        raise ReadbackError("The restored model does not match the reference.")
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            raise ReadbackError("The restored model does not match the reference.")
        return {key: wire_order(expected[key], actual[key]) for key in expected}
    if isinstance(expected, list):
        if len(expected) != len(actual):
            raise ReadbackError("The restored model does not match the reference.")
        return [wire_order(e, a) for e, a in zip(expected, actual)]
    if expected != actual:
        raise ReadbackError("The restored model does not match the reference.")
    return actual


def _bare_count(expected: dict, retrieved: dict) -> int:
    # recover_files already proved each changed name is a temporary path
    # or a bare UUIDv4 and verified each attachment's content and media.
    original = _file_nodes(expected)
    return sum(
        1
        for key, node in _file_nodes(retrieved).items()
        if node.get("value") != original[key].get("value") and "/" not in node["value"]
    )


def read_back(
    receiver,
    reference: bytes,
    order: bytes,
    *,
    mongodb_files: bool = False,
    with_blob_values: bool = False,
) -> tuple[dict, bytes | None]:
    if not isinstance(mongodb_files, bool):
        raise ReadbackError("mongodb_files must be a bool.")

    def verified(data):
        receipt = inspect_receipt(data, "aasx", order)
        reader = receipt.get("reader") if isinstance(receipt, dict) else None
        status = reader.get("status") if isinstance(reader, dict) else None
        if receipt.get("passed") is not True or status != "passed":
            raise ReadbackError("The package did not pass inspection.")
        return receipt

    receipt = verified(reference)
    product = read_product(reference, "aasx", receipt["target"])
    expected = product.environment
    retrieved = retrieve(receiver, expected, with_blob_values=with_blob_values)
    restored, parts, moved = recover_files(
        receiver, expected, retrieved, product.parts, mongodb_files=mongodb_files
    )

    bare_files = _bare_count(expected, retrieved) if mongodb_files else 0
    raw_count, records, raw_exact = exact_counts(expected, retrieved)
    aligned = (
        align_named_children(expected, restored) if product.format == "aasx-xml" else 0
    )
    qualifier_defaults = restore_qualifier_defaults(expected, restored)
    restored_count, _, restored_exact = exact_counts(expected, restored)
    report = {
        "referenceSha256": digest(reference),
        "rawExact": raw_exact,
        "rawExactRecords": raw_count,
        "restoredExactRecords": restored_count,
        "restoredQualifierDefaults": qualifier_defaults,
        "orderSha256": digest(order),
        "restoredExact": restored_exact,
        "records": records,
        "movedFiles": int(moved),
        "bareUuidFiles": int(bare_files),
        "mongodbFiles": mongodb_files,
        "alignedNamedArrays": aligned,
        "verifiedFiles": len(parts),
        "passed": False,
    }
    if not restored_exact:
        report["reason"] = "The restored model differs from the reference."
        return report, None
    encoding = product.format.split("-")[-1]
    model = serialize(wire_order(expected, restored), encoding, product.target)
    rebuilt = pack(model, encoding, parts)
    report["rebuiltSha256"] = digest(rebuilt)
    if rebuilt != reference:
        report["reason"] = "The rebuilt package differs from the reference."
        return report, None
    verified(rebuilt)
    report["passed"] = True
    return report, rebuilt


def passed_result(report: dict) -> dict:
    """The successful CLI record retained for a receiver countersignature."""
    return {"status": "passed", "reason": "The read-back matched.", "report": report}


def _emit(status, reason, report=None):
    doc = {"status": status, "reason": reason}
    if isinstance(report, dict):
        doc["report"] = report
    print(json.dumps(doc, sort_keys=True))


def main(argv=None) -> int:
    class _QuietParser(argparse.ArgumentParser):
        def error(self, message: str) -> NoReturn:
            raise SystemExit(2)

    p = _QuietParser(
        description="Read-only AASX read-back check against a loopback receiver."
    )

    for flag in ("--url", "--reference", "--order", "--out"):
        p.add_argument(flag, required=True)
    p.add_argument(
        "--with-blob-values",
        action="store_true",
        help="Request embedded Blob bytes on every individual submodel GET.",
    )
    try:
        a = p.parse_args(argv)
    except SystemExit as exc:
        if exc.code == 0:
            return 0
        _emit("refused", "Invalid arguments.")
        return 2
    ref, order, out = Path(a.reference), Path(a.order), Path(a.out)
    try:
        if (ref.suffix.lower(), order.suffix.lower(), out.suffix.lower()) != (
            ".aasx",
            ".json",
            ".aasx",
        ):
            raise ReadbackError("Unsupported file type.")
        if out.exists() or out.is_symlink() or not out.parent.is_dir():
            raise ReadbackError("Choose a new output file in an existing folder.")
        reference = _read(ref, MAX_TOTAL)
        request = _read(order, MAX_REQUEST)
        # Read-only: loopback receivers only, GET-only read-back.
        target = interop.loopback_target(a.url)
        receiver = Repository(target, authorization=None, timeout=120)
        report, data = read_back(
            receiver, reference, request, with_blob_values=a.with_blob_values
        )
    except (
        interop.ComparisonLimit,
        interop.ResponseLimit,
        OverflowError,
        MemoryError,
    ):
        _emit("refused", "A size or request limit was reached.")
        return 2
    except interop.Refused:
        _emit("refused", "The receiver address was refused.")
        return 2
    except ReadbackError as exc:
        _emit("refused", str(exc))
        return 2
    except (
        StudioError,
        RecursionError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
    ):
        _emit("refused", "The receiver or input returned invalid data.")
        return 2
    except OSError:
        _emit("error", "An input or output error occurred.")
        return 2
    passed = isinstance(report, dict) and report.get("passed") is True
    if not passed or not isinstance(data, bytes):
        _emit("mismatch", "The read-back did not match.", report)
        return 1
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, mode="wb", dir=out.parent, prefix=".partial-", suffix=".tmp"
        ) as stream:
            tmp = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(tmp, out)
    except FileExistsError:
        _emit("refused", "The output file already exists.")
        return 2
    except (OSError, ValueError, AttributeError, OverflowError, MemoryError):
        _emit("error", "The output could not be written.")
        return 2
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    print(json.dumps(passed_result(report), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
