"""The download's file name and its `Content-Disposition` header (spec #30, R8).

`<Name> - <Company> - <YYYY-MM-DD>.pdf`; the date is the UTC day the resume was prepared, so a
repeated download gives the same name. The name holds personal data: it is built here for the
response header only and is never logged or put in a URL.
"""

import re
import unicodedata
from datetime import UTC
from urllib.parse import quote

from jobfinder.domain.resumes import StoredResume

MAX_STEM = 150
_FORBIDDEN = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')
_SPACES = re.compile(r"\s+")


def _clean(text: str | None) -> str:
    return _SPACES.sub(" ", _FORBIDDEN.sub(" ", text or "")).strip()


def download_name(stored: StoredResume, company: str | None) -> str:
    name = _clean(stored.resume.name if stored.resume else None) or "Resume"
    day = f"{stored.created_at.astimezone(UTC):%Y-%m-%d}"
    head = " - ".join(part for part in (name, _clean(company)) if part)
    head = head[: MAX_STEM - len(day) - 3].strip()  # the date always stays
    return f"{head} - {day}.pdf"


def _ascii(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    folded = _clean(folded).replace("%", "").strip(" -")
    return folded if folded.removesuffix(".pdf").strip(" -.") else "resume.pdf"


def content_disposition(name: str) -> str:
    """RFC 6266: an ASCII `filename` fallback and the UTF-8 `filename*`."""
    return f"attachment; filename=\"{_ascii(name)}\"; filename*=UTF-8''{quote(name, safe='')}"
