"""A fake LinkedIn behind the MCP protocol, and a fake model that reads its text (NFR-M5).

`FakeLinkedIn` is an `McpSession`: `browser_navigate` opens a result page (`start=0`, `start=25`),
`browser_click` on a card ref selects that vacancy, `browser_snapshot` returns the page with the
selected vacancy's detail beside the list, as LinkedIn does. Every name and number is invented.
"""

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from jobfinder.browser.mcp_session import ToolResult


@dataclass
class FakeCard:
    title: str
    company: str
    location: str = "Madrid, Spain"
    job_id: str = "9000000001"
    body: str = ""  # the detail pane text (what the model reads)
    answer: dict[str, Any] = field(default_factory=dict)  # what the fake model returns for it
    clickable: bool = True
    shape: str = "listitem"  # listitem, button_title_first, button_company_first, button_unnamed
    heading: str = "About the job"  # the details pane's heading; another text hides the pane


def _detail(card: FakeCard) -> str:
    return (
        f'- generic [ref=d1]:\n  - heading "{card.title}" [level=1] [ref=d2]\n'
        f'  - paragraph [ref=d3]: {card.company}\n  - heading "{card.heading}" [level=2] [ref=d4]\n'
        f"  - paragraph [ref=d5]: {card.body or 'Details.'}\n"
    )


def _card_lines(i: int, card: FakeCard) -> list[str]:
    """One result card in one of the layouts A-1's LinkedIn shows (all names invented)."""
    pointer = " [cursor=pointer]" if card.clickable else ""
    if card.shape == "listitem":
        return [
            f"    - listitem [ref=i{i}]:",
            f"      - generic [ref=c{i}]{pointer}:",
            f"        - generic [ref=t{i}]: {card.title}",
            f"        - generic [ref=n{i}]: {card.company}",
            f"        - generic [ref=o{i}]: {card.location}",
        ]
    city = card.location.split(",")[0]
    if card.shape == "button_title_first":
        name = (
            f'"{card.title} (Verified job) {card.company} {city} More options '
            f'Dismiss {card.title} job Viewed · Promoted"'
        )
    elif card.shape == "button_company_first":
        name = f'"{card.company} {city} Dismiss {card.title} job Posted 2 days ago"'
    else:
        name = ""
    head = f"    - button {name} [ref=c{i}]{pointer}:".replace("button  [", "button [")
    if card.shape == "button_company_first":
        texts = [f"paragraph [ref=t{i}]: {card.title}", f"paragraph [ref=n{i}]: {card.company}"]
    else:
        texts = [
            f"generic [ref=a{i}]: {card.title} (Verified job)",
            f"generic [aria-hidden] [ref=t{i}]: {card.title}",
            f"paragraph [ref=n{i}]: {card.company}",
        ]
    lines = [head, "      - generic [ref=w1]:"]
    lines += [f"        - {t}" for t in texts]
    lines += [f"        - paragraph [ref=o{i}]: {city}"]
    lines += [
        f'        - button "More options" [ref=x{i}]',
        f'        - button "Dismiss {card.title} job" [ref=z{i}]',
    ]
    return [f"    - generic [ref=g{i}]:"] + ["  " + line for line in lines]


class FakeLinkedIn:
    def __init__(self, pages: list[list[FakeCard]], *, reject_target: bool = False) -> None:
        self.pages = pages
        self.reject_target = reject_target  # a tool version that does not know `target`
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._start = 0
        self._selected: FakeCard | None = None
        self.closed = False
        self.stale_clicks = 0  # the next N clicks fail as A-1 does with a ref that went stale

    def close(self) -> None:
        self.closed = True

    @property
    def navigations(self) -> list[str]:
        return [a["url"] for n, a in self.calls if n == "browser_navigate"]

    @property
    def clicks(self) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if n == "browser_click"]

    def _cards(self) -> list[FakeCard]:
        index = self._start // 25
        return self.pages[index] if index < len(self.pages) else []

    def _url(self) -> str:
        base = f"https://www.linkedin.com/jobs/search/?start={self._start}"
        return base + (f"&currentJobId={self._selected.job_id}" if self._selected else "")

    def _page(self) -> str:
        lines = ["- main [ref=m1]:", "  - list [ref=l1]:"]
        for i, card in enumerate(self._cards()):
            lines += _card_lines(i, card)
        detail = _detail(self._selected) if self._selected else ""
        return (
            f"### Page\n- Page URL: {self._url()}\n- Page Title: Jobs | LinkedIn\n"
            "### Snapshot\n```yaml\n" + "\n".join(lines) + "\n" + detail + "```"
        )

    def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        self.calls.append((name, dict(arguments)))
        if name == "browser_navigate":
            query = parse_qs(urlsplit(arguments["url"]).query)
            self._start = int(query.get("start", ["0"])[0])
            self._selected = None
            return ToolResult(self._page())
        if name == "browser_click":
            allowed = {"target", "element", "button", "doubleClick", "modifiers"}
            if "target" not in arguments or set(arguments) - allowed:
                return ToolResult("Invalid arguments for browser_click", is_error=True)
            if self.stale_clicks:
                self.stale_clicks -= 1
                return ToolResult(
                    f"Ref {arguments['target']} not found in the current page snapshot. "
                    "Try capturing new snapshot.",
                    is_error=True,
                )
            match = re.fullmatch(r"c(\d+)", arguments["target"])
            cards = self._cards()
            if not match or int(match.group(1)) >= len(cards):
                return ToolResult("no such element", is_error=True)
            self._selected = cards[int(match.group(1))]
            return ToolResult(self._page())
        if name == "browser_snapshot":
            if self.reject_target and "target" in arguments:
                return ToolResult("unknown argument: target", is_error=True)
            return ToolResult(self._page())
        return ToolResult("unknown tool", is_error=True)


def fake_answers(pages: list[list[FakeCard]], fit: dict[str, str] | None = None) -> Any:
    """The fake model: reads the prompt the way the real one would and returns typed data."""
    verdict = fit or {"stack": "fit", "location": "fit"}
    by_title = {c.title: c for page in pages for c in page}

    def answer(prompt: str) -> dict[str, Any]:
        if prompt.startswith("<profile>"):
            return verdict
        if "About the job" in prompt:
            heading = re.search(r'heading "([^"]+)" \[level=1\]', prompt)
            card = by_title[heading.group(1)] if heading else None
            assert card is not None
            return {"title": card.title, "company": card.company, **card.answer}
        start = re.search(r"start=(\d+)", prompt)
        index = int(start.group(1)) // 25 if start else 0
        shown = pages[index] if index < len(pages) else []
        return {
            "cards": [
                {"title": c.title, "company": c.company, "location": c.location} for c in shown
            ]
        }

    return answer
