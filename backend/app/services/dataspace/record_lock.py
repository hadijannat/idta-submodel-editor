# SPDX-License-Identifier: MPL-2.0
"""Advisory locks shared by the API and Celery on the dataspace volume."""

from __future__ import annotations

import asyncio
import errno
import os
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class RecordLock:
    """Lock a stable file, independent of the JSON file replaced by a writer.

    The API waits without blocking the event loop. Workers use the synchronous
    form. A bounded set of slots avoids leaving a lock file per request ID.
    Closing the handle releases the OS lock, including on process exit.
    """

    def __init__(self, directory: Path, scope: str, key: str = "") -> None:
        slot = sha256(key.encode()).hexdigest()[:3]
        self.path = directory / f".{scope}-{slot}.lock"

    def _acquire(self, stream: BinaryIO, wait: bool) -> None:
        if os.name == "nt":
            stream.seek(0)
            msvcrt.locking(
                stream.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1
            )
        else:
            flags = fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(stream, flags)

    @contextmanager
    def hold(self):
        with self.path.open("a+b") as stream:
            self._acquire(stream, True)
            yield

    async def __aenter__(self) -> None:
        self.stream = self.path.open("a+b")
        try:
            while True:
                try:
                    self._acquire(self.stream, False)
                    return
                except OSError as exc:
                    if exc.errno not in (errno.EAGAIN, errno.EACCES):
                        raise
                    await asyncio.sleep(0.025)
        except BaseException:
            self.stream.close()
            raise

    async def __aexit__(self, *exc) -> None:
        self.stream.close()
