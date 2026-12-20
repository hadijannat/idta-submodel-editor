# SPDX-License-Identifier: MPL-2.0
"""Private on-disk store for validated releases for authorized local files."""

from __future__ import annotations

import hmac
import json
import os
import sqlite3
import stat
from pathlib import Path

from app.services.semantic.release_meta import (
    ReleaseMeta,
    safe_id,
    safe_org,
    safe_provider,
    sha256_private_file,
)
from app.services.semantic.dictionary_file import strict_json

_NOFOLLOW = (
    os.O_RDONLY
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_CLOEXEC", 0)
)


def _private(st: os.stat_result, isdir: bool, what: str) -> None:
    kind = stat.S_ISDIR if isdir else stat.S_ISREG
    if (
        not kind(st.st_mode)
        or stat.S_IMODE(st.st_mode) & 0o077
        or st.st_uid != os.getuid()
    ):
        raise ValueError(
            f"{what} must be a private, owned, non-symlink "
            f"{'directory' if isdir else 'file'}"
        )


def _write_all(fd: int, b: bytes) -> None:
    view = memoryview(b)
    while view:
        if (n := os.write(fd, view)) <= 0:
            raise OSError("short write: wrote 0 bytes")
        view = view[n:]


def _fsync_dir(p: Path) -> None:
    dfd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


class ReleaseStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        if not self.root.is_absolute():
            raise ValueError("root must be absolute")

    def _dir(self, p: Path, create: bool) -> Path:
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            if not create:
                raise
            os.mkdir(p, 0o700)
            st = os.lstat(p)
        _private(st, True, str(p))
        return p

    def _lock(self, base: Path) -> int:
        import fcntl

        lfd = os.open(
            base / ".lock",
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
        )
        try:
            _private(os.fstat(lfd), False, ".lock")
            fcntl.flock(lfd, fcntl.LOCK_EX)
        except BaseException:
            os.close(lfd)
            raise
        return lfd

    def _base(self, org: str, provider: str, create: bool = False) -> Path:
        org, provider = safe_org(org), safe_provider(provider)
        d = self._dir(self.root, False)
        for part in (org, provider):
            d = self._dir(d / part, create)
        return d

    def load(
        self, org: str, provider: str, release_id: str, *, current: bool = True
    ) -> tuple[ReleaseMeta, Path]:
        rdir = self._dir(self._base(org, provider) / safe_id(release_id), False)
        fd = os.open(rdir / "release.json", _NOFOLLOW)
        try:
            _private(os.fstat(fd), False, "release.json")
            with os.fdopen(fd, "rb", closefd=False) as fh:
                raw = fh.read((1 << 16) + 1)
                if len(raw) > (1 << 16):
                    raise ValueError("metadata exceeds size limit")
        finally:
            os.close(fd)
        strict_json(raw.decode("utf-8"))  # reject duplicate keys
        meta = ReleaseMeta.model_validate_json(raw)  # verifies content address
        if (meta.release_id, meta.org, meta.provider) != (release_id, org, provider):
            raise ValueError("release.json id/scope mismatch")
        if current:
            meta.require_current()

        db = rdir / "semantic.sqlite"
        for sfx in ("-wal", "-shm", "-journal"):
            if os.path.lexists(f"{db}{sfx}"):
                raise ValueError("unexpected SQLite sidecar file")
        if not hmac.compare_digest(sha256_private_file(db), meta.index_sha256):
            raise ValueError("index sha256 mismatch")
        conn = sqlite3.connect(f"{db.as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            kv = dict(conn.execute("SELECT key, value FROM semantic_meta"))
            if (
                kv.get("source_sha256") != meta.source_sha256
                or kv.get("provider") != provider
            ):
                raise ValueError("semantic_meta mismatch")
            if "adapter" in kv and (
                {"eclass_get": "eclass", "cdd_tstm": "iec_cdd"}.get(kv["adapter"])
                != provider
                or "loss_json" not in kv
            ):
                raise ValueError("semantic_meta adapter mismatch")
            n = conn.execute("SELECT COUNT(*) FROM semantic_entries").fetchone()[0]
            if n != meta.entry_count:
                raise ValueError("entry count mismatch")
            fts = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND sql LIKE '%USING fts%'"
                )
            ]
            if not fts:
                raise ValueError("FTS index missing")
            for t in fts:
                q = 'SELECT COUNT(*) FROM "%s"' % t.replace('"', '""')
                if conn.execute(q).fetchone()[0] != n:
                    raise ValueError("FTS count mismatch")
        finally:
            conn.close()
        return meta, db

    def publish(
        self,
        org: str,
        provider: str,
        source: Path,
        *,
        version: str,
        licence_id: str,
        rights: str,
        expires_at,
        expected_sha256: str,
    ) -> ReleaseMeta:
        import shutil
        import tempfile
        from datetime import datetime, timezone
        from app.services.semantic.prepare import build_snapshot

        base = self._base(org, provider, create=True)
        work = Path(tempfile.mkdtemp(prefix=".stage-", dir=base))
        try:
            db = work / "semantic.sqlite"
            sha, count = build_snapshot(
                work, Path(source), provider, expected_sha256, release=version
            )
            if not hmac.compare_digest(sha, sha256_private_file(db)):
                raise ValueError("index sha256 mismatch")
            for p in work.iterdir():
                if p != db:
                    p.unlink()
            os.chmod(db, 0o600)
            fd = os.open(db, _NOFOLLOW)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError("index is not a regular file")
                os.fsync(fd)
            finally:
                os.close(fd)
            meta = ReleaseMeta.create(
                org=org,
                provider=provider,
                version=version,
                licence_id=licence_id,
                rights=rights,
                built_at=datetime.now(timezone.utc),
                expires_at=expires_at,
                source_sha256=expected_sha256,
                index_sha256=sha,
                entry_count=count,
            )
            fd = os.open(
                work / "release.json",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
            )
            try:
                _write_all(fd, meta.model_dump_json().encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            _fsync_dir(work)
            final = base / meta.release_id
            lfd = self._lock(base)
            try:
                if os.path.lexists(final):
                    raise FileExistsError(f"release {meta.release_id} exists")
                os.rename(work, final)  # non-empty target -> ENOTEMPTY, never replaced
                _fsync_dir(base)
            finally:
                os.close(lfd)
            return meta
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise

    def list(self, org: str, provider: str) -> list[ReleaseMeta]:
        base = self._base(org, provider)
        out = []
        for name in os.listdir(base):
            if name.startswith(".") or name == "active.json":
                continue
            meta, _ = self.load(org, provider, name, current=False)
            out.append(meta)
        out.sort(key=lambda m: (m.built_at, m.release_id), reverse=True)
        return out

    def _pointer(self, base: Path) -> tuple[str | None, str | None]:
        try:
            fd = os.open(base / "active.json", _NOFOLLOW)
        except FileNotFoundError:
            return None, None
        try:
            _private(os.fstat(fd), False, "active.json")
            with os.fdopen(fd, "rb", closefd=False) as fh:
                raw = fh.read(4097)
            if len(raw) > 4096:
                raise ValueError("active.json too large")
            data = strict_json(raw)
        finally:
            os.close(fd)
        if not isinstance(data, dict) or set(data) != {"current", "previous"}:
            raise ValueError("malformed active.json")
        cur, prev = data["current"], data["previous"]
        return (
            safe_id(cur) if cur is not None else None,
            safe_id(prev) if prev is not None else None,
        )

    def _switch(self, org: str, provider: str, release_id: str | None) -> ReleaseMeta:
        base = self._base(org, provider)
        lfd = self._lock(base)
        try:
            cur, prev = self._pointer(base)
            target = prev if release_id is None else safe_id(release_id)
            if target is None:
                raise ValueError("no previous release to roll back to")
            meta, _ = self.load(org, provider, target)  # validate before write
            if target == cur:
                return meta  # no-op: preserve history
            raw = json.dumps({"current": target, "previous": cur}).encode()
            tmp = base / f".active.{os.getpid()}.tmp"
            fd = os.open(
                tmp,
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | os.O_NOFOLLOW
                | getattr(os, "O_CLOEXEC", 0),
                0o600,
            )
            try:
                try:
                    _write_all(fd, raw)
                    os.fsync(fd)
                finally:
                    os.close(fd)
                os.replace(tmp, base / "active.json")
            except BaseException:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass
                raise
            _fsync_dir(base)
            return meta
        finally:
            os.close(lfd)  # releases flock

    def activate(self, org: str, provider: str, release_id: str) -> ReleaseMeta:
        return self._switch(org, provider, safe_id(release_id))

    def rollback(self, org: str, provider: str) -> ReleaseMeta:
        return self._switch(org, provider, None)

    def active(self, org: str, provider: str) -> tuple[ReleaseMeta, Path] | None:
        org, provider = safe_org(org), safe_provider(provider)
        try:
            base = self._base(org, provider)
        except FileNotFoundError:
            return None
        cur, _ = self._pointer(base)
        if cur is None:
            return None
        return self.load(org, provider, cur)

    def health(self, org: str, provider: str) -> str:
        from app.services.semantic.release_meta import Expired

        try:
            return "ready" if self.active(org, provider) else "missing"
        except Expired:
            return "expired"
        except FileNotFoundError:
            return "missing"
        except (ValueError, OSError, sqlite3.Error):
            return "invalid"
