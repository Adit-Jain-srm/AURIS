"""Upload reading, SHA-256 fingerprinting and file-format checks."""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import PurePath
from typing import BinaryIO

_CHUNK = 1024 * 1024


class UploadTooLarge(ValueError):
    pass


class UnsupportedFormat(ValueError):
    pass


@dataclass(frozen=True)
class FileFormat:
    extension: str
    content_type: str
    extractable: bool  # do we have an extractor for it yet?


FORMATS: dict[str, FileFormat] = {
    ".pdf": FileFormat(".pdf", "application/pdf", True),
    ".xlsx": FileFormat(
        ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", False
    ),
    ".pptx": FileFormat(
        ".pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation", True
    ),
    ".docx": FileFormat(
        ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", False
    ),
    ".csv": FileFormat(".csv", "text/csv", False),
    ".json": FileFormat(".json", "application/json", False),
    ".png": FileFormat(".png", "image/png", False),
    ".jpg": FileFormat(".jpg", "image/jpeg", False),
    ".jpeg": FileFormat(".jpeg", "image/jpeg", False),
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_and_hash(stream: BinaryIO, max_bytes: int) -> tuple[bytes, str]:
    """Read a stream fully (up to max_bytes) and return its bytes and SHA-256."""
    digest = hashlib.sha256()
    buffer = bytearray()
    while chunk := stream.read(_CHUNK):
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise UploadTooLarge(f"file exceeds the {max_bytes // (1024 * 1024)} MB upload limit")
        digest.update(chunk)
    return bytes(buffer), digest.hexdigest()


def _looks_like_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multi-byte character may be cut at the end of the sample.
        return exc.start >= len(head) - 3
    return True


def _is_package(data: bytes, required_part: str) -> bool:
    """An Office file is a zip that must contain its main part (not just any zip)."""
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return required_part in archive.namelist()
    except zipfile.BadZipFile:
        return False


def detect_format(filename: str, data: bytes) -> FileFormat:
    """Check the extension is allowed and the content really is that format."""
    extension = PurePath(filename).suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        allowed = ", ".join(sorted(FORMATS))
        raise UnsupportedFormat(f"'{extension or filename}' is not supported (allowed: {allowed})")

    head = data[:4096]
    ok = {
        ".pdf": b"%PDF-" in data[:1024],
        ".xlsx": _is_package(data, "xl/workbook.xml"),
        ".docx": _is_package(data, "word/document.xml"),
        ".pptx": _is_package(data, "ppt/presentation.xml"),
        ".png": head.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": head.startswith(b"\xff\xd8\xff"),
        ".jpeg": head.startswith(b"\xff\xd8\xff"),
        ".csv": _looks_like_text(head),
        ".json": _looks_like_text(head),
    }[extension]
    if not ok:
        raise UnsupportedFormat(f"file content does not match its '{extension}' extension")
    return fmt


def safe_filename(filename: str) -> str:
    """Keep only the final path component of a client-supplied name."""
    name = PurePath(filename.replace("\\", "/")).name.strip()
    return name[:512] or "unnamed"
