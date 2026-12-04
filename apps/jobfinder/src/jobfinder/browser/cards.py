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
        self.text_value = _normal(value) if value else None  # the line's own text, not its name
        self.raw_texts = names + ([value] if value else [])  # as the page shows them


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


def _subtree(lines: list[_Line], index: int) -> list[_Line]:
    block = [lines[index]]
    for follower in lines[index + 1 :]:
        if follower.indent <= lines[index].indent:
            break
        block.append(follower)
    return block


def _has_title_and_company(block: list[_Line]) -> bool:
    """Two or more different text lines below the card's own line: a pagination button or a
    filter pill holds at most one."""
    return len({b.text_value for b in block[1:] if b.text_value}) >= 2


def _button_cards(lines: list[_Line]) -> dict[str, tuple[str, ...]]:
    """The AI-search layout: a card is a clickable button, not a listitem. Its subtree holds the
    title and the company as two or more text lines (a filter pill holds at most one); the
    nested buttons ("More options", "Dismiss ... job") are not clickable and never a card. When
    clickable buttons nest, the outermost is the card."""
    found: dict[str, tuple[str, ...]] = {}
    inside = -1  # index of the last line of the card taken last
    for index, line in enumerate(lines):
        if index <= inside or line.role != "button" or not (line.clickable and line.ref):
            continue
        block = _subtree(lines, index)
        if not _has_title_and_company(block):
            continue
        found[line.ref] = tuple(v for b in block for v in b.values)
        inside = index + len(block) - 1
    return found


def card_refs(snapshot: str) -> dict[str, tuple[str, ...]]:
    """Every card in the snapshot: its clickable ref and the texts inside it."""
    lines = _lines(snapshot)
    found: dict[str, tuple[str, ...]] = {}
    for block in _blocks(lines):
        ref = _clickable_ref(block)
        if ref and _has_title_and_company(block):
            found[ref] = tuple(v for line in block for v in line.values)
    for ref, values in _button_cards(lines).items():
        found.setdefault(ref, values)
    return found


def _clickable_ref(block: list[_Line]) -> str | None:
    """The shallowest element of the card that can be clicked (cursor pointer, with a ref)."""
    candidates = [line for line in block[1:] if line.clickable and line.ref]
    if not candidates:
        return None
    return min(candidates, key=lambda line: line.indent).ref


def inner_texts(snapshot: str, ref: str) -> list[str]:
    """Every text below the element `ref`: the lines inside it (title, company, city, badges) and
    the names of its nested buttons, as the page shows them."""
    lines = _lines(snapshot)
    for index, line in enumerate(lines):
        if line.ref == ref:
            return [t for inner in _subtree(lines, index)[1:] for t in inner.raw_texts]
    return []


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


def same_text(a: str, b: str) -> bool:
    """Equal after case, spacing and an accessibility suffix such as "(Verified job)"."""
    return _normal(a) == _normal(b)


DETAILS_HEADINGS = ("about the job", "acerca del empleo", "informaci\u00f3n sobre el empleo")


def _header(snapshot: str) -> str:
    marker = snapshot.find("```yaml")
    return snapshot[:marker].rstrip() if marker != -1 else ""


def crop_to_details(snapshot: str, limit: int) -> str | None:
    """The job details pane of a split view: the page header plus the largest container of the
    "About the job" heading that holds no result card. `None` when the pane cannot be found.

    After a card click LinkedIn shows the results list and the details side by side; the model
    must read only the details, never a card of the list.
    """
    lines = [raw for raw in snapshot.splitlines() if raw.strip().startswith("-")]
    parsed = [_Line(raw) for raw in lines]
    heading = next(
        (
            i
            for i, line in enumerate(parsed)
            if line.role == "heading" and any(h in line.values for h in DETAILS_HEADINGS)
        ),
        None,
    )
    if heading is None:
        return None
    best: tuple[int, int] | None = None
    level = parsed[heading].indent
    for start in range(heading, -1, -1):
        line = parsed[start]
        if start != heading and line.indent >= level:
            continue
        level = min(level, line.indent)
        end = start + 1
        while end < len(parsed) and parsed[end].indent > line.indent:
            end += 1
        block = "\n".join(lines[start:end])
        if card_refs(block):
            break  # this ancestor already holds the results list
        best = (start, end)
    if best is None:
        return None
    body = "\n".join(lines[best[0] : best[1]])
    return f"{_header(snapshot)}\n```yaml\n{body}\n```"[:limit]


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
