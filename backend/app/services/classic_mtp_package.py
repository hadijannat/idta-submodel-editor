# SPDX-License-Identifier: MPL-2.0
"""A narrow transport profile for an existing, supplier-approved single-file MTP.

Do not assemble an MTP from a loose AML document. Only inspect the supplied
container and its manifest in memory. Device behaviour is outside this check.
"""

from __future__ import annotations

import stat
from io import BytesIO
from struct import error as StructError
from struct import unpack_from
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import MAX_WBITS, crc32, decompressobj
from zlib import error as ZlibError

from app.schemas.form_data import MAX_ATTACHMENT_BYTES
from app.services.classic_files import PackageFileError

MTP_PART = "/aasx/mtp/package.mtp"
MTP_MEDIA = "application/mtp"
_NAMES = {"Manifest.aml", "manifest.aml"}


def manifest(data: bytes) -> bytes:
    """Read one regular root manifest with bounded size, no comments or extra parts."""
    try:
        # Check the directory bound before letting ZipFile allocate an index.
        # Support ordinary single-volume ZIPs, without ZIP64 or extra records.
        if len(data) < 22 or len(data) > MAX_ATTACHMENT_BYTES:
            raise ValueError
        signature, disk, start, here, total, size, offset, comment = unpack_from(
            "<4s4H2IH", data, len(data) - 22
        )
        if (
            signature != b"PK\x05\x06"
            or disk or start or comment
            or here != 1 or total != 1
            or size != 46 + len("Manifest.aml")
            or offset + size != len(data) - 22
        ):
            raise ValueError
        with ZipFile(BytesIO(data)) as archive:
            (entry,) = archive.infolist()
            if (
                entry.orig_filename not in _NAMES
                or entry.header_offset != 0
                or entry.volume
                or entry.flag_bits & ~(0x806 if entry.compress_type == ZIP_DEFLATED else 0x800)
                or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
                or entry.external_attr & 0x10
                or not 0 < entry.file_size <= MAX_ATTACHMENT_BYTES
                or entry.extra or entry.comment or archive.comment
                or entry.compress_size + 30 + len(entry.orig_filename) != offset
            ):
                raise ValueError
            # A different local header can cause readers to see a different file.
            flags, method = unpack_from("<HH", data, 6)
            crc, packed, length, name_size, extra_size = unpack_from("<3I2H", data, 14)
            if (
                data[:4] != b"PK\x03\x04"
                or data[30 : 30 + name_size] != entry.orig_filename.encode("ascii")
                or flags != entry.flag_bits or method != entry.compress_type
                or crc != entry.CRC or packed != entry.compress_size
                or length != entry.file_size or name_size != len(entry.orig_filename)
                or extra_size or (method == ZIP_STORED and packed != length)
            ):
                raise ValueError
            # Read at most one byte past the declared size. A length-limited
            # ZipExtFile can stop before the stream actually ends.
            content = data[30 + name_size : offset]
            if method == ZIP_DEFLATED:
                inflater = decompressobj(-MAX_WBITS)
                content = inflater.decompress(content, length + 1)
                if not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
                    raise ValueError
            if len(content) != entry.file_size or crc32(content) != entry.CRC:
                raise ValueError
            return content
    except (BadZipFile, ValueError, OSError, RuntimeError, EOFError, StructError, ZlibError) as exc:
        raise PackageFileError(
            "Use an approved single-file .mtp containing only a root Manifest.aml "
            "of at most 8 MiB. Other MTP layouts require a corrected source package."
        ) from exc
