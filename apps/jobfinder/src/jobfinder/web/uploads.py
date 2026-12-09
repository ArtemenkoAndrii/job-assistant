"""Two small ASGI guards for the profile pages (spec #26: AC27, AC49).

- `BodyLimitMiddleware` stops an oversize upload while it arrives, before Starlette has spooled it.
- `NoStoreMiddleware` marks pages that show profile or settings data `Cache-Control: no-store`.
"""

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from jobfinder.domain.files import MAX_BYTES

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

# Two files of at most MAX_BYTES plus the form fields and multipart framing.
MAX_BODY = 2 * MAX_BYTES + 64 * 1024
UPLOAD_PATHS = frozenset({"/profiles", "/profiles/preview"})
NO_STORE_PREFIXES = ("/profiles", "/settings", "/runs", "/checks")


class BodyTooLarge(Exception):
    pass


async def _refuse(send: Send) -> None:
    body = b"The upload is too large."
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, limit: int = MAX_BODY, paths: frozenset[str] = UPLOAD_PATHS):
        self.app = app
        self.limit = limit
        self.paths = paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in self.paths:
            await self.app(scope, receive, send)
            return
        for name, value in scope["headers"]:
            if name == b"content-length" and value.isdigit() and int(value) > self.limit:
                await _refuse(send)
                return

        seen = 0
        started = False

        async def counted() -> Message:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.limit:
                    raise BodyTooLarge
            return message

        async def tracked(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted, tracked)
        except BodyTooLarge:
            if not started:
                await _refuse(send)


class NoStoreMiddleware:
    def __init__(self, app: ASGIApp, prefixes: tuple[str, ...] = NO_STORE_PREFIXES) -> None:
        self.app = app
        self.prefixes = prefixes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(self.prefixes):
            await self.app(scope, receive, send)
            return

        async def with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                kept = [v for k, v in message["headers"] if k.lower() == b"cache-control"]
                headers = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                # A route that already says `no-store` (the resume PDF) keeps its own value.
                keep = kept[0] if kept and b"no-store" in kept[0].lower() else b"no-store"
                headers.append((b"cache-control", keep))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_header)
