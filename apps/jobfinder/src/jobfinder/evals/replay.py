"""Replay of recorded or synthetic pages as an MCP server, for tests (#24, NFR-M5).

`ReplaySession` implements the `McpSession` protocol and answers from a cassette.
`replay_transport` is an `httpx.MockTransport` that speaks Streamable HTTP, so the real
`HttpMcpSession` (and `BrowserGateway` on top of it) runs unchanged against recorded answers.

Neither can reach the network: a call that matches no recorded step is an MCP error
(«no recorded answer»), and the transport never forwards a request.
"""

import json
from collections.abc import Mapping
from typing import Any

import httpx

from jobfinder.browser.mcp_session import PROTOCOL_VERSION, SESSION_HEADER, ToolResult
from jobfinder.evals.dataset import Cassette, Page

NO_ANSWER = "no recorded answer"
REPLAY_SESSION_ID = "replay-session"
_MATCH_KEY = {"browser_navigate": "url", "browser_click": "element"}


class ReplaySession:
    """Answers `browser_navigate`, `browser_click` and `browser_snapshot` from one cassette.

    Navigate and click are matched by URL or by the element's accessible name, never by `ref`
    (refs change between runs), and set the current page. Snapshot returns the current page
    (its `target` argument is ignored) when the cassette has a snapshot step for it.
    """

    def __init__(self, cassette: Cassette, pages: Mapping[str, Page]) -> None:
        self._cassette = cassette
        self._pages = pages
        self._current: str | None = None
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        self.calls.append((name, dict(arguments)))
        page = self._answer(name, arguments)
        if page is None:
            return ToolResult(NO_ANSWER, is_error=True)
        return ToolResult(self._pages[page].snapshot)

    def close(self) -> None:
        self.closed = True

    def _answer(self, name: str, arguments: dict[str, Any]) -> str | None:
        if name == "browser_snapshot":
            return self._current if self._has_snapshot_step(self._current) else None
        key = _MATCH_KEY.get(name)
        if key is None:
            return None
        wanted = arguments.get(key)
        for step in self._cassette.steps:
            if step.tool == name and step.match and step.match.get(key) == wanted:
                self._current = step.page
                return step.page
        return None

    def _has_snapshot_step(self, page: str | None) -> bool:
        return page is not None and any(
            step.tool == "browser_snapshot" and step.page == page for step in self._cassette.steps
        )


class ReplayTransport(httpx.MockTransport):
    """A Streamable HTTP MCP server in memory. `session` shows the calls it received."""

    def __init__(
        self, cassette: Cassette, pages: Mapping[str, Page], *, event_stream: bool = False
    ) -> None:
        self.session = ReplaySession(cassette, pages)
        self.requests: list[str] = []  # JSON-RPC methods, in order
        self._event_stream = event_stream
        self._initialized = False
        super().__init__(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content)
            method = str(body["method"])
        except ValueError, KeyError, TypeError:
            return httpx.Response(400)
        self.requests.append(method)
        if method == "initialize":
            self._initialized = True
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "replay", "version": "0"},
            }
            return self._reply(body, result, {SESSION_HEADER: REPLAY_SESSION_ID})
        if request.headers.get(SESSION_HEADER) != REPLAY_SESSION_ID or not self._initialized:
            return httpx.Response(400)  # the client must initialize and echo the session id
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/call":
            params = body.get("params") or {}
            answer = self.session.call_tool(str(params.get("name")), params.get("arguments") or {})
            result = {
                "content": [{"type": "text", "text": answer.text}],
                "isError": answer.is_error,
            }
            return self._reply(body, result, {})
        error = {"code": -32601, "message": "method not found"}
        return self._reply(body, None, {}, error=error)

    def _reply(
        self,
        body: dict[str, Any],
        result: dict[str, Any] | None,
        headers: dict[str, str],
        *,
        error: dict[str, Any] | None = None,
    ) -> httpx.Response:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": body.get("id")}
        message.update({"error": error} if error else {"result": result})
        if self._event_stream:
            headers = {**headers, "content-type": "text/event-stream"}
            text = f"event: message\ndata: {json.dumps(message)}\n\n"
            return httpx.Response(200, headers=headers, text=text)
        return httpx.Response(200, headers=headers, json=message)


def replay_transport(
    cassette: Cassette, pages: Mapping[str, Page], *, event_stream: bool = False
) -> ReplayTransport:
    return ReplayTransport(cassette, pages, event_stream=event_stream)
