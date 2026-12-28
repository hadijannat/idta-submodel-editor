# SPDX-License-Identifier: MPL-2.0
"""Recalculate the paired lab result from redacted samples. Python 3.11+, stdlib only.

Use the reviewed copy of this file, an independently verified image ID and,
when available, both file hashes from a separate trusted record. The original
private logs, identity service and client checks are outside this review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
from collections import Counter
from datetime import datetime
from pathlib import Path

PROFILES = {
    "preflight": (25, 3),
    "eight-hours": (25, 961),
    "burst": (50, 11),
    "twenty-four-hours": (25, 2881),
}
NAMES = ("one-json", "one-xml", "five-json", "five-xml")
# SHA-256 of the sorted compact JSON metadata for the four reviewed inputs,
# including the request and browser payload hashes. No request bodies here.
PAYLOADS = "deecb3dcb77e16b7ccedf228ac351bdd19af5447da7cbe39301ce9047d5c178d"
KEYCLOAK = "quay.io/keycloak/keycloak@sha256:5a236ae4dd8ece77490115bace15a11a4d15e9cbcf58a490b95a7da2cd71d32a"
DATABASE = "postgres:18-bookworm@sha256:d010eedf02d9fddccef1645e12d6ea4154b2b412606e130bc2149740613fcbc0"
ROUTING = "Loopback TCP round robin per connection, TLS to each replica, no retry"
SCOPE = (
    "Disposable loopback HTTPS. Concurrent Chromium contexts with distinct synthetic "
    "Keycloak accounts. Authenticated review only. TLS to the local container. No site or WAN."
)
METHOD = (
    "Fixed waves every 30 s. Rotate four reviewed pump payloads. Latency runs from browser "
    "fetch to full response bytes. Nearest-rank percentiles use validated HTTP 200 responses. "
    "Check every returned AASX length and SHA-256, round trip and independent reader. Status 0 "
    "means no complete response. Authorization is timed separately."
)
RECOVERY = (
    "Same host, private temporary files. Review route only. Browser IDs and outcomes "
    "compared with service events. No identity-store, site or off-host recovery."
)
MAX_SAMPLES = 16 * 1024**2
MAX_REPORT = 128 * 1024


class Invalid(ValueError):
    """Only fixed messages may cross the command-line boundary."""


def check(ok, message="Unexpected or inconsistent trial fields."):
    if not ok:
        raise Invalid(message)


def read_file(path: Path, limit: int) -> bytes:
    check(stat.S_ISREG(path.lstat().st_mode), "Expected a regular file.")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit)
        data = stream.read(limit + 1)
        check(len(data) == info.st_size, "File size changed during review.")
        return data


def pairs(entries):
    item = dict(entries)
    check(len(entries) == len(item), "Duplicate JSON field.")
    return item


def decode(raw):
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    check(type(obj) is dict)
    return obj


def encoded(obj):
    # Comparing encoded JSON also distinguishes booleans from integers.
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def integer(value, minimum=0):
    check(type(value) is int and minimum <= value < 2**53)
    return value


def duration(value):
    check(type(value) in (float, int) and 0 <= value < 2**53 and math.isfinite(value))
    return value


def clock(text):
    check(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", text
        )
    )
    return round(datetime.fromisoformat(text).timestamp() * 1000)


def profile(header, plan, image):
    check(plan in PROFILES and re.fullmatch("sha256:[0-9a-f]{64}", image))
    users, _ = PROFILES[plan]
    platform = header["platform"]
    check(re.fullmatch(r"(Linux|Darwin) [a-zA-Z0-9_-]{1,32}", platform))
    tls = integer(header["identityProfile"]["tlsConnectionsAtStart"], 1)
    check(digest(encoded(header["payloads"])) == PAYLOADS, "Unreviewed payloads.")
    expected = {
        "type": "trial",
        "image": image,
        "plan": plan,
        "identity": KEYCLOAK,
        "identityProfile": {
            "mode": "start",
            "database": DATABASE,
            "tlsConnectionsAtStart": tls,
        },
        "platform": platform,
        "replicas": 2,
        "routing": ROUTING,
        "limitScope": "Per replica",
        "cpuLimit": 2.0,
        "memoryLimitBytes": 1536 * 1024**2,
        "users": users,
        "waveIntervalMs": 30000,
        "payloads": header["payloads"],
        "scope": SCOPE,
        "method": METHOD,
    }
    check(encoded(header) == encoded(expected), "Wrong trial profile, image or plan.")


def distribution(rows):
    times = sorted(r["ms"] for r in rows if r["verified"])

    def value(p):
        return times[(p * len(times) - 1) // 100] if times else None

    return {
        "count": len(rows),
        "verified": len(times),
        "p50Ms": value(50),
        "p95Ms": value(95),
        "p99Ms": value(99),
        "maxMs": value(100),
    }


def session(event, users, *, renew):
    expected = {
        "type": "sessions",
        "users": users,
        "renew": renew,
        "elapsedMs": integer(event["elapsedMs"]),
    }
    check(encoded(expected) == encoded(event), "Invalid sign-in record.")


def validate_wave(wave, index, users, begin, end):
    check(
        set(wave)
        == {"type", "wave", "rows", "spreadMs", "overlapMs", "driftMs", "elapsedMs"}
    )
    check(
        wave["type"] == "wave" and integer(wave["wave"]) == index,
        "Missing or reordered wave.",
    )
    elapsed = integer(wave["elapsedMs"])
    check(integer(wave["driftMs"], -86_400_000) == elapsed - 30000 * index)
    rows = wave["rows"]
    check(isinstance(rows, list) and len(rows) == users, "Incomplete wave.")
    for j, row in enumerate(rows):
        check(set(row) == {"case", "at", "ms", "status", "verified"})
        check(row["case"] == NAMES[(index + j) % 4], "Wrong workload rotation.")
        code = integer(row["status"])
        check(code == 0 or 100 <= code <= 599)
        check(type(row["verified"]) is bool and (code == 200 or not row["verified"]))
        at = integer(row["at"])
        check(at + duration(row["ms"]) <= end + 5000)
    first, last = min(r["at"] for r in rows), max(r["at"] for r in rows)
    check(abs(first - begin - elapsed) < 5000, "Sample and trial clocks diverged.")
    check(integer(wave["spreadMs"]) == last - first)
    overlap = min(r["at"] + r["ms"] for r in rows) - last
    check(integer(wave["overlapMs"], -86_400_000) == math.floor(overlap + 0.5))


def timeline(events, users, count):
    session(events[1], users, renew=False)
    start, finish = events[2], events[-1]
    check(set(start) == {"type", "utc", "browser"} and start["type"] == "start")
    check(re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){3}", start["browser"]))
    check(set(finish) == {"type", "utc", "elapsedMs"} and finish["type"] == "finish")
    begin, end = clock(start["utc"]), clock(finish["utc"])
    check(abs(end - begin - integer(finish["elapsedMs"])) < 5000)
    waves, renewals = [], set()
    for event in events[3:-1]:
        i = len(waves)
        if event["type"] == "sessions":
            check(0 < i < count and i not in renewals)
            session(event, users, renew=True)
            renewals.add(i)
            continue
        validate_wave(event, i, users, begin, end)
        check(not waves or event["elapsedMs"] >= waves[-1]["elapsedMs"])
        waves.append(event)
    check(len(waves) == count and renewals, "Incomplete series or missing renewal.")
    if count <= 11:
        check(count // 2 in renewals, "Missing midpoint sign-in.")
    check(finish["elapsedMs"] >= waves[-1]["elapsedMs"])
    return waves, 1 + len(renewals)


def recovery(audit, rows, users, count):
    """Check aggregate recovery claims. The private event streams stay local."""
    replicas = audit["reviewsByReplica"]
    check(isinstance(replicas, list) and len(replicas) == 2)
    balanced = integer(audit["wavesUsingAllReplicas"])
    check(
        balanced <= count and sum(integer(n, balanced) for n in replicas) == len(rows)
    )
    incident = integer(audit["cutoffEpochSeconds"])
    latest = integer(audit["latestEventEpochSeconds"])
    witness = max(int((r["at"] + r["ms"]) / 1000) for r in rows)
    check(abs(latest - witness) <= 30 and max(latest, witness) <= incident)
    age = incident - min(latest, witness)
    check(age <= 900)
    checkpoints = count // 10 + 1
    longest = duration(audit["longestCheckpointIntervalSeconds"])
    span = (max(r["at"] for r in rows) - min(r["at"] for r in rows)) / 1000
    # The intervals cover the full run. Allow the UTC/monotonic clock
    # tolerance plus half a millisecond of rounding per checkpoint.
    check((longest + 0.0005) * checkpoints + 5 >= span, "Impossible checkpoint span.")
    verified = duration(audit["verifiedSeconds"])
    rebuilt = duration(audit["rebuildSeconds"])
    check(rebuilt <= verified)
    expected = {
        "requestsMatched": users * count,
        "distinctPseudonyms": users,
        "cutoffEpochSeconds": incident,
        "latestEventEpochSeconds": latest,
        "latestWitnessEpochSeconds": witness,
        "lastActivityAgeSeconds": age,
        "maxActivityAgeSeconds": 900,
        "integrity": "ok",
        "rebuildSeconds": rebuilt,
        "scope": RECOVERY,
        "primaryJournalOffline": True,
        "checkpoints": checkpoints,
        "longestCheckpointIntervalSeconds": longest,
        "verifiedSeconds": verified,
        "reviewsPerPseudonym": count,
        "reviewsByReplica": replicas,
        "wavesUsingAllReplicas": balanced,
    }
    check(encoded(audit) == encoded(expected), "Recovery totals or settings disagree.")
    return balanced == count and longest <= 900 and verified <= 14_400


def calculate(events, report, plan):
    users, count = PROFILES[plan]
    waves, rounds = timeline(events, users, count)
    rows = [r for w in waves for r in w["rows"]]
    summary = distribution(rows)
    both = recovery(report["auditRecovery"], rows, users, count)
    peak = max(abs(w["driftMs"]) for w in waves)
    last = waves[-1]["elapsedMs"]
    overlap = sum(w["overlapMs"] > 0 for w in waves)
    failures = sum(r["status"] == 0 or r["status"] >= 500 for r in rows)
    integrity = sum(r["status"] == 200 and not r["verified"] for r in rows)
    other = len(rows) - failures - integrity - summary["verified"]
    passed = (
        both
        and last >= (count - 1) * 30000 - 5
        and peak < 5000
        and overlap == count
        and integrity == other == 0
        and failures * 200 < len(rows)
        and summary["p95Ms"] is not None
        and summary["p95Ms"] <= 2000
    )
    return {
        **events[0],
        "startedUTC": events[2]["utc"],
        "finishedUTC": events[-1]["utc"],
        "browser": events[2]["browser"],
        "lastWaveMs": last,
        "complete": True,
        "clockChecksPassed": True,
        "plannedWaves": count,
        "waves": count,
        "loginRounds": rounds,
        "successfulLogins": rounds * users,
        "maxLaunchSpreadMs": max(w["spreadMs"] for w in waves),
        "overlappingWaves": overlap,
        "maxScheduleDriftMs": peak,
        "summary": summary,
        "byCase": {k: distribution([r for r in rows if r["case"] == k]) for k in NAMES},
        "statuses": dict(Counter(str(r["status"]) for r in rows)),
        "serviceErrors": failures,
        "serviceErrorRate": failures / len(rows),
        "integrityFailures": integrity,
        "otherRefusals": other,
        "thresholdsMet": passed,
        "identityTLSConnectionsAtEnd": integer(
            report["identityTLSConnectionsAtEnd"], 1
        ),
        "auditRecovery": report["auditRecovery"],
    }


def verify(samples, report, *, image, plan, samples_sha256=None, report_sha256=None):
    check(
        len(samples) <= MAX_SAMPLES and len(report) <= MAX_REPORT and plan in PROFILES
    )
    hashes = (digest(samples), digest(report))
    supplied = (samples_sha256, report_sha256)
    pinned = supplied != (None, None)
    if pinned:
        check(supplied == hashes, "Both file hashes must match the independent record.")
    check(samples.endswith(b"\n"), "Unfinished sample log.")
    size = PROFILES[plan][1]
    check(
        size + 5 <= samples.count(b"\n") <= 2 * size + 3, "Wrong number of log entries."
    )
    lines = samples[:-1].split(b"\n")
    check(all(0 < len(line) <= 32 * 1024 for line in lines))
    events = [decode(line) for line in lines]
    profile(events[0], plan, image)
    original = decode(report)
    expected = calculate(events, original, plan)
    check(
        encoded(original) == encoded(expected),
        "Report differs from the redacted samples.",
    )
    return {
        "result": "consistent" if expected["thresholdsMet"] else "hold",
        "plan": plan,
        "image": image,
        "samplesSha256": hashes[0],
        "reportSha256": hashes[1],
        "fileDigestsChecked": pinned,
        "waves": size,
        "summary": expected["summary"],
        "scope": "Paired lab arithmetic and aggregate consistency only. No site or release approval.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--image", required=True, help="Verified local Docker image ID, sha256:…"
    )
    parser.add_argument("--plan", choices=PROFILES, required=True)
    parser.add_argument("--samples-sha256")
    parser.add_argument("--report-sha256")
    args = vars(parser.parse_args())
    try:
        args["samples"] = read_file(args["samples"], MAX_SAMPLES)
        args["report"] = read_file(args["report"], MAX_REPORT)
        result = verify(**args)
    except Invalid as exc:
        result = {"result": "invalid", "reason": str(exc)}
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        RecursionError,
    ):
        result = {
            "result": "invalid",
            "reason": "Unreadable or malformed trial evidence.",
        }
    print(json.dumps(result, allow_nan=False, sort_keys=True))
    return {"consistent": 0, "hold": 1, "invalid": 2}[result["result"]]


if __name__ == "__main__":
    raise SystemExit(main())
