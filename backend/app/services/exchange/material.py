# SPDX-License-Identifier: MPL-2.0
"""Org-isolated, content-addressed, immutable blob store (POSIX only)."""

from __future__ import annotations

import os
import secrets
import stat

from .store import Conflict, check_digest, scope, sha

LIMIT = 256 * 1024 * 1024
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
_RD = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
_WR = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _safe_dir(st: os.stat_result) -> None:
    if not stat.S_ISDIR(st.st_mode):
        raise Conflict("material_not_directory")
    if st.st_uid != os.geteuid():
        raise Conflict("material_ownership")
    if st.st_mode & 0o077:
        raise Conflict("material_permissions")


def _safe_file(st: os.stat_result) -> None:
    if not stat.S_ISREG(st.st_mode):
        raise Conflict("material_not_file")
    if st.st_uid != os.geteuid():
        raise Conflict("material_ownership")
    if st.st_mode & 0o7177:
        raise Conflict("material_permissions")
    # 2 links occur only transiently while a publisher unlinks its temp name.
    if st.st_nlink not in (1, 2):
        raise Conflict("material_links")
    if not 0 < st.st_size <= LIMIT:
        raise Conflict("material_size")


def _subdir(parent: int, name: str) -> int:
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
        os.fsync(parent)
    except FileExistsError:
        os.fsync(parent)  # concurrent creator may not have synced yet
    fd = os.open(name, _DIR, dir_fd=parent)
    try:
        _safe_dir(os.fstat(fd))
    except BaseException:
        os.close(fd)
        raise
    return fd


class Blobs:
    def __init__(self, directory: str | os.PathLike[str]) -> None:
        if isinstance(directory, os.PathLike):
            directory = os.fspath(directory)
        if os.name != "posix" or not isinstance(directory, str):
            raise Conflict("material_root")
        if not os.path.isabs(directory) or os.path.realpath(directory) != directory:
            raise Conflict("material_root")
        try:
            fd = os.open(directory, _DIR)
            try:
                _safe_dir(os.fstat(fd))
            finally:
                os.close(fd)
        except OSError:
            raise Conflict("material_root") from None
        self._root = directory

    def _org(self, org: str) -> int:
        name = scope(org)
        if not name or "/" in name or name in (".", ".."):
            raise Conflict("material_scope")
        root = os.open(self._root, _DIR)
        try:
            _safe_dir(os.fstat(root))
            mat = _subdir(root, "material")
            try:
                return _subdir(mat, name)
            finally:
                os.close(mat)
        finally:
            os.close(root)

    @staticmethod
    def _read(dfd: int, digest: str) -> bytes:
        fd = os.open(digest, _RD, dir_fd=dfd)
        try:
            st = os.fstat(fd)
            _safe_file(st)
            chunks, total = [], 0
            while total <= LIMIT:
                buf = os.read(fd, min(1 << 20, LIMIT + 1 - total))
                if not buf:
                    break
                chunks.append(buf)
                total += len(buf)
        finally:
            os.close(fd)
        data = b"".join(chunks)
        if total != st.st_size or not 0 < total <= LIMIT:
            raise Conflict("material_size")
        if sha(data) != digest:
            raise Conflict("material_mismatch")
        return data

    def put(self, org: str, data: bytes) -> str:
        if type(data) is not bytes or not 0 < len(data) <= LIMIT:
            raise Conflict("material_size")
        digest = check_digest(sha(data))
        try:
            dfd = self._org(org)
        except OSError:
            raise Conflict("material_io") from None
        try:
            try:
                self._read(dfd, digest)
                os.fsync(dfd)  # concurrent publisher may not have synced yet
                return digest
            except FileNotFoundError:
                pass
            tmp = ".tmp-" + secrets.token_hex(16)
            fd = os.open(tmp, _WR, 0o600, dir_fd=dfd)
            try:
                try:
                    os.fchmod(fd, 0o600)
                    view = memoryview(data)
                    while view:
                        n = os.write(fd, view)
                        if n <= 0:
                            raise OSError("short write")
                        view = view[n:]
                    os.fsync(fd)
                finally:
                    os.close(fd)
                try:
                    os.link(
                        tmp,
                        digest,
                        src_dir_fd=dfd,
                        dst_dir_fd=dfd,
                        follow_symlinks=False,
                    )
                except FileExistsError:
                    pass  # another writer won; verified below
            finally:
                try:
                    os.unlink(tmp, dir_fd=dfd)
                except FileNotFoundError:
                    pass
            os.fsync(dfd)
            self._read(dfd, digest)  # verify winner, never clobber
            return digest
        except Conflict:
            raise
        except OSError:
            raise Conflict("material_io") from None
        finally:
            os.close(dfd)

    def get(self, org: str, digest: str) -> bytes:
        digest = check_digest(digest)
        try:
            dfd = self._org(org)
        except OSError:
            raise Conflict("material_io") from None
        try:
            return self._read(dfd, digest)
        except FileNotFoundError:
            raise Conflict("material_missing") from None
        except Conflict:
            raise
        except OSError:
            raise Conflict("material_io") from None
        finally:
            os.close(dfd)
