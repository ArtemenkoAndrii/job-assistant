"""BrowserGateway search and open (spec #27: AC22, AC23, AC30, AC31, AC34)."""

import logging
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from jobfinder.browser.gateway import (
    BrowserBlockedError,
    BrowserGateway,
    CardNotFoundError,
    ClickRefusedError,
    NoPositionsError,
    StaleCardError,
    profile_search_url,
)
from jobfinder.browser.mcp_session import McpUnreachableError, ToolResult
from jobfinder.domain.runs import Reason
from jobfinder.storage.page_loads import InMemoryPageLoadCounter
from tests.unit.linkedin_fakes import FakeCard, FakeLinkedIn

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def gateway(fake: FakeLinkedIn, **kwargs: object) -> BrowserGateway:
    return BrowserGateway(
        fake,
        InMemoryPageLoadCounter(),
        sleep=lambda _s: None,
        uniform=lambda a, _b: a,
        clock=lambda: NOW,
        **kwargs,  # pyright: ignore[reportArgumentType]
    )


def test_ac22_the_url_holds_positions_location_and_the_past_week_only() -> None:
    url = profile_search_url(["Lead Backend", "Solution Architect"], "Madrid")
    parts = urlsplit(url)
    assert (parts.scheme, parts.hostname, parts.path) == (
        "https",
        "www.linkedin.com",
        "/jobs/search/",
    )
    query = parse_qs(parts.query)
    assert query["keywords"] == ["(Lead Backend) OR (Solution Architect) in Madrid"]
    assert "%28Lead%20Backend%29%20OR%20%28Solution%20Architect%29%20in%20Madrid" in url
    assert query["location"] == ["Madrid"] and query["f_TPR"] == ["r604800"]
    assert set(query) == {"keywords", "location", "f_TPR", "start"}
    assert '"' not in url and "%22" not in url


def test_ac22_extra_and_long_positions_are_cut() -> None:
    names = [f"Position {i}" for i in range(8)]
    keywords = parse_qs(urlsplit(profile_search_url(names, None)).query)["keywords"][0]
    assert keywords.count(" OR ") == 4 and "Position 5" not in keywords
    long = parse_qs(urlsplit(profile_search_url(["x" * 200], None)).query)["keywords"][0]
    assert long == f"({'x' * 80})"
    assert parse_qs(urlsplit(profile_search_url(["Dev"], "y" * 300)).query)["location"] == [
        "y" * 120
    ]


def test_ac23_no_location_means_no_parameter_and_no_position_is_refused() -> None:
    assert "location" not in parse_qs(urlsplit(profile_search_url(["Dev"], None)).query)
    assert "location" not in parse_qs(urlsplit(profile_search_url(["Dev"], "  ")).query)
    for empty in ([], ["", "  "]):
        with pytest.raises(NoPositionsError):
            profile_search_url(empty, "Madrid")


def test_the_second_page_starts_at_25_and_each_page_counts_as_a_load() -> None:
    fake = FakeLinkedIn([[FakeCard("A", "X")], [FakeCard("B", "Y")]])
    counter = InMemoryPageLoadCounter()
    gw = BrowserGateway(fake, counter, sleep=lambda _s: None, clock=lambda: NOW)
    gw.open_search_page(["Dev"], None, 0)
    gw.open_search_page(["Dev"], None, 1)
    assert [parse_qs(urlsplit(u).query)["start"] for u in fake.navigations] == [["0"], ["25"]]


def test_ac30_a_card_is_found_in_a_fresh_snapshot_and_only_it_is_clicked() -> None:
    fake = FakeLinkedIn(
        [[FakeCard("First", "Acme"), FakeCard("Second", "Beta", job_id="9000000002")]]
    )
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    gw.open_card("Second", "Beta")
    assert [c["target"] for c in fake.clicks] == ["c1"]
    # the fresh snapshot was taken after the last navigation and before the click
    names = [n for n, _ in fake.calls]
    assert names[-2:] == ["browser_snapshot", "browser_click"]


def test_ac30_a_card_that_is_not_there_is_not_clicked_and_not_retried() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    with pytest.raises(CardNotFoundError):
        gw.open_card("Missing", "Acme")
    assert fake.clicks == []
    assert [n for n, _ in fake.calls].count("browser_snapshot") == 1


def test_ac30_a_ref_that_is_not_a_card_in_the_latest_snapshot_is_refused() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    latest = fake.call_tool("browser_snapshot", {}).text
    for ref in ("l1", "m1", "t0", "c99"):
        with pytest.raises(ClickRefusedError):
            gw._click_card(ref, latest)  # pyright: ignore[reportPrivateUsage]
    assert fake.clicks == []


def test_ac30_a_card_whose_own_name_says_apply_is_refused() -> None:
    page = (
        "### Page\n- Page URL: https://www.linkedin.com/jobs/search/\n- Page Title: Jobs\n"
        "### Snapshot\n```yaml\n- list [ref=l]:\n  - listitem [ref=i]:\n"
        '    - button "Easy Apply" [ref=b1] [cursor=pointer]:\n      - generic [ref=t]: Dev\n```'
    )
    gw = gateway(FakeLinkedIn([[]]))
    with pytest.raises(ClickRefusedError):
        gw._click_card("b1", page)  # pyright: ignore[reportPrivateUsage]


def test_ac31_the_job_id_is_read_from_the_page_url_after_the_click() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme", job_id="4012345678")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    assert gw.current_job_id() is None
    gw.open_card("First", "Acme")
    gw.snapshot()
    assert gw.current_job_id() == "4012345678"


class CountingCounter(InMemoryPageLoadCounter):
    def __init__(self) -> None:
        super().__init__()
        self.loads = 0

    def increment_if_below(self, board: str, now: datetime, limit: int = 1_000_000) -> bool:
        allowed = super().increment_if_below(board, now, limit)
        self.loads += allowed
        return allowed


def test_a_click_that_changes_the_url_counts_a_page_load() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme")]])
    counter = CountingCounter()
    gw = BrowserGateway(fake, counter, sleep=lambda _s: None, clock=lambda: NOW)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    assert counter.loads == 1
    gw.open_card("First", "Acme")
    assert counter.loads == 2


def test_the_daily_limit_stops_a_card_click() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme")]])
    counter = InMemoryPageLoadCounter()
    gw = BrowserGateway(fake, counter, sleep=lambda _s: None, clock=lambda: NOW)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    while counter.increment_if_below("linkedin", NOW):
        pass
    with pytest.raises(BrowserBlockedError) as info:
        gw.open_card("First", "Acme")
    assert info.value.reason == Reason.DAILY_LIMIT


def test_ac34_the_profile_name_and_email_are_replaced_in_a_snapshot() -> None:
    fake = FakeLinkedIn([[FakeCard("Dev for Alex Example", "alex@example.com Ltd")]])
    gw = gateway(fake, redact_values=("Alex Example", "alex@example.com"))
    gw.open_search_page(["Dev"], None, 0)
    text = gw.snapshot()
    assert "Alex Example" not in text and "alex@example.com" not in text
    assert "[redacted]" in text


def test_a_snapshot_over_the_limit_is_cropped_not_refused() -> None:
    cards = [FakeCard(f"Title {i}", "Acme", body="x" * 10) for i in range(60)]
    fake = FakeLinkedIn([cards])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    from jobfinder.browser import gateway as module

    original = module.MAX_SNAPSHOT_CHARS
    module.MAX_SNAPSHOT_CHARS = 1_500
    try:
        text = gw.snapshot()
    finally:
        module.MAX_SNAPSHOT_CHARS = original
    assert len(text) <= 1_500 and "Title 0" in text


# -- review of #102: the vacancy snapshot and the click policy ------------------------------


def test_an_over_long_split_view_keeps_the_details_and_drops_the_list() -> None:
    from jobfinder.browser import gateway as module

    cards = [FakeCard(f"List role {i}", "Acme", job_id=str(9_000_000_000 + i)) for i in range(120)]
    cards[7] = FakeCard("Wanted role", "Acme", job_id="9000000007", body="DETAILS BODY " + "x" * 50)
    fake = FakeLinkedIn([cards])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    gw.open_card("Wanted role", "Acme")
    original = module.MAX_VACANCY_SNAPSHOT_CHARS
    module.MAX_VACANCY_SNAPSHOT_CHARS = 2_000
    try:
        text = gw.snapshot("vacancy")
    finally:
        module.MAX_VACANCY_SNAPSHOT_CHARS = original
    assert len(text) <= 2_000
    assert "DETAILS BODY" in text and "Wanted role" in text
    assert "List role 3" not in text and "List role 100" not in text


def test_a_details_pane_that_cannot_be_found_in_a_large_page_is_not_read() -> None:
    from jobfinder.browser import gateway as module
    from jobfinder.browser.gateway import DetailsNotFoundError

    cards = [FakeCard(f"List role {i}", "Acme") for i in range(60)]
    cards[0] = FakeCard("Hidden pane", "Acme", job_id="9000000009", heading="Something else")
    fake = FakeLinkedIn([cards])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    gw.open_card("Hidden pane", "Acme")
    original = module.MAX_VACANCY_SNAPSHOT_CHARS
    module.MAX_VACANCY_SNAPSHOT_CHARS = 1_500
    try:
        with pytest.raises(DetailsNotFoundError):
            gw.snapshot("vacancy")
    finally:
        module.MAX_VACANCY_SNAPSHOT_CHARS = original


def test_a_details_pane_that_cannot_be_found_is_never_returned_whatever_the_size() -> None:
    from jobfinder.browser.gateway import DetailsNotFoundError

    fake = FakeLinkedIn([[FakeCard("Hidden pane", "Acme", heading="Something else")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    gw.open_card("Hidden pane", "Acme")
    with pytest.raises(DetailsNotFoundError):
        gw.snapshot("vacancy")  # a small page: still not read, it may hold the results list


def test_the_snapshot_asks_for_the_main_region() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    snapshots = [a for n, a in fake.calls if n == "browser_snapshot"]
    assert snapshots == [{"target": "main"}]


def test_a_tool_that_rejects_target_falls_back_to_the_full_snapshot_once() -> None:
    fake = FakeLinkedIn([[FakeCard("First", "Acme")]], reject_target=True)
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    assert "First" in gw.snapshot()
    gw.snapshot()
    snapshots = [a for n, a in fake.calls if n == "browser_snapshot"]
    assert snapshots == [{"target": "main"}, {}, {}]  # `target` is not tried again


def test_the_stop_triggers_run_on_the_snapshot_not_only_on_the_navigate_result() -> None:
    class LoginOnSnapshot(FakeLinkedIn):
        def call_tool(self, name: str, arguments: dict[str, object]) -> ToolResult:
            if name == "browser_snapshot":
                return ToolResult(
                    "### Page\n- Page URL: https://www.linkedin.com/authwall?x=1\n"
                    "- Page Title: Sign in | LinkedIn\n### Snapshot\n- text: Sign in to view"
                )
            return ToolResult("snapshot-file.yml")  # navigate returns a file name, not the page

    gw = gateway(LoginOnSnapshot([[]]))
    gw.open_search_page(["Dev"], None, 0)
    with pytest.raises(BrowserBlockedError) as info:
        gw.snapshot()
    assert info.value.reason == Reason.LOGIN_WALL


def test_the_denied_words_do_not_apply_to_a_job_cards_own_name() -> None:
    title = "Message Queue Engineer"
    page = (
        "### Page\n- Page URL: https://www.linkedin.com/jobs/search/\n- Page Title: Jobs\n"
        "### Snapshot\n```yaml\n- list [ref=l]:\n  - listitem [ref=i]:\n"
        f'    - button "{title}" [ref=b1] [cursor=pointer]:\n'
        "      - generic [ref=t]: Acme\n      - generic [ref=o]: Madrid\n```"
    )
    gw = gateway(FakeLinkedIn([[]]))
    with pytest.raises(BrowserBlockedError):  # allowed: it reaches the click, which this fake fails
        gw._click_card("b1", page, title)  # pyright: ignore[reportPrivateUsage]
    assert [n for n, _ in gw._session.calls][-1:] == ["browser_click"]  # type: ignore[attr-defined]  # pyright: ignore
    with pytest.raises(ClickRefusedError):  # the same name on an element that is not the title
        gw._click_card("b1", page, "Another Title")  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ClickRefusedError):
        gw._click_card("b1", page)  # pyright: ignore[reportPrivateUsage]


def test_a_card_with_a_denied_word_in_its_title_is_opened_through_the_gateway() -> None:
    fake = FakeLinkedIn([[FakeCard("Message Queue Engineer", "Acme", job_id="9000000005")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.snapshot()
    gw.open_card("Message Queue Engineer", "Acme")
    assert [c["target"] for c in fake.clicks] == ["c0"]


def test_the_click_follows_a_1s_schema_target_required_and_no_unknown_parameter() -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.open_card("A", "Acme")
    assert fake.clicks == [{"target": "c0", "element": "job card"}]
    assert fake.call_tool("browser_click", {"ref": "c0"}).is_error  # the old shape is rejected
    assert fake.call_tool("browser_click", {"target": "c0", "x": 1}).is_error


def test_a_stale_ref_gets_one_fresh_snapshot_and_one_more_click() -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])
    fake.stale_clicks = 1
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    gw.open_card("A", "Acme")
    names = [n for n, _ in fake.calls]
    assert names[-4:] == ["browser_snapshot", "browser_click", "browser_snapshot", "browser_click"]


def test_a_second_stale_ref_is_a_stale_card_and_not_a_block() -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])
    fake.stale_clicks = 2
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    with pytest.raises(StaleCardError):
        gw.open_card("A", "Acme")
    assert len(fake.clicks) == 2  # no third click


def _failing(fake: FakeLinkedIn, tool: str, text: str) -> None:
    original = fake.call_tool

    def call_tool(name: str, arguments: dict[str, object]) -> ToolResult:
        if name == tool:
            return ToolResult(text, is_error=True)
        return original(name, arguments)

    fake.call_tool = call_tool  # type: ignore[method-assign]


def test_an_unknown_click_error_blocks_as_browser_tool_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])
    _failing(fake, "browser_click", "Something else broke: page text Acme secret")
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    with caplog.at_level(logging.DEBUG), pytest.raises(BrowserBlockedError) as blocked:
        gw.open_card("A", "Acme")
    assert blocked.value.reason == Reason.BROWSER_TOOL_ERROR
    assert "browser_click" in caplog.text and "browser_tool_error" in caplog.text
    assert "page text" not in caplog.text and "secret" not in caplog.text


def test_a_navigate_error_blocks_as_browser_tool_error(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])
    _failing(fake, "browser_navigate", "net::ERR with page text")
    with caplog.at_level(logging.DEBUG), pytest.raises(BrowserBlockedError) as blocked:
        gateway(fake).open_search_page(["Dev"], None, 0)
    assert blocked.value.reason == Reason.BROWSER_TOOL_ERROR
    assert "browser_navigate" in caplog.text and "page text" not in caplog.text


def test_an_untargeted_snapshot_error_blocks_as_browser_tool_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])
    _failing(fake, "browser_snapshot", "snapshot failed with page text")  # targeted one too
    gw = gateway(fake)
    gw.open_search_page(["Dev"], None, 0)
    with caplog.at_level(logging.DEBUG), pytest.raises(BrowserBlockedError) as blocked:
        gw.snapshot()
    assert blocked.value.reason == Reason.BROWSER_TOOL_ERROR
    assert "browser_snapshot" in caplog.text and "page text" not in caplog.text


def test_an_unreachable_a1_stays_a1_unreachable() -> None:
    fake = FakeLinkedIn([[FakeCard("A", "Acme")]])

    def call_tool(name: str, arguments: dict[str, object]) -> ToolResult:
        raise McpUnreachableError("HTTP 502")

    fake.call_tool = call_tool  # type: ignore[method-assign]
    with pytest.raises(BrowserBlockedError) as blocked:
        gateway(fake).open_search_page(["Dev"], None, 0)
    assert blocked.value.reason == Reason.A1_UNREACHABLE


def _ai_page(shape: str, title: str = "Platform Engineer") -> str:
    fake = FakeLinkedIn([[FakeCard(title, "Northwind Labs", shape=shape)]])
    return fake.call_tool("browser_navigate", {"url": "https://x/?start=0"}).text


def test_a_card_button_is_clicked_although_its_name_holds_its_inner_buttons_texts() -> None:
    for shape in ("button_title_first", "button_company_first"):
        fake = FakeLinkedIn([[FakeCard("Platform Engineer", "Northwind Labs", shape=shape)]])
        gw = gateway(fake)
        gw.open_search_page(["Dev"], None, 0)
        gw.snapshot()
        gw.open_card("Platform Engineer", "Northwind Labs")
        assert [c["target"] for c in fake.clicks] == ["c0"], shape


def test_the_inner_buttons_of_a_card_are_never_clicked() -> None:
    page = _ai_page("button_title_first")
    gw = gateway(FakeLinkedIn([[]]))
    for inner in ("x0", "z0"):  # "More options", "Dismiss <title> job"
        with pytest.raises(ClickRefusedError):
            gw._click_card(inner, page, "Platform Engineer", "Northwind Labs")  # pyright: ignore


def test_a_denied_word_outside_the_known_parts_of_a_card_name_still_refuses() -> None:
    page = _ai_page("button_title_first").replace("Viewed", "Apply now")
    gw = gateway(FakeLinkedIn([[]]))
    with pytest.raises(ClickRefusedError):
        gw._click_card("c0", page, "Platform Engineer", "Northwind Labs")  # pyright: ignore


EASY_APPLY_PAGE = (
    "### Page\n- Page URL: https://www.linkedin.com/jobs/search/\n- Page Title: Jobs\n"
    "### Snapshot\n```yaml\n- main [ref=m]:\n"
    '  - button "Platform Engineer (Verified job) Northwind Labs Madrid Easy Apply '
    "Actively reviewing applicants Be an early applicant Dismiss Platform Engineer job "
    'Posted 2 days ago" [ref=c0] [cursor=pointer]:\n'
    "    - generic [ref=g1]:\n"
    "      - generic [ref=t0]: Platform Engineer (Verified job)\n"
    "      - paragraph [ref=n0]: Northwind Labs\n"
    "      - paragraph [ref=o0]: Madrid\n"
    "      - paragraph [ref=b1]: Easy Apply\n"
    "      - paragraph [ref=b2]: Actively reviewing applicants\n"
    "      - paragraph [ref=b3]: Be an early applicant\n"
    "      - paragraph [ref=b4]: Posted 2 days ago\n"
    '      - button "Easy Apply" [ref=a1]\n'
    '      - button "Dismiss Platform Engineer job" [ref=z0]\n```'
)


def test_a_card_with_badges_such_as_easy_apply_is_clicked() -> None:
    gw = gateway(FakeLinkedIn([[]]))
    with pytest.raises(BrowserBlockedError):  # allowed: it reaches the click, which this fake fails
        gw._click_card("c0", EASY_APPLY_PAGE, "Platform Engineer", "Northwind Labs")  # pyright: ignore
    assert [n for n, _ in gw._session.calls][-1:] == ["browser_click"]  # type: ignore[attr-defined]  # pyright: ignore


def test_a_nested_easy_apply_button_is_never_clicked() -> None:
    gw = gateway(FakeLinkedIn([[]]))
    with pytest.raises(ClickRefusedError):
        gw._click_card("a1", EASY_APPLY_PAGE, "Platform Engineer", "Northwind Labs")  # pyright: ignore


def test_a_stray_denied_word_in_a_card_name_outside_its_texts_still_refuses() -> None:
    page = EASY_APPLY_PAGE.replace('Posted 2 days ago" [ref=c0]', 'Submit now" [ref=c0]')
    gw = gateway(FakeLinkedIn([[]]))
    with pytest.raises(ClickRefusedError):
        gw._click_card("c0", page, "Platform Engineer", "Northwind Labs")  # pyright: ignore
