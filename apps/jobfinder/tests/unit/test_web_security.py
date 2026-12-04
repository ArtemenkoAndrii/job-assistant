"""Security and privacy of the new routes (spec #26: AC27, AC48-AC51)."""

import logging
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from jobfinder.storage.file_store import InMemoryFileStore
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.web.uploads import MAX_BODY, BodyLimitMiddleware
from tests.conftest import HOST
from tests.unit.web_helpers import (
    EMAIL,
    PHONE,
    RESUME_TEXT,
    gateway_for,
    payload_of,
    post_headers,
    preview,
    save,
    scripted,
)

POSTS = [
    "/profiles",
    "/profiles/preview",
    "/profiles/x/activate",
    "/profiles/x/deactivate",
    "/profiles/x/delete",
    "/settings/email",
    "/profiles/x/runs",
    "/runs/x/resume",
]
GETS = [
    "/profiles",
    "/profiles/new",
    "/profiles/preview/clear",
    "/profiles/x/delete",
    "/settings",
    "/runs",
    "/runs/x",
]


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client(gateway=gateway_for(scripted()))


@pytest.mark.parametrize("path", POSTS)
def test_ac48_no_identity_is_401_and_a_foreign_origin_is_refused(
    client: TestClient, owner_headers: dict[str, str], path: str
) -> None:
    assert client.post(path, headers={"origin": f"https://{HOST}"}).status_code == 401
    foreign = {**owner_headers, "origin": "https://evil.example.com"}
    assert client.post(path, headers=foreign).status_code == 403
    assert client.post(path, headers=owner_headers).status_code == 403  # no Origin at all


@pytest.mark.parametrize("path", GETS)
def test_ac48_a_signed_in_stranger_gets_403_on_every_page(
    client: TestClient, make_token: Callable[..., str], path: str
) -> None:
    from jobfinder.web.auth import IAP_HEADER

    stranger = {IAP_HEADER: make_token("someone@example.test")}
    assert client.get(path, headers=stranger).status_code == 403
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", ["/profiles", "/profiles/new", "/settings", "/runs", "/runs/x"])
def test_ac49_pages_and_fragments_are_no_store(
    client: TestClient, owner_headers: dict[str, str], path: str
) -> None:
    assert client.get(path, headers=owner_headers).headers["cache-control"] == "no-store"


def test_ac49_the_preview_fragment_and_error_pages_are_no_store(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    response = client.post(
        "/profiles/preview",
        files={"resume": ("resume.txt", RESUME_TEXT.encode()), "requirements": ("r.md", b"REQ")},
        headers=post_headers(owner_headers, htmx=True),
    )
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/profiles").headers["cache-control"] == "no-store"  # the 401 page too


def test_ac50_logs_hold_neither_the_text_nor_the_extracted_values(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    payload = payload_of(preview(client, owner_headers))
    assert save(client, owner_headers, payload).status_code == 303
    (profile,) = profiles_repo.list()
    client.post(f"/profiles/{profile.id}/delete", headers=post_headers(owner_headers))
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "profile saved" in logged and "profile deleted" in logged
    for secret in (PHONE, EMAIL, "Alex Example", "RESUME", "Backend Engineer", "linkedin.example"):
        assert secret not in logged


async def test_ac27_an_oversize_body_is_refused_while_it_arrives_and_not_read_further() -> None:
    delivered = 0
    limit = 1000

    async def app(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body"):
                break

    async def receive():
        nonlocal delivered
        delivered += 1
        return {"type": "http.request", "body": b"x" * 400, "more_body": True}

    sent: list[dict] = []  # type: ignore[type-arg]

    async def send(message):
        sent.append(message)

    guard = BodyLimitMiddleware(app, limit=limit, paths=frozenset({"/profiles"}))
    scope = {"type": "http", "method": "POST", "path": "/profiles", "headers": []}
    await guard(scope, receive, send)
    assert sent[0]["status"] == 413
    assert delivered == 3  # 400 + 400 + 400 > 1000: stopped at the third chunk, not at the end


def test_ac27_a_declared_oversize_body_is_refused_and_nothing_is_stored(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    big = b"a" * (MAX_BODY + 1)
    response = client.post(
        "/profiles",
        data={"name": "Big"},
        files={"resume": ("resume.txt", big), "requirements": ("requirements.md", b"x")},
        headers=post_headers(owner_headers),
    )
    assert response.status_code == 413
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac27_a_file_over_five_megabytes_inside_the_body_limit_is_refused_by_the_file_rule(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    big = b"a" * (5 * 1024 * 1024 + 1)
    response = client.post(
        "/profiles/preview",
        files={"resume": ("resume.txt", big), "requirements": ("requirements.md", b"x")},
        headers=post_headers(owner_headers, htmx=True),
    )
    assert response.status_code == 200 and "larger than 5 MB" in response.text
