"""Upload validation + non-web storage for P1-T02 (FR-ING-1).

Extension + magic-signature validation, filename sanitization, configurable
size cap, streaming SHA-256, and storage outside any web-public directory.
Pure stdlib; no hosted calls.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

# extension -> required magic prefix (first bytes of file)
ALLOWED_EXTENSIONS: dict[str, bytes] = {
    ".pdf": b"%PDF-",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}

_CHUNK = 65536
_MAX_FILENAME = 128
_SAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


class UploadRejected(ValueError):
    """Upload failed validation; `status` is the HTTP code to return."""

    def __init__(self, reason: str, *, status: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str  # sanitized
    extension: str
    sha256: str
    size: int
    data: bytes


def sanitize_filename(name: str) -> str:
    """Strip path components and unsafe chars; keep extension; cap length."""

    base = os.path.basename(name.replace("\\", "/")).strip()
    base = _SAFE_CHARS.sub("_", base).lstrip(".")
    if not base:
        base = "upload"
    stem, dot, ext = base.rpartition(".")
    if dot and len(ext) <= 5:
        stem = stem[: _MAX_FILENAME - len(ext) - 1]
        return f"{stem}.{ext}"
    return base[:_MAX_FILENAME]


def validate_upload(filename: str, stream: BinaryIO, *, max_bytes: int) -> ValidatedUpload:
    """Validate extension + magic signature + size cap; return bytes + SHA-256."""

    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadRejected(
            f"unsupported extension {ext!r}; allowed: {sorted(ALLOWED_EXTENSIONS)}", status=415
        )

    hasher = hashlib.sha256()
    chunks: list[bytes] = []
    size = 0
    first = True
    while True:
        chunk = stream.read(_CHUNK)
        if not chunk:
            break
        size += len(chunk)
        if size > max_bytes:
            raise UploadRejected(f"upload exceeds cap of {max_bytes} bytes", status=413)
        if first:
            if not chunk.startswith(ALLOWED_EXTENSIONS[ext]):
                raise UploadRejected(f"magic signature mismatch for {ext}", status=415)
            first = False
        hasher.update(chunk)
        chunks.append(chunk)

    if size == 0:
        raise UploadRejected("empty upload", status=415)
    return ValidatedUpload(
        filename=sanitize_filename(filename),
        extension=ext,
        sha256=hasher.hexdigest(),
        size=size,
        data=b"".join(chunks),
    )


def store_original(root: Path, upload: ValidatedUpload) -> Path:
    """Write bytes under <root>/uploads/<sha[:2]>/<sha><ext>; root is not web-public."""

    if "web" in root.name.lower() or "public" in root.name.lower():
        raise UploadRejected(f"storage root {root} must not be web-public", status=500)
    target = root / "uploads" / upload.sha256[:2] / f"{upload.sha256}{upload.extension}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(upload.data)
    return target
