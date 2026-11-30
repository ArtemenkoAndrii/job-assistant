"""ReplaySession and replay_transport: replay semantics and the wire protocol (#24)."""

from pathlib import Path

import httpx
import pytest

from jobfinder.browser.mcp_session import HttpMcpSession, McpUnreachableError
from jobfinder.evals.dataset import Dataset, load_dataset
from jobfinder.evals.replay import NO_ANSWER, ReplaySession, replay_transport

SYNTHETIC = Path(__file__).resolve().parents[4] / "evals" / "synthetic"
SEARCH_URL = "https://www.linkedin.com/jobs/search/?keywords=software%20engineer&f_TPR=r604800"


@pytest.fixture(scope="module")
def data() -> Dataset:
    return load_dataset(SYNTHETIC)


def session(data: Dataset, cassette: str = "search-linkedin-01") -> ReplaySession:
    return ReplaySession(data.cassettes[cassette], data.pages)


def test_flow_search_card_vacancy(data: Dataset) -> None:
    replay = session(data)
    search = replay.call_tool("browser_navigate", {"url": SEARCH_URL})
    assert search.text == data.pages["pages/search-linkedin.json"].snapshot
    assert replay.call_tool("browser_snapshot", {}).text == search.text
    vacancy = replay.call_tool(
        "browser_click", {"element": "Senior Platform Engineer", "ref": "e9"}
    )
    assert vacancy.text == data.pages["pages/vacancy-linkedin.json"].snapshot
    assert replay.call_tool("browser_snapshot", {"target": "e1"}).text == vacancy.text
    assert [name for name, _ in replay.calls] == [
        "browser_navigate",
        "browser_snapshot",
        "browser_click",
        "browser_snapshot",
    ]


def test_click_ignores_the_ref(data: Dataset) -> None:
    replay = session(data)
    replay.call_tool("browser_navigate", {"url": SEARCH_URL})
    first = replay.call_tool("browser_click", {"element": "Senior Platform Engineer", "ref": "a"})
    again = replay.call_tool("browser_click", {"element": "Senior Platform Engineer", "ref": "b"})
    assert first == again
    assert not first.is_error


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("browser_navigate", {"url": "https://www.linkedin.com/jobs/other"}),
        ("browser_click", {"element": "Not on the page"}),
        ("browser_snapshot", {}),  # nothing opened yet
        ("browser_type", {"text": "x"}),
        ("browser_evaluate", {"function": "() => 1"}),
    ],
)
def test_unrecorded_call_is_an_error(tool: str, arguments: dict[str, str], data: Dataset) -> None:
    replay = session(data)
    result = replay.call_tool(tool, arguments)
    assert result.is_error
    assert result.text == NO_ANSWER
    assert replay.calls == [(tool, arguments)]


def test_a_failed_navigation_keeps_the_current_page(data: Dataset) -> None:
    replay = session(data)
    replay.call_tool("browser_navigate", {"url": SEARCH_URL})
    assert replay.call_tool("browser_navigate", {"url": "https://example.org/"}).is_error
    assert not replay.call_tool("browser_snapshot", {}).is_error


def test_close_is_recorded(data: Dataset) -> None:
    replay = session(data)
    replay.close()
    assert replay.closed


@pytest.mark.parametrize("event_stream", [False, True])
def test_http_session_runs_unchanged_against_the_transport(
    data: Dataset, event_stream: bool
) -> None:
    transport = replay_transport(
        data.cassettes["search-linkedin-01"], data.pages, event_stream=event_stream
    )
    with HttpMcpSession("https://a1.example/mcp", "id", "secret", transport=transport) as mcp:
        navigated = mcp.call_tool("browser_navigate", {"url": SEARCH_URL})
        clicked = mcp.call_tool("browser_click", {"element": "Senior Platform Engineer"})
        missing = mcp.call_tool("browser_click", {"element": "Nothing"})
    assert navigated.text == data.pages["pages/search-linkedin.json"].snapshot
    assert clicked.text == data.pages["pages/vacancy-linkedin.json"].snapshot
    assert missing.is_error
    assert transport.requests == [
        "initialize",
        "notifications/initialized",
        "tools/call",
        "tools/call",
        "tools/call",
    ]
    assert len(transport.session.calls) == 3


def test_transport_rejects_a_call_without_the_session_header(data: Dataset) -> None:
    transport = replay_transport(data.cassettes["search-linkedin-01"], data.pages)
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "browser_snapshot"},
    }
    with httpx.Client(transport=transport) as client:
        assert client.post("https://a1.example/mcp", json=body).status_code == 400
        assert client.post("https://a1.example/mcp", content=b"not json").status_code == 400


def test_unknown_method_is_an_mcp_error(data: Dataset) -> None:
    transport = replay_transport(data.cassettes["search-linkedin-01"], data.pages)
    with HttpMcpSession("https://a1.example/mcp", "i", "s", transport=transport) as mcp:
        mcp.call_tool("browser_navigate", {"url": SEARCH_URL})
        with pytest.raises(McpUnreachableError):
            mcp._request("resources/list", {})
