"""Helpers for the profile page tests: a scripted gateway, upload payloads, the preview payload."""

import html
import re
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from jobfinder.llm.gateway import LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import InMemorySecretReader
from tests.conftest import HOST
from tests.unit.fake_model import ScriptedModel

PHONE = "+1 555 0123"
EMAIL = "alex@example.com"
RESUME_TEXT = f"RESUME Alex Example {EMAIL} {PHONE}"
REQUIREMENTS_TEXT = "REQUIREMENTS Backend Engineer, Python, remote"

RESUME_FIELDS = {
    "name": "Alex Example",
    "email": EMAIL,
    "phone": PHONE,
    "linkedin": "https://linkedin.example.com/in/alex",
    "location": "Lakeside",
    "languages": {"English": "native"},
}
REQUIREMENT_FIELDS: dict[str, Any] = {
    "positions": ["Backend Engineer"],
    "stack": [["Python"], ["AWS", "GCP"]],
    "work_mode": ["remote"],
    "salary": {"min": 70000, "max": 90000, "currency": "EUR", "period": "year", "gross": True},
}


def scripted(
    resume: dict[str, Any] | None = None,
    requirements: dict[str, Any] | None = None,
    **kwargs: Any,
) -> ScriptedModel:
    resume = RESUME_FIELDS if resume is None else resume
    requirements = REQUIREMENT_FIELDS if requirements is None else requirements

    def answer(prompt: str) -> dict[str, Any]:
        return resume if "RESUME" in prompt else requirements

    return ScriptedModel(answer, **kwargs)


def gateway_for(
    model: ScriptedModel, ledger: InMemoryCostLedger | None = None, cap: float = 10.0
) -> LlmGateway:
    return LlmGateway(
        ledger or InMemoryCostLedger(),
        InMemorySecretReader(),
        cap,
        clock=lambda: datetime(2026, 12, 2, tzinfo=UTC),
        model_factory=lambda _step: model.model,
    )


def post_headers(owner_headers: dict[str, str], *, htmx: bool = False) -> dict[str, str]:
    headers = {**owner_headers, "origin": f"https://{HOST}"}
    if htmx:
        headers["hx-request"] = "true"
    return headers


def uploads(
    resume: tuple[str, bytes] = ("resume.txt", RESUME_TEXT.encode()),
    requirements: tuple[str, bytes] = ("requirements.md", REQUIREMENTS_TEXT.encode()),
) -> dict[str, tuple[str, bytes]]:
    return {"resume": resume, "requirements": requirements}


def preview(
    client: TestClient, headers: dict[str, str], files: dict[str, tuple[str, bytes]] | None = None
) -> str:
    response = client.post(
        "/profiles/preview", files=files or uploads(), headers=post_headers(headers, htmx=True)
    )
    assert response.status_code == 200
    return response.text


def payload_of(fragment: str) -> str:
    match = re.search(r'name="fields" value="([^"]*)"', fragment)
    assert match, "no preview payload in the fragment"
    return html.unescape(match.group(1))


def save(
    client: TestClient,
    headers: dict[str, str],
    payload: str,
    name: str = "Backend roles",
    files: dict[str, tuple[str, bytes]] | None = None,
    extra: dict[str, str] | None = None,
) -> Any:
    return client.post(
        "/profiles",
        data={"name": name, "fields": payload, **(extra or {})},
        files=files or uploads(),
        headers=post_headers(headers),
    )
