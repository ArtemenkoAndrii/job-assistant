"""Pure helpers over a page snapshot (spec #27, ADR-0015): no I/O, no model.

A snapshot is accessibility-tree text. LinkedIn result cards have no link, so a card is found by
the title and company the model read from the same list, and its clickable element is looked up
again in a fresh snapshot just before each click (refs go stale after every click, spike #2).
"""

import re
from urllib.parse import parse_qs, urlsplit

_URL_LINE = re.compile(r"^\s*-?\s*Page URL:\s*(\S+)", re.MULTILINE)
_TITLE_LINE = re.compile(r"^\s*-?\s*Page Title:\s*(.*)$", re.MULTILINE)
_REF = re.compile(r"\[ref=([^\]\s]+)\]")
_ROLE = re.compile(r"^-\s+([A-Za-z]+)")
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
_INLINE = re.compile(r"\]:\s+(\S.*)$|^-\s+text:\s+(\S.*)$|^-\s+[A-Za-z]+:\s+(\S.*)$")
_VIEW_PATH = re.compile(r"/jobs/view/(?:[^/?#]*-)?(\d{1,20})(?:[/?#]|$)")
_SUFFIX = re.compile(r"\s*\((?:verified job|promoted|actively recruiting)\)\s*$", re.IGNORECASE)


def parse_url_and_title(text: str) -> tuple[str | None, str]:
    url = _URL_LINE.search(text)
    title = _TITLE_LINE.search(text)
    return (url.group(1) if url else None), (title.group(1).strip() if title else "")


def job_id_from_url(url: str | None) -> str | None:
    """The numeric job id of a LinkedIn URL: `currentJobId=` or `/jobs/view/<id>`."""
    if not url:
        return None
    parts = urlsplit(url)
    current = parse_qs(parts.query).get("currentJobId")
    if current and current[0].isdigit() and len(current[0]) <= 20:
        return current[0]
    match = _VIEW_PATH.search(parts.path)
    return match.group(1) if match else None


def _normal(text: str) -> str:
    return " ".join(_SUFFIX.sub("", text).casefold().split())


class _Line:
    def __init__(self, raw: str) -> None:
        self.indent = len(raw) - len(raw.lstrip(" "))
        self.text = raw.strip()
        role = _ROLE.match(self.text)
        self.role = role.group(1).lower() if role else ""
        ref = _REF.search(self.text)
        self.ref = ref.group(1) if ref else None
        self.clickable = "[cursor=pointer]" in self.text
        names = _QUOTED.findall(self.text)
        inline = _INLINE.search(self.text)
        value = next((g for g in inline.groups() if g), None) if inline else None
        self.values = [_normal(n) for n in names] + ([_normal(value)] if value else [])


def _lines(snapshot: str) -> list[_Line]:
    return [_Line(raw) for raw in snapshot.splitlines() if raw.strip().startswith("-")]


def _blocks(lines: list[_Line]) -> list[list[_Line]]:
    """The listitem subtrees: the line itself and every deeper line after it."""
    blocks: list[list[_Line]] = []
    for index, line in enumerate(lines):
        if line.role != "listitem":
            continue
        block = [line]
        for follower in lines[index + 1 :]:
            if follower.indent <= line.indent:
                break
            block.append(follower)
        blocks.append(block)
    return blocks


def card_refs(snapshot: str) -> dict[str, tuple[str, ...]]:
    """Every card in the snapshot: its clickable ref and the texts inside it."""
    found: dict[str, tuple[str, ...]] = {}
    for block in _blocks(_lines(snapshot)):
        ref = _clickable_ref(block)
        if ref:
            found[ref] = tuple(v for line in block for v in line.values)
    return found


def _clickable_ref(block: list[_Line]) -> str | None:
    """The shallowest element of the card that can be clicked (cursor pointer, with a ref)."""
    candidates = [line for line in block[1:] if line.clickable and line.ref]
    if not candidates:
        return None
    return min(candidates, key=lambda line: line.indent).ref


def find_card_ref(snapshot: str, title: str, company: str) -> str | None:
    """The ref of the card whose texts hold exactly this title and this company, else `None`."""
    wanted_title, wanted_company = _normal(title), _normal(company)
    for ref, values in card_refs(snapshot).items():
        if wanted_title in values and wanted_company in values:
            return ref
    return None


def element_name(snapshot: str, ref: str) -> str:
    """The accessible name of the element `ref` points to (its first quoted text), or empty."""
    for line in _lines(snapshot):
        if line.ref == ref:
            quoted = _QUOTED.search(line.text)
            return quoted.group(1) if quoted else ""
    return ""


def redact(text: str, names: tuple[str, ...]) -> str:
    """Replace the given values (the profile's name, the notification email) before the model."""
    for name in names:
        cleaned = name.strip()
        if len(cleaned) >= 3:
            text = re.sub(re.escape(cleaned), "[redacted]", text, flags=re.IGNORECASE)
    return text


def crop_to_results(snapshot: str, limit: int) -> str:
    """At most `limit` characters: the page header plus the largest list (the results).

    A search page snapshot can be larger than the model step accepts; the cards are in one list,
    so the rest of the page (filters, footer, side panels) is dropped rather than refusing the page.
    """
    if len(snapshot) <= limit:
        return snapshot
    marker = snapshot.find("```yaml")
    header = snapshot[: marker if marker != -1 else 0].rstrip()
    lines = [raw for raw in snapshot.splitlines() if raw.strip().startswith("-")]
    best: list[str] = []
    for index, raw in enumerate(lines):
        line = _Line(raw)
        if line.role != "list":
            continue
        block = [raw]
        for follower in lines[index + 1 :]:
            if _Line(follower).indent <= line.indent:
                break
            block.append(follower)
        if len(block) > len(best):
            best = block
    body = "\n".join(best) if best else snapshot[marker:] if marker != -1 else snapshot
    return f"{header}\n```yaml\n{body}"[:limit]
