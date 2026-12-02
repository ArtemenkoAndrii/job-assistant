"""Rules for an uploaded profile file and reading its text (spec #26, AC1-AC5; NFR-F1, NFR-F2).

Only pure functions. The client's file name is used for its extension and nothing else. A rejection
carries a reason code and never any of the file's content (NFR-P6).
"""

import io
from enum import StrEnum
from pathlib import PurePath

from pypdf import PdfReader

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 30_000
MAX_PDF_PAGES = 30
EXTENSIONS = frozenset({".pdf", ".txt", ".md"})
PDF_MAGIC = b"%PDF-"


class Reason(StrEnum):
    UNSUPPORTED_FORMAT = "unsupported_format"
    CONTENT_MISMATCH = "content_mismatch"
    UNREADABLE = "unreadable"
    EMPTY = "empty"
    NO_TEXT = "no_text"
    TOO_LARGE = "too_large"
    TOO_LONG = "too_long"


class UploadRejected(Exception):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason.value)
        self.reason = reason


def read_upload(filename: str, data: bytes) -> str:
    """The text of an accepted file; raises `UploadRejected` otherwise."""
    extension = PurePath(filename).suffix.lower()
    if extension not in EXTENSIONS:
        raise UploadRejected(Reason.UNSUPPORTED_FORMAT)
    if len(data) > MAX_BYTES:
        raise UploadRejected(Reason.TOO_LARGE)
    if not data.strip():
        raise UploadRejected(Reason.EMPTY)
    text = _pdf_text(data) if extension == ".pdf" else _plain_text(data)
    text = text.strip()
    if not text:
        raise UploadRejected(Reason.NO_TEXT)
    if len(text) > MAX_CHARS:
        raise UploadRejected(Reason.TOO_LONG)
    return text


def _plain_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UploadRejected(Reason.CONTENT_MISMATCH) from None


def _pdf_text(data: bytes) -> str:
    if not data.startswith(PDF_MAGIC):
        raise UploadRejected(Reason.CONTENT_MISMATCH)
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UploadRejected(Reason.UNREADABLE)
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UploadRejected(Reason.TOO_LONG)
        parts: list[str] = []
        total = 0
        for page in reader.pages:
            parts.append(page.extract_text() or "")
            total += len(parts[-1])
            if total > MAX_CHARS:  # stop early: the file is refused as too long anyway
                break
        return "\n".join(parts)
    except UploadRejected:
        raise
    except Exception:  # pypdf raises many types on damaged files; none of them is worth keeping
        raise UploadRejected(Reason.UNREADABLE) from None
