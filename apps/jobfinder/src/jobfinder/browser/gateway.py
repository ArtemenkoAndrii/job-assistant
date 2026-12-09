"""BrowserGateway: the only path to A-1 (ADR-0011, NFR-M2).

For the skeleton check it exposes one operation: open a LinkedIn jobs search page that the gateway
builds itself, take one snapshot, and report how big it was. Rules are code, not instructions:
tool allowlist, https and host check, daily page-load limit, pause between actions, and stop
triggers after every result.
"""

import logging
import random
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import quote, urlencode, urlsplit

from jobfinder.browser.cards import (
    card_refs,
    crop_to_details,
    crop_to_results,
    element_name,
    find_card_ref,
    inner_texts,
    job_id_from_url,
    redact,
    same_text,
)
from jobfinder.browser.mcp_session import (
    McpAuthError,
    McpSession,
    McpUnreachableError,
    ToolResult,
)
from jobfinder.browser.stop_triggers import evaluate
from jobfinder.domain.runs import Reason
from jobfinder.storage.page_loads import PageLoadCounter

BOARD = "linkedin"
SEARCH_KEYWORDS = (
    "software engineer"  # fixed and non-personal; no user or page input reaches the URL
)
SEARCH_HOST = "www.linkedin.com"
MIN_SNAPSHOT_CHARS = 100
PAUSE_RANGE = (1.0, 5.0)  # NFR-B6
MAX_POSITIONS = 5
MAX_POSITION_CHARS = 80
MAX_LOCATION_CHARS = 120
RESULTS_PER_PAGE = 25
MAX_SNAPSHOT_CHARS = 100_000  # a larger search page is cropped to its results list
MAX_VACANCY_SNAPSHOT_CHARS = 80_000  # a vacancy snapshot is cropped to the details pane to this
# ADR-0011 §4: a click is never made on an element whose own name holds one of these words.
DENIED_CLICK_WORDS = re.compile(
    r"\b(apply|easy apply|submit|send|save|follow|connect|message|sign in|log in|sign up|like"
    r"|report|share|upload|accept|agree)\b",
    re.IGNORECASE,
)

_URL_LINE = re.compile(r"^\s*-?\s*Page URL:\s*(\S+)", re.MULTILINE)
_TITLE_LINE = re.compile(r"^\s*-?\s*Page Title:\s*(.*)$", re.MULTILINE)


log = logging.getLogger(__name__)


def _tool_error(tool: str) -> BrowserBlockedError:
    """A tool answered with an error. Log the tool and the reason only: the tool's error text can
    hold page content (NFR-P6)."""
    log.warning("browser tool %s returned an error: %s", tool, Reason.BROWSER_TOOL_ERROR.value)
    return BrowserBlockedError(Reason.BROWSER_TOOL_ERROR)


class BrowserBlockedError(Exception):
    """The gateway stopped; `reason` says why. There is no retry."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class NoPositionsError(Exception):
    """The profile has no position to search for: a search run cannot start (spec AC23)."""


class DetailsNotFoundError(Exception):
    """A vacancy snapshot is too large and its details pane cannot be found: it is not read."""


class CardNotFoundError(Exception):
    """The card could not be found in a fresh snapshot. There is no blind retry (spec AC30)."""


class StaleCardError(Exception):
    """The click was refused twice because the ref was no longer in A-1's page (it goes stale
    within seconds of a page load)."""


STALE_REF = re.compile(r"ref .* not found in the current page snapshot", re.IGNORECASE)


class ClickRefusedError(Exception):
    """A click the click policy does not allow was asked for (ADR-0011 §4)."""


def profile_search_url(positions: list[str], location: str | None, start: int = 0) -> str:
    """The search URL of a profile: positions and location only, nothing else of the profile.

    All positions go into one search, each in parentheses and joined with OR, with no quotes
    (intent decision 9): `(Lead Backend) OR (Solution Architect) in Madrid`.
    """
    names = [p.strip()[:MAX_POSITION_CHARS] for p in positions if p.strip()][:MAX_POSITIONS]
    if not names:
        raise NoPositionsError
    keywords = " OR ".join(f"({name})" for name in names)
    query = {"keywords": keywords}
    if location and location.strip():
        place = location.strip()[:MAX_LOCATION_CHARS]
        # LinkedIn's results page (/jobs/search-results/) drops `location=` and reads the keywords
        # as a sentence, so the place is also named in them (A-1 check, #27).
        query["keywords"] = f"{keywords} in {place}"
        query["location"] = place
    query["f_TPR"] = "r604800"
    query["start"] = str(start)
    return f"https://{SEARCH_HOST}/jobs/search/?{urlencode(query, quote_via=quote)}"


def search_url() -> str:
    """The jobs search URL, built from constants (ADR-0011 §3)."""
    return f"https://{SEARCH_HOST}/jobs/search/?keywords={quote(SEARCH_KEYWORDS)}&f_TPR=r604800"


class BrowserGateway:
    def __init__(
        self,
        session: McpSession,
        counter: PageLoadCounter,
        *,
        sleep: Callable[[float], None] = time.sleep,
        uniform: Callable[[float, float], float] = random.uniform,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        redact_values: tuple[str, ...] = (),
    ) -> None:
        self._redact_values = redact_values
        self._last_url: str | None = None
        self._targeted = True
        self._session = session
        self._counter = counter
        self._sleep = sleep
        self._uniform = uniform
        self._clock = clock

    def check_search_page(self) -> int:
        """Open the search page and take one snapshot. Returns the snapshot's size in characters."""
        if not self._counter.increment_if_below(BOARD, self._clock()):
            raise BrowserBlockedError(Reason.DAILY_LIMIT)
        url = search_url()
        navigated = self._call("browser_navigate", {"url": url})
        self._inspect(navigated, fallback_url=url)
        self._sleep(self._uniform(*PAUSE_RANGE))
        snapshot = self._call("browser_snapshot", {})
        final_url = self._inspect(snapshot, fallback_url=url)
        if len(snapshot.text.strip()) < MIN_SNAPSHOT_CHARS:
            raise BrowserBlockedError(Reason.EMPTY_SNAPSHOT)
        self._check_policy(final_url)
        return len(snapshot.text)

    def open_search_page(self, positions: list[str], location: str | None, page: int) -> None:
        """Load result page `page` (0 or 1) of the profile's search."""
        url = profile_search_url(positions, location, start=page * RESULTS_PER_PAGE)
        self._load(url)

    def snapshot(self, mode: str = "search") -> str:
        """The current page as text, owner identifiers removed.

        The tool is asked for the `main` region (the results list and the details pane, without
        the header and the filters). If it rejects `target`, the full snapshot is taken and
        cropped here. `search`: cropped to the results list when large. `vacancy`: cropped to the
        job details pane, never to the list; if the pane cannot be found, `DetailsNotFoundError`
        is raised whatever the size, so a snapshot that may hold the list is never read.
        The stop triggers run on this snapshot, not only on the navigate result (which holds a
        file path, not the page).
        """
        result = self._take_snapshot()
        url = self._inspect(result, fallback_url=self._last_url or "")
        if len(result.text.strip()) < MIN_SNAPSHOT_CHARS:
            raise BrowserBlockedError(Reason.EMPTY_SNAPSHOT)
        self._check_policy(url)
        self._last_url = url
        if mode == "vacancy":
            text = crop_to_details(result.text, MAX_VACANCY_SNAPSHOT_CHARS)
            if text is None:
                raise DetailsNotFoundError
        else:
            text = crop_to_results(result.text, MAX_SNAPSHOT_CHARS)
        return redact(text, self._redact_values)

    def _take_snapshot(self) -> ToolResult:
        if self._targeted:
            try:
                result = self._session.call_tool("browser_snapshot", {"target": "main"})
            except McpAuthError:
                raise BrowserBlockedError(Reason.A1_AUTH) from None
            except McpUnreachableError:
                raise BrowserBlockedError(Reason.A1_UNREACHABLE) from None
            if not result.is_error:
                return result
            self._targeted = False  # the tool rejected `target`: use full snapshots from now on
        return self._call("browser_snapshot", {})

    def open_card(self, title: str, company: str) -> None:
        """Click the card of this title and company, found in a fresh snapshot just before."""
        for attempt in range(2):  # a stale ref: one fresh snapshot and one more click
            fresh = self._call("browser_snapshot", {})
            self._inspect(fresh, fallback_url=self._last_url or "")
            ref = find_card_ref(fresh.text, title, company)
            if ref is None:
                raise CardNotFoundError
            try:
                self._click_card(ref, fresh.text, title, company)
                return
            except StaleCardError:
                if attempt == 1:
                    raise

    def current_job_id(self) -> str | None:
        """The job id in the URL of the page the browser is on, if there is one."""
        return job_id_from_url(self._last_url)

    def _click_card(
        self, ref: str, latest_snapshot: str, title: str | None = None, company: str | None = None
    ) -> None:
        """A click only on a card element that is in the latest snapshot (ADR-0011 §4).

        The denied words apply to every element except what is a card's own. The card's name is
        its title ("Message Queue Engineer"), or, on the AI-search layout, the texts of the whole
        card: title, company, city, badges ("Easy Apply", "Promoted") and the names of its inner
        buttons ("More options", "Dismiss <title> job"). Every text below the card element is
        removed from the name first, and the rest is checked. The inner buttons are not cards, so
        a click on them is refused by the ref check above.
        """
        if ref not in card_refs(latest_snapshot):
            raise ClickRefusedError
        name = element_name(latest_snapshot, ref)
        if not (title is not None and same_text(name, title)):
            rest = name
            known = [*inner_texts(latest_snapshot, ref), title or "", company or ""]
            for text in sorted(known, key=len, reverse=True):  # the longest first
                if text.strip():
                    rest = re.sub(re.escape(text.strip()), " ", rest, flags=re.IGNORECASE)
            if DENIED_CLICK_WORDS.search(rest):
                raise ClickRefusedError
        previous = self._last_url
        result = self._click(ref)
        url = self._inspect(result, fallback_url=previous or "")
        self._check_policy(url)
        self._sleep(self._uniform(*PAUSE_RANGE))
        if url != previous:  # the URL changed: a page load counts (NFR-B3)
            if not self._counter.increment_if_below(BOARD, self._clock()):
                raise BrowserBlockedError(Reason.DAILY_LIMIT)
            self._last_url = url

    def _click(self, ref: str) -> ToolResult:
        """`browser_click` takes the element as `target` (A-1's tool schema)."""
        try:
            result = self._session.call_tool(
                "browser_click", {"target": ref, "element": "job card"}
            )
        except McpAuthError:
            raise BrowserBlockedError(Reason.A1_AUTH) from None
        except McpUnreachableError:
            raise BrowserBlockedError(Reason.A1_UNREACHABLE) from None
        if result.is_error:
            if STALE_REF.search(result.text):
                raise StaleCardError
            raise _tool_error("browser_click")  # an unknown tool error
        return result

    def _load(self, url: str) -> None:
        if not self._counter.increment_if_below(BOARD, self._clock()):
            raise BrowserBlockedError(Reason.DAILY_LIMIT)
        navigated = self._call("browser_navigate", {"url": url})
        final = self._inspect(navigated, fallback_url=url)
        self._check_policy(final)
        self._last_url = final
        self._sleep(self._uniform(*PAUSE_RANGE))

    def _call(self, tool: str, arguments: dict[str, str]) -> ToolResult:
        try:
            result = self._session.call_tool(tool, arguments)
        except McpAuthError:
            raise BrowserBlockedError(Reason.A1_AUTH) from None
        except McpUnreachableError:
            raise BrowserBlockedError(Reason.A1_UNREACHABLE) from None
        if result.is_error:
            raise _tool_error(tool)
        return result

    def _inspect(self, result: ToolResult, *, fallback_url: str) -> str:
        """Run the stop triggers over a result; returns the page URL it reports."""
        url_match = _URL_LINE.search(result.text)
        title_match = _TITLE_LINE.search(result.text)
        url = url_match.group(1) if url_match else fallback_url
        title = title_match.group(1) if title_match else ""
        reason = evaluate(url, title, result.text)
        if reason is not None:
            raise BrowserBlockedError(reason)
        return url

    @staticmethod
    def _check_policy(url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != SEARCH_HOST:
            raise BrowserBlockedError(Reason.OFF_POLICY)
        if not parts.path.startswith("/jobs/"):
            raise BrowserBlockedError(Reason.OFF_POLICY)
