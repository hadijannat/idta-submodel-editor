#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""DS0 qualification: run isolated lab, preflight, record non-secret evidence."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import preflight  # noqa: E402
import runtime  # noqa: E402

REPO = HERE.parents[1]
LIB = runtime.TARGET / "lib"
CLASSES = runtime.TARGET / "classes"
CONNECTOR = HERE / "connector"
JARS = CONNECTOR / "jars.sha256"
POM = CONNECTOR / "pom.xml"
JAVA_SRC = CONNECTOR / "src"
SOURCES = (
    "runtime.py",
    "preflight.py",
    "keys.py",
    "transport.py",
    "bridge.py",
    "qualify.py",
)
_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._+-]*\.jar)\n")
_BOOT = re.compile(r"boot-(\d+\.\d+\.\d+[A-Za-z0-9.-]*)\.jar")


class QualifyError(RuntimeError):
    pass


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def _out_path(raw: str) -> Path:
    p = Path(os.path.abspath(raw))
    parent = p.parent
    if parent.resolve(strict=True) != parent:
        raise QualifyError("output parent must not traverse symlinks")
    if os.path.lexists(p):
        raise QualifyError("output already exists")
    if p == REPO or REPO in p.parents:
        raise QualifyError("output must be outside the repository")
    return p


def _jar_manifest() -> dict:
    committed = {}
    with open(JARS, encoding="ascii", newline="") as f:
        for line in f:
            m = _LINE.fullmatch(line)
            if not m or m.group(2) in committed:
                raise QualifyError("malformed jars.sha256")
            committed[m.group(2)] = m.group(1)
    actual = {}
    for e in os.scandir(LIB):
        if e.is_symlink() or not e.is_file():
            raise QualifyError("non-regular entry in target/lib")
        actual[e.name] = _sha(Path(e.path))
    missing = sorted(set(committed) - set(actual))
    extra = sorted(set(actual) - set(committed))
    changed = sorted(
        n for n in set(committed) & set(actual) if committed[n] != actual[n]
    )
    if missing or extra or changed:
        raise QualifyError(
            f"jar mismatch: missing={missing} extra={extra} changed={changed}"
        )
    vers = {m.group(1) for n in actual if (m := _BOOT.fullmatch(n))}
    if len(vers) != 1:
        raise QualifyError("cannot determine unique EDC version")
    text = "".join(f"{actual[n]}  {n}\n" for n in sorted(actual))
    return {
        "count": len(actual),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "edc_version": vers.pop(),
    }


def _tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            raise QualifyError("symlink in build output")
        if p.is_file():
            h.update(f"{p.relative_to(root).as_posix()}\0{_sha(p)}\n".encode())
    return h.hexdigest()


def _fingerprint() -> dict:
    src = hashlib.sha256()
    for n in SOURCES:
        src.update(f"{n}\0{_sha(HERE / n)}\n".encode())
    return {
        "harness_sha256": src.hexdigest(),
        "java_src_sha256": _tree_hash(JAVA_SRC),
        "pom_sha256": _sha(POM),
        "jars_manifest_sha256": _sha(JARS),
        "classes_sha256": _tree_hash(CLASSES),
    }


def _isolation(lab) -> dict:
    d = runtime.docker
    if d(["network", "inspect", "-f", "{{.Internal}}", lab.network]) != "true":
        raise QualifyError("lab network is not internal")
    for cid in lab._owned.values():
        if d(["inspect", "-f", "{{.HostConfig.PublishAllPorts}}", cid]) != "false":
            raise QualifyError("publish-all enabled")
        pb = json.loads(d(["inspect", "-f", "{{json .HostConfig.PortBindings}}", cid]))
        ports = json.loads(d(["inspect", "-f", "{{json .NetworkSettings.Ports}}", cid]))
        if pb or any(v for v in (ports or {}).values()):
            raise QualifyError("published host port detected")
    return {"network_internal": True, "published_host_ports": 0}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", required=True)
    out = _out_path(ap.parse_args().output)
    jars = _jar_manifest()
    fp = _fingerprint()
    tmp = Path(tempfile.mkdtemp(prefix="ds0-"))
    try:
        os.chmod(tmp, 0o700)
        with runtime.Lab(tmp / "lab") as lab:
            iso = _isolation(lab)
            summary = preflight.verify(lab.t)
            iso = _isolation(lab) if iso else iso
        if lab._owned or lab.network:
            raise QualifyError("teardown incomplete")
    finally:
        shutil.rmtree(tmp)
        if os.path.lexists(tmp):
            raise QualifyError(f"failed to remove temp secrets dir {tmp}")
    if not summary.get("ok"):
        raise QualifyError("preflight not ok")
    report = {
        "milestone": "DS0",
        "time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "edc_version": jars.pop("edc_version"),
        "protocol": preflight.CAT_REQ["protocol"],
        "roles": list(preflight.ROLES),
        "images": {"python": runtime.PY, "jre": runtime.JRE},
        "jars": jars,
        "build": fp,
        "isolation": iso,
        "preflight": summary,
        "teardown": "complete",
    }
    data = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    print(f"DS0 qualified: {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        QualifyError,
        runtime.LabError,
        preflight.PreflightError,
        OSError,
        ValueError,
    ) as e:
        print(f"qualify failed: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
